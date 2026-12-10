"""Route contracts for the CF-143 candidate endpoint.

The runtime service runs against the in-memory repository; the contact reader is
a stub, so these tests prove the route only ever asks for the ids the step
stored and never widens the read to the rest of the tenant. The real
tenant-scoped SQL read is covered by ``test_step_candidates_integration.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.runs import get_step_candidate_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.contacts.summaries import ContactSummary
from backend.workflows.definitions.models import WorkflowVersion, WorkflowVersionStatus
from backend.workflows.runtime.candidates import StepCandidateService
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRunState
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.tests.fakes import FakeRuntimeRepository

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)

CANDIDATE_A = uuid4()
CANDIDATE_B = uuid4()


class StubReadinessProbe:
    async def check(self) -> None:
        return None


class StubContactReader:
    """Return fixed summaries only for the ids the route actually requests."""

    def __init__(self, summaries: dict[UUID, ContactSummary]) -> None:
        self._summaries = summaries
        self.requested: list[tuple[UUID, tuple[UUID, ...]]] = []

    async def list_summaries(
        self,
        *,
        tenant_id: UUID,
        contact_ids: tuple[UUID, ...],
    ) -> list[ContactSummary]:
        self.requested.append((tenant_id, tuple(contact_ids)))
        return [
            self._summaries[contact_id]
            for contact_id in contact_ids
            if contact_id in self._summaries
        ]


def _context(role: MembershipRole, tenant_id: UUID = TENANT_ID) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _version(tenant_id: UUID = TENANT_ID) -> WorkflowVersion:
    return WorkflowVersion(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=uuid4(),
        version_number=1,
        graph_json={"schema_version": 1, "nodes": [], "edges": []},
        checksum="a" * 64,
        status=WorkflowVersionStatus.PUBLISHED,
    )


def _service(repository: FakeRuntimeRepository) -> WorkflowRuntimeService:
    return WorkflowRuntimeService(
        repository,
        clock=lambda: BASE_TIME,
        correlation_id_factory=lambda: "corr-1",
    )


def _build_app(
    candidate_service: StepCandidateService,
    role: MembershipRole,
    *,
    tenant_id: UUID = TENANT_ID,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    app.dependency_overrides[get_step_candidate_service] = lambda: candidate_service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role, tenant_id)
    )
    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _parked_step(
    service: WorkflowRuntimeService,
    repository: FakeRuntimeRepository,
    *,
    tenant_id: UUID = TENANT_ID,
    summary: dict[str, object],
    node_type: str = "ResolveContact",
) -> tuple[UUID, UUID]:
    version = _version(tenant_id)
    repository.versions[version.id] = version
    run = await service.create_run(
        tenant_id,
        workflow_version_id=version.id,
        request_id="req-1",
        input_summary={"lead_ref": "lead-1"},
    )
    await service.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(
        tenant_id,
        run.id,
        node_id="resolve",
        node_type=node_type,
        input_summary={"email": "shared@example.test"},
    )
    await service.begin_step_attempt(tenant_id, step.id)
    await service.finish_step_attempt(
        tenant_id,
        step.id,
        outcome=WorkflowStepRunState.NEEDS_REVIEW,
        output_summary=summary,
    )
    return run.id, step.id


def _candidate_summary(count: int = 2, truncated: bool = False) -> dict[str, object]:
    ids = [CANDIDATE_A, CANDIDATE_B][:count]
    return {
        "contact_id": None,
        "confidence": 0.0,
        "ambiguous": True,
        "candidate_contact_ids": ",".join(str(item) for item in ids),
        "candidate_count": count,
        "candidates_truncated": truncated,
    }


async def test_operator_reads_candidate_identities() -> None:
    repository = FakeRuntimeRepository()
    service = _service(repository)
    run_id, step_id = await _parked_step(service, repository, summary=_candidate_summary())
    reader = StubContactReader(
        {
            CANDIDATE_A: ContactSummary(CANDIDATE_A, "Ada Lovelace", "Analytical Engines"),
            CANDIDATE_B: ContactSummary(CANDIDATE_B, "Grace Hopper", None),
        }
    )
    candidate_service = StepCandidateService(service, reader)
    app = _build_app(candidate_service, MembershipRole.OPERATOR)

    async with _client(app) as client:
        response = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}/candidates")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "candidates": [
            {
                "id": str(CANDIDATE_A),
                "display_name": "Ada Lovelace",
                "company": "Analytical Engines",
            },
            {"id": str(CANDIDATE_B), "display_name": "Grace Hopper", "company": None},
        ],
        "candidate_count": 2,
        "candidates_truncated": False,
    }
    # Only the ids the step stored were requested, under the caller's tenant.
    assert reader.requested == [(TENANT_ID, (CANDIDATE_A, CANDIDATE_B))]
    # The response carries no email/phone field.
    assert set(body["candidates"][0]) == {"id", "display_name", "company"}


async def test_viewer_without_review_resolve_is_denied() -> None:
    repository = FakeRuntimeRepository()
    service = _service(repository)
    run_id, step_id = await _parked_step(service, repository, summary=_candidate_summary())
    reader = StubContactReader({})
    app = _build_app(StepCandidateService(service, reader), MembershipRole.VIEWER)

    async with _client(app) as client:
        response = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}/candidates")

    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    assert reader.requested == []


async def test_non_candidate_step_returns_an_empty_list() -> None:
    repository = FakeRuntimeRepository()
    service = _service(repository)
    run_id, step_id = await _parked_step(
        service,
        repository,
        summary={"contact_id": None, "ambiguous": False},
        node_type="HumanReview",
    )
    reader = StubContactReader({})
    app = _build_app(StepCandidateService(service, reader), MembershipRole.OPERATOR)

    async with _client(app) as client:
        response = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}/candidates")

    assert response.status_code == 200
    body = response.json()
    assert body["candidates"] == []
    assert body["candidate_count"] == 0
    assert body["candidates_truncated"] is False
    # A step with no candidates never touches the contact tables.
    assert reader.requested == []


async def test_step_from_another_run_is_not_found() -> None:
    repository = FakeRuntimeRepository()
    service = _service(repository)
    first_run, _ = await _parked_step(service, repository, summary=_candidate_summary())
    _, other_step = await _parked_step(service, repository, summary=_candidate_summary())
    reader = StubContactReader({})
    app = _build_app(StepCandidateService(service, reader), MembershipRole.OPERATOR)

    async with _client(app) as client:
        response = await client.get(f"/api/v1/runs/{first_run}/steps/{other_step}/candidates")

    assert response.status_code == 404
    assert reader.requested == []


async def test_step_from_another_tenant_is_not_found() -> None:
    other_repository = FakeRuntimeRepository()
    other_service = _service(other_repository)
    other_run, other_step = await _parked_step(
        other_service,
        other_repository,
        tenant_id=OTHER_TENANT_ID,
        summary=_candidate_summary(),
    )
    # The candidate service is built on the *other* tenant's runtime but the
    # request is authenticated against TENANT_ID; the run lookup must fail.
    reader = StubContactReader({})
    app = _build_app(
        StepCandidateService(other_service, reader),
        MembershipRole.OPERATOR,
        tenant_id=TENANT_ID,
    )

    async with _client(app) as client:
        response = await client.get(f"/api/v1/runs/{other_run}/steps/{other_step}/candidates")

    assert response.status_code == 404
    assert reader.requested == []


async def test_truncated_candidates_report_the_true_total() -> None:
    repository = FakeRuntimeRepository()
    service = _service(repository)
    summary = _candidate_summary(count=2, truncated=True)
    summary["candidate_count"] = 15
    run_id, step_id = await _parked_step(service, repository, summary=summary)
    reader = StubContactReader(
        {
            CANDIDATE_A: ContactSummary(CANDIDATE_A, "Ada Lovelace", None),
            CANDIDATE_B: ContactSummary(CANDIDATE_B, "Grace Hopper", None),
        }
    )
    app = _build_app(StepCandidateService(service, reader), MembershipRole.OPERATOR)

    async with _client(app) as client:
        response = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}/candidates")

    assert response.status_code == 200
    body = response.json()
    assert len(body["candidates"]) == 2
    assert body["candidate_count"] == 15
    assert body["candidates_truncated"] is True
