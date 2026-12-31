"""The `net` check node, "Safety net check" (issue #693, docs/safety-net.md).

After Contract tests it runs the net's scenarios that the change can reach (the recorded reach, else the surface tags, else
the whole suite) and judges the change: it passes, or goes back to the Coder when a scenario broke, a new surface has no
scenario, or a scenario changed without a behavior-change note. On a net-first ticket the net folder is frozen: any change
to it fails. It passes with a note, and the step is marked skipped, when the repo has no approved net."""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from .. import net_check
from . import wall
from ..net_config import NetConfigError, load_net_config
from ..net_service import HARNESS_LABEL, NetService
from ..net_surface import scan_surfaces, scenario_tags
from ..schemas import CheckRunResult, NetCheckReport, StepRecord
from . import proc_group
from .contract_node import _skip, _write
from ..vcs import git_safe

if TYPE_CHECKING:
    from .executor import RunExecutor

log = logging.getLogger("mifal.net_check")

HARNESS_TIMEOUT_S = 1800.0


def diff_entries(worktree: Path, base_sha: str) -> list[tuple[str, str]]:
    """(status, path) of every file the branch changes against its base."""
    done = git_safe.run(
        ["git", "diff", "--name-status", "--no-renames", base_sha, "HEAD"], cwd=worktree, capture_output=True, text=True, check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"git diff against the base failed: {done.stderr.strip()[:200]}")
    return [(parts[0], parts[1]) for line in done.stdout.splitlines() if len(parts := line.split("\t", 1)) == 2]


def base_surface_ids(worktree: Path, base_sha: str, files: list[str], folder: str) -> set[str]:
    """Surface ids the files had at the base (a file that did not exist then had none)."""
    with tempfile.TemporaryDirectory() as tmp:
        written: list[Path] = []
        for f in files:
            shown = git_safe.run(["git", "show", f"{base_sha}:{f}"], cwd=worktree, capture_output=True, check=False)
            if shown.returncode != 0:
                continue
            target = Path(tmp) / f
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(shown.stdout)
            written.append(target)
        return {i.id for i in scan_surfaces(Path(tmp), written, folder)}


def base_reach_text(worktree: Path, base_sha: str, folder: str) -> str:
    """`reach.json` as the base commit has it ("" when it has none): the Coder cannot narrow the check by editing it."""
    shown = git_safe.run(
        ["git", "show", f"{base_sha}:{folder.rstrip('/')}/{net_check.REACH_FILE}"], cwd=worktree, capture_output=True, text=True, check=False,
    )
    return shown.stdout if shown.returncode == 0 else ""


def recorded_reach_text(project) -> str:
    """`.mifal/net/reach.json`, which the net's rounds write (the reach of each scenario, measured on the base branch); ""
    when no round recorded one. The Coder's worktree cannot change it."""
    try:
        return (project.mifal_dir / "net" / net_check.REACH_FILE).read_text(encoding="utf-8")
    except OSError:
        return ""


async def run_harness(command: str, worktree: Path, files: list[str]) -> tuple[int, str]:
    """Run the harness command on the scenario files: (exit code, output). Replaced in tests. It runs in a session of its
    own with a `MIFAL_JOB` and the mark of the current `proc_group.work(...)`; at a timeout, a cancel and a normal end all of its job is ended (#1482).
    Inside the step's wall (#1472: the harness runs the Coder's scenarios)."""
    env, job = proc_group.job_env(dict(os.environ))
    proc = await asyncio.create_subprocess_exec(
        *wall.wrapped(["/bin/sh", "-c", f"{command} {' '.join(shlex.quote(f) for f in files)}"]), cwd=worktree, env=env, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), HARNESS_TIMEOUT_S)
    except asyncio.TimeoutError:
        await proc_group.end_async(proc, job)
        await proc.wait()
        return 124, f"the harness did not finish within {int(HARNESS_TIMEOUT_S)}s"
    except BaseException:
        await proc_group.end_async(proc, job)
        raise
    await proc_group.end_async(proc, job)  # a normal end: what the harness left running goes too
    return proc.returncode or 0, out.decode("utf-8", errors="replace")


