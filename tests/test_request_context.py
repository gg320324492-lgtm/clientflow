"""Request correlation and structured access logging (M9).

These are unit-level ASGI tests: no database is required. They prove the
contracts an operator relies on:

* a safe inbound ``X-Request-ID`` is reused; a missing or malformed one is
  replaced with a generated id;
* the same id appears in the response header, the ``problem+json`` error body
  and the access log line;
* the log line carries method/path/status/duration and the tenant id once a
  context exists;
* cookies, authorization and CSRF headers never reach the log;
* health probes are DEBUG noise, not INFO.
"""

from __future__ import annotations

import json
import logging
import re
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from apps.api.main import create_app
from apps.api.problems import ApiProblem
from apps.api.request_context import (
    REQUEST_ID_HEADER,
    RequestContextMiddleware,
    request_id_from_scope,
)
from apps.api.settings import Settings
from backend.shared.logging import ACCESS_LOGGER_NAME, JsonLogFormatter
from tests.conftest import StubReadinessProbe

pytestmark = pytest.mark.security

_GENERATED_ID = re.compile(r"[0-9a-f]{32}")


def _access_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == ACCESS_LOGGER_NAME and getattr(record, "event", None) == "http_request"
    ]


def _payload(record: logging.LogRecord) -> dict[str, object]:
    return json.loads(JsonLogFormatter().format(record))


async def test_valid_inbound_request_id_is_reused(client, caplog) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER_NAME)

    response = await client.get(
        "/missing",
        headers={REQUEST_ID_HEADER: "pilot-trace-42"},
    )

    assert response.status_code == 404
    assert response.headers[REQUEST_ID_HEADER] == "pilot-trace-42"
    record = _access_records(caplog)[-1]
    assert record.request_id == "pilot-trace-42"


async def test_missing_or_malformed_request_id_is_generated(client, caplog) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER_NAME)

    missing = await client.get("/missing")
    malformed = await client.get("/missing", headers={REQUEST_ID_HEADER: "bad id!"})

    assert _GENERATED_ID.fullmatch(missing.headers[REQUEST_ID_HEADER])
    assert _GENERATED_ID.fullmatch(malformed.headers[REQUEST_ID_HEADER])
    assert malformed.headers[REQUEST_ID_HEADER] != "bad id!"


async def test_error_payload_contains_the_same_request_id() -> None:
    app = create_app(
        settings=Settings(environment="test", _env_file=None),
        readiness_probe=StubReadinessProbe(),
    )

    @app.get("/_test/problem")
    async def problem() -> None:
        raise ApiProblem(status_code=418, code="teapot", detail="Synthetic failure.")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as http_client:
        response = await http_client.get(
            "/_test/problem",
            headers={REQUEST_ID_HEADER: "trace-error-1"},
        )

    assert response.status_code == 418
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["request_id"] == response.headers[REQUEST_ID_HEADER]
    assert response.json()["request_id"] == "trace-error-1"


async def test_access_line_has_duration_status_and_no_sensitive_input(client, caplog) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER_NAME)

    await client.get(
        "/missing?token=query-secret",
        headers={
            "Authorization": "Bearer super-secret-token",
            "Cookie": "cf_session=cookie-secret",
            "X-CSRF-Token": "csrf-secret",
        },
    )

    payload = _payload(_access_records(caplog)[-1])
    assert payload["event"] == "http_request"
    assert payload["method"] == "GET"
    assert payload["path"] == "/missing"
    assert payload["status"] == 404
    assert isinstance(payload["duration_ms"], float)
    assert "request_id" in payload
    # Query string, headers and cookies are never read for logging.
    rendered = json.dumps(payload)
    for secret in ("query-secret", "super-secret-token", "cookie-secret", "csrf-secret"):
        assert secret not in rendered


async def test_tenant_id_is_logged_when_a_context_was_resolved(caplog) -> None:
    tenant_id = uuid4()
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/scoped")
    async def scoped(request: Request) -> dict[str, str]:
        request.state.tenant_id = str(tenant_id)
        return {"request_id": request_id_from_scope(request.scope) or ""}

    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER_NAME)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as http_client:
        await http_client.get("/scoped")

    payload = _payload(_access_records(caplog)[-1])
    assert payload["tenant_id"] == str(tenant_id)


async def test_health_probes_are_debug_only(client, caplog) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER_NAME)
    await client.get("/health/live")
    assert not _access_records(caplog)

    caplog.set_level(logging.DEBUG, logger=ACCESS_LOGGER_NAME)
    await client.get("/health/live")
    assert _access_records(caplog)[-1].status == 200


async def test_middleware_passes_non_http_scopes_through() -> None:
    """Lifespan and other non-HTTP scopes must not be logged or modified."""
    seen: list[str] = []

    async def downstream(scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        seen.append(scope["type"])

    await RequestContextMiddleware(downstream)({"type": "lifespan"}, None, None)  # type: ignore[arg-type]

    assert seen == ["lifespan"]


async def test_unsubscribe_token_is_redacted_from_the_access_log(caplog) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER_NAME)
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/api/v1/unsubscribe/{token}")
    async def unsubscribe(token: str) -> dict[str, str]:
        return {"token": token}

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as http_client:
        response = await http_client.get("/api/v1/unsubscribe/super-secret-token")

    assert response.status_code == 200
    payload = _payload(_access_records(caplog)[-1])
    assert payload["path"] == "/api/v1/unsubscribe/[redacted]"
    assert "super-secret-token" not in json.dumps(payload)
