"""Extract-retry command integration tests (CF-151).

These tests run against the shared throw-away schema from
``auth_session_factory``. They prove that the operator command really
re-enqueues the permanently failed extraction jobs it targets, leaves the
leads it must not touch alone, stays tenant-scoped, and lets the normal worker
tick finish the job afterwards.

Every assertion is designed to go red when one part is removed:

* an ``--apply`` run resets the job to ``pending`` with ``attempts=0`` and a
  worker tick then appends one extraction -> the reactivation and the hand-off
  to the worker matter;
* a ``--dry-run`` run leaves the job ``failed`` -> the default is read-only;
* a lead that already has a live extraction result is skipped and the job
  stays ``failed`` -> re-extracting would duplicate a good result;
* a soft-deleted lead is skipped and the job stays ``failed`` -> deleted
  leads must not be extracted;
* a second ``--apply`` reports zero reactivations -> the command is
  idempotent, not a toggle;
* ``--tenant-id`` / ``--lead-id`` hide every other candidate -> the filters
  matter;
* an unreachable database exits 2 and prints no report -> a failure is never
  disguised as an empty result.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import apps.worker.main as worker_main
import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
from apps.worker.extract_retry import build_extract_retry_parser, extract_retry_main
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead
from backend.leads.qualification.factory import build_ai_gateway
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.recovery import retry_failed_extraction_jobs
from backend.workflows.runtime.dispatcher import DurableDispatcher, DurableJobQueue, OutboxWorkQueue
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.worker import WorkflowWorker, build_default_handlers
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


async def _seed_failed_job(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    lead_id: UUID,
    *,
    message_summary: str | None = "Interested in the enterprise plan.",
    soft_delete_lead: bool = False,
    with_extraction: bool = False,
) -> DurableJob:
    """Create a lead plus a permanently failed extraction job for it.

    The job mirrors the state ``LeadSourceOutboxHandler`` leaves behind when
    the extraction handler fails it permanently (``ai_provider_not_configured``
    before ``AI_PROVIDER`` was configured, or a retryable error that
    exhausted ``max_attempts``).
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
                normalized_value=f"lead-{uuid4().hex[:8]}@example.test",
            )
        )
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="web_form",
            source_external_id=f"src-{uuid4().hex[:8]}",
            message_summary=message_summary,
        )
        session.add(lead)
        await session.flush()
        if soft_delete_lead:
            await session.execute(
                update(Lead).where(Lead.id == lead.id).values(deleted_at=datetime.now(UTC))
            )
        if with_extraction:
            session.add(
                LeadExtractionResult(
                    tenant_id=tenant_id,
                    lead_id=lead.id,
                    version=1,
                    request_id=uuid4(),
                    provider="mock-ai",
                    model_id="mock-model",
                    prompt_version="prompt-1",
                    schema_version="schema-1",
                    summary_strategy_version="summary-1",
                    extraction={"budget": 50000, "industry": "analytics"},
                    summary="Extraction version 1",
                    latency_ms=12,
                )
            )
        job = DurableJob(
            tenant_id=tenant_id,
            job_type=str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
            aggregate_type="lead",
            aggregate_id=lead.id,
            payload_ref=f"lead:{lead.id}",
            status=DurableJobStatus.FAILED,
            attempts=5,
            last_error_code="ai_provider_not_configured",
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job


async def _job(
    session_factory: async_sessionmaker[AsyncSession],
    job_id: UUID,
) -> DurableJob:
    async with session_factory() as session:
        return await session.get(DurableJob, job_id)


def _worker(
    session_factory: async_sessionmaker[AsyncSession],
) -> WorkflowWorker:
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=DurableJobQueue(session_factory),
    )
    return WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(session_factory, gateway=build_ai_gateway("mock")),
        worker_id="cf-151-worker",
    )


def _args(*arguments: str) -> argparse.Namespace:
    return build_extract_retry_parser().parse_args(list(arguments))


