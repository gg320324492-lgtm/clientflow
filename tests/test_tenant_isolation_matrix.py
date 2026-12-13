"""Cross-tenant isolation matrix at the HTTP boundary (CF-014).

The suite drives the real dependency stack with a test-only tenant-owned
resource module. It proves that, once a session is scoped to Tenant A:

* reads, updates, deletes, lists and exports of Tenant B rows answer 404,
* indirect access through a parent resource is equally hidden,
* forged ``tenant_id`` / ``membership_id`` / ``role`` input has no effect,
* role permissions still apply inside the selected tenant.

Synthetic data only; requires PostgreSQL and skips otherwise.
"""

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import (
    MembershipRole,
    MembershipStatus,
    TenantStatus,
    UserStatus,
)
from tests.conftest import TEST_CSRF_COOKIE_NAME
from tests.fixtures.tenant_isolation_app import (
    SyntheticWidget,
    WidgetStore,
    build_isolation_app,
)
from tests.fixtures.tenants import (
    SyntheticMembership,
    SyntheticTenant,
    SyntheticUser,
    TenantDataFactory,
)

pytestmark = [pytest.mark.integration, pytest.mark.tenant, pytest.mark.authorization]

ALL_ROLES = [
    MembershipRole.VIEWER,
    MembershipRole.OPERATOR,
    MembershipRole.ADMIN,
    MembershipRole.OWNER,
]


@dataclass(slots=True)
class IsolationEnv:
    """Everything one isolation test needs."""

    app: FastAPI
    store: WidgetStore
    factory: TenantDataFactory


@dataclass(slots=True)
class TwoTenantWorld:
    """Tenant A and Tenant B owned by the same authenticated user."""

    user: SyntheticUser
    tenant_a: SyntheticTenant
    tenant_b: SyntheticTenant
    membership_a: SyntheticMembership
    membership_b: SyntheticMembership


