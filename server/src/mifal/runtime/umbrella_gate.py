"""The gate of an autonomous umbrella (docs/autonomous-umbrella.md, "The gate", #1532).

In an autonomous umbrella the last stage of "Run as one" is a loop, built from what "Run as one" has: the phases `checks` and
`fixing` of `integration.py` call `check` and `fixing` here, and the loop ends in the phase `your_turn`.

1. `check`: merge the base branch in, then run what is to be checked on the head of the shared branch: the repo's test command,
   `integration_checks`, the steps the workflow kept for the gate, every promise of the contract, the reviewers and the CI of the
   final PR. A check that cannot run is `not_checked`: it never counts as green. Tests that were already red at the start are
   listed (`base_red`) and do not count.
2. `decide`: nothing open = `green`; the limit = `limit`; 6 rounds = `rounds`; 2 rounds in a row that did not beat the fewest
   open problems = `no_progress`. Otherwise at most 5 fix tickets (grouped by likely cause) are planned, saved, opened, and the
   umbrella goes to `fixing` until they are in the shared branch (or set aside); then `check` again. In the first round the
   set-aside tickets are tried once more.

State is one settings row (`umbrella_gate:<n>`), apart from `umbrella_mode:<n>` (which `integration` saves whole). The plan of
the fix tickets is saved before the first one is opened and each number is saved the moment the issue exists, so a restart
opens nothing twice. No new engine, table or kind of run."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Any, Callable

from sqlmodel import Session

from ..db import SettingRow
from ..profile import load_profile
from ..schemas import FeedbackRef, PrRef
from . import integration, lane_waits, never_ask, port_blocks, umbrella_contract, umbrella_money
from .checks_runner import run_shell
from .ports import GitError, GitHubError
from .runindex import now_iso
from .states import is_active

log = logging.getLogger("mifal.runtime")

KEY = "umbrella_gate:"
MAX_ROUNDS = 6
MAX_FLAT = 2  # rounds in a row that did not beat the fewest open problems
MAX_TICKETS = 5
CI_WAIT_MIN = 60
COMMAND_TIMEOUT_S = 1800
_TAIL = 3000
REASONS = ("green", "no_progress", "rounds", "limit")
#: the check kinds whose command is the repo's own (the profile)
_PROFILE_KINDS = ("test", "lint", "typecheck", "build")
_FAILED = re.compile(r"^(?:FAILED|ERROR)\s+(\S+?)(?:\s+-\s.*)?$", re.M)


# ------------------------------------------------------------------ the stored row


def read(engine: Any, umbrella: int) -> dict[str, Any]:
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
    try:
        data = json.loads(row.value_json) if row is not None else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def update(engine: Any, umbrella: int, fn: Callable[[dict[str, Any]], Any]) -> Any:
    """Read, change and save in one go. `fn` is synchronous."""
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
        try:
            data = json.loads(row.value_json) if row is not None else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        out = fn(data)
        s.merge(SettingRow(key=f"{KEY}{umbrella}", value_json=json.dumps(data)))
        s.commit()
    return out


def _problem(key: str, kind: str, title: str, detail: str = "", state: str = "not_met", **extra: Any) -> dict[str, Any]:
    return {"key": key, "kind": kind, "title": title[:200], "detail": detail[-_TAIL:], "state": state, **extra}


# ------------------------------------------------------------------ one round: what is red


def failed_ids(output: str) -> set[str]:
    """The test ids a pytest-style report names as failed or errored (`FAILED path::name - why`)."""
    return {m.group(1) for m in _FAILED.finditer(output)}


def _could_not_run(res: Any) -> str:
    if res.timed_out:
        return f"It ran out of time ({COMMAND_TIMEOUT_S // 60} minutes): {res.output[-_TAIL:]}"
    return f"{res.error or 'it could not run'} (exit {res.exit_code}): {res.output[-_TAIL:]}"


async def _run_twice(command: str, root: Any, env: dict[str, str]) -> tuple[str, set[str], str]:
    """Run `command`; a red one is run once more and only ids red twice count. Returns (`ok` | `red` | `unknown`, the ids, the
    tail of the output). `unknown` = the command could not run (a timeout, not found): never a pass."""
    first = await run_shell(command, cwd=root, env=env, timeout_s=COMMAND_TIMEOUT_S)
    if first.exit_code == 0:
        return "ok", set(), ""
    if first.exit_code is None or first.timed_out or first.exit_code in (126, 127):
        return "unknown", set(), _could_not_run(first)
    second = await run_shell(command, cwd=root, env=env, timeout_s=COMMAND_TIMEOUT_S)
    if second.exit_code is None or second.timed_out or second.exit_code in (126, 127):  # #1571: red once, then out of time: not a bug
        return "unknown", set(), _could_not_run(second)
    if second.exit_code == 0:
        return "ok", set(), ""  # red once, green once: flaky, not a problem of this round
    a, b = failed_ids(first.output), failed_ids(second.output)
    ids = a & b if a and b else b
    if a and b and not ids:
        return "ok", set(), ""  # different tests each time
    return "red", ids, second.output[-_TAIL:]


def _kept_nodes(rt: Any, number: int) -> tuple[list[Any], str | None]:
    """The steps of the umbrella's workflow that the work tickets skipped and the gate has to cover, and why they are not known
    (None = they are). No workflow at all keeps nothing; one that cannot be read means the kept steps did not run."""
    from . import autonomous_steps

    workflow = integration._workflow_of(rt, number)  # noqa: SLF001
    if workflow is None:
        return [], None
    try:
        _meta, version = rt.load_active(workflow)
        return autonomous_steps.kept_for_gate(rt.project, version.graph), None
    except Exception as exc:  # noqa: BLE001 - the steps kept for the gate did not run: that is a check that could not run
        log.info("umbrella %s: could not read the workflow %s", number, workflow, exc_info=True)
        return [], f"the workflow {workflow} could not be read ({exc})"


def _covers(tid: str, check: tuple[str, str | None]) -> bool:
    """True when the red test id `tid` (`path::name[param]`, the path as pytest prints it) is the own check of a promise: the same
    function (or, when the promise names none, the same file). The path may be shorter than the promise's (a `cd` directory), and is
    compared by whole segments."""
    path, _, name = tid.partition("::")
    c_path, c_name = check
    if not path or not PurePosixPath(c_path).parts[-len(PurePosixPath(path).parts):] == PurePosixPath(path).parts:
        return False
    if c_name is None:
        return True
    return name == c_name or name.startswith((f"{c_name}[", f"{c_name}::"))


def _is_promise_test(tid: str, checks: list[tuple[str, str | None]]) -> bool:
    return any(_covers(tid, c) for c in checks)


async def _measure(rt: Any, number: int, branch: str, head: str, row: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Every command and promise on `head`, in a detached worktree. Returns (the problems, the ids red at the start too)."""
    from ..explorer import run_install
    from ..schemas import CheckNode
    from .check_slots import check_env
    from .executor import load_allowed_env

    git = rt.ports.git
    root = rt.paths.root / "gate" / str(number)
    async with rt.git("preparing the gate worktree"):
        await asyncio.to_thread(git.ensure_detached_worktree, root, head)
    problems: list[dict[str, Any]] = []
    base_red: list[str] = []
    try:
        prof = load_profile(rt.project)
        commands: dict[str, str] = {}  # command -> why it is run
        test_cmd = prof.commands.get("test") if prof is not None else None
        if test_cmd is not None and test_cmd.command.strip():
            commands[test_cmd.command.strip()] = "the repo's tests"
        else:
            problems.append(_problem("test:none", "not_checked", "No test command is known, so the repo's tests did not run", state="not_checked"))
        for c in integration.check_commands(rt):
            commands.setdefault(c, "an integration check")
        graph_nodes, unreadable = _kept_nodes(rt, number)
        if unreadable:
            problems.append(_problem("step:workflow", "not_checked", f"The steps kept for the gate did not run: {unreadable}", state="not_checked"))
        api_check = False
        custom: list[Any] = []
        for node in graph_nodes:
            if not isinstance(node, CheckNode):
                continue
            kind = node.check_kind
            if kind in _PROFILE_KINDS:
                cmd = prof.commands.get(kind) if prof is not None else None  # type: ignore[arg-type]
                if cmd is not None and cmd.command.strip():
                    commands.setdefault(cmd.command.strip(), f"the {kind} step kept for the gate")
                else:
                    problems.append(_problem(f"step:{kind}", "not_checked", f"The {kind} step is kept for the gate but no {kind} command is known", state="not_checked"))
            elif kind == "contract":
                api_check = True
            elif kind is None and node.check_id is not None:
                custom.append(node)
            else:  # `ci` is read at the final PR; `net` and `net_first` need the work ticket's own run: say so, never skip them silently
                if kind != "ci":
                    problems.append(_problem(f"step:{kind or node.name}", "not_checked", f"The {kind or node.name} step is kept for the gate; mifal cannot run it there", state="not_checked"))
        env = check_env(dict(load_allowed_env(rt.project)), check_slots=1)
        if prof is not None and prof.install is not None and prof.install.command.strip():
            code, output, error = await run_install(prof.install.command.strip(), root, env, COMMAND_TIMEOUT_S)
            if code != 0 or error:
                problems.append(_problem("install", "not_checked", "The install command failed, so nothing was run", f"{error or output[-300:]}", state="not_checked"))
                commands = {}
        base_cache: dict[str, Any] = dict(row.get("base") or {})
        covered = _promise_checks(rt, number)
        async with port_blocks.held(rt.project.home, f"gate #{number} checks") as ports:
            env = {**env, **ports.env}
            for command in commands:
                state, ids, tail = await _run_twice(command, root, env)
                if state == "ok":
                    continue
                if state == "unknown":
                    problems.append(_problem(f"cmd:{command}", "not_checked", f"`{command[:80]}` could not run", tail, state="not_checked"))
                    continue
                base = await _on_base(rt, number, command, base_cache, env)
                if ids:
                    new = {i for i in ids if i not in base["ids"]} if base["known"] else set(ids)
                    base_red += sorted(ids - new)
                    before = len(problems)
                    for tid in sorted(new):
                        if _is_promise_test(tid, covered):
                            continue  # a promise's own test: the promise is the problem
                        problems.append(_problem(f"test:{tid}", "test", f"Red test: {tid}", _excerpt(tail, tid), files=[tid.split("::")[0]]))
                    if len(problems) == before and _chained(command):
                        # nothing new is red, so the command counts as passed: but a chained command stopped at the red part
                        problems.append(_problem(f"rest:{command}", "not_checked", f"The rest of `{command[:80]}` did not run: its first part is red", tail, state="not_checked"))
                elif base["known"] and not base["ok"]:
                    problems.append(_problem(f"cmd:{command}", "not_checked", f"`{command[:80]}` is red, and was red at the start too", tail, state="not_checked"))
                else:
                    problems.append(_problem(f"cmd:{command}", "command", f"`{command[:80]}` failed", tail))
            for node in custom:
                if (found := await _custom_check(rt, number, node, root, env)) is not None:
                    problems.append(found)
        if base_cache != row.get("base"):
            update(rt.engine, number, lambda d: d.__setitem__("base", base_cache))
        problems += await _promises(rt, number, root, head, base_red)
        if api_check:
            problems += await _api_check(rt, number, root)
    finally:
        try:
            async with rt.git("removing the gate worktree"):
                await asyncio.to_thread(git.remove_worktree, root)
        except Exception:  # noqa: BLE001
            log.warning("could not remove %s", root, exc_info=True)
    return problems, base_red


