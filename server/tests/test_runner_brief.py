from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import Path

import pytest

from mifal.config import Project
from mifal.runtime import brief as brief_mod
from mifal.runtime.brief import BriefContext, FeedbackBrief, build_brief
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import GhComment, GhIssueDetail, GhReviewComment
from mifal.schemas import (
    AgentNode,
    CheckRunResult,
    Finding,
    RunRecord,
    StepRecord,
    VerdictOutput,
)


def step(index: int, name: str, ntype: str, **kw) -> StepRecord:
    sid = f"{index:02d}-{name.lower()}"
    base = dict(id=sid, index=index, node_id=name.lower(), node_type=ntype, node_name=name, status="succeeded",
                summary=f"{name} done")
    base.update(kw)
    return StepRecord.model_validate(base)


def make_ctx(project: Project, tmp_path: Path, **kw) -> BriefContext:
    run_dir = tmp_path / "run"
    steps = [
        step(1, "Planner", "agent", role="planner"),
        step(2, "Coder", "agent", role="coder", node_id="coder"),
        step(3, "Tests", "check"),
        step(4, "Review", "agent", role="reviewer", verdict="request_changes"),
        step(5, "Coder", "agent", role="coder", node_id="coder", attempt=2),
    ]
    for s in steps[:1]:
        d = run_dir / "steps" / s.id
        d.mkdir(parents=True)
        (d / "output.md").write_text("## Goal\n\nThe plan.\n")
    d = run_dir / "steps" / steps[1].id
    d.mkdir(parents=True)
    (d / "output.md").write_text("old coder summary")
    d = run_dir / "steps" / steps[2].id
    d.mkdir(parents=True)
    (d / "result.json").write_text(CheckRunResult(
        status="fail", summary="3 tests failing", details={"failed": ["a", "b", "c"]}).model_dump_json())
    d = run_dir / "steps" / steps[3].id
    d.mkdir(parents=True)
    (d / "verdict.json").write_text(VerdictOutput(verdict="request_changes", summary="Nope", findings=[
        Finding(severity="blocking", summary="Crash on None", file="a.py", line=3)]).model_dump_json())
    run = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", steps=steps, base_sha="abc123")
    issue = GhIssueDetail(number=7, title="Add thing", body="Please add the thing.", comments=[
        GhComment(id=i, author="bob", body=f"comment {i}", created_at="2026-01-01") for i in range(25)])
    node = AgentNode.model_validate({"id": "coder", "type": "agent", "name": "Coder", "position": {"x": 0, "y": 0}})
    base = dict(project=project, run=run, run_dir=run_dir, workflow=None, node=node, step=steps[4], role="coder",
                agent_body="You are the coder.", issue=issue, worktree=tmp_path / "wt", reason=None, findings=[],
                feedback=None)
    base.update(kw)
    return BriefContext(**base)


def test_realistic_brief(project: Project, tmp_path: Path) -> None:
    RuntimePaths(project).context_repo_md.parent.mkdir(parents=True, exist_ok=True)
    RuntimePaths(project).context_repo_md.write_text("# Repo\nPython project.")
    findings = [
        Finding(severity="nice_to_have", summary="Docs", reviewer="UX"),
        Finding(severity="blocking", summary="Crash on None", file="a.py", line=3, fix="Guard it", reviewer="Review"),
    ]
    ctx = make_ctx(project, tmp_path, reason="Tests failed: 3 tests failing", findings=findings)
    ctx.step.max_attempts = 4
    b = build_brief(ctx)
    p = b.prompt
    order = [p.index(x) for x in ("# Issue #7: Add thing", "## Repository context", "## Progress so far",
                                   "## Requested changes", "## Your step")]
    assert order == sorted(order)
    assert "comment 24" in p and "comment 5" in p and "comment 4\n" not in p  # latest 20 only
    assert "Python project." in p
    assert "### 01 Planner" in p and "The plan." in p and "output.md" in p
    assert "### 03 Tests" in p and "Status: **fail**" in p and "3 tests failing" in p and '"failed"' in p
    assert "### 04 Review" in p and "Crash on None" in p
    assert "### 02 Coder" in p and "old coder summary" in p
    assert "### 05" not in p  # the current step is not progress
    assert "**blocking** (Review) `a.py:3`: Crash on None\n   Fix: Guard it" in p
    assert "1. **blocking**" in p and "nice_to_have" not in p  # nice-to-haves are follow-ups, not in the fix brief
    assert "Do not act on nice-to-have items: they are saved as follow-ups." in p
    assert "only when it is cheap and safe" not in p
    assert "attempt 2 of 4" in p and "Tests failed: 3 tests failing" in p
    assert "PR review feedback" not in p
    assert b.system_prompt.startswith("You are the coder.")
    assert "## Runtime rules" in b.system_prompt and "runtime commits your changes" in b.system_prompt


