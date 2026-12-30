"""#1526: in an autonomous umbrella a work ticket runs only what it needs. The steps that wait for the gate are skipped
with "At the gate", the tests are the ones near the change (or the umbrella's list), and the PR merges into the shared
branch without GitHub's checks (docs/autonomous-umbrella.md). Real git with a bare origin, FakeGitHub, scripted agents;
nothing waits on a clock."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import test_local_tests as tl
from engine_stubs import Harness
from test_local_tests import CapturingBaseline, check_calls, coder, merge_switch  # noqa: F401  (merge_switch: fixture)
from test_phase6_runtime import Checks, make_result, steps
from test_stacked_runs import make as stacked_make
from test_umbrella_integration import BRANCH, UMBRELLA

from mifal import features, merge_manager, merge_store
from mifal.home import open_home
from mifal.runtime import autonomous_steps, integration, local_tests, umbrella_contract
from mifal.runtime.ports import GhCheck
from mifal.schemas import AgentNode, CheckNode, MergeRules, WorkflowGraph
from mifal.util import atomic_write
from mifal.workflows import WorkflowStore, _dump, version_file_name

GATE = autonomous_steps.AT_THE_GATE


# ---- the table of defaults (pure) ------------------------------------------------------------------------------


def agent(file: str, role_in_graph: bool = True, **kw: Any) -> AgentNode:
    return AgentNode(id=f"n_{file}", type="agent", name=file, position={"x": 0, "y": 0}, agent=file, **kw)  # type: ignore[arg-type]


def check(kind: str | None, **kw: Any) -> CheckNode:
    return CheckNode(id=f"c_{kind}", type="check", name=str(kind), position={"x": 0, "y": 0}, check_kind=kind, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize("file,place", [
    ("agent-reviewer.md", "ticket"), ("agent-security.md", "ticket"), ("agent-migration.md", "ticket"),
    ("agent-ui.md", "gate"), ("agent-ux.md", "gate"), ("agent-ui-ux.md", "gate"), ("agent-docs.md", "gate"),
    ("agent-spec.md", "gate"), ("agent-my-own-reviewer.md", "ticket"),  # a reviewer nobody knows runs in the ticket
])
def test_a_reviewer_runs_where_the_table_says(file, place):
    assert autonomous_steps.place_of(agent(file), "reviewer") == place


@pytest.mark.parametrize("kind,place", [
    ("lint", "ticket"), ("typecheck", "ticket"), ("build", "ticket"), ("test", "ticket"), ("net", "ticket"),
    ("net_first", "ticket"), (None, "ticket"), ("ci", "gate"), ("contract", "gate"),
])
def test_a_check_runs_where_the_table_says(kind, place):
    assert autonomous_steps.place_of(check(kind)) == place


def test_the_setting_of_a_step_wins_both_ways_and_a_coder_ignores_it():
    assert autonomous_steps.place_of(agent("agent-ui.md", in_autonomous="ticket"), "reviewer") == "ticket"
    assert autonomous_steps.place_of(agent("agent-reviewer.md", in_autonomous="gate"), "reviewer") == "gate"
    assert autonomous_steps.place_of(check("ci", in_autonomous="ticket")) == "ticket"
    assert autonomous_steps.place_of(check("lint", in_autonomous="gate")) == "gate"
    assert autonomous_steps.place_of(agent("agent-coder.md", in_autonomous="gate"), "coder") == "ticket"


def test_the_steps_kept_for_the_gate_of_the_dev_template(tmp_path):
    h = Harness(tmp_path)
    graph = WorkflowStore(h.project).version("default", 1).graph
    kept = [n.name for n in autonomous_steps.kept_for_gate(h.project, graph)]
    assert kept == ["Contract tests", "UI review", "UX review", "Docs review", "Spec review"]
    ui = next(n for n in graph.nodes if n.name == "UI review")
    ui.in_autonomous = "ticket"
    assert "UI review" not in [n.name for n in autonomous_steps.kept_for_gate(h.project, graph)]


def test_a_workflow_file_without_the_field_loads_with_the_default(tmp_path):
    h = Harness(tmp_path)
    graph = WorkflowStore(h.project).version("default", 1).graph
    assert all(getattr(n, "in_autonomous", None) is None for n in graph.nodes)
    again = WorkflowGraph.model_validate(graph.model_dump(mode="json", exclude={"nodes": {"__all__": {"in_autonomous"}}}))
    assert [type(n) for n in again.nodes] == [type(n) for n in graph.nodes]


# ---- the umbrella's state (pure) -------------------------------------------------------------------------------


def locked(tests):
    """The lock of an umbrella whose contract is locked (#1527): the `tests` list sits in the locked contract. It is stored in
    the `umbrella_contract:<n>` row, as `umbrella_contract.update` does (`store_lock`)."""
    return {"lock": {"commit": "abc", "contract": {"promises": [], "tests": tests}, "files": {}}}


def store_lock(engine, umbrella: int, lock: dict[str, Any]) -> None:
    umbrella_contract.update(engine, umbrella, lambda d: d.update(lock))


def test_the_test_list_drops_what_is_not_a_path_list_and_a_command(tmp_path):
    h = Harness(tmp_path)
    assert integration.test_list(h.engine, 7) == []  # nothing stored: empty until the contract is locked
    store_lock(h.engine, 7, locked([
        {"paths": ["server/**"], "run": " cd server && uv run pytest "},
        {"paths": [], "run": "x"}, {"paths": ["a"], "run": ""}, {"paths": "a", "run": "x"}, {"run": "x"}, "text",
        {"paths": ["web/**", 3], "run": "y"},
    ]))
    assert integration.test_list(h.engine, 7) == [(["server/**"], "cd server && uv run pytest")]
    store_lock(h.engine, 8, locked("all of them"))
    assert integration.test_list(h.engine, 8) == []


def test_only_the_children_of_an_autonomous_umbrella_are_work_tickets(tmp_path):
    from sqlmodel import Session

    from mifal.db import IssueRow

    h = Harness(tmp_path)
    with Session(h.engine) as s:
        for n, parent in ((1, None), (2, 1), (3, 4), (4, None)):
            s.add(IssueRow(number=n, parent=parent, title=f"#{n}", state="open"))
        s.commit()
    integration.save_state(h.engine, 1, {"mode": "integrated", "autonomous": True})
    integration.save_state(h.engine, 4, {"mode": "integrated"})  # "Run as one" without the flag
    assert integration.autonomous_umbrella(h.engine, 2) == 1
    assert integration.autonomous_umbrella(h.engine, 1) is None  # the umbrella's own runs skip nothing
    assert integration.autonomous_umbrella(h.engine, 3) is None
    assert integration.autonomous_umbrella(h.engine, 9) is None


# ---- the list and the plan (pure) ------------------------------------------------------------------------------


def test_a_file_that_matches_the_list_runs_its_command_once_in_list_order():
    entries = [(["server/**"], "cd server && uv run pytest"), (["web/**"], "cd web && npm test"),
               (["server/src/**"], "cd server && uv run pytest")]
    got = local_tests.match_list(entries, ["web/src/a.ts", "server/src/x.py", "server/src/y.py", "docs/a.md"])
    assert got.runs == ["cd server && uv run pytest", "cd web && npm test"]
    assert got.matched == ["server/src/x.py", "server/src/y.py", "web/src/a.ts"] and got.left == ["docs/a.md"]
    assert local_tests.match_list(entries, None).runs == []  # unknown files match nothing


def test_the_listed_commands_go_first_and_a_command_that_starts_with_a_bracket_is_valid_bash():
    match = local_tests.ListMatch(["(cd server && uv run pytest)", "make unit"], ["a", "b"], [])
    plan = local_tests.with_listed(local_tests.LocalPlan("none"), match, None)
    assert plan.mode == "narrowed" and plan.listed == ("( (cd server && uv run pytest) )", "(make unit)")
    assert plan.env_cmd == "( (cd server && uv run pytest) ) && (make unit)"
    assert plan.note == "Ran the listed commands for 2 changed files"
    picked = local_tests.LocalPlan("narrowed", env_cmd="(cd web && npm test -- src/a.test.ts)", tests=["web/src/a.test.ts"])
    both = local_tests.with_listed(picked, local_tests.ListMatch(["make unit"], ["a"], ["web/src/a.ts"]), None)
    assert both.env_cmd == "(make unit) && (cd web && npm test -- src/a.test.ts)" and both.tests == ["web/src/a.test.ts"]


def test_what_the_list_leaves_and_cannot_be_picked_runs_the_whole_command_after_it():
    rest = local_tests.LocalPlan("everything", reason="the test command cannot be narrowed")
    plan = local_tests.with_listed(rest, local_tests.ListMatch(["make unit"], ["a"], ["b"]), "uv run pytest -q")
    assert plan.env_cmd.startswith("(make unit) && ") and "pytest" in plan.env_cmd and plan.mode == "narrowed"


def test_the_note_of_a_work_ticket_says_where_the_rest_runs():
    plan = local_tests.LocalPlan("narrowed", env_cmd="x", note="Ran 2 test files near the change; CI runs the full suite")
    assert local_tests.at_the_gate(plan).note == "Ran 2 test files near the change; all tests run at the gate"
    plain = local_tests.LocalPlan("none", note="No test files changed")
    assert local_tests.at_the_gate(plain) is plain


# ---- a work ticket in a run ------------------------------------------------------------------------------------


def set_place(h: Harness, node_name: str, value: str | None) -> None:
    """Version 1 of the workflow with `in_autonomous` set on one node (before the runtime reads it)."""
    store = WorkflowStore(h.project)
    version = store.version("default", 1)
    for node in version.graph.nodes:
        if node.name == node_name:
            node.in_autonomous = value  # type: ignore[union-attr]
    atomic_write(store._versions_dir("default") / version_file_name(1), _dump(version.model_dump(mode="json")))  # noqa: SLF001


def seen(h: Harness, number: int) -> dict[str, tuple[str, str]]:
    return {s.node_name: (s.status, s.summary or "") for s in h.record(number).steps}


async def work_ticket(h: Harness, extra: dict[str, Any] | None = None, autonomous: bool = True) -> int:
    """The umbrella #1 with one sub-ticket, switched to "Run as one" (with the flag), then run to the end."""
    home = open_home()
    object.__setattr__(h.project, "home", home.root)
    features.set_feature(home, "mifal-167-umbrellas", "on", by="test")
    umbrella = h.issue("Umbrella", labels=())
    sub = h.issue("Work")
    h.gh.set_sub_issues(umbrella, [sub])
    await h.rt.pause()
    await h.rt.start()
    await h.rt.sync_now()
    await integration.switch(h.rt, umbrella, "test", extra={"autonomous": True} if autonomous else None)
    if extra:  # the lock #1527 takes: it lives in the umbrella_contract row, not in the umbrella's mode
        store_lock(h.engine, umbrella, extra)
    await h.rt.resume()
    await h.run_to_idle()
    return sub


def test_the_ui_review_is_skipped_at_the_gate_and_the_code_review_runs(tmp_path):
    async def main() -> None:
        h = stacked_make(tmp_path, stack=False)
        sub = await work_ticket(h)
        got = seen(h, sub)
        assert got["UI review"] == ("skipped", GATE) and got["UX review"] == ("skipped", GATE)
        assert got["Docs review"] == ("skipped", GATE) and got["Spec review"] == ("skipped", GATE)
        assert got["Code review"][0] == "succeeded" and got["Security review"][0] == "succeeded"
        assert got["Contract tests"] == ("skipped", GATE)
        assert GATE not in got["Lint"][1] and GATE not in got["Run tests"][1]  # they are the ticket's own
        rec = h.record(sub)
        assert rec.status == "succeeded"
        pr = h.gh.find_pr(f"mifal/issue-{sub}")
        assert pr is not None and pr.base == BRANCH and not pr.draft
        await h.rt.stop()

    asyncio.run(main())


def test_after_the_setting_changes_the_ui_review_runs_in_the_ticket(tmp_path):
    async def main() -> None:
        h = stacked_make(tmp_path, stack=False)
        set_place(h, "UI review", "ticket")
        set_place(h, "Code review", "gate")
        sub = await work_ticket(h)
        got = seen(h, sub)
        assert got["UI review"][0] == "succeeded"
        assert got["Code review"] == ("skipped", GATE)
        await h.rt.stop()

    asyncio.run(main())


def test_without_the_flag_no_step_waits_for_the_gate(tmp_path):
    async def main() -> None:
        h = stacked_make(tmp_path, stack=False)
        sub = await work_ticket(h, autonomous=False)
        got = seen(h, sub)
        assert integration.autonomous_umbrella(h.engine, sub) is None
        assert all(GATE not in summary for _, summary in got.values())
        assert got["UI review"][0] == "succeeded"
        await h.rt.stop()

    asyncio.run(main())


def test_a_ci_step_set_to_the_gate_is_skipped_and_the_pr_still_opens(tmp_path):
    async def main() -> None:
        h = stacked_make(tmp_path, stack=False)
        store = WorkflowStore(h.project)
        version = store.version("default", 1)
        node = next(n for n in version.graph.nodes if n.name == "Contract tests")
        node.check_kind = "ci"  # the same place in the graph, GitHub's checks instead of the contract
        node.name = "GitHub checks"
        atomic_write(store._versions_dir("default") / version_file_name(1), _dump(version.model_dump(mode="json")))  # noqa: SLF001
        sub = await work_ticket(h)
        got = seen(h, sub)
        assert got["GitHub checks"] == ("skipped", GATE)
        pr = h.gh.find_pr(f"mifal/issue-{sub}")
        assert h.record(sub).status == "succeeded" and pr is not None and not pr.draft
        await h.rt.stop()

    asyncio.run(main())


# ---- the tests of a work ticket --------------------------------------------------------------------------------


async def picked(tmp_path: Path, edits: list[tuple[str, str]], extra: dict[str, Any] | None = None, *,
                 settings: dict[str, Any] | None = None, **kw: Any) -> tuple[Harness, int]:
    """A repo with tests, no CI at all and `local_tests: everything`; its work ticket makes `edits`."""
    h = tl.make(tmp_path, [coder(*edits)], setting="everything", ci=False, **kw)
    if settings:
        from mifal.schemas import RepoSettings
        from mifal.settings import save_repo_settings

        save_repo_settings(h.project, RepoSettings.model_validate({"local_tests": "everything", **settings}))
    sub = await work_ticket(h, extra)
    return h, sub


def test_in_a_repo_without_github_checks_a_small_change_runs_only_its_picked_tests(tmp_path):
    async def main() -> None:
        h, sub = await picked(tmp_path, [("server/src/app/mod.py", "X = 2\n")])
        (call, *_) = check_calls(h)
        assert call.env["MIFAL_TEST_CMD"] == f"(cd server && {tl.PYTEST} tests/test_mod.py -m \"not perf\")"
        summary = steps(h.record(sub), "Run tests")[0].summary
        assert summary.endswith("Ran 1 test file near the change; all tests run at the gate"), summary
        await h.rt.stop()

    asyncio.run(main())


def test_the_same_change_outside_an_umbrella_still_runs_everything_without_github_checks(tmp_path):
    async def main() -> None:
        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", ci=False)
        await tl.run(h)
        assert "MIFAL_TEST_CMD" not in check_calls(h)[0].env
        await h.rt.stop()

    asyncio.run(main())


def test_with_the_tests_in_github_a_work_ticket_still_runs_its_picked_tests(tmp_path):
    async def main() -> None:
        h, sub = await picked(tmp_path, [("server/src/app/mod.py", "X = 2\n")], settings={"tests_in": "ci"})
        (call, *_) = check_calls(h)
        assert "tests/test_mod.py" in call.env["MIFAL_TEST_CMD"]
        assert steps(h.record(sub), "Run tests")[0].status == "succeeded"
        await h.rt.stop()

    asyncio.run(main())


def test_a_command_that_cannot_be_narrowed_runs_whole(tmp_path):
    async def main() -> None:
        h, sub = await picked(tmp_path, [("server/src/app/mod.py", "X = 2\n")], command="make test")
        (call, *_) = check_calls(h)
        assert "MIFAL_TEST_CMD" not in call.env
        assert "the test command cannot be narrowed" in steps(h.record(sub), "Run tests")[0].summary
        await h.rt.stop()

    asyncio.run(main())


def test_an_own_test_command_in_the_repo_env_still_wins(tmp_path, monkeypatch):
    async def main() -> None:
        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", ci=False)
        monkeypatch.setattr("mifal.runtime.executor.load_allowed_env", lambda project: {"MIFAL_TEST_CMD": "make mine"})
        h.rt = h.make_runtime()
        h.rt._baseline = tl.StubBaseline()
        await work_ticket(h, locked([{"paths": ["server/**"], "run": "make listed"}]))
        assert check_calls(h)[0].env["MIFAL_TEST_CMD"] == "make mine"
        await h.rt.stop()

    asyncio.run(main())


LISTED = locked([{"paths": ["server/**"], "run": "cd server && uv run pytest -q tests/test_x.py"}])


def test_a_file_that_matches_the_list_runs_that_command(tmp_path):
    async def main() -> None:
        h, sub = await picked(tmp_path, [("server/src/app/mod.py", "X = 2\n")], LISTED)
        (call, *_) = check_calls(h)
        assert call.env["MIFAL_TEST_CMD"] == "(cd server && uv run pytest -q tests/test_x.py)"  # only the list: nothing is left
        summary = steps(h.record(sub), "Run tests")[0].summary
        assert summary.endswith("Ran the listed command for 1 changed file"), summary
        await h.rt.stop()

    asyncio.run(main())


def test_the_files_the_list_does_not_match_are_picked(tmp_path):
    async def main() -> None:
        h, sub = await picked(tmp_path, [("server/src/app/mod.py", "X = 2\n"), ("web/src/a.ts", "export const a = 2\n")],
                              LISTED)
        (call, *_) = check_calls(h)
        assert call.env["MIFAL_TEST_CMD"] == (
            "(cd server && uv run pytest -q tests/test_x.py) && (cd web && npm test -- src/a.test.ts)")
        assert "MIFAL_SELECTED_TESTS" not in call.env  # the map does not take part when the list matched
        await h.rt.stop()

    asyncio.run(main())


def test_an_empty_list_changes_nothing(tmp_path):
    async def main() -> None:
        h, sub = await picked(tmp_path, [("server/src/app/mod.py", "X = 2\n")], locked([]))
        assert check_calls(h)[0].env["MIFAL_TEST_CMD"] == f"(cd server && {tl.PYTEST} tests/test_mod.py -m \"not perf\")"
        await h.rt.stop()

    asyncio.run(main())


def test_the_baseline_keeps_the_listed_command_in_front(tmp_path):
    async def main() -> None:
        base = CapturingBaseline()
        output = "boom: nothing here names a test"

        class FailOnce(Checks):
            async def run(self, req):
                self.calls.append(req)
                if req.script.name == "run-tests.sh" and len([c for c in self.calls if c.script.name == "run-tests.sh"]) == 1:
                    res = make_result("fail")
                    res.details["output_tail"] = output
                    return res
                return make_result("pass")

        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), attempt=1),
                               coder(("server/src/app/mod.py", "X = 3\n"), attempt=2)],
                    setting="everything", ci=False, baseline=base)
        h.checks = FailOnce()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await work_ticket(h, LISTED)
        assert base.envs and base.envs[0]["MIFAL_TEST_CMD"] == "(cd server && uv run pytest -q tests/test_x.py)"
        await h.rt.stop()

    asyncio.run(main())


