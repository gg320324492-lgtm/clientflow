"""Test-only tenant-owned resource API for cross-tenant isolation tests (CF-014).

The in-memory ``WidgetStore`` imitates a product module whose rows carry a
``tenant_id``. Routes use the real FastAPI dependency stack (``require_permission``
and ``AuthorizationService.require_object``) so the suite exercises the same
authorization path a shipped endpoint uses.

Endpoints intentionally mirror the operations a customer-facing resource
supports: read, update, delete, list and export. Every operation must scope by
the server-derived tenant context; request input can never widen that scope.
"""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.dependencies import require_csrf, require_permission
from apps.api.main import create_app
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.identity.auth.contracts import ResolvedSession
from backend.identity.authorization.errors import ObjectNotFoundError
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from tests.conftest import StubReadinessProbe

REDIRECT_URI = "https://api.test/auth/callback"

_LEAD_READ = require_permission(Permission.LEAD_READ)
_LEAD_WRITE = require_permission(Permission.LEAD_WRITE)
_LEAD_DELETE = require_permission(Permission.LEAD_DELETE)

# Sensitive actions used by the QA matrix (SEC-TEN-003/004). They are
# permission probes: role escalation must fail before any side effect.
_CREDENTIAL_MANAGE = require_permission(Permission.CREDENTIAL_MANAGE)
_INTEGRATION_MANAGE = require_permission(Permission.INTEGRATION_MANAGE)
_OPERATION_RETRY = require_permission(Permission.OPERATION_RETRY)
_WORKFLOW_PUBLISH = require_permission(Permission.WORKFLOW_PUBLISH)


@dataclass(frozen=True, slots=True)
class SyntheticProject:
    """Tenant-owned parent resource used for indirect relationship checks."""

    project_id: UUID
    tenant_id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class SyntheticWidget:
    """Tenant-owned child resource with a secret marker for leak assertions."""

    widget_id: UUID
    tenant_id: UUID
    project_id: UUID
    name: str
    secret: str


class WidgetStore:
    """In-memory resource store; one instance per test for isolation."""

    def __init__(self) -> None:
        self.projects: dict[UUID, SyntheticProject] = {}
        self.widgets: dict[UUID, SyntheticWidget] = {}

    def create_project(self, *, tenant_id: UUID, name: str) -> SyntheticProject:
        project = SyntheticProject(project_id=uuid4(), tenant_id=tenant_id, name=name)
        self.projects[project.project_id] = project
        return project

    def create_widget(
        self,
        *,
        tenant_id: UUID,
        project_id: UUID,
        name: str,
        secret: str,
    ) -> SyntheticWidget:
        widget = SyntheticWidget(
            widget_id=uuid4(),
            tenant_id=tenant_id,
            project_id=project_id,
            name=name,
            secret=secret,
        )
        self.widgets[widget.widget_id] = widget
        return widget

    def widgets_for(self, tenant_id: UUID) -> list[SyntheticWidget]:
        return [widget for widget in self.widgets.values() if widget.tenant_id == tenant_id]


class WidgetPatch(BaseModel):
    """Mutable widget fields.

    ``tenant_id`` and ``role`` are deliberately absent: sending them has no
    effect. A project reference is accepted because linking is a real product
    operation, and it must stay inside the current tenant.
    """

    name: str | None = None
    project_id: UUID | None = None


def _not_found() -> ApiProblem:
    return ApiProblem(status_code=404, code="object_not_found", detail="Resource not found.")


def _widget_not_found() -> ApiProblem:
    return ApiProblem(status_code=404, code="widget_not_found", detail="Widget not found.")


def _project_not_found() -> ApiProblem:
    return ApiProblem(
        status_code=404,
        code="project_not_found",
        detail="Project not found.",
    )


def _widget_payload(widget: SyntheticWidget) -> dict[str, str]:
    return {
        "widget_id": str(widget.widget_id),
        "project_id": str(widget.project_id),
        "tenant_id": str(widget.tenant_id),
        "name": widget.name,
        "secret": widget.secret,
    }


