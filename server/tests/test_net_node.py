"""Issue #693: the Safety net check and Net first steps in a dev run (docs/safety-net.md)."""

from __future__ import annotations

import asyncio
import json

from engine_stubs import Harness, sh
from test_issue_changes import PAD

from mifal.runtime import deliver, net_node
from mifal.schemas import NetLoopState, NetView, StopStatus

APP = 'from fastapi import FastAPI\napp = FastAPI()\n\n@app.get("/items")\ndef items(): ...\n'
APP2 = APP + '\n@app.get("/more")\ndef more(): ...\n'
ITEMS_SPEC = "// @surface:http_route:/items\nimport { test } from '@playwright/test';\n"
MORE_SPEC = "// @surface:http_route:/more\nimport { test } from '@playwright/test';\n"


def run(coro):
    return asyncio.run(coro)


def plan(**extra) -> dict:
    out = {"plan_md": "## Brief" + PAD, "risk": {"level": "low", "note": ""}, "next": "code", **extra}
    return {"match": {"role": "planner"}, "structured": out}


def coder(*edits: dict) -> dict:
    return {"match": {"role": "coder"}, "text": "Done.", "edits": list(edits)}


def edit(path: str, content: str) -> dict:
    return {"path": path, "content": content}


def with_net(h: Harness, *, approved: bool = True) -> None:
    """A repo with a source file, one scenario and (when `approved`) an approved net, all in the base commit."""
    (h.root / "src").mkdir()
    (h.root / "src" / "app.py").write_text(APP)
    (h.root / "e2e" / "net").mkdir(parents=True)
    (h.root / "e2e" / "net" / "items.spec.ts").write_text(ITEMS_SPEC)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", "net", cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)
    if approved:
        write_net(h, 900, scope="repo")


def write_net(h: Harness, issue: int, *, scope: str, area: str = "", targets_met: bool = False) -> None:
    d = h.project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{issue}.json").write_text(NetView(issue=issue, state="approved", scope=scope, area=area).model_dump_json())  # type: ignore[arg-type]
    if targets_met:
        (d / f"{issue}.loop.json").write_text(NetLoopState(issue=issue, stop=StopStatus(state="targets_met")).model_dump_json())


def fake_harness(monkeypatch, code: int = 0, output: str = ""):
    calls: list[list[str]] = []

    async def run_harness(command, worktree, files):
        calls.append(files)
        return code, output

    monkeypatch.setattr(net_node, "run_harness", run_harness)
    return calls


def step_of(h, n, kind):
    return next(s for s in h.record(n).steps if s.check_kind == kind)


def details(h, n, step) -> dict:
    return json.loads((h.paths.step_dir(str(n), 1, step.id) / "result.json").read_text())["details"]


async def finished(h, n):
    await h.rt.start()
    await h.run_to_idle()
    return h.record(n)


def test_the_steps_sit_between_the_planner_and_coder_and_after_contract_tests(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("src/a.py", "a\n"))])
        n = h.issue()
        rec = await finished(h, n)
        names = [x.split("-", 1)[1] for x in h.step_names(rec)]
        assert names.index("Planner") < names.index("Net first") < names.index("Coder")
        assert names.index("Contract tests") < names.index("Safety net check") < names.index("Code review")
        assert step_of(h, n, "net").summary == "Skipped: this repo has no approved safety net"
        assert step_of(h, n, "net_first").summary == "Skipped: this is not a refactor ticket"
        await h.rt.stop()

    run(main())


def test_a_passing_check_lists_the_scenarios_it_ran(tmp_path, monkeypatch):
    calls = fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("src/app.py", APP2), edit("e2e/net/more.spec.ts", MORE_SPEC))])
        with_net(h)
        n = h.issue()
        rec = await finished(h, n)
        assert rec.status == "succeeded", rec.error
        step = step_of(h, n, "net")
        assert step.summary == "2 scenarios passed"
        assert details(h, n, step)["affected"] == ["items.spec.ts", "more.spec.ts"]
        assert calls == [["e2e/net/items.spec.ts", "e2e/net/more.spec.ts"]]
        await h.rt.stop()

    run(main())


def test_a_broken_scenario_goes_back_to_the_coder(tmp_path, monkeypatch):
    fake_harness(monkeypatch, 1, "  1) [chromium] › items.spec.ts:3:1 › lists items\n")

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("src/app.py", APP + "# changed\n"))])
        with_net(h)
        n = h.issue()
        rec = await finished(h, n)
        failed = [s for s in rec.steps if s.check_kind == "net" and s.status == "failed"]
        assert failed and failed[0].summary == "A scenario broke: items.spec.ts"
        assert details(h, n, failed[0])["broken"] == ["items.spec.ts"]
        assert [s.node_name for s in rec.steps if s.index > failed[0].index][:1] == ["Coder"]  # back to the Coder
        await h.rt.stop()

    run(main())


