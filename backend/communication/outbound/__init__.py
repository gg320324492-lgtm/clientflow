"""Workspace-level outbound controls (CF-113).

The emergency outbound pause is a workspace control, not a workflow-run state:
an Owner/Admin may stop *new* provider submissions at send time without
cancelling or otherwise mutating any in-flight run. The control is persisted in
two tables:

* ``outbound_emergency_pause`` holds the current state (one row per tenant).
  The send gate locks this table in ``SHARE`` mode before reading it, so a
  pause that commits before the gate transaction wins;
* ``outbound_emergency_pause_event`` is an append-only audit trail. A pause
  never rewrites history and a resume appends a new event.

A request already accepted by a provider cannot be retracted by this control;
the CF-034 operation ledger remains the reconciliation source for an
``outcome_unknown`` submission.
"""

from backend.communication.outbound.models import (
    OUTBOUND_APPEND_ONLY_TRIGGER_SQL,
    OutboundEmergencyPauseEvent,
    OutboundEmergencyPauseState,
)
from backend.communication.outbound.service import (
    InvalidPauseRequestError,
    OutboundPauseService,
    OutboundPauseState,
    load_emergency_pause,
)

__all__ = [
    "OUTBOUND_APPEND_ONLY_TRIGGER_SQL",
    "InvalidPauseRequestError",
    "OutboundEmergencyPauseEvent",
    "OutboundEmergencyPauseState",
    "OutboundPauseService",
    "OutboundPauseState",
    "load_emergency_pause",
]
