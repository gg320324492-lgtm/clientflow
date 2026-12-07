"""AI qualification infrastructure (CF-050).

Provider-neutral gateway, versioned extraction schema, error taxonomy and
per-call audit. No provider SDK, no network call and no prompt text lives in
this package: adapters implement
:class:`~backend.leads.qualification.ports.AiGatewayPort`, and the mock
supplies deterministic synthetic responses for downstream tests.
"""

from backend.leads.qualification.audit import (
    AiAuditSink,
    AiCallAuditEntry,
    AiCallOutcome,
    InMemoryAiAuditLog,
)
from backend.leads.qualification.errors import (
    AiErrorCategory,
    AiGatewayError,
    AiPermanentError,
    AiRateLimitedError,
    AiSchemaValidationError,
    AiTimeoutError,
    AiUnavailableError,
)
from backend.leads.qualification.gateway import AiGateway, ExtractionResult
from backend.leads.qualification.mock import (
    MockAiGateway,
    ScriptedExtractionCall,
    synthetic_extraction_payload,
)
from backend.leads.qualification.ports import (
    AiGatewayPort,
    ExtractionRequest,
    ProviderExtractionResponse,
    TokenUsage,
)
from backend.leads.qualification.schema import (
    EXTRACTION_SCHEMA_V1,
    SUPPORTED_EXTRACTION_SCHEMA_VERSIONS,
    ExtractedField,
    LeadExtractionV1,
    UnknownExtractionSchemaVersionError,
    validate_extraction_payload,
)

__all__ = [
    "EXTRACTION_SCHEMA_V1",
    "SUPPORTED_EXTRACTION_SCHEMA_VERSIONS",
    "AiAuditSink",
    "AiCallAuditEntry",
    "AiCallOutcome",
    "AiErrorCategory",
    "AiGateway",
    "AiGatewayError",
    "AiGatewayPort",
    "AiPermanentError",
    "AiRateLimitedError",
    "AiSchemaValidationError",
    "AiTimeoutError",
    "AiUnavailableError",
    "ExtractedField",
    "ExtractionRequest",
    "ExtractionResult",
    "InMemoryAiAuditLog",
    "LeadExtractionV1",
    "MockAiGateway",
    "ProviderExtractionResponse",
    "ScriptedExtractionCall",
    "TokenUsage",
    "UnknownExtractionSchemaVersionError",
    "synthetic_extraction_payload",
    "validate_extraction_payload",
]
