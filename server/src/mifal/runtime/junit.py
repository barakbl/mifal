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


_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR)\s+(\S+?::\S+?)(?:\s+-\s.*)?$", re.M)
_VITEST_FAIL = re.compile(r"^[ \t]*(?:FAIL|✗|×|❯)\s+(\S+\.(?:test|spec)\.[mc]?[jt]sx?(?:\s+>\s+.+?)?)\s*(?:\d+ms)?$", re.M)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
#: every line of a GitHub Actions job log starts with `2026-12-14T10:46:36.7910832Z `
_LOG_TS = re.compile(r"^\ufeff?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ?", re.M)


def strip_log(text: str) -> str:
    """`text` without ANSI colour codes and without the leading timestamp of each job-log line."""
    return _LOG_TS.sub("", _ANSI.sub("", text))


def parse_log(text: str) -> list[str]:
    """Failing tests named in a job log: pytest `FAILED <nodeid>` lines and vitest/jest `FAIL path > name` lines. In order,
    without duplicates."""
    text = strip_log(text)
    seen: dict[str, None] = {}
    for m in _PYTEST_FAILED.finditer(text):
        seen.setdefault(m.group(1), None)
    for m in _VITEST_FAIL.finditer(text):
        seen.setdefault(m.group(1).strip(), None)
    return list(seen)


# A phone audit failure line (web/e2e/phone-audit-reporter.ts, phone-audit.spec.ts): `<route> | <size> | <theme> | <rule>: <message>`,
# after `Error: ` (a thrown error) and, in some reporters, an engine prefix. The route starts with `/`.
_PHONE_LINE = re.compile(
    r"^[ \t]*(?:Error:[ \t]*)?(?:[\w-]+:[ \t]*)?(/\S*)[ \t]+\|[ \t]+([\w.-]+)[ \t]+\|[ \t]+(light|dark)[ \t]+\|[ \t]+([\w-]+):[ \t]*(.*?)[ \t]*$",
    re.M,
)
_STALE_LINE = re.compile(r"^[ \t]*(STALE[ \t]+.+?)[ \t]*$", re.M)
_RULES_LINE = re.compile(r"^[ \t]*((?:RULES TEST FAILED|rules test failed:?)[ \t]+.+?)[ \t]*$", re.M | re.I)
# a Playwright line-reporter failure header: `  1) [webkit] › e2e/x.spec.ts:12:5 › title`
_PW_HEADER = re.compile(r"^[ \t]*\d+\)[ \t]+\[([\w-]+)\][ \t]+›[ \t]+(\S+\.spec\.[mc]?[jt]sx?):(\d+):\d+[ \t]+›[ \t]+(.+?)[ \t]*$", re.M)
_PW_FLAKY = re.compile(r"^[ \t]*\d+[ \t]+flaky\b", re.M)
_PW_ID = re.compile(r"^\[([\w-]+)\] (\S+\.spec\.[mc]?[jt]sx?):(\d+) › ")
PHONE_SPEC = "phone-audit.spec.ts"


def is_browser_id(test_id: str) -> bool:
    """An id `parse_browser` made: a phone audit case (`/route | size | theme | rule`), a STALE or rules-test line, or a
    Playwright test (`[project] file.spec.ts:L > title`)."""
    return (
        test_id.startswith(("/", "STALE ", "RULES TEST FAILED "))
        or test_id.lower().startswith("rules test failed")
        or _PW_ID.match(test_id) is not None
    )


_PW_COUNT = re.compile(r"^[ \t]*\d+[ \t]+(?:flaky|failed|passed|skipped|did not run|interrupted)\b")
_PW_LISTED = re.compile(r"^[ \t]*\[([\w-]+)\][ \t]+›[ \t]+(\S+\.spec\.[mc]?[jt]sx?):(\d+):\d+[ \t]+›[ \t]+(.+?)[ \t]*$")


def _pw_flaky_ids(text: str) -> set[tuple[str, str, str, str]]:
    """The tests Playwright's summary lists under `N flaky` (they failed, then passed on a retry): the numbered detail
    blocks come before that summary, so they are found by the summary, line by line, up to the next count line."""
    out: set[tuple[str, str, str, str]] = set()
    inside = False
    for ln in text.splitlines():
        if _PW_FLAKY.match(ln):
            inside = True
        elif _PW_COUNT.match(ln):
            inside = False
        elif inside and (m := _PW_LISTED.match(ln)):
            out.add((m.group(1), m.group(2), m.group(3), m.group(4).rstrip(" ─")))  # the listing is padded like the header
    return out


def parse_browser(text: str) -> dict[str, str]:
    """The failing browser tests in a job log, id -> message (the longest one when a line is printed twice, as the run job
    and the `phone-audit` job both do): phone audit cases, `STALE` and rules-test lines, and Playwright line-reporter
    failures (`[project] › file.spec.ts:L:C › title`). A test that passed on a retry is listed under `flaky` and is skipped.
    The phone audit's own spec is left out when phone lines exist: its cases are the better ids."""
    text = strip_log(text)
    out: dict[str, str] = {}

    def add(tid: str, msg: str) -> None:
        if len(msg) >= len(out.get(tid, "")):
            out[tid] = msg

    for m in _PHONE_LINE.finditer(text):
        route, size, theme, rule, msg = m.groups()
        add(f"{route} | {size} | {theme} | {rule}", msg)
    for m in _STALE_LINE.finditer(text):
        add(m.group(1), "a known failure no longer happens: remove it from phone-audit-known.json")
    for m in _RULES_LINE.finditer(text):
        add(m.group(1), m.group(1))
    flaky_ids = _pw_flaky_ids(text)
    for m in _PW_HEADER.finditer(text):
        project, file, line, title = m.groups()
        title = title.rstrip(" ─")  # the header is underlined with box characters
        if (project, file, line, title) in flaky_ids:
            continue
        if file.endswith(PHONE_SPEC) and any(i.startswith("/") for i in out):
            continue
        add(f"[{project}] {file}:{line} › {title}", title)
    return out


