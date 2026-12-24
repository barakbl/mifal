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
