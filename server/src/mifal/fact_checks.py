"""Fact checks (#1216, docs/challenger.md, "Fact checks"): a script with an expected result that shows a claim is true,
run again whenever asked.

No FastAPI and no clock of its own: every writer takes `now`. Everything is behind the toggle `mifal-1204-challenger`
(`run_check`, `run_due` and `on_merged` do nothing and write nothing while it is off).

The script is written by an agent, so the runner gives it no secret and no way to change the owner's repository: a
throwaway copy of `origin/<base>` (`git clone --shared --no-checkout`, a detached checkout, no remote: its own refs and
config), an environment built from scratch (no token, nothing from `env_allow`), its own process group killed at the
timeout, and once more after the run, with the processes that left the group found by their marker
(`runtime/leftovers.py`). One check at a time, and the copy is removed whatever happens. What it does not stop: the
script is isolated (#1265, `fact_check_sandbox.py`): no network, no reading of the home folder, mifal's data or the owner's
checkout, writing only in its copy; without isolation it does not run (result `error`). A script written by the Challenger
or an agent also waits for the owner's approval before its first run (`approval`)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import hashlib
import json
import logging
import os
import select as _select
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import challenges, fact_check_sandbox
from .challenges import ChallengeError, refusal
from .db import ChallengeRow, FactCheckRow, FactCheckRunRow, utcnow
from .runtime import leftovers, proc_group
from .runtime.paths import RuntimePaths
from .vcs import git_safe

log = logging.getLogger("mifal.fact_checks")

RESULTS = ("holds", "flipped", "error", "timeout")
SUBJECT_KINDS = ("note", "challenge")
AUTHORS = ("challenger", "owner")
APPROVALS = ("approved", "waiting", "denied")
MAX_TIMEOUT_S = 60
MAX_SCRIPT = 8000
OUTPUT_TAIL = 4000
#: a script may write at most this much to its output; the parent reads the pipe and kills the group past it -> `error`
MAX_OUTPUT_BYTES = 1 << 20
#: how much of the end of the output is read back and matched against `expect_contains` (more than OUTPUT_TAIL)
OUTPUT_WINDOW = 64 * 1024
WEEK = timedelta(days=7)
HISTORY = 20
#: at most this many checks run in one `run_due` pass (the pass is awaited by the hub's profile loop)
MAX_PER_PASS = 3
#: the `MIFAL_RUN` marker of a script's processes (runtime/leftovers.py)
LEFTOVER_RUN = "fact-check"
HoldFactory = Callable[[], AbstractContextManager[None]]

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
    proves: str = "", by_person: bool = True,
) -> FactCheckRow:
    """Store a check (it does not run it: the caller runs it right away with `run_check`). A check of the owner made by a
    person is approved; every other waits for the owner's answer (`by_person=False`: an agent made it, whatever `author`)."""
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
        files_json=json.dumps(clean), created_at=_iso(now), proves=proves.strip()[:300],
    )
    if author == "owner" and by_person:
        row.approval, row.approved_hash = "approved", script_hash(script)
    else:
        row.approval = "waiting"
    with Session(engine) as s:
        s.add(row)
        s.commit()
        s.refresh(row)
    return row


def script_hash(script: str) -> str:
    return hashlib.sha256(script.encode("utf-8")).hexdigest()


def effective_approval(row: FactCheckRow) -> str:
    """`approved`, `waiting` or `denied`. A check stored before #1265 has none: the owner's runs, the Challenger's waits.
    An answer is for exactly one script: a check whose script changed since waits again."""
    state = row.approval
    if state not in APPROVALS:
        return "approved" if row.author == "owner" else "waiting"
    if row.approved_hash and row.approved_hash != script_hash(row.script):
        return "waiting"
    return state


def is_approved(row: FactCheckRow) -> bool:
    return effective_approval(row) == "approved"


