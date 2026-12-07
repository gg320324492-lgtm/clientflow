"""In-memory email adapter used by contract tests (CF-063)."""

from backend.integrations.email.fake.adapter import FakeBehavior, FakeEmailAdapter

__all__ = ["FakeBehavior", "FakeEmailAdapter"]
