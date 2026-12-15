"""Risk from the diff: the scoring, the effective level, the modes in the merge rules, and the observe view."""

from __future__ import annotations

import os

import pytest
from api_helpers import R, ctx_of
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import ME, merge, merge_on, seed, state_of  # noqa: F401  (merge_on: autouse fixture)

from mifal import merge_manager as mm
from mifal import risk_diff
from mifal.db import RunRow
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import DiffFile, PrRef, Risk, RiskRules
from mifal.vcs.git import GitCli

RULES = RiskRules()


def f(path: str, added: int = 1, deleted: int = 0, removed: bool = False) -> DiffFile:
    return DiffFile(path=path, added=added, deleted=deleted, removed=removed)


# -- scoring: one test per rule kind and flag ---------------------------------------------------------------------


def test_a_workflow_file_is_high_by_rule():
    r = risk_diff.score([f(".github/workflows/ci.yml")], RULES)
    assert r.level == "high" and r.reasons[0].kind == "rule"
    assert "`.github/workflows/ci.yml`" in r.reasons[0].text


@pytest.mark.parametrize("path", ["package.json", "web/package-lock.json", "server/uv.lock", "requirements-dev.txt", "go.sum"])
def test_manifests_and_lockfiles_are_medium_by_rule(path):
    r = risk_diff.score([f(path)], RULES)
    assert r.level == "medium" and r.reasons[0].kind == "rule" and path in r.reasons[0].text


def test_a_plain_change_is_low_with_no_reason():
    r = risk_diff.score([f("src/app.py", 10, 2)], RULES)
    assert r.level == "low" and r.reasons == [] and r.lines == 12


def test_the_strictest_matching_rule_wins_whatever_the_order():
    rules = RiskRules(paths=[{"glob": "src/**", "level": "high"}, {"glob": "src/a.py", "level": "medium"}])
    assert risk_diff.score([f("src/a.py")], rules).level == "high"
    reordered = RiskRules(paths=list(reversed(rules.paths)))
    assert risk_diff.score([f("src/a.py")], reordered).level == "high"


def test_size_thresholds_medium_and_high():
    assert risk_diff.score([f("a.py", 800)], RULES).level == "low"
    medium = risk_diff.score([f("a.py", 801)], RULES)
    assert medium.level == "medium" and medium.reasons[0].kind == "size" and "801" in medium.reasons[0].text
    assert risk_diff.score([f("a.py", 1500), f("b.py", 600, 1)], RULES).level == "high"


def test_generated_files_and_lockfiles_do_not_count_as_lines():
    r = risk_diff.score([f("src/a.py", 10), f("web/package-lock.json", 5000), f("dist/app.js", 9000), f("x.snap", 3000)], RULES)
    assert r.lines == 10
    assert r.level == "medium"  # the lockfile still matches its manifest rule, but not the size


def test_flag_migration_from_the_path_and_from_the_planner():
    by_path = risk_diff.score([f("server/migrations/0004_add.py")], RULES)
    assert by_path.level == "high" and by_path.reasons[0].kind == "flag" and "migration" in by_path.reasons[0].text
    by_planner = risk_diff.score([f("src/a.py")], RULES, migration=True)
    assert by_planner.level == "high" and "Planner flagged a migration" in by_planner.reasons[0].text


def test_flag_deleted_test_file():
    r = risk_diff.score([f("tests/test_a.py", 0, 40, removed=True)], RULES)
    assert r.level == "medium" and "deletes the test file `tests/test_a.py`" in r.reasons[0].text
    assert risk_diff.score([f("tests/test_a.py", 3, 1)], RULES).level == "low"  # edited, not deleted


def test_globs_match_like_a_path_rule():
    assert risk_diff.glob_match("**/package.json", "package.json")
    assert risk_diff.glob_match("**/package.json", "web/package.json")
    assert not risk_diff.glob_match("*.py", "src/a.py")
    assert risk_diff.glob_match("src/**", "src/a/b.py")


@pytest.mark.parametrize("bad", [
    {"paths": [{"glob": "", "level": "high"}]},
    {"paths": [{"glob": "/abs", "level": "high"}]},
    {"paths": [{"glob": "a", "level": "critical"}]},
    {"medium_lines": 0},
    {"medium_lines": 900, "high_lines": 100},
    {"mode": "block"},
    {"paths": [{"glob": f"p{i}", "level": "low"} for i in range(101)]},
])
def test_invalid_rules_are_refused(bad):
    with pytest.raises(ValueError):
        RiskRules.model_validate(bad)


