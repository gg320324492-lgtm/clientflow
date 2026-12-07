"""Expiring, single-use action proposals for safe manual retries (CF-110).

The CF-044 retry path already re-checks every safety precondition on the
server. This module adds the two pieces the V0.2.1 specification requires on
top of it:

1. a read-only *preview* that never mutates state (delegated to
   :class:`~backend.workflows.runtime.retry_service.RetryService.preview`);
2. a short-lived proposal whose plaintext confirmation token is returned
   exactly once and stored only as a SHA-256 hash.

Confirmation re-validates the current tenant, actor membership, proposal
status, expiry, scope and token, then delegates to the retry service, which
re-reads run/step state, the error taxonomy and the external-operation ledger.
Only when all of those pass does it append a new ``WorkflowStepAttempt``.

The proposal flow deliberately does not implement CF-113 pause semantics or
perform any provider call.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from backend.workflows.runtime.errors import (
    ActionProposalExpiredError,
    ActionProposalNotFoundError,
    ActionProposalNotUsableError,
    ActionProposalScopeMismatchError,
    ActionProposalTokenInvalidError,
    RetryNotAllowedError,
)
from backend.workflows.runtime.models import ActionProposal, ActionProposalStatus
from backend.workflows.runtime.proposal_repository import ActionProposalRepository
from backend.workflows.runtime.retry import utc_now
from backend.workflows.runtime.retry_service import RetryResult, RetryService

#: The only action type this card issues.
RETRY_ACTION_TYPE = "workflow_step.retry"
RETRY_TARGET_TYPE = "workflow_step_run"

#: Confirmation windows are short by design; a stale intent must re-preview.
DEFAULT_TTL_SECONDS = 600
MIN_TTL_SECONDS = 30
MAX_TTL_SECONDS = 900


def new_confirmation_token() -> str:
    """Return a fresh, high-entropy one-time token (never persisted as-is)."""
    return secrets.token_urlsafe(32)


def hash_confirmation_token(token: str) -> str:
    """Return the SHA-256 hex digest stored for a confirmation token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _token_matches(token: str, stored_hash: str | None) -> bool:
    if stored_hash is None:
        return False
    return hmac.compare_digest(hash_confirmation_token(token), stored_hash)


def _fingerprint(run_id: UUID, step_run_id: UUID, acknowledge_review: bool) -> str:
    material = f"{run_id}:{step_run_id}:{int(acknowledge_review)}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ProposalResult:
    """A freshly created proposal; ``confirmation_token`` is shown once."""

    proposal_id: UUID
    run_id: UUID
    step_run_id: UUID
    status: ActionProposalStatus
    expires_at: datetime
    confirmation_token: str


@dataclass(frozen=True, slots=True)
class ProposalView:
    """A proposal without its token material."""

    proposal_id: UUID
    run_id: UUID
    step_run_id: UUID
    status: ActionProposalStatus
    expires_at: datetime
    created_at: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    result_reference: str | None


