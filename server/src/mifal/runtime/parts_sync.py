"""Noticing a new or removed part of the repo (#1488, docs/repo-knowledge.md §2 "A part that appears later").

When a run delivers and when the base branch moves, the parts found in a tree are compared with `profile.parts` (files only:
no command, no model). A difference updates the lint and typecheck scripts (`profile.sync_parts`), then the usual test command
of each new part is tried once in a throwaway worktree: if it works, Run tests runs it; if not, the coverage notice names the
part and the reason. One background task per repo; a request that arrives meanwhile runs after it."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from .. import part_checks
from .. import parts as parts_mod
from .. import profile as repo_profile
from ..settings import load_settings
from . import part_trial, wall_scope
from .check_slots import check_env, check_slot, slots_dir
from ..vcs import git_safe

if TYPE_CHECKING:  # pragma: no cover
    from .engine import Runtime

log = logging.getLogger("mifal.parts_sync")


class PartsSync:
    """The runtime's parts-sync job. `request(branch, sha)` starts it (or queues one more pass); `stop()` cancels it."""

    def __init__(self, rt: "Runtime") -> None:
        self.rt = rt
        self._task: asyncio.Task[None] | None = None
        self._queue: list[tuple[str, str]] = []

    def request(self, branch: str = "", sha: str = "") -> None:
        """Compare the tree of `sha` (the delivered head of `branch`, or the base when both are empty) with the profile."""
        if (branch, sha) not in self._queue:
            self._queue.append((branch, sha))
        if self._task is not None and not self._task.done():
            return
        try:
            self._task = asyncio.get_running_loop().create_task(self._drain(), name="mifal-parts-sync")
        except RuntimeError:  # no loop: nothing to run it on
            return
        self.rt._background.add(self._task)  # noqa: SLF001 - cancelled with the runtime's other side jobs
        self._task.add_done_callback(self.rt._background.discard)  # noqa: SLF001

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _drain(self) -> None:
        while self._queue:
            branch, sha = self._queue.pop(0)
            try:
                await self.run(branch, sha)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - best effort; the next base move or delivery tries again
                log.warning("parts sync failed: %s", exc)

    async def run(self, branch: str = "", sha: str = "") -> bool:
        """One pass. True when the profile was updated."""
        rt = self.rt
        git = rt.ports.git
        if git is None or any(r.kind == "explore" for r in rt.index.active()):
            return False  # an explore run plans the parts itself
        prof = repo_profile.load_profile(rt.project)
        if prof is None or not prof.parts:
            return False
        if not sha:
            base = await self._base()
            sha = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
        if not branch and prof.parts_sha == sha:
            return False
        dest = rt.project.mifal_dir / "runtime" / "parts-sync" / "worktree"
        cm = part_trial.throwaway_worktree(rt.project.root, dest, sha)
        async with rt.git("comparing the parts of the repo"):
            tree = await asyncio.to_thread(cm.__enter__)
        try:
            synced = await asyncio.to_thread(
                repo_profile.sync_parts, rt.project, tree, branch=branch, sha=sha,
                branch_alive=lambda b: _branch_exists(rt.project.root, b),
            )
            if synced is None:
                return False
            await self._try_tests(tree)
        finally:
            async with rt.git("comparing the parts of the repo"):
                await asyncio.to_thread(cm.__exit__, None, None, None)
        rt.bus.profile()
        rt.bus.attention()
        return True

    async def _base(self) -> str:
        base = load_settings(self.rt.project).base_branch
        if base is not None:
            return base
        gh = self.rt.ports.github
        return (await asyncio.to_thread(gh.repo)).default_branch if gh is not None else "main"

    async def _try_tests(self, tree: Path) -> None:
        """Try the usual test command of each part that has none proven, once; record the answer in the profile."""
        from .executor import load_allowed_env

        rt = self.rt
        prof = repo_profile.load_profile(rt.project)
        if prof is None:
            return
        untried = await asyncio.to_thread(part_checks.untried_test_rows, prof.parts, tree)
        if not untried:
            return
        settings = load_settings(rt.project)
        allowed = load_allowed_env(rt.project)
        env = {**allowed, **check_env(allowed, check_slots=settings.max_concurrent_checks), "MIFAL_PROJECT": str(rt.project.root)}
        # #1472: the trial runs a repo's own test command: it runs inside the repo's wall (`on` and it cannot start: WallRefused,
        # which `sync` logs as the clear error and tries again at the next base move)
        async with wall_scope.around_runtime(
            rt, "parts-trial", on_report=lambda line: log.warning("parts trial: %s", line),
        ), check_slot(
            slots_dir(rt.project.home), settings.max_concurrent_checks, None, None, None,
        ):
            for row, command in untried:
                part = parts_mod.Part(row.part, row.language, "x")
                trial = await part_trial.try_command(tree, part, command, env, settings.limits.check_timeout_s)
                if trial.ok:
                    repo_profile.record_trial(rt.project, row.part, row.language, command, "tried once; it runs")
                else:
                    repo_profile.record_trial(rt.project, row.part, row.language, None, part_trial.note_of(command, trial))
                rt.bus.profile()
                rt.bus.attention()


def _branch_exists(root: Path, branch: str) -> bool:
    done = git_safe.run(["git", "rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}"], cwd=root,
                          capture_output=True, check=False)
    return done.returncode == 0
