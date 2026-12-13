"""Data subject request (DSR) workflow (OD-05c).

OD-05 (``docs/decisions/DECISION-20261209-03-od05-retention.md``) commits the
product to handling data subject requests. This package implements the
missing workflow:

* :mod:`backend.dsr.models` — ``dsr_request`` (state machine) and
  ``dsr_request_event`` (append-only audit trail);
* :mod:`backend.dsr.service` — create/cancel/process, export package building,
  soft-delete orchestration through the existing OD-05 purge, and the OD-29
  salted suppressions hash;
* :mod:`apps.api.routers.dsr` — the Owner/Admin HTTP surface.

Deletion never invents a second purge implementation: it sets ``deleted_at``
on the subject's leads and contacts and then calls
:class:`apps.worker.purge.PurgeRunner`, the same command the retention
scheduler runs.
"""

from backend.dsr.models import (
    DsrRequest,
    DsrRequestEvent,
    DsrRequestType,
    DsrStatus,
    DsrSubjectType,
)

__all__ = [
    "DsrRequest",
    "DsrRequestEvent",
    "DsrRequestType",
    "DsrStatus",
    "DsrSubjectType",
]