async def _extraction_count(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    lead_id: UUID,
) -> int:
    async with session_factory() as session:
        return len(
            (
                await session.scalars(
                    select(LeadExtractionResult).where(
                        LeadExtractionResult.tenant_id == tenant_id,
                        LeadExtractionResult.lead_id == lead_id,
                    )
                )
            ).all()
        )


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def test_apply_reactivates_job_and_worker_tick_extracts(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """The whole point of CF-151: ``--apply`` hands the job back to the worker."""
    tenant = await tenants.create_tenant()
    job = await _seed_failed_job(auth_session_factory, tenant.id, lead_id=uuid4())

    code = await extract_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0

    reactivated = await _job(auth_session_factory, job.id)
    assert reactivated.status is DurableJobStatus.PENDING
    assert reactivated.attempts == 0
    assert reactivated.last_error_code is None

    tick = await _worker(auth_session_factory).run_once(limit=10)
    assert tick.completed == 1
    assert await _extraction_count(auth_session_factory, tenant.id, job.aggregate_id) == 1


async def test_dry_run_reports_but_does_not_reactivate(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The default mode is read-only: nothing is reset without ``--apply``."""
    tenant = await tenants.create_tenant()
    job = await _seed_failed_job(auth_session_factory, tenant.id, lead_id=uuid4())

    code = await extract_retry_main(_args(), session_factory=auth_session_factory)

    assert code == 0
    still_failed = await _job(auth_session_factory, job.id)
    assert still_failed.status is DurableJobStatus.FAILED
    assert still_failed.attempts == 5

    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert payload["reactivated"] == 0
    assert payload["scanned"] == 1
    assert payload["jobs"][0]["outcome"] == "reactivated"


async def test_lead_with_existing_extraction_is_skipped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """A lead that already has a live extraction must not be extracted twice."""
    tenant = await tenants.create_tenant()
    job = await _seed_failed_job(
        auth_session_factory, tenant.id, lead_id=uuid4(), with_extraction=True
    )

    code = await extract_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0

    still_failed = await _job(auth_session_factory, job.id)
    assert still_failed.status is DurableJobStatus.FAILED
    assert still_failed.attempts == 5
    assert await _extraction_count(auth_session_factory, tenant.id, job.aggregate_id) == 1


async def test_soft_deleted_lead_is_skipped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """A soft-deleted lead stays unextracted; the job keeps its failed status."""
    tenant = await tenants.create_tenant()
    job = await _seed_failed_job(
        auth_session_factory, tenant.id, lead_id=uuid4(), soft_delete_lead=True
    )

    code = await extract_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0

    still_failed = await _job(auth_session_factory, job.id)
    assert still_failed.status is DurableJobStatus.FAILED


async def test_second_apply_is_idempotent(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Re-running the command after a reactivation reports nothing to do."""
    tenant = await tenants.create_tenant()
    job = await _seed_failed_job(auth_session_factory, tenant.id, lead_id=uuid4())
    first = await extract_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert first == 0
    first_payload = json.loads(capsys.readouterr().out)
    assert first_payload["reactivated"] == 1

    code = await extract_retry_main(_args("--apply"), session_factory=auth_session_factory)
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scanned"] == 0
    assert payload["reactivated"] == 0
    assert payload["skipped"] == 0

    still_pending = await _job(auth_session_factory, job.id)
    assert still_pending.status is DurableJobStatus.PENDING


async def test_filters_scope_the_scan(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """``--tenant-id`` and ``--lead-id`` hide every other candidate."""
    tenant = await tenants.create_tenant()
    other_tenant = await tenants.create_tenant()
    mine = await _seed_failed_job(auth_session_factory, tenant.id, lead_id=uuid4())
    theirs = await _seed_failed_job(auth_session_factory, other_tenant.id, lead_id=uuid4())

    code = await extract_retry_main(
        _args("--apply", "--tenant-id", str(tenant.id)),
        session_factory=auth_session_factory,
    )
    assert code == 0

    assert (await _job(auth_session_factory, mine.id)).status is DurableJobStatus.PENDING
    assert (await _job(auth_session_factory, theirs.id)).status is DurableJobStatus.FAILED

    # ``--lead-id`` narrows further: the tenant filter alone leaves a second
    # eligible job behind in the same tenant.
    second = await _seed_failed_job(auth_session_factory, tenant.id, lead_id=uuid4())
    await extract_retry_main(
        _args("--apply", "--lead-id", str(mine.aggregate_id)),
        session_factory=auth_session_factory,
    )
    assert (await _job(auth_session_factory, mine.id)).status is DurableJobStatus.PENDING
    assert (await _job(auth_session_factory, second.id)).status is DurableJobStatus.FAILED


def test_main_dispatches_extract_retry_to_its_own_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removing the ``extract-retry`` branch makes the CLI reject it."""
    calls: list[argparse.Namespace] = []

    async def fake_extract_retry_main(args: argparse.Namespace) -> int:
        calls.append(args)
        return 9

    monkeypatch.setattr(worker_main, "extract_retry_main", fake_extract_retry_main)
    assert worker_main.main(["extract-retry"]) == 9
    assert calls[0].apply is False
    assert calls[0].tenant_id is None
    assert calls[0].lead_id is None
    assert calls[0].limit == 200

    tenant_id = uuid4()
    assert (
        worker_main.main(
            ["extract-retry", "--apply", "--tenant-id", str(tenant_id), "--limit", "3"]
        )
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
        code = await extract_retry_main(_args("--apply"), session_factory=session_factory)
    finally:
        await engine.dispose()

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "extract-retry failed" in captured.err


async def test_cross_tenant_lead_classifies_as_missing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """A tenant A job whose lead id belongs to tenant B must not be reactivated.

    Regression guard for the tenant condition in ``_classify``: without
    ``Lead.tenant_id == job.tenant_id`` the lookup reads tenant B's live lead
    through tenant A's job and reactivates a job that has no lead of its own
    tenant behind it.
    """
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    # _seed_failed_job 在租户 B 下创建 lead 与它自己的失败作业；取其 lead id。
    job_b = await _seed_failed_job(auth_session_factory, tenant_b.id, uuid4())
    # 租户 A 的失败作业，指向租户 B 的 lead id。
    job = DurableJob(
        tenant_id=tenant_a.id,
        job_type=str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
        aggregate_type="lead",
        aggregate_id=job_b.aggregate_id,
        payload_ref=f"lead:{job_b.aggregate_id}",
        status=DurableJobStatus.FAILED,
        attempts=5,
        last_error_code="ai_provider_not_configured",
    )
    async with auth_session_factory() as session:
        session.add(job)
        await session.commit()

    report = await retry_failed_extraction_jobs(
        auth_session_factory,
        apply=True,
        tenant_id=tenant_a.id,
        limit=200,
    )

    assert report.scanned == 1
    assert report.reactivated == 0
    assert report.entries[0].outcome == "lead_missing"
    refreshed = await _job(auth_session_factory, job.id)
    assert refreshed.status == DurableJobStatus.FAILED
