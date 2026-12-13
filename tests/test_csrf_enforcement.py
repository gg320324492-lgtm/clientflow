"""Route-table regression guard for server-side CSRF enforcement (CF-175).

Every browser-reachable write endpoint that uses the session cookie must
resolve ``require_csrf`` in its dependency graph.  Public ingress routes that
authenticate callers by another mechanism (endpoint secret, provider HMAC,
one-time link token) are exempt, and each exemption carries its reason here
so a new endpoint cannot silently join the list.
"""

from collections.abc import Callable, Iterable
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute

from apps.api.dependencies import require_csrf
from apps.api.main import create_app
from apps.api.settings import Settings
from tests.conftest import StubReadinessProbe

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# (method, route path) -> why server-side CSRF is intentionally absent.
CSRF_EXEMPT_WRITE_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/api/v1/webhooks/inbound/{endpoint_key}"): (
        "Inbound lead webhook authenticated by the endpoint signing secret; "
        "callers are external systems without a browser session cookie."
    ),
    ("POST", "/api/v1/webhooks/email/{provider}"): (
        "Email provider webhook authenticated by the provider HMAC signature; "
        "no session cookie is involved."
    ),
    ("POST", "/api/v1/unsubscribe/{token}"): (
        "Recipient unsubscribe link authenticated by the one-time token in the "
        "URL; the browser has no ClientFlow session."
    ),
}


def _resolved_calls(dependant: Any) -> set[Callable[..., Any]]:
    """Collect every callable in a route's dependency graph (recursively)."""
    calls: set[Callable[..., Any]] = set()
    stack = list(dependant.dependencies)
    while stack:
        dependency = stack.pop()
        if dependency.call is not None:
            calls.add(dependency.call)
        stack.extend(dependency.dependencies)
    return calls


def _flatten_api_routes(routes: Iterable[Any]) -> Iterable[APIRoute]:
    """Yield APIRoutes, descending into lazily included sub-routers.

    Recent FastAPI versions keep ``include_router`` results as wrapper objects
    in ``app.routes`` instead of copying the routes to the top level, so the
    guard has to walk ``original_router.routes`` as well.
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            yield from _flatten_api_routes(original_router.routes)


def _unsafe_routes(app: FastAPI) -> Iterable[APIRoute]:
    for route in _flatten_api_routes(app.routes):
        if route.methods & UNSAFE_METHODS:
            yield route


def csrf_violations(app: FastAPI) -> list[str]:
    """Return one message per unsafe route missing CSRF and missing an exemption."""
    violations: list[str] = []
    for route in _unsafe_routes(app):
        calls = _resolved_calls(route.dependant)
        if require_csrf in calls:
            continue
        for method in sorted(route.methods & UNSAFE_METHODS):
            if (method, route.path) in CSRF_EXEMPT_WRITE_ROUTES:
                continue
            violations.append(
                f"{method} {route.path} has no require_csrf dependency",
            )
    return violations


def _test_app() -> FastAPI:
    return create_app(
        settings=Settings(
            environment="test",
            database_url="postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test",
            _env_file=None,
        ),
        readiness_probe=StubReadinessProbe(),
    )


def test_every_session_write_route_requires_csrf() -> None:
    violations = csrf_violations(_test_app())
    assert not violations, "Unsafe routes missing CSRF enforcement:\n" + "\n".join(
        violations,
    )


def test_csrf_allowlist_matches_real_routes() -> None:
    app = _test_app()
    visible = {(method, route.path) for route in _unsafe_routes(app) for method in route.methods}
    stale = sorted(set(CSRF_EXEMPT_WRITE_ROUTES) - visible)
    assert not stale, f"CSRF allowlist entries no longer exist: {stale}"


def test_guard_flags_a_route_without_csrf() -> None:
    """Mutation check: the guard itself fails when a dependency is missing."""
    app = FastAPI()
    router = APIRouter()

    @router.post("/unprotected")
    async def unprotected() -> dict[str, bool]:
        return {"ok": True}

    @router.post("/protected", dependencies=[Depends(require_csrf)])
    async def protected() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(router)

    assert csrf_violations(app) == ["POST /unprotected has no require_csrf dependency"]
