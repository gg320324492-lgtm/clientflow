"""Declarative shape of the authentication session table. No database required."""

from sqlalchemy import CheckConstraint, UniqueConstraint

import backend.identity.auth.models  # noqa: F401  (registers the table)
from backend.shared.database.base import Base


def test_auth_session_table_is_registered() -> None:
    assert "auth_session" in Base.metadata.tables


def test_auth_session_token_hash_is_unique() -> None:
    table = Base.metadata.tables["auth_session"]
    constraint = next(
        item
        for item in table.constraints
        if isinstance(item, UniqueConstraint) and item.name == "uq_auth_session_token_hash"
    )
    assert tuple(column.name for column in constraint.columns) == ("token_hash",)


def test_auth_session_user_foreign_key_cascades() -> None:
    foreign_keys = {fk.parent.name: fk for fk in Base.metadata.tables["auth_session"].foreign_keys}
    assert foreign_keys["user_id"].target_fullname == "app_user.id"
    assert foreign_keys["user_id"].ondelete == "CASCADE"


def test_auth_session_check_constraints_exist() -> None:
    table = Base.metadata.tables["auth_session"]
    names = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert {"ck_auth_session_expiry_order", "ck_auth_session_revocation_consistent"} <= names


def test_auth_session_user_index_exists() -> None:
    table = Base.metadata.tables["auth_session"]
    assert any(index.name == "ix_auth_session_user_id" for index in table.indexes)
