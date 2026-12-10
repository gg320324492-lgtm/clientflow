"""Read side of an ambiguous ``ResolveContact`` park (CF-143).

CF-142 stores only the candidate *ids* on the parked step's flat output summary
because the step read boundary redacts personal attributes (CF-135). An
operator, however, cannot choose between bare UUIDs. This service joins those
ids back to tenant-owned contacts and returns only the safe identity fields
(display name and company); email and phone never leave the contact tables.

It is deliberately read-only and never accepts a caller-supplied id list: the
candidates come from the step the caller is allowed to inspect, so there is no
way to use this endpoint to probe contacts outside the parked decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from backend.leads.contacts.summaries import (
    ContactSummary,
    ContactSummaryRepository,
)
from backend.workflows.runtime.errors import WorkflowStepRunNotFoundError
from backend.workflows.runtime.service import (
    WorkflowRuntimeService,
    candidate_contact_ids,
)


@dataclass(frozen=True, slots=True)
class StepCandidatePage:
    """The safe contact summaries for one parked step, plus truncation facts."""

    candidates: list[ContactSummary]
    candidate_count: int
    candidates_truncated: bool


def _stored_int(summary: dict[str, Any], key: str) -> int | None:
    value = summary.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


class StepCandidateService:
    """Project the stored candidate ids of one parked step back to contacts."""

    def __init__(
        self,
        runtime: WorkflowRuntimeService,
        contacts: ContactSummaryRepository,
    ) -> None:
        self._runtime = runtime
        self._contacts = contacts

    async def list_candidates(
        self,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
    ) -> StepCandidatePage:
        # ``get_run`` scopes the read to the caller's tenant; ``get_step`` then
        # behaves like a missing step when it belongs to another tenant.
        await self._runtime.get_run(tenant_id, run_id)
        step = await self._runtime.get_step(tenant_id, step_run_id)
        if step.run_id != run_id:
            raise WorkflowStepRunNotFoundError(step_run_id)

        summary = step.output_summary or {}
        candidate_ids = candidate_contact_ids(summary)
        if not candidate_ids:
            # A non-candidate step (or an unambiguous ResolveContact) returns an
            # empty list rather than inventing identities.
            return StepCandidatePage(
                candidates=[],
                candidate_count=_stored_int(summary, "candidate_count") or 0,
                candidates_truncated=False,
            )

        summaries = await self._contacts.list_summaries(
            tenant_id=tenant_id,
            contact_ids=candidate_ids,
        )
        by_id = {item.id: item for item in summaries}
        # Preserve the stored candidate order. An id whose contact was deleted
        # after the step parked is dropped so the UI never offers a hidden row.
        candidates = [
            by_id[contact_id] for contact_id in candidate_ids if contact_id in by_id
        ]

        stored_truncated = summary.get("candidates_truncated") is True
        candidate_count = _stored_int(summary, "candidate_count") or len(candidate_ids)
        return StepCandidatePage(
            candidates=candidates,
            candidate_count=candidate_count,
            candidates_truncated=stored_truncated or len(candidates) < len(candidate_ids),
        )