# -- the effective level -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("planner", ["low", "medium", "high"])
@pytest.mark.parametrize("diff", ["low", "medium", "high", None])
def test_the_effective_level_is_never_lower_than_the_planners(planner, diff):
    d = risk_diff.score([f(".github/workflows/x.yml")], RULES) if diff == "high" else None
    if diff == "medium":
        d = risk_diff.score([f("package.json")], RULES)
    if diff == "low":
        d = risk_diff.score([f("a.py")], RULES)
    e = risk_diff.effective(Risk(level=planner), d)
    assert risk_diff.ORDER[e.level] >= risk_diff.ORDER[planner]
    assert risk_diff.ORDER[e.level] >= risk_diff.ORDER[d.level if d else "low"]


def test_a_missing_planner_level_counts_as_high_and_the_reason_names_both():
    assert risk_diff.effective(None, None).level == "high"
    d = risk_diff.score([f(".github/workflows/ci.yml")], RULES)
    e = risk_diff.effective(Risk(level="medium"), d)
    assert e.reason == "High: touches `.github/workflows/ci.yml` (rule). The Planner said medium."
    assert (e.planner_level, e.diff_level) == ("medium", "high")


def test_merge_level_follows_the_mode():
    d = risk_diff.score([f(".github/workflows/ci.yml")], RULES)
    assert risk_diff.merge_level(Risk(level="low"), d, "observe") == "low"
    assert risk_diff.merge_level(Risk(level="low"), d, "off") == "low"
    assert risk_diff.merge_level(Risk(level="low"), d, "enforce") == "high"
    assert risk_diff.merge_level(None, None, "observe") == "high"


def test_the_pr_text_carries_the_reasons():
    d = risk_diff.score([f(".github/workflows/ci.yml")], RULES)
    text = "\n".join(risk_diff.risk_section(d, Risk(level="low")))
    assert "## Risk" in text and "touches `.github/workflows/ci.yml`" in text and "Observe mode" in text
    assert risk_diff.risk_section(None, Risk(level="low")) == []


