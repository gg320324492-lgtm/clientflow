"""Lease recovery sweeper for the PostgreSQL runtime (CF-042).

A worker that crashes leaves its rows in ``processing`` with a lease that will
expire. This sweeper returns those rows to ``pending``. It is idempotent and
safe to run from several schedulers at once: each ``UPDATE`` only touches rows
whose lease has actually expired.

Recovery never re-executes business logic. It only makes the row claimable
again; the handler and the CF-034 ledger/outbox/run constraints remain the
authority for whether a second attempt is safe.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from backend.workflows.runtime.dispatcher import DurableDispatcher
from backend.workflows.runtime.leasing import utc_now


@dataclass(frozen=True, slots=True)
class RecoveryResult:
    """How many expired leases were returned to pending."""

    outbox_recovered: int = 0
    job_recovered: int = 0

    @property
    def total(self) -> int:
        return self.outbox_recovered + self.job_recovered


class RecoverySweeper:
    """Releases expired leases on both durable sources."""

    def __init__(
        self,
        dispatcher: DurableDispatcher,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._dispatcher = dispatcher
        # Retained for API compatibility; expiry uses the database clock
        # unless the caller pins ``now`` (CF-123).
        self._clock = clock

    async def sweep(self, *, now: datetime | None = None) -> RecoveryResult:
        """Recover expired outbox and job leases once.

        Expiry is decided on the database clock that wrote ``lease_expires_at``
        unless the caller pins ``now``. A host-local clock that lags PostgreSQL
        must not make a genuinely expired lease look live.
        """
        outbox_recovered = await self._dispatcher.outbox.sweep_expired(now=now)
        job_recovered = await self._dispatcher.jobs.sweep_expired(now=now)
        return RecoveryResult(
            outbox_recovered=outbox_recovered,
            job_recovered=job_recovered,
        )
