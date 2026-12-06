"""Readiness against a real PostgreSQL instance.

The test skips when no database is reachable, so the default suite stays
database-free. Start Compose to run it:

    docker compose -f infra/compose/docker-compose.yml up -d postgres
    uv run pytest -m integration
"""

import pytest
from httpx import ASGITransport, AsyncClient

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.shared.database.engine import create_database_engine
from backend.shared.database.health import DatabaseProbe

pytestmark = pytest.mark.integration


async def test_readiness_reports_ready_against_real_postgres() -> None:
    settings = Settings(_env_file=None)
    engine = create_database_engine(settings.database_url)
    probe = DatabaseProbe(engine)
    try:
        try:
            await probe.check()
        except Exception:
            pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

        app = create_app(settings=settings, readiness_probe=probe)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/health/ready")

        assert response.status_code == 200
        assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
    finally:
        await engine.dispose()