def test_reviewer_brief_mentions_diff_and_verdict(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path, role="reviewer")
    b = build_brief(ctx)
    assert "git diff abc123" in b.prompt
    assert "structured verdict" in b.system_prompt and "nice_to_have" in b.system_prompt
    assert "critical/high to blocking" in b.system_prompt


def test_feedback_section(project: Project, tmp_path: Path) -> None:
    fb = FeedbackBrief(review_body="Please fix naming.", reviewer="alice", comments=[
        GhReviewComment(id=1, path="src/a.py", line=12, body="rename this"),
        GhReviewComment(id=2, path="README.md", body="typo")])
    p = build_brief(make_ctx(project, tmp_path, feedback=fb)).prompt
    assert "## PR review feedback" in p and "alice" in p and "Please fix naming." in p
    assert "- `src/a.py:12` — rename this" in p and "- `README.md` — typo" in p


def test_explore_run_has_no_issue(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path, issue=None, role="explorer")
    ctx.run.steps = [ctx.step]
    b = build_brief(ctx)
    assert "# Issue" not in b.prompt and "Progress so far" not in b.prompt
    assert b.prompt.startswith("## Your step") and "structured exploration" in b.prompt


def test_missing_files_fall_back_to_summary(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path)
    for f in (ctx.run_dir / "steps").rglob("*.*"):
        f.unlink()
    p = build_brief(ctx).prompt
    assert "Planner done" in p and "Tests done" in p


def test_plan_cap_and_overall_truncation(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path)
    (ctx.run_dir / "steps" / "01-planner" / "output.md").write_text("P" * 50_000)
    (ctx.run_dir / "steps" / "02-coder" / "output.md").write_text("C" * 50_000)
    p = build_brief(ctx).prompt
    assert 12_000 <= p.count("P") <= 12_300 and 4_000 <= p.count("C") <= 4_300
    assert "(truncated" in p

    RuntimePaths(project).context_repo_md.parent.mkdir(parents=True, exist_ok=True)
    RuntimePaths(project).context_repo_md.write_text("R" * 20_000)
    ctx.issue.body = "B" * 50_000  # type: ignore[union-attr]
    for c in ctx.issue.comments:  # type: ignore[union-attr]
        c.body = "x" * 10_000
    p2 = build_brief(ctx).prompt
    assert len(p2.encode()) <= brief_mod.MAX_PROMPT_BYTES + 200
    assert "details omitted" in p2  # oldest progress shortened first
    assert "then summarise what you did." in p2 and p2.rstrip().endswith("Either list may be empty.")  # the step contract survives


# ---- reviewers get the change itself (run 183: four reviews stopped at `git diff --stat`) --------------------

_PATCH_A = "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
_PATCH_LOCK = "diff --git a/uv.lock b/uv.lock\n--- a/uv.lock\n+++ b/uv.lock\n@@ -1 +1 @@\n-a\n+b\n"
_PATCH_BIN = "diff --git a/img.png b/img.png\nindex 1..2 100644\nBinary files a/img.png and b/img.png differ\n"


