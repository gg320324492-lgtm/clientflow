"""Declarative shape of the CF-020 schema. No database required."""

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
from backend.leads.contacts.models import ContactIdentifierType
from backend.leads.domain.models import (
    LeadActivityActorType,
    LeadActivityType,
    QualificationState,
    SourceEventProcessingState,
)
from backend.shared.database.base import Base

LEAD_TABLES = {
    "contact",
    "contact_identifier",
    "lead",
    "lead_source_event",
    "lead_activity_event",
}


def test_lead_tables_are_registered() -> None:
    assert set(Base.metadata.tables) >= LEAD_TABLES


def test_every_lead_table_is_tenant_owned() -> None:
    for table_name in LEAD_TABLES:
        table = Base.metadata.tables[table_name]
        assert "tenant_id" in table.columns, table_name
        tenant_fk = next(
            fk
            for fk in table.foreign_keys
            if fk.parent.name == "tenant_id" and fk.target_fullname == "tenant.id"
        )
        assert tenant_fk.ondelete == "CASCADE", table_name


def test_cross_tenant_references_use_composite_foreign_keys() -> None:
    expected = {
        "fk_contact_identifier_tenant_contact": (
            "contact_identifier",
            "contact_id",
            ("contact.tenant_id", "contact.id"),
        ),
        "fk_lead_tenant_contact": (
            "lead",
            "contact_id",
            ("contact.tenant_id", "contact.id"),
        ),
        "fk_lead_tenant_assigned_membership": (
            "lead",
            "assigned_membership_id",
            ("membership.tenant_id", "membership.id"),
        ),
        "fk_lead_source_event_tenant_lead": (
            "lead_source_event",
            "lead_id",
            ("lead.tenant_id", "lead.id"),
        ),
        "fk_lead_activity_event_tenant_lead": (
            "lead_activity_event",
            "lead_id",
            ("lead.tenant_id", "lead.id"),
        ),
    }
    for constraint_name, (table_name, column_name, target) in expected.items():
        table = Base.metadata.tables[table_name]
        composite = next(
            constraint
            for constraint in table.constraints
            if isinstance(constraint, ForeignKeyConstraint) and constraint.name == constraint_name
        )
        assert tuple(column.name for column in composite.columns) == (
            "tenant_id",
            column_name,
        )
        assert tuple(element.target_fullname for element in composite.elements) == target


def test_membership_exposes_a_composite_key_for_tenant_aware_foreign_keys() -> None:
    membership = Base.metadata.tables["membership"]
    constraint = next(
        item
        for item in membership.constraints
        if isinstance(item, UniqueConstraint) and item.name == "uq_membership_tenant_id_id"
    )
    assert tuple(column.name for column in constraint.columns) == ("tenant_id", "id")


def test_one_contact_may_have_many_leads() -> None:
    lead = Base.metadata.tables["lead"]
    unique_sets = {
        tuple(column.name for column in item.columns)
        for item in lead.constraints
        if isinstance(item, UniqueConstraint)
    }
    assert ("tenant_id", "contact_id") not in unique_sets
    assert ("contact_id",) not in unique_sets


def test_source_event_identity_is_unique_per_tenant_endpoint() -> None:
    event = Base.metadata.tables["lead_source_event"]
    constraint = next(
        item
        for item in event.constraints
        if isinstance(item, UniqueConstraint)
        and item.name == "uq_lead_source_event_tenant_endpoint_idempotency"
    )
    assert tuple(column.name for column in constraint.columns) == (
        "tenant_id",
        "endpoint_id",
        "idempotency_key",
    )


def test_activity_event_has_no_mutable_timestamp() -> None:
    activity = Base.metadata.tables["lead_activity_event"]
    assert "updated_at" not in activity.columns
    assert "occurred_at" in activity.columns
    assert "created_at" in activity.columns


def test_check_constraints_are_present() -> None:
    expected = {
        "contact": {"ck_contact_display_name_present"},
        "contact_identifier": {
            "ck_contact_identifier_normalized_value_present",
            "ck_contact_identifier_identifier_type_valid",
            "ck_contact_identifier_confidence_range",
        },
        "lead": {
            "ck_lead_source_present",
            "ck_lead_lifecycle_state_present",
            "ck_lead_qualification_state_valid",
        },
        "lead_source_event": {
            "ck_lead_source_event_processing_state_valid",
            "ck_lead_source_event_payload_hash_present",
        },
        "lead_activity_event": {
            "ck_lead_activity_event_activity_type_valid",
            "ck_lead_activity_event_actor_type_valid",
        },
    }
    for table_name, names in expected.items():
        actual = {
            constraint.name
            for constraint in Base.metadata.tables[table_name].constraints
            if isinstance(constraint, CheckConstraint)
        }
        assert names <= actual, table_name


def test_enum_values_match_the_state_machines() -> None:
    assert {member.value for member in QualificationState} == {
        "not_started",
        "processing",
        "qualified",
        "needs_review",
        "unqualified",
        "error",
    }
    assert {member.value for member in ContactIdentifierType} == {
        "email",
        "phone",
        "external_id",
    }
    assert {member.value for member in SourceEventProcessingState} == {
        "received",
        "processing",
        "processed",
        "failed",
    }
    assert {member.value for member in LeadActivityActorType} == {
        "system",
        "user",
        "integration",
        "ai",
    }
    assert LeadActivityType.NOTE.value == "note"