# ---- the merge into the shared branch --------------------------------------------------------------------------


def sub_pr(h: Harness, number: int) -> tuple[int, str]:
    pr = h.gh.find_pr(f"mifal/issue-{number}")
    assert pr is not None
    return pr.number, h.gh.get_pr(pr.number).head_sha


def decide(h: Harness, number: int, pr: int, *, stage: bool = False) -> Any:
    seq = h.record(number).seq
    merge_manager.record_verified_sha(h.project, h.engine, number, seq, h.gh.get_pr(pr).head_sha)  # the run's own commit
    outcome, _ = merge_manager._decide(  # noqa: SLF001
        h.gh, h.engine, MergeRules(), number, pr, seq, "low", project=h.project, stage=stage,
    )
    return outcome


async def autonomous_pair(tmp_path: Path, **kw: Any) -> tuple[Harness, int, int]:
    h = stacked_make(tmp_path, stack=False, **kw)
    a = await work_ticket(h)
    return h, a, UMBRELLA


@pytest.mark.parametrize("state", ["pending", "failure"])
def test_a_work_pr_merges_into_the_shared_branch_while_the_github_checks_run_or_failed(tmp_path, state):
    async def main() -> None:
        h, sub, _ = await autonomous_pair(tmp_path)
        pr, sha = sub_pr(h, sub)
        h.gh.set_checks(h.gh.get_ref_sha("main"), [GhCheck(name="test", state="success")])  # the repo has CI
        h.gh.set_checks(sha, [GhCheck(name="test", state=state)])  # type: ignore[arg-type]
        with h.gh._mutate() as s:  # noqa: SLF001
            s.pr_checks[str(pr)] = "unstable"  # GitHub: the checks have not finished or failed
        stage = decide(h, sub, pr, stage=True)
        assert stage.outcome == "merging" and "without waiting for the GitHub checks" in stage.detail
        out = decide(h, sub, pr)
        assert out.outcome == "merged", out
        assert h.gh.get_pr(pr).state == "merged"
        await h.rt.stop()

    asyncio.run(main())


