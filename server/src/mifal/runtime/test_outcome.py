"""What a test run's exit code means (#1498). Pure: no I/O.

pytest ends with exit code 5 when it collected no test to run: every file skipped itself (`importorskip`), a marker filter
(`addopts = -m "not e2e"`) left every test out, or every test was quarantined. Nothing failed, and nothing was proven
either. Every place that runs targeted tests asks `ran_nothing` instead of comparing the code itself: it is "no test ran",
not a failure and not a pass, and the caller then lets something else check the code (the repo's own test command).

`failure_text` words a real failure for the Coder: the command and its exit code first, then the failing tests, then the
end of the output. Only the end of the output is ever shortened."""

from __future__ import annotations

import re
from typing import Any

#: pytest's exit code for "no tests were collected"
NO_TESTS_COLLECTED = 5

_PYTEST = re.compile(r"\bpytest\b")
_NAMES_SHOWN = 3
_FAILED_LINE = re.compile(r"^(?:FAILED|ERROR)\s+\S.*$", re.M)
_VITEST_FAIL = re.compile(r"^\s*(?:FAIL|×|✗)\s+\S.*$", re.M)
_HEAD_MARK = "End of the output:"
_CMD_CAP = 160
_MAX_TESTS_LISTED = 30
_MIN_TAIL = 200


def runs_pytest(command: str) -> bool:
    return bool(_PYTEST.search(command or ""))


def ran_nothing(command: str, exit_code: int | None) -> bool:
    """True for exit code 5 of a command that runs pytest. Every other code (1: a test failed, 2: a broken file or
    interrupted run, 3, 4) is a failure, and so is 5 of a command that is not pytest."""
    return exit_code == NO_TESTS_COLLECTED and runs_pytest(command)


def check_ran_nothing(result: Any) -> bool:
    """The same for a test check script's result (`CheckRunResult`): failed with no error and no failing test named, a
    pytest command among the commands it ran, and exit code 5 among their exit codes."""
    if getattr(result, "status", "") != "fail" or getattr(result, "error", None):
        return False
    if getattr(result, "failed_tests", None):
        return False
    details = getattr(result, "details", None) or {}
    command = str(details.get("command") or "")
    if not runs_pytest(command):
        return False
    from .envcheck import exit_codes

    codes = exit_codes(result)
    return NO_TESTS_COLLECTED in codes and not any(c not in (0, NO_TESTS_COLLECTED) for c in codes)


def names_of(files: list[str]) -> str:
    shown = ", ".join(f"`{f}`" for f in files[:_NAMES_SHOWN])
    return shown + (f" and {len(files) - _NAMES_SHOWN} more" if len(files) > _NAMES_SHOWN else "")


def why_nothing_ran(files: list[str], output: str, quarantined: list[str] | None = None) -> str:
    """The reason in plain words, from pytest's closing line: "`tests/e2e/test_x.py` skipped itself"."""
    names = names_of(files) if files else "the selected tests"
    closing = ""
    for line in reversed(output.strip().splitlines()):
        if re.search(r"\b(?:skipped|deselected|no tests ran)\b", line):
            closing = line
            break
    if "skipped" in closing:
        return f"{names} skipped itself" if len(files) <= 1 else f"{names} skipped themselves"
    if quarantined:
        return f"every test in {names} is quarantined"
    if "deselected" in closing:
        return f"the repo's marker filter leaves out every test in {names}"
    return f"pytest found no test in {names}"


def no_test_ran(reason: str) -> str:
    return f"No test ran: {reason}."


def failing_lines(output: str) -> list[str]:
    """The `FAILED <id>` / `ERROR <path>` lines of pytest and the `FAIL …` lines of vitest, once each, as printed, so
    `merge_summary` and `junit.parse_log` still read them."""
    seen: set[str] = set()
    out: list[str] = []
    for m in (*_FAILED_LINE.finditer(output), *_VITEST_FAIL.finditer(output)):
        line = m.group(0).strip()
        if line not in seen:
            seen.add(line)
            out.append(line)
    return out


def failure_text(command: str, exit_code: int, output: str, *, note: str = "", tail_lines: int = 12,
                 limit: int = 0) -> str:
    """Line 1: "`<command>` exited with N<note>:". Then the failing tests, then "End of the output:" and the last
    `tail_lines` lines. With `limit` > 0 only the end of the output is cut, so the command and the exit code are
    never lost."""
    cmd = command if len(command) <= _CMD_CAP else command[:_CMD_CAP - 1] + "…"
    head = [f"`{cmd}` exited with {exit_code}{note}:"]
    tests = failing_lines(output)
    size = len(head[0])
    listed = 0
    for t in tests[:_MAX_TESTS_LISTED]:
        if limit and size + len(t[:300]) > limit // 2 and listed:  # the end of the output keeps at least half the room
            break
        head.append(t[:300])
        size += len(t[:300]) + 1
        listed += 1
    if len(tests) > listed:
        head.append(f"… and {len(tests) - listed} more")
    lines = output.strip().splitlines()[-tail_lines:] if tail_lines else []
    tail = "\n".join(lines)
    text = "\n".join(head)
    if not tail:
        return text if not limit else text[:limit]
    text += f"\n{_HEAD_MARK}\n"
    if limit and len(text) + len(tail) > limit:
        room = max(limit - len(text), _MIN_TAIL)
        tail = "…" + tail[-(room - 1):]
    return text + tail


def clip(text: str, limit: int) -> str:
    """`text` shortened to `limit` characters. A text with a `failure_text` in it keeps everything up to "End of the output:"
    (command, exit code, failing tests) and loses the start of the output; any other text keeps its end, like the step
    details always did."""
    text = text.strip()
    if len(text) <= limit:
        return text
    marker = f"\n{_HEAD_MARK}\n"
    if marker in text:
        head, tail = text.split(marker, 1)
        head += marker
        if len(head) < limit - _MIN_TAIL // 2:
            return head + "…" + tail[-(limit - len(head) - 1):]
    return "…" + text[-(limit - 1):]