class ActionProposalService:
    """Issue, confirm and cancel single-use retry confirmations."""

    def __init__(
        self,
        repository: ActionProposalRepository,
        retry_service: RetryService,
        *,
        ttl: timedelta = timedelta(seconds=DEFAULT_TTL_SECONDS),
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        seconds = ttl.total_seconds()
        if not MIN_TTL_SECONDS <= seconds <= MAX_TTL_SECONDS:
            raise ValueError(
                f"Proposal ttl must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS} seconds."
            )
        self._repository = repository
        self._retry = retry_service
        self._ttl = ttl
        self._clock = clock

    async def propose(
        self,
        tenant_id: UUID,
        actor_membership_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
        *,
        acknowledge_review: bool = False,
    ) -> ProposalResult:
        """Validate eligibility read-only, then persist one proposal."""
        preview = await self._retry.preview(tenant_id, run_id, step_run_id=step_run_id)
        item = next(
            (entry for entry in preview.items if entry.step_run_id == step_run_id),
            None,
        )
        if item is None:
            raise RetryNotAllowedError(step_run_id, "step_not_found", "Step is not in this run.")
        if not item.retryable:
            raise RetryNotAllowedError(step_run_id, item.reason.value, item.detail)
        if item.requires_review_ack and not acknowledge_review:
            raise RetryNotAllowedError(
                step_run_id,
                "needs_review",
                "Explicit review acknowledgement is required.",
            )

        now = self._clock()
        token = new_confirmation_token()
        proposal = ActionProposal(
            id=uuid4(),
            tenant_id=tenant_id,
            actor_membership_id=actor_membership_id,
            action_type=RETRY_ACTION_TYPE,
            target_type=RETRY_TARGET_TYPE,
            target_id=step_run_id,
            target_step_run_id=step_run_id,
            target_label=f"workflow_step_run:{step_run_id}",
            effect_summary="Retry one failed workflow step attempt.",
            scope_json={
                "run_id": str(run_id),
                "step_run_id": str(step_run_id),
                "acknowledge_review": acknowledge_review,
            },
            required_permission="operation:retry",
            permission_basis={"role": "server-enforced", "checked_at": now.isoformat()},
            payload_fingerprint=_fingerprint(run_id, step_run_id, acknowledge_review),
            status=ActionProposalStatus.PROPOSED,
            confirmation_token_hash=hash_confirmation_token(token),
            expires_at=now + self._ttl,
            created_at=now,
        )
        await self._repository.add(proposal)
        await self._repository.commit()
        return ProposalResult(
            proposal_id=proposal.id,
            run_id=run_id,
            step_run_id=step_run_id,
            status=proposal.status,
            expires_at=proposal.expires_at,
            confirmation_token=token,
        )

    async def confirm(
        self,
        tenant_id: UUID,
        actor_membership_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
        proposal_id: UUID,
        *,
        confirmation_token: str,
        reason: str,
    ) -> RetryResult:
        """Redeem the token once and, if state still allows, append an attempt."""
        now = self._clock()
        proposal = await self._repository.get(tenant_id, proposal_id, for_update=True)
        if proposal is None:
            raise ActionProposalNotFoundError(proposal_id)

        self._require_same_actor(proposal, actor_membership_id)
        self._require_scope(proposal, run_id, step_run_id)
        if proposal.status is ActionProposalStatus.EXPIRED:
            raise ActionProposalExpiredError(proposal_id)
        if proposal.status is not ActionProposalStatus.PROPOSED:
            raise ActionProposalNotUsableError(proposal_id, proposal.status.value)
        if now >= proposal.expires_at:
            await self._mark_expired(proposal)
            raise ActionProposalExpiredError(proposal_id)
        if not _token_matches(confirmation_token, proposal.confirmation_token_hash):
            raise ActionProposalTokenInvalidError()

        acknowledge_review = bool(proposal.scope_json.get("acknowledge_review"))
        result = await self._retry.retry(
            tenant_id,
            run_id,
            step_run_id,
            reason=reason,
            acknowledge_review=acknowledge_review,
            actor=str(actor_membership_id),
            commit=False,
        )

        proposal.status = ActionProposalStatus.CONFIRMED
        proposal.confirmed_by = actor_membership_id
        proposal.confirmed_at = now
        proposal.result_reference = f"attempt:{result.attempt_number}"
        # The token is spent; keep no redeemable material after confirmation.
        proposal.confirmation_token_hash = None
        await self._repository.commit()
        return result

    async def cancel(
        self,
        tenant_id: UUID,
        actor_membership_id: UUID,
        run_id: UUID,
        proposal_id: UUID,
    ) -> ProposalView:
        """Cancel a still-pending proposal. Cancelling twice is rejected."""
        now = self._clock()
        proposal = await self._repository.get(tenant_id, proposal_id, for_update=True)
        if proposal is None:
            raise ActionProposalNotFoundError(proposal_id)
        self._require_same_actor(proposal, actor_membership_id)
        if proposal.scope_json.get("run_id") != str(run_id):
            raise ActionProposalScopeMismatchError(proposal_id)
        if now >= proposal.expires_at and proposal.status is ActionProposalStatus.PROPOSED:
            await self._mark_expired(proposal)
            raise ActionProposalExpiredError(proposal_id)
        if proposal.status is not ActionProposalStatus.PROPOSED:
            raise ActionProposalNotUsableError(proposal_id, proposal.status.value)
        proposal.status = ActionProposalStatus.CANCELLED
        proposal.cancelled_at = now
        proposal.confirmation_token_hash = None
        await self._repository.commit()
        return _view(proposal)

    # -- helpers -------------------------------------------------------

    async def _mark_expired(self, proposal: ActionProposal) -> None:
        proposal.status = ActionProposalStatus.EXPIRED
        proposal.confirmation_token_hash = None
        await self._repository.commit()

    @staticmethod
    def _require_same_actor(proposal: ActionProposal, actor_membership_id: UUID) -> None:
        if proposal.actor_membership_id != actor_membership_id:
            raise ActionProposalScopeMismatchError(proposal.id)

    @staticmethod
    def _require_scope(proposal: ActionProposal, run_id: UUID, step_run_id: UUID) -> None:
        if proposal.target_id != step_run_id:
            raise ActionProposalScopeMismatchError(proposal.id)
        if proposal.scope_json.get("run_id") != str(run_id):
            raise ActionProposalScopeMismatchError(proposal.id)


def _view(proposal: ActionProposal) -> ProposalView:
    return ProposalView(
        proposal_id=proposal.id,
        run_id=UUID(str(proposal.scope_json["run_id"])),
        step_run_id=proposal.target_id,
        status=proposal.status,
        expires_at=proposal.expires_at,
        created_at=proposal.created_at,
        confirmed_at=proposal.confirmed_at,
        cancelled_at=proposal.cancelled_at,
        result_reference=proposal.result_reference,
    )
