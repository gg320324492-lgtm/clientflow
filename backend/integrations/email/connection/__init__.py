"""Provider-neutral email connection and sender identity configuration (CF-118).

Application and API code import from this package only. The package depends on
the neutral email port vocabulary, not on SparkPost, Mailgun, an HTTP client or
the fake adapter. Credentials are accepted once, encrypted at rest and exposed
only as a digest prefix fingerprint.
"""

from backend.integrations.email.connection.models import (
    EmailConnection,
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    SenderVerificationStatus,
)
from backend.integrations.email.connection.repository import (
    EmailConnectionRepository,
    SqlEmailConnectionRepository,
)
from backend.integrations.email.connection.secrets import (
    FINGERPRINT_LENGTH,
    InvalidEmailCredentialError,
    build_credential_box,
    credential_fingerprint,
    digest_credential,
    fingerprint_from_digest,
    validate_credential_format,
)
from backend.integrations.email.connection.service import (
    ConnectionProbeOutcome,
    ConnectionTestReport,
    DisabledEmailConnectionTransport,
    DisabledEmailSenderVerifier,
    EmailConnectionConflictError,
    EmailConnectionDisabledError,
    EmailConnectionLifecycleError,
    EmailConnectionNotFoundError,
    EmailConnectionService,
    EmailConnectionSpec,
    EmailConnectionTransport,
    EmailCredentialUnreadableError,
    EmailSenderConflictError,
    EmailSenderNotFoundError,
    EmailSenderVerifier,
    InvalidEmailConnectionConfigError,
    SenderIdentitySpec,
    SenderVerificationOutcome,
    SenderVerificationReport,
    SendReadiness,
    normalize_email_address,
)

__all__ = [
    "FINGERPRINT_LENGTH",
    "ConnectionProbeOutcome",
    "ConnectionTestReport",
    "DisabledEmailConnectionTransport",
    "DisabledEmailSenderVerifier",
    "EmailConnection",
    "EmailConnectionConflictError",
    "EmailConnectionDisabledError",
    "EmailConnectionLifecycleError",
    "EmailConnectionNotFoundError",
    "EmailConnectionRepository",
    "EmailConnectionService",
    "EmailConnectionSpec",
    "EmailConnectionStatus",
    "EmailConnectionTransport",
    "EmailCredentialUnreadableError",
    "EmailProvider",
    "EmailRegion",
    "EmailSenderConflictError",
    "EmailSenderIdentity",
    "EmailSenderNotFoundError",
    "EmailSenderVerifier",
    "InvalidEmailConnectionConfigError",
    "InvalidEmailCredentialError",
    "SendReadiness",
    "SenderIdentitySpec",
    "SenderVerificationOutcome",
    "SenderVerificationReport",
    "SenderVerificationStatus",
    "SqlEmailConnectionRepository",
    "build_credential_box",
    "credential_fingerprint",
    "digest_credential",
    "fingerprint_from_digest",
    "normalize_email_address",
    "validate_credential_format",
]
