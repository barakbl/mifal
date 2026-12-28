"""CI failures that reach the Coder (#1481): what failed, where, and the command that runs just that test here.

The `ci` step reads failed job logs (`junit.parse_browser` for the phone audit and Playwright, `parse_log` for pytest and
vitest). The failures stay on the run record (`ci_open`) until a later head is seen passing, and the Coder's brief lists
them (`## CI failures`). A log is untrusted text: a command is built only from ids made of a strict set of characters."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING, Any

from ..schemas import CiOpenFailure, RunRecord
from . import junit

if TYPE_CHECKING:
    from .. import merge_ci
    from .executor import RunExecutor

log = logging.getLogger("mifal.ci")

_ROUTE = re.compile(r"^/[A-Za-z0-9_:/.\-]*$")
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
_FILE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9_./\-]+\.spec\.[mc]?[jt]sx?$")
_LINE = re.compile(r"^\d{1,6}$")
_DIGITS = re.compile(r"\d+")
_WEB = "cd web && "
TAIL_LINES = 6
TAIL_CAP = 500


def command_for(test_id: str) -> str:
    """The command that runs just this failing browser test on this machine, or "" when the id is not one of ours or holds
    a character outside the safe set. Phone audit cases name the page, size and theme; the iPhone sizes run in WebKit."""
    if test_id.startswith("STALE "):  # the case names its page, size and theme: the same command as a failing case
        return command_for(test_id[len("STALE "):].strip())
    low = test_id.lower()
    crashed = re.match(r"^rules test failed:?\s+page view crashed outside the rules:\s*(/\S*)", test_id, re.I)
    if crashed:  # the reporter prints only the page's route: no size or engine to narrow it to
        route = crashed.group(1)
        if not _ROUTE.match(route):
            return ""
        return (f"{_WEB}PHONE_AUDIT_ROUTES='{route}' npx playwright test --project=phone-audit "
                "--project=phone-audit-webkit")
    parts = [p.strip() for p in test_id.split(" | ")]
    if test_id.startswith("/") and len(parts) == 4:
        route, size, theme, _rule = parts
        if not (_ROUTE.match(route) and _NAME.match(size) and theme in ("light", "dark")):
            return ""
        project = "phone-audit-webkit" if size.startswith("iphone") else "phone-audit"
        return (f"{_WEB}PHONE_AUDIT_ROUTES='{route}' PHONE_AUDIT_SIZES={size} PHONE_AUDIT_THEMES={theme} "
                f"npx playwright test --project={project}")
    if low.startswith("rules test failed"):
        return f"{_WEB}npx playwright test --project=phone-audit-webkit-rules"
    m = re.match(r"^\[([\w-]+)\] (\S+):(\d+) › ", test_id)
    if m and _NAME.match(m.group(1)) and _FILE.match(m.group(2)) and _LINE.match(m.group(3)):
        return f"{_WEB}npx playwright test {m.group(2)}:{m.group(3)} --project={m.group(1)}"
    return ""


def tail_lines(text: str) -> str:
    """The last lines of a log, for a failure that names no test."""
    lines = [ln.rstrip() for ln in junit.failed_step_text(text).splitlines() if ln.strip() and not ln.startswith(junit.JOB_MARK)]
    out = "\n".join(lines[-TAIL_LINES:])
    return out if len(out) <= TAIL_CAP else "…" + out[-(TAIL_CAP - 1):]


def log_tail(read: merge_ci.ReportRead) -> str:
    """The last lines of what failed: the per-job tails when jobs are unreadable, else the cut log of the failed steps."""
    if read.unreadable_jobs:
        return "\n".join(read.unreadable_jobs.values())
    return tail_lines(read.step_tail or read.error)


def failed_jobs(read: merge_ci.ReportRead) -> list[str]:
    return [j.strip() for j in read.scan.job.split(",") if j.strip()]


_GENERIC_ERROR = re.compile(r"^##\[error\]\s*Process completed with exit code")


def signature(read: merge_ci.ReportRead) -> list[str]:
    """What a red run looks like: the failing test ids; with none, the failed job names (not `test`, which holds the
    server shards), the `##[error]` lines with the digits masked (not the generic exit-code line) and the last log lines
    with digits masked. [] when nothing can tell two red runs apart."""
    if read.failed_now:
        return sorted(read.failed_now)
    if read.unreadable_jobs:  # each job's own tail, keyed by its name: the aggregate `test` job and cleanup noise stay out
        out: list[str] = []
        for job in sorted(read.unreadable_jobs):
            tail = [ln.strip() for ln in read.unreadable_jobs[job].splitlines() if ln.strip()]
            tail = [ln for ln in tail if not _GENERIC_ERROR.match(ln)]
            errs = sorted({_DIGITS.sub("#", ln)[:200] for ln in tail if ln.startswith("##[error]")}) or [
                _DIGITS.sub("#", ln)[:200] for ln in tail[-3:]]
            out += [f"job: {job}"] + [f"error[{job}]: {e}" for e in errs]
        return out if any(x.startswith("error[") for x in out) else []
    log_text = junit.failed_step_text(read.step_tail or read.error or "")
    if not log_text.strip():
        return []
    jobs = [j for j in failed_jobs(read) if j != "test"]
    lines = [ln.strip() for ln in log_text.splitlines() if ln.strip() and not ln.startswith(junit.JOB_MARK)]
    errors = sorted({_DIGITS.sub("#", ln)[:200] for ln in lines if ln.startswith("##[error]") and not _GENERIC_ERROR.match(ln)})
    if not errors:  # only the generic line: the last lines of the log tell two failures apart
        errors = [_DIGITS.sub("#", ln)[:200] for ln in lines[-3:] if not _GENERIC_ERROR.match(ln)]
    if not errors:
        return []
    return [f"job: {j}" for j in sorted(jobs)] + [f"error: {e}" for e in errors]


def same_failure(old: list[str], new: list[str]) -> bool:
    """`new` is the failure `old` saw: equal, or `old` (a partial read) is a non-empty subset of `new`."""
    return bool(old) and bool(new) and set(old) <= set(new)


def unreadable_text(read: merge_ci.ReportRead) -> str:
    """One sentence per failed job that names no test (not the aggregate jobs), with its last lines; "" when none."""
    return "; ".join(
        f"No failing test could be read from the log of {job}" + (f". Last lines:\n{tail}" if tail else ": the log is empty")
        for job, tail in read.unreadable_jobs.items()
    )


def entries(head: str, read: merge_ci.ReportRead, note: dict[str, str] | None = None) -> list[CiOpenFailure]:
    """The open failures of a red read: one per failing test, else one for the failed jobs with the last log lines."""
    jobs = failed_jobs(read)
    out = [
        CiOpenFailure(head=head, test=t, message=str(read.excerpts.get(t, ""))[:1200], command=command_for(t), checks=jobs,
                      note=(note or {}).get(t, ""))
        for t in read.failed_now
    ]
    out += [
        CiOpenFailure(head=head, test=f"failed job: {job}", checks=[job],
                      message="no failing test could be read from the log. " + (f"Last lines:\n{tail}" if tail else "The log is empty."))
        for job, tail in read.unreadable_jobs.items()
    ]
    if not out and jobs:
        tail = log_tail(read) or read.scan.excerpt
        out.append(CiOpenFailure(
            head=head, test=f"failed jobs: {', '.join(jobs)}", checks=jobs,
            message="no failing test could be read from the log. " + (f"Last lines:\n{tail}" if tail else "The log is empty."),
        ))
    return out


def record(r: RunRecord, found: list[CiOpenFailure], *, replace: bool) -> None:
    """Keep `found` on the run. A complete verdict (`replace`) replaces the list; a partial one adds what is new."""
    if replace:
        r.ci_open = list(found)
        return
    have = {(f.head, f.test) for f in r.ci_open}
    r.ci_open += [f for f in found if (f.head, f.test) not in have]


def clear(r: RunRecord) -> None:
    """The `ci` step passed on the newest version: nothing is left open."""
    r.ci_open = []


def render(r: RunRecord) -> str:
    """The `## CI failures` section of the Coder's brief ("" when nothing is open)."""
    if not r.ci_open:
        return ""
    latest = next((s.ci_heads[-1] for s in reversed(r.steps) if s.check_kind == "ci" and s.ci_heads), "")
    lines = [
        "## CI failures",
        "",
        "GitHub CI reported these failures. Fix the cause (do not skip, delete or loosen the test), and run just that test "
        "here with the command given before you finish. A failure is dropped when CI passes on a later version.",
        "",
    ]
    for f in r.ci_open:
        old = " · on an older version, not yet seen passing on the new one" if latest and latest != f.head else ""
        lines.append(f"- `{f.test}` · failed on `{f.head[:7]}`" + (f" in {', '.join(f.checks)}" if f.checks else "")
                     + (f" · {f.note}" if f.note else "") + old)
        if f.message:
            lines.append("  ```\n  " + f.message.strip().replace("\n", "\n  ") + "\n  ```")
        if f.command:
            lines.append(f"  Run only it: `{f.command}`")
    return "\n".join(lines)


