"""Health endpoint contract and settings tests."""

import pytest
from httpx import AsyncClient

from apps.api.settings import Settings
from tests.conftest import StubReadinessProbe


async def test_liveness_reports_ok(client: AsyncClient) -> None:
    response = await client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readiness_reports_ready_when_dependencies_are_usable(
    client: AsyncClient, readiness_probe: StubReadinessProbe
) -> None:
    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
    assert readiness_probe.calls == 1


async def test_readiness_returns_503_problem_json_when_dependencies_fail(
    client: AsyncClient, readiness_probe: StubReadinessProbe
) -> None:
    readiness_probe.fail = True

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "status": "unavailable",
        "code": "dependency_unavailable",
        "detail": "A required dependency is unavailable.",
    }


async def test_openapi_is_available_outside_production(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == "ClientFlow API"


def test_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "ci")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://user:pass@db:5432/example")

    settings = Settings(_env_file=None)

    assert settings.environment == "ci"
    assert settings.database_url == "postgresql+asyncpg://user:pass@db:5432/example"
