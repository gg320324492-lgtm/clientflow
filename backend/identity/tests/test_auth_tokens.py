"""Credential and OAuth-state helpers. No database required."""

import base64
import hashlib

import pytest

from backend.shared.security.tokens import (
    InvalidStateError,
    constant_time_compare,
    generate_pkce_pair,
    generate_state_nonce,
    generate_token,
    hash_token,
    sign_state,
    verify_state,
)

SECRET = b"synthetic-test-secret"


def test_tokens_are_unique_and_url_safe() -> None:
    first = generate_token()
    second = generate_token()

    assert first != second
    assert len(first) >= 43
    assert generate_state_nonce() != generate_state_nonce()


def test_hash_is_stable_hex_and_does_not_contain_the_token() -> None:
    token = "synthetic-raw-token"

    digest = hash_token(token)

    assert digest == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert len(digest) == 64
    assert token not in digest


def test_constant_time_compare() -> None:
    assert constant_time_compare("secret", "secret")
    assert not constant_time_compare("secret", "secreu")
    assert not constant_time_compare("secret", "")


def test_state_round_trip() -> None:
    state = sign_state(SECRET, nonce="nonce-1", issued_at=1_000, redirect_uri="https://api.test/cb")

    verify_state(
        SECRET,
        state,
        now=1_100,
        max_age_seconds=600,
        expected_redirect_uri="https://api.test/cb",
    )


def test_state_tampering_is_rejected() -> None:
    state = sign_state(SECRET, nonce="nonce-1", issued_at=1_000, redirect_uri="https://api.test/cb")

    with pytest.raises(InvalidStateError):
        verify_state(
            SECRET,
            state[:-1] + ("A" if state[-1] != "A" else "B"),
            now=1_100,
            max_age_seconds=600,
            expected_redirect_uri="https://api.test/cb",
        )


def test_state_signed_with_another_secret_is_rejected() -> None:
    state = sign_state(SECRET, nonce="nonce-1", issued_at=1_000, redirect_uri="https://api.test/cb")

    with pytest.raises(InvalidStateError):
        verify_state(
            b"another-secret",
            state,
            now=1_100,
            max_age_seconds=600,
            expected_redirect_uri="https://api.test/cb",
        )


def test_expired_state_is_rejected() -> None:
    state = sign_state(SECRET, nonce="nonce-1", issued_at=1_000, redirect_uri="https://api.test/cb")

    with pytest.raises(InvalidStateError):
        verify_state(
            SECRET,
            state,
            now=1_601,
            max_age_seconds=600,
            expected_redirect_uri="https://api.test/cb",
        )


def test_state_bound_to_another_redirect_uri_is_rejected() -> None:
    state = sign_state(SECRET, nonce="nonce-1", issued_at=1_000, redirect_uri="https://api.test/cb")

    with pytest.raises(InvalidStateError):
        verify_state(
            SECRET,
            state,
            now=1_100,
            max_age_seconds=600,
            expected_redirect_uri="https://evil.test/cb",
        )


def test_malformed_state_is_rejected() -> None:
    with pytest.raises(InvalidStateError):
        verify_state(
            SECRET,
            "not-a-state",
            now=1_100,
            max_age_seconds=600,
            expected_redirect_uri="https://api.test/cb",
        )


def test_pkce_challenge_is_sha256_of_verifier() -> None:
    verifier, challenge = generate_pkce_pair()

    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )

    assert 43 <= len(verifier) <= 128
    assert challenge == expected
    assert "=" not in challenge
