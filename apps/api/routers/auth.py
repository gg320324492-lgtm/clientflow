"""Authentication and session endpoints (CF-011).

The API never accepts tenant identity from request input. These endpoints
authenticate a user and manage the server-side session only; tenant context
(CF-012) and authorization (CF-013) are deliberately out of scope.
"""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from apps.api.auth_cookies import (
    clear_session_cookies,
    clear_transient_cookies,
    set_issued_session_cookies,
    set_transient_cookies,
)
from apps.api.dependencies import get_auth_service, get_current_session, require_csrf
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.identity.auth.audit import log_auth_event
from backend.identity.auth.contracts import (
    AccountDisabledError,
    EmailNotVerifiedError,
    IdentityClaimsError,
    IdentityConflictError,
    IdentityProviderPort,
    ResolvedSession,
    RevocationReason,
)
from backend.identity.auth.provider import ProviderError
from backend.identity.auth.service import AuthenticationService
from backend.shared.security.rate_limit import FixedWindowRateLimiter
from backend.shared.security.tokens import (
    InvalidStateError,
    constant_time_compare,
    generate_pkce_pair,
    generate_state_nonce,
    sign_state,
    verify_state,
)

router = APIRouter(tags=["auth"])


class UserResponse(BaseModel):
    """Authenticated application user (no tenant or membership data)."""

    id: UUID
    email: str
    display_name: str | None


class SessionResponse(BaseModel):
    """Client-visible session lifetimes (absolute and idle)."""

    expires_at: datetime
    idle_expires_at: datetime


class MeResponse(BaseModel):
    """Current user and session summary."""

    user: UserResponse
    session: SessionResponse


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _provider(request: Request) -> IdentityProviderPort:
    provider: IdentityProviderPort = request.app.state.identity_provider
    return provider


def _state_secret(settings: Settings) -> bytes:
    return settings.session_secret.get_secret_value().encode("utf-8")


def _request_id(request: Request) -> str | None:
    return request.headers.get("X-Request-ID")


def _client_ip(request: Request) -> str:
    """Return the peer address for rate-limit keying.

    ``request.client`` is the direct peer. When the API sits behind a reverse
    proxy, that proxy must be the one to normalize ``X-Forwarded-For``; trusting
    the header here would let a client pick its own bucket.
    """
    client = request.client
    return client.host if client is not None else "unknown"


def _enforce_auth_rate_limit(request: Request, *, route: str) -> None:
    """Apply the process-local fixed-window budget for a sign-in route (CF-180).

    The limiter is process-local, so with more than one API replica each
    replica enforces its own budget. That is acceptable for the single-instance
    pilot; cross-instance limits require shared state.
    """
    limiter: FixedWindowRateLimiter | None = request.app.state.auth_rate_limiter
    if limiter is None:
        return
    if limiter.allow(f"{_client_ip(request)}:{route}"):
        return
    log_auth_event(
        event=f"{route}_rate_limited",
        route=route,
        outcome="rate_limited",
        request_id=_request_id(request),
    )
    raise ApiProblem(
        status_code=429,
        code="rate_limited",
        detail="Too many sign-in attempts. Try again later.",
    )


@router.get("/auth/login", summary="Start the identity-provider sign-in flow")
async def login(request: Request) -> RedirectResponse:
    """Redirect to WorkOS AuthKit with signed state and a PKCE challenge."""
    settings = _settings(request)
    provider = _provider(request)
    _enforce_auth_rate_limit(request, route="login")

    now = int(datetime.now(UTC).timestamp())
    state = sign_state(
        _state_secret(settings),
        nonce=generate_state_nonce(),
        issued_at=now,
        redirect_uri=settings.workos_redirect_uri,
    )
    verifier, challenge = generate_pkce_pair()
    authorization_url = provider.authorization_url(
        state=state,
        redirect_uri=settings.workos_redirect_uri,
        code_challenge=challenge,
    )

    response = RedirectResponse(authorization_url, status_code=303)
    set_transient_cookies(response, state=state, verifier=verifier, settings=settings)
    log_auth_event(
        event="login_started",
        route="login",
        outcome="redirect",
        request_id=_request_id(request),
    )
    return response