def answer(engine: Engine, check_id: int, allow: bool, who: str, now: datetime, *, home: Any = None) -> FactCheckRow:
    """The owner's answer to a waiting check. 409 when it is not waiting. Writes a challenge event for a card's check."""
    if not challenges.enabled(home):
        raise challenges.ChallengerOff(challenges.TOGGLE)
    with Session(engine) as s:
        row = s.get(FactCheckRow, check_id)
        if row is None:
            raise refusal(404, f"the fact check {check_id} does not exist", "list the checks and use one of its ids")
        state = effective_approval(row)
        if state != "waiting":
            raise refusal(409, f"the fact check {check_id} is already {state}", "it cannot be answered twice")
        row.approval, row.approved_hash = "approved" if allow else "denied", script_hash(row.script)
        row.answered_by, row.answered_at = who, _iso(now)
        s.add(row)
        if row.subject_kind == "challenge" and row.subject.isdigit() and s.get(ChallengeRow, int(row.subject)) is not None:
            challenges._event(
                s, int(row.subject), now, "fact_check_allowed" if allow else "fact_check_denied", who,
                f"fact check {check_id} {'allowed' if allow else 'denied'}", data={"fact_check_id": check_id},
            )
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
        "HOME": str(home), "TMPDIR": str(home), "XDG_CACHE_HOME": str(home / ".cache"), "CI": "1",
    }


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _tail(text: str) -> str:
    return text[-OUTPUT_TAIL:]


def _matches(check: FactCheckRow, code: int, output: str) -> bool:
    return code == check.expect_exit and (not check.expect_contains or check.expect_contains in output)


#: how long a worker thread waits for the runtime's git lock (a restack or a merge may hold it for minutes), and how often it
#: looks whether mifal is stopping meanwhile (#1570)
HOLD_LIMIT_S = 600.0
HOLD_SLICE_S = 0.5


class _Claim:
    """Who decides between "the thread got the lock" and "the thread gave up": one small lock, so a lock that arrives after
    the thread gave up is released at once and never stays held."""

    def __init__(self) -> None:
        self.guard = threading.Lock()
        self.got = False
        self.gave_up = False


async def _take(lock: Any, claim: _Claim) -> bool:
    await lock.acquire()
    with claim.guard:
        if claim.gave_up:
            lock.release()
            return False
        claim.got = True
        return True


def hold_from_thread(
    lock: Any, loop: asyncio.AbstractEventLoop, limit_s: float = HOLD_LIMIT_S, slice_s: float = HOLD_SLICE_S,
) -> Callable[[], AbstractContextManager[None]]:
    """A context manager for a worker thread that takes the runtime's (asyncio) git lock on its event loop. It waits at most
    `limit_s`, and ends at once when the loop is closed or no longer runs (mifal is stopping): `RuntimeError` with the reason."""

    @contextlib.contextmanager
    def hold() -> Iterator[None]:
        stopping = "mifal is stopping: the git lock was not taken"
        if loop.is_closed() or not loop.is_running():
            raise RuntimeError(stopping)
        claim = _Claim()
        try:
            pending = asyncio.run_coroutine_threadsafe(_take(lock, claim), loop)
        except RuntimeError as exc:  # the loop closed between the check and now
            raise RuntimeError(stopping) from exc
        deadline = time.monotonic() + limit_s
        while True:
            try:
                pending.result(timeout=slice_s)
                break
            except concurrent.futures.TimeoutError:
                pass
            except (concurrent.futures.CancelledError, asyncio.CancelledError) as exc:  # the loop ended with the request open
                raise RuntimeError(stopping) from exc
            with claim.guard:
                if claim.got:
                    break
                over = time.monotonic() >= deadline
                dead = loop.is_closed() or not loop.is_running()
                if over or dead:
                    claim.gave_up = True
            if over or dead:
                pending.cancel()
                if dead:
                    raise RuntimeError(stopping)
                raise RuntimeError(f"the git lock was not free after {limit_s:g} seconds: another job holds it")
        try:
            yield
        finally:
            try:
                loop.call_soon_threadsafe(lock.release)
            except RuntimeError:  # the loop is closed: mifal is stopping and nothing waits for the lock any more
                log.info("git lock not released: the event loop is closed")

    return hold


def _git(args: list[str], cwd: Path) -> None:
    proc = git_safe.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=120, check=False,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if proc.returncode != 0:
        raise RuntimeError(f"`git {' '.join(args)}` failed: {(proc.stderr or proc.stdout).strip()[-300:]}")


