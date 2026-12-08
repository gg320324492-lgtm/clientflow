"""Typed node registry contents and invariants (CF-043).

Synthetic data only. These tests assert that the registry - not a graph author -
is the single authority for approved node types and that no entry can execute
anything.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.workflows.nodes import (
    APPROVED_NODE_TYPES,
    NODE_REGISTRY_VERSION,
    TRIGGER_NODE_TYPE,
    NodeDurability,
    NodeKind,
    NodeRole,
    NodeSideEffect,
    UnknownNodeTypeError,
    UnsupportedNodeVersionError,
    get_node_definition,
    iter_node_definitions,
)
from backend.workflows.nodes.registry import ensure_supported_version
from backend.workflows.nodes.schemas import (
    CrmUpsertConfig,
    SendEmailConfig,
    WaitUntilConfig,
)
from backend.workflows.runtime.jobs import DurableJobType

_APPROVED = {
    "Validate",
    "Normalize",
    "ResolveContact",
    "Qualify",
    "HumanReview",
    "CRMUpsert",
    "SendEmail",
    "WaitUntil",
    "StopCondition",
}


def test_registry_exposes_exactly_the_nine_approved_nodes() -> None:
    assert {kind.value for kind in APPROVED_NODE_TYPES} == _APPROVED
    assert len(APPROVED_NODE_TYPES) == 9
    assert TRIGGER_NODE_TYPE is NodeKind.INBOUND_WEBHOOK_TRIGGER
    assert NODE_REGISTRY_VERSION == 1


def test_registry_contains_trigger_plus_nine_nodes_and_no_p2_nodes() -> None:
    definitions = iter_node_definitions()
    assert len(definitions) == 10
    names = {definition.type_value for definition in definitions}
    assert names == _APPROVED | {"InboundWebhookTrigger"}
    assert "Notify" not in names
    assert "EventIdempotency" not in names


def test_trigger_is_fixed_and_not_editable() -> None:
    trigger = get_node_definition("InboundWebhookTrigger")
    assert trigger.role is NodeRole.TRIGGER
    assert trigger.editable is False
    assert trigger.versions == (1,)


def test_only_the_trigger_is_non_editable() -> None:
    editable = {
        definition.type_value for definition in iter_node_definitions() if definition.editable
    }
    assert editable == _APPROVED


def test_wait_until_is_durable_and_declares_scheduler_fields() -> None:
    wait_until = get_node_definition("WaitUntil")
    assert wait_until.durability is NodeDurability.DURABLE
    schema = WaitUntilConfig.model_json_schema()
    assert {"due_field", "offset_seconds", "scheduler_job_type"} <= set(schema["properties"])


def test_crm_and_email_are_declared_types_without_credentials_or_body() -> None:
    crm = get_node_definition("CRMUpsert")
    email = get_node_definition("SendEmail")
    assert crm.side_effect is NodeSideEffect.CRM_WRITE
    assert email.side_effect is NodeSideEffect.EMAIL_SEND

    crm_fields = set(CrmUpsertConfig.model_json_schema()["properties"])
    email_fields = set(SendEmailConfig.model_json_schema()["properties"])
    assert "connection_ref" in crm_fields
    assert not crm_fields & {"api_key", "token", "secret", "credential"}
    assert not email_fields & {"body", "html", "recipient", "api_key", "password"}


def test_every_entry_has_typed_input_and_output_schemas() -> None:
    for definition in iter_node_definitions():
        config_schema = definition.config_model.model_json_schema()
        output_schema = definition.output_model.model_json_schema()
        assert isinstance(config_schema.get("properties", {}), dict)
        assert isinstance(output_schema.get("properties", {}), dict)
        assert output_schema["properties"], definition.type_value


def test_registry_accepts_only_version_one() -> None:
    validate = get_node_definition("Validate")
    ensure_supported_version(validate, 1)
    with pytest.raises(UnsupportedNodeVersionError):
        ensure_supported_version(validate, 2)


def test_unknown_deferred_and_invariant_names_are_rejected() -> None:
    with pytest.raises(UnknownNodeTypeError, match="Unknown node type"):
        get_node_definition("ManualTrigger")
    with pytest.raises(UnknownNodeTypeError, match="P2"):
        get_node_definition("Notify")
    with pytest.raises(UnknownNodeTypeError, match="ingress invariant"):
        get_node_definition("EventIdempotency")


def test_config_schemas_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        CrmUpsertConfig.model_validate({"connection_ref": "conn-1", "api_key": "not-allowed"})
    with pytest.raises(ValidationError):
        SendEmailConfig.model_validate(
            {
                "template_ref": "welcome",
                "from_alias_ref": "hello",
                "body": "free text must not be graph data",
            }
        )


def test_wait_until_scheduler_job_type_names_a_durable_job() -> None:
    """The WaitUntil literal must resolve to a real durable job type (CF-111B)."""
    assert WaitUntilConfig().scheduler_job_type == DurableJobType.WAIT_WORKFLOW_STEP.value
