"""Operational maintenance tasks (OD-05b).

This package holds persistence that exists for maintenance jobs only. It must
never be imported by request handlers: the retention purge is a CLI operation,
not an API surface.
"""

from backend.maintenance.models import RetentionPurgeAudit

__all__ = ["RetentionPurgeAudit"]
