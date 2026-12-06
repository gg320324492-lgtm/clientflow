"""Liveness and readiness endpoints.

Liveness answers whether the process is alive and must not touch dependencies.
Readiness answers whether the process can serve traffic and does check them.
"""

import logging
from typing import Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.shared.database.health import ReadinessProbe

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class LivenessResponse(BaseModel):
    """The process is running."""

    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    """Every checked dependency is usable."""

    status: Literal["ready"] = "ready"
    checks: dict[str, str]


class NotReadyResponse(BaseModel):
    """At least one dependency is unusable (HTTP 503, problem+json)."""

    status: Literal["unavailable"] = "unavailable"
    code: str
    detail: str


@router.get("/health/live", response_model=LivenessResponse, summary="Process liveness")
async def liveness() -> LivenessResponse:
    """Report that the process is running. Never touches the database."""
    return LivenessResponse()


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": NotReadyResponse}},
    summary="Dependency readiness",
)
async def readiness(request: Request) -> ReadinessResponse | JSONResponse:
    """Check required dependencies and return 503 while any is unavailable."""
    probe: ReadinessProbe = request.app.state.readiness_probe
    try:
        await probe.check()
    except Exception:
        # Health checks must answer rather than crash; details stay in the log.
        logger.exception("Readiness check failed")
        payload = NotReadyResponse(
            code="dependency_unavailable",
            detail="A required dependency is unavailable.",
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(),
            media_type="application/problem+json",
        )
    return ReadinessResponse(checks={"database": "ok"})
