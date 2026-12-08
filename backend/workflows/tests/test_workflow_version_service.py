"""Workflow definition/version service semantics (CF-040).

These are pure domain tests against an in-memory repository: no database and
no HTTP. They pin the invariants the API relies on:

* a logical workflow and its versions are separate records;
* publishing is one-way and never mutates published history;
* edits create a new draft version;
* rollback only repoints the definition at an earlier published version;
* every lookup is tenant-scoped;
* every configuration change appends an audit row.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.workflows.definitions.errors import (
    DuplicateWorkflowKeyError,
    InvalidRollbackTargetError,
    InvalidWorkflowInputError,
    PublishedVersionImmutableError,
    WorkflowNotFoundError,
    WorkflowVersionNotFoundError,
)
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAuditAction,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.nodes.validator import validate_registered_graph
from backend.workflows.tests.fakes import FakeWorkflowRepository

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _graph(node_id: str = "trigger") -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [{"id": node_id, "type": "InboundWebhookTrigger", "version": 1}],
        "edges": [],
    }


def _service(repository: FakeWorkflowRepository) -> WorkflowDefinitionService:
    return WorkflowDefinitionService(repository, clock=lambda: NOW)


async def _create(
    repository: FakeWorkflowRepository,
    tenant_id: UUID,
    *,
    key: str = "lead-followup",
    graph: dict[str, object] | None = None,
) -> tuple[WorkflowDefinition, WorkflowVersion]:
    return await _service(repository).create_workflow(
        tenant_id,
        actor_membership_id=None,
        key=key,
        name="Lead follow-up",
        graph=graph if graph is not None else _graph(),
    )


async def test_create_workflow_makes_logical_record_and_first_draft() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()

    definition, version = await _create(repository, tenant_id)

    assert definition.tenant_id == tenant_id
    assert definition.status == WorkflowDefinitionStatus.DRAFT
    assert definition.active_version_id is None
    assert version.workflow_id == definition.id
    assert version.version_number == 1
    assert version.status == WorkflowVersionStatus.DRAFT
    assert version.published_at is None
    assert len(version.checksum) == 64
    assert repository.audits[0].action == WorkflowDefinitionAuditAction.CREATED


async def test_duplicate_key_is_rejected_per_tenant_only() -> None:
    repository = FakeWorkflowRepository()
    tenant_a = uuid4()
    tenant_b = uuid4()
    await _create(repository, tenant_a, key="same-key")

    with pytest.raises(DuplicateWorkflowKeyError):
        await _create(repository, tenant_a, key="same-key")

    other, _ = await _create(repository, tenant_b, key="same-key")
    assert other.tenant_id == tenant_b


async def test_publish_sets_publication_fields_and_activates_version() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, version = await _create(repository, tenant_id)

    published = await _service(repository).publish(
        tenant_id, definition.id, version.id, actor_membership_id=None
    )

    assert published.status == WorkflowVersionStatus.PUBLISHED
    assert published.published_at == NOW
    assert definition.active_version_id == version.id
    assert definition.status == WorkflowDefinitionStatus.ACTIVE
    assert repository.audits[-1].action == WorkflowDefinitionAuditAction.PUBLISHED


async def test_published_version_cannot_be_republished_or_edited() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, version = await _create(repository, tenant_id)
    service = _service(repository)
    await service.publish(tenant_id, definition.id, version.id, actor_membership_id=None)
    published_at = version.published_at

    with pytest.raises(PublishedVersionImmutableError):
        await service.publish(tenant_id, definition.id, version.id, actor_membership_id=None)

    # A republish attempt must not rewrite the publication record.
    assert version.published_at == published_at
    assert version.status == WorkflowVersionStatus.PUBLISHED


async def test_edit_creates_new_draft_and_leaves_published_version_unchanged() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, first = await _create(repository, tenant_id)
    service = _service(repository)
    await service.publish(tenant_id, definition.id, first.id, actor_membership_id=None)
    original_graph = dict(first.graph_json)
    original_checksum = first.checksum

    draft = await service.create_draft(
        tenant_id,
        definition.id,
        actor_membership_id=None,
        graph=_graph("trigger-2"),
    )

    assert draft.version_number == 2
    assert draft.status == WorkflowVersionStatus.DRAFT
    assert first.status == WorkflowVersionStatus.PUBLISHED
    assert first.graph_json == original_graph
    assert first.checksum == original_checksum
    assert definition.active_version_id == first.id
    assert repository.audits[-1].action == WorkflowDefinitionAuditAction.DRAFT_CREATED


async def test_draft_without_graph_copies_latest_snapshot() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, first = await _create(repository, tenant_id)

    draft = await _service(repository).create_draft(
        tenant_id, definition.id, actor_membership_id=None
    )

    assert draft.graph_json == first.graph_json
    assert draft.checksum == first.checksum
    assert draft.id != first.id


async def test_rollback_repoints_definition_without_rewriting_history() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, first = await _create(repository, tenant_id)
    service = _service(repository)
    await service.publish(tenant_id, definition.id, first.id, actor_membership_id=None)
    second = await service.create_draft(
        tenant_id, definition.id, actor_membership_id=None, graph=_graph("v2")
    )
    await service.publish(tenant_id, definition.id, second.id, actor_membership_id=None)
    assert definition.active_version_id == second.id

    rolled = await service.rollback(tenant_id, definition.id, first.id, actor_membership_id=None)

    assert rolled.active_version_id == first.id
    assert first.status == WorkflowVersionStatus.PUBLISHED
    assert second.status == WorkflowVersionStatus.PUBLISHED
    assert [version.version_number for version in repository.versions.values()] == [1, 2]
    assert repository.audits[-1].action == WorkflowDefinitionAuditAction.ROLLED_BACK


async def test_rollback_cannot_target_a_draft() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, _ = await _create(repository, tenant_id)
    service = _service(repository)
    draft = await service.create_draft(tenant_id, definition.id, actor_membership_id=None)

    with pytest.raises(InvalidRollbackTargetError):
        await service.rollback(tenant_id, definition.id, draft.id, actor_membership_id=None)


async def test_publish_rejects_an_empty_scaffold() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    empty = {"schema_version": 1, "nodes": [], "edges": []}
    definition, version = await _create(repository, tenant_id, graph=empty)

    with pytest.raises(InvalidWorkflowInputError):
        await _service(repository).publish(
            tenant_id, definition.id, version.id, actor_membership_id=None
        )


async def test_cross_tenant_access_behaves_like_not_found() -> None:
    repository = FakeWorkflowRepository()
    tenant_a = uuid4()
    tenant_b = uuid4()
    definition, version = await _create(repository, tenant_a)
    service = _service(repository)

    with pytest.raises(WorkflowNotFoundError):
        await service.get_definition(tenant_b, definition.id)
    with pytest.raises(WorkflowNotFoundError):
        await service.list_versions(tenant_b, definition.id)
    with pytest.raises(WorkflowNotFoundError):
        await service.create_draft(tenant_b, definition.id, actor_membership_id=None)
    with pytest.raises(WorkflowVersionNotFoundError):
        await service.get_version(tenant_b, definition.id, version.id)
    with pytest.raises(WorkflowNotFoundError):
        await service.publish(tenant_b, definition.id, version.id, actor_membership_id=None)

    assert await service.list_definitions(tenant_b) == []


async def test_update_draft_replaces_graph_and_recomputes_checksum() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, version = await _create(repository, tenant_id)
    original_graph = version.graph_json
    original_checksum = version.checksum
    edited_graph = _graph("trigger-v2")

    updated = await _service(repository).update_draft(
        tenant_id,
        definition.id,
        version.id,
        actor_membership_id=None,
        graph=edited_graph,
    )

    assert updated.id == version.id
    assert updated.version_number == 1
    assert updated.status == WorkflowVersionStatus.DRAFT
    assert updated.graph_json == edited_graph
    assert updated.graph_json != original_graph
    assert updated.checksum != original_checksum
    assert updated.checksum == validate_registered_graph(edited_graph, require_nodes=False).checksum


async def test_update_draft_accepts_a_partial_draft_but_not_an_invalid_graph() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, version = await _create(repository, tenant_id)

    partial = {"schema_version": 1, "nodes": [], "edges": []}
    updated = await _service(repository).update_draft(
        tenant_id, definition.id, version.id, actor_membership_id=None, graph=partial
    )
    assert updated.graph_json == partial

    with pytest.raises(InvalidWorkflowInputError):
        await _service(repository).update_draft(
            tenant_id,
            definition.id,
            version.id,
            actor_membership_id=None,
            graph={"schema_version": 2, "nodes": [], "edges": []},
        )


async def test_update_draft_audits_every_edit() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, version = await _create(repository, tenant_id)
    service = _service(repository)

    await service.update_draft(
        tenant_id, definition.id, version.id, actor_membership_id=None, graph=_graph("a")
    )
    await service.update_draft(
        tenant_id, definition.id, version.id, actor_membership_id=None, graph=_graph("b")
    )

    updates = [
        audit
        for audit in repository.audits
        if audit.action == WorkflowDefinitionAuditAction.DRAFT_UPDATED
    ]
    assert len(updates) == 2
    assert all(audit.version_id == version.id for audit in updates)


async def test_update_draft_rejects_a_published_version() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    definition, version = await _create(repository, tenant_id)
    service = _service(repository)
    await service.publish(tenant_id, definition.id, version.id, actor_membership_id=None)

    with pytest.raises(PublishedVersionImmutableError):
        await service.update_draft(
            tenant_id,
            definition.id,
            version.id,
            actor_membership_id=None,
            graph=_graph("edited"),
        )


async def test_update_draft_is_tenant_and_workflow_scoped() -> None:
    repository = FakeWorkflowRepository()
    tenant_a = uuid4()
    tenant_b = uuid4()
    definition, version = await _create(repository, tenant_a)
    other_definition, _ = await _create(repository, tenant_a, key="other-workflow")
    service = _service(repository)

    with pytest.raises(WorkflowNotFoundError):
        await service.update_draft(
            tenant_b,
            definition.id,
            version.id,
            actor_membership_id=None,
            graph=_graph(),
        )
    with pytest.raises(WorkflowVersionNotFoundError):
        await service.update_draft(
            tenant_a,
            other_definition.id,
            version.id,
            actor_membership_id=None,
            graph=_graph(),
        )


async def test_invalid_key_name_and_graph_are_rejected() -> None:
    repository = FakeWorkflowRepository()
    tenant_id = uuid4()
    service = _service(repository)

    for key in ("", "Uppercase", "1leading", "has space", "a"):
        with pytest.raises(InvalidWorkflowInputError):
            await service.create_workflow(
                tenant_id,
                actor_membership_id=None,
                key=key,
                name="Name",
                graph=_graph(),
            )

    with pytest.raises(InvalidWorkflowInputError):
        await service.create_workflow(
            tenant_id,
            actor_membership_id=None,
            key="valid-key",
            name="   ",
            graph=_graph(),
        )

    with pytest.raises(InvalidWorkflowInputError):
        await service.create_workflow(
            tenant_id,
            actor_membership_id=None,
            key="valid-key",
            name="Name",
            graph={"schema_version": 2, "nodes": [], "edges": []},
        )