def test_reviewer_brief_includes_the_diff(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path, role="reviewer", review_diff=_PATCH_A + _PATCH_LOCK + _PATCH_BIN)
    b = build_brief(ctx)
    p = b.prompt
    assert "## The change" in p and "`git diff abc123`, 3 file(s)" in p
    assert "```diff\ndiff --git a/src/a.py b/src/a.py" in p and "+x = 2" in p
    assert "- `uv.lock` (lockfile)" in p and "- `img.png` (binary)" in p and "-a\n+b" not in p
    assert p.index("## The change") < p.index("## Your step")
    assert "under **The change** above" in p and "code they plug into" in p


def test_reviewer_rules_ask_to_check_claims_and_fixes(project: Project, tmp_path: Path) -> None:
    s = build_brief(make_ctx(project, tmp_path, role="reviewer")).system_prompt
    assert "Review the code, not the story about it" in s
    assert "open questions are leads to check, not facts" in s
    assert "breaks an invariant elsewhere" in s
    assert "touches nothing in your area, approve with no findings" in s


def test_only_reviewers_get_the_diff(project: Project, tmp_path: Path) -> None:
    p = build_brief(make_ctx(project, tmp_path, review_diff=_PATCH_A)).prompt  # the coder
    assert "## The change" not in p


def test_reviewer_without_diff_is_told_to_read_it_all(project: Project, tmp_path: Path) -> None:
    p = build_brief(make_ctx(project, tmp_path, role="reviewer")).prompt
    assert "## The change" not in p and "`git diff abc123` (all of it, not only `--stat`)" in p


def _patch(path: str, kb: float = 0.1) -> str:
    return f"diff --git a/{path} b/{path}\n+++ b/{path}\n" + f"+{path[:20]:20}\n" * int(kb * 1024 / 22)


def _files_shown(section: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+)", section, re.M)


def test_review_diff_shows_code_first_then_tests_then_docs() -> None:
    patch = _patch("docs/a.md") + _patch("server/b.py") + _patch("server/tests/test_b.py") + _patch("web/src/c.tsx")
    assert _files_shown(brief_mod.review_diff_section(patch, "abc")) == [
        "server/b.py", "web/src/c.tsx", "server/tests/test_b.py", "docs/a.md"]


def test_review_diff_cap_lists_what_does_not_fit_and_still_shows_the_small_files_after_it() -> None:
    patch = _patch("a.py", 40) + _patch("b.py", 40) + _patch("c.py")
    section = brief_mod.review_diff_section(patch, "abc")
    assert _files_shown(section) == ["a.py", "c.py"]
    assert "- `b.py` (too large to show, " in section
    assert len(section.encode()) < brief_mod.REVIEW_DIFF_CAP + 2048


@pytest.mark.parametrize(("agent", "paths", "own"), [
    ("agent-ui.md", [], ["web/src/c.tsx"]),
    ("agent-ux-mifal.md", [], ["web/src/c.tsx"]),
    ("agent-docs.md", [], ["docs/a.md"]),
    ("agent-ui-ux.md", ["web/**"], ["web/src/c.tsx", "web/src/c.test.tsx"]),  # the node's own files
    ("agent-reviewer.md", [], []),
])
def test_a_reviewer_gets_its_own_files_that_did_not_fit(agent: str, paths: list[str], own: list[str]) -> None:
    """The shared part is the same for all, so a big server change used to leave the UI reviewer without one web file."""
    patch = _patch("docs/a.md", 5) + _patch("server/b.py", 54) + _patch("web/src/c.test.tsx", 5) + _patch("web/src/c.tsx", 5)
    assert _files_shown(brief_mod.review_diff_section(patch, "abc")) == ["server/b.py"]
    assert _files_shown(brief_mod.own_diff_section(patch, "abc", agent, paths)) == own


def test_own_files_have_a_limit_too_and_none_are_repeated() -> None:
    patch = _patch("server/b.py", 54) + _patch("web/a.tsx", 20) + _patch("web/b.tsx", 20)
    own = brief_mod.own_diff_section(patch, "abc", "agent-ui.md", [])
    assert _files_shown(own) == ["web/a.tsx"] and "too large to show" in own and "`web/b.tsx`" in own
    assert brief_mod.own_diff_section(_patch("web/a.tsx"), "abc", "agent-ui.md", []) == ""  # it was shown to all


