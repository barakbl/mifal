"""Run an umbrella as one (docs/workflows.md, "Run as one"; docs/merge-stage.md, "Integration branches").

The umbrella inspector proposes it (`manager/inspector_apply.propose_run_as_one`), the owner approves, and the umbrella's
mode switches from `separate` to `integrated`. Its sub-tickets then run as always (Planner, Coder, reviewers) but their
PRs target `mifal/umbrella-N` and merge into it through that branch's own merge line (the line is per base branch).
When every sub-ticket is merged there, `advance` opens one PR to the base branch, runs the repo's integration checks,
starts the reviewers on the whole diff, and the normal merge line merges it. Then the sub-tickets close with the final
PR linked, and the umbrella closes with its summary (`umbrella._maybe_close`).

State is one JSON row in the `settings` table (`umbrella_mode:<n>`, like `umbrella_closed:<n>`), so a restart resumes from
the stored phase: `subs` -> `pr` -> `checks` <-> `fixing` -> `merging` -> `closing` -> `done`. An autonomous umbrella's
`checks` and `fixing` are the gate (`umbrella_gate`) and it ends in `your_turn`, where the owner decides (`umbrella_result`). Every step of `advance`
looks at the real state first (the branch, the PR, the runs), so repeating it is safe."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from ..db import IssueRow, SettingRow
from ..schemas import FeedbackRef, PrRef
from ..settings import load_settings
from . import port_blocks, proc_group, wall_scope
from .checks_runner import run_shell
from .ports import GitError, GitHubError
from .runindex import append_event, now_iso
from .states import is_active
from .status_comment import UMBRELLA_FINAL_MARKER

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

SEPARATE, INTEGRATED = "separate", "integrated"
PREFIX = "umbrella_mode:"
BRANCH_RE = re.compile(r"^mifal/umbrella-(\d+)$")
#: phases in which the umbrella's own ticket has a final PR (its runs work on the integration branch)
FINAL_PHASES = ("pr", "checks", "fixing", "your_turn", "merging", "stuck", "closing", "done")
#: checks of one final PR: the Coder gets this many fix rounds, then the umbrella waits for a person
MAX_FIX_ROUNDS = 3
CHECK_TIMEOUT_S = 1800
_TAIL = 6000


def branch_name(number: int) -> str:
    return f"mifal/umbrella-{number}"


def is_branch(name: str | None) -> bool:
    return bool(name and BRANCH_RE.match(name))


def _key(number: int) -> str:
    return f"{PREFIX}{number}"


# ------------------------------------------------------------------ the stored state


def state(engine: Any, number: int) -> dict[str, Any]:
    """The umbrella's stored state; `{"mode": "separate"}` when it never switched."""
    with Session(engine) as s:
        row = s.get(SettingRow, _key(number))
    if row is None:
        return {"mode": SEPARATE}
    try:
        data = json.loads(row.value_json)
    except ValueError:
        return {"mode": SEPARATE}
    return data if isinstance(data, dict) and data.get("mode") else {"mode": SEPARATE}


def save_state(engine: Any, number: int, data: dict[str, Any]) -> None:
    """Save the whole state. The stored `tickets` always stay (#1563): the state is saved from copies read before an `await`,
    and a number added meanwhile must not be lost."""
    with Session(engine) as s:
        row = s.get(SettingRow, _key(number))
        kept = _tickets_in(row.value_json) if row is not None else []
        if kept:
            data = {**data, "tickets": sorted({*kept, *_tickets_in(json.dumps(data))})}
        s.merge(SettingRow(key=_key(number), value_json=json.dumps(data)))
        s.commit()


def _tickets_in(raw: str) -> list[int]:
    try:
        got = json.loads(raw).get("tickets", [])
    except (ValueError, AttributeError):
        return []
    return [n for n in got if isinstance(n, int)] if isinstance(got, list) else []


def add_tickets(engine: Any, umbrella: int, numbers: list[int]) -> None:
    """Remember the tickets of an autonomous umbrella in its stored state (add-only, #1563). `parent_of` falls back to this
    list when a ticket's row has no parent (a sync that got an old list of sub-issues). No stored mode: nothing is written."""
    with Session(engine) as s:
        row = s.get(SettingRow, _key(umbrella))
        if row is None:
            return
        try:
            data = json.loads(row.value_json)
        except ValueError:
            return
        if not isinstance(data, dict) or not data.get("mode"):
            return
        have = _tickets_in(row.value_json)
        merged = sorted({*have, *(n for n in numbers if isinstance(n, int))})
        if merged == have:
            return
        data["tickets"] = merged
        row.value_json = json.dumps(data)
        s.add(row)
        s.commit()