async def _build(rt: Any, number: int, branch: str) -> list[dict[str, Any]]:
    """#1585: built files are made once. When the contract lists `built`, the repo's build runs on the shared branch (in its
    own detached worktree) and the files that match are committed and pushed to it, before the checks. No `built`: nothing.
    No build command: a log row, and the round goes on. A failed build is a problem with a fix ticket; an install that
    failed, a timeout or a refused push is `not_checked`. Returns the problems."""
    from .. import autonomous
    from ..explorer import run_install
    from .check_slots import check_env
    from .executor import load_allowed_env

    contract = umbrella_contract.read(rt.engine, number).get("lock", {}).get("contract") or {}
    built = [str(p) for p in contract.get("built", []) if isinstance(p, str)]
    if not built:
        return []
    prof = load_profile(rt.project)
    cmd = prof.commands.get("build") if prof is not None else None
    if cmd is None or not cmd.command.strip():
        try:
            autonomous.log_event(rt, number, "gate", "No build command is known, so the built files were not rebuilt in this round")
        except LookupError:
            pass
        return []
    git = rt.ports.git
    root = rt.paths.root / "gate" / f"{number}-build"
    problems: list[dict[str, Any]] = []
    pushed = False
    async with rt.git("preparing the build worktree"):
        await asyncio.to_thread(git.ensure_detached_worktree, root, f"origin/{branch}")
    try:
        env = check_env(dict(load_allowed_env(rt.project)), check_slots=1)
        ok = True
        if prof is not None and prof.install is not None and prof.install.command.strip():
            code, output, error = await run_install(prof.install.command.strip(), root, env, COMMAND_TIMEOUT_S)
            if code != 0 or error:
                problems.append(_problem("build:install", "not_checked", "The install command failed, so the built files were not rebuilt",
                                         f"{error or output[-300:]}", state="not_checked"))
                ok = False
        if ok:
            async with port_blocks.held(rt.project.home, f"gate #{number} build") as ports:
                res = await run_shell(cmd.command.strip(), cwd=root, env={**env, **ports.env}, timeout_s=COMMAND_TIMEOUT_S)
            if res.exit_code is None or res.timed_out or res.exit_code in (126, 127):
                problems.append(_problem("build:run", "not_checked", f"`{cmd.command.strip()[:80]}` could not run", _could_not_run(res), state="not_checked"))
            elif res.exit_code != 0:
                problems.append(_problem("build:failed", "command", f"The build `{cmd.command.strip()[:80]}` failed on the shared branch", res.output[-_TAIL:]))
            else:
                try:
                    async with rt.git("committing the built files"):
                        sha = await asyncio.to_thread(git.commit_paths, root, built, "Built files (final check of the autonomous umbrella)")
                        if sha:
                            await asyncio.to_thread(git.push_head, root, branch)
                            pushed = True
                except GitError as exc:
                    problems.append(_problem("build:push", "not_checked", "The built files could not be committed to the shared branch", str(exc), state="not_checked"))
    finally:
        try:
            async with rt.git("removing the build worktree"):
                await asyncio.to_thread(git.remove_worktree, root)
        except Exception:  # noqa: BLE001
            log.warning("could not remove %s", root, exc_info=True)
    if pushed:
        await integration.refresh_worktree(rt, number, branch)
        try:
            autonomous.log_event(rt, number, "gate", "The built files were committed once on the shared branch")
        except LookupError:
            pass
    return problems