@pytest.fixture
def isolation_env(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> IsolationEnv:
    store = WidgetStore()
    return IsolationEnv(
        app=build_isolation_app(auth_session_factory, store),
        store=store,
        factory=TenantDataFactory(auth_session_factory),
    )


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _complete_login(client: AsyncClient) -> str:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    csrf = client.cookies.get(TEST_CSRF_COOKIE_NAME)
    assert csrf
    return csrf


async def _select_membership(client: AsyncClient, csrf: str, membership_id: UUID) -> Response:
    return await client.post(
        "/auth/tenant",
        json={"membership_id": str(membership_id)},
        headers={"X-CSRF-Token": csrf},
    )


def _write_headers(csrf: str, **extra: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf, **extra}


async def _seed_two_tenants(
    factory: TenantDataFactory,
    *,
    role_a: MembershipRole = MembershipRole.OWNER,
    role_b: MembershipRole = MembershipRole.OWNER,
    status_a: MembershipStatus = MembershipStatus.ACTIVE,
    status_b: MembershipStatus = MembershipStatus.ACTIVE,
    tenant_a_status: TenantStatus = TenantStatus.ACTIVE,
    tenant_b_status: TenantStatus = TenantStatus.ACTIVE,
) -> TwoTenantWorld:
    user = await factory.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant_a = await factory.create_tenant(name="Tenant Alpha", status=tenant_a_status)
    tenant_b = await factory.create_tenant(name="Tenant Beta", status=tenant_b_status)
    membership_a = await factory.create_membership(
        tenant=tenant_a,
        user=user,
        role=role_a,
        status=status_a,
    )
    membership_b = await factory.create_membership(
        tenant=tenant_b,
        user=user,
        role=role_b,
        status=status_b,
    )
    return TwoTenantWorld(
        user=user,
        tenant_a=tenant_a,
        tenant_b=tenant_b,
        membership_a=membership_a,
        membership_b=membership_b,
    )


def _seed_objects(
    store: WidgetStore, world: TwoTenantWorld
) -> tuple[SyntheticWidget, SyntheticWidget]:
    project_a = store.create_project(tenant_id=world.tenant_a.id, name="Alpha project")
    project_b = store.create_project(tenant_id=world.tenant_b.id, name="Beta project")
    widget_a = store.create_widget(
        tenant_id=world.tenant_a.id,
        project_id=project_a.project_id,
        name="alpha-widget",
        secret="alpha-secret-marker",
    )
    widget_b = store.create_widget(
        tenant_id=world.tenant_b.id,
        project_id=project_b.project_id,
        name="beta-widget",
        secret="beta-secret-marker",
    )
    return widget_a, widget_b


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.json()["code"] == code


def _assert_no_foreign_leak(response: Response, world: TwoTenantWorld) -> None:
    text = response.text
    assert "beta-secret-marker" not in text
    assert "beta-widget" not in text
    assert str(world.tenant_b.id) not in text


@pytest.mark.parametrize("role", ALL_ROLES)
async def test_cross_tenant_read_list_and_export_are_hidden(
    isolation_env: IsolationEnv,
    role: MembershipRole,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=role,
            role_b=role,
        )
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        selected = await _select_membership(client, csrf, world.membership_a.id)
        assert selected.status_code == 200

        own = await client.get(f"/test-support/widgets/{widget_a.widget_id}")
        assert own.status_code == 200
        assert own.json()["tenant_id"] == str(world.tenant_a.id)
        assert own.json()["secret"] == "alpha-secret-marker"

        foreign = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        _assert_problem(foreign, status_code=404, code="widget_not_found")
        _assert_no_foreign_leak(foreign, world)

        # Forged scope in query string and headers must not widen the result.
        listing = await client.get(
            "/test-support/widgets",
            params={"tenant_id": str(world.tenant_b.id), "role": "owner"},
            headers={
                "X-Tenant-Id": str(world.tenant_b.id),
                "X-Membership-Id": str(world.membership_b.id),
                "X-Role": "owner",
            },
        )
        assert listing.status_code == 200, listing.text
        assert listing.json()["tenant_id"] == str(world.tenant_a.id)
        assert [row["widget_id"] for row in listing.json()["widgets"]] == [str(widget_a.widget_id)]
        _assert_no_foreign_leak(listing, world)

        export = await client.get(
            "/test-support/widgets/export",
            params={"tenant_id": str(world.tenant_b.id), "format": "json"},
            headers={"X-Tenant-Id": str(world.tenant_b.id)},
        )
        assert export.status_code == 200, export.text
        assert export.json()["tenant_id"] == str(world.tenant_a.id)
        assert export.json()["count"] == 1
        assert [row["widget_id"] for row in export.json()["rows"]] == [str(widget_a.widget_id)]
        _assert_no_foreign_leak(export, world)


@pytest.mark.parametrize(
    ("role", "patch_own", "delete_own"),
    [
        (MembershipRole.VIEWER, 403, 403),
        (MembershipRole.OPERATOR, 200, 403),
        (MembershipRole.ADMIN, 200, 204),
        (MembershipRole.OWNER, 200, 204),
    ],
)
async def test_same_tenant_writes_follow_the_role_matrix(
    isolation_env: IsolationEnv,
    role: MembershipRole,
    patch_own: int,
    delete_own: int,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory, role_a=role, role_b=role)
        widget_a, _ = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        patched = await client.patch(
            f"/test-support/widgets/{widget_a.widget_id}",
            json={"name": "renamed-inside-tenant"},
            headers=_write_headers(csrf),
        )
        assert patched.status_code == patch_own, patched.text
        if patch_own == 200:
            assert patched.json()["name"] == "renamed-inside-tenant"
            assert patched.json()["tenant_id"] == str(world.tenant_a.id)
        else:
            assert patched.json()["code"] == "permission_denied"

        deleted = await client.delete(
            f"/test-support/widgets/{widget_a.widget_id}",
            headers=_write_headers(csrf),
        )
        assert deleted.status_code == delete_own, deleted.text
        if delete_own == 403:
            assert deleted.json()["code"] == "permission_denied"


@pytest.mark.parametrize(
    ("role", "patch_foreign", "delete_foreign"),
    [
        (MembershipRole.OPERATOR, 404, 403),
        (MembershipRole.ADMIN, 404, 404),
        (MembershipRole.OWNER, 404, 404),
    ],
)
async def test_cross_tenant_writes_are_indistinguishable_from_missing_rows(
    isolation_env: IsolationEnv,
    role: MembershipRole,
    patch_foreign: int,
    delete_foreign: int,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory, role_a=role, role_b=role)
        _, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        patched = await client.patch(
            f"/test-support/widgets/{widget_b.widget_id}",
            json={"name": "cross-tenant-write"},
            headers=_write_headers(csrf, **{"X-Tenant-Id": str(world.tenant_a.id)}),
        )
        assert patched.status_code == patch_foreign, patched.text
        if patch_foreign == 404:
            assert patched.json()["code"] == "widget_not_found"
            _assert_no_foreign_leak(patched, world)

        deleted = await client.delete(
            f"/test-support/widgets/{widget_b.widget_id}",
            headers=_write_headers(csrf, **{"X-Tenant-Id": str(world.tenant_a.id)}),
        )
        assert deleted.status_code == delete_foreign, deleted.text

        # The foreign row must still exist and stay readable to Tenant B.
        assert widget_b.widget_id in isolation_env.store.widgets
        switched = await _select_membership(client, csrf, world.membership_b.id)
        assert switched.status_code == 200
        still_there = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        assert still_there.status_code == 200
        assert still_there.json()["secret"] == "beta-secret-marker"


async def test_forged_role_and_tenant_never_escalate_a_viewer(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.VIEWER,
            role_b=MembershipRole.VIEWER,
        )
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        forged_headers = _write_headers(
            csrf,
            **{
                "X-Tenant-Id": str(world.tenant_b.id),
                "X-Membership-Id": str(world.membership_b.id),
                "X-Role": "owner",
            },
        )
        forged_body = {
            "name": "escalated",
            "tenant_id": str(world.tenant_b.id),
            "role": "owner",
            "membership_id": str(world.membership_b.id),
        }
        for method, expected in (("patch", 403), ("delete", 403)):
            response = await client.request(
                method.upper(),
                f"/test-support/widgets/{widget_a.widget_id}",
                params={"role": "owner", "tenant_id": str(world.tenant_b.id)},
                json=forged_body if method == "patch" else None,
                headers=forged_headers,
            )
            assert response.status_code == expected, response.text
            assert response.json()["code"] == "permission_denied"

        unchanged = isolation_env.store.widgets[widget_a.widget_id]
        assert unchanged.name == "alpha-widget"

        # A forged read scope also fails to reveal the foreign row.
        forged_read = await client.get(
            f"/test-support/widgets/{widget_b.widget_id}",
            params={"tenant_id": str(world.tenant_a.id), "role": "owner"},
            headers={"X-Tenant-Id": str(world.tenant_a.id), "X-Role": "owner"},
        )
        _assert_problem(forged_read, status_code=404, code="widget_not_found")
        _assert_no_foreign_leak(forged_read, world)


async def test_forged_tenant_in_update_body_is_ignored(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory)
        widget_a, _ = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        response = await client.patch(
            f"/test-support/widgets/{widget_a.widget_id}",
            json={
                "name": "renamed",
                "tenant_id": str(world.tenant_b.id),
                "role": "owner",
            },
            headers=_write_headers(csrf, **{"X-Tenant-Id": str(world.tenant_b.id)}),
        )
        assert response.status_code == 200, response.text
        assert response.json()["tenant_id"] == str(world.tenant_a.id)
        assert response.json()["name"] == "renamed"
        assert isolation_env.store.widgets[widget_a.widget_id].tenant_id == world.tenant_a.id


async def test_indirect_relationship_access_is_tenant_scoped(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory)
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        project_a = isolation_env.store.projects[widget_a.project_id]
        project_b = isolation_env.store.projects[widget_b.project_id]
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        own = await client.get(
            f"/test-support/projects/{project_a.project_id}/widgets/{widget_a.widget_id}"
        )
        assert own.status_code == 200
        assert own.json()["tenant_id"] == str(world.tenant_a.id)

        foreign_child = await client.get(
            f"/test-support/projects/{project_a.project_id}/widgets/{widget_b.widget_id}"
        )
        _assert_problem(foreign_child, status_code=404, code="widget_not_found")
        _assert_no_foreign_leak(foreign_child, world)

        foreign_parent = await client.get(
            f"/test-support/projects/{project_b.project_id}/widgets/{widget_b.widget_id}"
        )
        _assert_problem(foreign_parent, status_code=404, code="project_not_found")
        _assert_no_foreign_leak(foreign_parent, world)

        missing_parent = await client.get(
            f"/test-support/projects/{uuid4()}/widgets/{widget_a.widget_id}"
        )
        _assert_problem(missing_parent, status_code=404, code="project_not_found")

        # Linking is an indirect write path: a foreign project id must fail.
        link_foreign = await client.patch(
            f"/test-support/widgets/{widget_a.widget_id}",
            json={"project_id": str(project_b.project_id)},
            headers=_write_headers(csrf),
        )
        _assert_problem(link_foreign, status_code=404, code="project_not_found")
        _assert_no_foreign_leak(link_foreign, world)
        assert isolation_env.store.widgets[widget_a.widget_id].project_id == project_a.project_id

        link_own = await client.patch(
            f"/test-support/widgets/{widget_a.widget_id}",
            json={"project_id": str(project_a.project_id)},
            headers=_write_headers(csrf),
        )
        assert link_own.status_code == 200


async def test_switching_membership_switches_the_visible_tenant(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.OWNER,
            role_b=MembershipRole.ADMIN,
        )
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        hidden_b = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        _assert_problem(hidden_b, status_code=404, code="widget_not_found")

        assert (await _select_membership(client, csrf, world.membership_b.id)).status_code == 200

        visible_b = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        assert visible_b.status_code == 200
        assert visible_b.json()["tenant_id"] == str(world.tenant_b.id)

        hidden_a = await client.get(f"/test-support/widgets/{widget_a.widget_id}")
        _assert_problem(hidden_a, status_code=404, code="widget_not_found")

        export = await client.get("/test-support/widgets/export")
        assert export.status_code == 200
        assert export.json()["tenant_id"] == str(world.tenant_b.id)
        assert [row["widget_id"] for row in export.json()["rows"]] == [str(widget_b.widget_id)]


async def test_selection_input_cannot_target_a_foreign_membership(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory)
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        foreign_user = await isolation_env.factory.create_user()
        foreign_tenant = await isolation_env.factory.create_tenant()
        foreign_membership = await isolation_env.factory.create_membership(
            tenant=foreign_tenant,
            user=foreign_user,
            role=MembershipRole.OWNER,
        )

        denied = await _select_membership(client, csrf, foreign_membership.id)
        _assert_problem(denied, status_code=403, code="tenant_access_denied")

        # The previous selection still governs the session.
        still_a = await client.get(f"/test-support/widgets/{widget_a.widget_id}")
        assert still_a.status_code == 200
        still_hidden_b = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        _assert_problem(still_hidden_b, status_code=404, code="widget_not_found")

        # Extra body fields cannot redirect the selection step.
        with_extra = await client.post(
            "/auth/tenant",
            json={
                "membership_id": str(world.membership_b.id),
                "tenant_id": str(world.tenant_a.id),
                "role": "owner",
            },
            headers={"X-CSRF-Token": csrf},
        )
        assert with_extra.status_code == 200
        assert with_extra.json()["tenant_id"] == str(world.tenant_b.id)
        assert with_extra.json()["membership_id"] == str(world.membership_b.id)


async def test_selected_membership_suspension_denies_without_fallback(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.OWNER,
            role_b=MembershipRole.ADMIN,
        )
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_b.id)).status_code == 200
        assert (await client.get(f"/test-support/widgets/{widget_b.widget_id}")).status_code == 200

        await isolation_env.factory.set_membership_status(
            world.membership_b.id,
            MembershipStatus.SUSPENDED,
        )
        suspended = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        _assert_problem(suspended, status_code=403, code="tenant_access_denied")
        # No silent fallback to the still-active Tenant A membership.
        own_a = await client.get(f"/test-support/widgets/{widget_a.widget_id}")
        _assert_problem(own_a, status_code=403, code="tenant_access_denied")