@router.get("/auth/callback", summary="Complete the identity-provider sign-in flow")
async def callback(
    request: Request,
    service: Annotated[AuthenticationService, Depends(get_auth_service)],
) -> RedirectResponse:
    """Verify state, exchange the code and issue a server-side session."""
    settings = _settings(request)
    provider = _provider(request)
    _enforce_auth_rate_limit(request, route="callback")
    request_id = _request_id(request)

    def _reject(reason: str) -> None:
        log_auth_event(
            event="callback_rejected",
            route="callback",
            outcome="rejected",
            reason=reason,
            request_id=request_id,
        )

    code = request.query_params.get("code")
    state = request.query_params.get("state")
    state_cookie = request.cookies.get(settings.auth_state_cookie_name)
    verifier = request.cookies.get(settings.pkce_cookie_name)
    if (
        not code
        or not state
        or not state_cookie
        or not verifier
        or not constant_time_compare(state, state_cookie)
    ):
        _reject("auth_state_invalid")
        raise ApiProblem(
            status_code=400,
            code="auth_state_invalid",
            detail="The authentication state is missing or invalid.",
        )

    try:
        verify_state(
            _state_secret(settings),
            state,
            now=int(datetime.now(UTC).timestamp()),
            max_age_seconds=settings.auth_state_ttl_seconds,
            expected_redirect_uri=settings.workos_redirect_uri,
        )
    except InvalidStateError as exc:
        _reject("auth_state_invalid")
        raise ApiProblem(
            status_code=400,
            code="auth_state_invalid",
            detail="The authentication state is missing or invalid.",
        ) from exc

    try:
        identity = await provider.exchange_code(
            code=code,
            redirect_uri=settings.workos_redirect_uri,
            code_verifier=verifier,
        )
    except IdentityClaimsError as exc:
        _reject("invalid_identity_claims")
        raise ApiProblem(
            status_code=400,
            code="invalid_identity_claims",
            detail="The identity provider returned unusable claims.",
        ) from exc
    except ProviderError as exc:
        _reject("identity_provider_error")
        raise ApiProblem(
            status_code=502,
            code="identity_provider_error",
            detail="The identity provider could not complete the sign-in.",
        ) from exc

    try:
        issued = await service.login_from_identity(identity)
    except IdentityClaimsError as exc:
        _reject("invalid_identity_claims")
        raise ApiProblem(
            status_code=400,
            code="invalid_identity_claims",
            detail="The identity provider returned unusable claims.",
        ) from exc
    except AccountDisabledError as exc:
        _reject("account_disabled")
        raise ApiProblem(
            status_code=403,
            code="account_disabled",
            detail="This account is disabled.",
        ) from exc
    except EmailNotVerifiedError as exc:
        _reject("email_not_verified")
        raise ApiProblem(
            status_code=403,
            code="email_not_verified",
            detail="The identity provider has not verified this email address.",
        ) from exc
    except IdentityConflictError as exc:
        _reject("identity_conflict")
        raise ApiProblem(
            status_code=409,
            code="identity_conflict",
            detail="This identity conflicts with an existing account.",
        ) from exc

    response = RedirectResponse(settings.auth_success_redirect_url, status_code=303)
    set_issued_session_cookies(response, issued, settings)
    clear_transient_cookies(response, settings)
    log_auth_event(
        event="callback_succeeded",
        route="callback",
        outcome="authenticated",
        request_id=request_id,
    )
    return response


@router.post("/auth/logout", status_code=204, summary="Revoke the current session")
async def logout(
    request: Request,
    resolved: Annotated[ResolvedSession, Depends(require_csrf)],
    service: Annotated[AuthenticationService, Depends(get_auth_service)],
) -> Response:
    """Revoke the server-side session and clear both cookies."""
    settings = _settings(request)
    await service.revoke(resolved.session.id, reason=RevocationReason.LOGOUT)
    response = Response(status_code=204)
    clear_session_cookies(response, settings)
    return response


@router.get("/auth/me", response_model=MeResponse, summary="Current user and session")
async def me(
    resolved: Annotated[ResolvedSession, Depends(get_current_session)],
) -> MeResponse:
    """Return the authenticated user and session expiry. No tenant context."""
    return MeResponse(
        user=UserResponse(
            id=resolved.user.id,
            email=resolved.user.email,
            display_name=resolved.user.display_name,
        ),
        session=SessionResponse(
            expires_at=resolved.session.absolute_expires_at,
            idle_expires_at=resolved.session.idle_expires_at,
        ),
    )
