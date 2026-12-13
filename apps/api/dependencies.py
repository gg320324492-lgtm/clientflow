"""FastAPI dependencies for database sessions and authenticated requests."""

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.identity.auth.contracts import ResolvedSession
from backend.identity.auth.service import AuthenticationService
from backend.identity.authorization.errors import PermissionDeniedError
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.tenant.context import (
    TenantAccessDeniedError,
    TenantContext,
    TenantSelectionRequiredError,
)
from backend.identity.tenant.service import TenantContextService
from backend.shared.security.tokens import constant_time_compare, hash_token


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield one database session per request and roll back on failure."""
    factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if factory is None:
        raise ApiProblem(
            status_code=503,
            code="database_unavailable",
            detail="The database is not configured.",
        )
    session = factory()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


def get_auth_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthenticationService:
    settings: Settings = request.app.state.settings
    return AuthenticationService(
        db,
        absolute_ttl=timedelta(seconds=settings.session_absolute_ttl_seconds),
        idle_ttl=timedelta(seconds=settings.session_idle_ttl_seconds),
    )


async def get_current_session(
    request: Request,
    service: Annotated[AuthenticationService, Depends(get_auth_service)],
) -> ResolvedSession:
    """Resolve the opaque session cookie into a live session or return 401."""
    settings: Settings = request.app.state.settings
    raw_token = request.cookies.get(settings.effective_session_cookie_name)
    if not raw_token:
        raise ApiProblem(
            status_code=401,
            code="authentication_required",
            detail="A valid session is required.",
        )
    resolved = await service.resolve(raw_token)
    if resolved is None:
        raise ApiProblem(
            status_code=401,
            code="authentication_required",
            detail="A valid session is required.",
        )
    return resolved


async def require_csrf(
    request: Request,
    resolved: Annotated[ResolvedSession, Depends(get_current_session)],
) -> ResolvedSession:
    """Double-submit CSRF check bound to the server-side session."""
    settings: Settings = request.app.state.settings
    header_token = request.headers.get("X-CSRF-Token")
    cookie_token = request.cookies.get(settings.effective_csrf_cookie_name)
    if (
        not header_token
        or not cookie_token
        or not constant_time_compare(header_token, cookie_token)
    ):
        raise ApiProblem(
            status_code=403,
            code="csrf_failed",
            detail="The CSRF token is missing or invalid.",
        )
    if not constant_time_compare(hash_token(header_token), resolved.session.csrf_hash):
        raise ApiProblem(
            status_code=403,
            code="csrf_failed",
            detail="The CSRF token is missing or invalid.",
        )
    return resolved


def get_tenant_context_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> TenantContextService:
    """Build the tenant-context service against the request transaction."""
    return TenantContextService(db)


async def get_current_tenant(
    request: Request,
    resolved: Annotated[ResolvedSession, Depends(get_current_session)],
    service: Annotated[TenantContextService, Depends(get_tenant_context_service)],
) -> TenantContext:
    """Resolve tenant scope from the session only; request input is ignored."""
    try:
        context = await service.resolve(
            resolved.user.id,
            resolved.session.selected_membership_id,
        )
    except TenantSelectionRequiredError:
        raise ApiProblem(
            status_code=409,
            code="tenant_selection_required",
            detail="An explicit tenant selection is required.",
        ) from None
    except TenantAccessDeniedError:
        raise ApiProblem(
            status_code=403,
            code="tenant_access_denied",
            detail="No active tenant membership is available.",
        ) from None
    # M9: the access log includes tenant_id once an authenticated context
    # exists. It is server-derived and never read from the request.
    request.state.tenant_id = str(context.tenant_id)
    return context


def get_authorization_service(
    context: Annotated[TenantContext, Depends(get_current_tenant)],
) -> AuthorizationService:
    """Build authorization from the server-derived tenant context only."""
    return AuthorizationService(context)


def require_permission(
    permission: Permission,
) -> Callable[..., Awaitable[AuthorizationService]]:
    """Create a dependency that enforces one role permission.

    The returned dependency resolves the tenant context from the session and
    maps a domain permission failure to ``403 permission_denied``.
    """

    async def dependency(
        service: Annotated[AuthorizationService, Depends(get_authorization_service)],
    ) -> AuthorizationService:
        try:
            service.require_permission(permission)
        except PermissionDeniedError:
            raise ApiProblem(
                status_code=403,
                code="permission_denied",
                detail=f"The {permission.value} permission is required.",
            ) from None
        return service

    dependency.__name__ = f"require_{permission.name.lower()}"
    return dependency