_SETUP_WORDS = frozenset({"cd", "export", "source", "."})


def _chained(command: str) -> bool:
    """True when more than one real command is chained with `&&` (a `cd x &&` or `source env &&` setup part does not count)."""
    real = 0
    for part in command.split("&&"):
        words = part.strip().strip("()").strip().split(None, 1)
        if words and words[0] not in _SETUP_WORDS:
            real += 1
    return real > 1


def _excerpt(output: str, test_id: str) -> str:
    name = test_id.split("::")[-1]
    at = output.find(name)
    return output[max(0, at - 200): at + 1500] if at >= 0 else output[-1500:]


def _promise_checks(rt: Any, number: int) -> list[tuple[str, str | None]]:
    """(file, function or None) of every promise that is checked by a test."""
    contract = umbrella_contract.contract_of(umbrella_contract.read(rt.engine, number))
    return [umbrella_contract.split_check(p.check) for p in contract.promises if not p.check.startswith("person:")] if contract is not None else []


async def _custom_check(rt: Any, number: int, node: Any, root: Any, env: dict[str, str]) -> dict[str, Any] | None:
    """A check script the workflow kept for the gate (a pinned `check_id`), run in the gate worktree. None = it passed."""
    from ..db import Check
    from ..settings import load_settings
    from .check_slots import slots_dir
    from .ports import CheckRequest

    key = f"step:check{node.check_id}"
    with Session(rt.engine) as s:
        row = s.get(Check, node.check_id)
    script = rt.project.checks_dir / row.path if row is not None and not row.missing else None
    if script is None or not script.is_file():
        return _problem(key, "not_checked", f"The check {node.name} is kept for the gate, but its script is missing", state="not_checked")
    step_dir = rt.paths.root / "gate" / "logs" / str(number) / f"check{node.check_id}"
    step_dir.mkdir(parents=True, exist_ok=True)
    request = CheckRequest(
        script=script.resolve(), cwd=root, step_dir=step_dir, timeout_s=COMMAND_TIMEOUT_S, env=dict(env),
        slots_dir=slots_dir(rt.project.home), max_parallel=load_settings(rt.project).max_concurrent_checks, use_slot=True,
    )
    result = await rt.ports.checks.run(request)
    if result.timed_out:  # #1571: out of time is not "the code is wrong": no fix ticket, the time in the text
        return _problem(key, "not_checked", f"The check {node.name} ran out of time ({request.timeout_s // 60} minutes)", result.error or "", state="not_checked")
    if result.exit_code is None and result.error:  # it did not run to its end (a timeout, a crash): never a pass
        return _problem(key, "not_checked", f"The check {node.name} could not run", result.error, state="not_checked")
    if result.status == "pass":
        return None
    return _problem(key, "check", f"The check {node.name} failed", f"{result.summary}\n{result.error or ''}".strip())