def _fail(ex: "RunExecutor", step: StepRecord, report: NetCheckReport) -> str:
    step.summary = net_check.summary(report)
    _write(ex, step, CheckRunResult(status="fail", summary=step.summary, details=report.model_dump()))
    ex._event("error", step.summary, step=step.id)
    return "fail"


async def run(ex: "RunExecutor", step: StepRecord) -> str:
    """Judge the change against the net. Returns `pass` or `fail`."""
    step.check_kind = "net"
    r, worktree = ex.record, ex.worktree
    project = ex.env.project
    try:
        cfg = load_net_config(project.config)
    except NetConfigError as exc:
        return _skip(ex, step, f"the net config cannot be used ({exc})")
    if ex._issue is not None and HARNESS_LABEL in ex._issue.labels:  # the run's snapshot: no extra read of GitHub
        return _skip(ex, step, "this ticket builds the net itself")
    approved = [n for n in await asyncio.to_thread(NetService(project, ex.env.ports.github).list) if n.state == "approved"]
    folder_path = worktree / cfg.folder
    if not approved:
        return _skip(ex, step, "this repo has no approved safety net")
    if r.base_sha is None:
        return _skip(ex, step, "the run has no base commit to compare with")
    tags = await asyncio.to_thread(net_check.scenario_surfaces, folder_path)
    if not tags:
        return _skip(ex, step, f"no scenarios under {cfg.folder}")
    diff = await asyncio.to_thread(diff_entries, worktree, r.base_sha)
    code = [p for _s, p in diff if not net_check.in_folder(p, cfg.folder) and (worktree / p).is_file()]
    head_all = {i.id for i in await asyncio.to_thread(scan_surfaces, worktree, [worktree / p for p in code], cfg.folder)}
    # "Check new routes in": only a new surface in these folders needs a scenario; a left-out folder (a program not ready yet) does not
    judged = [p for p in code if net_check.in_checked_folder(p, approved[0].check_folders)]
    if len(judged) == len(code):
        head, base_files = head_all, code
    else:
        head = {i.id for i in await asyncio.to_thread(scan_surfaces, worktree, [worktree / p for p in judged], cfg.folder)}
        base_files = judged
    base = await asyncio.to_thread(base_surface_ids, worktree, r.base_sha, base_files, cfg.folder)
    tagged = await asyncio.to_thread(scenario_tags, folder_path)
    reach_text = await asyncio.to_thread(recorded_reach_text, project) or await asyncio.to_thread(base_reach_text, worktree, r.base_sha, cfg.folder)
    reach = net_check.read_reach(reach_text)
    affected, fallback = net_check.affected_scenarios(code, head_all, tags, reach)
    failed: list[str] = []
    if affected:
        files = [f"{cfg.folder.rstrip('/')}/{a}" for a in affected]
        async with proc_group.work(r.ticket, r.seq, step.id, project.root, project.home):  # #1482: the harness carries the mark
            exit_code, output = await run_harness(cfg.harness_command, worktree, files)
        if exit_code != 0:
            failed = net_check.failed_from_output(output, affected)
    report = net_check.judge(
        affected=affected, fallback=fallback, failed=failed, new=net_check.new_surfaces(head, base, tagged),
        changed=net_check.changed_scenarios(diff, cfg.folder),
        notes=await asyncio.to_thread(net_check.read_notes, folder_path, r.issue.number if r.issue else int(r.ticket)),
        frozen=net_check.frozen_violations(diff, cfg.folder) if r.net_frozen else [],
    )
    if report.status == "fail":
        return _fail(ex, step, report)
    step.summary = net_check.summary(report)
    _write(ex, step, CheckRunResult(status="pass", summary=step.summary, details=report.model_dump()))
    for change in report.behavior_changes:
        ex._event("info", f"Behavior change noted: {change.scenario}: {change.reason}", step=step.id)
    return "pass"