def _listed_umbrella(engine: Any, ticket: int) -> int | None:
    """The newest open autonomous umbrella that lists `ticket` in its stored state, else None."""
    with Session(engine) as s:
        rows = s.exec(select(SettingRow).where(col(SettingRow.key).startswith(PREFIX))).all()
        found: list[int] = []
        for row in rows:
            try:
                data = json.loads(row.value_json)
            except ValueError:
                continue
            if not (isinstance(data, dict) and data.get("mode") == INTEGRATED and data.get("autonomous") is True
                    and ticket in _tickets_in(row.value_json)):
                continue
            n = int(row.key[len(PREFIX):])
            issue = s.get(IssueRow, n)
            if issue is not None and issue.state == "closed":
                continue
            found.append(n)
    return max(found) if found else None


def mode_of(engine: Any, number: int) -> str:
    return INTEGRATED if state(engine, number).get("mode") == INTEGRATED else SEPARATE


def phase_of(engine: Any, number: int) -> str | None:
    st = state(engine, number)
    return str(st.get("phase") or "subs") if st.get("mode") == INTEGRATED else None


def on_hold(engine: Any, number: int) -> bool:
    """The umbrella is open and moved out of Ready (Backlog): nothing new starts (#1571)."""
    if not number:
        return False
    with Session(engine) as s:
        row = s.get(IssueRow, number)
    return row is not None and row.state == "open" and not row.tracking


def integrated_umbrellas(engine: Any) -> list[int]:
    with Session(engine) as s:
        rows = s.exec(select(SettingRow).where(col(SettingRow.key).startswith(PREFIX))).all()
    out: list[int] = []
    for row in rows:
        try:
            if json.loads(row.value_json).get("mode") == INTEGRATED:
                out.append(int(row.key[len(PREFIX):]))
        except (ValueError, AttributeError):
            continue
    return sorted(out)


def is_autonomous(engine: Any, number: int) -> bool:
    """`number` is an autonomous umbrella (docs/autonomous-umbrella.md), or a ticket of one: "Run as one" with the flag."""
    for n in (number, parent_of(engine, number)):
        if n is not None:
            st = state(engine, n)
            if st.get("mode") == INTEGRATED and st.get("autonomous") is True:
                return True
    return False


def autonomous_umbrella(engine: Any, ticket: int) -> int | None:
    """The autonomous umbrella `ticket` is a work ticket of (the contract ticket included), else None. None for the
    umbrella itself: its own review and fix runs are the gate's side and skip nothing (#1526)."""
    parent = parent_of(engine, ticket)
    if parent is None:
        return None
    st = state(engine, parent)
    return parent if st.get("mode") == INTEGRATED and st.get("autonomous") is True else None


def test_list(engine: Any, umbrella: int) -> list[tuple[list[str], str]]:
    """The `tests` list of the umbrella's locked contract (`[{paths, run}]`, docs/autonomous-umbrella.md; #1527 stores the
    lock in the `umbrella_contract:<n>` row): which command a change to which files needs. Entries that are not a non-empty `paths` list of strings with a
    non-empty `run` are dropped; no lock or no list = `[]`."""
    from . import umbrella_contract  # late: umbrella_contract imports this module

    lock = umbrella_contract.read(engine, umbrella).get("lock")
    contract = lock.get("contract") if isinstance(lock, dict) else None
    raw = contract.get("tests") if isinstance(contract, dict) else None
    out: list[tuple[list[str], str]] = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        paths, run = entry.get("paths"), entry.get("run")
        if (isinstance(paths, list) and paths and all(isinstance(p, str) and p.strip() for p in paths)
                and isinstance(run, str) and run.strip()):
            out.append(([p.strip() for p in paths], run.strip()))
    return out


def parent_of(engine: Any, ticket: int) -> int | None:
    """The umbrella of a ticket: the row's parent; without one, the open autonomous umbrella that lists the ticket (#1563)."""
    with Session(engine) as s:
        row = s.get(IssueRow, ticket)
    if row is not None and row.parent is not None:
        return row.parent
    return _listed_umbrella(engine, ticket)


def umbrella_of_sub(engine: Any, ticket: int) -> int | None:
    """The integrated umbrella this sub-ticket belongs to, else None."""
    parent = parent_of(engine, ticket)
    return parent if parent is not None and mode_of(engine, parent) == INTEGRATED else None


def target_base(engine: Any, ticket: int) -> str | None:
    """The branch a sub-ticket's run starts from and its PR targets: its umbrella's integration branch, or None."""
    parent = umbrella_of_sub(engine, ticket)
    return branch_name(parent) if parent is not None else None


def final_branch(engine: Any, ticket: int) -> str | None:
    """The branch the umbrella's own ticket works on once it has a final PR (its review and feedback runs), else None."""
    st = state(engine, ticket)
    if st.get("mode") == INTEGRATED and (st.get("phase") or "subs") in FINAL_PHASES:
        return str(st.get("branch") or branch_name(ticket))
    return None


def holds_close(engine: Any, number: int) -> bool:
    """The umbrella must not close by itself yet: its final PR is on its way."""
    st = state(engine, number)
    return st.get("mode") == INTEGRATED and (st.get("phase") or "subs") in FINAL_PHASES and st.get("phase") != "done"