async def test_suspended_tenant_blocks_resource_access(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            tenant_b_status=TenantStatus.SUSPENDED,
        )
        _, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        denied = await _select_membership(client, csrf, world.membership_b.id)
        _assert_problem(denied, status_code=403, code="tenant_access_denied")

        # The active Tenant A selection keeps working; Tenant B stays hidden.
        assert (await client.get("/test-support/widgets/export")).status_code == 200
        hidden = await client.get(f"/test-support/widgets/{widget_b.widget_id}")
        _assert_problem(hidden, status_code=404, code="widget_not_found")


async def test_disabled_user_loses_resource_access_and_session(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory)
        widget_a, _ = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200
        assert (await client.get(f"/test-support/widgets/{widget_a.widget_id}")).status_code == 200

        await isolation_env.factory.set_user_status(world.user.id, UserStatus.DISABLED)

        denied = await client.get(f"/test-support/widgets/{widget_a.widget_id}")
        _assert_problem(denied, status_code=401, code="authentication_required")

        # The session was revoked server-side, so even a valid cookie fails.
        again = await client.get("/auth/tenant")
        _assert_problem(again, status_code=401, code="authentication_required")


async def test_cross_tenant_write_requires_csrf_before_any_lookup(
    isolation_env: IsolationEnv,
) -> None:
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory)
        _, widget_b = _seed_objects(isolation_env.store, world)
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        missing_csrf = await client.patch(
            f"/test-support/widgets/{widget_b.widget_id}",
            json={"name": "csrf-forged"},
        )
        _assert_problem(missing_csrf, status_code=403, code="csrf_failed")
        assert isolation_env.store.widgets[widget_b.widget_id].name == "beta-widget"


