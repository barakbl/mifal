"""Issue #120: toggle-aware planner and Coder, migration rollback plan, Migration reviewer."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from engine_stubs import Harness, reviewer
from pydantic import ValidationError

from mifal.runtime.brief import build_brief
from mifal.runtime.deliver import pr_body
from mifal.runtime.roles import planner_schema
from mifal.runtime.toggle_plan import apply_override, slugify, toggle_label, toggle_mode, toggle_name
from mifal.schemas import CreateIssueRequest, PlannerOutput, Risk, ToggleDecision
from mifal.templates import load_template

MIGRATION = {
    "match": {"role": "coder"},
    "edits": [{"path": "server/migrations/versions/0002_add_col.py", "content": "def upgrade():\n    pass\n"}],
}
PLAIN = {"match": {"role": "coder"}, "edits": [{"path": "server/app.py", "content": "x\n"}]}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def toggles_connected(monkeypatch):
    """These tests are about toggle planning itself: the repo's toggle service counts as connected (issue #180)."""
    monkeypatch.setattr("mifal.toggles_setup.planner_block_reason", lambda src: None)


def _plan(**kw) -> PlannerOutput:
    return PlannerOutput(risk=Risk(level="low", note="small"), **kw)


# ---- contract -----------------------------------------------------------------------------------


def test_planner_output_defaults_and_fields():
    p = _plan()
    assert p.toggle is None and p.migration is False and p.migration_reason == ""
    p = _plan(toggle={"name": "app-7-new-menu", "reason": "UI change"}, migration=True, migration_reason="adds a column")
    assert p.toggle == ToggleDecision(name="app-7-new-menu", reason="UI change") and p.migration
    with pytest.raises(ValidationError):
        ToggleDecision(name="bad name!")


def test_planner_schema_has_new_properties():
    props = planner_schema(["code"], 10)["properties"]
    assert {"toggle", "migration", "migration_reason"} <= set(props)


def test_create_issue_request_toggle_values():
    assert CreateIssueRequest(title="t").toggle == "auto"
    assert CreateIssueRequest(title="t", toggle="yes").toggle == "yes"
    with pytest.raises(ValidationError):
        CreateIssueRequest(title="t", toggle="maybe")  # type: ignore[arg-type]


def test_toggle_labels_and_names():
    assert toggle_label("auto") is None and toggle_label("yes") == "mifal:toggle:yes"
    assert toggle_mode(["mifal:ready"]) == "auto"
    assert toggle_mode(["mifal:toggle:no", "x"]) == "no"
    assert toggle_mode(["mifal:toggle:bogus"]) == "auto"
    assert slugify("Add a *new* menu!") == "add-a-new-menu" and slugify("???") == "change"
    assert toggle_name("owner/My_App", 7, "Add a new menu") == "my-app-7-add-a-new-menu"
    long = toggle_name("r", 1, "word " * 50)
    assert len(long) <= 100 and ToggleDecision(name=long)


def test_apply_override():
    with_toggle = _plan(toggle={"name": "r-1-x", "reason": ""})
    assert apply_override(with_toggle, "no", "r", 1, "T").toggle is None
    assert apply_override(with_toggle, "auto", "r", 1, "T").toggle is not None
    assert apply_override(with_toggle, "yes", "r", 1, "T").toggle.name == "r-1-x"
    forced = apply_override(_plan(), "yes", "r", 3, "New menu")
    assert forced.toggle is not None and forced.toggle.name == "r-3-new-menu"
    assert apply_override(_plan(), "no", "r", 3, "New menu").toggle is None


def test_dev_template_has_migration_reviewer():
    t = load_template("dev", {})
    node = next(n for n in t.nodes if n.id == "n_rev_mig")
    assert node.agent == "agent-migration.md" and node.paths and any("migrations" in p for p in node.paths)
    assert {(e.source, e.target, e.outcome) for e in t.edges} >= {
        ("n_net", "n_rev_mig", "pass"), ("n_rev_mig", "n_join", "done")}


def test_migration_paths_match_root_level_folders():
    from mifal.runtime.depth import matches_paths
    t = load_template("dev", {})
    globs = next(n for n in t.nodes if n.id == "n_rev_mig").paths
    for f in ("migrations/0001.py", "alembic/env.py", "server/migrations/versions/x.py", "app/alembic/env.py"):
        assert matches_paths(f, globs), f
    assert not matches_paths("server/app.py", globs)


# ---- create_ticket ------------------------------------------------------------------------------


