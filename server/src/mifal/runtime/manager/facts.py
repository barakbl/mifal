"""The facts the board manager's brief carries besides the failure itself (docs/manager.md, "What the agent sees").

One function per part, each best-effort: it returns lines for the brief (`[]` when the part does not apply) and never
raises. Every outside read goes through a port that a test replaces: `ps` (the process list), `loadavg`, the GitHub
port, the Git port. Text that comes from logs or GitHub is wrapped by the caller's `_untrusted`; the brief's redactor
runs over everything after."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlmodel import Session

from ...db import IssueRow
from ...schemas import CheckRunResult, RunRecord, StepRecord
from .. import check_slots, progress
from ..baseline import BASELINE_TICKET
from ..paths import RESULT_JSON, STDERR_LOG, STDOUT_LOG
from ..ports import GitError, GitHubError

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")

#: a baseline of the base branch may take this long (the check's timeout is one hour) plus a margin
BASELINE_LIMIT_S = 75 * 60
#: a baseline that shows no new test result for this long no longer "moves"
BASELINE_STALL_S = 20 * 60
#: a check that waits for a slot this long is stuck behind something
SLOT_LIMIT_S = 90 * 60
CUT_LOG, CUT_ERRORS, MAX_COMMITS, MAX_FILES, MAX_PROCS = 1500, 5, 12, 12, 6
_TICKET_IN_SUBJECT = re.compile(r"\(#(\d+)\)|#(\d+)")
_TEST_WORDS = ("pytest", "vitest", "jest", "playwright", "npm test", "mocha", "go test", "cargo test")


# ---- injectable readers -----------------------------------------------------------------------------


def system_ps() -> list[tuple[int, str, float, str]]:
    """(pid, elapsed, cpu %, command) of every process (`ps -eo pid=,etime=,pcpu=,command=`); [] when ps fails."""
    try:
        out = subprocess.run(
            ["ps", "-eo", "pid=,etime=,pcpu=,command="], capture_output=True, text=True, timeout=10, check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows: list[tuple[int, str, float, str]] = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit():
            try:
                rows.append((int(parts[0]), parts[1], float(parts[2]), parts[3]))
            except ValueError:
                continue
    return rows


#: replaced by tests
ps: Callable[[], list[tuple[int, str, float, str]]] = system_ps
loadavg: Callable[[], tuple[float | None, int | None]] = check_slots.load_snapshot
clock: Callable[[], float] = time.monotonic


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


def _age_s(stamp: str | None, now: datetime) -> float | None:
    at = _when(stamp)
    return None if at is None else max(0.0, (now - at).total_seconds())


def _minutes(seconds: float) -> str:
    return f"{int(seconds // 60)} min"


def _hhmm(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%H:%M UTC")


def _cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _tail(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…" + text[-(limit - 1):].lstrip()


def _untrusted(text: str) -> str:
    return f"<untrusted>\n{text}\n</untrusted>" if text.strip() else "(none)"


# ---- the usual duration -----------------------------------------------------------------------------

USUAL_LABEL = "median of this step's last 5 finished runs (the stuck-step rule compares with 3 times this, min 20 min)"


def usual_ms(rt: Runtime, record: RunRecord, step: StepRecord) -> int | None:
    try:
        return rt.index.usual_step_ms(step.node_id, record)
    except Exception:  # noqa: BLE001
        log.exception("manager: could not read the usual duration of %s", step.id)
        return None


def usual_minutes(usual_ms_: int) -> int:
    """The one number of minutes the detector's summary and the brief both show."""
    return max(1, usual_ms_ // 60000)


def usual_lines(rt: Runtime, record: RunRecord, step: StepRecord) -> list[str]:
    usual = usual_ms(rt, record, step)
    if usual is None:
        return ["Usual duration of this step: unknown (no finished run of it to compare with)."]
    return [f"Usual duration of {step.node_name}: {usual_minutes(usual)} min ({USUAL_LABEL})."]


# ---- the step: output, result, process, wait ----------------------------------------------------------


def _result_of(step_dir: Path) -> tuple[CheckRunResult | None, datetime | None]:
    path = step_dir / RESULT_JSON
    try:
        result = CheckRunResult.model_validate_json(path.read_text(encoding="utf-8"))
        return result, datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except (OSError, ValueError):
        return None, None


def step_output_lines(rt: Runtime, record: RunRecord, step: StepRecord) -> list[str]:
    """What a step wrote, read from its directory (a running step has no `files` yet): result.json, the end of
    stdout.log and stderr.log, and the last progress. Says plainly when a file is missing or empty."""
    step_dir = rt.paths.step_dir(record.ticket, record.seq, step.id)
    lines: list[str] = []
    result, at = _result_of(step_dir)
    if result is not None and at is not None:
        failed = result.failed_tests or []
        what = f"{len(failed)} failure{'s' if len(failed) != 1 else ''}" if (failed or result.status == "fail") else "no failures"
        took = f" in {_minutes(result.duration_ms / 1000)}" if result.duration_ms else ""
        lines.append(f"The check finished at {_hhmm(at)} with status {result.status} ({what}){took}; exit code {result.exit_code}.")
        if failed:
            lines.append("Failed ids: " + ", ".join(failed[:MAX_FILES]) + (f" (+{len(failed) - MAX_FILES} more)" if len(failed) > MAX_FILES else ""))
        if result.error:
            lines.append(f"Error: {_cut(result.error, 200)}")
    elif step.status == "running":
        lines.append("No result.json yet: the check has not finished.")
    prog = progress.read_file(step_dir / progress.PROGRESS_FILE)
    if prog is not None:
        lines.append(
            f"Last progress: {prog.get('done')} done, {prog.get('failed')} failed"
            + (f" of {prog['total']}" if prog.get("total") else "") + (f"; phase {prog['phase']}" if prog.get("phase") else "")
            + (f"; updated {prog['updated_at']}" if prog.get("updated_at") else ""))
    for name in (STDOUT_LOG, STDERR_LOG):
        path = step_dir / name
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            lines.append(f"[{name}] does not exist yet.")
            continue
        lines.append(f"[{name}] ({len(text)} chars)\n" + (_untrusted(_tail(text, CUT_LOG)) if text.strip() else "(empty: the step printed nothing so far)"))
    return lines


def marked_process_lines(rt: Runtime, record: RunRecord, step: StepRecord) -> list[str]:
    """The processes that carry this step's marker (`MIFAL_RUN`/`MIFAL_STEP`, #487), the busiest first: pid, parent (1 means
    it runs on its own, outside the agent's call), run time, CPU and command. Tells a busy test run from a hung command
    from a loop that burns CPU."""
    from .. import leftovers

    procs = leftovers.scan(f"{record.ticket}/{record.seq}", step.id, rt.project.root)
    if not procs:
        return []
    procs.sort(key=lambda p: -p.cpu)
    lines = [f"Processes of this step ({len(procs)} carry its marker; the busiest {min(len(procs), MAX_PROCS)}):"]
    for p in procs[:MAX_PROCS]:
        lines.append(
            f"- pid {p.pid}, parent {p.ppid}" + (" (re-parented to pid 1: it runs on its own)" if p.ppid == 1 else "")
            + f", running {_minutes(p.elapsed_s)}, CPU {p.cpu:.0f}%: {_cut(p.command, 160)}")
    return lines


def process_lines(rt: Runtime, record: RunRecord, step: StepRecord) -> list[str]:
    """Is a process of this step alive? Matches commands that name the run's worktree or step directory; says how many
    test processes there are on the machine when none does (a test command rarely names its directory)."""
    marked = marked_process_lines(rt, record, step)
    try:
        rows = ps()
    except Exception:  # noqa: BLE001
        log.exception("manager: could not list processes")
        return marked
    if marked:
        return marked
    marks = {str(rt.paths.worktree(record.ticket)), str(rt.paths.step_dir(record.ticket, record.seq, step.id))}
    mine = [r for r in rows if any(m in r[3] for m in marks)]
    if mine:
        return ["Processes of this step:"] + [
            f"- pid {pid}, running {etime}, CPU {cpu:.0f}%: {_cut(cmd, 160)}" for pid, etime, cpu, cmd in mine[:MAX_PROCS]]
    tests = [r for r in rows if any(w in r[3] for w in _TEST_WORDS) and "ps -eo" not in r[3]]
    return [f"No process names this step's worktree or directory. {len(tests)} test process(es) run on the machine."]


@dataclass
class StepWait:
    """What a running step waits for, and whether the wait is progressing (the one seam to replace when #472 lands)."""

    kind: str  # "baseline" | "slot" | "main"
    since: str | None = None
    sha: str | None = None
    ahead: int | None = None
    progress: str = ""
    moving: bool = True
    over_limit: bool = False

    def text(self) -> str:
        what = {"baseline": f"the baseline of the base branch ({self.sha})",
                "main": f"the base branch to lose a failure it has too ({self.sha})"}.get(self.kind, "a check slot")
        extra = f", {self.ahead} check(s) ahead in the queue" if self.ahead is not None else ""
        state = "stalled" if not self.moving else "progressing"
        return (f"The step is waiting for {what}{extra}; since {self.since or 'unknown'}; "
                f"{self.progress + '; ' if self.progress else ''}the wait is {state}" + ("; it is past its limit" if self.over_limit else "") + ".")


def _declared_wait(rt: Runtime, step: StepRecord, now: datetime) -> StepWait:
    """`StepRecord.waiting_on`, written by the step itself while it waits for the baseline (#472)."""
    from ...settings import load_settings

    w = step.waiting_on
    assert w is not None
    since = _when(w.since)
    waited = max(0.0, (now - since).total_seconds()) if since is not None else 0.0
    if w.kind == "main":  # #1507: the CI step waits for main at most 2 h per run, and polls every minute
        from ..ci_main import WAIT_MAX_S

        return StepWait("main", since=w.since, sha=w.sha, progress="main has the same failure as the PR",
                        moving=waited < WAIT_MAX_S + 300.0, over_limit=waited >= WAIT_MAX_S + 300.0)
    limit_s = load_settings(rt.project).baseline_timeout_min * 60.0 + 300.0  # the step stops the wait itself at the limit
    snap = progress.snapshot(rt.project.root, BASELINE_TICKET, 0, w.sha) or {}
    since_move = _age_s(snap.get("last_move_at"), now)
    detail = (f"baseline {w.done or 0} done, {w.failed or 0} failed" + (f" of {w.total}" if w.total else "")
              if w.ahead is None else f"the baseline itself waits for a slot ({w.ahead} ahead)")
    moving = (since_move is None or since_move < BASELINE_STALL_S or w.ahead is not None) and waited < limit_s
    return StepWait("baseline", since=w.since, sha=w.sha, ahead=w.ahead, progress=detail,
                    moving=moving, over_limit=waited >= limit_s)


def step_wait(rt: Runtime, record: RunRecord, step: StepRecord, now: datetime) -> StepWait | None:
    """A running step waits for a check slot (its live state says so) or, with its own tests finished (result.json
    exists), for the baseline run of the base branch. None when it waits for neither."""
    if step.status != "running":
        return None
    if step.waiting_on is not None:  # #472: the step says what it waits for
        return _declared_wait(rt, step, now)
    root = rt.project.root
    snap = progress.snapshot(root, record.ticket, record.seq, step.id)
    if snap is not None and snap.get("state") == "waiting":
        age = _age_s(snap.get("last_move_at"), now) or 0.0
        return StepWait(
            "slot", since=snap.get("last_move_at"), ahead=snap.get("ahead"),
            moving=age < SLOT_LIMIT_S, over_limit=age >= SLOT_LIMIT_S)
    step_dir = rt.paths.step_dir(record.ticket, record.seq, step.id)
    result, finished = _result_of(step_dir)
    if result is None or finished is None:
        return None
    baselines = progress.snapshots(root, BASELINE_TICKET, 0)
    if not baselines:
        return None
    sha, base = sorted(baselines.items(), key=lambda kv: kv[1].get("last_move_at") or "")[-1]
    waited = max(0.0, (now - finished).total_seconds())
    since_move = _age_s(base.get("last_move_at"), now)
    counts = bool(base.get("has_counts"))
    moving = (since_move is None or since_move < BASELINE_STALL_S or not counts) and waited < BASELINE_LIMIT_S
    detail = f"baseline {base.get('done', 0)} done, {base.get('failed', 0)} failed" + (f" of {base['total']}" if base.get("total") else "")
    if base.get("state") == "waiting":
        detail = f"the baseline itself waits for a slot ({base.get('ahead')} ahead)"
    return StepWait("baseline", since=finished.isoformat(timespec="seconds"), sha=sha[:12], progress=detail,
                    moving=moving, over_limit=waited >= BASELINE_LIMIT_S)


def wait_lines(rt: Runtime, record: RunRecord, step: StepRecord, now: datetime) -> list[str]:
    wait = step_wait(rt, record, step, now)
    return [wait.text()] if wait is not None else ["The step is not waiting for a baseline or a check slot."]


# ---- the machine -------------------------------------------------------------------------------------


def machine_lines(rt: Runtime) -> list[str]:
    from ...settings import load_settings

    load, cpus = loadavg()
    lines = [
        "Machine: load average " + (f"{load}" if load is not None else "unknown") + f" on {cpus if cpus else '?'} CPUs; "
        f"check slot limit {load_settings(rt.project).max_concurrent_checks}.",
    ]
    active = rt.index.active()
    tests: list[str] = []
    for rec in active:
        cur = next((s for s in reversed(rec.steps) if s.status == "running"), None)
        lines.append(f"- #{rec.ticket} run {rec.seq} {rec.status}" + (f", at {cur.node_name} ({cur.id})" if cur else ""))
        for sid, snap in progress.for_run(rt.project.root, rec).items():
            tests.append(
                f"#{rec.ticket} {sid}: {snap.get('state')}" + (f", {snap.get('ahead')} ahead" if snap.get("ahead") is not None else "")
                + f", {snap.get('done', 0)} done, {snap.get('failed', 0)} failed")
    for sha, snap in progress.snapshots(rt.project.root, BASELINE_TICKET, 0).items():
        tests.append(f"baseline of {sha}: {snap.get('state')}, {snap.get('done', 0)} done, {snap.get('failed', 0)} failed")
    lines.append(f"Active runs: {len(active)}." if active else "No active runs.")
    lines.append("Test runs in progress: " + ("; ".join(tests) if tests else "none"))
    return lines


# ---- the PR and its CI -------------------------------------------------------------------------------


def _step_errors(rt: Runtime, record: RunRecord, step: StepRecord | None) -> list[str]:
    try:
        raw = rt.paths.events(record.ticket, record.seq).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found: list[str] = []
    for line in raw:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") not in ("error", "warning"):
            continue
        if step is not None and (ev.get("data") or {}).get("step") not in (None, step.id):
            continue
        found.append(f"{str(ev.get('ts', ''))[11:19]} {_cut(str(ev.get('message', '')), 200)}")
    return found[-CUT_ERRORS:]


def pr_ci_lines(rt: Runtime, record: RunRecord, step: StepRecord | None, github: Any) -> list[str]:
    """Only for a run with a PR: mergeability, the checks on the head, the step's last errors, one timed GitHub call."""
    if record.pr is None or github is None:
        return []
    lines = [f"The run's PR #{record.pr.number}:"]
    try:
        started = clock()
        pr = github.get_pr(record.pr.number)
        latency = clock() - started
    except (GitHubError, OSError) as exc:
        return lines + [f"GitHub probe failed now: {_cut(str(exc), 200)}"]
    lines.append(
        f"- state {pr.state}, draft {pr.draft}, mergeable {pr.mergeable}, mergeStateStatus {pr.mergeable_state or 'unknown'}"
        + (" (conflicts with the base: GitHub starts no CI on a conflicting PR)" if pr.mergeable_state == "dirty" else ""))
    lines.append(f"- GitHub answered one call in {latency * 1000:.0f} ms.")
    try:
        checks = github.list_checks(pr.head_sha) if pr.head_sha else []
    except GitHubError as exc:
        lines.append(f"- could not read the checks: {_cut(str(exc), 200)}")
    else:
        states = {s: sum(1 for c in checks if c.state == s) for s in ("success", "pending", "failure")}
        lines.append(
            f"- {len(checks)} check run(s) on the head {pr.head_sha[:7] or '?'}"
            + (f" ({', '.join(f'{n} {s}' for s, n in states.items() if n)})" if checks else " (none started)"))
    errors = _step_errors(rt, record, step)
    if errors:
        lines += ["- the last errors of the step:", _untrusted("\n".join(errors))]
    return lines


# ---- the branch --------------------------------------------------------------------------------------


def carried_subjects(commits: list[tuple[str, str]], ticket: str) -> list[tuple[str, str, int | None]]:
    """(sha, subject, other ticket or None) for commits oldest first: a subject that names another ticket
    ("mifal(#454): ...") was carried from that ticket's branch."""
    out: list[tuple[str, str, int | None]] = []
    for sha, subject in reversed(commits):
        m = re.match(r"^[\w.-]+\(#(\d+)\)", subject)
        other = int(m.group(1)) if m and m.group(1) != str(ticket) else None
        out.append((sha, subject, other))
    return out


def branch_split(
    ordered: list[tuple[str, str, int | None]],
) -> tuple[list[tuple[str, str, int | None]], list[tuple[str, str, int | None]]]:
    """(leading, stranded) of `carried_subjects` output: leading carried commits come before the first own commit (the
    ones `Stacker.rebase_onto_base` drops, `stack.carried_upstream`; keep the two the same rule); stranded ones come after."""
    leading: list[tuple[str, str, int | None]] = []
    seen_own = False
    stranded: list[tuple[str, str, int | None]] = []
    for c in ordered:
        if c[2] is None:
            seen_own = True
        elif seen_own:
            stranded.append(c)
        else:
            leading.append(c)
    return leading, stranded


def _on_base(git: Any, base_ref: str, sha: str) -> str:
    try:
        v = git.is_on_base(base_ref, sha)
    except Exception:  # noqa: BLE001 - a reader that cannot tell says unknown
        return "unknown"
    return "unknown" if v is None else ("yes" if v else "no")


_PATH_IN_TEXT = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.[A-Za-z]{1,5})(?::(\d+))?")
MAX_EXCERPT_FILES, MAX_EXCERPT_LINES = 3, 60