JOB_MARK = "##[mifal-job]"  # `GhHub.failed_job_log` puts it before each failed job's log
AGGREGATE_JOBS = ("test", "phone-audit")  # jobs that only collect their parts: they name nothing of their own


def split_jobs(text: str) -> dict[str, str]:
    """A joined failed-job log by job: name -> its log. {} when the log has no job markers (a fake or an old log)."""
    out: dict[str, str] = {}
    name = None
    for ln in text.splitlines():
        if ln.startswith(JOB_MARK):
            name = ln[len(JOB_MARK):].strip() or "?"
            out.setdefault(name, "")
        elif name is not None:
            out[name] += ln + "\n"
    return out


_STEP_FAILED = re.compile(r"^##\[error\]\s*Process completed with exit code")


def _cut_body(body: str) -> str:
    """One job's log up to the end of the failed step: through its `##[error]Process completed with exit code` line, or
    before `Post job cleanup.` when there is none. The always() steps and the cleanup after it say nothing of the failure."""
    lines = strip_log(body).splitlines()
    for i, ln in enumerate(lines):
        if _STEP_FAILED.match(ln.strip()):
            return "\n".join(lines[: i + 1])
    for i, ln in enumerate(lines):
        if ln.strip().startswith("Post job cleanup"):
            return "\n".join(lines[:i])
    return "\n".join(lines)


def failed_step_text(text: str) -> str:
    """A joined failed-job log cut, job by job (the whole text when it has no job markers), at the end of its failed step."""
    jobs = split_jobs(text)
    if not jobs:
        return _cut_body(text)
    return "\n".join(f"{JOB_MARK} {name}\n{_cut_body(body)}" for name, body in jobs.items())


def unreadable_jobs(text: str) -> dict[str, str]:
    """The failed jobs of a joined log from which no failing test can be read, job -> the last lines of its log. The
    aggregate jobs (`test`, `phone-audit`) are left out: their parts are listed."""
    out: dict[str, str] = {}
    for name, body in split_jobs(text).items():
        if name in AGGREGATE_JOBS or parse_log(body) or parse_browser(body):
            continue
        lines = [ln.rstrip() for ln in _cut_body(body).splitlines() if ln.strip()]
        tail = "\n".join(lines[-6:])
        out[name] = tail if len(tail) <= 500 else "…" + tail[-499:]
    return out


def file_of(test_id: str) -> str:
    """The file part of a test id: `tests/test_x.py::t` -> `tests/test_x.py`; a vitest id `a/b.test.ts > c` -> `a/b.test.ts`."""
    return re.split(r"::|\s+>\s+", test_id, maxsplit=1)[0].strip()


def excerpt(text: str, cap: int = EXCERPT_CAP) -> str:
    """The end of `text` (where the failure summary is) in at most `cap` bytes."""
    text = strip_log(text).strip()
    raw = text.encode("utf-8")
    if len(raw) <= cap:
        return text
    return "…" + raw[-(cap - 3):].decode("utf-8", errors="ignore")


_FAILED_BLOCK = re.compile(r"^[ \t]*(?:Failed Tests|=+ FAILURES =+|=+ short test summary info =+)", re.M | re.I)


def log_tail(text: str, cap: int = EXCERPT_CAP) -> str:
    """The part of a job log worth showing when it names no test: the `##[error]` lines and the failure summary block
    (`Failed Tests`, pytest's `FAILURES`), else the tail of the log. Empty only when the log has no text."""
    text = strip_log(text).strip()
    if not text:
        return ""
    errors = [ln.strip() for ln in text.splitlines() if ln.lstrip().startswith("##[error]")]
    block = ""
    blocks = list(_FAILED_BLOCK.finditer(text))
    if blocks:
        block = text[blocks[0].start():].strip()
    parts = [*errors, block] if block else errors
    picked = "\n".join(p for p in parts if p).strip()
    if block and errors:
        picked = "\n".join(errors[-5:]) + "\n\n" + block
    return excerpt(picked or text, cap)


def log_context(text: str, test_id: str, cap: int = 600) -> str:
    """The stripped log lines from the `FAIL`/`FAILED` line of `test_id` on, in at most `cap` bytes."""
    text = strip_log(text)
    pos = text.find(test_id)
    if pos < 0:
        pos = text.find(file_of(test_id))
    if pos < 0:
        return ""
    start = text.rfind("\n", 0, pos) + 1
    chunk = text[start:start + cap * 2].strip()
    raw = chunk.encode("utf-8")
    return chunk if len(raw) <= cap else raw[:cap].decode("utf-8", errors="ignore") + "…"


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
