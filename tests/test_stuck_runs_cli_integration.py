"""Stuck-run report command integration tests (CF-138).

These tests run against the shared throw-away schema from
``auth_session_factory``. They prove that the operator command added in
CF-138 really reports dead runs, stays out of healthy tenants, keeps tenant
boundaries, writes nothing, and fails loudly when the database is unusable.

Every assertion is designed to go red when one part is removed:

* a terminal-step ``running`` run is reported with exit code 1 -> the report
  and its exit code matter;
* a run with a pending step is not reported and exits 0 -> the invariant's
  healthy path is not over-reported;
* ``--tenant-id`` hides the other tenant's run id -> the tenant scope matters;
* the three runtime tables are byte-identical before and after -> the command
  is read-only;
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
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.operations.models  # noqa: F401  (registers the ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from apps.worker.stuck_runs import (
    build_stuck_runs_parser,
    find_stuck_runs_for_tenants,
    stuck_runs_main,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.jobs import DurableJob
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = pytest.mark.integration

GRAPH = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
        {"id": "normalize", "type": "Normalize", "version": 1},
    ],
    "edges": [
        {"from": "trigger", "to": "validate"},
        {"from": "validate", "to": "normalize"},
    ],
}


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf138-{uuid4().hex[:10]}",
            name="CF-138 stuck-run report test",
            graph=GRAPH,
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id


async def _create_running_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    version_id: UUID,
) -> UUID:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant_id,
            workflow_version_id=version_id,
            materialise_steps=True,
        )
        await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
        return run.id


async def _terminalise_steps(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
) -> None:
    """Finish every step while leaving the run itself ``running``."""
    async with session_factory() as session:
        await session.execute(
            update(WorkflowStepRun)
            .where(
                WorkflowStepRun.tenant_id == tenant_id,
                WorkflowStepRun.run_id == run_id,
            )
            .values(
                state=WorkflowStepRunState.SUCCEEDED,
                finished_at=datetime.now(UTC),
            )
        )
        await session.commit()


async def _snapshot(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, list[tuple[object, ...]]]:
    """Read every row of the three tables the command must not touch."""
    snapshot: dict[str, list[tuple[object, ...]]] = {}
    async with session_factory() as session:
        for model in (WorkflowRun, WorkflowStepRun, DurableJob):
            table = model.__table__
            rows = (await session.execute(select(table).order_by(table.c.id))).all()
            snapshot[model.__tablename__] = [tuple(row) for row in rows]
    return snapshot


def _args(*arguments: str) -> argparse.Namespace:
    return build_stuck_runs_parser().parse_args(list(arguments))


def test_main_dispatches_stuck_runs_to_its_own_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removing the ``stuck-runs`` branch makes the default parser reject it."""
    calls: list[argparse.Namespace] = []

    async def fake_stuck_runs_main(args: argparse.Namespace) -> int:
        calls.append(args)
        return 7

    monkeypatch.setattr(worker_main, "stuck_runs_main", fake_stuck_runs_main)

    assert worker_main.main(["stuck-runs"]) == 7
    assert calls[0].tenant_id is None
    assert calls[0].limit == 200

    tenant_id = uuid4()
    assert worker_main.main(["stuck-runs", "--tenant-id", str(tenant_id), "--limit", "5"]) == 7
    assert calls[1].tenant_id == tenant_id
    assert calls[1].limit == 5


async def test_reports_stuck_run_and_exits_one(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant)
    run_id = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _terminalise_steps(auth_session_factory, tenant.id, run_id)

    code = await stuck_runs_main(_args(), session_factory=auth_session_factory)

    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["tenant_count"] == 1
    assert payload["stuck_run_count"] == 1
    assert payload["stuck_runs"] == [
        {
            "tenant_id": str(tenant.id),
            "run_id": str(run_id),
            "run_state": WorkflowRunState.RUNNING.value,
            "step_states": [
                WorkflowStepRunState.SUCCEEDED.value,
                WorkflowStepRunState.SUCCEEDED.value,
                WorkflowStepRunState.SUCCEEDED.value,
            ],
        }
    ]


async def test_healthy_run_is_not_reported_and_exits_zero(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant)
    await _create_running_run(auth_session_factory, tenant.id, version_id)

    code = await stuck_runs_main(_args(), session_factory=auth_session_factory)

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["stuck_run_count"] == 0
    assert payload["stuck_runs"] == []


async def test_tenant_filter_reports_only_the_requested_tenant(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = await tenants.create_tenant()
    second = await tenants.create_tenant()
    first_run = await _create_running_run(
        auth_session_factory,
        first.id,
        await _publish(auth_session_factory, tenants, first),
    )
    second_run = await _create_running_run(
        auth_session_factory,
        second.id,
        await _publish(auth_session_factory, tenants, second),
    )
    await _terminalise_steps(auth_session_factory, first.id, first_run)
    await _terminalise_steps(auth_session_factory, second.id, second_run)

    code = await stuck_runs_main(
        _args("--tenant-id", str(first.id)),
        session_factory=auth_session_factory,
    )

    assert code == 1
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert [entry["run_id"] for entry in payload["stuck_runs"]] == [str(first_run)]
    assert str(second_run) not in output


async def test_scan_is_read_only(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant)
    run_id = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _terminalise_steps(auth_session_factory, tenant.id, run_id)

    before = await _snapshot(auth_session_factory)
    code = await stuck_runs_main(_args(), session_factory=auth_session_factory)
    after = await _snapshot(auth_session_factory)

    assert code == 1
    assert after == before
    capsys.readouterr()


async def test_unreachable_database_exits_two_without_a_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    engine = create_async_engine(
        "postgresql+asyncpg://clientflow:clientflow_local_only@127.0.0.1:1/clientflow_test",
        poolclass=NullPool,
    )
    try:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        code = await stuck_runs_main(_args(), session_factory=session_factory)
    finally:
        await engine.dispose()

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "stuck-runs failed" in captured.err


async def test_limit_caps_the_runs_inspected_per_tenant(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant)
    for _ in range(2):
        run_id = await _create_running_run(auth_session_factory, tenant.id, version_id)
        await _terminalise_steps(auth_session_factory, tenant.id, run_id)

    report = await find_stuck_runs_for_tenants(
        auth_session_factory,
        tenant_id=tenant.id,
        limit=1,
    )

    assert report.stuck_run_count == 1