def test_the_same_pr_without_the_flag_waits_for_the_checks(tmp_path):
    async def main() -> None:
        h = stacked_make(tmp_path, stack=False)
        sub = await work_ticket(h, autonomous=False)
        pr, sha = sub_pr(h, sub)
        h.gh.set_checks(h.gh.get_ref_sha("main"), [GhCheck(name="test", state="success")])
        h.gh.set_checks(sha, [GhCheck(name="test", state="pending")])
        with h.gh._mutate() as s:  # noqa: SLF001
            s.pr_checks[str(pr)] = "unstable"
        out = decide(h, sub, pr)
        assert out.outcome == "pending" and "Waiting for CI" in out.detail
        assert h.gh.get_pr(pr).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_the_final_pr_still_waits_for_the_github_checks(tmp_path):
    async def main() -> None:
        h, sub, umbrella = await autonomous_pair(tmp_path)
        pr, _ = sub_pr(h, sub)
        assert decide(h, sub, pr).outcome == "merged"  # the work PR is in the shared branch
        h.rt.index.set_pr_state(sub, pr, "merged", "2026-12-27T00:00:00+00:00")
        flag = integration.state(h.engine, umbrella)  # the gate (#1532) ends in `your_turn`; here the owner has approved: `merging`
        integration.save_state(h.engine, umbrella, {**flag, "autonomous": False})
        assert await integration.advance(h.rt, umbrella) == "merging"
        integration.save_state(h.engine, umbrella, {**integration.state(h.engine, umbrella), "autonomous": True})
        final = h.gh.find_pr(BRANCH)
        assert final is not None and final.base == "main"
        sha = h.gh.get_pr(final.number).head_sha
        h.gh.set_checks(sha, [GhCheck(name="test", state="pending")])
        with h.gh._mutate() as s:  # noqa: SLF001
            s.pr_checks[str(final.number)] = "unstable"
        assert integration.autonomous_umbrella(h.engine, umbrella) is None  # the final PR is the umbrella's, not a work PR
        seq = h.record(umbrella).seq
        merge_store.write_mark(h.engine, umbrella, final.number, seq, sha)  # the owner's mark: only the checks are left
        out = merge_manager._decide(  # noqa: SLF001
            h.gh, h.engine, MergeRules(), umbrella, final.number, seq, "low", project=h.project,
        )[0]
        assert out.outcome == "pending" and "Waiting for CI: test" in out.detail
        assert h.gh.get_pr(final.number).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_a_work_pr_with_a_branch_rule_that_blocks_it_still_waits(tmp_path):
    async def main() -> None:
        h, sub, _ = await autonomous_pair(tmp_path)
        pr, _ = sub_pr(h, sub)
        with h.gh._mutate() as s:  # noqa: SLF001
            s.pr_checks[str(pr)] = "blocked"  # GitHub's own rule: it would refuse the merge anyway
        out = decide(h, sub, pr)
        assert out.outcome == "blocked" and h.gh.get_pr(pr).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_the_list_of_a_real_locked_contract_is_the_umbrellas_test_list(tmp_path, monkeypatch):
    """#1527 locks the contract.yaml; its `tests:` rows are what the tests step reads (not a hand-made state)."""
    import sys

    from test_umbrella_contract_run import started, take_lock

    async def main() -> None:
        h, out, _, worktree = await started(tmp_path, monkeypatch)
        assert integration.test_list(h.engine, out.umbrella) == []  # no lock yet
        assert take_lock(h, out, worktree)
        assert integration.test_list(h.engine, out.umbrella) == [
            (["tests/**"], f"{sys.executable} -m pytest -p no:cacheprovider -q")]
        await h.rt.stop()

    asyncio.run(main())


