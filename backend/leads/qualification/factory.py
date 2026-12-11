"""Provider selection for lead extraction (CF-147).

The worker needs an :class:`~backend.leads.qualification.gateway.AiGateway` to
run a ``Qualify`` chain end to end, but this build ships no vendor adapter. This
module is the one place that maps a configured provider name onto a concrete
gateway, so the worker and any test can ask for the same thing:

* ``mock`` -- the deterministic, offline :class:`MockAiGateway`. It answers
  every call with one fixed synthetic payload, which is enough for local
  development, tests and CI.
* ``unconfigured`` (and anything else) -- ``None``. The caller must then fail
  the extraction permanently instead of inventing a result.
"""

from __future__ import annotations

from backend.leads.qualification.audit import InMemoryAiAuditLog
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.mock import MockAiGateway, synthetic_extraction_payload

AI_PROVIDER_UNCONFIGURED = "unconfigured"
AI_PROVIDER_MOCK = "mock"

_MOCK_PAYLOAD = synthetic_extraction_payload()


def build_ai_gateway(provider: str) -> AiGateway | None:
    """Return the gateway for ``provider``, or ``None`` when unconfigured.

    The mock's audit log is in-memory: an extraction call on this path is only
    ever made in local/test/ci, where the durable record is the appended
    ``lead_extraction_result`` row itself, not the per-call audit entry.
    """
    if provider == AI_PROVIDER_MOCK:
        return AiGateway(
            MockAiGateway.fixed(dict(_MOCK_PAYLOAD)),
            audit=InMemoryAiAuditLog(),
        )
    return None
