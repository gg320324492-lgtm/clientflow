"""Security audit events for the sign-in flow (CF-180, F-04).

Events go to the standard library logger so operators can route them with the
rest of the API logs. They intentionally carry only the event name, route,
outcome/reason code and request ID: never emails, provider subjects, tokens,
cookies or other credential material. Reasons are fixed internal codes, not
provider-supplied strings.
"""

import logging

logger = logging.getLogger("clientflow.security.auth")


def log_auth_event(
    *,
    event: str,
    route: str,
    outcome: str,
    request_id: str | None = None,
    reason: str | None = None,
) -> None:
    """Record one sign-in security event without personal data."""
    logger.info(
        "auth_event event=%s route=%s outcome=%s reason=%s request_id=%s",
        event,
        route,
        outcome,
        reason or "-",
        request_id or "-",
    )
