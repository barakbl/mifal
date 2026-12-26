"""scripts/phone_audit_comment.py: one PR comment from the reports of both engines (#1375), and the check job's verdict."""

import importlib.util
import json
from pathlib import Path

from mifal import merge_manager
from mifal.merge_manager import GhCheck

_spec = importlib.util.spec_from_file_location("phone_audit_comment", Path(__file__).resolve().parents[2] / "scripts" / "phone_audit_comment.py")
assert _spec and _spec.loader
pac = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pac)


def _report(failures=(), stale=()):
    return {"judged": {"failures": list(failures), "stale": list(stale), "known": []}, "results": []}


def test_both_engines_green_say_so_with_the_sizes_of_each():
    text = pac.comment({"chromium": _report(), "webkit": _report()}, "http://x", "abcdef123")
    assert text.startswith(pac.MARKER) and "Every page passes at 360, 390 and 768 px and the iPhone sizes (466, 951 and 669 px)" in text


def test_failures_name_their_engine_and_a_missing_report_is_said():
    text = pac.comment({"chromium": _report(["/inbox | 360 | light | tab-bar: gone"]), "webkit": None}, "http://x")
    assert "/inbox | 360 | light | tab-bar: gone [chromium]" in text
    assert "No report from webkit" in text


def test_the_check_fails_on_a_failure_a_stale_entry_or_a_missing_report():
    assert pac.check({"chromium": _report(), "webkit": _report()}) == []
    assert len(pac.check({"chromium": _report(), "webkit": None})) == 1
    assert len(pac.check({"chromium": _report(["a"], ["b"]), "webkit": _report()})) == 2


def test_main_reads_the_files_and_prints_nothing_without_any_report(tmp_path, capsys):
    ok = tmp_path / "c.json"
    ok.write_text(json.dumps(_report()))
    assert pac.main(["x", "http://u", "abc1234", f"chromium={ok}", f"webkit={tmp_path / 'none.json'}"]) == 0
    assert "No report from webkit" in capsys.readouterr().out
    assert pac.main(["x", "http://u", f"chromium={tmp_path / 'a.json'}", f"webkit={tmp_path / 'b.json'}"]) == 0
    assert capsys.readouterr().out == ""
    assert pac.main(["x", "--check", f"chromium={ok}", f"webkit={tmp_path / 'none.json'}"]) == 1


def test_the_phone_audit_is_a_required_check_and_a_pending_or_failed_one_blocks_the_merge():
    """#1376: `phone-audit` and its two engine jobs are no longer optional; only quarantine and stability are."""
    assert merge_manager.PHONE_AUDIT_CHECK not in merge_manager.OPTIONAL_CHECKS
    assert not set(merge_manager.PHONE_AUDIT_RUN_CHECKS) & merge_manager.OPTIONAL_CHECKS
    names = ["phone-audit", "phone-audit-run (chromium)", "phone-audit-run (webkit)", "stability", "server (1)"]
    for state in ("failure", "pending"):
        checks = [GhCheck(name=n, state=state, url="") for n in names]  # type: ignore[arg-type]
        assert [c.name for c in merge_manager.counted(checks)] == ["phone-audit", "phone-audit-run (chromium)", "phone-audit-run (webkit)", "server (1)"]


def test_a_skipped_phone_audit_does_not_block_a_pr_without_web_changes():
    """A job skipped by the path filter reads as success (github/gh.py), so a PR with no web change still merges."""
    from mifal.github.gh import _check_run_state  # the one place a conclusion becomes a state

    assert _check_run_state({"status": "completed", "conclusion": "skipped", "completed_at": "2026-12-24T00:00:00Z"}) == "success"


def test_the_phone_audit_jobs_never_hold_the_coder_back_while_pending():
    names = ["phone-audit", "phone-audit-run (chromium)", "phone-audit-run (webkit)", "server (1)"]
    checks = [GhCheck(name=n, state="pending", url="") for n in names]  # type: ignore[arg-type]
    assert [c.name for c in merge_manager.test_jobs(checks)] == ["server (1)"]


def test_a_failed_rules_test_makes_the_check_red_and_shows_in_the_comment():
    report = {"judged": {"failures": [], "stale": []}, "ruleFailures": ["phone-fold.spec.ts: the five tabs are straight"]}
    reports = {"webkit": report}
    assert pac.check(reports) == ["webkit: rules test failed: phone-fold.spec.ts: the five tabs are straight"]
    assert "rules test failed: phone-fold.spec.ts" in pac.comment(reports, "http://x")