def test_a_new_surface_without_a_scenario_goes_back_to_the_coder(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("src/app.py", APP2))])
        with_net(h)
        n = h.issue()
        rec = await finished(h, n)
        failed = [s for s in rec.steps if s.check_kind == "net" and s.status == "failed"]
        assert failed and failed[0].summary == "A new surface has no scenario: http_route:/more"
        assert details(h, n, failed[0])["new_surfaces"] == ["http_route:/more"]
        await h.rt.stop()

    run(main())


def test_a_changed_scenario_without_a_note_goes_back_to_the_coder(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("e2e/net/items.spec.ts", ITEMS_SPEC + "// sorted\n"), edit("src/app.py", APP + "# sorted\n"))])
        with_net(h)
        n = h.issue()
        rec = await finished(h, n)
        failed = [s for s in rec.steps if s.check_kind == "net" and s.status == "failed"]
        assert failed and failed[0].summary == "A scenario changed without a behavior-change note: items.spec.ts"
        await h.rt.stop()

    run(main())


def test_a_noted_behavior_change_passes_and_reaches_the_pr_body(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(
            edit("e2e/net/items.spec.ts", ITEMS_SPEC + "// sorted\n"), edit("src/app.py", APP + "# sorted\n"),
            edit("e2e/net/behavior-changes/1.md", "- items.spec.ts: the list is sorted by name now\n"),
        )])
        with_net(h)
        n = h.issue()
        rec = await finished(h, n)
        assert rec.status == "succeeded", rec.error
        step = step_of(h, n, "net")
        assert step.summary == "1 scenario passed; behavior change noted (1 scenario updated)"
        env = deliver.DeliverEnv(paths=h.paths, git=h.git, github=h.gh, emit=lambda *a, **k: None)  # type: ignore[arg-type]
        section = "\n".join(deliver._net_changes_section(env, rec, [s for s in rec.steps if s.node_type == "check"]))
        assert "## Net changes" in section and "`items.spec.ts`: the list is sorted by name now" in section
        assert "- `items.spec.ts`" in section
        await h.rt.stop()

    run(main())


def refactor_plan() -> dict:
    return plan(files=["src/app.py"])


def test_net_first_starts_the_area_net_and_asks_the_person_when_it_is_not_ready(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[refactor_plan(), coder(edit("src/a.py", "a\n"))])
        with_net(h, approved=False)
        write_net(h, 900, scope="paths")  # an approved net that does not cover src/app.py and has not met its targets
        n = h.issue("Tidy the app", labels=("mifal:ready", "refactor"))
        rec = await finished(h, n)
        step = step_of(h, n, "net_first")
        assert step.status == "failed" and step.summary.startswith("Building the area net (#")
        assert details(h, n, step)["state"] == "building"
        assert not any(s.node_name == "Coder" for s in rec.steps) and not rec.net_frozen  # the Coder never started
        assert rec.status == "waiting"
        assert details(h, n, step)["net"] == 900  # it waits for the net the repo already has
        await h.rt.stop()

    run(main())


def test_net_first_skips_a_refactor_in_a_repo_with_no_net_and_starts_no_survey(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[refactor_plan(), coder(edit("src/a.py", "a\n"))])
        n = h.issue("Tidy the app", labels=("mifal:ready", "refactor"))
        rec = await finished(h, n)
        step = step_of(h, n, "net_first")
        assert step.summary == "Skipped: this repo has no safety net" and not rec.net_frozen
        assert any(s.node_name == "Coder" for s in rec.steps)
        assert not any(i.title.startswith("Safety net") for i in h.gh.list_open_issues())
        await h.rt.stop()

    run(main())


def test_net_first_passes_with_a_ready_net_and_freezes_the_net_for_the_ticket(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[refactor_plan(), coder(edit("src/app.py", APP + "# tidy\n"))])
        with_net(h, approved=False)
        write_net(h, 901, scope="repo", targets_met=True)
        n = h.issue("Refactor the app", labels=("mifal:ready",))
        rec = await finished(h, n)
        assert rec.status == "succeeded", rec.error
        step = step_of(h, n, "net_first")
        assert step.summary == "Net ready (#901): the Coder starts, the net is frozen" and rec.net_frozen
        names = [s.node_name for s in rec.steps]
        assert names.index("Net first") < names.index("Coder")
        await h.rt.stop()

    run(main())


def test_a_frozen_net_cannot_be_touched_even_with_a_note(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[refactor_plan(), coder(
            edit("e2e/net/items.spec.ts", ITEMS_SPEC + "// x\n"), edit("e2e/net/behavior-changes/1.md", "- items.spec.ts: why\n"),
        )])
        with_net(h, approved=False)
        write_net(h, 901, scope="repo", targets_met=True)
        n = h.issue("Refactor the app", labels=("mifal:ready",))
        rec = await finished(h, n)
        failed = [s for s in rec.steps if s.check_kind == "net" and s.status == "failed"]
        assert failed and failed[0].summary.startswith("The net is frozen for this ticket")
        await h.rt.stop()

    run(main())