def test_the_shared_part_stays_the_same_when_a_reviewer_gets_its_own_files(project: Project, tmp_path: Path) -> None:
    ctx = replace(_site_change_ctx(project, tmp_path), review_diff=_patch("server/b.py", 54) + _patch("web/a.tsx", 20))
    code, ui = (build_brief(replace(ctx, step=ctx.step.model_copy(update={"agent": a}))) for a in ("agent-reviewer.md", "agent-ui.md"))
    assert code.prompt[: code.shared_len] == ui.prompt[: ui.shared_len] and code.shared_len
    assert "## Your part of the change" in ui.prompt[ui.shared_len:] and "## Your part of the change" not in code.prompt
    assert "(details omitted)" not in ui.prompt  # the larger diff does not push the earlier steps out


def test_the_coder_reads_each_finding_once_and_no_nice_to_have(project: Project, tmp_path: Path) -> None:
    from mifal.runtime import finding_merge

    ctx = make_ctx(project, tmp_path)
    steps = [step(2, "Code review", "agent", role="reviewer", node_id="rev"), step(3, "UX review", "agent", role="reviewer", node_id="ux"),
             step(4, "All reviews", "join", node_id="join", outcome="fail")]
    said = Finding(severity="should_fix", summary="The timer is never cleared", file="a.ts", line=4, fix="Clear it on unmount.")
    same = Finding(severity="should_fix", summary="A timer that is never cleared", file="a.ts", line=5)
    other = Finding(severity="blocking", summary="Nobody passed this one on")
    nice = Finding(severity="nice_to_have", summary="Rename the hook")
    for s, found in ((steps[0], [said, nice]), (steps[1], [same, other])):
        (ctx.run_dir / "steps" / s.id).mkdir(parents=True)
        (ctx.run_dir / "steps" / s.id / "verdict.json").write_text(VerdictOutput(
            verdict="request_changes", summary=f"{s.node_name} read it all.", findings=found).model_dump_json())
    (ctx.run_dir / "steps" / steps[2].id).mkdir(parents=True)
    finding_merge.save(ctx.run_dir / "steps" / steps[2].id, [
        finding_merge.MergedFinding(finding=said, members=[(steps[0].id, 0), (steps[1].id, 0)])])
    run = ctx.run.model_copy(update={"steps": steps})
    p = build_brief(replace(ctx, run=run, step=ctx.step.model_copy(update={"index": 5}), findings=[said])).prompt
    assert p.count("The timer is never cleared") == 1 and p.count("Clear it on unmount.") == 1  # under Requested changes
    assert "A timer that is never cleared" not in p  # the same problem in other words
    assert "Nobody passed this one on" in p  # nothing is lost
    assert "Rename the hook" not in p
    assert "Code review read it all." in p and p.count("1 finding(s) to fix: see Requested changes.") == 2


def test_review_diff_fence_outgrows_backticks_in_the_patch() -> None:
    patch = "diff --git a/README.md b/README.md\n+++ b/README.md\n+```python\n+x\n+```\n"
    section = brief_mod.review_diff_section(patch, "abc")
    assert "````diff\n" in section and section.rstrip().endswith("````")
    assert brief_mod.review_diff_section("", "abc") == ""


def test_conflict_section_lists_the_files_and_what_to_do(project: Project, tmp_path: Path) -> None:
    fb = FeedbackBrief(review_body="", reviewer="mifal merge manager", comments=[], conflict=True,
                       conflict_files=["src/a.py", "README.md"], base="main")
    p = build_brief(make_ctx(project, tmp_path, feedback=fb)).prompt
    assert "## Merge conflict" in p and "PR review feedback" not in p
    assert "git merge origin/main" in p and "- `src/a.py`" in p and "- `README.md`" in p
    assert "git commit --no-edit" in p