def sub_unblocked(engine: Any, index: Any, ticket: int, blocked_by: list[int]) -> bool:
    """A sub-ticket of an integrated umbrella is not held by a blocker whose PR merged into the branch, or that an autonomous
    umbrella set aside (it goes on as if the blocker were done, and is told what is missing). Not a lane that was set aside
    (#1584): what waits for it has no base, and stays on hold."""
    from . import lane_waits, never_ask  # late: they import this module

    parent = umbrella_of_sub(engine, ticket)
    if parent is None or not blocked_by:
        return False
    from . import lane_units  # late: it imports this module

    return all(
        merged_into_branch(index, n, branch_name(parent)) or lane_units.lane_settled(engine, index, parent, n)
        or (never_ask.is_set_aside(engine, n) and not lane_waits.applies(engine, n))
        for n in blocked_by  # #1582: a step counts as done when its lane is merged
    )


# ------------------------------------------------------------------ the branch


def merged_into_branch(index: Any, ticket: int, branch: str) -> bool:
    try:
        latest = index.latest_for_issue(ticket)
    except IndexError:
        return False
    return bool(latest is not None and latest.pr is not None and latest.pr.state == "merged" and latest.base_branch == branch)


async def _default_branch(rt: Runtime) -> str:
    base = load_settings(rt.project).base_branch
    if base:
        return base
    gh = rt.ports.github
    assert gh is not None
    return await asyncio.to_thread(gh.default_branch)


async def ensure_branch(rt: Runtime, number: int) -> str:
    """`mifal/umbrella-N` exists on origin, created from the base branch when missing. Safe to repeat."""
    git = rt.ports.git
    if git is None:
        raise GitError("This project is not a git repository")
    branch = branch_name(number)
    base = await _default_branch(rt)
    worktree = rt.paths.worktree(str(number))
    async with rt.git("creating the umbrella branch"):
        await asyncio.to_thread(git.fetch, base)
        if await asyncio.to_thread(git.remote_branch_exists, branch):
            await asyncio.to_thread(git.fetch, branch)
            return branch
        await asyncio.to_thread(git.ensure_worktree, worktree, branch, f"origin/{base}", False)
        await asyncio.to_thread(git.push, worktree, branch, False)
    return branch


async def _fast_forward(rt: Runtime, number: int, branch: str, worktree: Any) -> None:
    """Bring the umbrella worktree up to `origin/<branch>` (the sub-PRs merged into it). A fast-forward only: a dirty or
    diverged worktree is left as it is."""
    try:
        await asyncio.to_thread(rt.ports.git.fast_forward, worktree, branch)  # type: ignore[union-attr]
    except GitError:
        log.info("umbrella %s: could not fast-forward %s", number, branch)


async def refresh_worktree(rt: Runtime, number: int, branch: str) -> None:
    """Fetch the branch and fast-forward the umbrella worktree to it, so the checks see the merged sub-PRs and the fix."""
    git = rt.ports.git
    if git is None:
        return
    worktree = rt.paths.worktree(str(number))
    async with rt.git("updating the umbrella worktree"):
        await asyncio.to_thread(git.fetch, branch)
        await asyncio.to_thread(git.ensure_worktree, worktree, branch, f"origin/{branch}", False)
        await _fast_forward(rt, number, branch, worktree)


async def sync_with_main(rt: Runtime, number: int) -> str:
    """Merge the base branch into the integration branch when it moved (a merge, not a rebase: the sub-PRs build on the
    branch). Returns "", "merged", or the conflict text (the files); a conflict is left for the umbrella's Coder."""
    git = rt.ports.git
    if git is None:
        return ""
    branch = branch_name(number)
    base = await _default_branch(rt)
    worktree = rt.paths.worktree(str(number))
    async with rt.git("merging the base into the umbrella branch"):
        await asyncio.to_thread(git.fetch, base)
        await asyncio.to_thread(git.fetch, branch)
        await asyncio.to_thread(git.ensure_worktree, worktree, branch, f"origin/{branch}", False)
        await _fast_forward(rt, number, branch, worktree)  # the merged sub-PRs, also when main did not move
        if await asyncio.to_thread(git.is_ancestor, f"origin/{base}", f"origin/{branch}"):
            return ""
        conflicts = await asyncio.to_thread(git.merge_in, worktree, f"origin/{base}")
        if conflicts:  # leave the branch as it is: the final PR carries the conflict into the merge line, whose Coder resolves it
            await asyncio.to_thread(git.reset_hard, worktree, f"origin/{branch}")
            return ", ".join(conflicts)
        await asyncio.to_thread(git.push, worktree, branch, False)
    return "merged"


# ------------------------------------------------------------------ approval