# ---- #1481: WebKit in 3 parts ------------------------------------------------------------------------------------------


def _write(tmp_path, name: str, report: dict) -> str:
    p = tmp_path / name
    p.write_text(json.dumps(report))
    return str(p)


def test_parts_of_an_engine_are_one_comment_a_missing_part_is_named_and_fails_the_check(tmp_path):
    ok = {"judged": {"failures": [], "stale": []}}
    bad = {"judged": {"failures": ["/a | iphone-open | dark | open-failed: x"], "stale": []}}
    parts = [_write(tmp_path, "w1.json", ok), str(tmp_path / "w2.json"), _write(tmp_path, "w3.json", bad)]
    reports = pac._parse([f"webkit={','.join(parts)}", f"chromium={_write(tmp_path, 'c.json', ok)}"])
    assert list(reports) == ["webkit part 1", "webkit part 2", "webkit part 3", "chromium"] and reports["webkit part 2"] is None
    text = pac.comment(reports, "http://x")
    assert "No report from webkit part 2" in text and "[webkit part 3]" in text
    assert text.count("<!-- mifal:phone-audit -->") == 1
    problems = pac.check(reports)
    assert "webkit part 2: no report (the run did not finish)" in problems and any("webkit part 3: /a" in p for p in problems)


def test_three_green_parts_pass_and_say_the_iphone_sizes_once(tmp_path):
    ok = {"judged": {"failures": [], "stale": []}}
    paths = ",".join(_write(tmp_path, f"w{i}.json", ok) for i in (1, 2, 3))
    reports = pac._parse([f"webkit={paths}"])
    assert pac.check(reports) == []
    assert pac.comment(reports, "http://x").count("the iPhone sizes") == 1


def test_the_merged_report_holds_every_parts_results_failures_and_the_parts_that_are_missing(tmp_path):
    a = {"results": [{"route": "/a"}], "judged": {"failures": ["f1"], "known": [], "stale": []}, "ruleFailures": ["r1"]}
    b = {"results": [{"route": "/b"}], "judged": {"failures": [], "known": ["k"], "stale": ["s"]}}
    out = tmp_path / "merged" / "report.json"
    code = pac.main(["x", "--merge", str(out), f"webkit={_write(tmp_path, 'a.json', a)},{_write(tmp_path, 'b.json', b)},{tmp_path / 'none.json'}"])
    merged = json.loads(out.read_text())
    assert code == 0 and [r["route"] for r in merged["results"]] == ["/a", "/b"]
    assert merged["judged"] == {"failures": ["f1"], "known": ["k"], "stale": ["s"]} and merged["ruleFailures"] == ["r1"]
    assert merged["missing"] == ["webkit part 3"] and merged["parts"]["webkit part 1"] is True


def test_the_part_check_names_are_counted_like_the_old_engine_names():
    names = ["phone-audit", *merge_manager.PHONE_AUDIT_RUN_CHECKS, "server (1)"]
    checks = [GhCheck(name=n, state="pending", url="") for n in names]
    assert [c.name for c in merge_manager.counted(checks)] == names
    assert {"phone-audit-run (webkit 1)", "phone-audit-run (webkit 2)", "phone-audit-run (webkit 3)"} <= set(merge_manager.NON_TEST_CHECKS)


def test_the_scope_of_a_pull_request_is_named_and_a_page_choice_does_not_claim_every_page(monkeypatch):
    monkeypatch.setenv("PHONE_AUDIT_SCOPE", "4 of 68 views: /r/:repo/deploy")
    text = pac.comment({"chromium": _report()}, "http://x")
    assert "Checked: 4 of 68 views: /r/:repo/deploy" in text and "The checked pages pass at" in text and "Every page" not in text
    monkeypatch.setenv("PHONE_AUDIT_SCOPE", "all pages: index.css changed")
    assert "Every page passes" in pac.comment({"chromium": _report()}, "http://x")
    monkeypatch.delenv("PHONE_AUDIT_SCOPE")
    assert "Checked:" not in pac.comment({"chromium": _report()}, "http://x")
