"""#370: a branch behind main that fails tests main already fixed merges main instead of asking."""

from __future__ import annotations

import subprocess
from pathlib import Path

from engine_stubs import Harness
from test_phase6_runtime import Checks, StubBaseline, failing, harness, make_result, run, steps

from mifal.schemas import AnswerReviewRequest


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def push_to_main(h: Harness, path: str, content: str, message: str) -> str:
    """A commit on origin/main that appears behind mifal's back."""
    clone = h.tmp / "clone"
    if not clone.exists():
        _git(h.tmp, "clone", str(h.bare), str(clone))
        _git(clone, "config", "user.email", "p@example.com")
        _git(clone, "config", "user.name", "Person")
    _git(clone, "fetch", "origin")
    _git(clone, "checkout", "-q", "-B", "main", "origin/main")
    (clone / path).write_text(content)
    _git(clone, "add", "-A")
    _git(clone, "commit", "-q", "-m", message)
    _git(clone, "push", "-q", "origin", "main")
    return _git(clone, "rev-parse", "HEAD")


class MovingMain(Checks):
    """Main gets a commit while the branch works: the first test run happens on a branch that is behind."""

    def __init__(self, plan, push) -> None:
        super().__init__(plan)
        self.push, self.pushed = push, None

    async def run(self, req):
        if self.pushed is None:
            self.pushed = self.push()
        return await super().run(req)


def stale_harness(tmp_path, plan, baseline, *, path="fix.txt", content="fixed\n", **kw):
    h = harness(tmp_path, plan, baseline=baseline, **kw)
    h.checks = h.ports.checks = MovingMain(plan, lambda: push_to_main(h, path, content, "Fix the two broken tests"))
    return h


def test_a_stale_branch_merges_main_and_runs_the_tests_again(tmp_path):
    async def main():
        plan = {"run-tests.sh": [failing("t.py::a"), "pass"]}
        h = stale_harness(tmp_path, plan, StubBaseline(make_result("pass")))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        main_sha = h.checks.pushed
        assert rec.main_merges == [main_sha] and rec.base_sha == main_sha
        assert len(steps(rec, "Run tests")) == 2 and len(steps(rec, "Coder")) == 1
        assert not steps(rec, "Environment problem") and not steps(rec, "Repair Run tests")
        assert rec.retries == {} and not any(s.node_type == "review" for s in rec.steps)
        assert _git(h.paths.worktree(str(n)), "merge-base", "--is-ancestor", main_sha, "HEAD") == ""
        await h.rt.stop()

    run(main())


def test_a_conflicting_merge_goes_to_the_coder(tmp_path):
    async def main():
        plan = {"run-tests.sh": [failing("t.py::a"), "pass"]}
        # the fake Coder writes MIFAL_FAKE.md; main adds the same file: add/add conflict
        h = stale_harness(tmp_path, plan, StubBaseline(make_result("pass")), path="MIFAL_FAKE.md", content="main\n")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coders = steps(rec, "Coder")
        assert len(coders) == 2 and rec.retries == {}
        prompt = (h.paths.step_dir(str(n), 1, coders[1].id) / "prompt.md").read_text()
        assert "Merge main and resolve the conflicts" in prompt
        assert "MIFAL_FAKE.md" in prompt and "Fix the two broken tests" in prompt and "t.py::a" in prompt
        assert not steps(rec, "Environment problem")
        assert rec.main_merges == [h.checks.pushed]
        await h.rt.stop()

    run(main())


def test_a_conflict_with_no_coder_and_a_failing_reset_warns_instead_of_raising(tmp_path, monkeypatch):
    from mifal.runtime.executor import RunExecutor
    from mifal.runtime.ports import GitError

    monkeypatch.setattr(RunExecutor, "_fail_coder", lambda self, node_id: None)

    async def main():
        plan = {"run-tests.sh": [failing("t.py::a"), "pass"]}
        h = stale_harness(tmp_path, plan, StubBaseline(make_result("pass")), path="MIFAL_FAKE.md", content="main\n")

        def refuse(*args, **kwargs):
            raise GitError("reset refused")

        h.git.reset_hard = refuse  # type: ignore[method-assign]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.main_merges == [h.checks.pushed]
        events = [e["message"] for e in h.events(n) if e["type"] == "warning"]
        assert any("no Coder follows" in m for m in events), events
        assert any("Could not undo the conflicted merge" in m and "reset refused" in m for m in events), events
        await h.rt.stop()

    run(main())


def test_one_merge_per_main_sha(tmp_path):
    async def main():
        plan = {"run-tests.sh": [failing("t.py::a"), failing("t.py::a"), "pass"]}
        h = stale_harness(tmp_path, plan, StubBaseline(make_result("pass")))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.main_merges == [h.checks.pushed], "the second failure on the same main sha does not merge again"
        assert len(steps(rec, "Coder")) == 2  # the second failure takes the normal fail edge
        await h.rt.stop()

    run(main())


def test_failures_that_also_fail_on_main_are_not_a_stale_branch(tmp_path):
    async def main():
        plan = {"run-tests.sh": [failing("t.py::a"), "pass"]}
        h = stale_harness(tmp_path, plan, StubBaseline(failing("t.py::a")))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.main_merges == []
        # #383: ids that fail on the base too pass the Tests step as `preexisting`: no second Coder run
        assert len(steps(rec, "Coder")) == 1 and steps(rec, "Run tests")[0].failure_category == "preexisting"
        await h.rt.stop()

    run(main())


def test_a_real_environment_failure_still_asks(tmp_path):
    async def main():
        plan = {"run-tests.sh": [failing("t.py::a")]}
        h = stale_harness(tmp_path, plan, StubBaseline(make_result("env")))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.main_merges == [] and rec.status == "waiting"
        assert steps(rec, "Environment problem")[0].review.kind == "environment"
        await h.rt.stop()

    run(main())


def test_an_environment_answer_with_a_note_starts_a_coder_round(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "pass"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.answer_review(n, AnswerReviewRequest(note="the lock file is stale: run uv sync"))
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coders = steps(rec, "Coder")
        assert len(coders) == 2
        assert "the lock file is stale: run uv sync" in (h.paths.step_dir(str(n), 1, coders[1].id) / "prompt.md").read_text()
        await h.rt.stop()

    run(main())


def test_an_environment_answer_with_a_note_reruns_the_check_when_the_coder_has_no_way_back_to_it(tmp_path):
    from mifal.workflows import WorkflowStore

    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "pass"]})
        store = WorkflowStore(h.project)
        graph = store.latest("default").graph.model_copy(deep=True)
        coder = next(n for n in graph.nodes if n.name == "Coder").model_copy(update={"id": "fixer", "name": "Fixer"})
        graph.nodes.append(coder)  # a Coder with no outgoing edge: it can never lead back to Run tests
        next(e for e in graph.edges if e.id == "e_tests_code").target = "fixer"
        store.set_active("default", store.publish("default", graph).version)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.answer_review(n, AnswerReviewRequest(note="the lock file is stale: run uv sync"))
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert steps(rec, "Fixer") == [] and len(steps(rec, "Coder")) == 1
        assert len(steps(rec, "Run tests")) == 2 and steps(rec, "Run tests")[-1].status == "succeeded"
        await h.rt.stop()

    run(main())
