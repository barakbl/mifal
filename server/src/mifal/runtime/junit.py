"""Read CI results: a pytest JUnit report, or a job log as the fallback (docs/flaky-tests.md). No I/O.

pytest-rerunfailures (`--reruns 1`) writes one `<testcase>` per attempt. Every attempt but the last has no `<failure>`
child, so a test that appears more than once is a retried one, and its last entry says how the retries ended:
passed (a flake) or failed (a real failure after the retry)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

EXCERPT_CAP = 2048


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest class

    nodeid: str
    attempts: int  # how many times the report lists the test
    failed: bool  # the last attempt failed (or errored)

    @property
    def flaky(self) -> bool:
        """It was retried and the last attempt passed."""
        return self.attempts > 1 and not self.failed


def nodeid(classname: str, name: str, file: str = "") -> str:
    """`tests.test_x.TestK` + `test_m` -> `tests/test_x.py::TestK::test_m`. A dotted part that starts with an upper-case
    letter is a class; the parts before it are the module path."""
    parts = [p for p in classname.split(".") if p]
    idx = next((i for i, p in enumerate(parts) if p[:1].isupper()), len(parts))
    module, classes = parts[:idx], parts[idx:]
    path = file or ("/".join(module) + ".py" if module else "")
    return "::".join([p for p in [path, *classes, name] if p])


def parse_junit(xml: str | bytes) -> list[TestResult]:
    """The tests in a JUnit report, in report order. Raises ValueError on a report that is not XML."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError(f"not a JUnit report: {exc}") from exc
    order: list[str] = []
    attempts: dict[str, int] = {}
    failed: dict[str, bool] = {}
    for case in root.iter("testcase"):
        tid = nodeid(case.get("classname") or "", case.get("name") or "", case.get("file") or "")
        if not tid:
            continue
        if tid not in attempts:
            order.append(tid)
        attempts[tid] = attempts.get(tid, 0) + 1
        failed[tid] = case.find("failure") is not None or case.find("error") is not None
    return [TestResult(t, attempts[t], failed[t]) for t in order]


def failure_text(xml: str | bytes, ids: list[str]) -> str:
    """The failure messages of `ids` in a report, for a log excerpt."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return ""
    chunks = []
    for case in root.iter("testcase"):
        tid = nodeid(case.get("classname") or "", case.get("name") or "", case.get("file") or "")
        node = case.find("failure") if case.find("failure") is not None else case.find("error")
        if tid in ids and node is not None:
            chunks.append(f"{tid}\n{(node.text or node.get('message') or '').strip()}")
    return "\n\n".join(chunks)


def failure_messages(xml: str | bytes) -> list[str]:
    """The message text of every failing or erroring test case in a report (one string per case)."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out = []
    for case in root.iter("testcase"):
        node = case.find("failure") if case.find("failure") is not None else case.find("error")
        if node is not None:
            out.append(f"{node.get('message') or ''}\n{node.text or ''}")
    return out


_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR)\s+(\S+?::\S+?)(?:\s+-\s.*)?$", re.M)
_VITEST_FAIL = re.compile(r"^[ \t]*(?:FAIL|✗|×|❯)\s+(\S+\.(?:test|spec)\.[mc]?[jt]sx?(?:\s+>\s+.+?)?)\s*(?:\d+ms)?$", re.M)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def parse_log(text: str) -> list[str]:
    """Failing tests named in a job log: pytest `FAILED <nodeid>` lines and vitest/jest `FAIL path > name` lines. In order,
    without duplicates."""
    text = _ANSI.sub("", text)
    seen: dict[str, None] = {}
    for m in _PYTEST_FAILED.finditer(text):
        seen.setdefault(m.group(1), None)
    for m in _VITEST_FAIL.finditer(text):
        seen.setdefault(m.group(1).strip(), None)
    return list(seen)


def file_of(test_id: str) -> str:
    """The file part of a test id: `tests/test_x.py::t` -> `tests/test_x.py`; a vitest id `a/b.test.ts > c` -> `a/b.test.ts`."""
    return re.split(r"::|\s+>\s+", test_id, maxsplit=1)[0].strip()


def excerpt(text: str, cap: int = EXCERPT_CAP) -> str:
    """The end of `text` (where the failure summary is) in at most `cap` bytes."""
    text = _ANSI.sub("", text).strip()
    raw = text.encode("utf-8")
    if len(raw) <= cap:
        return text
    return "…" + raw[-(cap - 3):].decode("utf-8", errors="ignore")


@dataclass(frozen=True)
class CaseTime:
    nodeid: str
    seconds: float


def parse_times(xml: str | bytes) -> list[CaseTime]:
    """The time of each test in a JUnit report, in report order. A retried test is listed once, with its last attempt's
    time (summing the attempts would inflate it). A missing or bad `time` is 0. Raises ValueError on a report that is
    not XML."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError(f"not a JUnit report: {exc}") from exc
    times: dict[str, float] = {}
    for case in root.iter("testcase"):
        tid = nodeid(case.get("classname") or "", case.get("name") or "", case.get("file") or "")
        if not tid:
            continue
        try:
            seconds = max(0.0, float(case.get("time") or 0))
        except ValueError:
            seconds = 0.0
        times[tid] = seconds if seconds == seconds else 0.0  # NaN -> 0; dict keeps first-seen order
    return [CaseTime(t, s) for t, s in times.items()]


RERUN_TEXT_CAP = 4000


def parse_rerun_text(text: str | bytes | None) -> dict[str, str]:
    """The failure text of the retried attempts, from the `rerun-text.jsonl` file `tests/conftest.py` writes next to the
    JUnit report: one `{nodeid, when, longrepr}` object per line. Per test id the last attempt's text, cut to its last
    4,000 characters. A line that is not such an object is skipped."""
    import json

    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("nodeid"), str) or not isinstance(obj.get("longrepr"), str):
            continue
        body = _ANSI.sub("", obj["longrepr"]).strip()
        if body:
            out[obj["nodeid"]] = body[-RERUN_TEXT_CAP:]
    return out
