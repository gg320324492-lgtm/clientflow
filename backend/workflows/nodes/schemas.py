"""Typed configuration and output schemas for the P0/P1 node registry (CF-043).

Each approved node has one *configuration* schema (the editable ``config``
object in a graph) and one *output* schema (the data the node is contracted to
emit once a future runtime executes it). Both use ``extra="forbid"`` so a typo
or an unknown field is rejected instead of silently stored.

This module is intentionally declarative. It does not call a CRM, send email,
read credentials or execute a workflow; the CRM/email nodes only describe the
shape of their future input and output (ADR-009, CF-043 scope).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class NodeConfig(BaseModel):
    """Base configuration object stored under a node's ``config`` key."""

    model_config = ConfigDict(extra="forbid")


class NodeOutput(BaseModel):
    """Base contract for the data a node emits after a future execution."""

    model_config = ConfigDict(extra="forbid")


# -- trigger ---------------------------------------------------------


class InboundWebhookTriggerConfig(NodeConfig):
    """The trigger has no editable configuration (Module Design §Node registry)."""


class InboundWebhookTriggerOutput(NodeOutput):
    """Identity of the accepted ingress event handed to the first node."""

    event_id: UUID
    source: str
    received_at: datetime


# -- approved nodes --------------------------------------------------


class ValidateConfig(NodeConfig):
    """Require canonical fields before the rest of the workflow runs."""

    required_fields: list[str] = Field(default_factory=lambda: ["email"])
    allow_extra_fields: bool = True


class ValidateOutput(NodeOutput):
    accepted: bool
    issues: list[str] = Field(default_factory=list)


class NormalizeConfig(NodeConfig):
    """Normalisation policy; no external lookup is performed."""

    email_lowercase: bool = True
    trim_whitespace: bool = True
    phone_format: Literal["e164"] = "e164"


class NormalizeOutput(NodeOutput):
    email: str | None = None
    phone: str | None = None


def _default_match_on() -> list[Literal["email", "phone"]]:
    return ["email"]


class ResolveContactConfig(NodeConfig):
    """Contact matching policy. Ambiguous matches always go to HumanReview."""

    match_on: list[Literal["email", "phone"]] = Field(default_factory=_default_match_on)
    ambiguous_policy: Literal["human_review"] = "human_review"
    min_confidence: float = Field(default=0.8, ge=0.0, le=1.0)


class ResolveContactOutput(NodeOutput):
    contact_id: UUID | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    ambiguous: bool = False
    # CF-142: when the match is parked, the operator needs the candidates to
    # choose from. The run history rejects nested payloads and truncates any
    # string at 512 characters, so this flat list is capped (see
    # ``ResolveContactExecutor._MAX_STORED_CANDIDATES``). ``candidate_count``
    # is the true number of matches; when it exceeds the stored list,
    # ``candidates_truncated`` is set so a caller never mistakes an omitted
    # candidate for "does not exist".
    candidate_contact_ids: list[UUID] = Field(default_factory=list)
    candidate_count: int = 0
    candidates_truncated: bool = False


class QualifyConfig(NodeConfig):
    """Qualification policy selection.

    ``rules_ref`` is the registered policy version handed to
    ``resolve_policy``. An unknown version fails the step permanently; it never
    falls back to the default policy, because a silent fallback would qualify
    leads under rules the graph author did not choose (CF-145).
    """

    rules_ref: str = Field(min_length=1, max_length=120)


class QualifyOutput(NodeOutput):
    """The verdict of one deterministic qualification policy evaluation.

    ``outcome`` is the policy engine's three-state answer. ``qualified`` is the
    boolean a downstream branch reads, and it is true only for
    ``outcome == "qualified"``: a ``needs_review`` verdict is *not* qualified,
    so a branch can never treat "a person must look at this" as a yes.
    """

    outcome: Literal["qualified", "not_qualified", "needs_review"]
    qualified: bool
    policy_version: str
    deciding_rule_id: str
    extraction_version: int


class HumanReviewConfig(NodeConfig):
    reason: str = Field(min_length=1, max_length=200)
    priority: Literal["normal", "high"] = "normal"


class HumanReviewOutput(NodeOutput):
    """Output of a step that stopped for a human decision.

    There is no separate review-task table. The parked step *is* the review
    task: it holds the ``needs_review`` state and every decision is appended
    to ``workflow_step_review`` for that step. ``review_task_id`` therefore
    carries the step's id, and ``disposition`` starts as ``pending`` and is
    rewritten to ``approved``/``rejected`` when the review is resolved
    (CF-136).
    """

    review_task_id: UUID
    disposition: Literal["pending", "approved", "rejected"] = "pending"


class CrmUpsertConfig(NodeConfig):
    """Declarative CRM upsert settings.

    ``connection_ref`` is an opaque reference to a stored connection; no
    credential value is ever part of a graph. This card never calls the CRM.
    """

    provider: Literal["highlevel"] = "highlevel"
    connection_ref: str = Field(min_length=1, max_length=120)
    upsert_mode: Literal["create_or_update"] = "create_or_update"


class CrmUpsertOutput(NodeOutput):
    operation_id: UUID
    external_id: str


class SendEmailConfig(NodeConfig):
    """Declarative email settings. Bodies and recipients are not graph data."""

    template_ref: str = Field(min_length=1, max_length=120)
    from_alias_ref: str = Field(min_length=1, max_length=120)
    purpose: Literal["transactional", "marketing"] = "transactional"


class SendEmailOutput(NodeOutput):
    operation_id: UUID
    status: Literal["queued", "sent", "outcome_unknown"] = "queued"


class WaitUntilConfig(NodeConfig):
    """Durable wait contract.

    The due time is computed from a step field plus an offset and handed to the
    durable scheduler (``available_at``), never to an in-process sleep. This
    card only defines the schema; it does not wait or schedule anything.
    """

    due_field: str = Field(default="received_at", min_length=1, max_length=120)
    offset_seconds: int = Field(default=0, ge=0, le=2_592_000)
    scheduler_job_type: Literal["workflow.step.wait_until"] = "workflow.step.wait_until"


class WaitUntilOutput(NodeOutput):
    due_at: datetime


class StopConditionConfig(NodeConfig):
    outcome: Literal["completed", "suppressed", "disqualified", "no_match"] = "completed"
    reason: str = Field(min_length=1, max_length=200)


class StopConditionOutput(NodeOutput):
    terminal: bool = True
    outcome: str
