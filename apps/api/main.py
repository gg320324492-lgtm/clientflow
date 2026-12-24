"""FastAPI application factory and default ASGI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.api.auth_wiring import build_identity_provider
from apps.api.problems import ApiProblem, api_problem_handler
from apps.api.request_context import RequestContextMiddleware
from apps.api.routers import (
    action_proposals,
    activity,
    assistant,
    auth,
    communication,
    communication_webhooks,
    crm_mappings,
    dsr,
    email_connections,
    follow_up,
    followup_stops,
    health,
    highlevel_connections,
    leads,
    onboarding,
    operations,
    ops,
    outbound_pause,
    overview,
    qualification_settings,
    review_queue,
    run_control,
    runs,
    runtime,
    team,
    tenant,
    webhook_endpoints,
    webhooks,
    workflows,
    workspace,
)
from apps.api.security_headers import SecurityHeadersMiddleware
from apps.api.settings import Settings
from backend.agent.actions.audit import SqlActionProposalAuditSink
from backend.agent.audit import InMemoryAgentAuditLog
from backend.agent.ports import DisabledAssistantProvider
from backend.identity.auth.contracts import IdentityProviderPort
from backend.integrations.contacts.mapping_registry import (
    DEFAULT_CONTACT_MAPPING_REGISTRY,
)
from backend.integrations.contacts.queries import CrmMappingQueryError
from backend.leads.intake.lifecycle import EndpointLifecycleError
from backend.leads.intake.replay import ReplayGuard
from backend.leads.intake.secrets import EnvironmentSigningSecretResolver
from backend.leads.intake.service import WebhookIntakeService
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.shared.database.health import DatabaseProbe, ReadinessProbe
from backend.shared.logging import configure_logging
from backend.shared.security.rate_limit import AsyncRateLimiter, build_rate_limiter
from backend.workflows.definitions.errors import WorkflowDefinitionError
from backend.workflows.operations.errors import OperationLedgerError
from backend.workflows.runtime.errors import WorkflowRuntimeError
from backend.workflows.stops.errors import FollowupStopError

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
    configure_logging()

    engine: AsyncEngine | None = None
    needs_shared_rate_limit_store = (
        resolved_settings.rate_limit_store == "postgres" and session_factory is None
    )
    if readiness_probe is None or needs_shared_rate_limit_store:
        engine = create_database_engine(resolved_settings.database_url)
        if readiness_probe is None:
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
    # M9: request id + one structured access line per request. Registered
    # first so it wraps every other middleware and response.
    app.add_middleware(RequestContextMiddleware)

    # CF-179: nosniff / frame-ancestors / Referrer-Policy on every response.
    # HSTS is tied to the Secure session cookie setting, which is mandatory in
    # staging and production and therefore means the origin is served over TLS.
    app.add_middleware(
        SecurityHeadersMiddleware,
        hsts=resolved_settings.session_cookie_secure,
    )
    app.state.readiness_probe = readiness_probe
    app.state.session_factory = session_factory
    # The read-only assistant fails closed until a provider adapter is wired.
    app.state.assistant_provider = DisabledAssistantProvider()
    app.state.assistant_audit = InMemoryAgentAuditLog()
    # CF-082: proposal lifecycle events are durable; the router binds the sink
    # to the request session and fails closed if this factory is absent.
    app.state.action_proposal_audit_factory = SqlActionProposalAuditSink
    app.state.identity_provider = provider

    def _build_limiter(
        *, enabled: bool, limit: int, window_seconds: int
    ) -> AsyncRateLimiter | None:
        if not enabled:
            return None
        return build_rate_limiter(
            store=resolved_settings.rate_limit_store,
            limit=limit,
            window_seconds=window_seconds,
            session_factory=session_factory,
            fail_open=resolved_settings.rate_limit_fail_open,
        )

    # CF-180/CF-205: sign-in budget, keyed per client IP and route.
    app.state.auth_rate_limiter = _build_limiter(
        enabled=resolved_settings.auth_rate_limit_enabled,
        limit=resolved_settings.auth_rate_limit_requests,
        window_seconds=resolved_settings.auth_rate_limit_window_seconds,
    )
    # CF-183/CF-205: provider-webhook budget, keyed per provider and IP.
    app.state.communication_webhook_rate_limiter = _build_limiter(
        enabled=resolved_settings.communication_webhook_rate_limit_enabled,
        limit=resolved_settings.communication_webhook_rate_limit_requests,
        window_seconds=resolved_settings.communication_webhook_rate_limit_window_seconds,
    )
    secret_box = webhook_endpoints.build_secret_box(resolved_settings)
    app.state.webhook_secret_box = secret_box
    app.state.webhook_intake_service = WebhookIntakeService(
        signing_secrets=EnvironmentSigningSecretResolver(),
        replay_guard=ReplayGuard(
            ttl_seconds=resolved_settings.webhook_replay_cache_ttl_seconds,
        ),
        rate_limiter=_build_limiter(
            enabled=resolved_settings.webhook_rate_limit_enabled,
            limit=resolved_settings.webhook_rate_limit_requests,
            window_seconds=resolved_settings.webhook_rate_limit_window_seconds,
        ),
        timestamp_tolerance=timedelta(
            seconds=resolved_settings.webhook_timestamp_tolerance_seconds,
        ),
        secret_box=secret_box,
    )
    app.state.highlevel_token_box = highlevel_connections.build_connection_secret_box(
        resolved_settings
    )
    app.state.email_credential_box = email_connections.build_email_credential_secret_box(
        resolved_settings
    )
    app.state.contact_mapping_registry = DEFAULT_CONTACT_MAPPING_REGISTRY
    app.add_exception_handler(ApiProblem, api_problem_handler)
    app.add_exception_handler(
        EndpointLifecycleError,
        webhook_endpoints.endpoint_lifecycle_problem_handler,
    )
    app.add_exception_handler(
        highlevel_connections.ConnectionLifecycleError,
        highlevel_connections.highlevel_connection_problem_handler,
    )
    app.add_exception_handler(
        email_connections.EmailConnectionLifecycleError,
        email_connections.email_connection_problem_handler,
    )
    app.add_exception_handler(
        OperationLedgerError,
        operations.operation_ledger_problem_handler,
    )
    app.add_exception_handler(
        CrmMappingQueryError,
        crm_mappings.crm_mapping_problem_handler,
    )
    app.add_exception_handler(
        WorkflowDefinitionError,
        workflows.workflow_problem_handler,
    )
    app.add_exception_handler(
        WorkflowRuntimeError,
        runs.runtime_problem_handler,
    )
    app.add_exception_handler(
        FollowupStopError,
        followup_stops.followup_stop_problem_handler,
    )
    app.include_router(health.router)
    app.include_router(ops.router)
    app.include_router(auth.router)
    app.include_router(tenant.router)
    app.include_router(team.router)
    app.include_router(webhooks.router)
    app.include_router(leads.router)
    app.include_router(webhook_endpoints.router)
    app.include_router(highlevel_connections.router)
    app.include_router(email_connections.router)
    app.include_router(followup_stops.router)
    app.include_router(follow_up.router)
    app.include_router(qualification_settings.router)
    app.include_router(workspace.router)
    app.include_router(communication.router)
    app.include_router(communication_webhooks.router)
    app.include_router(crm_mappings.router)
    app.include_router(review_queue.router)
    app.include_router(operations.router)
    app.include_router(workflows.router)
    app.include_router(runs.router)
    app.include_router(run_control.router)
    app.include_router(activity.router)
    app.include_router(assistant.router)
    app.include_router(action_proposals.router)
    app.include_router(runtime.router)
    app.include_router(onboarding.router)
    app.include_router(overview.router)
    app.include_router(outbound_pause.router)
    app.include_router(dsr.router)
    return app


app = create_app()