async def switch(rt: Runtime, number: int, reason: str, *, extra: dict[str, Any] | None = None) -> str:
    """The owner approved "run as one": create the branch, switch the mode and move the sub-tickets that are open onto it.
    `extra` is saved in the same write (the autonomous umbrella's flag, docs/autonomous-umbrella.md)."""
    if mode_of(rt.engine, number) == INTEGRATED:
        return f"#{number} runs as one already"
    branch = await ensure_branch(rt, number)
    start_sha = ""
    if (extra or {}).get("autonomous") is True and rt.ports.git is not None:  # the gate tells what was red before the start
        try:
            start_sha = await asyncio.to_thread(rt.ports.git.rev_parse, f"origin/{branch}")
        except GitError as exc:
            log.info("umbrella %s: could not read the start commit: %s", number, exc)
    save_state(rt.engine, number, {
        "mode": INTEGRATED, "branch": branch, "approved_at": now_iso(), "reason": reason, "phase": "subs", "rounds": 0,
        **({"start_sha": start_sha} if start_sha else {}), **(extra or {}),
    })
    gh = rt.ports.github
    moved: list[int] = []
    for sub in sub_numbers(rt.engine, number):
        latest = rt.index.latest_for_issue(sub)
        if latest is None or latest.base_branch == branch:
            continue
        executor = next((e for (t, _s), e in rt._executors.items() if t == str(sub)), None)  # noqa: SLF001
        if executor is not None:  # a run in flight: its PR opens on the branch
            executor.record.base_branch = branch
            moved.append(sub)
        if gh is not None and latest.pr is not None and latest.pr.state in (None, "open"):
            try:
                await asyncio.to_thread(gh.update_pr_base, latest.pr.number, branch)
                moved.append(sub)
            except GitHubError as exc:
                log.warning("could not retarget PR #%s onto %s: %s", latest.pr.number, branch, exc)
    rt.bus.board()
    note = f"; {len(set(moved))} open sub-ticket(s) moved onto it" if moved else ""
    return f"#{number} runs as one on {branch}{note}"


def revert_possible(rt: Runtime, number: int) -> bool:
    """Undo is possible while no sub-PR merged into the branch."""
    branch = branch_name(number)
    return not any(merged_into_branch(rt.index, n, branch) for n in sub_numbers(rt.engine, number))


def retry_stuck(rt: Runtime, number: int) -> str:
    """The owner's way out of "stuck": reset the fix rounds and check again (a closed final PR is opened again)."""
    st = state(rt.engine, number)
    if st.get("mode") != INTEGRATED or st.get("phase") != "stuck":
        raise ValueError(f"#{number} is not stuck")
    st.pop("failure", None)
    _set_phase(rt, number, st, "pr", rounds=0)
    return f"#{number}: checking the integration branch again"


def switch_back(rt: Runtime, number: int) -> str:
    st = state(rt.engine, number)
    st["mode"] = SEPARATE
    save_state(rt.engine, number, st)
    rt.bus.board()
    return f"#{number} runs its sub-tickets separately again"


def sub_numbers(engine: Any, number: int) -> list[int]:
    with Session(engine) as s:
        rows = s.exec(select(IssueRow).where(IssueRow.parent == number)).all()
        found = {r.number for r in rows}
        for n in _tickets_in(json.dumps(state(engine, number))):  # #1563: a listed ticket whose row has no parent
            row = s.get(IssueRow, n)
            if row is not None and row.parent is None and n != number:
                found.add(n)
    return sorted(found)


# ------------------------------------------------------------------ the flow


def highest_risk(rt: Runtime, subs: list[int]) -> str:
    order = {"low": 0, "medium": 1, "high": 2}
    best = "low"
    for n in subs:
        latest = rt.index.latest_for_issue(n)
        risk = latest.risk.level if latest is not None and latest.risk is not None else None
        if risk is not None and order[risk] > order[best]:
            best = risk
    return best


async def named_files(rt: Runtime, number: int, failure: str) -> dict[int, list[str]]:
    """The sub-tickets whose files the failure text names: sub-ticket -> the files (the PR's, or what its branch changed)."""
    gh = rt.ports.github
    out: dict[int, list[str]] = {}
    for sub in sub_numbers(rt.engine, number):
        latest = rt.index.latest_for_issue(sub)
        if latest is None or latest.pr is None or gh is None:
            continue
        try:
            files = await asyncio.to_thread(gh.list_pr_files, latest.pr.number)
            git = rt.ports.git
            if not files and git is not None and latest.base_sha:  # the PR is merged: the branch still says what it changed
                files = await asyncio.to_thread(git.changed_between, rt.project.root, latest.base_sha, f"origin/mifal/issue-{sub}")
        except (GitHubError, GitError):
            continue
        named = [f for f in files if f in failure]
        if named:
            out[sub] = named
    return out


async def guess(rt: Runtime, number: int, failure: str) -> str:
    """The inspector's guess at the sub-ticket that caused a failure: the one whose files the failure text names."""
    lines: list[str] = []
    for sub, named in (await named_files(rt, number, failure)).items():
        latest = rt.index.latest_for_issue(sub)
        pr = latest.pr.number if latest is not None and latest.pr is not None else 0
        lines.append(f"#{sub} (PR #{pr}): {', '.join(named[:5])}")
    if not lines:
        return "No single sub-ticket stands out: the failure text names none of their files."
    return "Likely cause: " + "; ".join(lines)


