from __future__ import annotations

from dataclasses import replace
from pathlib import Path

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
    assert p2.rstrip().endswith("then summarise what you did.")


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


def test_review_diff_cap_lists_the_rest_in_order() -> None:
    big = "diff --git a/b.py b/b.py\n+++ b/b.py\n" + "+y\n" * (brief_mod.REVIEW_DIFF_CAP // 3)
    section = brief_mod.review_diff_section(_PATCH_A + big + _PATCH_A.replace("a.py", "c.py"), "abc")
    assert "+x = 2" in section and "+y\n" not in section
    assert "- `b.py` (too large to show" in section and "- `src/c.py` (too large to show" in section
    assert len(section.encode()) < brief_mod.REVIEW_DIFF_CAP + 2048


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