# ---- a listed command is never narrowed or swapped away --------------------------------------------------------

TWO = locked([{"paths": ["server/**"], "run": "make first"}, {"paths": ["server/**"], "run": "make second"}])
PY_A, PY_B = "uv run pytest -q tests/test_a.py", "uv run pytest -q tests/test_b.py"
TWO_PY = locked([{"paths": ["server/**"], "run": PY_A}, {"paths": ["server/**"], "run": PY_B}])
TWO_CMD = "(make first) && (make second)"


async def spy_envs(h: Harness) -> list[dict[str, str]]:
    envs: list[dict[str, str]] = []
    original = h.checks.run

    async def spy(req):  # the request is reused between runs: keep a copy of each env
        if req.script.name == "run-tests.sh":
            envs.append(dict(req.env))
        return await original(req)

    h.checks.run = spy  # type: ignore[method-assign]
    return envs


def red(command: str) -> Any:
    from mifal.schemas import CheckRunResult

    return CheckRunResult(status="fail", summary="Tests failed (exit code 1)", exit_code=1, duration_ms=1, category="code",
                          failed_tests=["tests/test_x.py::test_t"], details={"command": command, "output_tail": "1 failed"})


def test_a_flaky_failure_in_a_listed_command_reruns_the_whole_list(tmp_path, monkeypatch):
    async def main() -> None:
        def known(engine, ids):
            return list(ids)

        monkeypatch.setattr("mifal.flaky.known_flaky", known)
        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", ci=False,
                    plan_checks={"run-tests.sh": [red("make first"), "pass"]})
        envs = await spy_envs(h)
        await work_ticket(h, TWO)
        assert len(envs) == 2, "the known flaky failure was not rerun"
        assert envs[0]["MIFAL_TEST_CMD"] == TWO_CMD
        assert envs[1]["MIFAL_TEST_CMD"] == TWO_CMD  # not narrowed to the failed id: `make second` runs in the rerun too
        await h.rt.stop()

    asyncio.run(main())


