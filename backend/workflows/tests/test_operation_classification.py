"""Timeout and ambiguous failures must never be classified as retryable."""

from __future__ import annotations

import pytest

from backend.workflows.operations.classification import (
    ProviderConnectionError,
    ProviderRejectedError,
    ProviderTimeoutError,
    classify_exception,
    classify_http_status,
    classify_signal,
)
from backend.workflows.operations.models import OperationErrorClass


@pytest.mark.parametrize(
    ("signal", "expected"),
    [
        ("timeout", OperationErrorClass.UNKNOWN),
        ("ambiguous", OperationErrorClass.UNKNOWN),
        ("connection", OperationErrorClass.TRANSIENT),
        ("rate_limited", OperationErrorClass.TRANSIENT),
        ("server_error", OperationErrorClass.TRANSIENT),
        ("rejected", OperationErrorClass.PERMANENT),
        ("something_new", OperationErrorClass.UNKNOWN),
    ],
)
def test_signals(signal: str, expected: OperationErrorClass) -> None:
    assert classify_signal(signal) == expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (408, OperationErrorClass.UNKNOWN),
        (429, OperationErrorClass.TRANSIENT),
        (500, OperationErrorClass.TRANSIENT),
        (503, OperationErrorClass.TRANSIENT),
        (400, OperationErrorClass.PERMANENT),
        (401, OperationErrorClass.PERMANENT),
        (404, OperationErrorClass.PERMANENT),
        (422, OperationErrorClass.PERMANENT),
        (302, OperationErrorClass.UNKNOWN),
    ],
)
def test_http_status(status: int, expected: OperationErrorClass) -> None:
    assert classify_http_status(status) == expected


def test_exception_classification_is_conservative() -> None:
    assert classify_exception(ProviderTimeoutError()) is OperationErrorClass.UNKNOWN
    assert classify_exception(TimeoutError()) is OperationErrorClass.UNKNOWN
    assert classify_exception(ProviderConnectionError()) is OperationErrorClass.TRANSIENT
    assert classify_exception(ConnectionError()) is OperationErrorClass.TRANSIENT
    assert classify_exception(ProviderRejectedError()) is OperationErrorClass.PERMANENT
    assert classify_exception(RuntimeError("unknown")) is OperationErrorClass.UNKNOWN
