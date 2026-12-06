"""FastAPI application factory and default ASGI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from apps.api.routers import health
from apps.api.settings import Settings
from backend.shared.database.engine import create_database_engine
from backend.shared.database.health import DatabaseProbe, ReadinessProbe

API_VERSION = "0.1.0"

# Interactive docs are development conveniences, never production surface.
DOCS_ENVIRONMENTS = frozenset({"local", "test", "ci"})


def create_app(
    *,
    settings: Settings | None = None,
    readiness_probe: ReadinessProbe | None = None,
) -> FastAPI:
    """Build an application instance.

    Tests inject ``readiness_probe`` so no database is required. In production
    the probe is backed by the engine created here and disposed on shutdown.
    """
    resolved_settings = settings or Settings()

    engine: AsyncEngine | None = None
    if readiness_probe is None:
        engine = create_database_engine(resolved_settings.database_url)
        readiness_probe = DatabaseProbe(engine)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if engine is not None:
                await engine.dispose()

    expose_docs = resolved_settings.environment in DOCS_ENVIRONMENTS
    app = FastAPI(
        title="ClientFlow API",
        version=API_VERSION,
        docs_url="/docs" if expose_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.readiness_probe = readiness_probe
    app.include_router(health.router)
    return app


app = create_app()
