"""The `ci` check node, "GitHub CI" (#393): push, wait for the checks, route pass and fail by edges. Fake GitHub, no real waits."""

from __future__ import annotations

import asyncio
import json

import pytest
from engine_stubs import Harness, wait_for
from timing import StillClock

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
def still_clock(monkeypatch) -> StillClock:
    """The CI step polls with no real wait on a clock that stands still: `wait_max_min`, "no CI started" and the wait after
    a re-run pass only after `still_clock.go()`."""
    clock = StillClock()
    monkeypatch.setattr(ci_node, "_clock", clock.monotonic)
    monkeypatch.setattr(ci_node, "_sleep", clock.sleep)
    return clock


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
        assert join.outcome == "pass" and "8 of 8 approved" in join.summary  # seven reviewers and the CI step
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
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            # the Coder fixed it: a new commit, a new head, and a new CI run on it (#520)
            checks(h, "fixed0001", server="success")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", None)))
            h.gh.set_head_sha(pr.number, "fixed0001")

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


VITEST_LINE = ("2026-12-14T10:46:36.7910832Z \x1b[41m\x1b[1m FAIL \x1b[22m\x1b[49m src/lib/no-info-title.test.ts"
               "\x1b[2m > \x1b[22mno informational title=\x1b[2m > \x1b[22mevery native title repeats an aria-label")
VITEST_ID = "src/lib/no-info-title.test.ts > no informational title= > every native title repeats an aria-label"


def _web_only_failure(tmp_path, clock: StillClock, log: str):
    """A red `web` job with no `server-junit` artifact (the server shards were skipped): the job log is all there is."""
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, web="failure")
            h.gh.set_run_log(RUN, log)
            failed = lambda: any(s.outcome == "fail" for s in ci_steps(h, n))  # noqa: E731
            await wait_for(lambda: failed() or h.gh.state.reruns)  # a job that failed with no named test is re-run first
            clock.go(minutes=5)  # past the wait for the re-run to show
            await wait_for(failed)
            checks(h, "fixed0001", web="success")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        first = ci_steps(h, n)[0]
        result = json.loads((h.paths.step_dir(str(n), 1, first.id) / "result.json").read_text())
        await h.rt.stop()
        return result

    return run(main())


def test_a_web_only_vitest_failure_reaches_the_coder_with_the_test_id_and_an_excerpt(tmp_path, still_clock):
    log = f"2026-12-14T10:46:30.0000000Z > vitest run\n{VITEST_LINE}\n2026-12-14T10:46:37.0000000Z ##[error]Process completed with exit code 1.\n"
    result = _web_only_failure(tmp_path, still_clock, log)
    details = result.get("details", result)
    assert [f["test"] for f in details["failing"]] == [VITEST_ID]
    assert "no-info-title" in details["failing"][0]["message"]
    assert details["excerpt"].strip() and "2026-12-14T" not in details["excerpt"]


def test_a_failed_job_whose_log_names_no_test_still_gives_an_excerpt(tmp_path, still_clock):
    log = "2026-12-14T10:46:30.0000000Z building\n2026-12-14T10:46:37.0000000Z ##[error]Process completed with exit code 2.\n"
    result = _web_only_failure(tmp_path, still_clock, log)
    details = result.get("details", result)
    assert details["failing"] == []
    assert "Process completed with exit code 2" in details["excerpt"]


def _no_change_coder(h: Harness) -> None:
    """The Coder looks at the CI failure and changes nothing (the fake PR keeps its head)."""
    h.responses.insert(0, {"match": {"role": "coder", "attempt": 2}, "edits": [], "text": "It does not reproduce."})