def test_conflict_section_for_a_clean_merge(project: Project, tmp_path: Path) -> None:
    fb = FeedbackBrief(review_body="", reviewer="m", comments=[], conflict=True, base="main")
    assert "the merge was clean" in build_brief(make_ctx(project, tmp_path, feedback=fb)).prompt


def test_complete_tests_rule_only_for_the_coder_with_a_test_check_after_it(project: Project, tmp_path: Path) -> None:
    from mifal.runtime.brief import COMPLETE_TESTS_RULE

    ctx = make_ctx(project, tmp_path)

    def system(**kw) -> str:
        return build_brief(replace(ctx, **kw)).system_prompt

    assert COMPLETE_TESTS_RULE in system(test_after_coder=True)
    assert COMPLETE_TESTS_RULE not in system()
    assert COMPLETE_TESTS_RULE not in system(role="reviewer", test_after_coder=True)
    assert COMPLETE_TESTS_RULE not in system(role="planner", test_after_coder=True)


def _as_reviewer(ctx: BriefContext, name: str, body: str, **kw) -> BriefContext:
    node_kw = {"id": name.lower(), "type": "agent", "name": name, "position": {"x": 0, "y": 0}, "role": "reviewer"}
    node_kw.update(kw.pop("node", {}))
    node = AgentNode.model_validate(node_kw)
    return replace(ctx, node=node, agent_body=body, **kw)


def _realistic_diff() -> str:
    return "".join(
        f"diff --git a/src/m{i}.py b/src/m{i}.py\n--- a/src/m{i}.py\n+++ b/src/m{i}.py\n@@ -1,3 +1,4 @@\n"
        + "".join(f"+value_{i}_{j} = compute({j})\n" for j in range(30))
        for i in range(25)
    )


def test_reviewers_of_a_round_share_system_prompt_and_most_of_the_brief(project: Project, tmp_path: Path) -> None:
    diff = _realistic_diff()
    assert len(diff.encode()) > 20_000
    prev = [Finding(severity="should_fix", summary="Unique old finding", file="a.py", line=1, reviewer="UI")]
    base = make_ctx(project, tmp_path, role="reviewer", review_diff=diff)
    a = build_brief(_as_reviewer(base, "Code review", "You are the **Code reviewer**."))
    b = build_brief(_as_reviewer(
        base, "UI review", "You are the **UI reviewer**.", previous_findings=prev, node={"paths": ["web/src/**"]},
    ))
    assert a.system_prompt == b.system_prompt
    assert "You are the **Code reviewer**" not in a.system_prompt and "UI reviewer" not in b.system_prompt
    pa, pb = a.prompt.encode(), b.prompt.encode()
    common = len(os.path.commonprefix([pa, pb]))
    assert common >= 0.9 * min(len(pa), len(pb)), (common, len(pa), len(pb))
    # the shared part holds the diff; what follows it is the role
    assert a.prompt[:common].count("value_24_29") == 1
    # each reviewer still gets its own role text, previous findings and paths note, after the diff
    assert b.prompt.index("value_24_29") < b.prompt.index("## Your role") < b.prompt.index("UI reviewer")
    assert "## Your files" in b.prompt and "`web/src/**`" in b.prompt
    assert b.prompt.index("value_24_29") < b.prompt.index("Unique old finding")
    assert "## Your files" not in a.prompt and "Unique old finding" not in a.prompt
    assert "You are the **Code reviewer**." in a.prompt and "You are the **Code reviewer**." not in b.prompt


def test_reviewer_with_curl_has_the_same_system_prompt_and_a_different_tail(project: Project, tmp_path: Path) -> None:
    diff = _realistic_diff()
    base = make_ctx(project, tmp_path, role="reviewer", review_diff=diff)
    plain = build_brief(_as_reviewer(base, "Code review", "You are R1."))
    curl = build_brief(_as_reviewer(base, "Docs review", "You are R2.", node={"allow_curl": True}))
    assert plain.system_prompt == curl.system_prompt
    assert brief_mod.CURL_REVIEWER_RULE in curl.prompt and brief_mod.CURL_REVIEWER_RULE not in plain.prompt
    assert brief_mod.CURL_REVIEWER_RULE not in curl.system_prompt
    assert curl.prompt.index("value_24_29") < curl.prompt.index(brief_mod.CURL_REVIEWER_RULE)


