"""Fact checks (#1216, docs/challenger.md, "Fact checks"): a script with an expected result that shows a claim is true,
run again whenever asked.

No FastAPI and no clock of its own: every writer takes `now`. Everything is behind the toggle `mifal-1204-challenger`
(`run_check`, `run_due` and `on_merged` do nothing and write nothing while it is off).

The script is written by an agent, so the runner gives it no secret and no way to touch the owner's checkout: a
throwaway detached worktree at `origin/<base>`, an environment built from scratch (no token, nothing from `env_allow`),
its own process group killed at the timeout and once more after the run to reap leftovers, one check at a time, and the
worktree removed whatever happens."""

from __future__ import annotations

import json
import logging
import os
import resource
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import challenges
from .challenges import ChallengeError, refusal
from .db import ChallengeRow, FactCheckRow, FactCheckRunRow, utcnow
from .runtime.paths import RuntimePaths

log = logging.getLogger("mifal.fact_checks")

RESULTS = ("holds", "flipped", "error", "timeout")
SUBJECT_KINDS = ("note", "challenge")
AUTHORS = ("challenger", "owner")
MAX_TIMEOUT_S = 60
MAX_SCRIPT = 8000
OUTPUT_TAIL = 4000
#: a script may write at most this much to its output file (RLIMIT_FSIZE); past it the script gets SIGXFSZ -> `error`
MAX_OUTPUT_BYTES = 1 << 20
#: how much of the end of the output is read back and matched against `expect_contains` (more than OUTPUT_TAIL)
OUTPUT_WINDOW = 64 * 1024
WEEK = timedelta(days=7)
HISTORY = 20

#: one check at a time, in the whole process
_LOCK = threading.Lock()
#: called with (FactCheckRow) when a check flips from `holds` to `flipped`: the own actions and the brain rules subscribe
on_flip: list[Callable[[FactCheckRow], None]] = []


@dataclass
class RawResult:
    result: str  # holds | flipped | error | timeout
    exit_code: int | None = None
    output: str = ""
    commit: str = ""
    duration_ms: int = 0


def _iso(at: datetime) -> str:
    return at.isoformat()


def files_of(row: FactCheckRow) -> list[str]:
    return json.loads(row.files_json or "[]")


# ---- the store ---------------------------------------------------------------------------------------


def _clean_files(files: list[str]) -> list[str]:
    out: list[str] = []
    for f in files:
        p = PurePosixPath(str(f).strip().rstrip("/"))
        if not str(f).strip() or p.is_absolute() or ".." in p.parts or str(p) in ("", "."):
            raise refusal(422, f"the file {f!r} is not a path inside the repo", "name files relative to the repo root")
        out.append(str(p))
    return list(dict.fromkeys(out))


def create(
    engine: Engine, now: datetime, *, subject_kind: str, subject: str, script: str, expect_exit: int = 0,
    expect_contains: str = "", timeout_s: int = 30, author: str = "challenger", files: list[str] | None = None,
) -> FactCheckRow:
    """Store a check (it does not run it: the caller runs it right away with `run_check`)."""
    if subject_kind not in SUBJECT_KINDS:
        raise refusal(422, f"unknown subject kind {subject_kind!r}", f"use one of {', '.join(SUBJECT_KINDS)}")
    if author not in AUTHORS:
        raise refusal(422, f"unknown author {author!r}", f"use one of {', '.join(AUTHORS)}")
    if not subject.strip():
        raise refusal(422, "the check has no subject", "give a note id or a challenge id")
    if not script.strip():
        raise refusal(422, "the script is empty", "write the commands that show the claim is true")
    if len(script) > MAX_SCRIPT:
        raise refusal(422, f"the script is longer than {MAX_SCRIPT} characters", "shorten it")
    if not 1 <= timeout_s <= MAX_TIMEOUT_S:
        raise refusal(422, f"the timeout {timeout_s} is out of range", f"use 1 to {MAX_TIMEOUT_S} seconds")
    clean = _clean_files(files or [])
    if subject_kind == "challenge":
        with Session(engine) as s:
            if not subject.isdigit() or s.get(ChallengeRow, int(subject)) is None:
                raise refusal(404, f"the challenge {subject} does not exist", "use the id of a challenge")
    row = FactCheckRow(
        subject_kind=subject_kind, subject=subject.strip(), script=script, expect_exit=expect_exit,
        expect_contains=expect_contains, timeout_s=timeout_s, author=author,
        files_json=json.dumps(clean), created_at=_iso(now),
    )
    with Session(engine) as s:
        s.add(row)
        s.commit()
        s.refresh(row)
    return row


def get(engine: Engine, check_id: int) -> FactCheckRow:
    with Session(engine) as s:
        row = s.get(FactCheckRow, check_id)
    if row is None:
        raise refusal(404, f"the fact check {check_id} does not exist", "list the checks and use one of its ids")
    return row


