"""Shared test fixtures. Synthetic values only; no database is required."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.main import create_app
from apps.api.settings import Settings

TEST_DATABASE_URL = (
    "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test"
)


class StubReadinessProbe:
    """Deterministic readiness probe controlled by the test."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    async def check(self) -> None:
        self.calls += 1
        if self.fail:
            raise ConnectionError("simulated dependency outage")


def build_app(probe: StubReadinessProbe) -> FastAPI:
    """Create the ASGI app with test settings and an injected probe."""
    settings = Settings(
        environment="test",
        database_url=TEST_DATABASE_URL,
        _env_file=None,
    )
    return create_app(settings=settings, readiness_probe=probe)


@pytest.fixture
def readiness_probe() -> StubReadinessProbe:
    return StubReadinessProbe()


@pytest.fixture
async def client(readiness_probe: StubReadinessProbe) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=build_app(readiness_probe))
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client
