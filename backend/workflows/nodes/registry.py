"""The canonical typed node registry (CF-043, ADR-013).

The registry is the single authority for what a workflow graph may contain.
Module Design §Node registry and ADR-009 fix the P0/P1 surface:

* the only trigger is ``InboundWebhookTrigger`` and it is not editable;
* exactly nine approved nodes: ``Validate``, ``Normalize``, ``ResolveContact``,
  ``Qualify``, ``HumanReview``, ``CRMUpsert``, ``SendEmail``, ``WaitUntil``,
  ``StopCondition``;
* ``EventIdempotency`` is an ingress invariant, not a node;
* ``Notify`` is deferred to P2 and is not registered.

No entry here executes a node, calls a provider or reads a credential. Entries
declare the typed configuration/output schemas and the metadata a future
runtime will need.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from pydantic import BaseModel

from backend.workflows.nodes.errors import (
    UnknownNodeTypeError,
    UnsupportedNodeVersionError,
)
from backend.workflows.nodes.schemas import (
    CrmUpsertConfig,
    CrmUpsertOutput,
    HumanReviewConfig,
    HumanReviewOutput,
    InboundWebhookTriggerConfig,
    InboundWebhookTriggerOutput,
    NormalizeConfig,
    NormalizeOutput,
    QualifyConfig,
    QualifyOutput,
    ResolveContactConfig,
    ResolveContactOutput,
    SendEmailConfig,
    SendEmailOutput,
    StopConditionConfig,
    StopConditionOutput,
    ValidateConfig,
    ValidateOutput,
    WaitUntilConfig,
    WaitUntilOutput,
)

NODE_REGISTRY_VERSION = 1
"""Version of the registry contract itself (not of an individual node)."""


class NodeKind(StrEnum):
    """Canonical ``type`` value stored in a workflow graph."""

    INBOUND_WEBHOOK_TRIGGER = "InboundWebhookTrigger"
    VALIDATE = "Validate"
    NORMALIZE = "Normalize"
    RESOLVE_CONTACT = "ResolveContact"
    QUALIFY = "Qualify"
    HUMAN_REVIEW = "HumanReview"
    CRM_UPSERT = "CRMUpsert"
    SEND_EMAIL = "SendEmail"
    WAIT_UNTIL = "WaitUntil"
    STOP_CONDITION = "StopCondition"


class NodeRole(StrEnum):
    """Structural role used by the graph validator."""

    TRIGGER = "trigger"
    ACTION = "action"
    TERMINAL = "terminal"


class NodeDurability(StrEnum):
    """Whether the node must be backed by the durable scheduler."""

    IMMEDIATE = "immediate"
    DURABLE = "durable"


class NodeSideEffect(StrEnum):
    """Declared future side effect; nothing in this card performs it."""

    NONE = "none"
    CRM_WRITE = "crm_write"
    EMAIL_SEND = "email_send"


TRIGGER_NODE_TYPE = NodeKind.INBOUND_WEBHOOK_TRIGGER
"""The only trigger type; a graph may not substitute another one."""

APPROVED_NODE_TYPES: tuple[NodeKind, ...] = (
    NodeKind.VALIDATE,
    NodeKind.NORMALIZE,
    NodeKind.RESOLVE_CONTACT,
    NodeKind.QUALIFY,
    NodeKind.HUMAN_REVIEW,
    NodeKind.CRM_UPSERT,
    NodeKind.SEND_EMAIL,
    NodeKind.WAIT_UNTIL,
    NodeKind.STOP_CONDITION,
)
"""Exactly the nine P0/P1 approved nodes; ``Notify`` is deliberately absent."""

INGRESS_INVARIANT_NODE_TYPES = frozenset({"EventIdempotency"})
"""Names that look like nodes but are enforced by ingress, not the graph."""

DEFERRED_NODE_TYPES: Mapping[str, str] = MappingProxyType(
    {"Notify": "Notify is a P2 node and is not part of the P0/P1 registry."}
)


@dataclass(frozen=True, slots=True)
class NodeDefinition:
    """Typed description of one approved node type."""

    type_name: NodeKind
    role: NodeRole
    editable: bool
    durability: NodeDurability
    side_effect: NodeSideEffect
    config_model: type[BaseModel]
    output_model: type[BaseModel]
    description: str
    versions: tuple[int, ...] = (1,)

    @property
    def type_value(self) -> str:
        return self.type_name.value


def _define(
    type_name: NodeKind,
    *,
    role: NodeRole,
    editable: bool,
    durability: NodeDurability,
    side_effect: NodeSideEffect,
    config_model: type[BaseModel],
    output_model: type[BaseModel],
    description: str,
) -> NodeDefinition:
    return NodeDefinition(
        type_name=type_name,
        role=role,
        editable=editable,
        durability=durability,
        side_effect=side_effect,
        config_model=config_model,
        output_model=output_model,
        description=description,
    )


NODE_REGISTRY: Mapping[NodeKind, NodeDefinition] = MappingProxyType(
    {
        NodeKind.INBOUND_WEBHOOK_TRIGGER: _define(
            NodeKind.INBOUND_WEBHOOK_TRIGGER,
            role=NodeRole.TRIGGER,
            editable=False,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=InboundWebhookTriggerConfig,
            output_model=InboundWebhookTriggerOutput,
            description=(
                "Fixed ingress trigger created from a webhook endpoint; never edited in a graph."
            ),
        ),
        NodeKind.VALIDATE: _define(
            NodeKind.VALIDATE,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=ValidateConfig,
            output_model=ValidateOutput,
            description="Reject payloads missing required canonical fields.",
        ),
        NodeKind.NORMALIZE: _define(
            NodeKind.NORMALIZE,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=NormalizeConfig,
            output_model=NormalizeOutput,
            description="Normalise email and phone fields without external lookup.",
        ),
        NodeKind.RESOLVE_CONTACT: _define(
            NodeKind.RESOLVE_CONTACT,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=ResolveContactConfig,
            output_model=ResolveContactOutput,
            description="Match the enquiry to a Contact; ambiguity routes to review.",
        ),
        NodeKind.QUALIFY: _define(
            NodeKind.QUALIFY,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=QualifyConfig,
            output_model=QualifyOutput,
            description="Apply versioned qualification rules to the Lead.",
        ),
        NodeKind.HUMAN_REVIEW: _define(
            NodeKind.HUMAN_REVIEW,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=HumanReviewConfig,
            output_model=HumanReviewOutput,
            description="Create a human review task and pause the branch.",
        ),
        NodeKind.CRM_UPSERT: _define(
            NodeKind.CRM_UPSERT,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.CRM_WRITE,
            config_model=CrmUpsertConfig,
            output_model=CrmUpsertOutput,
            description="Declare a CRM upsert; execution belongs to a later card.",
        ),
        NodeKind.SEND_EMAIL: _define(
            NodeKind.SEND_EMAIL,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.EMAIL_SEND,
            config_model=SendEmailConfig,
            output_model=SendEmailOutput,
            description="Declare an email send; execution belongs to a later card.",
        ),
        NodeKind.WAIT_UNTIL: _define(
            NodeKind.WAIT_UNTIL,
            role=NodeRole.ACTION,
            editable=True,
            durability=NodeDurability.DURABLE,
            side_effect=NodeSideEffect.NONE,
            config_model=WaitUntilConfig,
            output_model=WaitUntilOutput,
            description="Durable wait using a due field, offset and scheduler job type.",
        ),
        NodeKind.STOP_CONDITION: _define(
            NodeKind.STOP_CONDITION,
            role=NodeRole.TERMINAL,
            editable=True,
            durability=NodeDurability.IMMEDIATE,
            side_effect=NodeSideEffect.NONE,
            config_model=StopConditionConfig,
            output_model=StopConditionOutput,
            description="Terminate the branch with a recorded outcome.",
        ),
    }
)


def get_node_definition(type_name: str) -> NodeDefinition:
    """Resolve one approved node type or raise a registry error.

    A name is never accepted by prefix, case-folding or alias; the registry is
    the sole authority.
    """
    if type_name in INGRESS_INVARIANT_NODE_TYPES:
        raise UnknownNodeTypeError(
            f"{type_name} is an ingress invariant and cannot be a workflow node."
        )
    deferred = DEFERRED_NODE_TYPES.get(type_name)
    if deferred is not None:
        raise UnknownNodeTypeError(deferred)

    try:
        kind = NodeKind(type_name)
    except ValueError as error:
        raise UnknownNodeTypeError(
            f"Unknown node type {type_name!r}; only approved registry types are allowed."
        ) from error
    return NODE_REGISTRY[kind]


def ensure_supported_version(definition: NodeDefinition, version: int) -> None:
    """Reject a node version the registry does not define."""
    if version not in definition.versions:
        supported = ", ".join(str(item) for item in definition.versions)
        raise UnsupportedNodeVersionError(
            f"Node type {definition.type_value} supports version(s) {supported}, not {version}."
        )


def iter_node_definitions() -> tuple[NodeDefinition, ...]:
    """Return the trigger plus the nine approved nodes in registry order."""
    return (
        NODE_REGISTRY[NodeKind.INBOUND_WEBHOOK_TRIGGER],
        *(NODE_REGISTRY[kind] for kind in APPROVED_NODE_TYPES),
    )
