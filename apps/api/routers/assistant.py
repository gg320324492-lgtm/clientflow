"""Read-only assistant query API (CF-080).

One endpoint, one capability: answer a question about stored leads,
qualification records and workflow runs using the fixed read-only toolset.

* tenant scope always comes from the server-derived ``TenantContext``;
* the request body has no tenant field and no tool selector, so request input
  cannot widen scope or add tools;
* when no provider is configured the endpoint fails closed with
  ``assistant_disabled`` instead of fabricating an answer.

This router exposes no confirmation, proposal or write endpoint.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.agent.audit import AgentAuditSink
from backend.agent.conversation.models import AssistantAnswer
from backend.agent.conversation.service import AssistantService
from backend.agent.errors import (
    AgentDisabledError,
    AgentError,
    AgentPlanRejectedError,
    AgentTimeoutError,
)
from backend.agent.ports import MAX_QUESTION_LENGTH, AssistantProviderPort
from backend.agent.tools.base import AssistantToolContext
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.domain.detail import (
    LeadActivityCursorCodec,
    LeadDetailService,
    SqlLeadDetailRepository,
)
from backend.leads.domain.inbox import (
    LeadInboxCursorCodec,
    LeadInboxService,
    SqlLeadInboxRepository,
)
from backend.leads.qualification.repository import SqlLeadExtractionResultRepository
from backend.leads.qualification.routing_repository import (
    SqlLeadRoutingDecisionRepository,
)
from backend.workflows.observability.service import RunHistoryService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository

router = APIRouter(
    prefix="/api/v1/assistant", tags=["assistant"], dependencies=[Depends(require_csrf)]
)

require_assistant_query = require_permission(Permission.ASSISTANT_QUERY)


class AssistantQueryRequest(BaseModel):
    """A read-only question. ``extra='forbid'`` rejects any tenant or tool field."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)


class AssistantSourceView(BaseModel):
    """A parseable source reference the front-end can link to."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    id: UUID
    occurred_at: datetime | None = None
    label: str | None = None


class AssistantUnknownView(BaseModel):
    """An explicit unknown marker."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class AssistantToolView(BaseModel):
    """One executed tool and whether it found anything."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    found: bool
    summary: str
    unknown_codes: list[str]
    source_count: int


class AssistantQueryResponse(BaseModel):
    """Structured answer: prose, source references and explicit unknowns."""

    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    enabled: bool
    answer: str
    sources: list[AssistantSourceView]
    unknowns: list[AssistantUnknownView]
    tools: list[AssistantToolView]
    provider: str | None = None
    model_id: str | None = None


def _build_tool_context(
    request: Request,
    db: AsyncSession,
) -> AssistantToolContext:
    factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if factory is None:
        raise ApiProblem(
            status_code=503,
            code="database_unavailable",
            detail="The database is not configured.",
        )
    settings: Settings = request.app.state.settings
    secret = settings.session_secret.get_secret_value()
    return AssistantToolContext(
        inbox=LeadInboxService(
            SqlLeadInboxRepository(factory),
            LeadInboxCursorCodec(secret),
        ),
        detail=LeadDetailService(
            SqlLeadDetailRepository(db),
            LeadActivityCursorCodec(secret),
        ),
        qualification_records=SqlLeadExtractionResultRepository(db),
        routing_records=SqlLeadRoutingDecisionRepository(db),
        run_activity=RunHistoryService(
            SqlWorkflowRuntimeRepository(db),
            SqlExternalOperationRepository(db),
        ),
    )


def get_assistant_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AssistantService:
    """Use the injected service when present, else build the SQL-backed one."""
    override = getattr(request.app.state, "assistant_service", None)
    if override is not None:
        return cast(AssistantService, override)

    provider = cast(AssistantProviderPort, request.app.state.assistant_provider)
    audit = cast(AgentAuditSink, request.app.state.assistant_audit)
    settings: Settings = request.app.state.settings
    return AssistantService(
        provider=provider,
        tools=_build_tool_context(request, db),
        audit=audit,
        timeout_seconds=settings.assistant_timeout_seconds,
    )


def _to_response(answer: AssistantAnswer) -> AssistantQueryResponse:
    return AssistantQueryResponse(
        request_id=answer.request_id,
        enabled=answer.enabled,
        answer=answer.answer,
        sources=[
            AssistantSourceView(
                kind=source.kind,
                id=source.id,
                occurred_at=source.occurred_at,
                label=source.label,
            )
            for source in answer.sources
        ],
        unknowns=[
            AssistantUnknownView(code=unknown.code, message=unknown.message)
            for unknown in answer.unknowns
        ],
        tools=[
            AssistantToolView(
                tool=observation.tool,
                found=observation.found,
                summary=observation.summary,
                unknown_codes=[unknown.code for unknown in observation.unknowns],
                source_count=len(observation.sources),
            )
            for observation in answer.tool_observations
        ],
        provider=answer.provider,
        model_id=answer.model_id,
    )


@router.post(
    "/query",
    response_model=AssistantQueryResponse,
    summary="Ask the read-only assistant about stored records",
)
async def query_assistant(
    payload: AssistantQueryRequest,
    service: Annotated[AssistantService, Depends(get_assistant_service)],
    authz: Annotated[AuthorizationService, Depends(require_assistant_query)],
) -> AssistantQueryResponse:
    try:
        answer = await service.query(
            tenant_id=authz.context.tenant_id,
            question=payload.question,
        )
    except AgentDisabledError:
        raise ApiProblem(
            status_code=503,
            code="assistant_disabled",
            detail="The assistant is not enabled: no AI provider is configured.",
        ) from None
    except AgentTimeoutError:
        raise ApiProblem(
            status_code=504,
            code="assistant_timeout",
            detail="The assistant provider timed out.",
        ) from None
    except AgentPlanRejectedError:
        raise ApiProblem(
            status_code=502,
            code="assistant_invalid_plan",
            detail="The assistant proposed an unsupported tool call.",
        ) from None
    except AgentError:
        raise ApiProblem(
            status_code=502,
            code="assistant_unavailable",
            detail="The assistant provider is unavailable.",
        ) from None
    return _to_response(answer)