async def refresh(ex: "RunExecutor", *, final: bool = False) -> None:
    """The latest `ci` step ended early (the reviews already asked for changes), so CI kept running. Add the failures that
    appeared since. `final`: it is read once for good, right before the next push (afterwards GitHub cancels the old run, and
    a cancelled run reads as failed). Never raises."""
    r = ex.record
    try:
        last = next((s for s in reversed(r.steps) if s.check_kind == "ci" and s.status != "running"), None)
        if last is None or not last.ci_early or not last.ci_heads:
            return
        head = last.ci_heads[-1]
        gh = ex.env.ports.github
        if gh is None or head in r.ci_refreshed:
            return
        from .. import merge_ci, merge_manager as mm  # late: merge_ci imports the engine, which imports this package

        checks = mm.counted(await asyncio.to_thread(gh.list_checks, head))
        if any(c.state == "failure" for c in checks):
            read = await merge_ci.read_report(gh, head)
            sig = signature(read)
            from . import ci_main  # late: ci_main imports this module

            read = await ci_main.without_main_now(ex, read)  # #1507: failures main has now are not the Coder's
            record(r, entries(head, read), replace=False)
            if sig:
                r.ci_signatures.setdefault(head, sig)
        if final:
            r.ci_refreshed.append(head)
        ex._save()
    except Exception:  # noqa: BLE001 - a late look at CI never fails the step
        log.warning("could not read the late CI failures of %s", r.ticket, exc_info=True)


def known(read_ids: list[str], flaky_ids: Any) -> dict[str, str]:
    """A note per failing id that is on the flaky list."""
    return {t: "known flaky test" for t in read_ids if t in flaky_ids}
