"""Issue #693: the Safety net check and net-first decisions as pure functions (docs/safety-net.md)."""

from __future__ import annotations

from mifal import net_check
from mifal.schemas import BehaviorChange


def test_a_refactor_is_the_label_or_a_title_that_starts_with_refactor():
    assert net_check.is_refactor(["Refactor"])
    assert net_check.is_refactor([], title="Refactor the parser")
    assert net_check.is_refactor([], risk_note="refactor only, no behavior change")
    assert not net_check.is_refactor(["bug"], title="Fix the refactor of x")


def test_reach_picks_the_scenarios_a_changed_file_touches():
    tags = {"a.spec.ts": {"http_route:get:/a"}, "b.spec.ts": {"http_route:get:/b"}}
    reach = {"a.spec.ts": {"files": ["src/a.py"], "surfaces": []}, "b.spec.ts": {"files": ["src/b.py"], "surfaces": []}}
    assert net_check.affected_scenarios(["src/a.py"], set(), tags, reach) == (["a.spec.ts"], "")
    scenarios, why = net_check.affected_scenarios(["src/zzz.py"], set(), tags, reach)
    assert scenarios == ["a.spec.ts", "b.spec.ts"] and "whole suite" in why  # a reach that picks nothing never runs nothing


def test_without_reach_the_tags_pick_and_then_the_whole_suite_runs():
    tags = {"a.spec.ts": {"x:a"}, "b.spec.ts": {"x:b"}}
    assert net_check.affected_scenarios(["src/a.py"], {"x:b"}, tags, {}) == (["b.spec.ts"], "")
    scenarios, why = net_check.affected_scenarios(["src/a.py"], set(), tags, {})
    assert scenarios == ["a.spec.ts", "b.spec.ts"] and "whole suite" in why  # never silently nothing


def test_read_reach_parses_the_text_and_ignores_garbage():
    assert net_check.read_reach('{"a.spec.ts": {"files": ["x.py"]}}') == {"a.spec.ts": {"files": ["x.py"], "surfaces": []}}
    assert net_check.read_reach("") == {} and net_check.read_reach("[1]") == {}


def test_a_new_surface_is_in_the_head_not_in_the_base_and_not_tagged():
    assert net_check.new_surfaces({"x:a", "x:b", "x:c"}, {"x:a"}, {"x:c"}) == ["x:b"]
    assert net_check.new_surfaces({"x:a"}, {"x:a"}, set()) == []  # an old uncovered surface is not this change's


def test_notes_are_one_bullet_per_scenario(tmp_path):
    folder = tmp_path / "e2e" / "net"
    (folder / "behavior-changes").mkdir(parents=True)
    (folder / "behavior-changes" / "7.md").write_text("# Notes\n- a.spec.ts: the button says Save now\n* `sub/b.spec.ts`: new copy\nplain text\n")
    assert net_check.read_notes(folder, 7) == [
        BehaviorChange(scenario="a.spec.ts", reason="the button says Save now"),
        BehaviorChange(scenario="sub/b.spec.ts", reason="new copy"),
    ]
    assert net_check.read_notes(folder, 8) == []


def test_changed_scenarios_ignore_added_ones_and_other_files():
    diff = [("A", "e2e/net/new.spec.ts"), ("M", "e2e/net/a.spec.ts"), ("D", "e2e/net/sub/b.spec.ts"), ("M", "src/x.py"), ("M", "e2e/net/harness/h.ts")]
    assert net_check.changed_scenarios(diff, "e2e/net") == ["a.spec.ts", "sub/b.spec.ts"]
    assert net_check.frozen_violations(diff, "e2e/net") == [
        "e2e/net/a.spec.ts", "e2e/net/harness/h.ts", "e2e/net/new.spec.ts", "e2e/net/sub/b.spec.ts"]


def judge(**kw):
    base = dict(affected=["a.spec.ts"], fallback="", failed=[], new=[], changed=[], notes=[], frozen=[])
    return net_check.judge(**{**base, **kw})


def test_judge_passes_and_lists_the_affected_scenarios():
    r = judge()
    assert r.status == "pass" and net_check.summary(r) == "1 scenario passed"


def test_judge_fails_for_a_broken_scenario_and_says_so():
    r = judge(failed=["a.spec.ts"])
    assert r.status == "fail" and r.broken == ["a.spec.ts"] and net_check.summary(r) == "A scenario broke: a.spec.ts"


def test_judge_fails_for_a_new_surface_without_a_scenario():
    r = judge(new=["http_route:get:/new"])
    assert r.status == "fail" and net_check.summary(r) == "A new surface has no scenario: http_route:get:/new"


def test_a_changed_scenario_needs_a_note_and_a_noted_one_is_a_behavior_change():
    r = judge(changed=["a.spec.ts"])
    assert r.status == "fail" and r.unexplained == ["a.spec.ts"] and "without a behavior-change note" in net_check.summary(r)
    noted = judge(changed=["a.spec.ts"], notes=[BehaviorChange(scenario="a.spec.ts", reason="copy")])
    assert noted.status == "pass" and noted.unexplained == []
    assert [c.reason for c in noted.behavior_changes] == ["copy"]
    assert net_check.summary(noted) == "1 scenario passed; behavior change noted (1 scenario updated)"


def test_a_frozen_net_fails_even_with_a_note():
    r = judge(changed=["a.spec.ts"], notes=[BehaviorChange(scenario="a.spec.ts", reason="copy")], frozen=["e2e/net/a.spec.ts"])
    assert r.status == "fail" and net_check.summary(r).startswith("The net is frozen for this ticket")


def test_failed_scenarios_come_from_the_output_else_all_of_them():
    out = "  1) [chromium] › sub/b.spec.ts:12:5 › it works\n"
    assert net_check.failed_from_output(out, ["a.spec.ts", "sub/b.spec.ts"]) == ["sub/b.spec.ts"]
    assert net_check.failed_from_output("boom", ["a.spec.ts", "b.spec.ts"]) == ["a.spec.ts", "b.spec.ts"]


def test_a_net_covers_the_plan_files_of_its_scope():
    assert net_check.covers("repo", [], "", ["x"])
    assert net_check.covers("area", [], "src/api", ["src/api/a.py", "src/api/sub/b.py"])
    assert not net_check.covers("area", [], "src/api", ["src/api/a.py", "src/web/b.py"])
    assert net_check.covers("paths", ["src/a.py"], "", ["src/a.py"]) and not net_check.covers("paths", ["src/a.py"], "", [])
    assert net_check.area_of(["src/api/a.py", "src/api/b.py"]) == "src/api" and net_check.area_of(["a.py"]) == ""


def test_the_brief_tells_the_coder_the_rules_and_the_reviewers_the_notes(tmp_path):
    folder = tmp_path / "e2e" / "net"
    (folder / "behavior-changes").mkdir(parents=True)
    (folder / "a.spec.ts").write_text("// @surface:http_route:get:/a\n")
    (folder / "behavior-changes" / "7.md").write_text("- a.spec.ts: copy\n")
    coder = net_check.brief_section("coder", folder, "e2e/net", 7, frozen=True)
    assert "behavior-changes/7.md" in coder and "frozen" in coder
    assert "frozen" not in net_check.brief_section("coder", folder, "e2e/net", 7, frozen=False)
    assert "`a.spec.ts`: copy" in net_check.brief_section("reviewer", folder, "e2e/net", 7, frozen=False)
    assert net_check.brief_section("planner", folder, "e2e/net", 7, frozen=False) == ""
    assert net_check.brief_section("coder", tmp_path / "none", "e2e/net", 7, frozen=False) == ""