def file_excerpt_lines(git: Any, ref: str, texts: list[str]) -> list[str]:
    """Excerpts (up to 3 files, 60 lines each) of the files the failure texts name, read at `ref` (the branch head), so
    the analysis rests on the code. Files that are not there are left out; a line number centres the excerpt."""
    found: dict[str, int | None] = {}
    for text in texts:
        for m in _PATH_IN_TEXT.finditer(text or ""):
            path = m.group(1)
            if "/" not in path and "." not in path:
                continue
            found.setdefault(path, int(m.group(2)) if m.group(2) else None)
    out: list[str] = []
    for path, line_no in found.items():
        if len([1 for x in out if x.startswith("[file ")]) >= MAX_EXCERPT_FILES:
            break
        try:
            body = git.show_file(ref, path)
        except Exception:  # noqa: BLE001
            continue
        if body is None:
            continue
        rows = body.splitlines()
        start = max(0, (line_no or 1) - 1 - MAX_EXCERPT_LINES // 2) if line_no else 0
        chunk = rows[start:start + MAX_EXCERPT_LINES]
        numbered = "\n".join(f"{start + i + 1}: {r}" for i, r in enumerate(chunk))
        out.append(f"[file {path} at {ref}, lines {start + 1}-{start + len(chunk)} of {len(rows)}]")
        out.append(_untrusted(_cut(numbered, 6000)))
    return out


def branch_lines(rt: Runtime, record: RunRecord, git: Any, base: str | None = None) -> list[str]:
    """Commits ahead of the base with their subjects (the ones named for another ticket are flagged), the merge-base,
    the files a merge with the base would conflict in, and blockers that merged after the branch was built."""
    if git is None or not record.branch:
        return []
    from ...settings import load_settings

    base = base or record.base_branch or load_settings(rt.project).base_branch or "main"
    head, base_ref = f"origin/{record.branch}", f"origin/{base}"
    lines = [f"The branch {record.branch} against {base_ref}:"]
    try:
        commits = git.commits_ahead(base_ref, head)
        merge_base = git.merge_base(base_ref, head)
        conflicts = git.merge_conflicts(base_ref, head)
    except GitError as exc:
        return lines + [f"(could not read it: {_cut(str(exc), 200)})"]
    ordered = carried_subjects(commits, record.ticket)
    leading, stranded = branch_split(ordered)
    lead_shas = {c[0] for c in leading}
    carried = leading + stranded
    lines.append(f"- {len(commits)} commit(s) ahead, merge-base {merge_base[:7]} (recorded base {(record.base_sha or '?')[:7]}).")
    lines.append("- the commits, oldest first (sha, subject, the ticket it is named for, whether its patch is already on the base):")
    for sha, subject, other in ordered[:MAX_COMMITS]:
        if other is None:
            named = "own"
        else:
            named = f"NAMED FOR #{other}, another ticket; carried, " + ("leading" if sha in lead_shas else "NOT leading")
        lines.append(f"  - {sha[:7]} {_cut(subject, 100)}  [{named}; on base: {_on_base(git, base_ref, sha)}]")
    if len(ordered) > MAX_COMMITS:
        lines.append(f"  - (+{len(ordered) - MAX_COMMITS} more, newer)")
    if carried:
        lines.append(
            "- " + str(len(carried)) + " commit(s) belong to another ticket: " + ", ".join(sorted({f"#{c[2]}" for c in carried}))
            + ". Suspect a stale stack: the blocker was squash-merged and its commits are carried on this branch.")
        lines.append(
            f"- `rebase_onto_base` drops only the {len(leading)} leading carried commit(s) (before the ticket's first own commit)"
            + (f"; {len(stranded)} carried commit(s) come after an own commit ({', '.join(c[0][:7] for c in stranded)}) and would stay,"
               " so it cannot fix a cause in them." if stranded else "."))
    lines.append("- a merge with the base conflicts in: " + (", ".join(conflicts[:MAX_FILES]) if conflicts else "no file (it merges cleanly)"))
    lines += _blocker_lines(rt, record)
    return lines


def _blocker_lines(rt: Runtime, record: RunRecord) -> list[str]:
    try:
        from ...board import _blocker_numbers  # noqa: PLC0415 - the issue's blockers, open or not

        with Session(rt.engine) as s:
            issue = s.get(IssueRow, int(record.ticket))
            numbers = _blocker_numbers(issue.blocked_by_json) if issue is not None else []
            if record.stack_on is not None and record.stack_on not in numbers:
                numbers.append(record.stack_on)
            closed = [n for n in numbers if (b := s.get(IssueRow, n)) is not None and b.state == "closed"]
    except Exception:  # noqa: BLE001
        log.exception("manager: could not read the blockers of #%s", record.ticket)
        return []
    if not numbers:
        return []
    out = ["- blockers: " + ", ".join(f"#{n}" for n in numbers) + (f"; merged or closed since: {', '.join(f'#{n}' for n in closed)}" if closed else "; none merged yet")]
    if closed and record.stack_on in closed:
        out.append(f"- the run is still stacked on #{record.stack_on}, which has merged: the stack is stale.")
    return out


def safe(part: Callable[[], list[str]], what: str) -> list[str]:
    """A part of the brief is a best effort: a failure is logged and the part left out."""
    try:
        return part()
    except Exception:  # noqa: BLE001
        log.exception("manager: could not build the brief part %s", what)
        return []



def safe_wait(rt: Runtime, record: RunRecord, step: StepRecord, now: datetime) -> StepWait | None:
    """`step_wait` for the detector: a failure to read means "not known to be waiting", so the step is judged on time."""
    try:
        return step_wait(rt, record, step, now)
    except Exception:  # noqa: BLE001
        log.exception("manager: could not read what %s waits for", step.id)
        return None
