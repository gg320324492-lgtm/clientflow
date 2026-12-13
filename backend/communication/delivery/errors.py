"""Errors for the CF-064 send gate.

The gate returns blockers rather than raising for a *refused* send: a refusal
is a normal, auditable outcome. These exceptions are reserved for conditions
where the database or the caller's transaction cannot support the safety
guarantee at all, so proceeding would silently widen the check-to-commit
window.

Messages never contain a recipient identifier, an operation key or any other
value that could leak personal data.
"""

from __future__ import annotations


class SendGateError(Exception):
    """Base class for send-gate infrastructure failures."""


class SendGateConfigurationError(SendGateError):
    """The gate was constructed or called with an unusable configuration.

    Example: a sender resolver returned a value that is neither ``None`` nor a
    :class:`~backend.communication.delivery.dto.SenderIdentity`.
    """


class SendGateLockError(SendGateError):
    """The append-only guard could not be acquired.

    The gate refuses to evaluate a send when it cannot serialize against
    concurrent evidence/suppression writes; returning a decision would be a
    false guarantee.
    """


class SendBypassError(SendGateError):
    """A caller tried to send without a gate-issued permit.

    The only production send entry is
    :func:`backend.communication.delivery.send.dispatch_email`; it accepts a
    :class:`~backend.communication.delivery.send.SendPermit` minted by
    :func:`backend.communication.delivery.send.authorize_send`. A missing,
    forged or mismatched permit raises this error before any adapter call.
    """


class SendEntryError(SendGateError):
    """The send entry was called with a request it cannot represent.

    Example: an :func:`~backend.communication.delivery.send.authorize_send`
    call for a non-email channel, or an allowed decision without an operation
    key to bind the permit to.
    """