async def test_operator_cannot_rotate_integration_credentials(
    isolation_env: IsolationEnv,
) -> None:
    """SEC-TEN-003: credential management stays with Admin and Owner."""
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        operator_world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.OPERATOR,
            role_b=MembershipRole.OPERATOR,
        )
        assert (
            await _select_membership(client, csrf, operator_world.membership_a.id)
        ).status_code == 200

        denied = await client.patch(
            "/test-support/integration-credentials",
            headers=_write_headers(csrf, **{"X-Role": "owner"}),
        )
        _assert_problem(denied, status_code=403, code="permission_denied")

        await isolation_env.factory.set_membership_status(
            operator_world.membership_a.id,
            MembershipStatus.SUSPENDED,
        )
        admin_world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.ADMIN,
            role_b=MembershipRole.ADMIN,
        )
        assert (
            await _select_membership(client, csrf, admin_world.membership_a.id)
        ).status_code == 200
        allowed = await client.patch(
            "/test-support/integration-credentials",
            headers=_write_headers(csrf),
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["tenant_id"] == str(admin_world.tenant_a.id)


@pytest.mark.parametrize(
    ("path", "method"),
    [
        ("/test-support/operations/retry", "post"),
        ("/test-support/workflows/publish", "post"),
        ("/test-support/integrations/disconnect", "post"),
    ],
)
async def test_viewer_cannot_retry_publish_or_disconnect(
    isolation_env: IsolationEnv,
    path: str,
    method: str,
) -> None:
    """SEC-TEN-004: destructive operational actions reject Viewer sessions."""
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.VIEWER,
            role_b=MembershipRole.VIEWER,
        )
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        denied = await client.request(
            method.upper(),
            path,
            headers=_write_headers(csrf, **{"X-Role": "owner"}),
            params={"role": "owner"},
        )
        _assert_problem(denied, status_code=403, code="permission_denied")


