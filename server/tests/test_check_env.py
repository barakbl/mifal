"""What a check script's environment carries: worker count, the run's base commit and the changed-files list."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from engine_stubs import Harness, sh
from test_phase6_profile import brepo, service  # noqa: F401  (brepo is a fixture)
from test_stacked_runs import make, settle, umbrella

from mifal import profile
from mifal.runtime.ports import CheckRequest, CheckRunResult


def listed(req: CheckRequest) -> list[str]:
    return Path(req.env["MIFAL_CHANGED_FILES"]).read_text().splitlines()


def test_a_normal_run_gets_the_base_commit_and_every_changed_file(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_XDIST_AUTO_NUM_WORKERS", raising=False)
    monkeypatch.setattr("mifal.runtime.check_slots.performance_cores", lambda: 12)

    async def main() -> None:
        h = Harness(
            tmp_path, runtime_settings={"max_concurrent": 1},
            responses=[{"match": {"role": "coder"}, "edits": [{"path": "new.txt", "content": "n\n"}]}],
        )
        base = sh("git", "rev-parse", "HEAD", cwd=h.root)
        h.issue("Fix it")
        await h.rt.start()
        await h.run_to_idle()
        reqs = [c for c in h.checks.calls if "MIFAL_BASE_SHA" in c.env]
        assert reqs, "no check got the changed-files variables"
        assert all(c.env["MIFAL_BASE_SHA"] == base for c in reqs)
        assert "new.txt" in listed(reqs[0])
        slots = reqs[0].max_parallel
        assert reqs[0].env["PYTEST_XDIST_AUTO_NUM_WORKERS"] == str(max(2, 12 // slots))
        # #382: the step's result.json records the worker count the check ran with
        recorded = [json.loads(f.read_text()).get("workers") for f in h.root.rglob("result.json")]
        assert max(2, 12 // slots) in recorded
        await h.rt.stop()

    asyncio.run(main())


def test_a_stacked_run_lists_only_its_own_files(tmp_path):
    async def main() -> None:
        h = make(tmp_path)
        a, b = umbrella(h, 2)
        await h.rt.start()
        await settle(h)
        rb = h.record(b)
        head_a = sh("git", "rev-parse", f"mifal/issue-{a}", cwd=h.bare)
        calls = [c for c in h.checks.calls if c.env.get("MIFAL_BASE_SHA") == head_a]
        assert calls and rb.stack_base_sha == head_a
        assert listed(calls[-1]) == [f"f-{b}.txt"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_whose_changed_files_are_unknown_leaves_both_variables_out(tmp_path):
    async def main() -> None:
        h = Harness(tmp_path, runtime_settings={"max_concurrent": 1})

        def broken(*args, **kwargs):
            raise RuntimeError("git is gone")

        h.git.worktree_changes = broken  # type: ignore[method-assign]
        h.issue("Fix it")
        await h.rt.start()
        await h.run_to_idle()
        assert h.checks.calls
        assert all("MIFAL_BASE_SHA" not in c.env and "MIFAL_CHANGED_FILES" not in c.env for c in h.checks.calls)
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_without_a_base_commit_leaves_both_variables_out(tmp_path):
    async def main() -> None:
        h = Harness(tmp_path, runtime_settings={"max_concurrent": 1})
        h.issue("Fix it")
        await h.rt.start()
        inner = h.git.rev_parse
        h.git.merge_base = lambda *a, **k: ""  # type: ignore[method-assign]
        h.git.rev_parse = lambda ref, *a, **k: "" if ref == "origin/main" else inner(ref, *a, **k)  # type: ignore[method-assign]
        await h.run_to_idle()
        assert h.checks.calls
        assert all("MIFAL_BASE_SHA" not in c.env and "MIFAL_CHANGED_FILES" not in c.env for c in h.checks.calls)
        await h.rt.stop()

    asyncio.run(main())


class EnvChecks:
    def __init__(self) -> None:
        self.calls: list[CheckRequest] = []

    async def run(self, req: CheckRequest) -> CheckRunResult:
        self.calls.append(req)
        return CheckRunResult(status="pass", summary="ok", exit_code=0, duration_ms=1)


def test_a_baseline_run_gets_the_check_workers_and_no_changed_files(brepo, monkeypatch):  # noqa: F811
    monkeypatch.delenv("PYTEST_XDIST_AUTO_NUM_WORKERS", raising=False)
    monkeypatch.setattr("mifal.runtime.check_slots.performance_cores", lambda: 12)
    project, git, bad, good = brepo
    checks = EnvChecks()
    svc, _ = service(project, git, checks)
    h = profile.script_hash(project.checks_dir / "bad.sh")
    env = {"MIFAL_BASE_SHA": "x", "MIFAL_CHANGED_FILES": "/tmp/x"}  # even if the repo env carried them
    asyncio.run(svc.get(good, "bad.sh", h, env=env, timeout_s=30))
    (req,) = checks.calls
    assert "MIFAL_BASE_SHA" not in req.env and "MIFAL_CHANGED_FILES" not in req.env
    from mifal.settings import load_settings

    assert req.env["PYTEST_XDIST_AUTO_NUM_WORKERS"] == str(max(2, 12 // load_settings(project).max_concurrent_checks))


def test_a_cheap_baseline_skips_the_slot_and_a_test_baseline_keeps_it(brepo):  # noqa: F811
    project, git, bad, good = brepo
    checks = EnvChecks()
    svc, _ = service(project, git, checks)
    h = profile.script_hash(project.checks_dir / "bad.sh")
    asyncio.run(svc.get(good, "bad.sh", h, env={}, timeout_s=30, use_slot=False))
    asyncio.run(svc.get(bad, "bad.sh", h, env={}, timeout_s=30))
    assert [c.use_slot for c in checks.calls] == [False, True]