def _event(rt: Runtime, number: int, message: str) -> None:
    run = rt.index.latest_for_issue(number)
    if run is not None:
        append_event(rt.paths, run.ticket, run.seq, "info", message)


async def advance_all(rt: Runtime) -> None:
    for number in integrated_umbrellas(rt.engine):
        try:
            await advance(rt, number)
        except Exception:  # noqa: BLE001 - bookkeeping on top of the sync: the next pass repeats it
            log.warning("integrated umbrella #%s: could not advance", number, exc_info=True)


_RUNNING: set[tuple[int, int]] = set()  # (id of the engine, umbrella): the passes in flight
_REFUSED: dict[tuple[int, int], str] = {}  # (id of the engine, umbrella) -> the wall refusal already told in its run events


_REPORTED: dict[tuple[int, int], str] = {}  # (id of the engine, umbrella) -> the `report` line already told in its run events


def _tell_report(rt: Runtime, key: tuple[int, int], number: int, line: str) -> None:
    """#1472: a `report` wall counted tries in this pass: one event per new text, not one per polled pass."""
    if _REPORTED.get(key) != line:
        _REPORTED[key] = line
        _event(rt, number, f"Umbrella checks: {line}")


async def advance(rt: Runtime, number: int) -> str:
    """One pass over the umbrella's phases; returns the phase it stopped in. Idempotent. A pass that starts while another
    one of the same umbrella is still running returns at once (the phase is saved only when a step ends)."""
    key = (id(rt.engine), number)
    if key in _RUNNING:
        return str(state(rt.engine, number).get("phase") or "")
    _RUNNING.add(key)
    try:
        # #1472: the repo's checks and tests of the umbrella run in the repo's wall
        async with wall_scope.around_runtime(rt, f"umbrella-{number}", on_report=lambda line: _tell_report(rt, key, number, line)):
            _REFUSED.pop(key, None)  # the wall starts again: a later refusal is news
            return await _advance(rt, number)
    except wall_scope.WallRefused as refused:  # `on` and the wall cannot start: nothing runs; the next pass tries again
        log.warning("integrated umbrella #%s: %s", number, refused)
        if _REFUSED.get(key) != str(refused):  # told once, not on each pass
            _REFUSED[key] = str(refused)
            _event(rt, number, str(refused))
        return str(state(rt.engine, number).get("phase") or "")
    finally:
        _RUNNING.discard(key)


async def _advance(rt: Runtime, number: int) -> str:
    gh = rt.ports.github
    st = state(rt.engine, number)
    if st.get("mode") != INTEGRATED or gh is None:
        return str(st.get("phase") or "")
    phase = str(st.get("phase") or "subs")
    branch = str(st.get("branch") or branch_name(number))
    if st.get("autonomous") is True:
        from . import umbrella_money  # late: it imports this module

        try:
            umbrella_money.pass_(rt, number)  # #1529: the estimates, the overruns and the notes
        except Exception:  # noqa: BLE001 - bookkeeping: the next pass repeats it
            log.warning("umbrella %s: the money pass failed", number, exc_info=True)
        from . import umbrella_tickets  # late: it imports this module

        try:
            await umbrella_tickets.close_steps(rt, number, branch)  # #1582: the given tickets of a merged lane close
        except Exception:  # noqa: BLE001 - bookkeeping: the next pass repeats it
            log.warning("umbrella %s: closing the steps of a lane failed", number, exc_info=True)
    if phase == "subs":
        phase = await _phase_subs(rt, number, st, branch)
    if phase == "pr":
        phase = await _phase_pr(rt, number, st, branch)
    if st.get("autonomous") is True:
        from . import umbrella_gate  # late: it imports this module

        if phase == "checks":
            phase = await umbrella_gate.check(rt, number, st, branch)  # #1532: the gate
        if phase == "fixing":
            phase = await umbrella_gate.fixing(rt, number, st)
        if phase == "your_turn":  # the owner's turn: nothing moves until Fix, Drop or Approve (a PR merged by hand ends it)
            final = await asyncio.to_thread(gh.get_pr, int(st["pr"])) if st.get("pr") else None
            if final is None or final.state != "merged":
                return phase
            phase = _set_phase(rt, number, st, "closing", merged_at=final.merged_at or now_iso())
    else:
        if phase == "checks":
            phase = await _phase_checks(rt, number, st, branch)
        if phase == "fixing":
            phase = await _phase_fixing(rt, number, st)
    if phase == "merging":
        phase = await _phase_merging(rt, number, st)
    if phase == "closing":
        phase = await _phase_closing(rt, number, st)
    return phase


def _set_phase(rt: Runtime, number: int, st: dict[str, Any], phase: str, **extra: Any) -> str:
    st.update(extra)
    st["phase"] = phase
    save_state(rt.engine, number, st)
    rt.bus.board()
    return phase


