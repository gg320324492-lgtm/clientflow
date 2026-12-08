"""Repository line-ending guard.

The repository convention is LF (see ``.editorconfig`` and ``.gitattributes``).
This guard runs as part of the existing ``pytest -m "not integration"`` step in
the ``python-quality`` CI job, so a CRLF regression fails the existing check
without adding a new workflow.
"""

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _tracked_files() -> list[str]:
    """Return every path tracked by git, relative to the repository root."""
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPO_ROOT)
    return [name for name in raw.decode("utf-8").split("\0") if name]


def _read_tracked() -> list[tuple[str, bytes]]:
    """Read every tracked file that still exists in the working tree."""
    files: list[tuple[str, bytes]] = []
    for name in _tracked_files():
        path = REPO_ROOT / name
        if path.is_file():
            files.append((name, path.read_bytes()))
    return files


def _is_binary(data: bytes) -> bool:
    """A NUL byte in the content marks the file as binary, regardless of extension."""
    return b"\x00" in data


def test_tracked_text_files_use_lf() -> None:
    offenders = [name for name, data in _read_tracked() if not _is_binary(data) and b"\r" in data]

    assert not offenders, (
        "CRLF line endings found in tracked text files; the repository convention "
        'is LF. Run `git add --renormalize .` and rewrite the files with "\\n":\n  '
        + "\n  ".join(offenders)
    )


def test_binary_files_are_detected_and_skipped() -> None:
    binaries = [name for name, data in _read_tracked() if _is_binary(data)]

    # The repository tracks Office documents; they must be recognised as binary
    # so the LF guard above never inspects or rewrites them.
    assert binaries, "expected at least one tracked binary file to exercise the skip path"
    text_suffixes = (".py", ".md", ".json", ".csv", ".yml", ".yaml")
    assert all(not name.endswith(text_suffixes) for name in binaries)
