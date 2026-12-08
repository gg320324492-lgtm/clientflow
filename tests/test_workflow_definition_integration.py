"""PostgreSQL-backed workflow definition/version checks (CF-040).

Synthetic values only. The suite runs against a throw-away schema and skips
when no local PostgreSQL is reachable. It proves the real repository is
tenant-scoped and that the tenant-aware composite keys, version uniqueness and
publication invariants are enforced by the database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.workflows.definitions.models  # noqa: F401  (registers metadata)
from backend.workflows.definitions.errors import (
    InvalidWorkflowInputError,
    PublishedVersionImmutableError,
    WorkflowNotFoundError,
)
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAudit,
    WorkflowDefinitionAuditAction,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.nodes.validator import validate_registered_graph
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def _graph(node_id: str = "trigger") -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [{"id": node_id, "type": "InboundWebhookTrigger", "version": 1}],
        "edges": [],
    }


def _service(session: AsyncSession) -> WorkflowDefinitionService:
    return WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))


_MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "backend/shared/database/migrations/versions"
    / "20261208_0029_workflow_draft_editable.py"
)


async def _install_editable_trigger(session: AsyncSession) -> None:
    """Install migration 0029's trigger in the metadata-only test schema.

    ``Base.metadata.create_all`` does not create PL/pgSQL triggers, so the
    integration schema needs the exact function the migration installs. The
    SQL is read from the migration module rather than copied, so this test and
    the migration cannot drift apart.
    """
    spec = spec_from_file_location("cf091a_trigger_migration", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    await session.execute(text(migration._EDITABLE_DRAFT_TRIGGER_FUNCTION))
    await session.execute(
        text(
            "CREATE TRIGGER trg_workflow_version_immutable "
            "BEFORE UPDATE ON workflow_version "
            "FOR EACH ROW EXECUTE FUNCTION workflow_version_immutable()"
        )
    )
    await session.commit()


async def _owner(tenants: TenantDataFactory, tenant) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    return membership.id


async def test_full_lifecycle_is_tenant_scoped_and_audited(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    actor_a = await _owner(tenants, tenant_a)

    async with auth_session_factory() as session:
        service = _service(session)
        definition, first = await service.create_workflow(
            tenant_a.id,
            actor_membership_id=actor_a,
            key="lead-followup",
            name="Lead follow-up",
            graph=_graph(),
        )
        definition_id = definition.id
        first_id = first.id
        await service.publish(tenant_a.id, definition_id, first_id, actor_membership_id=actor_a)
        second = await service.create_draft(
            tenant_a.id,
            definition_id,
            actor_membership_id=actor_a,
            graph=_graph("v2"),
        )
        second_id = second.id
        await service.publish(tenant_a.id, definition_id, second_id, actor_membership_id=actor_a)

    async with auth_session_factory() as session:
        service = _service(session)
        versions = await service.list_versions(tenant_a.id, definition_id)
        assert [version.version_number for version in versions] == [1, 2]
        assert all(version.status == WorkflowVersionStatus.PUBLISHED for version in versions)

        # A published row is immutable: republishing is rejected and no new
        # version row appears.
        with pytest.raises(PublishedVersionImmutableError):
            await service.publish(tenant_a.id, definition_id, first_id, actor_membership_id=actor_a)

        # Editing creates a new draft; it never mutates published history.
        draft = await service.create_draft(tenant_a.id, definition_id, actor_membership_id=actor_a)
        assert draft.version_number == 3
        refreshed = await service.get_version(tenant_a.id, definition_id, first_id)
        assert refreshed.graph_json == _graph()
        assert refreshed.published_at is not None

        rolled = await service.rollback(
            tenant_a.id, definition_id, first_id, actor_membership_id=actor_a
        )
        assert rolled.active_version_id == first_id

        # Other tenants cannot see or mutate the workflow.
        with pytest.raises(WorkflowNotFoundError):
            await service.get_definition(tenant_b.id, definition_id)
        with pytest.raises(WorkflowNotFoundError):
            await service.create_draft(tenant_b.id, definition_id, actor_membership_id=actor_a)
        assert await service.list_definitions(tenant_b.id) == []

    async with auth_session_factory() as session:
        audits = (
            (
                await session.execute(
                    select(WorkflowDefinitionAudit)
                    .where(WorkflowDefinitionAudit.tenant_id == tenant_a.id)
                    .order_by(WorkflowDefinitionAudit.occurred_at.asc())
                )
            )
            .scalars()
            .all()
        )
        actions = [audit.action for audit in audits]
        assert actions[0] == WorkflowDefinitionAuditAction.CREATED
        assert WorkflowDefinitionAuditAction.PUBLISHED in actions
        assert WorkflowDefinitionAuditAction.DRAFT_CREATED in actions
        assert actions[-1] == WorkflowDefinitionAuditAction.ROLLED_BACK
        assert all(audit.tenant_id == tenant_a.id for audit in audits)


async def test_database_enforces_version_uniqueness_and_tenant_fks(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    actor_a = await _owner(tenants, tenant_a)
    actor_b = await _owner(tenants, tenant_b)

    async with auth_session_factory() as session:
        service = _service(session)
        definition_a, _ = await service.create_workflow(
            tenant_a.id,
            actor_membership_id=actor_a,
            key="workflow-a",
            name="Workflow A",
            graph=_graph(),
        )
        definition_b, version_b = await service.create_workflow(
            tenant_b.id,
            actor_membership_id=actor_b,
            key="workflow-a",
            name="Workflow A",
            graph=_graph(),
        )
        definition_a_id = definition_a.id
        definition_b_id = definition_b.id
        version_b_id = version_b.id

    # Duplicate (tenant_id, workflow_id, version_number) is rejected.
    async with auth_session_factory() as session:
        session.add(
            WorkflowVersion(
                tenant_id=tenant_a.id,
                workflow_id=definition_a_id,
                version_number=1,
                graph_json=_graph(),
                checksum="0" * 64,
                status=WorkflowVersionStatus.DRAFT,
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()

    # A version cannot reference a definition in another tenant.
    async with auth_session_factory() as session:
        session.add(
            WorkflowVersion(
                tenant_id=tenant_a.id,
                workflow_id=definition_b_id,
                version_number=2,
                graph_json=_graph(),
                checksum="0" * 64,
                status=WorkflowVersionStatus.DRAFT,
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()

    # The active-version pointer cannot cross tenants either.
    async with auth_session_factory() as session:
        definition = await session.get(WorkflowDefinition, definition_a_id)
        assert definition is not None
        definition.active_version_id = version_b_id
        with pytest.raises(IntegrityError):
            await session.flush()

    # The same logical key is allowed for a different tenant.
    async with auth_session_factory() as session:
        keys = (
            (
                await session.execute(
                    select(WorkflowDefinition.key).where(
                        WorkflowDefinition.tenant_id.in_([tenant_a.id, tenant_b.id])
                    )
                )
            )
            .scalars()
            .all()
        )
        assert keys.count("workflow-a") == 2


async def test_definition_status_and_rollback_are_persisted(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)

    async with auth_session_factory() as session:
        service = _service(session)
        definition, first = await service.create_workflow(
            tenant.id,
            actor_membership_id=actor,
            key="status-check",
            name="Status check",
            graph=_graph(),
        )
        definition_id = definition.id
        first_id = first.id
        assert definition.status == WorkflowDefinitionStatus.DRAFT

        await service.publish(tenant.id, definition_id, first_id, actor_membership_id=actor)
        second = await service.create_draft(
            tenant.id, definition_id, actor_membership_id=actor, graph=_graph("v2")
        )
        await service.publish(tenant.id, definition_id, second.id, actor_membership_id=actor)
        await service.rollback(tenant.id, definition_id, first_id, actor_membership_id=actor)

    async with auth_session_factory() as session:
        stored = await session.get(WorkflowDefinition, definition_id)
        assert stored is not None
        assert stored.status == WorkflowDefinitionStatus.ACTIVE
        assert stored.active_version_id == first_id

        versions = (
            (
                await session.execute(
                    select(WorkflowVersion)
                    .where(WorkflowVersion.workflow_id == definition_id)
                    .order_by(WorkflowVersion.version_number)
                )
            )
            .scalars()
            .all()
        )
        assert [version.version_number for version in versions] == [1, 2]
        assert versions[0].published_by == actor
        assert versions[1].published_by == actor


async def test_update_draft_edits_in_place_and_audits(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)

    async with auth_session_factory() as session:
        service = _service(session)
        definition, first = await service.create_workflow(
            tenant.id,
            actor_membership_id=actor,
            key="editable-draft",
            name="Editable draft",
            graph=_graph(),
        )
        definition_id = definition.id
        version_id = first.id
        original_checksum = first.checksum

    edited_graph = _graph("edited-trigger")
    async with auth_session_factory() as session:
        service = _service(session)
        updated = await service.update_draft(
            tenant.id,
            definition_id,
            version_id,
            actor_membership_id=actor,
            graph=edited_graph,
        )
        expected_checksum = validate_registered_graph(edited_graph, require_nodes=False).checksum
        assert updated.version_number == 1
        assert updated.graph_json == edited_graph
        assert updated.checksum != original_checksum
        assert updated.checksum == expected_checksum

    async with auth_session_factory() as session:
        audits = (
            (
                await session.execute(
                    select(WorkflowDefinitionAudit).where(
                        WorkflowDefinitionAudit.tenant_id == tenant.id,
                        WorkflowDefinitionAudit.version_id == version_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        assert [audit.action for audit in audits].count(
            WorkflowDefinitionAuditAction.DRAFT_UPDATED
        ) == 1


async def test_a_draft_edit_succeeds_with_the_migration_trigger_installed(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """The positive half of OD-23, exercised through the real trigger.

    ``test_update_draft_edits_in_place_and_audits`` runs on a metadata-only
    schema, so it proves the service works but never touches the PL/pgSQL
    trigger. Without this test the trigger could reject every draft edit and
    the whole suite would stay green — the guard would be indistinguishable
    from an over-strict one.
    """
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)

    async with auth_session_factory() as session:
        await _install_editable_trigger(session)
        service = _service(session)
        definition, first = await service.create_workflow(
            tenant.id,
            actor_membership_id=actor,
            key="trigger-allows-draft-edit",
            name="Trigger allows draft edit",
            graph=_graph(),
        )
        definition_id, version_id = definition.id, first.id
        original_checksum = first.checksum

    edited_graph = _graph("edited-through-trigger")
    async with auth_session_factory() as session:
        updated = await _service(session).update_draft(
            tenant.id,
            definition_id,
            version_id,
            actor_membership_id=actor,
            graph=edited_graph,
        )
        assert updated.graph_json == edited_graph
        assert updated.checksum != original_checksum

    # And a second edit is still allowed: the draft stays editable.
    second_graph = _graph("edited-twice")
    async with auth_session_factory() as session:
        again = await _service(session).update_draft(
            tenant.id,
            definition_id,
            version_id,
            actor_membership_id=actor,
            graph=second_graph,
        )
        assert again.graph_json == second_graph


async def test_database_rejects_published_and_identity_updates(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)

    async with auth_session_factory() as session:
        await _install_editable_trigger(session)
        service = _service(session)
        definition, version = await service.create_workflow(
            tenant.id,
            actor_membership_id=actor,
            key="protected-version",
            name="Protected version",
            graph=_graph(),
        )
        definition_id = definition.id
        version_id = version.id

    # A published row cannot be updated, even by raw SQL.
    async with auth_session_factory() as session:
        service = _service(session)
        await service.publish(tenant.id, definition_id, version_id, actor_membership_id=actor)

    async with auth_session_factory() as session:
        with pytest.raises(DBAPIError, match="published workflow versions are immutable"):
            await session.execute(
                text(
                    "UPDATE workflow_version "
                    "SET graph_json = :graph, checksum = :checksum WHERE id = :id"
                ),
                {
                    "graph": '{"schema_version": 1, "nodes": [], "edges": []}',
                    "checksum": "0" * 64,
                    "id": version_id,
                },
            )
        await session.rollback()

    # Identity columns stay immutable on a draft too.
    async with auth_session_factory() as session:
        service = _service(session)
        draft = await service.create_draft(tenant.id, definition_id, actor_membership_id=actor)
        draft_id = draft.id

    async with auth_session_factory() as session:
        with pytest.raises(DBAPIError, match="workflow version identity is immutable"):
            await session.execute(
                text("UPDATE workflow_version SET version_number = 99 WHERE id = :id"),
                {"id": draft_id},
            )
        await session.rollback()

    async with auth_session_factory() as session:
        with pytest.raises(DBAPIError, match="workflow version identity is immutable"):
            await session.execute(
                text("UPDATE workflow_version SET workflow_id = :workflow_id WHERE id = :id"),
                {"workflow_id": uuid4(), "id": draft_id},
            )
        await session.rollback()


async def test_a_published_row_cannot_be_demoted_back_to_draft(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """Demotion is the way around "drafts are editable" and must be refused.

    The graph guard alone does not stop this: flipping a published row to
    ``draft`` first would make its graph editable on the next statement. Only
    the published-status guard refuses the demotion itself, so this test exists
    to keep that guard load-bearing rather than decorative.

    ``published_at``/``published_by`` are cleared in the same statement,
    otherwise the ``publication_matches_status`` CHECK would reject the update
    before the trigger ever ran, and the test would pass for the wrong reason.
    """
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)

    async with auth_session_factory() as session:
        await _install_editable_trigger(session)
        service = _service(session)
        definition, version = await service.create_workflow(
            tenant.id,
            actor_membership_id=actor,
            key="no-demotion",
            name="No demotion",
            graph=_graph(),
        )
        definition_id, version_id = definition.id, version.id

    async with auth_session_factory() as session:
        await _service(session).publish(
            tenant.id, definition_id, version_id, actor_membership_id=actor
        )

    async with auth_session_factory() as session:
        with pytest.raises(DBAPIError, match="published workflow versions are immutable"):
            await session.execute(
                text(
                    "UPDATE workflow_version "
                    "SET status = 'draft', published_at = NULL, published_by = NULL "
                    "WHERE id = :id"
                ),
                {"id": version_id},
            )
            await session.commit()
        await session.rollback()

    # The row is still published after the refused demotion.
    async with auth_session_factory() as session:
        status = await session.scalar(
            text("SELECT status FROM workflow_version WHERE id = :id"), {"id": version_id}
        )
    assert status == "published"


async def test_edited_draft_is_revalidated_at_publish(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)

    empty_graph: dict[str, object] = {"schema_version": 1, "nodes": [], "edges": []}
    async with auth_session_factory() as session:
        service = _service(session)
        definition, version = await service.create_workflow(
            tenant.id,
            actor_membership_id=actor,
            key="publish-revalidation",
            name="Publish revalidation",
            graph=empty_graph,
        )
        definition_id = definition.id
        version_id = version.id

        # A partial draft is storable but not publishable.
        with pytest.raises(InvalidWorkflowInputError):
            await service.publish(tenant.id, definition_id, version_id, actor_membership_id=actor)

        await service.update_draft(
            tenant.id,
            definition_id,
            version_id,
            actor_membership_id=actor,
            graph=_graph(),
        )
        published = await service.publish(
            tenant.id, definition_id, version_id, actor_membership_id=actor
        )
        assert published.status == WorkflowVersionStatus.PUBLISHED


async def test_unknown_ids_are_not_found(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    actor = await _owner(tenants, tenant)
    async with auth_session_factory() as session:
        service = _service(session)
        with pytest.raises(WorkflowNotFoundError):
            await service.get_definition(tenant.id, uuid4())
        with pytest.raises(WorkflowNotFoundError):
            await service.publish(tenant.id, uuid4(), uuid4(), actor_membership_id=actor)
