"""FastAPI application factory and default ASGI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.api.auth_wiring import build_identity_provider
from apps.api.problems import ApiProblem, api_problem_handler
from apps.api.routers import auth, health, tenant
from apps.api.settings import Settings
from backend.identity.auth.contracts import IdentityProviderPort
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.shared.database.health import DatabaseProbe, ReadinessProbe

API_VERSION = "0.1.0"

# Interactive docs are development conveniences, never production surface.
DOCS_ENVIRONMENTS = frozenset({"local", "test", "ci"})


def create_app(
    *,
    settings: Settings | None = None,
    readiness_probe: ReadinessProbe | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    identity_provider: IdentityProviderPort | None = None,
) -> FastAPI:
    """Build an application instance.

    Tests inject the readiness probe, session factory and provider so no
    external service is required. In deployment the engine created here backs
    both the probe and request sessions and is disposed on shutdown.
    """
    resolved_settings = settings or Settings()

    engine: AsyncEngine | None = None
    if readiness_probe is None:
        engine = create_database_engine(resolved_settings.database_url)
        readiness_probe = DatabaseProbe(engine)
        if session_factory is None:
            session_factory = create_session_factory(engine)

    provider = identity_provider or build_identity_provider(resolved_settings)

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
    app.state.session_factory = session_factory
    app.state.identity_provider = provider
    app.add_exception_handler(ApiProblem, api_problem_handler)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(tenant.router)
    return app


app = create_app()
