"""Declarative metadata checks for the communication schema (CF-060).

These run without a database. They pin the properties the rest of M6 relies
on: every table is tenant-owned, evidence has no mutable timestamp, and the
policy rules are tied to their version through a composite foreign key.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from backend.communication.models import APPEND_ONLY_TABLES
from backend.shared.database.base import Base


def test_communication_tables_are_registered() -> None:
    for table_name in (
        "communication_permission_evidence",
        "communication_policy_version",
        "communication_jurisdiction_rule",
        "communication_suppression",
        "communication_unsubscribe_token",
    ):
        assert table_name in Base.metadata.tables
    assert set(APPEND_ONLY_TABLES) == {
        "communication_permission_evidence",
        "communication_policy_version",
        "communication_jurisdiction_rule",
        "communication_suppression",
    }


def test_every_table_is_tenant_owned() -> None:
    for table_name in APPEND_ONLY_TABLES:
        assert "tenant_id" in Base.metadata.tables[table_name].columns


def test_evidence_has_no_mutable_timestamp() -> None:
    evidence = Base.metadata.tables["communication_permission_evidence"]

    assert "updated_at" not in evidence.columns
    assert "captured_at" in evidence.columns
    assert "created_at" in evidence.columns


def test_policy_version_is_unique_per_tenant() -> None:
    table = Base.metadata.tables["communication_policy_version"]
    constraint = next(
        item
        for item in table.constraints
        if isinstance(item, UniqueConstraint)
        and item.name == "uq_communication_policy_version_tenant_version"
    )

    assert tuple(column.name for column in constraint.columns) == (
        "tenant_id",
        "policy_version",
    )


def test_rules_belong_to_a_policy_version_by_composite_foreign_key() -> None:
    table = Base.metadata.tables["communication_jurisdiction_rule"]
    constraint = next(
        item
        for item in table.constraints
        if isinstance(item, ForeignKeyConstraint)
        and item.name == "fk_communication_jurisdiction_rule_policy_version"
    )

    assert tuple(column.name for column in constraint.columns) == (
        "tenant_id",
        "policy_version",
    )
    assert tuple(element.target_fullname for element in constraint.elements) == (
        "communication_policy_version.tenant_id",
        "communication_policy_version.policy_version",
    )


def test_rule_scope_is_unique() -> None:
    table = Base.metadata.tables["communication_jurisdiction_rule"]
    constraint = next(
        item
        for item in table.constraints
        if isinstance(item, UniqueConstraint)
        and item.name == "uq_communication_jurisdiction_rule_scope"
    )

    assert tuple(column.name for column in constraint.columns) == (
        "tenant_id",
        "policy_version",
        "jurisdiction",
        "channel",
        "message_purpose",
    )


def test_window_and_frequency_checks_are_present() -> None:
    table = Base.metadata.tables["communication_jurisdiction_rule"]
    checks = {
        item.name
        for item in table.constraints
        if isinstance(item, CheckConstraint) and item.name is not None
    }

    assert {
        "ck_communication_jurisdiction_rule_window_pair",
        "ck_communication_jurisdiction_rule_frequency_limit_non_negative",
        "ck_communication_jurisdiction_rule_frequency_window_positive",
        "ck_communication_jurisdiction_rule_offset_range",
    } <= checks


def test_suppression_is_independent_of_leads_and_contacts() -> None:
    """Suppression must not vanish when the triggering lead is deleted."""

    table = Base.metadata.tables["communication_suppression"]
    targets = {element.target_fullname for element in table.foreign_keys}

    assert targets == {"tenant.id"}


def test_suppression_history_is_not_unique_per_recipient() -> None:
    """Uniqueness must allow repeated suppressions while keeping history."""

    table = Base.metadata.tables["communication_suppression"]
    constraint = next(
        item
        for item in table.constraints
        if isinstance(item, UniqueConstraint) and item.name == "uq_communication_suppression_event"
    )

    assert tuple(column.name for column in constraint.columns) == (
        "tenant_id",
        "recipient_identifier",
        "channel",
        "captured_at",
        "reason",
        "evidence_ref",
    )


def test_unsubscribe_token_stores_only_a_hash() -> None:
    table = Base.metadata.tables["communication_unsubscribe_token"]

    assert "token" not in table.columns
    assert "token_hash" in table.columns
    assert "consumed_at" in table.columns