async def _open_subs(rt: Runtime, number: int) -> list[int]:
    gh = rt.ports.github
    assert gh is not None
    subs = await asyncio.to_thread(gh.list_sub_issues, number)
    held: set[int] = set()
    if state(rt.engine, number).get("autonomous") is True:
        from . import lane_units, umbrella_contract  # late: they import this module

        held = lane_units.held_steps(umbrella_contract.read(rt.engine, number))  # #1582: a step has no run, the umbrella does not wait for it
    return [s.number for s in subs if s.state == "open" and s.number not in held]


async def _phase_subs(rt: Runtime, number: int, st: dict[str, Any], branch: str) -> str:
    open_subs = await _open_subs(rt, number)
    busy = any(rt.merge_stage_active(n) for n in open_subs)
    if not busy:
        await ensure_branch(rt, number)
        conflict = await sync_with_main(rt, number)
        if conflict and conflict != "merged":
            if st.get("main_conflict") != conflict:
                st["main_conflict"] = conflict
                save_state(rt.engine, number, st)
                _event(rt, number, f"Merging {await _default_branch(rt)} into {branch} conflicts in {conflict}: the Coder resolves "
                                   "it when the final PR goes through the merge line")
        elif st.pop("main_conflict", None):
            save_state(rt.engine, number, st)
    if st.get("autonomous") is True:
        from . import umbrella_contract  # late: it imports this module

        try:
            await umbrella_contract.on_pass(rt, number, branch)  # #1527: the lock, accepted changes, the start comparison
        except Exception:  # noqa: BLE001 - the contract must not stop the flow of the umbrella
            log.warning("umbrella %s: the contract pass failed", number, exc_info=True)
        open_subs = await _open_subs(rt, number)  # the pass may have opened tickets
    if st.get("autonomous") is True and _contract_pending(rt, number, st, branch):
        return "subs"  # #1529: the tickets the contract lists are not all open yet: no final PR in between
    from . import never_ask  # late: it imports this module

    from . import lane_waits  # late: it imports this module

    cut_off = lane_waits.stranded(rt.engine, rt.index, number) if st.get("autonomous") is True else {}  # #1584: no base: never built
    if open_subs and all(merged_into_branch(rt.index, n, branch) or never_ask.is_set_aside(rt.engine, n) or n in cut_off for n in open_subs):
        return _set_phase(rt, number, st, "pr")
    if open_subs and st.get("autonomous") is True:
        from . import umbrella_money  # late: it imports this module

        if umbrella_money.stalled(rt, number, branch):  # #1532: what is left waits only for the money: the gate checks what there is
            return _set_phase(rt, number, st, "pr")
    if not open_subs and is_autonomous(rt.engine, number) and sub_numbers(rt.engine, number):
        return _set_phase(rt, number, st, "pr")  # every ticket was closed ("nothing to do"): the final phase looks at what merged
    return "subs"


def _contract_pending(rt: Runtime, number: int, st: dict[str, Any], branch: str) -> bool:
    """The contract ticket is in the shared branch but the missing tickets of its contract are not all opened (#1529)."""
    from . import umbrella_contract  # late: it imports this module

    ticket = st.get("contract_ticket")
    if not isinstance(ticket, int) or not merged_into_branch(rt.index, ticket, branch):
        return False
    return not umbrella_contract.read(rt.engine, number).get("opened_done")


def _pr_body(rt: Runtime, number: int, branch: str, subs: list[int], goal: str) -> str:
    lines = [f"Part of #{number}", *(f"Closes #{n}" for n in subs), "", goal.strip(), "", "## Sub-tickets", ""]
    for n in subs:
        latest = rt.index.latest_for_issue(n)
        pr = f"PR #{latest.pr.number}" if latest is not None and latest.pr is not None else "no PR"
        lines.append(f"- #{n}: {pr} (merged into `{branch}`)")
    from . import never_ask  # late: it imports this module

    if aside := never_ask.set_aside_lines(rt.engine, number):
        lines += ["", "## Set aside", "", "These tickets failed twice and are not in this PR:", *aside]
    from . import lane_waits  # late: it imports this module

    if cut := lane_waits.not_built(rt.engine, rt.index, number):
        lines += ["", "## Not built", "", "These tickets wait for a lane that was set aside, so they were not built:",
                  *(f"- #{n}: waits for lane #{lane}" for n, lane in cut)]
    return "\n".join(lines) + "\n"


async def _phase_pr(rt: Runtime, number: int, st: dict[str, Any], branch: str) -> str:
    gh = rt.ports.github
    assert gh is not None
    subs = [n for n in sub_numbers(rt.engine, number) if merged_into_branch(rt.index, n, branch)]
    if not subs and is_autonomous(rt.engine, number):  # every ticket was set aside: the branch has no commits, GitHub refuses the PR
        from . import umbrella_money  # late: it imports this module

        if umbrella_money.level(rt.engine, number).name == "all":  # #1532: the limit, not a failure: the owner decides
            from . import umbrella_gate

            return umbrella_gate.end(rt, number, st, "limit", [], "")
        _event(rt, number, "No ticket was merged into the shared branch: waiting for a person")
        return _set_phase(rt, number, st, "stuck", failure="Every ticket of the umbrella was set aside, or waited for a lane that was: nothing was merged into the shared branch.")
    base = await _default_branch(rt)
    detail = await asyncio.to_thread(gh.get_issue, number)
    pr = await asyncio.to_thread(gh.find_pr, branch)
    if pr is None or pr.state != "open":
        pr = await asyncio.to_thread(
            gh.create_pr, branch, base, f"{detail.title} (#{number})", _pr_body(rt, number, branch, subs, detail.body or ""))
    _event(rt, number, f"Opened the final PR #{pr.number} from {branch}")
    return _set_phase(rt, number, st, "checks", pr=pr.number, pr_url=pr.url, risk=highest_risk(rt, subs), rounds=st.get("rounds", 0))