def list_checks(engine: Engine, subject: str | None = None) -> list[FactCheckRow]:
    q = select(FactCheckRow).order_by(col(FactCheckRow.id).desc())
    if subject:
        q = q.where(FactCheckRow.subject == subject)
    with Session(engine) as s:
        return list(s.exec(q).all())


def history(engine: Engine, check_id: int, limit: int = HISTORY) -> list[FactCheckRunRow]:
    q = (select(FactCheckRunRow).where(FactCheckRunRow.fact_check_id == check_id)
         .order_by(col(FactCheckRunRow.id).desc()).limit(limit))
    with Session(engine) as s:
        return list(s.exec(q).all())


# ---- the runner --------------------------------------------------------------------------------------


def minimal_env(home: Path) -> dict[str, str]:
    """The whole environment of a script: built from scratch, never from mifal's own. No token, nothing from `env_allow`."""
    return {
        "PATH": os.environ.get("PATH") or "/usr/bin:/bin:/usr/local/bin",
        "LANG": os.environ.get("LANG") or "C.UTF-8",
        "HOME": str(home), "TMPDIR": str(home), "CI": "1",
    }


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _limit_output() -> None:
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))


def _read_end(path: Path) -> str:
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - OUTPUT_WINDOW))
        return f.read().decode("utf-8", "replace")


def _tail(text: str) -> str:
    return text[-OUTPUT_TAIL:]


def _matches(check: FactCheckRow, code: int, output: str) -> bool:
    return code == check.expect_exit and (not check.expect_contains or check.expect_contains in output)


def _execute(git: Any, paths: RuntimePaths, base: str, check: FactCheckRow, timeout_s: float) -> RawResult:
    """One run in a throwaway worktree at `origin/<base>`. The worktree and the output file are gone afterwards."""
    started = time.monotonic()
    name = f"{check.id}-{uuid.uuid4().hex[:8]}"
    wt = paths.root / "fact-checks" / name
    out_file = paths.root / "fact-checks" / f"{name}.out"
    ref = f"origin/{base}"
    commit = ""
    pgid: int | None = None

    def done(result: str, code: int | None = None, output: str = "") -> RawResult:
        return RawResult(result, code, _tail(output), commit, int((time.monotonic() - started) * 1000))

    try:
        try:
            git.fetch(base)
        except Exception as exc:  # noqa: BLE001 - best effort: the last fetched origin/<base> is still a fair copy
            log.info("fact check %s: could not fetch %s: %s", check.id, base, exc)
        try:
            commit = git.rev_parse(ref)
            git.ensure_detached_worktree(wt, ref)
        except Exception as exc:  # noqa: BLE001 - reported as the result
            return done("error", output=f"could not make a copy of {ref}: {exc}")
        out_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with out_file.open("wb") as sink:
                proc = subprocess.Popen(
                    ["bash", "-c", check.script], cwd=wt, env=minimal_env(wt), stdin=subprocess.DEVNULL,
                    stdout=sink, stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=_limit_output,
                )
        except (OSError, subprocess.SubprocessError) as exc:
            return done("error", output=f"could not start the script: {exc}")
        pgid = proc.pid
        try:
            code = proc.wait(timeout=timeout_s)
            timed_out = False
        except subprocess.TimeoutExpired:
            code, timed_out = None, True
        _kill_group(pgid)  # at the timeout the script; after a normal end its leftovers
        if timed_out:
            proc.wait()
        text = _read_end(out_file)
        if timed_out:
            return done("timeout", None, text)
        if code is not None and (code < 0 or (code in (126, 127) and code != check.expect_exit)):
            return done("error", code, text)  # killed by a signal or the shell could not run a command
        return done("holds" if _matches(check, code, text) else "flipped", code, text)
    finally:
        if pgid is not None:
            _kill_group(pgid)
        try:
            git.remove_worktree(wt)
        except Exception:  # noqa: BLE001 - the rmtree below is the fallback; the result must not be lost
            log.warning("fact check %s: could not remove the worktree %s", check.id, wt, exc_info=True)
        shutil.rmtree(wt, ignore_errors=True)
        out_file.unlink(missing_ok=True)


def run_check(
    engine: Engine, git: Any, paths: RuntimePaths, base: str, check_id: int, now: datetime, *, home: Any = None,
    wait: bool = True, timeout_override_s: float | None = None,
    execute: Callable[..., RawResult] = _execute,
) -> FactCheckRow:
    """Run one check, store the result and its history row, and raise the flip event. Blocking: call it in a thread.
    `wait=False` refuses with 409 when another check is running. `ChallengerOff` while the toggle is off."""
    if not challenges.enabled(home):
        raise challenges.ChallengerOff(challenges.TOGGLE)
    row = get(engine, check_id)
    if not _LOCK.acquire(blocking=wait):
        raise refusal(409, "another fact check is running", "try again when it finishes")
    try:
        limit = timeout_override_s if timeout_override_s is not None else min(row.timeout_s, MAX_TIMEOUT_S)
        raw = execute(git, paths, base, row, limit)
    finally:
        _LOCK.release()
    return _record(engine, check_id, raw, now)


