"""Append-only suppression and single-use unsubscribe tokens (CF-061).

This module provides the storage primitives for M6's second send gate:

* append a suppression record when a recipient unsubscribes, complains, hard
  bounces or is manually blocked;
* answer ``is_suppressed`` from the newest matching record;
* issue and consume opaque unsubscribe tokens.

The decision itself is pure and lives in
:mod:`backend.communication.suppression`. This module only reads and writes the
database, and it never sends mail or builds an unsubscribe URL (CF-064 and
CF-108 own those boundaries).

Every comparison against a caller-supplied time goes through
:func:`backend.shared.database.clock.due_reference`, so production predicates
use the database clock while deterministic tests can inject ``now``.

Exception messages never contain the recipient identifier, token or hash.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationChannel,
    CommunicationSuppression,
    CommunicationUnsubscribeToken,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.suppression import (
    SuppressionDecision,
    SuppressionRecord,
    evaluate_suppression,
    normalize_recipient_identifier,
)
from backend.dsr.erasure import (
    HASH_PREFIX,
    SALT_ENVIRONMENT_VARIABLE,
    SuppressionSaltMissingError,
    lookup_identifiers,
    salted_identifier,
)
from backend.shared.database.clock import due_reference

_TOKEN_BYTES = 32

#: Hard cap on how far in the future an unsubscribe token may expire (CF-183).
#: Callers may request a shorter lifetime; anything longer is rejected rather
#: than silently truncated so an issuance bug cannot mint decades-long links.
#: The API exposes this as ``unsubscribe_token_max_ttl_seconds``.
DEFAULT_MAX_UNSUBSCRIBE_TOKEN_TTL = timedelta(days=30)


def _require_aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value


def hash_unsubscribe_token(token: str) -> str:
    """Return the stored SHA-256 hex digest of a plaintext token."""

    if not isinstance(token, str) or not token:
        raise ValueError("token must be a non-empty string")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def append_suppression(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    recipient_identifier: str,
    channel: CommunicationChannel,
    reason: SuppressionReason,
    source: EvidenceSource,
    captured_at: datetime,
    evidence_ref: str,
    policy_version: str,
) -> CommunicationSuppression:
    """Append one suppression record and return it.

    The identifier is normalized before storage. Multiple records for the same
    recipient are expected and kept; readers take the newest.
    """

    _require_aware(captured_at, "captured_at")
    record = CommunicationSuppression(
        tenant_id=tenant_id,
        recipient_identifier=normalize_recipient_identifier(recipient_identifier),
        channel=channel,
        reason=reason,
        source=source,
        captured_at=captured_at,
        evidence_ref=evidence_ref,
        policy_version=policy_version,
    )
    session.add(record)
    await session.flush()
    return record


async def rekey_suppressions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    identifiers: Iterable[str],
    salt: str | None,
    evidence_ref_for: Callable[[UUID], str],
    now: datetime,
) -> int:
    """Rewrite plaintext suppression identifiers to their OD-29 salted hash.

    Both erasure paths share this function so the normal retention purge and a
    DSR erasure leave the same residue: the append-only suppression facts stay,
    the address becomes ``hmac-sha256:...``, the external evidence pointer is
    replaced and ``erased_at`` is stamped. The send-side
    :func:`is_suppressed` matches both forms, so a rewritten row still blocks
    delivery.

    The rewrite only touches rows that still hold the plaintext value, which
    makes repeated calls idempotent. A missing salt fails closed **only when
    there is something to rewrite**: leaving a plaintext identifier behind
    would contradict OD-29, and the caller can retry once configured.
    """

    _require_aware(now, "now")
    plaintext = {
        normalized
        for value in identifiers
        if not (normalized := normalize_recipient_identifier(value)).startswith(HASH_PREFIX)
    }
    if not plaintext:
        return 0

    rows = list(
        (
            await session.scalars(
                select(CommunicationSuppression).where(
                    CommunicationSuppression.tenant_id == tenant_id,
                    CommunicationSuppression.recipient_identifier.in_(plaintext),
                )
            )
        ).all()
    )
    if not rows:
        return 0
    if salt is None:
        raise SuppressionSaltMissingError(
            "an OD-29 salt is required to erase suppression identifiers; "
            f"set {SALT_ENVIRONMENT_VARIABLE}"
        )
    for row in rows:
        row.recipient_identifier = salted_identifier(row.recipient_identifier, salt=salt)
        row.evidence_ref = evidence_ref_for(row.id)
        row.erased_at = now
    await session.flush()
    return len(rows)


async def is_suppressed(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    recipient_identifier: str,
    channel: CommunicationChannel,
    now: datetime | None = None,
) -> SuppressionDecision:
    """Load the visible suppression history and decide.

    Rows captured after ``now`` (or the database clock when ``now`` is
    ``None``) are ignored, so a back-dated check stays deterministic. No row
    means "not suppressed"; it does **not** replace the CF-060 policy check.
    """

    target = normalize_recipient_identifier(recipient_identifier)
    reference = due_reference(now)
    # OD-29: an erased suppression stores only a salted hash of the address.
    # Match both the plaintext form and the configured salted form so an
    # erasure never makes a previously suppressed recipient contactable
    # again. See backend.dsr.erasure for the fail-closed salt contract.
    stored_candidates = lookup_identifiers(target)
    statement = select(CommunicationSuppression).where(
        CommunicationSuppression.tenant_id == tenant_id,
        CommunicationSuppression.recipient_identifier.in_(stored_candidates),
        CommunicationSuppression.channel == channel,
        CommunicationSuppression.captured_at <= reference,
    )
    rows = (await session.scalars(statement)).all()
    records = tuple(
        SuppressionRecord(
            suppression_id=row.id,
            # The decision compares the stored value with the caller's
            # normalized address. A matched salted row is the same subject,
            # so present it under the requested identifier.
            recipient_identifier=target,
            channel=row.channel,
            reason=row.reason,
            source=row.source,
            captured_at=row.captured_at,
        )
        for row in rows
    )
    return evaluate_suppression(
        records,
        recipient_identifier=target,
        channel=channel,
    )


@dataclass(frozen=True, slots=True)
class IssuedUnsubscribeToken:
    """Result of issuing a token. ``token`` is the only plaintext copy."""

    token: str
    token_id: UUID
    expires_at: datetime


async def issue_unsubscribe_token(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    recipient_identifier: str,
    channel: CommunicationChannel,
    issued_at: datetime,
    expires_at: datetime,
    max_ttl: timedelta | None = None,
) -> IssuedUnsubscribeToken:
    """Create a random opaque token and persist only its hash.

    ``max_ttl`` bounds the requested lifetime; it defaults to
    :data:`DEFAULT_MAX_UNSUBSCRIBE_TOKEN_TTL`. A caller asking for a longer
    lifetime gets a ``ValueError`` (fail closed) instead of a silently clamped
    expiry, so an issuance bug is visible rather than hiding behind a shorter
    link.
    """

    _require_aware(issued_at, "issued_at")
    _require_aware(expires_at, "expires_at")
    if expires_at <= issued_at:
        raise ValueError("expires_at must be after issued_at")
    effective_max_ttl = DEFAULT_MAX_UNSUBSCRIBE_TOKEN_TTL if max_ttl is None else max_ttl
    if effective_max_ttl <= timedelta(0):
        raise ValueError("max_ttl must be positive")
    if expires_at - issued_at > effective_max_ttl:
        raise ValueError("expires_at exceeds the maximum unsubscribe token lifetime")

    token = secrets.token_urlsafe(_TOKEN_BYTES)
    row = CommunicationUnsubscribeToken(
        tenant_id=tenant_id,
        token_hash=hash_unsubscribe_token(token),
        recipient_identifier=normalize_recipient_identifier(recipient_identifier),
        channel=channel,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    session.add(row)
    await session.flush()
    return IssuedUnsubscribeToken(token=token, token_id=row.id, expires_at=row.expires_at)


class UnsubscribeTokenError(Exception):
    """Base class for token failures. Messages carry no token or recipient."""


class UnsubscribeTokenInvalidError(UnsubscribeTokenError):
    """The token is unknown, forged or used against the wrong tenant/channel."""


class UnsubscribeTokenExpiredError(UnsubscribeTokenError):
    """The token was valid but its expiry has passed."""


class UnsubscribeTokenAlreadyUsedError(UnsubscribeTokenError):
    """The token was already consumed; replay is rejected."""


@dataclass(frozen=True, slots=True)
class ConsumedUnsubscribeToken:
    """Result of consuming a token: who it unsubscribed and when."""

    token_id: UUID
    recipient_identifier: str
    channel: CommunicationChannel
    consumed_at: datetime


async def consume_unsubscribe_token(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    token: str,
    channel: CommunicationChannel,
    now: datetime | None = None,
) -> ConsumedUnsubscribeToken:
    """Consume a token exactly once, atomically.

    The consuming UPDATE only matches an unconsumed, unexpired row of the same
    tenant and channel, so two concurrent callers cannot both succeed. A
    second call raises :class:`UnsubscribeTokenAlreadyUsedError`; an expired
    token raises :class:`UnsubscribeTokenExpiredError`; anything else is
    reported as invalid without saying whether the token exists.
    """

    token_hash = hash_unsubscribe_token(token)
    reference = due_reference(now)
    result = await session.execute(
        update(CommunicationUnsubscribeToken)
        .where(
            CommunicationUnsubscribeToken.tenant_id == tenant_id,
            CommunicationUnsubscribeToken.token_hash == token_hash,
            CommunicationUnsubscribeToken.channel == channel,
            CommunicationUnsubscribeToken.consumed_at.is_(None),
            CommunicationUnsubscribeToken.expires_at > reference,
        )
        .values(consumed_at=reference)
        .returning(
            CommunicationUnsubscribeToken.id,
            CommunicationUnsubscribeToken.recipient_identifier,
            CommunicationUnsubscribeToken.channel,
            CommunicationUnsubscribeToken.consumed_at,
        )
    )
    row = result.first()
    if row is not None:
        return ConsumedUnsubscribeToken(
            token_id=row.id,
            recipient_identifier=row.recipient_identifier,
            channel=row.channel,
            consumed_at=row.consumed_at,
        )

    existing = await session.scalar(
        select(CommunicationUnsubscribeToken).where(
            CommunicationUnsubscribeToken.tenant_id == tenant_id,
            CommunicationUnsubscribeToken.token_hash == token_hash,
        )
    )
    if existing is None or existing.channel != channel:
        raise UnsubscribeTokenInvalidError("unsubscribe token is not valid")
    if existing.consumed_at is not None:
        raise UnsubscribeTokenAlreadyUsedError("unsubscribe token was already used")
    raise UnsubscribeTokenExpiredError("unsubscribe token has expired")
