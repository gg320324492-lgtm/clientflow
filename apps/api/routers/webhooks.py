"""Inbound webhook ingress router (CF-021, CF-022, CF-023).

``POST /api/v1/webhooks/inbound/{endpoint_key}`` authenticates a delivery,
applies timestamp/replay checks and validates the payload schema. CF-022 then
commits the source event and its outbox row in one transaction; the ``202`` is
returned only after that durable commit succeeds.

CF-023 makes the commit idempotent: a stable source event identity is required
(``422`` when absent), a repeat with the same fingerprint returns ``200`` with
the existing event reference, and a changed fingerprint returns ``409`` without
creating anything. Event deduplication never resolves contacts or merges
enquiries; those stay separate operations.

Not implemented here by design: lead inbox reads (CF-024), worker execution
(M4) and endpoint lifecycle management (CF-105).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from apps.api.problems import ApiProblem
from backend.leads.intake.errors import (
    InvalidPayloadError,
    PayloadTooLargeError,
    UnknownEndpointError,
    UnsupportedMediaTypeError,
    WebhookIntakeError,
)
from backend.leads.intake.models import WebhookEndpoint
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    SourceEventWriter,
    SqlSourceEventWriter,
    fingerprint_payload,
)
from backend.leads.intake.repository import (
    SqlWebhookEndpointRepository,
    WebhookEndpointRepository,
)
from backend.leads.intake.service import WebhookIntakeService
from backend.shared.http import (
    InvalidContentLengthError,
    RequestBodyTooLargeError,
    read_limited_body,
)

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


async def get_webhook_event_writer(
    request: Request,
) -> AsyncIterator[SourceEventWriter]:
    """Use an injected writer when present, else a request-scoped session.

    The writer owns the ingest transaction: it commits the source event and its
    outbox row together. The route must not acknowledge before it returns.
    """
    override = getattr(request.app.state, "webhook_event_writer", None)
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
        yield SqlSourceEventWriter(session)
    finally:
        await session.close()


def get_webhook_intake_service(request: Request) -> WebhookIntakeService:
    service: WebhookIntakeService = request.app.state.webhook_intake_service
    return service


async def _read_limited_body(request: Request, limit: int) -> bytes:
    """Stream the body while refusing to buffer more than ``limit`` bytes.

    The streaming implementation lives in :mod:`backend.shared.http` so the
    lead-intake and provider-webhook ingress cannot drift (CF-183).
    """
    try:
        return await read_limited_body(request, limit)
    except RequestBodyTooLargeError as exc:
        raise PayloadTooLargeError() from exc
    except InvalidContentLengthError as exc:
        raise InvalidPayloadError("A valid Content-Length is required.") from exc


def _require_json_content_type(request: Request) -> None:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != JSON_MEDIA_TYPE:
        raise UnsupportedMediaTypeError()


@router.post("/api/v1/webhooks/inbound/{endpoint_key}", status_code=202)
async def receive_inbound_webhook(
    endpoint_key: str,
    request: Request,
    response: Response,
    repository: Annotated[
        WebhookEndpointRepository,
        Depends(get_webhook_endpoint_repository),
    ],
    service: Annotated[WebhookIntakeService, Depends(get_webhook_intake_service)],
    writer: Annotated[SourceEventWriter, Depends(get_webhook_event_writer)],
) -> dict[str, object]:
    """Accept one authenticated inbound delivery after a durable commit."""
    settings = request.app.state.settings
    request_id = request.headers.get("X-Request-ID")
    correlation_id = request.headers.get("X-Correlation-ID")
    try:
        if not endpoint_key or len(endpoint_key) > MAX_ENDPOINT_KEY_LENGTH:
            raise UnknownEndpointError()
        try:
            endpoint: WebhookEndpoint | None = await repository.find_active(endpoint_key)
        except SQLAlchemyError as exc:
            raise ApiProblem(
                status_code=503,
                code="database_unavailable",
                detail="The database is not available.",
            ) from exc
        if endpoint is None:
            raise UnknownEndpointError()

        await service.enforce_rate_limit(endpoint)
        _require_json_content_type(request)
        raw_body = await _read_limited_body(request, settings.webhook_max_payload_bytes)
        service.authenticate(endpoint, raw_body=raw_body, headers=request.headers)
        event = service.parse_payload(raw_body)
        identity = service.require_source_event_identity(
            endpoint,
            event,
            headers=request.headers,
        )
        recorded = await writer.record_accepted(
            AcceptedSourceEvent(
                tenant_id=endpoint.tenant_id,
                endpoint_id=endpoint.id,
                source=endpoint.source,
                payload_hash=fingerprint_payload(raw_body),
                idempotency_key=identity,
                source_event_id=event.event_id,
                identity_mode=endpoint.idempotency_mode.value,
                request_id=request_id,
                correlation_id=correlation_id,
                inbound=event,
                workflow_definition_id=endpoint.workflow_definition_id,
            )
        )
    except WebhookIntakeError as exc:
        raise ApiProblem(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        ) from exc

    # A replay is a successful duplicate, not a new acceptance: the contract
    # returns 200 and the existing event reference without side effects.
    response.status_code = 200 if recorded.duplicate else 202
    payload: dict[str, object] = {
        "status": "already_accepted" if recorded.duplicate else "accepted",
        "duplicate": recorded.duplicate,
        "endpoint_key": endpoint.endpoint_key,
        "event_id": str(recorded.event_id),
    }
    if recorded.source_event_id is not None:
        payload["source_event_id"] = recorded.source_event_id
    if recorded.lead_id is not None:
        payload["lead_id"] = str(recorded.lead_id)
    if request_id:
        payload["request_id"] = request_id
    return payload