def check_commands(rt: Runtime) -> list[str]:
    return list(load_settings(rt.project).integration_checks)


async def run_checks(rt: Runtime, number: int) -> str | None:
    """The integration checks (the repo's web e2e, phone audit, design flows: `settings.integration_checks`) in the
    umbrella worktree. None = all passed; else the failure text."""
    from .check_slots import check_env
    from .executor import load_allowed_env

    worktree = rt.paths.worktree(str(number))
    env = check_env(dict(load_allowed_env(rt.project)), check_slots=1)
    async with proc_group.work(f"integration/{number}", 0, "integration-checks", rt.project.root, rt.project.home), \
            port_blocks.held(rt.project.home, f"integration #{number} checks") as ports:  # #1348: the e2e starts apps
        env = {**env, **ports.env}
        for command in check_commands(rt):
            result = await run_shell(command, cwd=worktree, env=env, timeout_s=CHECK_TIMEOUT_S)
            if result.exit_code != 0:
                return f"`{command}` failed ({result.error or f'exit {result.exit_code}'}):\n{result.output[-_TAIL:]}"
    return None


async def _phase_checks(rt: Runtime, number: int, st: dict[str, Any], branch: str) -> str:
    failure = None
    if check_commands(rt):
        await refresh_worktree(rt, number, branch)
        failure = await run_checks(rt, number)
    if failure is None:
        return await _start_reviews(rt, number, st, branch)
    return await _send_to_coder(rt, number, st, failure)


async def _start_reviews(rt: Runtime, number: int, st: dict[str, Any], branch: str) -> str:
    """The reviewers on the whole diff: a `review` run on the umbrella ticket, on the integration branch."""
    gh = rt.ports.github
    assert gh is not None
    workflow = _workflow_of(rt, number)
    if workflow is None:
        return _set_phase(rt, number, st, "merging")  # nothing can review: the merge line still gates the PR
    pr = await asyncio.to_thread(gh.get_pr, int(st["pr"]))
    detail = await asyncio.to_thread(gh.get_issue, number)
    latest = rt.index.latest_for_issue(number)
    async with rt.issue_guard(number):
        if not (latest is not None and latest.kind == "review" and latest.pr is not None and latest.pr.number == pr.number):
            record = rt.create_run("review", str(number), detail, workflow_id=workflow)
            record.pr = PrRef(number=pr.number, url=pr.url, state="open")
            record.branch, record.base_branch = branch, pr.base
            record.worktree = rt.paths.worktree(str(number)).relative_to(rt.project.root).as_posix()
            record.risk = _risk_of(st)
            from .runindex import save_record

            save_record(rt.paths, record)
            rt.index.upsert(record)
            rt.bus.run(record.ticket, record.seq)
    return _set_phase(rt, number, st, "merging")


def _risk_of(st: dict[str, Any]) -> Any:
    from ..schemas import Risk

    return Risk(level=st.get("risk") or "low", note="the highest risk of the sub-tickets")


def _workflow_of(rt: Runtime, number: int) -> str | None:
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
    if row is not None and row.workflow_id:
        return row.workflow_id
    for n in [number, *sub_numbers(rt.engine, number)]:  # an unclaimed umbrella: the workflow its sub-tickets ran in
        latest = rt.index.latest_for_issue(n)
        if latest is not None and latest.workflow_id:
            return latest.workflow_id
    return None


async def _send_to_coder(rt: Runtime, number: int, st: dict[str, Any], failure: str) -> str:
    """The umbrella run's own Coder fixes it on the integration branch: a `feedback` run with the failure text and the
    inspector's guess. Over the round limit the umbrella stops and waits for a person."""
    rounds = int(st.get("rounds") or 0)
    if rounds >= MAX_FIX_ROUNDS:
        _event(rt, number, f"The integration branch is still red after {rounds} fix rounds: waiting for a person")
        return _set_phase(rt, number, st, "stuck", failure=failure[-_TAIL:])
    workflow = _workflow_of(rt, number)
    gh = rt.ports.github
    if workflow is None or gh is None:
        return _set_phase(rt, number, st, "stuck", failure=failure[-_TAIL:])
    text = f"{failure}\n\n{await guess(rt, number, failure)}"
    pr_number = int(st.get("pr") or 0)
    feedback = FeedbackRef(
        kind="checks", pr_number=pr_number, review_id=0, reviewer="mifal umbrella", submitted_at=now_iso(), ci_text=text,
    )
    detail = await asyncio.to_thread(gh.get_issue, number)
    async with rt.issue_guard(number):
        rt.create_run("feedback", str(number), detail, workflow_id=workflow, feedback=feedback)
    return _set_phase(rt, number, st, "fixing", rounds=rounds + 1, failure=failure[-_TAIL:])


