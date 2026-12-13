"""Role matrix and object-level authorization rules (CF-013).

These tests are pure domain checks: no database, no HTTP, no request input.
They define the permission matrix independently of the implementation so an
accidental widening of a role is caught.
"""

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from backend.identity.authorization.errors import ObjectNotFoundError, PermissionDeniedError
from backend.identity.authorization.permissions import (
    Permission,
    permissions_for_role,
)
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext

pytestmark = pytest.mark.authorization

READ_ONLY = frozenset(
    {
        Permission.WORKSPACE_READ,
        Permission.DASHBOARD_READ,
        Permission.LEAD_READ,
        Permission.ACTIVITY_READ,
        Permission.REVIEW_READ,
        Permission.SETTINGS_READ,
        Permission.TEAM_READ,
        Permission.INTEGRATION_READ,
        Permission.WORKFLOW_READ,
        Permission.COMMUNICATION_READ,
    }
)
OPERATOR_EXTRA = frozenset(
    {
        Permission.LEAD_WRITE,
        Permission.LEAD_ASSIGN,
        Permission.REVIEW_RESOLVE,
        Permission.FOLLOWUP_PAUSE,
        Permission.OPERATION_RETRY,
        Permission.ASSISTANT_QUERY,
    }
)
ADMIN_EXTRA = frozenset(
    {
        Permission.LEAD_DELETE,
        Permission.SETTINGS_MANAGE,
        Permission.TEAM_MANAGE,
        Permission.INTEGRATION_MANAGE,
        Permission.CREDENTIAL_MANAGE,
        Permission.WORKFLOW_MANAGE,
        Permission.OPERATION_RECONCILE,
        Permission.COMMUNICATION_MANAGE,
        Permission.DSR_MANAGE,
    }
)
OWNER_EXTRA = frozenset(
    {
        Permission.WORKFLOW_PUBLISH,
        Permission.POLICY_MANAGE,
        Permission.COMMUNICATION_POLICY_MANAGE,
        Permission.WORKSPACE_MANAGE,
        Permission.WORKSPACE_TRANSFER_OWNERSHIP,
        Permission.WORKSPACE_DELETE,
    }
)


def _context(role: MembershipRole, *, tenant_id: UUID | None = None) -> TenantContext:
    return TenantContext(
        user_id=uuid4(),
        tenant_id=tenant_id or uuid4(),
        tenant_slug="synthetic",
        tenant_name="Synthetic Workspace",
        membership_id=uuid4(),
        role=role,
    )


@dataclass(frozen=True)
class _SyntheticResource:
    """A tenant-owned object used to exercise object-level policy."""

    tenant_id: UUID
    name: str = "synthetic-resource"


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (MembershipRole.VIEWER, READ_ONLY),
        (MembershipRole.OPERATOR, READ_ONLY | OPERATOR_EXTRA),
        (MembershipRole.ADMIN, READ_ONLY | OPERATOR_EXTRA | ADMIN_EXTRA),
        (MembershipRole.OWNER, frozenset(Permission)),
    ],
)
def test_role_permission_matrix_is_exact(
    role: MembershipRole,
    expected: frozenset[Permission],
) -> None:
    assert permissions_for_role(role) == expected


def test_roles_are_cumulative() -> None:
    viewer = permissions_for_role(MembershipRole.VIEWER)
    operator = permissions_for_role(MembershipRole.OPERATOR)
    admin = permissions_for_role(MembershipRole.ADMIN)
    owner = permissions_for_role(MembershipRole.OWNER)

    assert viewer < operator < admin < owner
    assert owner == frozenset(Permission)


@pytest.mark.parametrize(
    ("role", "denied"),
    [
        (
            MembershipRole.VIEWER,
            [
                Permission.LEAD_WRITE,
                Permission.TEAM_MANAGE,
                Permission.WORKSPACE_MANAGE,
            ],
        ),
        (
            MembershipRole.OPERATOR,
            [
                Permission.SETTINGS_MANAGE,
                Permission.CREDENTIAL_MANAGE,
                Permission.TEAM_MANAGE,
                Permission.WORKFLOW_MANAGE,
                Permission.POLICY_MANAGE,
                Permission.WORKSPACE_DELETE,
            ],
        ),
        (
            MembershipRole.ADMIN,
            [
                Permission.WORKFLOW_PUBLISH,
                Permission.POLICY_MANAGE,
                Permission.WORKSPACE_MANAGE,
                Permission.WORKSPACE_TRANSFER_OWNERSHIP,
                Permission.WORKSPACE_DELETE,
            ],
        ),
    ],
)
def test_restricted_capabilities_are_denied(
    role: MembershipRole,
    denied: list[Permission],
) -> None:
    service = AuthorizationService(_context(role))

    for permission in denied:
        assert service.has_permission(permission) is False
        with pytest.raises(PermissionDeniedError):
            service.require_permission(permission)


@pytest.mark.parametrize(
    ("role", "granted"),
    [
        (MembershipRole.VIEWER, Permission.LEAD_READ),
        (MembershipRole.OPERATOR, Permission.LEAD_WRITE),
        (MembershipRole.ADMIN, Permission.TEAM_MANAGE),
        (MembershipRole.OWNER, Permission.WORKSPACE_DELETE),
    ],
)
def test_service_allows_expected_capability(
    role: MembershipRole,
    granted: Permission,
) -> None:
    service = AuthorizationService(_context(role))

    assert service.has_permission(granted) is True
    service.require_permission(granted)


def test_service_exposes_context_role_and_permissions() -> None:
    context = _context(MembershipRole.OPERATOR)
    service = AuthorizationService(context)

    assert service.context is context
    assert service.role is MembershipRole.OPERATOR
    assert service.permissions == permissions_for_role(MembershipRole.OPERATOR)


def test_permission_error_identifies_the_missing_permission() -> None:
    service = AuthorizationService(_context(MembershipRole.VIEWER))

    with pytest.raises(PermissionDeniedError) as error:
        service.require_permission(Permission.LEAD_WRITE)

    assert error.value.permission is Permission.LEAD_WRITE


def test_same_tenant_object_is_visible() -> None:
    context = _context(MembershipRole.VIEWER)
    resource = _SyntheticResource(tenant_id=context.tenant_id)
    service = AuthorizationService(context)

    service.require_object(resource)
    service.require_object_permission(resource, Permission.LEAD_READ)


def test_other_tenant_object_is_not_found_even_for_owner() -> None:
    service = AuthorizationService(_context(MembershipRole.OWNER))
    resource = _SyntheticResource(tenant_id=uuid4())

    with pytest.raises(ObjectNotFoundError):
        service.require_object(resource)


def test_other_tenant_object_is_hidden_before_permission_check() -> None:
    service = AuthorizationService(_context(MembershipRole.VIEWER))
    resource = _SyntheticResource(tenant_id=uuid4())

    # A viewer lacks workspace:delete, but the cross-tenant object must still
    # look absent rather than leaking existence through a 403.
    with pytest.raises(ObjectNotFoundError):
        service.require_object_permission(resource, Permission.WORKSPACE_DELETE)


def test_same_tenant_object_still_requires_permission() -> None:
    context = _context(MembershipRole.VIEWER)
    resource = _SyntheticResource(tenant_id=context.tenant_id)
    service = AuthorizationService(context)

    with pytest.raises(PermissionDeniedError):
        service.require_object_permission(resource, Permission.LEAD_WRITE)
