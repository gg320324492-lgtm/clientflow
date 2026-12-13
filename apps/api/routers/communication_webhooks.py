"""Provider webhook ingress and public unsubscribe endpoints (CF-108).

Two unauthenticated-by-session surfaces live here:

``POST /api/v1/webhooks/email/{provider}``
    HMAC-authenticated, replay-protected provider delivery ingress. The tenant
    is resolved from server-side provider configuration, never from the body.
    A new, committed event answers ``202``; a duplicate answers ``200`` and is
    not reprocessed; the same event id with different content answers ``409``.

``GET|POST /api/v1/unsubscribe/{token}``
    Opaque, single-use token consumption. A successful consumption appends the
    UNSUBSCRIBED suppression in the same transaction. Both methods consume the
    token: the GET form is what a mail client follows when a person clicks the
    link, and it must have the legal effect of unsubscribing. The response
    never contains the token, the recipient or an internal id.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session
from apps.api.problems import problem_response
from backend.communication.providers import normalize_supported_provider
from backend.communication.unsubscribe import (
    UnsubscribeOutcome,
    UnsubscribeResult,
    consume_unsubscribe_link,
)
from backend.communication.webhooks import (
    EmailWebhookService,
    RejectingWebhookConfigResolver,
    WebhookIngestOutcome,
    WebhookIngressError,
    WebhookUnauthorizedError,
)
from backend.shared.http import (
    InvalidContentLengthError,
    RequestBodyTooLargeError,
    read_limited_body,
)
from backend.shared.security.rate_limit import FixedWindowRateLimiter

router = APIRouter(tags=["communication-webhooks"])

NO_STORE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
}


def build_default_email_webhook_service() -> EmailWebhookService:
    """Build the fail-closed default: no provider is configured."""

    return EmailWebhookService(config_resolver=RejectingWebhookConfigResolver())


def get_email_webhook_service(request: Request) -> EmailWebhookService:
    """Use the app-injected service when present, else the reject-all default."""

    service = getattr(request.app.state, "email_webhook_service", None)
    if isinstance(service, EmailWebhookService):
        return service
    return build_default_email_webhook_service()


def _client_ip(request: Request) -> str:
    """Return the peer address, or a stable placeholder when unknown."""

    client = request.client
    return client.host if client is not None else "unknown"


def _rate_limiter(request: Request) -> FixedWindowRateLimiter | None:
    limiter = getattr(request.app.state, "communication_webhook_rate_limiter", None)
    return limiter if isinstance(limiter, FixedWindowRateLimiter) else None


def _ingress_problem(request: Request, *, status_code: int, code: str, detail: str) -> JSONResponse:
    return problem_response(
        status_code=status_code,
        code=code,
        detail=detail,
        request_id=getattr(request.state, "request_id", None)
        or request.headers.get("X-Request-ID"),
    )


@router.post("/api/v1/webhooks/email/{provider}")
async def receive_email_webhook(
    provider: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    service: Annotated[EmailWebhookService, Depends(get_email_webhook_service)],
) -> JSONResponse:
    """Authenticate and durably store one provider delivery.

    Resource limits run before the body is read (CF-183, CF-181 M1):

    * the provider segment is checked against the same whitelist the service
      and the database enforce, so an unknown provider costs no body read;
    * a fixed-window limiter keyed by provider and client IP returns ``429``
      before buffering a potentially hostile body;
    * the body is streamed and capped at ``webhook_max_payload_bytes``; an
      oversized delivery is rejected with ``413`` before signature work begins.

    A rejected request never echoes the secret, signature, payload or tenant.
    """

    normalized = normalize_supported_provider(provider)
    if normalized is None:
        unauthorized = WebhookUnauthorizedError()
        return _ingress_problem(
            request,
            status_code=unauthorized.status_code,
            code=unauthorized.code,
            detail=unauthorized.detail,
        )

    limiter = _rate_limiter(request)
    if limiter is not None and not limiter.allow(
        f"communication-webhook:{normalized}:{_client_ip(request)}"
    ):
        return _ingress_problem(
            request,
            status_code=429,
            code="webhook_rate_limited",
            detail="Too many webhook deliveries. Retry later.",
        )

    settings = request.app.state.settings
    try:
        raw_body = await read_limited_body(request, settings.webhook_max_payload_bytes)
    except RequestBodyTooLargeError:
        return _ingress_problem(
            request,
            status_code=413,
            code="webhook_payload_too_large",
            detail="The webhook payload is too large.",
        )
    except InvalidContentLengthError:
        return _ingress_problem(
            request,
            status_code=400,
            code="webhook_payload_invalid",
            detail="A valid Content-Length is required.",
        )

    try:
        result = await service.ingest(
            session,
            provider=normalized,
            raw_body=raw_body,
            headers=request.headers,
        )
    except WebhookIngressError as exc:
        return _ingress_problem(
            request,
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        )

    status_code = 202 if result.outcome is WebhookIngestOutcome.ACCEPTED else 200
    return JSONResponse(
        status_code=status_code,
        content={"status": result.outcome.value},
        headers=NO_STORE_HEADERS,
    )


_UNSUBSCRIBE_STATUS: dict[UnsubscribeOutcome, int] = {
    UnsubscribeOutcome.UNSUBSCRIBED: 200,
    UnsubscribeOutcome.ALREADY_USED: 409,
    UnsubscribeOutcome.INVALID: 410,
}

_PAGE_TEXT: dict[UnsubscribeOutcome, tuple[str, str]] = {
    UnsubscribeOutcome.UNSUBSCRIBED: (
        "You have been unsubscribed",
        "This address will no longer receive marketing email from this sender.",
    ),
    UnsubscribeOutcome.ALREADY_USED: (
        "This link has already been used",
        "This address is already unsubscribed. No further action is needed.",
    ),
    UnsubscribeOutcome.INVALID: (
        "This link is not valid",
        "The unsubscribe link is invalid or has expired.",
    ),
}


def render_unsubscribe_page(result: UnsubscribeResult) -> str:
    """Render a minimal, self-contained page with no secret material."""

    title, body = _PAGE_TEXT[result.outcome]
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex">'
        f"<title>{title}</title></head>"
        '<body style="font-family:system-ui,sans-serif;margin:3rem auto;max-width:32rem;'
        'padding:0 1rem;line-height:1.5;color:#1f2937">'
        f'<h1 style="font-size:1.5rem">{title}</h1><p>{body}</p>'
        "</body></html>"
    )


@router.get("/api/v1/unsubscribe/{token}", response_class=HTMLResponse)
async def unsubscribe_page(
    token: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> HTMLResponse:
    """Consume a link and render a status page without echoing any secret."""

    result = await consume_unsubscribe_link(session, token=token)
    return HTMLResponse(
        content=render_unsubscribe_page(result),
        status_code=_UNSUBSCRIBE_STATUS[result.outcome],
        headers=NO_STORE_HEADERS,
    )


@router.post("/api/v1/unsubscribe/{token}")
async def unsubscribe_action(
    token: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> JSONResponse:
    """Consume a link and return a status-only JSON body."""

    result = await consume_unsubscribe_link(session, token=token)
    return JSONResponse(
        status_code=_UNSUBSCRIBE_STATUS[result.outcome],
        content={"status": result.outcome.value},
        headers=NO_STORE_HEADERS,
    )