@pytest.mark.parametrize(("mode", "labels"), [("auto", []), ("yes", ["mifal:toggle:yes"]), ("no", ["mifal:toggle:no"])])
def test_create_ticket_sets_toggle_label(tmp_path: Path, mode: str, labels: list[str]):
    from mifal.api.workflow_routes import create_ticket  # noqa: PLC0415

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        ctx = type("Ctx", (), {"runtime": h.rt, "workflows": None})()
        created = await create_ticket(ctx, CreateIssueRequest(title="Menu", toggle=mode))  # type: ignore[arg-type]
        issue = h.gh.get_issue(created.number)
        assert [x for x in issue.labels if x.startswith("mifal:toggle:")] == labels
        await h.rt.stop()

    run(main())


# ---- briefs -------------------------------------------------------------------------------------


def test_briefs_have_sections_only_when_needed(project, tmp_path: Path):
    from test_runner_brief import make_ctx  # noqa: PLC0415

    ctx = make_ctx(project, tmp_path)  # once per tmp_path

    def prompt(role: str, **kw) -> str:
        c = replace(ctx, role=role, **kw)
        return build_brief(c).prompt

    plain = prompt("coder")
    assert "## Feature toggle" not in plain and "## Migration" not in plain
    toggled = prompt("coder", toggle=("app-7-menu", "UI"))
    assert 'is_on(request, "app-7-menu")' in toggled and "smoke/tickets/" in toggled and "contrib/toggles-fastapi" not in toggled
    assert "## Migration" not in toggled
    mig = prompt("coder", migration=True, migration_reason="adds a column")
    assert "never `pass`" in mig and "round-trip" in mig and "## Rollback plan" in mig and "## Feature toggle" not in mig
    assert "## Feature toggle" not in prompt("reviewer") and "smoke/tickets/" in prompt("reviewer", toggle=("a", ""))
    assert "`toggle`: `{name, reason}`" in prompt("planner")
    assert "Behind a toggle: Yes" in prompt("planner", toggle_mode="yes")
    assert "Behind a toggle: No" in prompt("planner", toggle_mode="no")
    assert "Behind a toggle:" not in prompt("planner")


def test_agent_friendly_section_only_for_mifal_plans_that_touch_the_cli(project, tmp_path: Path):
    from test_runner_brief import make_ctx  # noqa: PLC0415

    ctx = make_ctx(project, tmp_path)
    feat = project.root / "server" / "src" / "mifal" / "features.py"
    feat.parent.mkdir(parents=True, exist_ok=True)
    feat.write_text("")

    def prompt(role: str, files: list[str]) -> str:
        return build_brief(replace(ctx, role=role, plan_files=files)).prompt

    for role in ("coder", "reviewer"):
        text = prompt(role, ["server/src/mifal/cli.py"])
        assert "## Agent-friendly" in text and "--dry-run" in text and "cli.md" in text
        assert "## Agent-friendly" not in prompt(role, ["server/src/mifal/runtime/executor.py"])
    assert "`blocking`" in prompt("reviewer", ["server/src/mifal/cli_help.py"]).split("## Agent-friendly")[1]
    assert "## Agent-friendly" not in prompt("planner", ["server/src/mifal/cli.py"])
    feat.unlink()
    assert "## Agent-friendly" not in prompt("coder", ["server/src/mifal/cli.py"])


def test_cleanup_ticket_brief_checks_the_smoke_spec(project, tmp_path: Path):
    from test_runner_brief import make_ctx  # noqa: PLC0415

    ctx = make_ctx(project, tmp_path)
    cleanup = ctx.issue.model_copy(
        update={"title": "Remove feature toggle `x` and its old code path", "body": "## Smoke test\n\nRemove `smoke/tickets/5.spec.ts`."}
    )
    rev = build_brief(replace(ctx, role="reviewer", issue=cleanup)).prompt
    assert "## Smoke test of the removed toggle" in rev and "`blocking`" in rev
    assert "## Smoke test of the removed toggle" in build_brief(replace(ctx, role="coder", issue=cleanup)).prompt
    assert "## Smoke test of the removed toggle" not in build_brief(replace(ctx, role="reviewer")).prompt


# ---- fake-agent engine runs ---------------------------------------------------------------------


