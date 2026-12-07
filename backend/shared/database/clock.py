"""Authoritative clock references for lease and due-time predicates (CF-123).

Timestamps such as ``outbox_event.available_at`` and ``durable_job.available_at``
are written by the database (``server_default=func.now()``). Comparing those
columns against the application process clock makes correctness depend on the
two hosts agreeing on the wall clock. They do not: a containerised PostgreSQL
may lead the application host by a hundred milliseconds or more, so a freshly
committed row can look "not yet due" and be skipped.

The helpers below keep the comparison on the clock that wrote the value. A
``None`` reference means "let PostgreSQL decide" (``func.now()`` is the
transaction timestamp). An explicit ``datetime`` is honoured because
deterministic tests inject ``now=...`` and must keep their semantics.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.sql.elements import ColumnElement

type Timestamp = datetime | ColumnElement[datetime]


def due_reference(now: datetime | None) -> Timestamp:
    """Return the timestamp a due/expiry predicate compares against.

    ``None`` selects the database clock so the predicate and the stored value
    share one clock source. A caller-supplied value is used verbatim.
    """
    return func.now() if now is None else now


def lease_deadline(now: datetime | None, *, lease_seconds: float) -> Timestamp:
    """Return a lease deadline measured on the same clock as the predicate."""
    if now is None:
        return func.now() + timedelta(seconds=lease_seconds)
    return now + timedelta(seconds=lease_seconds)
