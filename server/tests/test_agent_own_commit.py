"""#399: an agent that commits by itself (git commit, git merge) still has its step recorded with that commit."""

from __future__ import annotations

import subprocess
from pathlib import Path

from test_phase6_runtime import harness, run, steps

ID = ["-c", "user.email=a@example.com", "-c", "user.name=Agent"]


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def coder2(*edits: dict, text: str = "Done.") -> list[dict]:
    """The second Coder activation (after the first test run failed) does `edits`."""
    return [{"match": {"role": "coder", "attempt": 2}, "edits": list(edits), "text": text}]


def commit_edit(name: str) -> dict:
    return {"git": [*ID, "commit", "-q", "--allow-empty", "-m", f"own {name}"]}


def test_an_agent_commit_is_the_steps_commit_and_no_environment_problem(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail", "pass"]}, responses=coder2(
            {"path": "own.txt", "content": "x\n"}, {"git": ["add", "own.txt"]}, commit_edit("a"),
        ))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        coder = steps(rec, "Coder")[1]
        head = _git(h.paths.worktree(str(n)), "rev-parse", "HEAD")
        assert coder.commit and _git(h.paths.worktree(str(n)), "rev-parse", coder.commit) == coder.commit
        assert coder.commit == head or _git(h.paths.worktree(str(n)), "merge-base", "--is-ancestor", coder.commit, head) == ""
        assert coder.files.diff and "own.txt" in (h.paths.step_dir(str(n), 1, coder.id) / coder.files.diff).read_text()
        assert len(steps(rec, "Run tests")) == 2
        assert not steps(rec, "Repair Run tests") and not steps(rec, "Environment problem")
        assert any("the agent's own commit" in str(e) for e in h.events(n) if e["type"] == "git.commit")
        await h.rt.stop()

    run(main())


def test_an_agent_merge_is_recorded_with_the_merged_code_in_the_diff(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail", "pass"]}, responses=coder2(
            {"git": ["switch", "-q", "-c", "side"]}, {"path": "side.txt", "content": "s\n"},
            {"git": ["add", "side.txt"]}, commit_edit("side"), {"git": ["switch", "-q", "-"]},
            {"git": [*ID, "merge", "-q", "--no-ff", "--no-edit", "side"]}, {"path": "fix.txt", "content": "f\n"},
        ))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        coder = steps(rec, "Coder")[1]
        wt = h.paths.worktree(str(n))
        assert coder.commit and len(_git(wt, "rev-list", "--parents", "-n1", coder.commit).split()) >= 2
        assert _git(wt, "show", f"{coder.commit}:side.txt") == "s"
        patch = (h.paths.step_dir(str(n), 1, coder.id) / coder.files.diff).read_text()
        assert "side.txt" in patch and "fix.txt" in patch
        assert not steps(rec, "Environment problem")
        await h.rt.stop()

    run(main())


def test_agent_commit_plus_leftovers_ends_on_the_final_head(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail", "pass"]}, responses=coder2(
            {"path": "one.txt", "content": "1\n"}, {"git": ["add", "one.txt"]}, commit_edit("b"),
            {"path": "two.txt", "content": "2\n"},
        ))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        coder = steps(rec, "Coder")[1]
        wt = h.paths.worktree(str(n))
        assert coder.commit and "mifal(#" in _git(wt, "log", "-1", "--format=%s", coder.commit)
        assert _git(wt, "show", f"{coder.commit}:two.txt") == "2" and _git(wt, "show", f"{coder.commit}:one.txt") == "1"
        patch = (h.paths.step_dir(str(n), 1, coder.id) / coder.files.diff).read_text()
        assert "one.txt" in patch and "two.txt" in patch
        await h.rt.stop()

    run(main())


def test_a_coder_that_changes_nothing_is_still_an_environment_problem(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail"]}, responses=coder2())
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert steps(rec, "Coder")[1].commit is None and steps(rec, "Environment problem")
        await h.rt.stop()

    run(main())


def test_head_moved_backwards_is_not_progress(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail"]}, responses=coder2(
            {"git": ["reset", "-q", "--hard", "HEAD~1"]},
        ))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        coder = steps(rec, "Coder")[1]
        assert coder.commit is None and steps(rec, "Environment problem")
        assert any("not counted as progress" in str(e) for e in h.events(n) if e["type"] == "error")
        await h.rt.stop()

    run(main())