def test_a_failure_the_coder_did_not_change_is_rerun_on_the_same_head_and_the_flake_is_recorded(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        _no_change_coder(h)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            sha = pr.head_sha
            checks(h, sha, server="failure")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", "boom")))
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            assert h.gh.state.reruns == []  # the first red on a head goes to the Coder
            await wait_for(lambda: h.gh.state.reruns)  # the second CI step re-runs the same head
            assert h.gh.state.reruns == [RUN]
            checks(h, sha, server="pending")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", None)))
            await asyncio.sleep(0.05)
            h.gh.set_check_state(sha, "server", "success")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first, second = ci_steps(h, n)[:2]
        assert first.outcome == "fail" and second.outcome == "pass" and second.ci_reran
        assert h.gh.state.reruns == [RUN]
        row = flaky.get(h.engine, "tests/test_a.py::test_race")
        assert any(o["source"] == "pr" for o in flaky.occurrences(row))
        await h.rt.stop()

    run(main())


def test_a_failure_that_stays_red_after_the_rerun_stops_the_run_naming_the_head(tmp_path, still_clock):
    async def main():
        h = ci_harness(tmp_path)
        _no_change_coder(h)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="failure")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", "boom")))
            still_clock.go()  # past the wait for the re-run to show

        await finish(h, n, driver())
        rec = h.record(n)
        sha = h.gh.state.prs[0].head_sha
        assert rec.status == "failed" and rec.error.reason == "step_error", rec.error
        assert rec.error.message == f"CI failed on {sha[:7]} and the Coder found nothing to change twice: re-run CI or look at it"
        assert h.gh.state.reruns == [RUN]
        assert len(ci_steps(h, n)) == 2  # the red round, then the step that re-ran and stopped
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


def test_an_infrastructure_failure_is_rerun_once_and_a_second_red_fails_the_step(tmp_path, still_clock):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            sha = pr.head_sha
            checks(h, sha, server="failure")  # no JUnit report, no failed test in the log: setup, timeout or runner
            await wait_for(lambda: h.gh.state.reruns)
            still_clock.go(minutes=5)  # still red once the wait for the re-run to show is over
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


def test_ci_that_never_starts_fails_with_the_reason_and_the_fix_rounds_run_out(tmp_path, still_clock):
    still_clock.go()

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


def test_ci_that_no_workflow_covers_fails_after_the_short_wait_with_the_reason(tmp_path, monkeypatch, still_clock):
    """#954: the workflows run for PRs to `release` only: the step fails as an environment failure after the no-checks wait."""
    from mifal.runtime import ci_triggers

    monkeypatch.setattr(
        ci_triggers, "pr_workflows", lambda d: [ci_triggers.PrTrigger("ci.yml", branches=("release",))],
    )
    still_clock.go()

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle(60)
        (first, *_) = ci_steps(h, n)
        assert first.outcome == "fail" and first.failure_category == "environment"
        assert first.summary.startswith("No CI started on ")
        assert ": `ci.yml` runs on pull requests to `release` only; this PR targets `main`" in first.summary
        assert "within" not in first.summary  # it did not wait for the full deadline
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


# ---- GitHub does not answer (#467) -------------------------------------------------------------------------------

TIMEOUT = "GitHub request timed out after 60s (GET repos/acme/widgets/commits/abc/status)"


@pytest.fixture
def no_sleeps(monkeypatch):
    """The retry waits of the CI step and of the PR opening cost no time; the waits are recorded."""
    from mifal.runtime import deliver

    waits: list[float] = []

    async def sleep(s: float) -> None:
        waits.append(s)
        await asyncio.sleep(0)

    monkeypatch.setattr(deliver, "_sleep", sleep)
    return waits


def test_is_transient_reads_the_message_of_the_error():
    from mifal.runtime.ports import GitHubError, GitHubRateLimited, is_transient

    for text in (TIMEOUT, "GitHub request failed (connection reset)", "GitHub returned HTTP 502 for GET x: Bad Gateway",
                 "GitHub returned HTTP 503 for GET x: Service Unavailable"):
        assert is_transient(GitHubError(text)), text
    for text in ("GitHub returned HTTP 401: not logged in", "GitHub returned HTTP 403 for GET x: Forbidden",
                 "GitHub returned HTTP 404 for pull request #3: Not Found", "GitHub returned HTTP 422 for POST pulls: no"):
        assert not is_transient(GitHubError(text)), text
    assert not is_transient(GitHubRateLimited("API rate limit exceeded"))
    assert not is_transient(ValueError(TIMEOUT))


def test_list_checks_that_times_out_twice_then_answers_passes_the_step(tmp_path):
    from mifal.runtime.ports import GitHubError

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success")
            h.gh.fail_next("list_checks", GitHubError(TIMEOUT), times=2)

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        (ci,) = ci_steps(h, n)
        assert ci.outcome == "pass"
        infos = [e for e in h.events(n) if e["message"] == "GitHub did not answer: retrying"]
        assert len(infos) == 1 and infos[0]["type"] == "info"
        await h.rt.stop()

    run(main())