def test_non_reviewer_roles_keep_their_body_in_the_system_prompt(project: Project, tmp_path: Path) -> None:
    b = build_brief(make_ctx(project, tmp_path))
    assert b.system_prompt.startswith("You are the coder.") and "## Your role" not in b.prompt


def _design_issue(ref: str = "7-settings") -> GhIssueDetail:
    return GhIssueDetail(number=7, title="Build settings", body=f"<!-- mifal:design {ref} -->\n## Goal\n\nBuild it.", comments=[])


def spec_node() -> AgentNode:
    return AgentNode.model_validate({"id": "n_rev_spec", "type": "agent", "name": "Spec review", "agent": "agent-spec.md", "position": {"x": 0, "y": 0}})


def test_the_spec_reviewer_of_a_ticket_made_from_a_design_gets_its_screenshots_next_to_the_built_ones(project: Project, tmp_path: Path) -> None:
    import json

    shots = tmp_path / "wt" / "docs" / "design" / "7-settings" / "screenshots"
    (shots / "360-light").mkdir(parents=True)
    (shots / "360-light" / "main--empty.png").write_bytes(b"png")
    (shots / "index.json").write_text(json.dumps({"status": "ok", "shots": [
        {"screen": "Main", "state": "empty", "viewport": "360", "theme": "light", "file": "main--empty.png"},
        {"screen": "Main", "state": "gone", "viewport": "360", "theme": "dark", "file": "main--gone.png"},  # no file
    ]}))
    built = tmp_path / "run" / "spec-shots"
    (built / "main--empty").mkdir(parents=True)
    (built / "main--empty" / "360-light.png").write_bytes(b"png")
    (built / "index.json").write_text(json.dumps({"shots": [
        {"requirement": "R1", "screen": "Main", "state": "empty", "viewport": "360", "theme": "light", "file": "main--empty/360-light.png"}]}))
    p = build_brief(make_ctx(project, tmp_path, role="reviewer", issue=_design_issue(), node=spec_node())).prompt
    assert "## Design" in p and "docs/design/7-settings/" in p
    assert f"Main · empty · 360 · light: design {shots / '360-light' / 'main--empty.png'} | built {built / 'main--empty' / '360-light.png'}" in p
    assert "main--gone.png" not in p and "reference, not the implementation" in p
    assert p.index("## Design") < p.index("## Your step")


def test_the_design_section_is_for_the_spec_reviewer_of_marked_tickets_and_never_fails(project: Project, tmp_path: Path) -> None:
    coder = build_brief(make_ctx(project, tmp_path / "coder", issue=_design_issue())).prompt
    assert "## Design" not in coder
    plain = build_brief(make_ctx(project, tmp_path / "plain", role="reviewer", node=spec_node())).prompt
    assert "## Design" not in plain
    ui = build_brief(make_ctx(project, tmp_path / "ui", role="reviewer", issue=_design_issue())).prompt  # any other reviewer
    assert "## Design" not in ui
    missing = build_brief(make_ctx(project, tmp_path / "missing", role="reviewer", issue=_design_issue(), node=spec_node())).prompt  # docs not merged yet
    assert "## Design" in missing and "not in this worktree" in missing and "`missing`" in missing


# ---- #739: the briefs stay small ----

# The reviewer brief of a change like #734 (150 lines in 7 files) must stay under this many characters. It was ~49k.
REVIEWER_BRIEF_BUDGET = 40_000


