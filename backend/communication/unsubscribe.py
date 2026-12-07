"""Public tokenized unsubscribe endpoint logic (CF-108).

The URL token is opaque and the database stores only its SHA-256 digest. The
endpoint accepts no tenant parameter: the token row is located by digest and
its tenant is used for the append-only suppression write. Because the schema
only guarantees uniqueness within a tenant, two rows sharing one digest across
tenants are treated as invalid rather than guessed.

Consumption uses the CF-061 conditional ``UPDATE ... RETURNING`` so exactly one
caller can consume a token. The suppression row is appended in the same
transaction; both commit together. A repeat use returns ``already_used``
instead of silently succeeding.

No plaintext token, recipient or internal id is part of a result object, and
this module never logs one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.models import (
    CommunicationUnsubscribeToken,
    EvidenceSource,
    SuppressionReason,
)
from backend.communication.suppression_service import (
    UnsubscribeTokenAlreadyUsedError,
    UnsubscribeTokenExpiredError,
    UnsubscribeTokenInvalidError,
    append_suppression,
    consume_unsubscribe_token,
    hash_unsubscribe_token,
)

UNSUBSCRIBE_POLICY_PROVENANCE = "unsubscribe:token"
"""Provenance tag for suppression rows created by the public endpoint."""

MAX_TOKEN_LENGTH = 512


class UnsubscribeOutcome(StrEnum):
    """Public outcome of an unsubscribe attempt."""

    UNSUBSCRIBED = "unsubscribed"
    ALREADY_USED = "already_used"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class UnsubscribeResult:
    """A status-only result safe to render or serialize."""

    outcome: UnsubscribeOutcome


async def consume_unsubscribe_link(
    session: AsyncSession,
    *,
    token: str,
    now: datetime | None = None,
) -> UnsubscribeResult:
    """Consume a token and append the UNSUBSCRIBED suppression atomically."""

    if not token or len(token) > MAX_TOKEN_LENGTH:
        return UnsubscribeResult(outcome=UnsubscribeOutcome.INVALID)

    token_hash = hash_unsubscribe_token(token)
    rows = (
        await session.scalars(
            select(CommunicationUnsubscribeToken).where(
                CommunicationUnsubscribeToken.token_hash == token_hash
            )
        )
    ).all()
    if len(rows) != 1:
        await session.rollback()
        return UnsubscribeResult(outcome=UnsubscribeOutcome.INVALID)

    stored = rows[0]
    try:
        consumed = await consume_unsubscribe_token(
            session,
            tenant_id=stored.tenant_id,
            token=token,
            channel=stored.channel,
            now=now,
        )
    except UnsubscribeTokenAlreadyUsedError:
        await session.rollback()
        return UnsubscribeResult(outcome=UnsubscribeOutcome.ALREADY_USED)
    except (UnsubscribeTokenInvalidError, UnsubscribeTokenExpiredError):
        await session.rollback()
        return UnsubscribeResult(outcome=UnsubscribeOutcome.INVALID)

    await append_suppression(
        session,
        tenant_id=stored.tenant_id,
        recipient_identifier=consumed.recipient_identifier,
        channel=consumed.channel,
        reason=SuppressionReason.UNSUBSCRIBED,
        source=EvidenceSource.USER,
        captured_at=consumed.consumed_at,
        evidence_ref=f"unsubscribe-token:{consumed.token_id}",
        policy_version=UNSUBSCRIBE_POLICY_PROVENANCE,
    )
    await session.commit()
    return UnsubscribeResult(outcome=UnsubscribeOutcome.UNSUBSCRIBED)
