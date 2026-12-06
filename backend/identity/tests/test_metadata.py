"""Declarative metadata shape. No database required."""

from sqlalchemy import CheckConstraint, UniqueConstraint

import backend.identity.models  # noqa: F401  (registers tables on the metadata)
from backend.identity.models import (
    MembershipRole,
    MembershipStatus,
    TenantStatus,
    UserStatus,
)
from backend.shared.database.base import Base


def test_identity_tables_are_registered() -> None:
    assert {"tenant", "app_user", "membership"} <= set(Base.metadata.tables)


def test_membership_is_unique_per_tenant_and_user() -> None:
    membership = Base.metadata.tables["membership"]
    constraint = next(
        item
        for item in membership.constraints
        if isinstance(item, UniqueConstraint) and item.name == "uq_membership_tenant_user"
    )
    assert tuple(column.name for column in constraint.columns) == ("tenant_id", "user_id")


def test_membership_foreign_keys_cascade() -> None:
    foreign_keys = {fk.parent.name: fk for fk in Base.metadata.tables["membership"].foreign_keys}
    assert foreign_keys["tenant_id"].target_fullname == "tenant.id"
    assert foreign_keys["tenant_id"].ondelete == "CASCADE"
    assert foreign_keys["user_id"].target_fullname == "app_user.id"
    assert foreign_keys["user_id"].ondelete == "CASCADE"


def test_role_and_status_check_constraints_exist() -> None:
    expected = {
        "tenant": {"ck_tenant_slug_format", "ck_tenant_status_valid"},
        "app_user": {"ck_app_user_status_valid"},
        "membership": {"ck_membership_role_valid", "ck_membership_status_valid"},
    }
    for table_name, expected_names in expected.items():
        actual = {
            constraint.name
            for constraint in Base.metadata.tables[table_name].constraints
            if isinstance(constraint, CheckConstraint)
        }
        assert expected_names <= actual


def test_enum_values_match_the_specification() -> None:
    assert {member.value for member in TenantStatus} == {"active", "suspended"}
    assert {member.value for member in UserStatus} == {"active", "disabled"}
    assert {member.value for member in MembershipRole} == {
        "owner",
        "admin",
        "operator",
        "viewer",
    }
    assert {member.value for member in MembershipStatus} == {
        "invited",
        "active",
        "suspended",
    }
