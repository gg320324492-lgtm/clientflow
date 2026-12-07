"""Expected failures for the follow-up stop service (CF-065)."""

from __future__ import annotations


class FollowupStopError(Exception):
    """Base class for expected stop-service failures."""


class FollowupStopLeadNotFoundError(FollowupStopError):
    """The lead does not exist inside the caller's tenant."""


class FollowupStopRunNotFoundError(FollowupStopError):
    """The workflow run does not exist, is cross-tenant, or belongs elsewhere."""


class InvalidFollowupStopError(FollowupStopError):
    """The stop event is malformed (naive timestamp, blank key, too long)."""