def _record(engine: Engine, check_id: int, raw: RawResult, now: datetime) -> FactCheckRow:
    with Session(engine) as s:
        row = s.get(FactCheckRow, check_id)
        if row is None:  # deleted while it ran
            raise refusal(404, f"the fact check {check_id} does not exist", "list the checks and use one of its ids")
        before = row.last_result
        row.last_result, row.last_at, row.last_output, row.due_at = raw.result, _iso(now), raw.output, None
        s.add(row)
        s.add(FactCheckRunRow(
            fact_check_id=check_id, at=_iso(now), result=raw.result, exit_code=raw.exit_code,
            duration_ms=raw.duration_ms, output_tail=raw.output, commit=raw.commit,
        ))
        flipped = before == "holds" and raw.result == "flipped"
        if flipped and row.subject_kind == "challenge" and row.subject.isdigit():
            challenges._event(s, int(row.subject), now, "fact_check_flipped", "rule", f"fact check {check_id} flipped",
                              data={"fact_check_id": check_id, "subject": row.subject})
        s.commit()
        s.refresh(row)
    if flipped:
        log.info("fact check %s flipped (%s %s)", check_id, row.subject_kind, row.subject)
        for hook in list(on_flip):
            try:
                hook(row)
            except Exception:  # noqa: BLE001 - a subscriber must not undo the result
                log.warning("fact check flip hook failed", exc_info=True)
    return row


# ---- when ---------------------------------------------------------------------------------------------


def is_due(row: FactCheckRow, now: datetime) -> bool:
    """A merge asked for it, it never ran, or its last run is a week old."""
    if row.due_at or not row.last_at:
        return True
    return now - datetime.fromisoformat(row.last_at) >= WEEK


def run_due(
    engine: Engine, git: Any, paths: RuntimePaths, base: str, now: datetime, *, home: Any = None,
    execute: Callable[..., RawResult] = _execute,
) -> list[int]:
    """The weekly pass and the merge trigger: run every check that is due, one at a time. Blocking: call it in a thread.
    Nothing happens while the toggle is off."""
    if not challenges.enabled(home):
        return []
    ran: list[int] = []
    for row in sorted(list_checks(engine), key=lambda r: r.id or 0):
        if not is_due(row, now):
            continue
        try:
            run_check(engine, git, paths, base, row.id or 0, now, home=home, execute=execute)
            ran.append(row.id or 0)
        except ChallengeError as exc:
            log.info("fact check %s not run: %s", row.id, exc.message)
        except Exception:  # noqa: BLE001 - one broken check must not stop the others
            log.warning("fact check %s failed to run", row.id, exc_info=True)
    return ran


def resolve_base(project: Any, gh: Any) -> str:
    """The base branch: the repo's setting, else the GitHub default, else `main`."""
    from .settings import load_settings

    base = load_settings(project).base_branch
    if base:
        return base
    try:
        return gh.repo().default_branch if gh is not None else "main"
    except Exception as exc:  # noqa: BLE001 - `main` is the usual answer
        log.info("fact checks: no default branch from GitHub: %s", exc)
        return "main"


def _names(entry: str, changed: str) -> bool:
    return changed == entry or changed.startswith(entry + "/")


def mark_files_changed(engine: Engine, changed: list[str], now: datetime, *, home: Any = None) -> list[int]:
    """Mark the checks that name a changed file (or a folder of it): the next upkeep pass runs them."""
    if not challenges.enabled(home) or not changed:
        return []
    hit: list[int] = []
    with Session(engine) as s:
        for row in s.exec(select(FactCheckRow)).all():
            if any(_names(e, c) for e in files_of(row) for c in changed):
                row.due_at = _iso(now)
                s.add(row)
                hit.append(row.id or 0)
        s.commit()
    return hit


def on_merged(project: Any, engine: Engine, gh: Any, pr: Any, now: datetime | None = None) -> list[int]:
    """Best effort, never raises: a PR merged into the base branch. Queues the checks that name a file it changed."""
    try:
        if not challenges.enabled(project.home):
            return []
        try:
            files = list(gh.list_pr_files(pr.number))
        except Exception as exc:  # noqa: BLE001 - fall back to git when GitHub does not say
            log.info("fact checks: no file list for PR #%s from GitHub: %s", pr.number, exc)
            from .brain_recheck import changed_files

            files = changed_files(project.root, f"{pr.merge_commit_sha}^", pr.merge_commit_sha) if pr.merge_commit_sha else []
        return mark_files_changed(engine, files, now or utcnow(), home=project.home)
    except Exception as exc:  # noqa: BLE001 - a merge never fails for this
        log.warning("fact checks: could not queue after PR #%s: %s", getattr(pr, "number", "?"), exc)
        return []
