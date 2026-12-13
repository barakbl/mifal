"""#714: what each agent step was given: prompt sections, hidden context, per-turn usage, warnings, context.json."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from claude_agent_sdk import AssistantMessage, TextBlock, ToolResultBlock, ToolUseBlock, UserMessage, SystemMessage

from mifal.config import Project
from mifal.runtime import context_report as cr
from mifal.runtime.agent_sdk import TraceMapper
from mifal.runtime.brief import (
    RepairBriefContext,
    ResearchBriefContext,
    build_brief,
    build_findings_check_brief,
    build_repair_brief,
    build_research_brief,
)
from mifal.runtime.executor import PROMPT_SEPARATOR
from mifal.runtime.paths import CONTEXT_JSON, RuntimePaths
from mifal.runtime.ports import GhIssueDetail
from mifal.schemas import ContextReport, Finding, PromptSection, RunRecord
from test_runner_brief import make_ctx, step

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)


def total(b) -> int:
    return len(b.system_prompt) + len(PROMPT_SEPARATOR) + len(b.prompt)


def reconciled(b) -> list[PromptSection]:
    return cr.reconcile(b.sections, total(b))


def check_sections(b) -> None:
    secs = reconciled(b)
    assert sum(s.chars for s in secs) == total(b)
    assert all(s.source and s.id and s.title for s in secs)
    assert all(s.tokens == cr.estimate_tokens(s.chars) for s in secs)


# ---- sections in each builder ----


def test_build_brief_records_sections_that_add_up(project: Project, tmp_path: Path) -> None:
    RuntimePaths(project).context_repo_md.parent.mkdir(parents=True, exist_ok=True)
    RuntimePaths(project).context_repo_md.write_text("# Repo\nPython project.")
    findings = [Finding(severity="blocking", summary="Crash on None", file="a.py", line=3, reviewer="Review")]
    ctx = make_ctx(project, tmp_path, findings=findings, web_section="## Web access\n\nhosts", brain_hub="HUB TEXT")
    b = build_brief(ctx)
    ids = [s.id for s in b.sections]
    assert {"agent_file", "runtime_rules", "issue", "repo_context", "brain", "progress", "findings", "web", "step"} <= set(ids)
    by = {s.id: s for s in b.sections}
    assert by["issue"].source == "issue #7" and by["repo_context"].source.endswith("repo.md")
    assert by["agent_file"].chars == len("You are the coder.")
    check_sections(b)


def test_inlined_brain_notes_are_their_own_sections(project: Project, tmp_path: Path) -> None:
    from mifal import brain_pack

    pack = brain_pack.Pack(core="CORE", notes=[("repos/o/n/gotchas/a", "BODY A"), ("topics/b", "BODY B " * 50)])
    ctx = make_ctx(project, tmp_path, brain_pack=pack, brain_vault="/v", brain_repo="o/n")
    b = build_brief(ctx)
    ids = [s.id for s in b.sections]
    assert "brain_note:repos/o/n/gotchas/a" in ids and "brain_note:topics/b" in ids and "brain" in ids
    note = next(s for s in b.sections if s.id == "brain_note:topics/b")
    assert note.source == "topics/b" and note.chars > 300
    check_sections(b)


def test_a_shortened_progress_entry_is_flagged_as_cut(project: Project, tmp_path: Path, monkeypatch) -> None:
    from mifal.runtime import brief as brief_mod

    ctx = make_ctx(project, tmp_path)
    full = build_brief(ctx)
    assert not next(s for s in full.sections if s.id == "progress").cut
    monkeypatch.setattr(brief_mod, "MAX_PROMPT_BYTES", len(full.prompt.encode()) - 30)
    cut = build_brief(ctx)
    assert next(s for s in cut.sections if s.id == "progress").cut
    check_sections(cut)


def test_the_prompt_limit_cut_still_adds_up(project: Project, tmp_path: Path, monkeypatch) -> None:
    from mifal.runtime import brief as brief_mod

    ctx = make_ctx(project, tmp_path)
    monkeypatch.setattr(brief_mod, "MAX_PROMPT_BYTES", 300)
    b = build_brief(ctx)
    check_sections(b)
    assert any(s.cut for s in reconciled(b))


def test_reviewer_brief_sections(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path, role="reviewer", review_diff="diff --git a/x b/x\n+1\n")
    b = build_brief(ctx)
    ids = [s.id for s in b.sections]
    assert "diff" in ids and "agent_file" in ids
    check_sections(b)


def test_research_brief_sections(project: Project, tmp_path: Path) -> None:
    plan = step(1, "Planner", "agent", role="planner", node_id="n_plan")
    d = tmp_path / "run" / "steps" / plan.id
    d.mkdir(parents=True)
    (d / "output.md").write_text("THE PLAN")
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", steps=[plan])
    b = build_research_brief(ResearchBriefContext(
        project=project, run=rec, run_dir=tmp_path / "run", node_name="Research", step=plan, question="Q?",
        index=1, siblings=["Q?"], issue=GhIssueDetail(number=7, title="T", body="B"), agent_body="PERSONA",
        allow_curl=False))
    assert {"agent_file", "runtime_rules", "issue", "plan", "question", "step"} <= {s.id for s in b.sections}
    check_sections(b)


def test_repair_and_findings_check_sections(project: Project) -> None:
    rec = RunRecord(ticket="1", seq=1, kind="issue", created_at="2026-01-01T00:00:00+00:00")
    b = build_repair_brief(RepairBriefContext(project=project, run=rec, target="n1", name="Run tests", reason="boom",
                                               brain_hub="HUB", brain_menu="- [[a]] x", brain_vault="/v", brain_repo="o/n"))
    ids = [s.id for s in b.sections]
    assert "problem" in ids and "step" in ids and "brain" in ids and "runtime_rules" in ids
    check_sections(b)
    c = build_findings_check_brief(project, rec, "Title", [(1, Finding(severity="blocking", summary="x"))])
    assert {"runtime_rules", "findings"} <= {s.id for s in c.sections}
    check_sections(c)


# ---- reconcile ----


def test_reconcile_adds_the_remainder_and_trims_when_over() -> None:
    secs = [PromptSection(id="a", title="A", source="x", chars=100), PromptSection(id="b", title="B", source="x", chars=50)]
    out = cr.reconcile(secs, 170)
    assert sum(s.chars for s in out) == 170 and out[-1].id == "separators" and out[-1].chars == 20
    out = cr.reconcile(secs, 120)
    assert sum(s.chars for s in out) == 120 and next(s for s in out if s.id == "a").cut


# ---- hidden context ----


def test_a_claude_ai_command_is_personal_and_repo_skills_are_repo(tmp_path: Path) -> None:
    repo, home = tmp_path / "repo", tmp_path / "home"
    (repo / ".claude" / "skills" / "my-skill").mkdir(parents=True)
    (home / ".claude" / "skills" / "deep-research").mkdir(parents=True)
    session = {
        "init": {
            "model": "claude-sonnet-5-5", "tools": ["Read", "Bash", "mcp__claude_ai_eifo__find"],
            "mcp_servers": [{"name": "claude.ai eifo", "status": "connected"}],
            "skills": ["my-skill", "deep-research", "mifal-brain:brain", "simplify"],
            "plugins": [{"name": "mifal-brain", "path": "/x/plugins/mifal-brain"}, {"name": "design-sync", "path": "/home/u/.claude/p"}],
            "slash_commands": ["compact", "my-skill"],
        },
        "commands_changed": [{"commands": [{"name": "claude.ai eifo:what_to_watch_tonight (MCP)"}]}],
    }
    items, facts = cr.hidden_from_session(session, repo_root=repo, home=home, mifal_dir=Path("/x/plugins"))
    origin = {i.name: i.origin for i in items}
    assert origin["claude.ai eifo:what_to_watch_tonight (MCP)"] == "personal"
    assert origin["claude.ai eifo"] == "personal" and origin["mcp__claude_ai_eifo__find"] == "personal"
    assert origin["Read"] == "mifal" and origin["mifal-brain"] == "mifal" and origin["mifal-brain:brain"] == "mifal"
    assert origin["my-skill"] == "repo" and origin["deep-research"] == "personal" and origin["simplify"] == "mifal"
    assert origin["design-sync"] == "personal"
    assert "compact" not in origin  # a built-in command is not listed
    assert facts == {"model": "claude-sonnet-5-5", "tool_count": 3}


def test_no_session_means_no_hidden_items() -> None:
    assert cr.hidden_from_session(None)[0] == []


# ---- per-turn usage ----


def _assistant(blocks, usage, message_id="m1", parent=None) -> AssistantMessage:
    return AssistantMessage(content=blocks, model="m", usage=usage, message_id=message_id, parent_tool_use_id=parent)


def _u(inp: int, cr_: int, cw: int, out: int = 10) -> dict:
    return {"input_tokens": inp, "cache_read_input_tokens": cr_, "cache_creation_input_tokens": cw, "output_tokens": out}


def test_each_turns_usage_goes_in_the_trace_and_tool_results_get_tokens() -> None:
    m = TraceMapper()
    e1 = m.map(_assistant([ToolUseBlock(id="t1", name="Bash", input={"command": "ls"})], _u(5, 1000, 200), "m1"))
    assert e1[0].data == {
        "usage": {"input": 5, "cache_read": 1000, "cache_write": 200, "output": 10}, "context": 1205, "turn": 1,
        "compaction": False,
    }
    # a second message of the same API response is not a new turn
    again = m.map(_assistant([TextBlock(text="hi")], _u(5, 1000, 200), "m1"))
    assert again[0].data is None
    # a sub-agent's message is not a turn of this session
    assert m.map(_assistant([TextBlock(text="x")], _u(1, 1, 1), "m9", parent="t1"))[0].data is None
    res = m.map(UserMessage(content=[ToolResultBlock(tool_use_id="t1", content="x" * 700)]))
    assert res[0].data == {"tokens": 200}
    e2 = m.map(_assistant([TextBlock(text="next")], _u(5, 1500, 100), "m2"))
    assert e2[0].data["turn"] == 2 and e2[0].data["context"] == 1605 and not e2[0].data["compaction"]


def test_compaction_is_marked_by_the_cli_message_and_by_a_big_drop() -> None:
    m = TraceMapper()
    m.map(_assistant([TextBlock(text="a")], _u(0, 90000, 0), "m1"))
    m.map(SystemMessage(subtype="compact_boundary", data={}))
    assert m.map(_assistant([TextBlock(text="b")], _u(0, 20000, 0), "m2"))[0].data["compaction"]
    m2 = TraceMapper()
    m2.map(_assistant([TextBlock(text="a")], _u(0, 90000, 0), "m1"))
    assert m2.map(_assistant([TextBlock(text="b")], _u(0, 30000, 0), "m2"))[0].data["compaction"]
    assert not m2.map(_assistant([TextBlock(text="c")], _u(0, 31000, 0), "m3"))[0].data["compaction"]


def test_trace_stats_lists_turns_and_the_five_heaviest_results() -> None:
    entries = []
    for n in range(7):
        entries.append({"seq": 2 * n, "kind": "tool_use", "tool": "Read", "tool_use_id": f"t{n}", "input": {"file_path": f"f{n}.py"},
                        "data": {"usage": {"input": 1, "cache_read": 100 * n, "cache_write": 0, "output": 1}, "context": 100 * n + 1, "turn": n + 1}})
        entries.append({"seq": 2 * n + 1, "kind": "tool_result", "tool": "Read", "tool_use_id": f"t{n}", "data": {"tokens": 10 * (n + 1)}})
    turns, heaviest = cr.trace_stats(entries)
    assert [t.context for t in turns] == [100 * n + 1 for n in range(7)]
    assert [w.tokens for w in heaviest] == [70, 60, 50, 40, 30]
    assert heaviest[0].label == "f6.py" and heaviest[0].seq == 13


# ---- warnings (a fake history, a fake clock) ----


def _report(role: str = "coder", prompt: int = 1000, section: int = 100, days_ago: int = 1, hidden=None) -> ContextReport:
    return ContextReport(
        role=role, created_at=(NOW - timedelta(days=days_ago)).isoformat(), prompt_tokens=prompt,
        sections=[PromptSection(id="brain", title="Brain briefing", source="b", chars=section * 4, tokens=section)],
        hidden=hidden or [],
    )


def test_warning_fires_over_the_prompt_limit_only() -> None:
    assert [w.code for w in cr.warnings(_report(prompt=20_001), [], 20_000)] == ["prompt_large"]
    assert cr.warnings(_report(prompt=20_000), [], 20_000) == []
    assert [w.code for w in cr.warnings(_report(prompt=6_000), [], 5_000)] == ["prompt_large"]


def test_warning_fires_over_twice_the_median_of_the_history() -> None:
    history = [_report(section=s) for s in (100, 110, 90, 100)]  # median 100
    assert cr.warnings(_report(section=200), history) == []  # exactly 2x is not over
    w = cr.warnings(_report(section=201), history)
    assert [(x.code, x.section) for x in w] == [("section_growth", "brain")]
    assert cr.warnings(_report(section=201), history[:2]) == []  # too little history to call it growth


def test_a_personal_item_warns_and_a_repo_item_does_not() -> None:
    from mifal.schemas import HiddenItem

    mine = [HiddenItem(kind="skill", name="deep-research", origin="personal")]
    assert [w.code for w in cr.warnings(_report(hidden=mine), [])] == ["personal_setup"]
    assert cr.warnings(_report(hidden=[HiddenItem(kind="skill", name="s", origin="repo")]), []) == []


def test_scan_reads_the_last_30_days_of_one_role(project: Project) -> None:
    root = RuntimePaths(project).root
    for ticket, role, days in (("1", "coder", 2), ("2", "coder", 40), ("3", "planner", 3)):
        d = root / ticket / "runs" / "1" / "steps" / "01-x"
        d.mkdir(parents=True)
        f = d / CONTEXT_JSON
        f.write_text(_report(role=role, days_ago=days).model_dump_json())
        ts = (NOW - timedelta(days=days)).timestamp()
        import os

        os.utime(f, (ts, ts))
    assert len(cr.scan(root, now=NOW)) == 2
    assert [r.role for r in cr.scan(root, now=NOW, role="coder")] == ["coder"]


def test_scan_evicts_cache_entries_of_reports_that_are_gone(project: Project) -> None:
    root = RuntimePaths(project).root
    d = root / "1" / "runs" / "1" / "steps" / "01-x"
    d.mkdir(parents=True)
    f = d / CONTEXT_JSON
    f.write_text(_report(role="coder", days_ago=1).model_dump_json())
    assert len(cr.scan(root, now=NOW)) == 1 and str(f) in cr._CACHE
    f.unlink()
    assert cr.scan(root, now=NOW) == [] and str(f) not in cr._CACHE


def test_repo_stats_medians_by_role_and_sections_over_time() -> None:
    reports = [
        ContextReport(role="coder", created_at="2026-12-10T00:00:00+00:00", start_tokens=s, peak_tokens=p,
                      sections=[PromptSection(id="brain", title="Brain", source="b", tokens=t)])
        for s, p, t in ((10, 100, 5), (30, 300, 7), (20, 200, 9))
    ]
    stats = cr.repo_stats(reports)
    assert (stats.roles[0].role, stats.roles[0].steps, stats.roles[0].median_start, stats.roles[0].median_peak) == ("coder", 3, 20, 200)
    assert stats.sections[0].median == 7 and stats.sections[0].points[0].day == "2026-12-10"


def test_warn_threshold_comes_from_config(project: Project) -> None:
    assert cr.warn_threshold(project) == cr.DEFAULT_WARN_PROMPT_TOKENS
    cfg = project.mifal_dir / "config.yaml"
    text = cfg.read_text() if cfg.exists() else ""
    cfg.write_text(text + "\ncontext:\n  warn_prompt_tokens: 12345\n")
    assert cr.warn_threshold(project) == 12345


# ---- a step run through the fake runner writes context.json; the API serves it ----


def test_a_finished_agent_step_has_a_context_json_that_adds_up(tmp_path: Path) -> None:
    from test_phase6_runtime import harness, run, steps

    async def main() -> None:
        h = harness(tmp_path, {"run-tests.sh": ["pass"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        coder = steps(rec, "Coder")[0]
        d = h.paths.step_dir(str(n), 1, coder.id)
        report = ContextReport.model_validate_json((d / CONTEXT_JSON).read_text())
        prompt = (d / "prompt.md").read_text()
        assert sum(s.chars for s in report.sections) == report.prompt_chars == len(prompt)
        assert all(s.source for s in report.sections) and report.role == "coder"
        assert report.estimate == "chars/3.5"
        assert not any(s.id == "worktree" and s.chars == 0 for s in report.sections)
        # the older step without a file has none
        check = steps(rec, "Run tests")[0]
        assert not (h.paths.step_dir(str(n), 1, check.id) / CONTEXT_JSON).exists()
        await h.rt.stop()

    run(main())
