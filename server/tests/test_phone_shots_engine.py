"""#750: the engine makes the phone shots before a UI or UX reviewer's brief, and only for them."""

from __future__ import annotations

import asyncio
import json

from engine_stubs import Harness
from test_phone_shots import ROUTES, FakeShooter

EDITS = [
    {"path": "web/e2e/phone-routes.json", "content": json.dumps(ROUTES)},
    {"path": "web/src/features/board/Card.tsx", "content": "export const x = 1\n"},
]


def test_the_ui_and_ux_briefs_carry_the_shots_and_the_others_do_not(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "edits": EDITS}], runtime_settings={"phone_audit_max_routes": 1})
        shooter = FakeShooter(ROUTES["routes"])
        h.ports.phone_shooter = shooter
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        briefs = {s.node_name: (h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text() for s in rec.steps if s.role == "reviewer"}
        for name in ("UI review", "UX review"):
            assert "## Phone audit" in briefs[name] and "before " in briefs[name] and "/phone-audit/after/board/r-repo-360-light.png" in briefs[name]
            assert "Not shot: `/r/:repo/w/:workflow` (over the route limit)" in briefs[name]
        assert "## Phone audit" not in briefs["Code review"]
        # one before and one after, one route (the limit), although two reviewers asked
        assert [(c[0], c[1]) for c in shooter.calls] == [("before", ["/r/:repo"]), ("after", ["/r/:repo"])]
        assert any(e["message"].startswith("Phone shots: before 1 route(s)") for e in h.events(n))

    asyncio.run(main())


def test_a_run_without_a_web_change_makes_no_shots(tmp_path):
    async def main():
        h = Harness(tmp_path)
        shooter = FakeShooter(ROUTES["routes"])
        h.ports.phone_shooter = shooter
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert shooter.calls == []

    asyncio.run(main())


def test_one_ui_ux_reviewer_gets_the_shots_once(tmp_path):
    from mifal.util import atomic_write
    from mifal.workflows import WorkflowStore, _dump, version_file_name

    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "edits": EDITS}], runtime_settings={"phone_audit_max_routes": 1})
        store = WorkflowStore(h.project)
        v = store.version("default", 1)
        ui, ux = (next(n for n in v.graph.nodes if n.name == name) for name in ("UI review", "UX review"))
        agents = h.project.root / ".mifal" / "agents"
        (agents / "agent-ui-ux.md").write_text((agents / "agent-ui.md").read_text())
        ui.agent = "agent-ui-ux.md"
        v.graph.nodes = [n for n in v.graph.nodes if n.id != ux.id]
        v.graph.edges = [e for e in v.graph.edges if ux.id not in (e.source, e.target)]
        atomic_write(store._versions_dir("default") / version_file_name(1), _dump(v.model_dump(mode="json")))
        shooter = FakeShooter(ROUTES["routes"])
        h.ports.phone_shooter = shooter
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        brief = (h.paths.step_dir(str(n), 1, next(s.id for s in rec.steps if s.node_name == "UI review")) / "prompt.md").read_text()
        assert "## Phone audit" in brief and "/phone-audit/after/board/r-repo-360-light.png" in brief
        assert [(c[0], c[1]) for c in shooter.calls] == [("before", ["/r/:repo"]), ("after", ["/r/:repo"])]

    asyncio.run(main())
