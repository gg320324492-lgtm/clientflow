"""Outbox-retry command integration tests (CF-174).

These tests run against the shared throw-away schema from
``auth_session_factory``. They prove that the operator command re-drives the
failed outbox events a normal dispatcher tick can never see again, leaves
events it cannot replay alone, and hands the replayed row to the normal worker
instead of invoking a handler itself.

Every assertion is designed to go red when one part is removed:

* ``--apply`` resets a safe failed row to ``pending``/``attempts=0`` and a
  worker tick then completes it and enqueues the extraction job -> the reset
  and the hand-off both matter;
* ``--dry-run`` leaves the row ``failed`` -> the default is read-only;
* an unknown event type, a mismatched aggregate type and a missing source
  event are skipped with a reason code and stay ``failed`` -> only idempotent,
  still-possible replays are allowed;
* ``--tenant-id`` hides every other tenant's rows -> the filter matters;
* a second ``--apply`` reports zero scanned rows -> the command is idempotent;
* an unreachable database exits 2 and prints no report -> a failure is never
  disguised as an empty result.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import apps.worker.main as worker_main
import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
from apps.worker.main import build_worker
from apps.worker.outbox_retry import build_outbox_retry_parser, outbox_retry_main
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead, LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def _args(*arguments: str) -> argparse.Namespace:
    return build_outbox_retry_parser().parse_args(list(arguments))


async def _seed_failed_event(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    event_type: str = "lead.source.received",
    aggregate_type: str = "lead_source_event",
    with_source_event: bool = True,
    attempts: int = 5,
) -> tuple[UUID, UUID, UUID | None]:
    """Create a lead, its source event and a permanently failed outbox row.

    Returns ``(outbox_id, aggregate_id, lead_id)``. With
    ``with_source_event=False`` the outbox row points at an aggregate id that
    has no source event behind it.
    """
    async with session_factory() as session:
        contact = Contact(
            tenant_id=tenant_id,
            display_name="Synthetic Contact",
            company="Synthetic Co",
        )
        session.add(contact)
        await session.flush()
        session.add(
            ContactIdentifier(
                tenant_id=tenant_id,
                contact_id=contact.id,
                identifier_type=ContactIdentifierType.EMAIL,
                normalized_value=f"synthetic-{uuid4().hex[:12]}@example.test",
            )
        )
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="web_form",
            source_external_id=f"src-{uuid4().hex[:8]}",
            message_summary="Interested in the enterprise plan.",
        )
        session.add(lead)
        await session.flush()

        aggregate_id = uuid4()
        if with_source_event:
            event = LeadSourceEvent(
                tenant_id=tenant_id,
                source="web_form",
                payload_hash="a" * 64,
                processing_state=SourceEventProcessingState.PROCESSED,
                lead_id=lead.id,
            )
            session.add(event)
            await session.flush()
            aggregate_id = event.id

        outbox = OutboxEvent(
            tenant_id=tenant_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload_ref=f"lead_source_event:{aggregate_id}",
            status=OutboxStatus.FAILED,
            attempts=attempts,
            last_error_code="handler_error",
        )
        session.add(outbox)
        await session.commit()
        return outbox.id, aggregate_id, lead.id


async def _outbox(
    session_factory: async_sessionmaker[AsyncSession],
    outbox_id: UUID,
) -> OutboxEvent:
    async with session_factory() as session:
        row = await session.get(OutboxEvent, outbox_id)
        assert row is not None
        return row


async def _extraction_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    lead_id: UUID,
) -> list[DurableJob]:
    async with session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(DurableJob).where(
                        DurableJob.tenant_id == tenant_id,
                        DurableJob.aggregate_id == lead_id,
                        DurableJob.job_type == str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
                    )
                )
            ).all()
        )


async def test_apply_reactivates_and_normal_tick_replays(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """A reset row is claimed by the next tick, which enqueues extraction."""
    tenant = await tenants.create_tenant()
    outbox_id, aggregate_id, lead_id = await _seed_failed_event(auth_session_factory, tenant.id)

    code = await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0

    reactivated = await _outbox(auth_session_factory, outbox_id)
    assert reactivated.status is OutboxStatus.PENDING
    assert reactivated.attempts == 0
    assert reactivated.last_error_code is None
    assert reactivated.lease_owner is None
    assert reactivated.lease_expires_at is None

    # One tick and a limit of one keeps the extraction job out of this tick so
    # the assertion below proves the outbox handler ran, not the job handler.
    tick = await build_worker("cf-174-test", auth_session_factory).run_once(limit=1)
    assert tick.claimed == 1
    assert tick.completed == 1

    published = await _outbox(auth_session_factory, outbox_id)
    assert published.status is OutboxStatus.PUBLISHED
    assert published.aggregate_id == aggregate_id
    jobs = await _extraction_jobs(auth_session_factory, tenant.id, lead_id)
    assert len(jobs) == 1
    assert jobs[0].status is DurableJobStatus.PENDING


async def test_dry_run_reports_but_does_not_reactivate(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The default mode is read-only: nothing is reset without ``--apply``."""
    tenant = await tenants.create_tenant()
    outbox_id, _, _ = await _seed_failed_event(auth_session_factory, tenant.id)

    code = await outbox_retry_main(_args(), session_factory=auth_session_factory)
    assert code == 0

    still_failed = await _outbox(auth_session_factory, outbox_id)
    assert still_failed.status is OutboxStatus.FAILED
    assert still_failed.attempts == 5

    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert payload["reactivated"] == 0
    assert payload["scanned"] == 1
    assert payload["events"][0]["outcome"] == "reactivated"
    assert payload["events"][0]["reason"] is None


