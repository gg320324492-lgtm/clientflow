"""Production wiring for the action-proposal audit sink (CF-082).

The CF-081 test built its own in-memory sink, so it never noticed that the
factory fell back to memory. This test pins the real assembly: ``create_app``
must install the SQL sink factory and must not register an in-memory fallback.
"""

from __future__ import annotations

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.agent.actions.audit import (
    InMemoryActionProposalAuditLog,
    SqlActionProposalAuditSink,
)
from tests.conftest import TEST_DATABASE_URL, StubReadinessProbe


def test_create_app_wires_the_durable_audit_sink() -> None:
    app = create_app(
        settings=Settings(environment="test", database_url=TEST_DATABASE_URL, _env_file=None),
        readiness_probe=StubReadinessProbe(),
    )

    assert app.state.action_proposal_audit_factory is SqlActionProposalAuditSink
    assert not hasattr(app.state, "action_proposal_audit")
    assert not isinstance(
        getattr(app.state, "action_proposal_audit", None),
        InMemoryActionProposalAuditLog,
    )
