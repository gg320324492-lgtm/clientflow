"""Pure suppression decision (CF-061).

A suppression check answers one question: *given the suppression history I can
see, is this recipient blocked on this channel right now?* It never touches the
database, the system clock or the network, so the same inputs always produce
the same decision and the branches can be exhausted in unit tests.

The database reader lives in
:mod:`backend.communication.suppression_service`; this module only holds the
decision model and the pure ``evaluate_suppression`` function.

Missing records mean "not suppressed". That is **not** the same as "allowed to
send": the send path must still run the CF-060 policy engine. The two gates are
independent and either one blocks (see ``docs/engineering/cf-061-suppression-service.md``).
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from backend.communication.models import (
    CommunicationChannel,
    EvidenceSource,
    SuppressionReason,
)


def normalize_recipient_identifier(value: str) -> str:
    """Return the canonical lookup form of a recipient identifier.

    Email is the first supported channel. Case folding and trimming make the
    same address match regardless of how the provider or an import wrote it.
    The value is only ever used as a lookup key; it must never be logged.
    """

    if not isinstance(value, str):
        raise TypeError("recipient_identifier must be a string")
    normalized = value.strip().casefold()
    if not normalized:
        raise ValueError("recipient_identifier must not be empty")
    return normalized


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SuppressionRecord(_FrozenModel):
    """One suppression row as seen by the pure decision.

    Deliberately excludes the raw recipient identifier: the decision only
    needs the already-normalized value for its own comparison, and keeping the
    identifier out of the result objects keeps it out of logs and API output.
    """

    suppression_id: UUID
    recipient_identifier: str
    channel: CommunicationChannel
    reason: SuppressionReason
    source: EvidenceSource
    captured_at: datetime

    @field_validator("recipient_identifier")
    @classmethod
    def _normalize_identifier(cls, value: str) -> str:
        return normalize_recipient_identifier(value)

    @field_validator("captured_at")
    @classmethod
    def _aware_capture(cls, value: datetime) -> datetime:
        return _require_aware(value)


class SuppressionDecision(_FrozenModel):
    """Structured answer to a suppression check.

    ``suppressed`` false is the only case where every other field is ``None``.
    The decision carries no recipient identifier, so it is safe to log and to
    return from an API boundary.
    """

    suppressed: bool
    reason: SuppressionReason | None = None
    source: EvidenceSource | None = None
    captured_at: datetime | None = None
    suppression_id: UUID | None = None

    @field_validator("captured_at")
    @classmethod
    def _aware_capture(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _require_aware(value)


NOT_SUPPRESSED = SuppressionDecision(suppressed=False)
"""Shared "no record found" result. Frozen and empty, so it is safe to reuse."""


def evaluate_suppression(
    records: tuple[SuppressionRecord, ...],
    *,
    recipient_identifier: str,
    channel: CommunicationChannel,
    as_of: datetime | None = None,
) -> SuppressionDecision:
    """Decide whether ``recipient_identifier`` is suppressed on ``channel``.

    Only records for the same normalized recipient and channel count. When
    several apply, the newest by ``(captured_at, suppression_id)`` wins; the
    order of ``records`` never matters. ``as_of`` optionally hides rows that
    happened in the future (useful for deterministic tests and replay).
    """

    target = normalize_recipient_identifier(recipient_identifier)
    if as_of is not None:
        _require_aware(as_of)

    candidates = [
        record
        for record in records
        if record.recipient_identifier == target
        and record.channel == channel
        and (as_of is None or record.captured_at <= as_of)
    ]
    if not candidates:
        return NOT_SUPPRESSED

    latest = max(candidates, key=lambda record: (record.captured_at, record.suppression_id))
    return SuppressionDecision(
        suppressed=True,
        reason=latest.reason,
        source=latest.source,
        captured_at=latest.captured_at,
        suppression_id=latest.suppression_id,
    )


class SuppressionGate(_FrozenModel):
    """Combined send gate for the send path built in CF-064.

    Suppression and policy are two independent gates: ``allowed`` is true only
    when *both* pass. This helper exists so callers cannot accidentally let a
    policy ``allowed`` result override a suppression hit.
    """

    suppression: SuppressionDecision
    policy_allowed: bool

    @property
    def allowed(self) -> bool:
        return not self.suppression.suppressed and self.policy_allowed