async def _on_base(rt: Any, number: int, command: str, cache: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
    """What `command` did at the start of the umbrella (`start_sha`), kept in the row: {known, ok, ids}. Not known when the
    start commit is not stored or the command did not run there."""
    if command in cache:
        return cache[command]
    out: dict[str, Any] = {"known": False, "ok": True, "ids": []}
    sha = integration.state(rt.engine, number).get("start_sha")
    git = rt.ports.git
    if isinstance(sha, str) and sha:
        root = rt.paths.root / "gate" / f"{number}-base"
        try:
            async with rt.git("preparing the gate worktree at the start"):
                await asyncio.to_thread(git.ensure_detached_worktree, root, sha)
            from ..explorer import run_install

            prof = load_profile(rt.project)
            if prof is not None and prof.install is not None and prof.install.command.strip():
                await run_install(prof.install.command.strip(), root, env, COMMAND_TIMEOUT_S)
            res = await run_shell(command, cwd=root, env=env, timeout_s=COMMAND_TIMEOUT_S)
            if res.exit_code is not None and not res.timed_out and res.exit_code not in (126, 127):
                out = {"known": True, "ok": res.exit_code == 0, "ids": sorted(failed_ids(res.output))}
        except (GitError, OSError) as exc:
            log.info("umbrella %s: could not run %s at the start: %s", number, command, exc)
        finally:
            try:
                async with rt.git("removing the gate worktree"):
                    await asyncio.to_thread(git.remove_worktree, root)
            except Exception:  # noqa: BLE001
                log.warning("could not remove %s", root, exc_info=True)
    cache[command] = out
    return out


async def _promises(rt: Any, number: int, root: Any, head: str, base_red: list[str]) -> list[dict[str, Any]]:
    data = umbrella_contract.read(rt.engine, number)
    contract = umbrella_contract.contract_of(data)
    if contract is None:
        return [_problem("contract:none", "not_checked", "There is no locked contract, so no promise was checked", state="not_checked")]
    results = await umbrella_contract.run_contract(rt, number, contract, root, head)
    red_at_start = set((data.get("start") or {}).get("stays_but_red", []))
    out: list[dict[str, Any]] = []
    for p in contract.promises:
        r = results.get(p.id)
        if r is None or r.state in ("met", "person"):
            continue
        if p.id in red_at_start:
            base_red.append(f"promise:{p.id}")  # it was red before the umbrella began
            continue
        out.append(_problem(
            f"promise:{p.id}", "promise", f"{p.id} is {'not met' if r.state == 'not_met' else 'not checked'}: {p.text}", r.reason,
            state=r.state, promises=[p.id],
        ))
    return out


async def _api_check(rt: Any, number: int, root: Any) -> list[dict[str, Any]]:
    """The kept `contract` step: the app against the API fragments of all the tickets of the umbrella."""
    from . import contract_check, contract_node

    files: list[Any] = []
    for n in integration.sub_numbers(rt.engine, number):
        files += await asyncio.to_thread(contract_node.fragment_files, root, n)
    if not files:
        return []
    docs, errors = await asyncio.to_thread(contract_node.load_docs, files)
    if errors:
        return [_problem("api:fragments", "api", "An API contract fragment cannot be read", "\n".join(errors))]
    try:
        async with contract_node.open_client(rt.project.config.get("contract"), root) as client:
            report = await contract_check.validate(client, docs)
    except contract_node.AppNotStarted as exc:
        return [_problem("api:app", "not_checked", "The app could not be started to check the API contract", str(exc), state="not_checked")]
    if report.ok:
        return []
    return [_problem("api:contract", "api", f"The app differs from the API contract: {report.summary()}", "\n".join(report.mismatches[:30]))]


# ------------------------------------------------------------------ reviews and CI


def review_findings(rt: Any, number: int, seq: int) -> list[tuple[Any, dict[str, Any]]]:
    """Every finding (a dict) of the review run `seq`, with the step that wrote it (each reviewer's verdict.json)."""
    try:
        record = rt.index.load(str(number), seq)
    except (FileNotFoundError, ValueError):
        return []
    out: list[tuple[Any, dict[str, Any]]] = []
    for step in record.steps:
        path = rt.paths.step_dir(str(number), seq, step.id) / "verdict.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.extend((step, f) for f in data.get("findings", []) if isinstance(f, dict))
    return out


def _blocking(rt: Any, number: int, seq: int) -> list[dict[str, Any]]:
    """The blocking findings of the review run `seq` (each reviewer's verdict.json), once each."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for _step, f in review_findings(rt, number, seq):
        if f.get("severity") != "blocking":
            continue
        summary = str(f.get("summary") or "").strip()
        where = f"{f.get('file') or ''}:{f.get('line') or ''}"
        key = hashlib.sha1(f"{summary}|{f.get('file')}".encode()).hexdigest()[:8]
        if key in seen:
            continue
        seen.add(key)
        detail = f"{summary}\n{where}\n{f.get('fix') or ''}".strip()
        out.append(_problem(f"review:{key}", "review", f"Review: {summary[:100]}", detail, files=[f["file"]] if f.get("file") else []))
    return out


async def _review(rt: Any, number: int, st: dict[str, Any], branch: str, cur: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The reviewers on the whole diff: one `review` run of the umbrella ticket for each round. None while it runs."""
    from .runindex import save_record

    if "review" in cur:
        return cur["review"]
    if umbrella_money.level(rt.engine, number).name == "all":
        done = [_problem("review:limit", "not_checked", "The reviewers did not run: the limit was reached", state="not_checked")]
    else:
        workflow = integration._workflow_of(rt, number)  # noqa: SLF001
        gh = rt.ports.github
        pr = await asyncio.to_thread(gh.get_pr, int(st["pr"]))
        if workflow is None:
            done = [_problem("review:none", "not_checked", "No workflow can review the umbrella", state="not_checked")]
        else:
            seq = cur.get("review_seq")
            if seq is None:
                detail = await asyncio.to_thread(gh.get_issue, number)
                async with rt.issue_guard(number):
                    # `latest_for_issue` never answers a review run: look at all the runs of the ticket
                    mine = [r for r in rt.index.list(ticket=str(number), limit=50)
                            if r.kind == "review" and r.pr is not None and r.pr.number == pr.number and r.seq > int(cur.get("after_seq") or 0)]
                    if mine:
                        seq = max(r.seq for r in mine)  # made before a restart, in this round
                    else:
                        record = rt.create_run("review", str(number), detail, workflow_id=workflow)
                        record.pr = PrRef(number=pr.number, url=pr.url, state="open")
                        record.branch, record.base_branch = branch, pr.base
                        record.worktree = rt.paths.worktree(str(number)).relative_to(rt.project.root).as_posix()
                        record.risk = integration._risk_of(st)  # noqa: SLF001
                        save_record(rt.paths, record)
                        rt.index.upsert(record)
                        rt.bus.run(record.ticket, record.seq)
                        seq = record.seq
                _update_current(rt, number, review_seq=seq)
                cur["review_seq"] = seq
            run = rt.index.load(str(number), int(seq))
            if is_active(run.status):
                return None
            if run.status != "succeeded":
                done = [_problem("review:run", "not_checked", f"The review run #{seq} ended {run.status}, so the diff was not reviewed", state="not_checked")]
            else:
                done = _blocking(rt, number, int(seq))
    _update_current(rt, number, review=done)
    cur["review"] = done
    return done


async def _ci(rt: Any, number: int, st: dict[str, Any], cur: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The CI of the final PR's head. None while it runs; no checks at all is fine (the repo has none)."""
    from .ci_node import counted_checks

    gh = rt.ports.github
    pr = await asyncio.to_thread(gh.get_pr, int(st["pr"]))
    try:
        checks = await asyncio.to_thread(gh.list_checks, pr.head_sha) if pr.head_sha else []
    except (GitHubError, OSError) as exc:
        return [_problem("ci:read", "not_checked", "The CI of the final PR could not be read", str(exc), state="not_checked")]
    sel = counted_checks(checks, [])
    failed = [c for c in sel if c.state == "failure"]
    if failed:
        return [_problem(f"ci:{c.name}", "ci", f"CI check {c.name} failed on the final PR", getattr(c, "link", "") or "") for c in failed]
    if any(c.state == "pending" for c in sel):
        since = cur.get("ci_since")
        if since is None:
            _update_current(rt, number, ci_since=now_iso())
            return None
        if datetime.now(timezone.utc) - datetime.fromisoformat(since) < timedelta(minutes=CI_WAIT_MIN):
            return None
        return [_problem("ci:wait", "not_checked", f"The CI of the final PR was still running after {CI_WAIT_MIN} minutes", state="not_checked")]
    return []


def _update_current(rt: Any, number: int, **fields: Any) -> None:
    update(rt.engine, number, lambda d: d.setdefault("current", {}).update(fields))


# ------------------------------------------------------------------ the gate in `checks`


async def check(rt: Any, number: int, st: dict[str, Any], branch: str) -> str:
    """Phase `checks` of an autonomous umbrella: one round, resumable. Returns the phase it stops in."""
    row = read(rt.engine, number)
    cur = row.get("current") if isinstance(row.get("current"), dict) else None
    if cur is None or "commit" not in cur:
        began = now_iso()
        seqs = rt.paths.list_seqs(str(number))
        conflict = await integration.sync_with_main(rt, number)
        built_problems = [] if conflict and conflict != "merged" else await _build(rt, number, branch)
        head = await asyncio.to_thread(rt.ports.git.rev_parse, f"origin/{branch}")
        if conflict and conflict != "merged":
            problems = [_problem("conflict", "conflict", f"The base branch conflicts with the shared branch in {conflict}", conflict)]
            base_red: list[str] = []
        else:
            problems, base_red = await _measure(rt, number, branch, head, row)
            problems = built_problems + problems
        cur = {"round": int(row.get("round") or 0) + 1, "commit": head, "problems": problems, "base_red": base_red,
               "after_seq": seqs[-1] if seqs else 0, "at": now_iso(), "began": began}
        update(rt.engine, number, lambda d: d.__setitem__("current", cur))
    problems = list(cur["problems"])
    if not any(p["kind"] == "conflict" for p in problems):
        review = await _review(rt, number, st, branch, cur)
        if review is None:
            return "checks"
        ci = await _ci(rt, number, st, cur)
        if ci is None:
            return "checks"
        problems += review + ci
    return await decide(rt, number, st, branch, cur, problems)


def end(
    rt: Any, number: int, st: dict[str, Any], reason: str, problems: list[dict[str, Any]], commit: str, base_red: list[str] | None = None,
    counters: dict[str, Any] | None = None,
) -> str:
    """The gate ends: store why (and the counters of the round, in the same save), log it and give the umbrella to the owner
    (`your_turn`)."""
    from .. import autonomous  # late: it imports the runtime
    from . import umbrella_result  # late: it imports this module

    assert reason in REASONS, reason

    def go(d: dict[str, Any]) -> None:
        d.update(counters or {})
        d["end"] = {"reason": reason, "commit": commit, "problems": problems, "base_red": sorted(set(base_red or [])), "at": now_iso(),
                    "round": int(d.get("round") or 0)}
        for key in ("current", "plan", "approved", "conflict_run"):
            d.pop(key, None)

    update(rt.engine, number, go)
    data = read(rt.engine, number)["end"]
    data["summary"] = umbrella_result.summary_of(rt, number, data)
    update(rt.engine, number, lambda d: d.__setitem__("end", data))
    try:
        autonomous.log_event(rt, number, "gate", f"Your turn ({reason}): {data['summary']}")
    except LookupError:
        pass
    return integration._set_phase(rt, number, st, "your_turn")  # noqa: SLF001


async def decide(rt: Any, number: int, st: dict[str, Any], branch: str, cur: dict[str, Any], problems: list[dict[str, Any]]) -> str:
    rnd, count, commit = int(cur["round"]), len(problems), str(cur["commit"])
    row = read(rt.engine, number)
    best, flat = row.get("best"), int(row.get("flat") or 0)
    conflict = any(p["kind"] == "conflict" for p in problems)
    if conflict:
        # nothing was checked in a round of a conflict: it is no "1 open problem" to beat. Only the rounds that never end the
        # conflict are counted, apart from the others.
        cflat = int(row.get("cflat") or 0) + 1
        counters = {"round": rnd, "cflat": cflat}
    else:
        cflat = 0
        if best is None or count < int(best):
            best, flat = count, 0
        else:
            flat += 1
        counters = {"round": rnd, "best": best, "flat": flat, "cflat": 0,
                    "last_check": {"began": cur.get("began"), "at": now_iso(), "review_seq": cur.get("review_seq")}}  # saved together with what the round decides: a restart never counts a round twice
    base_red = list(cur.get("base_red") or [])
    if count == 0:
        return end(rt, number, st, "green", [], commit, base_red, counters)
    if umbrella_money.level(rt.engine, number).name == "all":
        return end(rt, number, st, "limit", problems, commit, base_red, counters)
    fixable = [p for p in problems if p["state"] == "not_met"]
    aside = [] if row.get("retried") else sorted(never_ask.set_aside_of(rt.engine, number))
    fixable = [p for p in fixable if not _cut_off(rt, number, p)]  # #1584: no fix ticket builds what has no base
    if not fixable and not aside:
        return end(rt, number, st, "no_progress", problems, commit, base_red, counters)
    if rnd >= MAX_ROUNDS:
        return end(rt, number, st, "rounds", problems, commit, base_red, counters)
    if flat >= MAX_FLAT or cflat >= MAX_FLAT:
        return end(rt, number, st, "no_progress", problems, commit, base_red, counters)
    if conflict:
        return await _conflict(rt, number, st, problems[0], cur, counters)
    groups = await make_groups(rt, number, fixable, aside)
    seen = {"problems": problems, "commit": commit, "base_red": base_red}  # what the gate ends with when the limit stops the fixing
    save_plan(rt, number, groups, {t: _seq_of(rt, t) for t in aside}, rnd, counters, seen)
    return integration._set_phase(rt, number, st, "fixing")  # noqa: SLF001


def _cut_off(rt: Any, number: int, problem: dict[str, Any]) -> bool:
    """#1584: every ticket that should keep this problem's promises is set aside or waits for a lane that was (and at least one
    waits): a fix ticket would build a follower without its base. The result page lists such tickets as not built."""
    cut = lane_waits.stranded(rt.engine, rt.index, number)
    if not cut:
        return False
    contract = umbrella_contract.contract_of(umbrella_contract.read(rt.engine, number))
    tickets_of = {p.id: p.tickets for p in contract.promises} if contract is not None else {}
    own = [t for pid in problem.get("promises") or [] for t in tickets_of.get(pid, [])]
    aside = never_ask.set_aside_of(rt.engine, number)
    return bool(own) and all(t in cut or t in aside for t in own) and any(t in cut for t in own)


def _seq_of(rt: Any, ticket: int) -> int:
    latest = rt.index.latest_for_issue(ticket)
    return latest.seq if latest is not None else 0


# ------------------------------------------------------------------ the plan of the fix tickets


async def make_groups(rt: Any, number: int, problems: list[dict[str, Any]], aside: list[int], limit: int = MAX_TICKETS) -> list[dict[str, Any]]:
    """The problems grouped by likely cause, at most `limit` groups (the smallest are joined). A promise only the tickets that are
    tried again cover is left out: that retry is its fix."""
    contract = umbrella_contract.contract_of(umbrella_contract.read(rt.engine, number))
    tickets_of = {p.id: p.tickets for p in contract.promises} if contract is not None else {}
    by_cause: dict[str, list[dict[str, Any]]] = {}
    for p in problems:
        pids = p.get("promises") or []
        own = [t for pid in pids for t in tickets_of.get(pid, [])]
        if aside and own and all(t in aside for t in own):
            continue
        if own:
            cause = f"ticket {own[0]}"
        else:
            named = await integration.named_files(rt, number, f"{p['title']}\n{p['detail']}")
            cause = f"ticket {next(iter(named))}" if named else p["kind"]
        by_cause.setdefault(cause, []).append(p)
    groups = sorted(by_cause.values(), key=len, reverse=True)
    while len(groups) > limit:
        a, b = groups.pop(), groups.pop()
        groups.append(a + b)
        groups.sort(key=len, reverse=True)
    out: list[dict[str, Any]] = []
    for i, items in enumerate(groups):
        title = items[0]["title"] + (f" (and {len(items) - 1} more)" if len(items) > 1 else "")
        body = "\n\n".join(f"### {p['title']}\n\n{p['detail'][-1500:]}" for p in items)[:7000]
        out.append({"i": i, "title": f"Gate: {title}"[:240], "body": body, "keys": [p["key"] for p in items],
                    "promises": sorted({pid for p in items for pid in p.get("promises") or []})})
    return out


def _ticket_text(number: int, group: dict[str, Any]) -> str:
    return (
        f"{group['body']}\n\nThis ticket was opened by the gate of the autonomous umbrella #{number}: the problems above were found on "
        f"the shared branch `{integration.branch_name(number)}`. Make them go away there. Do not change the contract file or its tests "
        f"(`{umbrella_contract.contract_path(number)}`); if a promise is wrong, ask for a change in your handover."
    )


def save_plan(
    rt: Any, number: int, groups: list[dict[str, Any]], retry: dict[int, int], rnd: int, counters: dict[str, Any] | None = None,
    seen: dict[str, Any] | None = None,
) -> None:
    """Save the plan first: a restart then opens exactly these tickets, each once. The counters of the round are saved in the
    same write and the round's state goes."""
    def go(d: dict[str, Any]) -> None:
        d.update(counters or {})
        for key in ("current", "approved"):
            d.pop(key, None)
        d["batch"] = int(d.get("batch") or 0) + 1
        d["plan"] = {"batch": d["batch"], "round": rnd, "groups": groups, "opened": {}, "retry": {str(k): v for k, v in retry.items()}, "retried": [],
                      "seen": seen or {}}
        d["retried"] = d.get("retried") or bool(retry)

    update(rt.engine, number, go)


async def _conflict(rt: Any, number: int, st: dict[str, Any], problem: dict[str, Any], cur: dict[str, Any], counters: dict[str, Any]) -> str:
    """The base branch conflicts with the shared branch: one `conflict` run of the umbrella's own Coder resolves it (the
    executor's own path); nothing else runs in this round."""
    workflow = integration._workflow_of(rt, number)  # noqa: SLF001
    gh = rt.ports.github
    if workflow is None or gh is None:
        return end(rt, number, st, "no_progress", [problem], str(cur["commit"]), counters=counters)
    made = [r for r in rt.index.list(ticket=str(number), limit=50) if r.kind == "feedback" and r.seq > int(cur.get("after_seq") or 0)]
    if made:  # made before a restart, in this round
        update(rt.engine, number, lambda d: (d.update(counters), d.pop("current", None), d.__setitem__("conflict_run", max(r.seq for r in made))))
        return integration._set_phase(rt, number, st, "fixing")  # noqa: SLF001
    feedback = FeedbackRef(
        kind="conflict", pr_number=int(st.get("pr") or 0), review_id=0, reviewer="mifal umbrella gate", submitted_at=now_iso(),
        ci_text=problem["detail"],
    )
    detail = await asyncio.to_thread(gh.get_issue, number)
    async with rt.issue_guard(number):
        record = rt.create_run("feedback", str(number), detail, workflow_id=workflow, feedback=feedback)
    update(rt.engine, number, lambda d: (d.update(counters), d.pop("current", None), d.__setitem__("conflict_run", record.seq)))
    return integration._set_phase(rt, number, st, "fixing")  # noqa: SLF001


# ------------------------------------------------------------------ phase `fixing`


async def fixing(rt: Any, number: int, st: dict[str, Any]) -> str:
    """Open what the plan says is missing, try the set-aside tickets again, and when the shared branch has everything (or the
    rest waits for the money) check again."""
    row = read(rt.engine, number)
    branch = str(st.get("branch") or integration.branch_name(number))
    if (seq := row.get("conflict_run")) is not None:
        latest = rt.index.latest_for_issue(number)
        if latest is None or latest.seq == seq and is_active(latest.status):
            return "fixing"
        update(rt.engine, number, lambda d: d.pop("conflict_run", None))
        return integration._set_phase(rt, number, st, "checks")  # noqa: SLF001
    plan = row.get("plan")
    if isinstance(plan, dict):
        if not await _open_plan(rt, number, plan):
            return "fixing"
    left = umbrella_money.left(rt, number, branch)
    if left == "busy":
        return "fixing"
    if left == "held" and umbrella_money.level(rt.engine, number).name == "all":
        seen = (plan or {}).get("seen") or {}
        return end(rt, number, st, "limit", list(seen.get("problems") or []), str(seen.get("commit") or ""), list(seen.get("base_red") or []))
    update(rt.engine, number, lambda d: d.pop("plan", None))
    return integration._set_phase(rt, number, st, "checks" if st.get("pr") else "subs")  # noqa: SLF001 - no final PR yet (the limit came first): the work goes on in front of it


async def _open_plan(rt: Any, number: int, plan: dict[str, Any]) -> bool:
    """Open each planned ticket that is not open (the number is saved at once) and retry the set-aside ones. False when
    GitHub refused something: the next pass goes on."""
    from . import umbrella_tickets  # late: it imports this module

    for g in plan["groups"]:
        if str(g["i"]) in read(rt.engine, number)["plan"]["opened"]:
            continue
        marker = f"<!-- mifal:autonomous fix {number} r{plan['batch']} g{g['i']} -->"
        try:
            n = await umbrella_tickets.open_plain(rt, number, marker, g["title"], _ticket_text(number, g))
        except GitHubError as exc:
            log.info("umbrella %s: could not open a fix ticket: %s", number, exc)
            return False
        # `opened` is saved last: a stop before it repeats the mark (open_plain finds the ticket by its marker)
        umbrella_money.mark_fix_ticket(rt.engine, number, n)
        umbrella_contract.update(rt.engine, number, lambda d, n=n, g=g: d.setdefault("fix_tickets", {}).__setitem__(str(n), g["promises"]))
        update(rt.engine, number, lambda d, i=str(g["i"]), n=n: d["plan"]["opened"].__setitem__(i, n))
        _log_fix(rt, number, n, g)
    for t, old in list(plan.get("retry", {}).items()):
        if int(t) in read(rt.engine, number)["plan"].get("retried", []):
            continue
        latest = rt.index.latest_for_issue(int(t))
        if latest is not None and latest.seq == int(old) and not is_active(latest.status):
            try:
                merge = bool(never_ask.set_aside_of(rt.engine, number).get(int(t), {}).get("merge"))
                await rt.retry_issue(int(t), "scratch", ask_replace=False, confirm_replace=merge, cannot_merge=merge)
            except Exception:  # noqa: BLE001 - the ticket stays set aside; the round goes on without it
                log.warning("umbrella %s: could not try #%s again", number, t, exc_info=True)
        update(rt.engine, number, lambda d, t=int(t): d["plan"].setdefault("retried", []).append(t))
    return True


def _log_fix(rt: Any, number: int, ticket: int, group: dict[str, Any]) -> None:
    from .. import autonomous  # late: it imports the runtime

    try:
        autonomous.log_event(rt, number, "gate", f"Opened fix ticket #{ticket}: {group['title']}", ticket=ticket)
    except LookupError:
        pass