def test_list_checks_that_keeps_timing_out_fails_the_step_with_the_count(tmp_path):
    from mifal.runtime.ports import GitHubError

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        h.gh.fail_next("list_checks", GitHubError(TIMEOUT), times=1000)
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "github_error"
        assert "GitHub did not answer 5 times in a row" in rec.error.message and "timed out" in rec.error.message
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("text", [
    "GitHub returned HTTP 403 for GET commits/x/status: Resource not accessible by integration",
    "GitHub returned HTTP 422 for GET commits/x/status: Validation Failed",
    "GitHub returned HTTP 404 for pull request #1: Not Found",
])
def test_an_error_that_will_not_heal_fails_at_once_with_githubs_text(tmp_path, text):
    from mifal.runtime.ports import GitHubError

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        # the Spec review reads list_checks too (phone-audit result, #1351) and swallows its own failure: fail every call
        h.gh.fail_next("list_checks", GitHubError(text), times=1000)
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "github_error"
        assert text in rec.error.message and "did not answer" not in rec.error.message
        assert not [e for e in h.events(n) if e["message"] == "GitHub did not answer: retrying"]
        await h.rt.stop()

    run(main())


def test_a_rate_limit_waits_for_its_reset_and_does_not_count(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from mifal.runtime.ports import GitHubRateLimited

    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(s: float) -> None:
        waits.append(s)
        await real_sleep(0)

    monkeypatch.setattr(ci_node, "_sleep", sleep)

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success")
            reset = datetime.now(timezone.utc) + timedelta(seconds=30)
            h.gh.fail_next("list_checks", GitHubRateLimited("API rate limit exceeded", reset), times=8)

        await finish(h, n, driver())
        assert h.record(n).status == "succeeded"
        assert any(25 <= w <= 40 for w in waits)  # waited for the reset, more than five times
        await h.rt.stop()

    run(main())


def test_a_create_pr_that_timed_out_after_github_made_the_pr_finds_it_again(tmp_path, no_sleeps):
    from mifal.runtime.ports import GitHubError

    async def main():
        h = ci_harness(tmp_path)
        h.gh.fail_next("create_pr", GitHubError(TIMEOUT), times=1, after=True)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len(h.gh.state.prs) == 1 and rec.pr is not None and rec.pr.number == h.gh.state.prs[0].number
        await h.rt.stop()

    run(main())


def test_a_find_pr_that_times_out_once_is_tried_again(tmp_path, no_sleeps):
    from mifal.runtime.ports import GitHubError

    async def main():
        h = ci_harness(tmp_path)
        h.gh.fail_next("find_pr", GitHubError("GitHub returned HTTP 502 for GET pulls: Bad Gateway"), times=1)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success")

        await finish(h, n, driver())
        assert h.record(n).status == "succeeded" and len(h.gh.state.prs) == 1 and no_sleeps
        await h.rt.stop()

    run(main())


def test_a_resume_after_github_error_in_the_ci_step_continues_there_on_the_same_pr(tmp_path):
    from mifal.runtime.ports import GitHubError

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        h.gh.fail_next("list_checks", GitHubError(TIMEOUT), times=1000)
        await h.run_to_idle(60)
        first = h.record(n)
        assert first.status == "failed" and first.error.reason == "github_error"
        pr_before, head_before = first.pr, h.gh.state.prs[0].head_sha
        # CI runs in parallel with the reviewers, so reviewers still unfinished when CI failed
        # legitimately run again under new step ids. Resume only carries over the finished steps
        # before the failed one; compare against exactly those.
        failed = next(s for s in first.steps if s.id == first.error.step)
        steps_before = [
            s.id for s in first.steps if s.node_type == "agent" and s.status == "succeeded" and s.index < failed.index
        ]
        planners_before = [s.id for s in first.steps if s.id in steps_before and s.role == "planner"]
        assert steps_before and planners_before

        h.gh._faults.clear()
        await h.rt.retry_issue(n, "resume")

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success")

        await finish(h, n, driver())
        second = h.record(n)
        assert second.status == "succeeded", second.error
        assert second.resume_of is not None and second.resume_of.seq == first.seq
        assert second.resume_of.from_step == first.error.step
        assert second.pr == pr_before and len(h.gh.state.prs) == 1 and h.gh.state.prs[0].head_sha == head_before
        assert [s.id for s in second.steps if s.node_type == "agent"][: len(steps_before)] == steps_before
        assert [s.id for s in second.steps if s.role == "planner"] == planners_before
        await h.rt.stop()

    run(main())


def test_a_branch_upload_that_failed_on_the_network_is_tried_again_but_a_rejected_one_is_not(no_sleeps):
    from pathlib import Path
    from types import SimpleNamespace

    from mifal.runtime import deliver
    from mifal.runtime.deliver import RunFailure
    from mifal.runtime.ports import GitError

    class Git:
        def __init__(self, errors):
            self.errors, self.uploads = list(errors), 0

        def fetch(self, branch): ...

        def rev_parse(self, ref, cwd=None):
            return "abc1234567"

        def push(self, worktree, branch, force_with_lease=True):
            self.uploads += 1
            if self.errors:
                raise GitError(self.errors.pop(0))

    def go(git):
        env = SimpleNamespace(git=git, emit=lambda *a, **k: None)
        return asyncio.run(deliver.push_branch(env, Path("."), "b"))

    flaky = Git(["Could not resolve host: github.com", "unable to access: Operation timed out"])
    assert go(flaky)[1] == "abc1234567" and flaky.uploads == 3 and len(no_sleeps) == 2

    rejected = Git(["! [rejected] b -> b (non-fast-forward)"])
    with pytest.raises(RunFailure):
        go(rejected)
    assert rejected.uploads == 1

    down = Git(["Connection reset by peer"] * 5)
    with pytest.raises(RunFailure):
        go(down)
    assert down.uploads == 3


def test_a_ci_repo_skips_the_tests_but_waits_for_ci_and_the_pr_is_ready_after_green_ci_and_the_reviews(tmp_path):
    """#854: `tests_in: ci` skips the Tests node (guard tests only) but the run waits for CI, as in a local repo."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    async def main():
        h = ci_harness(tmp_path)
        save_repo_settings(h.project, RepoSettings(tests_in="ci"))
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            assert pr.draft  # still a draft while CI runs
            checks(h, pr.head_sha, server="success", lint="success")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        tests = next(s for s in rec.steps if s.check_kind == "test")
        assert (tests.outcome, tests.summary) == ("pass", "Tests run in CI")
        (ci,) = ci_steps(h, n)
        assert ci.outcome == "pass" and ci.summary.startswith("CI passed on ") and ci.ci_heads
        assert any(s.node_name == "Lint" or s.check_kind == "lint" for s in rec.steps)
        pr = h.gh.state.prs[0]
        # the merge turn of an up-to-date PR sees CI green on this exact head, so it merges with no new CI wait
        assert mm.ci_passed_on(h.project, h.engine, n, rec.seq, pr.head_sha)
        assert not pr.draft and "## Steps" in pr.body  # ready after green CI and the reviews
        await h.rt.stop()

    run(main())


def test_a_ci_repo_waits_for_every_job_then_sends_all_failing_tests_to_the_coder_in_one_round(tmp_path):
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    async def main():
        h = ci_harness(tmp_path)
        save_repo_settings(h.project, RepoSettings(tests_in="ci"))
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            sha = pr.head_sha
            checks(h, sha, server="failure", web="pending")  # one job failed early, another still runs
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", "assert 1 == 2")))
            await wait_for(lambda: (s := ci_steps(h, n)) and s[0].ci_checks == [1, 2] and s[0])
            assert [s for s in h.record(n).steps if s.role == "coder"][1:] == []  # no Coder round until all settle
            assert not any(s.outcome == "fail" for s in ci_steps(h, n))
            h.gh.set_check_state(sha, "web", "failure")
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            checks(h, "fixed0001", server="success", web="success")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", None)))
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = ci_steps(h, n)[0]
        assert first.outcome == "fail" and "tests/test_a.py::test_x" in first.summary
        coders = [s for s in rec.steps if s.role == "coder"]
        assert len(coders) == 2  # one fix round for the whole red CI
        assert not h.gh.state.prs[0].draft
        await h.rt.stop()

    run(main())


# ---- #1481: a failed phone audit is a failed test, the Coder gets it, and fixing starts as soon as a review blocks ----------

PHONE_LINE = (
    'Error: /r/:repo/w/:workflow | iphone-open | dark | open-failed: [Run sheet of a card with a run] nothing matching '
    '[data-testid="run-sheet"] opened: locator.waitFor: Timeout 5000ms exceeded.'
)
PHONE_ID = "/r/:repo/w/:workflow | iphone-open | dark | open-failed"
WEBKIT_2 = "phone-audit-run (webkit 2)"


def coder_prompts(h: Harness, n: int) -> list[str]:
    return [(h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text() for s in h.record(n).steps if s.role == "coder"]


def test_a_failed_phone_audit_is_a_failed_test_with_no_rerun_and_the_coder_gets_page_size_theme_message_and_command(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success", **{WEBKIT_2: "failure", "phone-audit": "failure"})
            h.gh.set_run_log(RUN, f"2026-12-25T10:46:36.7910832Z {PHONE_LINE}\n2026-12-25T10:46:37.0000000Z ##[error]Process completed with exit code 1.\n")
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            checks(h, "fixed0001", server="success")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = ci_steps(h, n)[0]
        assert first.outcome == "fail" and not first.ci_reran
        assert f"{PHONE_ID}: [Run sheet of a card with a run] nothing matching" in first.summary  # page, size, theme, rule, message
        assert "no test failed" not in first.summary
        assert h.gh.state.reruns == []  # a failed test is not a runner problem
        result = json.loads((h.paths.step_dir(str(n), 1, first.id) / "result.json").read_text())
        (failing,) = result["details"]["failing"]
        assert failing["test"] == PHONE_ID and "Run sheet of a card with a run" in failing["message"]
        assert "PHONE_AUDIT_SIZES=iphone-open" in failing["command"] and "--project=phone-audit-webkit" in failing["command"]
        prompt = coder_prompts(h, n)[1]
        assert "## CI failures" in prompt and PHONE_ID in prompt and 'data-testid="run-sheet"' in prompt
        assert "PHONE_AUDIT_ROUTES='/r/:repo/w/:workflow' PHONE_AUDIT_SIZES=iphone-open PHONE_AUDIT_THEMES=dark" in prompt
        assert rec.ci_open == []  # CI passed on the new version: nothing stays open
        await h.rt.stop()

    run(main())


def test_a_failed_job_with_nothing_readable_says_so_with_the_last_lines_and_the_same_failure_on_a_new_version_is_not_re_run(tmp_path, still_clock):
    log = "2026-12-25T10:00:00Z building\n2026-12-25T10:00:01Z the runner lost its connection at step 14\n2026-12-25T10:00:02Z ##[error]The operation was canceled 4821.\n"

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="failure")
            h.gh.set_run_log(RUN, log)
            await wait_for(lambda: h.gh.state.reruns)  # nothing readable on a new head: re-run once
            still_clock.go(minutes=5)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            still_clock.go(minutes=0)
            # the Coder pushed a new version: the same failure again (the number in the error line differs)
            h.gh.set_run_log(RUN, log.replace("4821", "4977"))
            checks(h, "fixed0001", server="failure")
            h.gh.set_head_sha(pr.number, "fixed0001")
            await wait_for(lambda: sum(1 for s in ci_steps(h, n) if s.outcome == "fail") >= 2)
            checks(h, "fixed0002", server="success")
            h.gh.set_head_sha(pr.number, "fixed0002")

        await finish(h, n, driver())
        rec = h.record(n)
        first, second = [s for s in ci_steps(h, n) if s.outcome == "fail"][:2]
        assert "No failing test could be read from the log of server" in first.summary
        assert "the runner lost its connection at step 14" in first.summary and "2026-12-25" not in first.summary
        assert first.ci_reran and h.gh.state.reruns == [RUN]  # only the first version was re-run
        assert not second.ci_reran
        assert "The same failure as on" in second.summary and "not flaky and not a runner problem" in second.summary
        assert rec.status == "succeeded", rec.error
        await h.rt.stop()

    run(main())


def test_a_known_flaky_test_that_fails_again_on_a_new_version_is_not_called_flaky(tmp_path, still_clock):
    async def main():
        h = ci_harness(tmp_path)
        flaky.record_flake(h.engine, "tests/test_a.py::test_race", pr=3, head="old", run_url="u", source="retry")
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="failure")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", "boom")))
            await wait_for(lambda: h.gh.state.reruns)  # known flaky: re-run once on this version
            still_clock.go(minutes=5)  # still red once the wait for the re-run to show is over
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            still_clock.go(minutes=0)
            checks(h, "fixed0001", server="failure")
            h.gh.set_head_sha(pr.number, "fixed0001")
            await wait_for(lambda: sum(1 for s in ci_steps(h, n) if s.outcome == "fail") >= 2)
            checks(h, "fixed0002", server="success")
            h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_race", None)))
            h.gh.set_head_sha(pr.number, "fixed0002")

        await finish(h, n, driver())
        second = [s for s in ci_steps(h, n) if s.outcome == "fail"][1]
        assert "The same failure as on" in second.summary and not second.ci_reran
        assert h.gh.state.reruns == [RUN]
        await h.rt.stop()

    run(main())


def test_a_wait_that_runs_out_after_a_rerun_lists_what_failed_before_what_still_runs_and_why_it_was_re_run(tmp_path, still_clock):
    log = "2026-12-25T10:00:02Z ##[error]The runner lost its connection.\n"

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="failure", web="success")
            h.gh.set_run_log(RUN, log)
            await wait_for(lambda: h.gh.state.reruns)
            checks(h, pr.head_sha, server="pending", web="pending")  # the re-run started
            still_clock.go()
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            still_clock.go(minutes=0)
            checks(h, "fixed0001", server="success", web="success")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        first = ci_steps(h, n)[0]
        assert "CI did not finish on" in first.summary and "Failed before: server" in first.summary
        assert "Still running: server, web" in first.summary
        assert "failed jobs were re-run once (no failing test could be read from server)" in first.summary
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def blocking_ci_harness(tmp_path, response) -> Harness:
    return ci_harness(tmp_path, responses=[response])


def test_a_blocking_review_starts_the_coder_while_ci_still_runs_and_a_failure_ci_already_has_goes_with_it(tmp_path):
    from engine_stubs import reviewer

    async def main():
        h = blocking_ci_harness(tmp_path, reviewer("Code review", attempt=1))
        await h.rt.start()
        n = h.issue()
        seen: dict[str, str] = {}

        async def driver():
            pr = await pr_of(h)
            # the audit job is red, the server shards are still running: the reviewers are done and one of them blocks
            checks(h, pr.head_sha, server="pending", **{WEBKIT_2: "failure"})
            h.gh.set_run_log(RUN, f"2026-12-25T10:46:36Z {PHONE_LINE}\n")
            early = await wait_for(lambda: next((s for s in ci_steps(h, n) if s.ci_early), None))
            seen["summary"] = early.summary
            checks(h, "fixed0001", server="success")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        early = ci_steps(h, n)[0]
        assert early.ci_early and early.status == "skipped" and early.outcome == "pass"
        assert seen["summary"].startswith("Not waited for: the reviews already ask for changes (1 blocking finding from ")
        assert h.gh.state.reruns == [] and not early.ci_reran
        prompt = coder_prompts(h, n)[1]
        assert "Code review found a problem" in prompt  # the finding that started the round
        assert "## CI failures" in prompt and PHONE_ID in prompt and "PHONE_AUDIT_SIZES=iphone-open" in prompt
        assert rec.ci_open == []  # green on the new version
        await h.rt.stop()

    run(main())


def test_only_should_fix_findings_do_not_end_the_wait_for_ci(tmp_path, monkeypatch):
    from test_findings_check import rule

    async def main():
        h = blocking_ci_harness(tmp_path, rule("Security review", "should_fix", "Rename it"))
        calls: list[tuple[bool, str | None]] = []
        original = ci_node._early_reason

        def watching(ex, step):
            out = original(ex, step)
            done = sum(1 for s in ex.record.steps if s.role == "reviewer" and s.status == "succeeded") >= 7
            calls.append((done, out))
            return out

        monkeypatch.setattr(ci_node, "_early_reason", watching)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="pending")
            await wait_for(lambda: sum(1 for done, _ in calls if done) >= 3)  # the reviewers are done and CI is still pending
            assert all(out is None for _, out in calls)
            assert not any(s.ci_early for s in ci_steps(h, n))
            checks(h, h.gh.state.prs[0].head_sha, server="success")

        await finish(h, n, driver())
        first = ci_steps(h, n)[0]
        assert not first.ci_early and first.summary.startswith("CI passed on ")
        await h.rt.stop()

    run(main())


def test_a_blocking_finding_the_check_does_not_confirm_still_waits_for_ci_before_the_run_goes_on(tmp_path):
    from test_findings_check import rule

    async def main():
        h = blocking_ci_harness(tmp_path, rule("Security review", "blocking", "Phantom [fake:check:not_confirmed]"))
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="pending")
            early = await wait_for(lambda: next((s for s in ci_steps(h, n) if s.ci_early and s.outcome), None))  # the outcome is set after the step's clean-up
            assert early.outcome == "pass"
            second = await wait_for(lambda: next((s for s in ci_steps(h, n) if not s.ci_early), None))  # queued again by the join
            assert second.status == "running"  # it waits: the PR is not marked done on an early pass
            checks(h, pr.head_sha, server="success")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        steps = ci_steps(h, n)
        assert [s.ci_early for s in steps] == [True, False] and steps[1].summary.startswith("CI passed on ")
        assert not [s for s in rec.steps if s.role == "coder" and s.index > 1 and s.attempt > 1]  # no fix round, no loop
        assert not mm.ci_passed_on(h.project, h.engine, n, 1, steps[0].ci_heads[-1]) or steps[1].outcome == "pass"
        await h.rt.stop()

    run(main())


def _early_ex(statuses: dict[str, str], blocking_for: set[str], arrived_all: bool = True):
    """A run with a CI step, a join and one reviewer per entry of `statuses` (their status), all after the Coder's step."""
    from types import SimpleNamespace

    from mifal.schemas import Finding, JoinNode, StepRecord

    ci = StepRecord(id="09-ci", index=9, node_id="ci", node_type="check", node_name="CI", check_kind="ci", status="running")
    steps = [StepRecord(id="03-coder", index=3, node_id="coder", node_type="agent", node_name="Coder", role="coder", status="succeeded")]
    for i, (node, status) in enumerate(statuses.items()):
        steps.append(StepRecord(id=f"0{i + 4}-{node}", index=4 + i, node_id=node, node_type="agent", node_name=node, role="reviewer", status=status))
    steps.append(ci)
    edge = lambda src, tgt, out="pass": SimpleNamespace(source=src, target=tgt, outcome=out)  # noqa: E731
    join = JoinNode(id="join", type="join", name="Join", position={"x": 0, "y": 0})
    graph = SimpleNamespace(
        out={"ci": [edge("ci", "join")]}, into={"join": [edge(n, "join") for n in [*statuses, "ci"]]}, nodes={"join": join},
    )
    arrived = [s.id for s in steps if s.role == "reviewer"] if arrived_all else []
    record = SimpleNamespace(steps=steps, kind="ticket", joins={"join": SimpleNamespace(arrived=arrived)}, accepted_findings=[])
    verdicts = {s.id: SimpleNamespace(findings=[Finding(severity="blocking", summary="Broken")] if s.node_id in blocking_for else [])
                for s in steps if s.status == "succeeded" and s.role == "reviewer"}
    return SimpleNamespace(record=record, graph=graph, _load_verdict=lambda s: verdicts.get(s.id)), ci


def test_a_skipped_reviewer_is_done_and_the_blocking_finding_of_another_still_ends_the_wait_early():
    ex, ci = _early_ex({"code": "succeeded", "migration": "skipped", "ui": "skipped"}, blocking_for={"code"})
    reason = ci_node._early_reason(ex, ci)
    assert reason == "1 blocking finding from 1 reviewer"  # only the reviewer that ran is counted


def test_only_skipped_reviewers_or_a_reviewer_not_arrived_keep_the_wait():
    ex, ci = _early_ex({"code": "skipped", "ui": "skipped"}, blocking_for=set())
    assert ci_node._early_reason(ex, ci) is None  # nothing blocks
    ex, ci = _early_ex({"code": "succeeded", "ui": "skipped"}, blocking_for={"code"}, arrived_all=False)
    assert ci_node._early_reason(ex, ci) is None  # the join has not seen them yet
    ex, ci = _early_ex({"code": "succeeded", "ui": "running"}, blocking_for={"code"})
    assert ci_node._early_reason(ex, ci) is None  # one is still working
