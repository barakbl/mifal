"""One-line summaries of a failed merge stage, for the board card (docs/merge-stage.md).

The raw detail of a failure can be long and noisy (a pytest tail with temp-folder paths). The card shows
`summarize(...)`: what failed and the key fact, at most `MAX_LEN` characters, never a path in a temp folder."""
from __future__ import annotations

import re
from typing import Any

MAX_LEN = 140

_NOISE = ("/var/folders", "/tmp/", "pytest-of-", ".mifal/runtime", "/private/")
_PYTEST_SUMMARY = re.compile(r"(\d+ (?:failed|error|errors)(?:, \d+ \w+)*) in [\d.]+s")
_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR)\s+([^\s:]+\.py)")
_VITEST_SUMMARY = re.compile(r"Tests\s+(\d+ failed)(?:\s*\|\s*\d+ \w+)*")
_VITEST_FAIL = re.compile(r"^\s*(?:FAIL|×)\s+(\S+\.(?:test|spec)\.[jt]sx?)")
_PYTEST_COUNT = re.compile(r"=+ (.*?(?:failed|error).*?) in [\d.]+s")
_PREFIX = re.compile(r"^Merge failed:\s*[^.]*\.\s*")
_CONFLICT_FILES = re.compile(r"conflict in ([^\n]*?)\.?$", re.I | re.M)


def _trim(text: str, limit: int = MAX_LEN) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _noisy(line: str) -> bool:
    return any(n in line for n in _NOISE)


def _meaningful_lines(text: str) -> list[str]:
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip().strip("`")
        if not line or _noisy(line):
            continue
        if re.fullmatch(r"[\W_]+", line) or re.fullmatch(r"[\w./\\-]+/[\w./\\-]*", line):  # rules, bare paths
            continue
        out.append(line)
    return out


def fallback_summary(detail: str | None) -> str:
    """The summary of a stage saved before summaries existed: its first meaningful line, trimmed."""
    lines = _meaningful_lines(_PREFIX.sub("", detail or "", count=1))
    if not lines:
        lines = _meaningful_lines(detail or "")
    return _trim(lines[0]) if lines else ""


def _join_files(files: list[str]) -> str:
    if len(files) <= 2:
        return ", ".join(files)
    return f"{files[0]}, {files[1]} +{len(files) - 2}"


def _tests(text: str) -> str | None:
    lines = [ln for ln in text.splitlines() if not _noisy(ln)]
    count = None
    files: list[str] = []
    for ln in lines:
        if m := (_PYTEST_SUMMARY.search(ln) or _VITEST_SUMMARY.search(ln)):
            count = m.group(1)
        for rx in (_PYTEST_FAILED, _VITEST_FAIL):
            if (f := rx.match(ln)) and f.group(1) not in files:
                files.append(f.group(1))
    if count is None and not files:
        return None
    head = "Tests failed after rebase"
    if count and files:
        return f"{head}: {count} in {_join_files(files)}"
    return f"{head}: {count}" if count else f"{head}: {_join_files(files)}"


def summarize(category: str | None, message: str, detail: str | None = None, ci: dict[str, Any] | None = None,
              output: str | None = None) -> str:
    """The one-line summary of a failure. `message` is the failure's text, `output` a failed test run's longer tail,
    `ci` the failing CI tests (`test_ids`, `job`)."""
    message = message or ""
    if category in ("tests", "tests_timeout"):
        _, sep, rest = message.partition("timed out after")
        if sep:
            return _trim("Tests timed out after rebase: " + rest.split(":")[0].strip())
        found = _tests(output or "") or _tests(message)
        if found:
            return _trim(found)
    elif category == "conflict":
        if "kept moving" in message:
            return "Conflict: main kept moving, retry the merge"
        if m := re.search(r"conflict in (.+?)\.?$", message.splitlines()[0] if message else "", re.I):
            files = [f.strip() for f in m.group(1).split(",") if f.strip()]
            return _trim(f"Conflict in {len(files)} file{'' if len(files) == 1 else 's'}: {_join_files(files)}"
                         if len(files) == 1 else f"Conflict in {len(files)} files: {_join_files(files)}")
        if "could not resolve" in message.lower():
            return "Conflict the Coder could not resolve"
    elif category in ("checks", "checks_feedback", "checks_unmapped"):
        ids = (ci or {}).get("test_ids") or []
        job = (ci or {}).get("job")
        if job and ids:
            return _trim(f"Checks failed: {job} ({len(ids)} failed test{'' if len(ids) == 1 else 's'})")
        if job:
            return _trim(f"Checks failed: {job}")
        names = re.search(r"(?:Checks? failed|failing|failed)[:\s]+`?([\w .,/-]+?)`?(?:[.:(]|$)", message)
        if names and not _noisy(names.group(1)):
            return _trim(f"Checks failed: {names.group(1).strip()}")
        return "Checks failed"
    elif category == "timeout":
        job = (ci or {}).get("job")
        if job:
            return _trim(f"Timed out waiting for CI: {job}")
        if m := re.search(r"`([^`]+)`", message):
            return _trim(f"Timed out waiting for CI: {m.group(1)}")
        return "Timed out waiting for CI"
    elif category == "sha_mismatch":
        return "The PR head changed after it was verified"
    return fallback_summary(message or detail)


RESTART = "Interrupted by a restart"