def test_exit_code_five_in_a_listed_command_does_not_swap_the_list_for_the_repos_command(tmp_path):
    async def main() -> None:
        from test_local_tests import ran_nothing_result

        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", ci=False,
                    plan_checks={"run-tests.sh": [ran_nothing_result(f"({PY_A}) && ({PY_B})"), "pass"]})
        envs = await spy_envs(h)
        await work_ticket(h, TWO_PY)
        assert len(envs) == 2
        again = envs[1]["MIFAL_TEST_CMD"]
        assert "tests/test_a.py" in again and "tests/test_b.py" in again  # the listed commands run again, each tolerating "no test"
        assert "npm test" not in again and "$MIFAL_NO_TEST_FILE" in again
        await h.rt.stop()

    asyncio.run(main())


# ---- red only on other tickets' tests: the listed chain is the command that ran ---------------------------------


def _left_out_run(monkeypatch, first: str, second: str):
    from types import SimpleNamespace

    from mifal.runtime import executor

    monkeypatch.setattr(executor.RunExecutor, "_left_out_promises",
                        lambda self: [SimpleNamespace(check="tests/test_other.py::test_x", id="C2")])
    red_first = "(printf 'FAILED tests/test_other.py::test_x\\n'; exit 1)"
    lock = locked([{"paths": ["server/**"], "run": first.replace("RED", red_first)},
                   {"paths": ["server/**"], "run": second}])
    result = red("x")
    result.failed_tests = None  # the ids come from the output, as for a real script
    result.details["output_tail"] = "FAILED tests/test_other.py::test_x\n1 failed"
    return lock, result