async def test_operator_may_retry_but_not_publish(
    isolation_env: IsolationEnv,
) -> None:
    """SEC-TEN-004: the cumulative matrix boundary between Operator and Owner."""
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.OPERATOR,
            role_b=MembershipRole.OPERATOR,
        )
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        retried = await client.post("/test-support/operations/retry")
        assert retried.status_code == 200, retried.text
        publish = await client.post("/test-support/workflows/publish")
        _assert_problem(publish, status_code=403, code="permission_denied")
        disconnect = await client.post("/test-support/integrations/disconnect")
        _assert_problem(disconnect, status_code=403, code="permission_denied")


async def test_cross_tenant_relationship_link_is_rejected_without_mutation(
    isolation_env: IsolationEnv,
) -> None:
    """SEC-TEN-006: a cross-tenant foreign-key link is rejected at the domain edge."""
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(isolation_env.factory)
        widget_a, widget_b = _seed_objects(isolation_env.store, world)
        project_b = isolation_env.store.projects[widget_b.project_id]
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        rejected = await client.patch(
            f"/test-support/widgets/{widget_a.widget_id}",
            json={"project_id": str(project_b.project_id)},
            headers=_write_headers(csrf),
        )
        _assert_problem(rejected, status_code=404, code="project_not_found")
        assert isolation_env.store.widgets[widget_a.widget_id].project_id == (
            isolation_env.store.projects[widget_a.project_id].project_id
        )
        assert isolation_env.store.widgets[widget_a.widget_id].tenant_id == world.tenant_a.id


