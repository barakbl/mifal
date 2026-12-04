"""The `ci` check node, "GitHub CI" (#393): push, wait for the checks, route pass and fail by edges. Fake GitHub, no real waits."""

from __future__ import annotations

import asyncio
import time

import pytest
from engine_stubs import Harness, wait_for

from mifal import flaky
from mifal import merge_manager as mm
from mifal.profile import migrate_ci_node
from mifal.runtime import ci_node
from mifal.runtime.ports import GhCheck
from mifal.schemas import CheckNode, MergeOutcome, WorkflowGraph
from mifal.templates import add_ci_node
from mifal.workflows import WorkflowStore

RUN = 77
URL = f"https://github.com/acme/widgets/actions/runs/{RUN}/job/1"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def fast_waits(monkeypatch):
    monkeypatch.setattr(mm, "_WAIT_INTERVAL_S", 0.01)
    monkeypatch.setattr(ci_node, "_SYNC_S", 0.0)
    # an accelerated clock: one minute of `wait_max_min` is a few milliseconds
    monkeypatch.setattr(ci_node, "_clock", lambda: time.monotonic() * 5000)


def xml(*cases: tuple[str, str, str | None]) -> str:
    """JUnit text: (classname, name, failure message or None)."""
    body = ""
    for cls, name, fail in cases:
        inner = f'<failure message="{fail}">E   {fail}</failure>' if fail else ""
        body += f'<testcase classname="{cls}" name="{name}">{inner}</testcase>'
    return f"<testsuites><testsuite>{body}</testsuite></testsuites>"


def ci_harness(tmp_path, **kw) -> Harness:
    h = Harness(tmp_path, **kw)
    store = WorkflowStore(h.project)
    graph = add_ci_node(store.latest("default").graph)
    assert graph is not None
    store.set_active("default", store.publish("default", graph, note="ci").version)
    return h


def checks(h: Harness, sha: str, **states: str) -> None:
    h.gh.set_checks(sha, [GhCheck(name=n, state=s, url=URL) for n, s in states.items()])  # type: ignore[arg-type]


def ci_steps(h: Harness, n: int):
    try:
        return [s for s in h.record(n).steps if s.check_kind == "ci"]
    except (OSError, ValueError, IndexError):
        return []


async def pr_of(h: Harness):
    return await wait_for(lambda: h.gh.state.prs[0] if h.gh.state.prs else None)


async def finish(h: Harness, n: int, driver) -> None:
    task = asyncio.create_task(driver)
    await h.run_to_idle(60)
    await asyncio.wait_for(task, 30)
    assert task.exception() is None