def test_a_listed_chain_red_only_on_a_left_out_test_runs_its_later_commands_before_it_passes(tmp_path, monkeypatch):
    async def main() -> None:
        lock, result = _left_out_run(monkeypatch, "RED", "echo second > ran-second.txt")
        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", ci=False,
                    plan_checks={"run-tests.sh": [result, "pass"]})
        sub = await work_ticket(h, lock)
        step = steps(h.record(sub), "Run tests")[0]
        assert step.status == "succeeded", step.summary
        assert "left out" in step.summary
        assert (h.rt.paths.worktree(str(sub)) / "ran-second.txt").is_file()  # the later listed command really ran
        await h.rt.stop()

    asyncio.run(main())


def test_a_listed_chain_whose_later_command_is_red_on_its_own_test_still_fails(tmp_path, monkeypatch):
    async def main() -> None:
        lock, result = _left_out_run(monkeypatch, "RED", "(printf 'FAILED tests/test_mine.py::test_y\\n'; exit 1)")
        h = tl.make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", ci=False,
                    plan_checks={"run-tests.sh": [result]})
        sub = await work_ticket(h, lock)
        assert steps(h.record(sub), "Run tests")[0].status == "failed"
        await h.rt.stop()

    asyncio.run(main())


def test_a_failing_listed_test_is_not_hidden_by_a_rest_that_is_not_a_plain_chain(tmp_path):
    import subprocess

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "pytest").write_text("#!/bin/sh\nexit 1\n")  # the listed test fails
    (bin_dir / "npm").write_text("#!/bin/sh\nexit 0\n")  # the rest of the command passes
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    rest = local_tests.LocalPlan("everything", reason="the test command cannot be narrowed")
    plan = local_tests.with_listed(rest, local_tests.ListMatch(["pytest tests/a.py"], ["a"], ["b"]), "pytest; npm test")
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
    done = subprocess.run(["bash", "-c", plan.env_cmd], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode != 0, plan.env_cmd
    # a rest with a comment still closes its bracket
    commented = local_tests.with_listed(local_tests.LocalPlan("narrowed", env_cmd="pytest # all\nnpm test"),
                                        local_tests.ListMatch(["pytest tests/a.py"], ["a"], []), None)
    assert subprocess.run(["bash", "-n", "-c", commented.env_cmd], capture_output=True).returncode == 0


def test_a_plain_chain_after_the_listed_commands_stays_as_it_is_and_the_note_says_when_nothing_else_ran():
    rest = local_tests.LocalPlan("everything", reason="the test command cannot be narrowed")
    chain = local_tests.with_listed(rest, local_tests.ListMatch(["make unit"], ["a"], ["b"]), "a && b")
    assert chain.env_cmd == "(make unit) && a && b"
    nothing = local_tests.with_listed(rest, local_tests.ListMatch(["make unit"], ["a"], ["b"]), None)
    assert nothing.env_cmd == "(make unit)" and "the rest runs everything" not in nothing.note
    assert "no other test ran: the repo has no test command" in nothing.note