def _prompts(h: Harness, n: int, role: str) -> list[str]:
    rec = h.record(n)
    return [(h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text() for s in rec.steps if s.role == role and s.status == "succeeded"]


def test_ticket_with_toggle_reaches_the_coder_brief(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[PLAIN])
        await h.rt.start()
        n = h.issue("New menu [fake:toggle]")
        await h.run_to_idle()
        coder = _prompts(h, n, "coder")[0]
        assert "## Feature toggle" in coder and f"smoke/tickets/{n}.spec.ts" in coder and "is_on(request," in coder
        assert any("smoke/tickets/" in p for p in _prompts(h, n, "reviewer"))
        await h.rt.stop()

    run(main())


def test_toggle_no_label_overrides_the_planner(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[PLAIN])
        await h.rt.start()
        n = h.issue("New menu [fake:toggle]", labels=("mifal:ready", "mifal:toggle:no"))
        await h.run_to_idle()
        assert "## Feature toggle" not in _prompts(h, n, "coder")[0]
        await h.rt.stop()

    run(main())


def test_toggle_yes_label_forces_a_toggle(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[PLAIN])
        await h.rt.start()
        n = h.issue("Fix typo", labels=("mifal:ready", "mifal:toggle:yes"))
        await h.run_to_idle()
        assert "## Feature toggle" in _prompts(h, n, "coder")[0]
        await h.rt.stop()

    run(main())


def test_no_toggle_until_the_service_is_connected(tmp_path: Path, monkeypatch):
    """Issue #180: a repo whose toggle service is not connected gets no toggle, even when the ticket asks for one."""
    calls = []
    monkeypatch.setattr("mifal.toggles_setup.planner_block_reason",
                        lambda src: calls.append(1) or "feature toggles are being set up in #7")

    async def main():
        h = Harness(tmp_path, responses=[PLAIN])
        await h.rt.start()
        n = h.issue("New menu [fake:toggle]", labels=("mifal:ready", "mifal:toggle:yes"))
        await h.run_to_idle()
        assert "## Feature toggle" not in _prompts(h, n, "coder")[0]
        planner = _prompts(h, n, "planner")[0]
        assert "feature toggles are being set up in #7" in planner
        assert any("feature toggles are being set up in #7" in str(e.get("message", "")) for e in h.events(n))
        assert len(calls) == 1  # the brief read it; the end of the Planner step did not read it again (#780)
        await h.rt.stop()

    run(main())


def test_migration_without_downgrade_is_blocked(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[MIGRATION, reviewer("Migration review")], keep_paths=True)
        await h.rt.start()
        n = h.issue("Add a column [fake:migration]")
        await h.run_to_idle()
        rec = h.record(n)
        mig = next(s for s in rec.steps if s.node_name == "Migration review")
        assert mig.status == "succeeded" and mig.verdict == "request_changes" and mig.findings.blocking == 1
        join = next(s for s in rec.steps if s.node_type == "join")
        assert join.outcome == "fail"
        coder = _prompts(h, n, "coder")[0]
        assert "## Migration" in coder and "downgrade" in coder
        await h.rt.stop()

    run(main())


def test_no_migration_skips_the_migration_reviewer(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[PLAIN], keep_paths=True)
        await h.rt.start()
        n = h.issue("Change the server")
        await h.run_to_idle()
        rec = h.record(n)
        mig = next(s for s in rec.steps if s.node_name == "Migration review")
        assert mig.status == "skipped" and mig.summary.startswith("No changes under")
        assert rec.status == "succeeded"
        assert "## Migration" not in _prompts(h, n, "coder")[0]
        await h.rt.stop()

    run(main())


# ---- PR body ------------------------------------------------------------------------------------


def _pr(h: Harness, n: int) -> str:
    return pr_body(type("Env", (), {"paths": h.paths})(), h.record(n))  # type: ignore[arg-type]


ROLLBACK = {
    "match": {"role": "coder"},
    "text": "Added a column.\n\n## Rollback plan\n\n1. Run `alembic downgrade -1`.\n2. The new column data is lost.\n\n### Data\n\nExport it first.\n\n## Notes\n\nOther.\n",
    "edits": MIGRATION["edits"],
}


def test_pr_body_carries_the_rollback_plan(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[ROLLBACK])
        await h.rt.start()
        n = h.issue("Add a column [fake:migration]")
        await h.run_to_idle()
        body = _pr(h, n)
        assert "## Rollback plan" in body and "alembic downgrade -1" in body and "Export it first." in body
        assert "Other." not in body and "Missing" not in body
        await h.rt.stop()

    run(main())


def test_pr_body_flags_a_missing_rollback_plan(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[MIGRATION])
        await h.rt.start()
        n = h.issue("Add a column [fake:migration]")
        await h.run_to_idle()
        body = _pr(h, n)
        assert "## Rollback plan" in body and "Missing: the Coder did not write one" in body
        await h.rt.stop()

    run(main())


def test_pr_body_has_no_rollback_section_without_migration(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[PLAIN])
        await h.rt.start()
        n = h.issue("Change the server")
        await h.run_to_idle()
        assert "Rollback plan" not in _pr(h, n)
        await h.rt.stop()

    run(main())