# ---- the template and its migration ----------------------------------------------------------------------------------


def test_add_net_nodes_moves_an_old_graph_and_leaves_a_hand_made_one():
    from contract_helpers import without_net
    from mifal.schemas import CheckNode
    from mifal.templates import add_net_nodes, load_template

    g = load_template("dev", {})
    assert add_net_nodes(g) is None  # the template has the steps already
    old = without_net(load_template("dev", {}))
    new = add_net_nodes(old)
    assert new is not None
    by = {n.id: n for n in new.nodes}
    assert isinstance(by["n_net"], CheckNode) and by["n_net"].check_kind == "net" and by["n_net_first"].check_kind == "net_first"
    edges = {(e.source, e.target, e.outcome) for e in new.edges}
    assert ("n_plan", "n_net_first", "done") in edges and ("n_net_first", "n_code", "pass") in edges
    assert ("n_net_first", "n_ask", "fail") in edges and ("n_net", "n_code", "fail") in edges
    assert {t for s, t, o in edges if s == "n_net" and o == "pass"} >= {"n_rev_code", "n_rev_spec"}
    assert ("n_contract", "n_net", "pass") in edges and not any(s == "n_contract" and t.startswith("n_rev") for s, t, _ in edges)
    assert by["n_net"].position.x == by["n_contract"].position.x + 448 and by["n_rev_code"].position.x == by["n_net"].position.x + 448
    assert by["n_code"].position.x == by["n_net_first"].position.x + 448
    assert add_net_nodes(load_template("input", {})) is None
    assert add_net_nodes(new) is None  # idempotent


def test_the_migration_adds_the_steps_once_as_a_new_active_version(tmp_path):
    from contract_helpers import without_net
    from mifal.profile import migrate_net_nodes
    from mifal.schemas import CheckNode
    from mifal.workflows import WorkflowStore

    h = Harness(tmp_path)
    store = WorkflowStore(h.project)
    assert migrate_net_nodes(h.project, store) == []  # the seeded default has the steps already
    store.publish("default", without_net(store.latest("default").graph), "old shape")
    store.set_active("default", 2)
    store.put_draft("default", store.latest("default").graph)  # an editor draft stays
    notes = migrate_net_nodes(h.project, store)
    assert len(notes) == 1 and "(active)" in notes[0]
    assert store.meta("default").active_version == 3
    kinds = lambda v: {n.check_kind for n in v.graph.nodes if isinstance(n, CheckNode)}  # noqa: E731
    assert {"net", "net_first"} <= kinds(store.active("default")) and not {"net", "net_first"} & kinds(store.version("default", 2))
    assert store.draft("default") is not None
    store.publish("default", without_net(store.latest("default").graph), "removed by a person")
    assert migrate_net_nodes(h.project, store) == []  # once: a person who removes the steps keeps them removed


def set_check_folders(h, folders: list[str]) -> None:
    path = h.project.mifal_dir / "net" / "900.json"
    path.write_text(NetView.model_validate_json(path.read_text()).model_copy(update={"check_folders": folders}).model_dump_json())


def test_a_new_route_in_a_left_out_folder_passes(tmp_path, monkeypatch):
    """"Check new routes in" lists the folders; a second program in another folder is left out until it is ready (#1480)."""
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("rewrite/app.py", APP2))])
        with_net(h)
        set_check_folders(h, ["src"])
        n = h.issue()
        rec = await finished(h, n)
        assert rec.status == "succeeded", rec.error
        assert step_of(h, n, "net").status != "failed"
        await h.rt.stop()

    run(main())


def test_a_new_route_in_a_checked_folder_goes_back(tmp_path, monkeypatch):
    fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("rewrite/app.py", APP2), edit("src/more.py", '@app.get("/new")\ndef new(): ...\n'))])
        with_net(h)
        set_check_folders(h, ["src"])
        n = h.issue()
        rec = await finished(h, n)
        failed = [s for s in rec.steps if s.check_kind == "net" and s.status == "failed"]
        assert failed and failed[0].summary == "A new surface has no scenario: http_route:/new"
        await h.rt.stop()

    run(main())


def test_a_scenario_with_no_recorded_reach_always_runs(tmp_path, monkeypatch):
    """The rounds record `.mifal/net/reach.json`; a scenario that is not in it is not known to be unaffected (#1480)."""
    calls = fake_harness(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan(), coder(edit("src/other.py", "x = 1\n"))])
        with_net(h)
        (h.project.mifal_dir / "net" / "reach.json").write_text(json.dumps({"old.spec.ts": {"files": ["src/nowhere.py"], "surfaces": []}}))
        n = h.issue()
        rec = await finished(h, n)
        assert rec.status == "succeeded", rec.error
        assert details(h, n, step_of(h, n, "net"))["affected"] == ["items.spec.ts"]  # recorded reach exists, this scenario has none
        assert calls == [["e2e/net/items.spec.ts"]]
        await h.rt.stop()

    run(main())