def build_widget_router(store: WidgetStore) -> APIRouter:
    """Build routes bound to one store instance."""
    router = APIRouter(tags=["test-support"], include_in_schema=False)

    def _require_widget(authz: AuthorizationService, widget_id: UUID) -> SyntheticWidget:
        """Load a widget and hide cross-tenant rows behind a 404."""
        widget = store.widgets.get(widget_id)
        if widget is None:
            raise _widget_not_found()
        try:
            authz.require_object(widget)
        except ObjectNotFoundError:
            raise _widget_not_found() from None
        return widget

    def _require_project(authz: AuthorizationService, project_id: UUID) -> SyntheticProject:
        project = store.projects.get(project_id)
        if project is None:
            raise _project_not_found()
        try:
            authz.require_object(project)
        except ObjectNotFoundError:
            raise _project_not_found() from None
        return project

    @router.get("/test-support/widgets")
    async def list_widgets(
        authz: Annotated[AuthorizationService, Depends(_LEAD_READ)],
    ) -> dict[str, object]:
        """List only widgets inside the server-derived tenant."""
        context = authz.context
        widgets = store.widgets_for(context.tenant_id)
        return {
            "tenant_id": str(context.tenant_id),
            "widgets": [_widget_payload(widget) for widget in widgets],
        }

    @router.get("/test-support/widgets/export")
    async def export_widgets(
        authz: Annotated[AuthorizationService, Depends(_LEAD_READ)],
    ) -> dict[str, object]:
        """Export only widgets inside the server-derived tenant."""
        context = authz.context
        widgets = store.widgets_for(context.tenant_id)
        return {
            "tenant_id": str(context.tenant_id),
            "count": len(widgets),
            "rows": [
                {"widget_id": str(widget.widget_id), "name": widget.name, "secret": widget.secret}
                for widget in widgets
            ],
        }

    @router.get("/test-support/widgets/{widget_id}")
    async def read_widget(
        widget_id: UUID,
        authz: Annotated[AuthorizationService, Depends(_LEAD_READ)],
    ) -> dict[str, str]:
        """Read one widget; a foreign widget answers exactly like a missing one."""
        return _widget_payload(_require_widget(authz, widget_id))

    @router.patch("/test-support/widgets/{widget_id}")
    async def update_widget(
        widget_id: UUID,
        payload: WidgetPatch,
        authz: Annotated[AuthorizationService, Depends(_LEAD_WRITE)],
        _resolved: Annotated[ResolvedSession, Depends(require_csrf)],
    ) -> dict[str, str]:
        """Update mutable fields without ever changing tenant ownership."""
        widget = _require_widget(authz, widget_id)
        project_id = widget.project_id
        if payload.project_id is not None:
            project = _require_project(authz, payload.project_id)
            project_id = project.project_id
        updated = SyntheticWidget(
            widget_id=widget.widget_id,
            tenant_id=widget.tenant_id,
            project_id=project_id,
            name=payload.name if payload.name is not None else widget.name,
            secret=widget.secret,
        )
        store.widgets[widget.widget_id] = updated
        return _widget_payload(updated)

    @router.delete("/test-support/widgets/{widget_id}", status_code=204)
    async def delete_widget(
        widget_id: UUID,
        authz: Annotated[AuthorizationService, Depends(_LEAD_DELETE)],
        _resolved: Annotated[ResolvedSession, Depends(require_csrf)],
    ) -> None:
        """Delete one widget after tenant scope and role permission checks."""
        widget = store.widgets.get(widget_id)
        if widget is None:
            raise _widget_not_found()
        try:
            authz.require_object_permission(widget, Permission.LEAD_DELETE)
        except ObjectNotFoundError:
            raise _widget_not_found() from None
        del store.widgets[widget_id]

    @router.get("/test-support/projects/{project_id}/widgets/{widget_id}")
    async def read_project_widget(
        project_id: UUID,
        widget_id: UUID,
        authz: Annotated[AuthorizationService, Depends(_LEAD_READ)],
    ) -> dict[str, str]:
        """Indirect access: both the parent and the child must be same-tenant."""
        _require_project(authz, project_id)
        widget = _require_widget(authz, widget_id)
        if widget.project_id != project_id:
            raise _widget_not_found()
        return _widget_payload(widget)

    @router.patch("/test-support/integration-credentials")
    async def update_integration_credentials(
        authz: Annotated[AuthorizationService, Depends(_CREDENTIAL_MANAGE)],
    ) -> dict[str, str]:
        """SEC-TEN-003: only Admin and Owner may rotate credentials."""
        return {"status": "updated", "tenant_id": str(authz.context.tenant_id)}

    @router.post("/test-support/operations/retry")
    async def retry_operation(
        authz: Annotated[AuthorizationService, Depends(_OPERATION_RETRY)],
    ) -> dict[str, str]:
        """SEC-TEN-004: Operator and above may retry a failed operation."""
        return {"status": "retried", "tenant_id": str(authz.context.tenant_id)}

    @router.post("/test-support/workflows/publish")
    async def publish_workflow(
        authz: Annotated[AuthorizationService, Depends(_WORKFLOW_PUBLISH)],
    ) -> dict[str, str]:
        """SEC-TEN-004: only Owner may publish a workflow."""
        return {"status": "published", "tenant_id": str(authz.context.tenant_id)}

    @router.post("/test-support/integrations/disconnect")
    async def disconnect_integration(
        authz: Annotated[AuthorizationService, Depends(_INTEGRATION_MANAGE)],
    ) -> dict[str, str]:
        """SEC-TEN-004: only Admin and Owner may disconnect an integration."""
        return {"status": "disconnected", "tenant_id": str(authz.context.tenant_id)}

    return router


def build_isolation_app(
    session_factory: async_sessionmaker[AsyncSession],
    store: WidgetStore,
) -> FastAPI:
    """Create the real API app plus the test-only widget surface."""
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    app = create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=session_factory,
    )
    app.include_router(build_widget_router(store))
    return app
