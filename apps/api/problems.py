"""RFC 7807-style problem responses shared by API error paths."""

from fastapi import Request
from fastapi.responses import JSONResponse

PROBLEM_CONTENT_TYPE = "application/problem+json"


class ApiProblem(Exception):
    """An expected API failure rendered as ``application/problem+json``."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        detail: str,
        status: str = "error",
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.status = status


def problem_response(
    *,
    status_code: int,
    code: str,
    detail: str,
    status: str = "error",
    request_id: str | None = None,
) -> JSONResponse:
    payload: dict[str, str] = {"status": status, "code": code, "detail": detail}
    if request_id:
        payload["request_id"] = request_id
    return JSONResponse(
        status_code=status_code,
        content=payload,
        media_type=PROBLEM_CONTENT_TYPE,
    )


async def api_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiProblem):
        raise exc
    # The middleware assigns the id before routing, so this is the same value
    # that appears in the response header and the access log. Fall back to the
    # inbound header for handlers invoked without the middleware (unit tests).
    request_id = getattr(request.state, "request_id", None) or request.headers.get("X-Request-ID")
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=exc.detail,
        status=exc.status,
        request_id=request_id,
    )