def _make_copy(source: Path, dest: Path, commit: str) -> None:
    """A copy with its own refs and config and no remote (a worktree would share all three with the owner's repo): objects
    are shared read-only through `alternates`, the commit is checked out detached and `origin` is removed."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    _git(["clone", "--shared", "--no-checkout", "--quiet", str(source), str(dest)], dest.parent)
    _git(["checkout", "--quiet", "--detach", commit], dest)
    _git(["remote", "remove", "origin"], dest)


def _collect(proc: subprocess.Popen[bytes], deadline: float) -> tuple[bytes, str]:
    """Read the output through the pipe, keeping the last OUTPUT_WINDOW bytes. Returns (output, how it ended): `exit`,
    `timeout` or `overflow` (more than MAX_OUTPUT_BYTES: the caller kills the group). The pipe is read here, in the parent,
    so only the output is capped, never the files the script writes."""
    assert proc.stdout is not None
    fd = proc.stdout.fileno()
    buf, total, eof = bytearray(), 0, False
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return bytes(buf), "timeout"
        ready, _, _ = _select.select([fd], [], [], min(remaining, 0.2))
        if ready:
            chunk = os.read(fd, 65536)
            if chunk:
                buf += chunk
                total += len(chunk)
                del buf[:-OUTPUT_WINDOW]
                if total > MAX_OUTPUT_BYTES:
                    return bytes(buf), "overflow"
                continue
            eof = True
        if eof:  # the output is closed, but the script may still be running (GNU grep closes stdout just before it
            try:  # exits): let it, up to the deadline; killing it now could turn its exit code into -9
                proc.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                return bytes(buf), "timeout"
        if eof or proc.poll() is not None:
            if not eof:  # the script ended but a background child may hold the pipe: take what is there, no more
                while _select.select([fd], [], [], 0)[0]:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    buf += chunk
                    total += len(chunk)
                    del buf[:-OUTPUT_WINDOW]
                    if total > MAX_OUTPUT_BYTES:
                        return bytes(buf), "overflow"
            return bytes(buf), "exit"


def _execute(
    git: Any, paths: RuntimePaths, base: str, check: FactCheckRow, timeout_s: float, *, hold: HoldFactory | None = None,
) -> RawResult:
    """One run in a throwaway copy of `origin/<base>`. The copy is gone afterwards and so is everything the script left."""
    started = time.monotonic()
    name = f"{check.id}-{uuid.uuid4().hex[:8]}"
    copy = paths.root / "fact-checks" / name
    ref = f"origin/{base}"
    commit = ""
    pgid: int | None = None
    marker = leftovers.marker_env(LEFTOVER_RUN, check.id or 0, name, paths.project.root)
    live_run = f"{LEFTOVER_RUN}/{check.id or 0}"

    def done(result: str, code: int | None = None, output: str = "") -> RawResult:
        return RawResult(result, code, _tail(output), commit, int((time.monotonic() - started) * 1000))

    isolation = fact_check_sandbox.check()
    if not isolation.ok or isolation.isolation is None:  # the script is never started without isolation
        return done("error", output=fact_check_sandbox.refusal_text(isolation))
    proc_group.mark_live(live_run, name)  # #1482: the sweep does not stop a script that is still running
    try:
        try:
            with hold() if hold else contextlib.nullcontext():  # the fetch and the copy touch the shared repository
                try:
                    git.fetch(base)
                except Exception as exc:  # noqa: BLE001 - best effort: the last fetched origin/<base> is still a fair copy
                    log.info("fact check %s: could not fetch %s: %s", check.id, base, exc)
                commit = git.rev_parse(ref)
                _make_copy(getattr(git, "root", None) or paths.project.root, copy, commit)
        except Exception as exc:  # noqa: BLE001 - reported as the result
            return done("error", output=f"could not make a copy of {ref}: {exc}")
        try:
            from .home import home_dir

            private = fact_check_sandbox.private_roots(
                Path.home(), home_dir(), paths.project.root, getattr(git, "root", None) or "",
            )
            argv = fact_check_sandbox.wrap(isolation.isolation, ["bash", "-c", check.script], copy, private)
            proc = subprocess.Popen(
                argv, cwd=fact_check_sandbox.real(copy), env={**minimal_env(copy), **marker}, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return done("error", output=f"could not start the script: {exc}")
        pgid = proc.pid
        try:
            data, how = _collect(proc, time.monotonic() + timeout_s)
            _kill_group(pgid)  # at the timeout or the overflow the script; after a normal end its leftovers
            try:
                code = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:  # cannot happen after SIGKILL of the group; do not hang if it does
                code = None
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
        text = data.decode("utf-8", "replace")
        if how == "timeout":
            return done("timeout", None, text)
        if how == "overflow":
            return done("error", code, text + f"\n[output past {MAX_OUTPUT_BYTES} bytes: the script was stopped]")
        if code is None or code < 0 or (code > 128 and code != check.expect_exit) or (
            code in (126, 127) and code != check.expect_exit
        ):
            return done("error", code, text)  # killed by a signal, or the shell could not run a command
        return done("holds" if _matches(check, code, text) else "flipped", code, text)
    finally:
        if pgid is not None:
            _kill_group(pgid)
        # a child that started its own session left the group: it still carries the marker in its environment
        try:
            leftovers.reap(f"{LEFTOVER_RUN}/{check.id or 0}", name, paths.project.root, grace_s=1.0)
        except Exception:  # noqa: BLE001 - the result must not be lost
            log.warning("fact check %s: could not reap leftovers", check.id, exc_info=True)
        finally:
            proc_group.unmark_live(live_run, name)
        shutil.rmtree(copy, ignore_errors=True)


def run_check(
    engine: Engine, git: Any, paths: RuntimePaths, base: str, check_id: int, now: datetime, *, home: Any = None,
    wait: bool = True, timeout_override_s: float | None = None, hold: HoldFactory | None = None,
    execute: Callable[..., RawResult] = _execute,
) -> FactCheckRow:
    """Run one check, store the result and its history row, and raise the flip event. Blocking: call it in a thread.
    `wait=False` refuses with 409 when another check is running. `hold` takes the runtime's git lock around the fetch and
    the copy. `ChallengerOff` while the toggle is off."""
    if not challenges.enabled(home):
        raise challenges.ChallengerOff(challenges.TOGGLE)
    get(engine, check_id)
    if not _LOCK.acquire(blocking=wait):
        raise refusal(409, "another fact check is running", "try again when it finishes")
    try:
        row = get(engine, check_id)  # read under the lock: a merge that queues it from here on is not lost
        state = effective_approval(row)
        if state != "approved":
            raise refusal(409, f"the fact check {check_id} is {state} and does not run",
                          "the owner allows it on the card's page first" if state == "waiting" else "a denied check never runs")
        due_seen = row.due_at
        limit = timeout_override_s if timeout_override_s is not None else min(row.timeout_s, MAX_TIMEOUT_S)
        raw = execute(git, paths, base, row, limit, hold=hold)
    finally:
        _LOCK.release()
    return _record(engine, check_id, raw, now, due_seen)


def _record(engine: Engine, check_id: int, raw: RawResult, now: datetime, due_seen: str | None = None) -> FactCheckRow:
    with Session(engine) as s:
        row = s.get(FactCheckRow, check_id)
        if row is None:  # deleted while it ran
            raise refusal(404, f"the fact check {check_id} does not exist", "list the checks and use one of its ids")
        # the last run that said something about the claim: a `timeout` or `error` in between is not a verdict
        before = s.exec(
            select(FactCheckRunRow.result).where(FactCheckRunRow.fact_check_id == check_id)
            .where(col(FactCheckRunRow.result).in_(("holds", "flipped"))).order_by(col(FactCheckRunRow.id).desc()).limit(1)
        ).first()
        row.last_result, row.last_at, row.last_output = raw.result, _iso(now), raw.output
        if row.due_at == due_seen:  # a merge that marked it due while it ran keeps its mark
            row.due_at = None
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
    """A merge asked for it, it never ran, or its last run is a week old. Never while it waits or is denied."""
    if not is_approved(row):
        return False
    if row.due_at or not row.last_at:
        return True
    return now - datetime.fromisoformat(row.last_at) >= WEEK


def run_due(
    engine: Engine, git: Any, paths: RuntimePaths, base: str, now: datetime, *, home: Any = None,
    hold: HoldFactory | None = None, limit: int = MAX_PER_PASS, execute: Callable[..., RawResult] = _execute,
) -> list[int]:
    """The weekly pass and the merge trigger: run every check that is due, one at a time, at most `limit` per pass (the ones
    queued by a merge first, then the oldest; the rest wait for the next pass). Blocking: call it in a thread.
    Nothing happens while the toggle is off."""
    if not challenges.enabled(home):
        return []
    ran: list[int] = []
    due = [r for r in list_checks(engine) if is_due(r, now)]
    due.sort(key=lambda r: (not r.due_at, r.last_at or "", r.id or 0))
    for row in due[:limit]:
        try:
            run_check(engine, git, paths, base, row.id or 0, now, home=home, hold=hold, execute=execute)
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
            if is_approved(row) and any(_names(e, c) for e in files_of(row) for c in changed):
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
