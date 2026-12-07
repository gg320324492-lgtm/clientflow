"""Cross-provider email send contract (CF-063).

The same suite runs against the fake adapter and the SparkPost adapter wired to
a fake transport. It proves that callers see one neutral contract regardless of
provider: the caller's operation key is passed through unchanged, successes
return neutral DTOs, and every failure lands in the CF-063 taxonomy.

No real network call, credential or deliverable address is used.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

import pytest

from backend.integrations.email.dto import (
    DeliveryState,
    EmailAddress,
    EmailSendRequest,
    EmailSendResult,
)
from backend.integrations.email.errors import (
    EmailAdapterError,
    EmailAuthError,
    EmailErrorCategory,
    EmailOperation,
    EmailOutcomeUnknownError,
    EmailPermanentError,
    EmailRateLimitError,
    EmailTransientError,
)
from backend.integrations.email.fake import FakeBehavior, FakeEmailAdapter
from backend.integrations.email.ports import EmailAdapterPort
from backend.integrations.email.sparkpost import (
    SparkPostEmailAdapter,
    SparkPostTransportError,
)

SYNTHETIC_API_KEY = "synthetic-sparkpost-key-0001"
FIXED_NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
OPERATION_KEY = "email:tenant-synthetic:run-1:step-1:attempt-1"
RETRY_AFTER_SECONDS = 30.0


class Scenario(StrEnum):
    SUCCESS = "success"
    DUPLICATE_KEY = "duplicate_key"
    IN_FLIGHT = "in_flight"
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    SERVER_ERROR = "server_error"
    PERMANENT = "permanent"


@dataclass(frozen=True, slots=True)
class TransportCall:
    api_key: str
    url: str
    idempotency_key: str
    payload: Mapping[str, object]


@dataclass(slots=True)
class FakeSparkPostTransport:
    """Synthetic transport that reproduces SparkPost's response shapes."""

    scenario: Scenario = Scenario.SUCCESS
    calls: list[TransportCall] = field(default_factory=list)
    status_state: str = "delivery"

    async def send(
        self,
        *,
        api_key: str,
        url: str,
        idempotency_key: str,
        payload: Mapping[str, object],
    ) -> Mapping[str, object]:
        self.calls.append(
            TransportCall(
                api_key=api_key,
                url=url,
                idempotency_key=idempotency_key,
                payload=payload,
            )
        )
        if self.scenario is Scenario.SUCCESS:
            return {
                "results": {
                    "id": "sp-message-synthetic-0001",
                    "total_accepted_recipients": 1,
                    "total_rejected_recipients": 0,
                }
            }
        if self.scenario is Scenario.DUPLICATE_KEY:
            raise SparkPostTransportError(status_code=409, error_code="1600")
        if self.scenario is Scenario.IN_FLIGHT:
            raise SparkPostTransportError(
                status_code=409,
                error_code="1601",
                retry_after_seconds=RETRY_AFTER_SECONDS,
            )
        if self.scenario is Scenario.AUTH:
            raise SparkPostTransportError(status_code=401)
        if self.scenario is Scenario.RATE_LIMIT:
            raise SparkPostTransportError(
                status_code=429,
                retry_after_seconds=RETRY_AFTER_SECONDS,
            )
        if self.scenario is Scenario.TIMEOUT:
            raise SparkPostTransportError(timed_out=True)
        if self.scenario is Scenario.SERVER_ERROR:
            raise SparkPostTransportError(status_code=503)
        raise SparkPostTransportError(status_code=422)

    async def get_delivery_status(
        self,
        *,
        api_key: str,
        url: str,
        provider_message_id: str,
    ) -> Mapping[str, object]:
        return {
            "results": [
                {
                    "message_id": provider_message_id,
                    "events": [{"type": self.status_state}],
                }
            ]
        }


@dataclass(slots=True)
class Harness:
    adapter: EmailAdapterPort
    operation_keys: Callable[[], list[str]]


def make_request(operation_key: str = OPERATION_KEY) -> EmailSendRequest:
    return EmailSendRequest(
        operation_key=operation_key,
        sender=EmailAddress("sender@example.invalid", "Synthetic Sender"),
        recipient=EmailAddress("recipient@example.invalid", "Synthetic Recipient"),
        subject="Synthetic subject",
        text_body="Synthetic body",
        html_body="<p>Synthetic body</p>",
        tags=("lead-follow-up",),
        transactional=False,
    )


_FAKE_BEHAVIORS: dict[Scenario, FakeBehavior] = {
    Scenario.SUCCESS: FakeBehavior.SUCCESS,
    Scenario.DUPLICATE_KEY: FakeBehavior.PERMANENT,
    Scenario.IN_FLIGHT: FakeBehavior.TRANSIENT,
    Scenario.AUTH: FakeBehavior.AUTH,
    Scenario.RATE_LIMIT: FakeBehavior.RATE_LIMIT,
    Scenario.TIMEOUT: FakeBehavior.OUTCOME_UNKNOWN,
    Scenario.SERVER_ERROR: FakeBehavior.OUTCOME_UNKNOWN,
    Scenario.PERMANENT: FakeBehavior.PERMANENT,
}