def test_green_ci_passes_and_done_marks_the_draft_ready_without_a_second_push(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            assert pr.draft  # opened as a draft by the CI step
            sha = pr.head_sha
            checks(h, sha, server="pending", lint="success", web="pending")
            step = await wait_for(lambda: (s := ci_steps(h, n)) and s[0].summary.endswith("1 of 3 done") and s[0])
            assert step.summary == f"Waiting for CI on {sha[:7]}: 1 of 3 done" and step.ci_checks == [1, 3]
            h.gh.set_check_state(sha, "server", "success")
            h.gh.set_check_state(sha, "web", "success")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        (ci,) = ci_steps(h, n)
        assert ci.outcome == "pass" and ci.summary.startswith("CI passed on ") and ci.ci_heads
        join = next(s for s in rec.steps if s.node_type == "join")
        assert join.outcome == "pass" and "7 of 7 approved" in join.summary  # six reviewers and the CI step
        assert [e["type"] for e in h.events(n)].count("git.push") == 1  # Done did not push again
        pr = h.gh.state.prs[0]
        assert not pr.draft and "## Steps" in pr.body  # ready, with the body of the finished run
        assert len(h.gh.state.prs) == 1
        await h.rt.stop()

    run(main())


def test_a_red_test_that_is_not_flaky_goes_to_the_coder_with_the_ids_and_messages(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            sha = pr.head_sha
            checks(h, sha, server="failure")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", "assert 1 == 2")))
            await wait_for(lambda: len(ci_steps(h, n)) >= 2)  # the Coder fixed it and CI runs again
            checks(h, sha, server="success")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", None)))

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first, second = ci_steps(h, n)[:2]
        assert first.outcome == "fail" and first.summary == f"CI failed on {first.ci_heads[-1][:7]}: tests/test_a.py::test_x"
        assert second.outcome == "pass"
        result = (h.paths.step_dir(str(n), 1, first.id) / "result.json").read_text()
        assert "assert 1 == 2" in result
        coder = [s for s in rec.steps if s.role == "coder"][1]
        prompt = (h.paths.step_dir(str(n), 1, coder.id) / "prompt.md").read_text()
        assert "CI failed on" in prompt and "tests/test_a.py::test_x" in prompt and "assert 1 == 2" in prompt
        assert h.gh.state.reruns == []  # a test that is not known flaky is not re-run
        kept = [x for x in rec.steps if x.node_name == "Code review"][1]  # a round caused only by CI keeps the approvals
        assert kept.status == "skipped" and kept.summary == "Approved in round 1"
        assert rec.steps[-1].node_name == "Done"
        await h.rt.stop()

    run(main())


def test_a_known_flaky_failure_is_rerun_once_and_the_flake_is_recorded(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        flaky.record_flake(h.engine, "tests/test_a.py::test_race", pr=1, head="old", run_url="", source="retry")
        await h.rt.start()
        n = h.issue()
        h.gh.state.rerun_error = "GitHub returned HTTP 403: This workflow is already running"

        async def driver():
            pr = await pr_of(h)
            sha = pr.head_sha
            checks(h, sha, server="pending", lint="success")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", "boom")))
            await asyncio.sleep(0.2)
            assert h.gh.state.reruns == []  # not while a check is pending
            h.gh.set_check_state(sha, "server", "failure")
            await wait_for(lambda: h.gh.state.reruns)  # the 403 was retried, not counted
            assert h.gh.state.reruns == [RUN]
            checks(h, sha, server="pending", lint="success")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", None)))
            await asyncio.sleep(0.05)
            h.gh.set_check_state(sha, "server", "success")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        (ci,) = ci_steps(h, n)
        assert ci.outcome == "pass" and ci.ci_reran and "after re-running" in ci.summary
        assert ci.ci_flaky == ["tests/test_a.py::test_race"]
        row = flaky.get(h.engine, "tests/test_a.py::test_race")
        assert any(o["source"] == "pr" for o in flaky.occurrences(row))
        assert h.gh.state.reruns == [RUN]
        await h.rt.stop()

    run(main())


def test_an_infrastructure_failure_is_rerun_once_and_a_second_red_fails_the_step(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            sha = pr.head_sha
            checks(h, sha, server="failure")  # no JUnit report, no failed test in the log: setup, timeout or runner
            await wait_for(lambda: h.gh.state.reruns)
            await asyncio.sleep(0.2)  # still red after the re-run
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            checks(h, sha, server="success")

        await finish(h, n, driver())
        rec = h.record(n)
        first = ci_steps(h, n)[0]
        assert first.outcome == "fail" and first.ci_reran and "failed jobs: server" in first.summary
        assert h.gh.state.reruns == [RUN]  # once per head
        assert rec.status == "succeeded", rec.error
        await h.rt.stop()

    run(main())


def test_ci_that_never_starts_fails_with_the_reason_and_the_fix_rounds_run_out(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "retries_exhausted"
        steps = ci_steps(h, n)
        assert len(steps) == 4 and all(s.outcome == "fail" for s in steps)  # the first round and three fix rounds
        assert steps[0].summary.startswith("No CI check started on ") and "within" in steps[0].summary
        assert rec.error.step == steps[-1].id
        await h.rt.stop()

    run(main())


def test_a_new_commit_on_the_pr_while_ci_waits_fails_the_step(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="pending")
            await wait_for(lambda: any(x.summary.startswith("Waiting for CI on") for x in ci_steps(h, n)))
            h.gh.set_head_sha(pr.number, "feedface" + "0" * 32)  # a person pushed
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            h.gh.set_head_sha(pr.number, pr.head_sha)
            checks(h, pr.head_sha, server="success")

        await finish(h, n, driver())
        first = ci_steps(h, n)[0]
        assert first.outcome == "fail" and "A new commit feedfac arrived" in first.summary
        await h.rt.stop()

    run(main())


def test_a_ci_step_takes_no_cpu_slot():
    from mifal.runtime.check_slots import UNSLOTTED_KINDS

    assert "ci" in UNSLOTTED_KINDS


def test_the_ci_node_validates_and_round_trips_through_the_graph_schema(tmp_path):
    h = ci_harness(tmp_path)
    graph = WorkflowStore(h.project).latest("default").graph
    node = next(n for n in graph.nodes if isinstance(n, CheckNode) and n.check_kind == "ci")
    assert node.name == "GitHub CI" and node.rerun_flaky is True and node.wait_max_min is None
    node.wait_max_min = 45
    node.rerun_flaky = False
    again = WorkflowGraph.model_validate(graph.model_dump(mode="json"))
    back = next(n for n in again.nodes if n.id == node.id)
    assert (back.wait_max_min, back.rerun_flaky, back.check_kind) == (45, False, "ci")
    edges = {(e.source, e.target, e.outcome) for e in again.edges}
    assert {("n_tests", "n_ci", "pass"), ("n_ci", "n_join", "pass"), ("n_ci", "n_code", "fail")} <= edges
    assert add_ci_node(again) is None  # idempotent


def test_the_migration_adds_the_node_only_to_a_repo_with_ci_on_pull_requests(tmp_path):
    h = Harness(tmp_path)
    store = WorkflowStore(h.project)
    assert migrate_ci_node(h.project, store) == []  # no CI: the default workflow keeps today's graph
    assert not any(n.check_kind == "ci" for n in store.latest("default").graph.nodes if isinstance(n, CheckNode))
    wf = h.root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text("on:\n  pull_request:\n  push:\n    branches: [main]\njobs: {}\n")
    notes = migrate_ci_node(h.project, store)
    assert len(notes) == 1 and "(active)" in notes[0]
    meta = store.meta("default")
    graph = store.active("default").graph
    assert meta.active_version == 2 and any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in graph.nodes)
    assert any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in store.latest("default").graph.nodes)
    assert not any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in store.version("default", 1).graph.nodes)
    assert migrate_ci_node(h.project, store) == []  # once


def test_the_seeded_default_workflow_has_the_node_only_with_ci(tmp_path):
    from mifal.initialize import seed_repo
    from mifal.config import load_project

    root = tmp_path / "ci"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("on: [pull_request]\njobs: {}\n")
    other = tmp_path / "plain"
    other.mkdir()
    for path, expected in ((root, True), (other, False)):
        seed_repo(load_project(path))
        graph = WorkflowStore(load_project(path)).latest("default").graph
        assert any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in graph.nodes) is expected


def test_a_head_whose_ci_passed_is_not_checks_not_passing_while_its_checks_run_again(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    pr = h.gh.create_pr("mifal/issue-5", "main", "t", "b")
    out = MergeOutcome(number=5, pr=pr.number, outcome="checks", detail="CI failed: server.")
    h.gh.set_checks(pr.head_sha, [GhCheck(name="server", state="pending", url=URL)])
    monkeypatch.setattr(mm, "ci_passed_on", lambda *a: True)
    got = mm._rerunning_after_ci(h.gh, h.project, h.engine, 5, pr.number, 1, out)
    assert got.outcome == "pending" and "server" in got.detail
    h.gh.set_checks(pr.head_sha, [GhCheck(name="server", state="failure", url=URL)])
    assert mm._rerunning_after_ci(h.gh, h.project, h.engine, 5, pr.number, 1, out).outcome == "checks"  # red: as today
    monkeypatch.setattr(mm, "ci_passed_on", lambda *a: False)
    h.gh.set_checks(pr.head_sha, [GhCheck(name="server", state="pending", url=URL)])
    assert mm._rerunning_after_ci(h.gh, h.project, h.engine, 5, pr.number, 1, out).outcome == "checks"


def test_the_board_card_says_how_many_checks_are_done(tmp_path):
    from mifal.board import _ci_line
    from mifal.schemas import StepRecord

    step = StepRecord(id="09-github-ci", index=9, node_id="n_ci", node_type="check", node_name="GitHub CI", check_kind="ci")
    assert _ci_line(step) == "Waiting for CI to start"
    step.ci_checks = [3, 8]
    assert _ci_line(step) == "Waiting for CI, 3 of 8"
    step.ci_reran = True
    assert _ci_line(step) == "Waiting for CI, 3 of 8 · re-ran the failed jobs"