def _site_change_ctx(project: Project, tmp_path: Path):
    """A reviewer's brief for a #734-like run: a planner with a long plan, risk and an overlap, a coder report, a check."""
    from mifal.schemas import Overlap, PlannerOutput, Risk

    run_dir = tmp_path / "run"
    plan_md = "## Goal\n\n" + "The phone nav, the lightbox and the screenshot size on the public site.\n" * 60
    steps = [
        step(1, "Planner", "agent", role="planner", summary="Plan: phone nav, lightbox, screenshot size",
             risk=Risk(level="low", note="Static site files only."), files={"planner": "planner.json"}),
        step(2, "Coder", "agent", role="coder", node_id="coder", summary="Changed 7 files"),
        step(3, "Tests", "check", outcome="pass", summary="12 passed"),
        step(4, "Code review", "agent", role="reviewer", node_id="rev"),
    ]
    out = PlannerOutput(plan_md=plan_md, risk=Risk(level="low", note="Static site files only."), next="code", overlaps=[
        Overlap(ticket=50, files=["public/site.js"], kind="touches_same_code", note="")])
    for s in steps[:3]:
        (run_dir / "steps" / s.id).mkdir(parents=True)
    (run_dir / "steps" / steps[0].id / "output.md").write_text(plan_md + "\n## Overlaps\n\n- May conflict with #50\n")
    (run_dir / "steps" / steps[0].id / "planner.json").write_text(out.model_dump_json())
    (run_dir / "steps" / steps[1].id / "output.md").write_text("Coder report line.\n" * 120)
    (run_dir / "steps" / steps[2].id / "result.json").write_text(CheckRunResult(
        status="pass", summary="12 passed", details={"tests": ["t"] * 200}).model_dump_json())
    run = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", steps=steps, base_sha="abc123")
    issue = GhIssueDetail(number=7, title="Phone nav", body="Fix the phone nav on the public site. " * 40, comments=[])
    node = AgentNode.model_validate({"id": "rev", "type": "agent", "name": "Code review", "position": {"x": 0, "y": 0}})
    patch = "".join(
        f"diff --git a/public/f{i}.html b/public/f{i}.html\n--- a/public/f{i}.html\n+++ b/public/f{i}.html\n@@ -1,2 +1,22 @@\n"
        + "".join(f"+<p class=\"row\">line {i}.{k} of the phone navigation</p>\n" for k in range(20))
        for i in range(7)
    )
    RuntimePaths(project).context_repo_md.parent.mkdir(parents=True, exist_ok=True)
    RuntimePaths(project).context_repo_md.write_text("# Repo\n" + "A static site and a Python tool.\n" * 150)
    return BriefContext(
        project=project, run=run, run_dir=run_dir, workflow=None, node=node, step=steps[3], role="reviewer",
        agent_body="You review code.", issue=issue, worktree=tmp_path / "wt", reason=None, findings=[], feedback=None,
        review_diff=patch,
    )


def test_the_reviewer_brief_gives_the_plan_once_as_a_risk_line_and_the_overlaps(project: Project, tmp_path: Path) -> None:
    b = build_brief(_site_change_ctx(project, tmp_path))
    p = b.prompt
    assert "Risk: low — Static site files only." in p
    assert "May conflict with #50 in `public/site.js`" in p
    assert "The phone nav, the lightbox" not in p  # the plan's prose is a link away, not in the brief
    assert "Full output: " in p and "steps/01-planner/output.md" in p
    assert "Coder report line.\nCoder report line." not in p and "steps/02-coder/output.md" in p
    assert '"tests"' not in p and "Status: **pass** — 12 passed" in p