def test_facts_from_a_real_git_diff(tmp_path):
    import subprocess

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True,
                       env={"GIT_TEMPLATE_DIR": os.environ["GIT_TEMPLATE_DIR"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp_path)})

    git("init", "-q", "-b", "main")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("x = 1\n")
    (tmp_path / "keep.py").write_text("a\n")
    git("add", "."), git("commit", "-qm", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    (tmp_path / "tests" / "test_a.py").unlink()
    (tmp_path / "keep.py").write_text("a\nb\nc\n")
    git("add", "-A"), git("commit", "-qm", "change")
    files = {x.path: x for x in risk_diff.facts_from_git(GitCli(tmp_path), tmp_path, base, "HEAD")}
    assert files["tests/test_a.py"].removed and not files["keep.py"].removed
    assert files["keep.py"].added == 2
    assert risk_diff.score(list(files.values()), RULES).level == "medium"


def test_a_file_renamed_into_the_workflows_folder_is_scored_by_its_new_path(tmp_path):
    import subprocess

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True,
                       env={"GIT_TEMPLATE_DIR": os.environ["GIT_TEMPLATE_DIR"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(tmp_path)})

    git("init", "-q", "-b", "main")
    (tmp_path / "ci.yml").write_text("on: push\njobs: {}\n# padding line one\n# padding line two\n")
    (tmp_path / "näme.txt").write_text("x\n")
    git("add", "."), git("commit", "-qm", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    git("mv", "ci.yml", ".github/workflows/ci.yml")
    git("mv", "näme.txt", "ünï.txt")
    git("commit", "-qm", "move")
    files = {x.path: x for x in risk_diff.facts_from_git(GitCli(tmp_path), tmp_path, base, "HEAD")}
    assert ".github/workflows/ci.yml" in files and "ci.yml" in files
    assert "ünï.txt" in files  # not C-quoted
    res = risk_diff.score(list(files.values()), RULES)
    assert res.level == "high"
    assert any(".github/workflows/ci.yml" in r.text for r in res.reasons)


# -- the merge rules in both modes ---------------------------------------------------------------------------------


def put_rules(live, **kw):
    r = live.put(f"{R}/risk-rules", json={**RULES.model_dump(mode="json"), **kw})
    assert r.status_code == 200, r.text


def store_diff(live, number: int, path: str) -> None:
    """The run of task `number` was scored: its diff touches `path`."""
    d = risk_diff.score([f(path)], RULES)
    with Session(ctx_of(live).engine) as s:
        row = s.exec(select(RunRow).where(RunRow.ticket == str(number))).one()
        row.risk_diff_json = d.model_dump_json()
        s.add(row)
        s.commit()


def test_the_default_mode_is_observe():
    assert RiskRules().mode == "observe"


def test_observe_never_changes_a_merge_decision(live):
    pr = seed(live, 20, "low")
    store_diff(live, 20, ".github/workflows/ci.yml")
    put_rules(live, mode="observe")
    assert merge(live) == {20: "merged"}
    assert state_of(live, pr) == "merged"


def test_enforce_makes_a_high_diff_wait_for_a_mark(live):
    pr = seed(live, 21, "low")
    store_diff(live, 21, ".github/workflows/ci.yml")
    put_rules(live, mode="enforce")
    assert merge(live, 21) == {21: "needs_review"}
    assert state_of(live, pr) == "open"
    live.post(f"{R}/issues/21/reviewed", json={"reviewed": True})
    assert merge(live, 21) == {21: "merged"}


def test_enforce_leaves_a_low_diff_alone(live):
    seed(live, 22, "low")
    store_diff(live, 22, "src/app.py")
    put_rules(live, mode="enforce")
    assert merge(live, 22) == {22: "merged"}


def test_the_attention_list_follows_the_mode(live):
    seed(live, 23, "low")
    mm.cache_viewer(ctx_of(live).engine, ME)  # the account mifal runs as, read by the sync: it is the default auto author
    store_diff(live, 23, ".github/workflows/ci.yml")

    def bucket() -> str:
        got = live.get("/api/attention").json()["items"]
        return next((i["kind"] for i in got if i.get("issue_number") == 23), "none")

    put_rules(live, mode="observe")
    before = bucket()
    put_rules(live, mode="enforce")
    after = bucket()
    assert (before, after) == ("none", "needs_review")


# -- the rules API and the observe view ---------------------------------------------------------------------------


def test_rules_api_validates(live):
    assert live.get(f"{R}/risk-rules").json()["mode"] == "observe"
    bad = {**RULES.model_dump(mode="json"), "medium_lines": 5000}
    assert live.put(f"{R}/risk-rules", json=bad).status_code == 422
    bad = {**RULES.model_dump(mode="json"), "paths": [{"glob": "", "level": "high"}]}
    assert live.put(f"{R}/risk-rules", json=bad).status_code == 422
    put_rules(live, mode="enforce")
    assert live.get(f"{R}/risk-rules").json()["mode"] == "enforce"


def merged_run(live, number: int, risk: str, *, stored: str | None, merged_ago_days: float = 1) -> int:
    from datetime import datetime, timedelta, timezone

    pr = seed(live, number, risk)
    merged_at = (datetime.now(timezone.utc) - timedelta(days=merged_ago_days)).isoformat(timespec="seconds")
    with Session(ctx_of(live).engine) as s:
        row = s.exec(select(RunRow).where(RunRow.ticket == str(number))).one()
        row.pr_state = "merged"
        row.pr_merged_at = merged_at
        if stored:
            row.risk_diff_json = risk_diff.score([f(stored)], RULES).model_dump_json()
        s.add(row)
        s.commit()
    # the run's record holds the PR state too: a later write of the record re-indexes from it
    index = RunIndex(ctx_of(live).project, ctx_of(live).engine)
    record = index.load(str(number), 1)
    record.pr = PrRef(number=pr, url=f"https://x/pull/{pr}", state="merged", merged_at=merged_at)
    save_record(index.paths, record)
    return pr


def preview(live, rules: RiskRules | None = None, refresh: bool = False) -> dict:
    body = {"rules": (rules or RULES).model_dump(mode="json"), "refresh": refresh}
    r = live.post(f"{R}/risk-rules/preview", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_preview_lists_the_last_30_days_from_stored_data_with_no_github_call(live):
    gh = ctx_of(live).runtime.ports.github
    merged_run(live, 30, "low", stored=".github/workflows/ci.yml")
    merged_run(live, 31, "low", stored="src/a.py")
    merged_run(live, 32, "low", stored="src/a.py", merged_ago_days=45)  # too old
    calls = len(gh.state.calls)
    out = preview(live)
    assert not any(c.startswith("list_pr_file") for c in gh.state.calls[calls:])
    assert out["total"] == 2 and out["would_wait"] == 1 and out["missing"] == 0
    by = {i["number"]: i for i in out["items"]}
    assert by[30]["would_wait"] and by[30]["diff_level"] == "high" and by[30]["planner_level"] == "low"
    assert "touches" in by[30]["reasons"][0]["text"]
    assert not by[31]["would_wait"] and by[31]["source"] == "stored"


def test_preview_scores_unsaved_rules(live):
    merged_run(live, 33, "low", stored="src/a.py")
    assert preview(live)["would_wait"] == 0
    edited = RiskRules(paths=[{"glob": "src/**", "level": "high"}])
    out = preview(live, edited)
    assert out["would_wait"] == 1 and out["items"][0]["diff_level"] == "high"
    assert live.get(f"{R}/risk-rules").json()["paths"] != [{"glob": "src/**", "level": "high"}]  # nothing was saved


def test_preview_reads_github_only_on_request_for_old_prs_and_caches(live):
    gh = ctx_of(live).runtime.ports.github
    pr = merged_run(live, 34, "low", stored=None)
    gh.set_pr_file_stats(pr, [(".github/workflows/ci.yml", 3, 1, False)])
    first = preview(live)
    assert first["missing"] == 1 and first["items"][0]["source"] == "missing"
    assert not any(c.startswith("list_pr_file_stats") for c in gh.state.calls)
    second = preview(live, refresh=True)
    assert second["items"][0]["source"] == "github" and second["would_wait"] == 1
    reads = [c for c in gh.state.calls if c.startswith("list_pr_file_stats")]
    assert len(reads) == 1
    third = preview(live, refresh=True)  # cached: no further call
    assert third["items"][0]["source"] == "stored" and third["would_wait"] == 1
    assert len([c for c in gh.state.calls if c.startswith("list_pr_file_stats")]) == 1


def test_preview_reads_at_most_100_prs(live, monkeypatch):
    from mifal import risk_preview

    monkeypatch.setattr(risk_preview, "MAX_GITHUB_READS", 2)
    gh = ctx_of(live).runtime.ports.github
    for n in (40, 41, 42):
        gh.set_pr_file_stats(merged_run(live, n, "low", stored=None), [("a.py", 1, 0, False)])
    out = preview(live, refresh=True)
    assert out["total"] == 3 and out["missing"] == 1
    assert len([c for c in gh.state.calls if c.startswith("list_pr_file_stats")]) == 2


# -- delivery through the engine ----------------------------------------------------------------------------------


def _deliver(tmp_path, rules: RiskRules | None):
    import asyncio

    from engine_stubs import Harness

    from mifal import merge_manager

    async def main():
        h = Harness(tmp_path)
        if rules is not None:
            merge_manager.set_risk_rules(h.engine, rules)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        return h, n

    return asyncio.run(main())


def test_delivery_scores_the_diff_and_the_pr_text_has_the_reasons(tmp_path):
    h, n = _deliver(tmp_path, RiskRules(paths=[{"glob": "**", "level": "high"}]))
    rec = h.record(n)
    assert rec.status == "succeeded", rec.error
    assert rec.risk_diff is not None and rec.risk_diff.level == "high" and rec.risk_diff.mode == "observe"
    body = h.gh.state.prs[0].body
    assert "## Risk" in body and "(rule)" in body
    assert any(c.startswith("add_labels") and "mifal:risk:high" in c for c in h.gh.state.calls)  # the label follows


def test_delivery_with_the_mode_off_computes_nothing(tmp_path):
    h, n = _deliver(tmp_path, RiskRules(mode="off"))
    rec = h.record(n)
    assert rec.status == "succeeded" and rec.risk_diff is None
    assert "## Risk" not in h.gh.state.prs[0].body