async def test_role_downgrade_applies_to_an_existing_session(
    isolation_env: IsolationEnv,
) -> None:
    """Indirect escalation: a cached role from session start must not survive."""
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        world = await _seed_two_tenants(
            isolation_env.factory,
            role_a=MembershipRole.ADMIN,
            role_b=MembershipRole.ADMIN,
        )
        widget_a, _ = _seed_objects(isolation_env.store, world)
        second = isolation_env.store.create_widget(
            tenant_id=world.tenant_a.id,
            project_id=widget_a.project_id,
            name="second-widget",
            secret="second-secret-marker",
        )
        assert (await _select_membership(client, csrf, world.membership_a.id)).status_code == 200

        allowed = await client.delete(
            f"/test-support/widgets/{widget_a.widget_id}",
            headers=_write_headers(csrf),
        )
        assert allowed.status_code == 204

        await isolation_env.factory.set_membership_role(
            world.membership_a.id,
            MembershipRole.VIEWER,
        )

        assert (await client.get("/test-support/widgets")).status_code == 200
        patched = await client.patch(
            f"/test-support/widgets/{second.widget_id}",
            json={"name": "after-downgrade"},
            headers=_write_headers(csrf),
        )
        _assert_problem(patched, status_code=403, code="permission_denied")
        deleted = await client.delete(
            f"/test-support/widgets/{second.widget_id}",
            headers=_write_headers(csrf),
        )
        _assert_problem(deleted, status_code=403, code="permission_denied")


async def test_removed_membership_revokes_an_existing_session(
    isolation_env: IsolationEnv,
) -> None:
    """SEC-TEN-007: removing the membership invalidates the old session scope."""
    async with _client(isolation_env.app) as client:
        csrf = await _complete_login(client)
        user = await isolation_env.factory.user_by_email(DEFAULT_MOCK_EMAIL)
        tenant = await isolation_env.factory.create_tenant(name="Only Tenant")
        membership = await isolation_env.factory.create_membership(tenant=tenant, user=user)
        project = isolation_env.store.create_project(tenant_id=tenant.id, name="Only project")
        widget = isolation_env.store.create_widget(
            tenant_id=tenant.id,
            project_id=project.project_id,
            name="only-widget",
            secret="only-secret-marker",
        )
        assert (await _select_membership(client, csrf, membership.id)).status_code == 200
        assert (await client.get(f"/test-support/widgets/{widget.widget_id}")).status_code == 200

        await isolation_env.factory.delete_membership(membership.id)

        after_removal = await client.get(f"/test-support/widgets/{widget.widget_id}")
        _assert_problem(after_removal, status_code=403, code="tenant_access_denied")
        context = await client.get("/auth/tenant")
        _assert_problem(context, status_code=403, code="tenant_access_denied")