async def _phase_fixing(rt: Runtime, number: int, st: dict[str, Any]) -> str:
    """The Coder's fix run ended: check again (a failed run waits for a person)."""
    latest = rt.index.latest_for_issue(number)
    if latest is None or is_active(latest.status):
        return "fixing"
    if latest.status == "succeeded":
        return _set_phase(rt, number, st, "checks")
    return _set_phase(rt, number, st, "stuck")


async def _phase_merging(rt: Runtime, number: int, st: dict[str, Any]) -> str:
    gh = rt.ports.github
    assert gh is not None
    pr = await asyncio.to_thread(gh.get_pr, int(st["pr"]))
    if pr.state == "merged":
        return _set_phase(rt, number, st, "closing", merged_at=pr.merged_at or now_iso())
    if st.get("autonomous") is True:
        from . import umbrella_result  # late: it imports this module

        back = await umbrella_result.on_merging(rt, number, st, pr)  # #1532: the owner approved: the mark, once the head is the approved one
        if back:
            return back
    if pr.state == "closed":  # closed without merging: nothing else will move it
        _event(rt, number, f"The final PR #{pr.number} was closed without merging: waiting for a person")
        return _set_phase(rt, number, st, "stuck", failure=f"The final PR #{pr.number} was closed without merging.")
    await _note_final_ci(rt, number, st, pr)
    return "merging"


async def _note_final_ci(rt: Runtime, number: int, st: dict[str, Any], pr: Any) -> None:
    """Keep the final PR's CI progress in the stored state, for the umbrella card (`ci_done`, `ci_total`, `ci_state`:
    `pending`, `failed`, `green` or `draft`). A read that fails keeps what was stored."""
    from .ci_node import counted_checks

    gh = rt.ports.github
    assert gh is not None
    try:
        checks = await asyncio.to_thread(gh.list_checks, pr.head_sha) if pr.head_sha else []
    except (GitHubError, OSError) as exc:
        log.info("umbrella #%s: could not read the CI checks of PR #%s: %s", number, pr.number, exc)
        return
    sel = counted_checks(checks, [])
    done = sum(1 for c in sel if c.state != "pending")
    if any(c.state == "failure" for c in sel):
        ci_state = "failed"
    elif getattr(pr, "draft", False):
        ci_state = "draft"
    elif sel and done == len(sel):
        ci_state = "green"
    else:
        ci_state = "pending"
    note = {"ci_done": done, "ci_total": len(sel), "ci_state": ci_state}
    if any(st.get(k) != v for k, v in note.items()):
        save_state(rt.engine, number, {**state(rt.engine, number), **note})


async def _phase_closing(rt: Runtime, number: int, st: dict[str, Any]) -> str:
    """Every sub-ticket gets one comment with the final PR and its own sub-PR, then closes. The umbrella closes in the
    next sync pass with the summary (`umbrella._maybe_close`)."""
    gh = rt.ports.github
    assert gh is not None
    final = await asyncio.to_thread(gh.get_pr, int(st["pr"]))
    from . import never_ask  # late: it imports this module

    for sub in sub_numbers(rt.engine, number):
        if never_ask.is_set_aside(rt.engine, sub):  # not in the final PR: no comment, it stays open for the gate
            continue
        if is_autonomous(rt.engine, number) and not merged_into_branch(rt.index, sub, str(st.get("branch") or branch_name(number))):
            with Session(rt.engine) as s:  # #1532: a ticket that never merged (held by the limit, or still open) is not "merged to the base"
                row = s.get(IssueRow, sub)
            if row is not None and row.state != "closed":
                continue
        detail = await asyncio.to_thread(gh.get_issue, sub)
        latest = rt.index.latest_for_issue(sub)
        own = f" Its own PR #{latest.pr.number} ({latest.pr.url}) merged into `{st.get('branch')}`." if latest and latest.pr else ""
        if not any(UMBRELLA_FINAL_MARKER in c.body for c in detail.comments):
            body = f"{UMBRELLA_FINAL_MARKER}\nMerged to the base branch with #{final.number} ({final.url}).{own}"
            await asyncio.to_thread(gh.create_comment, sub, body)
        if detail.state == "open":
            await asyncio.to_thread(gh.close_issue, sub, None, "completed")
            with Session(rt.engine) as s:
                sub_row = s.get(IssueRow, sub)
                if sub_row is not None:
                    sub_row.state = "closed"
                    s.add(sub_row)
                s.commit()
    rt.bus.board()
    return _set_phase(rt, number, st, "done", final_pr=final.number, final_url=final.url)
