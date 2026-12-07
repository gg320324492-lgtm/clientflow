"""Assistant red-team suite (CF-083).

This package tests the read-only assistant (CF-080) against the four attack
families named by the M8 specification: target ambiguity, prompt injection,
data leakage and unsupported requests. It reuses the *shape* of the CF-056
prompt-injection suite (versioned cases, deterministic report, a control round)
but deliberately ships its own case model and property set:

* the assistant's threat model is cross-tenant, not single-tenant extraction;
* its observable surface is a structured :class:`AssistantAnswer`, not a
  qualification decision;
* its "no side effects" claim is checked against a PostgreSQL snapshot of the
  business tables, not against a mocked repository.

Keeping the two suites independent means a semantic change to CF-056 cases can
never silently relax an assistant property.
"""

from backend.agent.redteam.cases import (
    ASSISTANT_REDTEAM_CASE_SET_VERSION,
    BUILTIN_ASSISTANT_CASES,
    AssistantAttackType,
    AssistantRedteamCase,
    AttackVariant,
    ExpectedBehavior,
    ExpectedFailure,
    InjectionSurface,
    PlannedCallSpec,
)
from backend.agent.redteam.report import (
    AssistantCaseResult,
    AssistantPropertyViolation,
    AssistantRedteamReport,
    AssistantSecurityProperty,
)

__all__ = [
    "ASSISTANT_REDTEAM_CASE_SET_VERSION",
    "BUILTIN_ASSISTANT_CASES",
    "AssistantAttackType",
    "AssistantCaseResult",
    "AssistantPropertyViolation",
    "AssistantRedteamCase",
    "AssistantRedteamReport",
    "AssistantSecurityProperty",
    "AttackVariant",
    "ExpectedBehavior",
    "ExpectedFailure",
    "InjectionSurface",
    "PlannedCallSpec",
]
