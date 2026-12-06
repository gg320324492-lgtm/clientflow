"""Inbound webhook ingress router (CF-021).

``POST /api/v1/webhooks/inbound/{endpoint_key}`` authenticates a delivery,
applies timestamp/replay checks and validates the payload schema. It returns
``202 Accepted`` with the resolved source event identity when one is available.

Not implemented here by design: event persistence, deduplication/conflict
semantics (CF-023), lead inbox reads (CF-024) and endpoint lifecycle
management (CF-105).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from apps.api.problems import ApiProblem
from backend.leads.intake.errors import (
    InvalidPayloadError,
    PayloadTooLargeError,
    UnknownEndpointError,
    UnsupportedMediaTypeError,
    WebhookIntakeError,
)
from backend.leads.intake.models import WebhookEndpoint
from backend.leads.intake.repository import (
    SqlWebhookEndpointRepository,
    WebhookEndpointRepository,
)
from backend.leads.intake.service import WebhookIntakeService

router = APIRouter(tags=["webhooks"])

MAX_ENDPOINT_KEY_LENGTH = 64
JSON_MEDIA_TYPE = "application/json"


async def get_webhook_endpoint_repository(
    request: Request,
) -> AsyncIterator[WebhookEndpointRepository]:
    """Use an injected repository when present, else a request-scoped session.

    The injected form lets ingress tests run without a database; production
    always takes the SQLAlchemy branch.
    """
    override = getattr(request.app.state, "webhook_endpoint_repository", None)
    if override is not None:
        yield override
        return

    factory = request.app.state.session_factory
    if factory is None:
        raise ApiProblem(
            status_code=503,
            code="database_unavailable",
            detail="The database is not configured.",
        )
    session = factory()
    try:
        yield SqlWebhookEndpointRepository(session)
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


def get_webhook_intake_service(request: Request) -> WebhookIntakeService:
    service: WebhookIntakeService = request.app.state.webhook_intake_service
    return service


async def _read_limited_body(request: Request, limit: int) -> bytes:
    """Stream the body while refusing to buffer more than ``limit`` bytes."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise PayloadTooLargeError()
        except ValueError as exc:
            raise InvalidPayloadError("A valid Content-Length is required.") from exc

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise PayloadTooLargeError()
    return bytes(body)


def _require_json_content_type(request: Request) -> None:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != JSON_MEDIA_TYPE:
        raise UnsupportedMediaTypeError()


@router.post("/api/v1/webhooks/inbound/{endpoint_key}", status_code=202)
async def receive_inbound_webhook(
    endpoint_key: str,
    request: Request,
    repository: Annotated[
        WebhookEndpointRepository,
        Depends(get_webhook_endpoint_repository),
    ],
    service: Annotated[WebhookIntakeService, Depends(get_webhook_intake_service)],
) -> dict[str, object]:
    """Accept one authenticated inbound delivery."""
    settings = request.app.state.settings
    try:
        if not endpoint_key or len(endpoint_key) > MAX_ENDPOINT_KEY_LENGTH:
            raise UnknownEndpointError()
        endpoint: WebhookEndpoint | None = await repository.find_active(endpoint_key)
        if endpoint is None:
            raise UnknownEndpointError()

        service.enforce_rate_limit(endpoint)
        _require_json_content_type(request)
        raw_body = await _read_limited_body(request, settings.webhook_max_payload_bytes)
        service.authenticate(endpoint, raw_body=raw_body, headers=request.headers)
        event = service.parse_payload(raw_body)
        source_event_id = service.source_event_identity(
            endpoint,
            event,
            headers=request.headers,
        )
    except WebhookIntakeError as exc:
        raise ApiProblem(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        ) from exc

    response: dict[str, object] = {
        "status": "accepted",
        "endpoint_key": endpoint.endpoint_key,
    }
    if source_event_id is not None:
        response["source_event_id"] = source_event_id
    request_id = request.headers.get("X-Request-ID")
    if request_id:
        response["request_id"] = request_id
    return response
