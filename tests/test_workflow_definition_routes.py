"""Route contracts for workflow definition/version management (CF-040).

The real service runs against the in-memory repository at the dependency
boundary, so permissions, response models and RFC 7807 mapping are exercised
without a database. The validate route is checked to persist nothing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.workflows import get_workflow_definition_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.tests.fakes import FakeWorkflowRepository
from tests.conftest import csrf_client, install_csrf_session

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole, tenant_id: UUID = TENANT_ID) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _graph(node_id: str = "trigger") -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [{"id": node_id, "type": "InboundWebhookTrigger", "version": 1}],
        "edges": [],
    }


def _build_app(
    repository: FakeWorkflowRepository,
    role: MembershipRole,
    *,
    tenant_id: UUID = TENANT_ID,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = WorkflowDefinitionService(repository, clock=lambda: BASE_TIME)
    app.dependency_overrides[get_workflow_definition_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role, tenant_id)
    )
    install_csrf_session(app)
    return app


def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app)


async def test_admin_creates_and_reads_definition_and_versions() -> None:
    repository = FakeWorkflowRepository()
    app = _build_app(repository, MembershipRole.ADMIN)

    async with _client(app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
        listed = await client.get("/api/v1/workflows")
        fetched = await client.get(f"/api/v1/workflows/{created.json()['id']}")
        versions = await client.get(f"/api/v1/workflows/{created.json()['id']}/versions")
        version = await client.get(
            f"/api/v1/workflows/{created.json()['id']}/versions/"
            f"{created.json()['versions'][0]['id']}"
        )

    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "draft"
    assert body["active_version_id"] is None
    assert body["versions"][0]["version_number"] == 1
    assert body["versions"][0]["status"] == "draft"
    assert body["active_version"] is None

    assert listed.status_code == 200
    assert [item["key"] for item in listed.json()] == ["lead-followup"]
    assert fetched.status_code == 200
    assert len(fetched.json()["versions"]) == 1
    assert versions.status_code == 200
    assert versions.json()[0]["node_count"] == 1
    assert version.status_code == 200
    assert version.json()["graph"] == _graph()


async def test_viewer_reads_but_cannot_manage_or_publish() -> None:
    repository = FakeWorkflowRepository()
    admin_app = _build_app(repository, MembershipRole.ADMIN)
    async with _client(admin_app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
    workflow_id = created.json()["id"]

    viewer_app = _build_app(repository, MembershipRole.VIEWER)
    async with _client(viewer_app) as client:
        read = await client.get(f"/api/v1/workflows/{workflow_id}")
        create = await client.post(
            "/api/v1/workflows",
            json={"key": "other", "name": "Other", "graph": _graph()},
        )
        publish = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/"
            f"{created.json()['versions'][0]['id']}/publish"
        )

    assert read.status_code == 200
    assert create.status_code == 403
    assert publish.status_code == 403


async def test_admin_cannot_publish_but_owner_can() -> None:
    repository = FakeWorkflowRepository()
    admin_app = _build_app(repository, MembershipRole.ADMIN)
    async with _client(admin_app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
    workflow_id = created.json()["id"]
    version_id = created.json()["versions"][0]["id"]

    async with _client(admin_app) as client:
        denied = await client.post(f"/api/v1/workflows/{workflow_id}/versions/{version_id}/publish")

    owner_app = _build_app(repository, MembershipRole.OWNER)
    async with _client(owner_app) as client:
        published = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}/publish"
        )
        detail = await client.get(f"/api/v1/workflows/{workflow_id}")

    assert denied.status_code == 403
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert published.json()["published_at"] is not None
    assert detail.json()["status"] == "active"
    assert detail.json()["active_version_id"] == version_id


async def test_validate_is_a_dry_run_and_rejects_unpublishable_graphs() -> None:
    repository = FakeWorkflowRepository()
    app = _build_app(repository, MembershipRole.ADMIN)
    async with _client(app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
    workflow_id = created.json()["id"]
    versions_before = len(repository.versions)

    empty = {"schema_version": 1, "nodes": [], "edges": []}
    async with _client(app) as client:
        valid = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/validate",
            json={"graph": _graph("node-x")},
        )
        invalid = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/validate",
            json={"graph": empty, "require_nodes": True},
        )
        malformed = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/validate",
            json={"graph": {"schema_version": 99, "nodes": [], "edges": []}},
        )

    assert valid.status_code == 200
    assert valid.json()["valid"] is True
    assert valid.json()["node_count"] == 1
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "workflow_input_invalid"
    assert malformed.status_code == 422
    assert len(repository.versions) == versions_before


async def test_create_draft_then_publish_then_republish_conflict() -> None:
    repository = FakeWorkflowRepository()
    owner_app = _build_app(repository, MembershipRole.OWNER)
    async with _client(owner_app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
        workflow_id = created.json()["id"]
        first_id = created.json()["versions"][0]["id"]
        await client.post(f"/api/v1/workflows/{workflow_id}/versions/{first_id}/publish")
        draft = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions",
            json={"graph": _graph("v2")},
        )
        second_publish = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/{draft.json()['id']}/publish"
        )
        republish = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/{first_id}/publish"
        )
        detail = await client.get(f"/api/v1/workflows/{workflow_id}")

    assert draft.status_code == 201
    assert draft.json()["version_number"] == 2
    assert second_publish.status_code == 200
    assert republish.status_code == 409
    assert republish.json()["code"] == "published_version_immutable"
    assert detail.json()["active_version_id"] == draft.json()["id"]
    assert [item["version_number"] for item in detail.json()["versions"]] == [1, 2]


async def test_rollback_points_at_earlier_published_version() -> None:
    repository = FakeWorkflowRepository()
    owner_app = _build_app(repository, MembershipRole.OWNER)
    async with _client(owner_app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
        workflow_id = created.json()["id"]
        first_id = created.json()["versions"][0]["id"]
        await client.post(f"/api/v1/workflows/{workflow_id}/versions/{first_id}/publish")
        draft = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions",
            json={"graph": _graph("v2")},
        )
        await client.post(f"/api/v1/workflows/{workflow_id}/versions/{draft.json()['id']}/publish")
        rolled = await client.post(
            f"/api/v1/workflows/{workflow_id}/rollback",
            json={"target_version_id": first_id},
        )

    assert rolled.status_code == 200
    assert rolled.json()["active_version_id"] == first_id
    assert [item["status"] for item in rolled.json()["versions"]] == [
        "published",
        "published",
    ]


async def test_cross_tenant_reads_are_not_found() -> None:
    repository = FakeWorkflowRepository()
    admin_app = _build_app(repository, MembershipRole.ADMIN)
    async with _client(admin_app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Lead follow-up", "graph": _graph()},
        )
    workflow_id = created.json()["id"]

    other_app = _build_app(repository, MembershipRole.OWNER, tenant_id=OTHER_TENANT_ID)
    async with _client(other_app) as client:
        listed = await client.get("/api/v1/workflows")
        fetched = await client.get(f"/api/v1/workflows/{workflow_id}")
        rolled = await client.post(
            f"/api/v1/workflows/{workflow_id}/rollback",
            json={"target_version_id": created.json()["versions"][0]["id"]},
        )

    assert listed.json() == []
    assert fetched.status_code == 404
    assert fetched.json()["code"] == "workflow_not_found"
    assert rolled.status_code == 404


async def test_invalid_request_bodies_and_duplicate_keys() -> None:
    repository = FakeWorkflowRepository()
    app = _build_app(repository, MembershipRole.ADMIN)

    async with _client(app) as client:
        duplicate_first = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "First", "graph": _graph()},
        )
        duplicate = await client.post(
            "/api/v1/workflows",
            json={"key": "lead-followup", "name": "Second", "graph": _graph()},
        )
        bad_graph = await client.post(
            "/api/v1/workflows",
            json={
                "key": "other",
                "name": "Other",
                "graph": {"schema_version": 1, "nodes": "nope", "edges": []},
            },
        )
        bad_key = await client.post(
            "/api/v1/workflows",
            json={"key": "Bad Key", "name": "Other", "graph": _graph()},
        )
        missing = await client.post(
            f"/api/v1/workflows/{UUID(int=9)}/versions",
            json={},
        )

    assert duplicate_first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "workflow_key_conflict"
    assert bad_graph.status_code == 422
    assert bad_key.status_code == 422
    assert missing.status_code == 404


async def test_node_registry_route_is_typed_read_only_metadata() -> None:
    repository = FakeWorkflowRepository()
    app = _build_app(repository, MembershipRole.VIEWER)

    async with _client(app) as client:
        response = await client.get("/api/v1/workflows/node-registry")

    assert response.status_code == 200
    body = response.json()
    assert body["registry_version"] == 1
    assert body["trigger_type"] == "InboundWebhookTrigger"
    assert set(body["approved_node_types"]) == {
        "Validate",
        "Normalize",
        "ResolveContact",
        "Qualify",
        "HumanReview",
        "CRMUpsert",
        "SendEmail",
        "WaitUntil",
        "StopCondition",
    }
    assert "Notify" not in {node["type"] for node in body["nodes"]}
    wait_until = next(node for node in body["nodes"] if node["type"] == "WaitUntil")
    assert wait_until["durability"] == "durable"
    assert "due_field" in wait_until["config_schema"]["properties"]
    trigger = next(node for node in body["nodes"] if node["type"] == "InboundWebhookTrigger")
    assert trigger["editable"] is False
    # The read route persists nothing and exposes no credential material.
    assert not repository.definitions


async def test_registry_rejects_unknown_node_on_create_and_validate() -> None:
    repository = FakeWorkflowRepository()
    app = _build_app(repository, MembershipRole.ADMIN)
    unknown = {
        "schema_version": 1,
        "nodes": [{"id": "n", "type": "Notify", "version": 1}],
        "edges": [],
    }

    async with _client(app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "bad-node", "name": "Bad node", "graph": unknown},
        )
    assert created.status_code == 422
    assert not repository.definitions

    async with _client(app) as client:
        valid = await client.post(
            "/api/v1/workflows",
            json={"key": "good-node", "name": "Good node", "graph": _graph()},
        )
        rejected = await client.post(
            f"/api/v1/workflows/{valid.json()['id']}/versions/validate",
            json={"graph": unknown},
        )
    assert rejected.status_code == 422


async def test_update_draft_saves_edits_and_keeps_published_rows_frozen() -> None:
    repository = FakeWorkflowRepository()
    admin_app = _build_app(repository, MembershipRole.ADMIN)

    async with _client(admin_app) as client:
        created = await client.post(
            "/api/v1/workflows",
            json={"key": "editable-draft", "name": "Editable draft", "graph": _graph()},
        )
        workflow_id = created.json()["id"]
        version_id = created.json()["versions"][0]["id"]

        updated = await client.put(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}",
            json={"graph": _graph("edited-trigger")},
        )
        missing_graph = await client.put(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}",
            json={},
        )

    assert updated.status_code == 200
    assert updated.json()["graph"] == _graph("edited-trigger")
    assert updated.json()["status"] == "draft"
    assert missing_graph.status_code == 422

    viewer_app = _build_app(repository, MembershipRole.VIEWER)
    async with _client(viewer_app) as client:
        denied = await client.put(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}",
            json={"graph": _graph("viewer-edit")},
        )
    assert denied.status_code == 403

    owner_app = _build_app(repository, MembershipRole.OWNER)
    async with _client(owner_app) as client:
        published = await client.post(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}/publish"
        )
        frozen = await client.put(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}",
            json={"graph": _graph("after-publish")},
        )

    assert published.status_code == 200
    assert frozen.status_code == 409
    assert frozen.json()["code"] == "published_version_immutable"