async def test_unknown_event_type_is_skipped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """An event type with no idempotent handler is never re-driven."""
    tenant = await tenants.create_tenant()
    outbox_id, _, _ = await _seed_failed_event(
        auth_session_factory, tenant.id, event_type="lead.source.unknown"
    )

    code = await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0

    skipped = await _outbox(auth_session_factory, outbox_id)
    assert skipped.status is OutboxStatus.FAILED
    assert skipped.attempts == 5


async def test_aggregate_type_mismatch_is_skipped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """The event type alone is not enough; the aggregate must match too."""
    tenant = await tenants.create_tenant()
    outbox_id, _, _ = await _seed_failed_event(
        auth_session_factory, tenant.id, aggregate_type="lead"
    )

    await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory)

    skipped = await _outbox(auth_session_factory, outbox_id)
    assert skipped.status is OutboxStatus.FAILED


async def test_missing_aggregate_is_skipped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """Re-driving an event whose source row is gone would only burn attempts."""
    tenant = await tenants.create_tenant()
    outbox_id, _, _ = await _seed_failed_event(
        auth_session_factory, tenant.id, with_source_event=False
    )

    code = await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0

    skipped = await _outbox(auth_session_factory, outbox_id)
    assert skipped.status is OutboxStatus.FAILED


async def test_tenant_filter_only_touches_one_tenant(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """A tenant-scoped run must not re-drive another tenant's dead letters."""
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    outbox_a, _, _ = await _seed_failed_event(auth_session_factory, tenant_a.id)
    outbox_b, _, _ = await _seed_failed_event(auth_session_factory, tenant_b.id)

    code = await outbox_retry_main(
        _args("--apply", "--tenant-id", str(tenant_a.id)),
        session_factory=auth_session_factory,
    )
    assert code == 0

    assert (await _outbox(auth_session_factory, outbox_a)).status is OutboxStatus.PENDING
    assert (await _outbox(auth_session_factory, outbox_b)).status is OutboxStatus.FAILED


async def test_second_apply_is_idempotent(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Once reactivated, the row is no longer a candidate."""
    tenant = await tenants.create_tenant()
    await _seed_failed_event(auth_session_factory, tenant.id)

    assert await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory) == 0
    capsys.readouterr()
    assert await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["scanned"] == 0
    assert payload["reactivated"] == 0


async def test_limit_caps_the_scan(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--limit`` bounds how many rows one run touches."""
    tenant = await tenants.create_tenant()
    await _seed_failed_event(auth_session_factory, tenant.id)
    await _seed_failed_event(auth_session_factory, tenant.id)

    assert (
        await outbox_retry_main(
            _args("--apply", "--limit", "1"), session_factory=auth_session_factory
        )
        == 0
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["scanned"] == 1
    assert payload["reactivated"] == 1


def test_worker_cli_routes_outbox_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``main`` parses the command and forwards every filter."""
    calls: list[argparse.Namespace] = []

    async def fake_outbox_retry_main(args: argparse.Namespace) -> int:
        calls.append(args)
        return 9

    monkeypatch.setattr(worker_main, "outbox_retry_main", fake_outbox_retry_main)
    assert worker_main.main(["outbox-retry"]) == 9
    assert calls[0].apply is False
    assert calls[0].tenant_id is None
    assert calls[0].limit == 200

    tenant_id = uuid4()
    assert (
        worker_main.main(["outbox-retry", "--apply", "--tenant-id", str(tenant_id), "--limit", "3"])
        == 9
    )
    assert calls[1].apply is True
    assert calls[1].tenant_id == tenant_id
    assert calls[1].limit == 3


async def test_unreachable_database_exits_two_without_a_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A failure must never be disguised as an empty report."""
    engine = create_async_engine(
        "postgresql+asyncpg://clientflow:clientflow_local_only@127.0.0.1:1/clientflow_test",
        poolclass=NullPool,
    )
    try:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        code = await outbox_retry_main(_args("--apply"), session_factory=session_factory)
    finally:
        await engine.dispose()

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "outbox-retry failed" in captured.err


async def test_reactivated_row_is_due_on_the_database_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """``available_at`` must be written by the database, not the process (CF-123)."""
    tenant = await tenants.create_tenant()
    outbox_id, _, _ = await _seed_failed_event(auth_session_factory, tenant.id)

    await outbox_retry_main(_args("--apply"), session_factory=auth_session_factory)

    async with auth_session_factory() as session:
        due_delta = await session.scalar(
            select(func.now() - OutboxEvent.available_at).where(OutboxEvent.id == outbox_id)
        )
    assert due_delta is not None
    assert abs(due_delta.total_seconds()) < 5