def test_the_reviewer_brief_splits_where_the_role_begins_and_stays_under_budget(project: Project, tmp_path: Path) -> None:
    ctx = _site_change_ctx(project, tmp_path)
    b = build_brief(ctx)
    shared, role = b.prompt[: b.shared_len], b.prompt[b.shared_len:]
    assert shared.endswith("\n\n") and "## The change" in shared and role.startswith("## Your role")
    assert len(shared) + len(role) < REVIEWER_BRIEF_BUDGET
    # the same brief with the full outputs of the earlier steps (what a reviewer got before #739) is at least 25% bigger
    old_progress = "\n\n".join(e[0] for e in brief_mod._progress(replace(ctx, role="coder")))
    new_progress = "\n\n".join(e[0] for e in brief_mod._progress(ctx))
    before = len(b.prompt) - len(new_progress) + len(old_progress)
    assert len(b.prompt) <= 0.75 * before, (len(b.prompt), before)
    # two reviewers of one round: the shared block is byte-identical, the role part differs
    other = build_brief(replace(ctx, agent_body="You review security."))
    assert other.prompt[: other.shared_len] == shared and other.prompt[other.shared_len:] != role


def test_the_planner_brief_lists_only_overlapping_tickets_and_leaves_the_api_out_for_a_site_issue(project: Project, tmp_path: Path) -> None:
    from mifal.runtime.in_flight import InFlight, overlapping

    flying = [
        InFlight(60, "Planner brief cache", "pr", ["server/src/mifal/runtime/brief.py"], ["Plan of 60.", "More."]),
        InFlight(61, "Telegram push", "run", ["server/src/mifal/telegram.py", "web/src/lib/api/telegram.ts"], ["x", "y"]),
        InFlight(62, "Public site gallery", "pr", ["public/site.js", "public/style.css"], ["z"]),
    ]
    issue_text = "Phone nav\nFix the phone nav, lightbox and screenshot size in public/index.html."
    kept = overlapping(flying, issue_text)
    assert [i.ticket for i in kept] == [62]
    assert brief_mod.wants_api_inventory(issue_text) is False
    assert brief_mod.wants_api_inventory("Change server/src/mifal/api.py") and brief_mod.wants_api_inventory("see web/src/lib/x.ts")
    assert not brief_mod.wants_api_inventory("a preserver/ thing")
    inventory = "- `GET /api/repos`\n" * 300
    ctx = make_ctx(project, tmp_path, role="planner", in_flight=kept, api_inventory="")
    big = replace(ctx, in_flight=flying, api_inventory=inventory)
    small_text, big_text = build_brief(ctx).prompt, build_brief(big).prompt
    assert "- #62 Public site gallery (PR): `public/site.js`, `public/style.css`" in small_text
    assert "- #60 " not in small_text and "\n## Current API and conventions\n" not in small_text
    assert "\n## Current API and conventions\n" in big_text
    assert len(small_text) <= 0.75 * len(big_text)


def test_a_re_review_brief_numbers_the_previous_findings_by_severity_and_asks_for_repeats(project: Project, tmp_path: Path) -> None:
    prev = [Finding(severity="nice_to_have", summary="Nice one", file="n.py"),
            Finding(severity="blocking", summary="Blocking one", file="b.py")]
    base = make_ctx(project, tmp_path, role="reviewer", review_diff="diff --git a/a b/a\n")
    brief = build_brief(_as_reviewer(base, "Code review", "You are the **Code reviewer**.", previous_findings=prev))
    assert "set its `repeats` to that number" in brief.prompt
    assert brief.prompt.index("1. **blocking**") < brief.prompt.index("2. **nice_to_have**")


def test_the_coder_is_told_to_stop_its_own_programs_with_mifal_agent_stop(project: Project, tmp_path: Path) -> None:
    """#1490: one line, and the command named as the brain search is (the installed `mifal` may be older than the server)."""
    from mifal.runtime.brief import stop_rule
    from mifal.runtime.roles import brain_search_prefix

    system = build_brief(make_ctx(project, tmp_path, role="coder")).system_prompt
    command = brain_search_prefix().removesuffix(" brain search") + " agent stop"
    assert f"Stop your own programs with `{command} NAME`" in system
    assert "never by searching for a name" in system and stop_rule() in system
    assert system.count("agent stop") == 1  # one line
    for role in ("reviewer", "planner"):  # they run no programs of their own
        (tmp_path / role).mkdir()
        assert "agent stop" not in build_brief(make_ctx(project, tmp_path / role, role=role)).system_prompt
