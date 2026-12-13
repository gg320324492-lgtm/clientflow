"""Structured JSON logging shared by the API, worker and scheduler.

M9 needs one machine-readable log line per event so an operator can follow a
single request through the API and the durable runtime. The project does not
take a logging dependency for this: :class:`JsonLogFormatter` is a small
``logging.Formatter`` subclass, and :func:`configure_logging` installs it on the
root logger.

Design rules:

* One JSON object per line on stdout; a supervisor never has to parse prose.
* Only allow-listed structured fields are promoted to top-level keys. Callers
  add them through ``logging``'s ``extra=`` argument.
* Loggers created by the application propagate to the root logger. When a host
  process (pytest, a supervisor) already installed a handler,
  ``logging.basicConfig`` is a no-op and that setup wins.
* Values are serialised with ``default=str`` and ``ensure_ascii=False`` so a
  ``UUID``/``datetime`` never breaks a log line and Chinese text stays readable.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from typing import Any

#: Environment variable shared with the worker (CF-174).
LOG_LEVEL_ENV = "CLIENTFLOW_LOG_LEVEL"
DEFAULT_LOG_LEVEL = "INFO"

#: Namespace for the HTTP access logger. Kept here so tests and the middleware
#: agree without importing the FastAPI application.
ACCESS_LOGGER_NAME = "clientflow.access"

#: Third-party loggers that print raw URLs at INFO — including query strings
#: with authorization codes and state tokens. They stay at WARNING so a
#: secret never reaches a log line (found by the CF-182 CI run, which captured
#: an httpx line carrying ``code=...&state=...``).
QUIET_LOGGERS = ("httpx", "httpcore")

#: Structured fields that may arrive through ``extra=``. They are promoted to
#: top-level JSON keys and never duplicated in the catch-all extras block.
STRUCTURED_FIELDS = (
    "event",
    "request_id",
    "correlation_id",
    "tenant_id",
    "actor_type",
    "method",
    "path",
    "status",
    "duration_ms",
    "job_type",
)

_RESERVED_FIELDS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
        *STRUCTURED_FIELDS,
    }
)


class JsonLogFormatter(logging.Formatter):
    """Render one log record as a single JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in STRUCTURED_FIELDS:
            value = getattr(record, name, None)
            if value is not None:
                payload[name] = value
        # Keep ad-hoc extras (for example a worker id) without leaking the
        # internal attributes logging adds to every record.
        for name, value in record.__dict__.items():
            if name not in _RESERVED_FIELDS and name not in payload and not name.startswith("_"):
                payload[name] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def resolve_log_level(name: str | None = None) -> int:
    """Map ``CLIENTFLOW_LOG_LEVEL`` (or an explicit name) to a logging level."""

    candidate = (name or os.environ.get(LOG_LEVEL_ENV, DEFAULT_LOG_LEVEL)).upper()
    return getattr(logging, candidate, logging.INFO)


def configure_logging(level_name: str | None = None) -> None:
    """Install the JSON formatter on the root logger if no handler exists yet.

    ``basicConfig`` only installs a handler once, so an embedding process
    (pytest, a process supervisor with its own handlers) keeps its setup. The
    API application and every worker command call this so both processes emit
    the same line shape.
    """

    logging.basicConfig(
        level=resolve_log_level(level_name),
        handlers=[_build_handler()],
        force=False,
    )
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _build_handler() -> logging.Handler:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    return handler


def access_logger() -> logging.Logger:
    """The logger used for one line per HTTP request."""

    return logging.getLogger(ACCESS_LOGGER_NAME)