def build_harness(provider: str, scenario: Scenario) -> Harness:
    if provider == "fake":
        fake = FakeEmailAdapter(
            behaviors=[_FAKE_BEHAVIORS[scenario]],
            delivery_state=DeliveryState.DELIVERED,
            retry_after_seconds=RETRY_AFTER_SECONDS,
            clock=lambda: FIXED_NOW,
        )
        return Harness(fake, lambda: [request.operation_key for request in fake.sent_requests])
    transport = FakeSparkPostTransport(scenario=scenario)
    adapter = SparkPostEmailAdapter(
        api_key=SYNTHETIC_API_KEY,
        transport=transport,
        clock=lambda: FIXED_NOW,
    )
    return Harness(adapter, lambda: [call.idempotency_key for call in transport.calls])


@pytest.fixture(params=["fake", "sparkpost"])
def provider(request: pytest.FixtureRequest) -> str:
    return str(request.param)


async def test_success_returns_neutral_result(provider: str) -> None:
    harness = build_harness(provider, Scenario.SUCCESS)

    result = await harness.adapter.send_email(make_request())

    assert isinstance(result, EmailSendResult)
    assert result.state is DeliveryState.ACCEPTED
    assert result.provider_message_id
    assert result.accepted_at == FIXED_NOW
    assert harness.operation_keys() == [OPERATION_KEY]


async def test_retry_reuses_the_callers_operation_key(provider: str) -> None:
    harness = build_harness(provider, Scenario.SUCCESS)

    await harness.adapter.send_email(make_request())
    await harness.adapter.send_email(make_request())

    assert harness.operation_keys() == [OPERATION_KEY, OPERATION_KEY]


@pytest.mark.parametrize(
    ("scenario", "error_type", "category", "retryable"),
    [
        (Scenario.DUPLICATE_KEY, EmailPermanentError, EmailErrorCategory.PERMANENT, False),
        (Scenario.IN_FLIGHT, EmailTransientError, EmailErrorCategory.TRANSIENT, True),
        (Scenario.AUTH, EmailAuthError, EmailErrorCategory.AUTH, False),
        (Scenario.RATE_LIMIT, EmailRateLimitError, EmailErrorCategory.RATE_LIMIT, True),
        (Scenario.TIMEOUT, EmailOutcomeUnknownError, EmailErrorCategory.OUTCOME_UNKNOWN, False),
        (
            Scenario.SERVER_ERROR,
            EmailOutcomeUnknownError,
            EmailErrorCategory.OUTCOME_UNKNOWN,
            False,
        ),
        (Scenario.PERMANENT, EmailPermanentError, EmailErrorCategory.PERMANENT, False),
    ],
)
async def test_failure_is_classified_neutrally(
    provider: str,
    scenario: Scenario,
    error_type: type[EmailAdapterError],
    category: EmailErrorCategory,
    retryable: bool,
) -> None:
    harness = build_harness(provider, scenario)

    with pytest.raises(error_type) as raised:
        await harness.adapter.send_email(make_request())

    error = raised.value
    assert error.category is category
    assert error.retryable is retryable
    assert error.operation is EmailOperation.SEND_EMAIL
    assert error.message
    assert "1600" not in error.message
    assert "1601" not in error.message
    assert json.loads(json.dumps(error.as_details()))["category"] == category.value


async def test_outcome_unknown_is_never_marked_retryable(provider: str) -> None:
    harness = build_harness(provider, Scenario.TIMEOUT)

    with pytest.raises(EmailOutcomeUnknownError) as raised:
        await harness.adapter.send_email(make_request())

    assert raised.value.retryable is False


async def test_rate_limit_exposes_retry_after(provider: str) -> None:
    harness = build_harness(provider, Scenario.RATE_LIMIT)

    with pytest.raises(EmailRateLimitError) as raised:
        await harness.adapter.send_email(make_request())

    assert raised.value.retry_after_seconds == RETRY_AFTER_SECONDS


async def test_delivery_status_is_provider_neutral(provider: str) -> None:
    harness = build_harness(provider, Scenario.SUCCESS)

    status = await harness.adapter.get_delivery_status("provider-message-0001")

    assert status.provider_message_id == "provider-message-0001"
    assert status.state is DeliveryState.DELIVERED
    assert status.checked_at == FIXED_NOW


def test_both_adapters_satisfy_the_port() -> None:
    fake = FakeEmailAdapter()
    sparkpost = SparkPostEmailAdapter(api_key=SYNTHETIC_API_KEY)
    assert isinstance(fake, EmailAdapterPort)
    assert isinstance(sparkpost, EmailAdapterPort)
    assert fake.adapter_name == "fake-email"
    assert sparkpost.adapter_name == "sparkpost"


def test_neutral_package_is_importable_without_providers() -> None:
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import backend.integrations.email; "
            "print('backend.integrations.email.sparkpost' in sys.modules)",
        ],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "False"
