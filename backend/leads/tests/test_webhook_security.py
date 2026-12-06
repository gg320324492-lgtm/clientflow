"""Unit tests for provider-neutral webhook security helpers (CF-021)."""

from datetime import UTC, datetime, timedelta

import pytest

from backend.shared.security.webhooks import (
    WebhookTimestampError,
    hash_bearer_token,
    normalize_signature,
    parse_timestamp,
    sign_hmac_sha256,
    timestamp_is_fresh,
    verify_bearer_token,
    verify_hmac_sha256,
)

BODY = b'{"event_id":"evt-1","lead":{"name":"Alex Morgan"}}'
SECRET = "synthetic-signing-secret"


def test_hmac_signature_round_trip() -> None:
    signature = sign_hmac_sha256(SECRET, BODY)

    assert verify_hmac_sha256(SECRET, BODY, signature)
    assert verify_hmac_sha256(SECRET, BODY, f"sha256={signature}")
    assert verify_hmac_sha256(SECRET, BODY, signature.upper())


def test_hmac_signature_rejects_tampered_body_and_wrong_secret() -> None:
    signature = sign_hmac_sha256(SECRET, BODY)

    assert not verify_hmac_sha256(SECRET, BODY + b" ", signature)
    assert not verify_hmac_sha256("another-secret", BODY, signature)
    assert not verify_hmac_sha256(SECRET, BODY, "")
    assert not verify_hmac_sha256("", BODY, signature)


def test_normalize_signature_strips_only_known_prefix() -> None:
    assert normalize_signature("sha256=ABCDEF") == "abcdef"
    assert normalize_signature("  AbCdEf  ") == "abcdef"


def test_bearer_tokens_are_stored_one_way() -> None:
    token = "cf_wh_test_token"
    digest = hash_bearer_token(token)

    assert digest != token
    assert len(digest) == 64
    assert verify_bearer_token(token, digest)
    assert not verify_bearer_token("wrong-token", digest)
    assert not verify_bearer_token("", digest)


def test_parse_timestamp_accepts_iso_and_unix() -> None:
    expected = datetime(2026, 12, 6, 1, 15, tzinfo=UTC)

    assert parse_timestamp("2026-12-06T01:15:00Z") == expected
    assert parse_timestamp("2026-12-06T01:15:00+00:00") == expected
    assert parse_timestamp(str(int(expected.timestamp()))) == expected


@pytest.mark.parametrize("value", ["", "not-a-time", "2026-12-06T01:15:00"])
def test_parse_timestamp_rejects_missing_or_naive_values(value: str) -> None:
    with pytest.raises(WebhookTimestampError):
        parse_timestamp(value)


def test_timestamp_is_fresh_uses_symmetric_window() -> None:
    now = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    tolerance = timedelta(seconds=300)

    assert timestamp_is_fresh(now, now=now, tolerance=tolerance)
    assert timestamp_is_fresh(now - timedelta(seconds=299), now=now, tolerance=tolerance)
    assert timestamp_is_fresh(now + timedelta(seconds=299), now=now, tolerance=tolerance)
    assert not timestamp_is_fresh(now - timedelta(seconds=301), now=now, tolerance=tolerance)
    assert not timestamp_is_fresh(now + timedelta(seconds=301), now=now, tolerance=tolerance)
