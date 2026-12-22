"""Issue #25: reviews show their work (depth from the trace, one retry) and reviewers can be skipped by path."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from engine_stubs import Harness

from mifal.runtime import retro, roles
from mifal.runtime.deliver import pr_body
from mifal.runtime.depth import is_test_path, matches_paths, trace_depth
from mifal.schemas import AgentNode, VerdictOutput

BIG = {"match": {"role": "coder"}, "edits": [{"path": "big.txt", "content": "line\n" * 200}]}
WEB = {"match": {"role": "coder"}, "edits": [{"path": "web/app.ts", "content": "x\n" * 5}]}
SERVER = {"match": {"role": "coder"}, "edits": [{"path": "server/app.py", "content": "x\n" * 5}]}


def run(coro):
    return asyncio.run(coro)


def write_trace(path: Path, calls: list[tuple[str, dict]]) -> None:
    lines = [{"seq": i, "ts": "", "kind": "tool_use", "tool": t, "input": i_} for i, (t, i_) in enumerate(calls)]
    path.write_text("".join(json.dumps(e) + "\n" for e in lines))


# ---- depth measure -----------------------------------------------------------------------------


def test_reading_outside_the_diff_is_not_shallow(tmp_path: Path):
    t = tmp_path / "trace.jsonl"
    write_trace(t, [("Bash", {"command": "git diff --stat"}), ("Read", {"file_path": "src/pipeline.py"})])
    d = trace_depth(t, ["src/plugin.py"], 200)
    assert not d.shallow and d.files_outside == ["src/pipeline.py"] and d.tool_calls == 1


def test_diff_files_and_their_tests_do_not_count(tmp_path: Path):
    t = tmp_path / "trace.jsonl"
    wt = tmp_path / "wt"
    write_trace(t, [
        ("Read", {"file_path": str(wt / "src/plugin.py")}), ("Read", {"file_path": "tests/test_plugin.py"}),
        ("Grep", {"pattern": "x", "path": "src/plugin.py"}),
        ("Bash", {"command": "git show HEAD:src/plugin.py"}),
    ])
    d = trace_depth(t, ["src/plugin.py"], 200, worktree=wt)
    assert d.shallow and d.files_outside == [] and d.files_in_diff == ["src/plugin.py"] and d.tool_calls == 4


def test_git_diff_stat_only_is_shallow_and_small_diffs_never_are(tmp_path: Path):
    t = tmp_path / "trace.jsonl"
    write_trace(t, [("Bash", {"command": "cat a.py; git diff --stat"})])
    assert trace_depth(t, ["a.py"], 200).shallow
    assert not trace_depth(t, ["a.py"], 50).shallow
    assert not trace_depth(tmp_path / "missing.jsonl", ["a.py"], 10).shallow
    assert trace_depth(tmp_path / "missing.jsonl", ["a.py"], 51).shallow


def test_bash_git_show_and_diff_outside_paths_count(tmp_path: Path):
    t = tmp_path / "trace.jsonl"
    write_trace(t, [("Bash", {"command": "git diff main -- src/catalog.py"}), ("Glob", {"pattern": "src/**/*.py"})])
    d = trace_depth(t, ["a.py"], 200)
    assert not d.shallow and d.files_outside == ["src/catalog.py", "src/**/*.py"]


def test_offset_measures_only_the_latest_attempt(tmp_path: Path):
    t = tmp_path / "trace.jsonl"
    write_trace(t, [("Read", {"file_path": "other.py"}), ("Bash", {"command": "git diff --stat"})])
    assert not trace_depth(t, ["a.py"], 200).shallow
    assert trace_depth(t, ["a.py"], 200, offset=1).shallow


def test_path_helpers():
    assert matches_paths("web/a/b.ts", ["web/**"]) and matches_paths("web/a.ts", ["web/**"])
    assert not matches_paths("server/a.py", ["web/**"]) and not matches_paths("webx/a.py", ["web/**"])
    assert matches_paths("a/b/c.md", ["**/*.md"]) and matches_paths("x.md", ["*.md"])
    assert is_test_path("tests/x.py") and is_test_path("src/a.test.ts") and is_test_path("pkg/test_a.py")
    assert not is_test_path("src/pipeline.py")


# ---- verdict fields ----------------------------------------------------------------------------


def test_old_verdict_json_loads_and_schema_requires_the_fields():
    v = VerdictOutput.model_validate_json('{"verdict": "approve", "summary": "ok", "findings": []}')
    assert v.files_read == [] and v.claims_checked == []
    assert {"files_read", "claims_checked"} <= set(roles.VERDICT_SCHEMA["required"])


def test_agent_node_paths_default_none():
    n = AgentNode.model_validate({"id": "a", "type": "agent", "name": "A", "position": {"x": 0, "y": 0}})
    assert n.paths is None
    n = AgentNode.model_validate({"id": "a", "type": "agent", "name": "A", "position": {"x": 0, "y": 0}, "paths": ["web/**"]})
    assert n.paths == ["web/**"]


# ---- engine: retry and shallow flag ------------------------------------------------------------


def reviewers(rec):
    """The reviewers that are asked again: every one but docs, which only comments."""
    return [s for s in rec.steps if s.role == "reviewer" and s.status == "succeeded" and s.agent != "agent-docs.md"]


def test_shallow_review_is_retried_once_and_then_passes(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[BIG])
        await h.rt.start()
        n = h.issue("Big change [fake:shallow-once]")
        await h.run_to_idle()
        rec = h.record(n)
        for s in reviewers(rec):
            prompt = (h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text()
            assert "Your review read only the diff. Read the code the change plugs into" in prompt
            assert not s.shallow and s.depth is not None and s.depth.files_outside
        await h.rt.stop()

    run(main())


def test_still_shallow_keeps_the_verdict_and_is_flagged_everywhere(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[BIG])
        await h.rt.start()
        n = h.issue("Big change [fake:shallow]")
        await h.run_to_idle()
        rec = h.record(n)
        rvs = reviewers(rec)
        assert rvs
        for s in rvs:
            assert s.shallow and s.verdict == "approve"
            prompt = (h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text()
            assert prompt.count("Your review read only") == 1  # retried once, not twice
            assert (h.paths.step_dir(str(n), 1, s.id) / "verdict.json").exists()
        env = type("Env", (), {"paths": h.paths})()
        assert "approve · shallow review" in pr_body(env, rec)  # type: ignore[arg-type]
        digest = retro.run_digest(rec, h.paths.run_dir(str(n), 1), [])
        assert "## Review depth" in digest and "shallow: yes" in digest
        docs = next(s for s in rec.steps if s.agent == "agent-docs.md")
        prompt = (h.paths.step_dir(str(n), 1, docs.id) / "prompt.md").read_text()
        assert docs.status == "succeeded" and docs.depth is not None and not docs.shallow and "Your review read only" not in prompt
        await h.rt.stop()

    run(main())


def test_small_diff_and_deep_reviews_are_not_retried(tmp_path: Path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Tiny change [fake:shallow]")
        await h.run_to_idle()
        rec = h.record(n)
        for s in reviewers(rec):
            prompt = (h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text()
            assert "Your review read only" not in prompt and not s.shallow
        await h.rt.stop()
        h = Harness(tmp_path / "deep", responses=[BIG])
        await h.rt.start()
        n = h.issue("Big change [fake:deep]")
        await h.run_to_idle()
        for s in reviewers(h.record(n)):
            assert "Your review read only" not in (h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text()
            assert not s.shallow
        await h.rt.stop()

    run(main())


# ---- engine: paths -----------------------------------------------------------------------------


def test_paths_skip_the_reviewer_when_nothing_matches(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[SERVER], keep_paths=True)
        _set_paths(h, "UI review", ["web/**"])
        await h.rt.start()
        n = h.issue("Server only")
        await h.run_to_idle()
        rec = h.record(n)
        ui = next(s for s in rec.steps if s.node_name == "UI review")
        assert ui.status == "skipped" and ui.cost_usd == 0 and ui.verdict is None
        assert ui.summary == "No changes under web/**"
        assert rec.status == "succeeded"  # the join counted it as approved
        join = next(s for s in rec.steps if s.node_type == "join")
        assert "approved" in join.summary and join.outcome == "pass"
        body = pr_body(type("Env", (), {"paths": h.paths})(), rec)  # type: ignore[arg-type]
        assert "No changes under web/**" in body
        assert not (h.paths.step_dir(str(n), 1, ui.id) / "prompt.md").exists()
        await h.rt.stop()

    run(main())


def test_paths_run_the_reviewer_when_a_file_matches(tmp_path: Path):
    async def main():
        h = Harness(tmp_path, responses=[WEB], keep_paths=True)
        _set_paths(h, "UI review", ["web/**"])
        await h.rt.start()
        n = h.issue("Web change")
        await h.run_to_idle()
        ui = next(s for s in h.record(n).steps if s.node_name == "UI review")
        assert ui.status == "succeeded" and ui.verdict == "approve"
        await h.rt.stop()

    run(main())


def _set_paths(h: Harness, node_name: str, paths: list[str]) -> None:
    """Publish and activate a new version of the harness' `default` workflow with `paths` on one node."""
    from mifal.workflows import WorkflowStore  # noqa: PLC0415

    store = WorkflowStore(h.project)
    wf = store.latest("default")
    graph = wf.graph.model_copy(deep=True)
    node = next(n for n in graph.nodes if n.name == node_name)
    node.paths = paths
    store.set_active("default", store.publish("default", graph).version)


# ---- seeds -------------------------------------------------------------------------------------


def test_seed_template_paths_on_ui_and_ux_only():
    from mifal.templates import load_template  # noqa: PLC0415

    t = load_template("dev", {})
    assert t is not None
    paths = {n.name: n.paths for n in t.nodes if n.type == "agent"}
    assert paths["UI review"] == ["web/**"] and paths["UX review"] == ["web/**"]
    assert paths["Code review"] is None and paths["Security review"] is None


def test_explorer_workflow_puts_paths_on_ui_and_ux_only():
    from mifal.explorer import _REVIEWERS, _tailored_graph  # noqa: PLC0415
    from mifal.templates import load_template  # noqa: PLC0415

    template = load_template("dev", {})
    assert template is not None
    keys = list(_REVIEWERS)
    files = {k: _REVIEWERS[k][0] for k in keys}
    graph = _tailored_graph(template, "x", [("test", "npm test")], keys, {"planner": "p.md", "coder": "c.md", **files})
    paths = {n.name: n.paths for n in graph.nodes if n.type == "agent" and n.name.endswith("review")}
    assert paths == {"Code review": None, "UI review": ["web/**"], "UX review": ["web/**"], "Security review": None}
