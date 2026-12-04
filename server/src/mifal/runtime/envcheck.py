"""Environment-vs-code classification of failed checks (docs/repo-knowledge.md §6). Pure."""

from __future__ import annotations

import re
import shlex

from ..schemas import CheckRunResult, FailureCategory

#: markers that show the tool or its environment is broken, whatever the exit code
_ENV_MARKERS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p) for p in (
        r"command not found",
        r"error: Failed to spawn",
        r"Cannot find module",
        r"\bENOENT\b",
        r"is not installed",
        r"No virtual environment found",
    )
)
_MODULE_MISSING = re.compile(r"ModuleNotFoundError|No module named")
_COLLECT_BROKEN = re.compile(r"ImportError while loading conftest|ERROR collecting")
#: pytest's closing line ("3 passed", "1 failed", "2 errors", ...)
_TEST_RESULT = re.compile(r"\b\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|deselected)\b")
_EXIT_CODE = re.compile(r"exit code (\d+)", re.IGNORECASE)
_PYTEST_BROKEN_EXITS = (2, 3, 4)
ENV_EXIT_CODE = 127


def _texts(result: CheckRunResult) -> list[str]:
    parts = [result.summary or "", result.error or ""]
    for value in result.details.values():
        if isinstance(value, str):
            parts.append(value)
    return parts


def _exit_codes(result: CheckRunResult) -> list[int]:
    codes: list[int] = []
    if result.exit_code is not None:
        codes.append(result.exit_code)
    detail = result.details.get("exit_code")
    if isinstance(detail, int) and not isinstance(detail, bool):
        codes.append(detail)
    codes += [int(m) for m in _EXIT_CODE.findall(result.summary or "")]
    return codes


def _first_word(result: CheckRunResult) -> str:
    command = result.details.get("command")
    if not isinstance(command, str) or not command.strip():
        return ""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    return words[0].rsplit("/", 1)[-1] if words else ""


def classify_failure(result: CheckRunResult) -> FailureCategory | None:
    """`result.category` when the script set it; "environment" when the output/exit code shows the tool or its
    environment is broken (§6 list); else None (unknown). Never "code" from heuristics alone."""
    if result.category is not None:
        return result.category
    if result.status == "pass":
        return None
    text = "\n".join(_texts(result))
    codes = _exit_codes(result)
    if ENV_EXIT_CODE in codes:
        return "environment"
    if any(m.search(text) for m in _ENV_MARKERS):
        return "environment"
    word = _first_word(result)
    if word and "No such file or directory" in text and any(
        word in line for line in text.splitlines() if "No such file or directory" in line
    ):
        return "environment"
    if _MODULE_MISSING.search(text) and _COLLECT_BROKEN.search(text):
        return "environment"
    if "pytest" in text.lower() and any(c in _PYTEST_BROKEN_EXITS for c in codes) and not _TEST_RESULT.search(text):
        return "environment"
    return None


def classify_base(result: CheckRunResult) -> FailureCategory | None:
    """`classify_failure` for a run on the base commit. A base result that names failing tests is never an environment
    problem unless the script or the exit code says so: the words in the captured logs of those tests prove nothing (#383)."""
    if result.failed_tests and result.category is None and ENV_EXIT_CODE not in _exit_codes(result):
        return None
    return classify_failure(result)
