"""Liveness probe for CLI services that expose no HTTP endpoint.

The worker and scheduler run as ``--forever`` loops with no listening port.
Docker therefore cannot use a TCP/HTTP probe. This check reads ``/proc`` and
succeeds when a live process whose command line contains the expected module
exists. It is used only inside the container; it reads no credentials and
prints nothing.
"""

from __future__ import annotations

import pathlib
import sys

_TIMEOUT_MARKER = "process-healthcheck.py"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: process-healthcheck.py <module-name>", file=sys.stderr)
        return 2

    needle = argv[1]
    for entry in pathlib.Path("/proc").glob("[0-9]*/cmdline"):
        try:
            raw = entry.read_bytes()
        except OSError:
            continue
        command = raw.replace(b"\0", b" ").decode(errors="ignore")
        if _TIMEOUT_MARKER in command:
            continue
        if needle in command:
            return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
