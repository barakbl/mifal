"""scripts/phone_audit_night.py: one issue about the night's phone audit (#1508), with a fake GitHub."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))  # the script imports e2e_night from its own folder
_spec = importlib.util.spec_from_file_location("phone_audit_night", SCRIPTS / "phone_audit_night.py")
assert _spec and _spec.loader
pan = importlib.util.module_from_spec(_spec)
sys.modules["phone_audit_night"] = pan
_spec.loader.exec_module(pan)

RUN = "https://github.com/o/r/actions/runs/2"


class FakeGitHub:
    def __init__(self, issues: list[dict[str, Any]] | None = None) -> None:
        self.issues = list(issues or [])
        self.calls: list[str] = []

    def open_issues(self) -> list[dict[str, Any]]:
        return [i for i in self.issues if i.get("state", "open") == "open"]

    def create(self, title: str, body: str) -> int:
        number = 200 + len(self.issues)
        self.issues.append({"number": number, "title": title, "body": body, "user": {"login": pan.BOT}, "state": "open", "comments": []})
        self.calls.append("create")
        return number

    def _get(self, number: int) -> dict[str, Any]:
        return next(i for i in self.issues if i["number"] == number)

    def update(self, number: int, body: str) -> None:
        self._get(number)["body"] = body
        self.calls.append("update")

    def comment(self, number: int, body: str) -> None:
        self._get(number)["comments"].append(body)
        self.calls.append("comment")

    def close(self, number: int) -> None:
        self._get(number)["state"] = "closed"
        self.calls.append("close")


def report(tmp_path: Path, failures=(), stale=(), rules=(), missing=()) -> Path:
    f = tmp_path / "report.json"
    f.write_text(json.dumps({"judged": {"failures": list(failures), "stale": list(stale), "known": []}, "ruleFailures": list(rules), "missing": list(missing)}))
    return f


def run(path: Path, gh: FakeGitHub, result: str = "failure", *extra: str) -> int:
    return pan.main(["--repo", "o/r", "--run-url", RUN, "--report", str(path), "--result", result, *extra], gh=gh)


FAIL = ["/inbox | 360 | light | tab-bar: gone", "/inbox | 390 | dark | targets: small", "/triage | 360 | light | clipped: x"]


def test_a_red_night_opens_one_issue_with_the_failing_pages(tmp_path, capsys):
    gh = FakeGitHub()
    assert run(report(tmp_path, FAIL), gh) == 0
    assert gh.calls == ["create"]
    issue = gh.issues[0]
    assert issue["title"] == pan.TITLE and pan.MARKER in issue["body"] and RUN in issue["body"]
    assert "`/inbox`: 2 problem(s)" in issue["body"] and "`/triage`: 1 problem(s)" in issue["body"]
    assert "opened #200" in capsys.readouterr().out


def test_the_next_red_night_updates_and_comments_only_when_the_pages_changed(tmp_path):
    gh = FakeGitHub()
    run(report(tmp_path, FAIL), gh)
    gh.calls.clear()
    run(report(tmp_path, FAIL), gh)
    assert gh.calls == ["update"] and gh.issues[0]["comments"] == []
    run(report(tmp_path, FAIL[:2] + ["/deploy | 360 | light | x: y"]), gh)
    assert gh.calls == ["update", "update", "comment"] and len(gh.issues) == 1
    assert "Newly failing: `/deploy`" in gh.issues[0]["comments"][0] and "Fixed: `/triage`" in gh.issues[0]["comments"][0]


def test_stale_entries_rule_failures_and_missing_parts_are_red(tmp_path):
    gh = FakeGitHub()
    run(report(tmp_path, stale=["/a | 360 | light | r no longer fails"], rules=["fold test"], missing=["webkit part 2"]), gh)
    body = gh.issues[0]["body"]
    assert "`stale`" in body and "`rules test`" in body and "`missing`" in body


def test_a_missing_report_or_a_failed_job_without_failures_is_red(tmp_path):
    gh = FakeGitHub()
    run(tmp_path / "none.json", gh)
    assert gh.calls == ["create"] and "no report" in gh.issues[0]["body"]
    gh2 = FakeGitHub()
    run(report(tmp_path), gh2, "failure")
    assert gh2.calls == ["create"] and "left no list" in gh2.issues[0]["body"]


def test_a_green_night_closes_the_issue_with_a_comment(tmp_path):
    gh = FakeGitHub()
    run(report(tmp_path, FAIL), gh)
    gh.calls.clear()
    assert run(report(tmp_path), gh, "success") == 0
    assert gh.calls == ["comment", "close"] and gh.issues[0]["state"] == "closed"


def test_a_green_night_without_an_issue_does_nothing(tmp_path, capsys):
    gh = FakeGitHub()
    run(report(tmp_path), gh, "success")
    assert gh.calls == [] and "nothing to do" in capsys.readouterr().out


def test_an_issue_of_someone_else_or_without_the_marker_is_left_alone(tmp_path):
    gh = FakeGitHub([{"number": 5, "body": pan.MARKER, "user": {"login": "someone"}}, {"number": 6, "body": "x", "user": {"login": pan.BOT}}])
    run(report(tmp_path, FAIL), gh)
    assert gh.calls == ["create"]


def test_a_dry_run_writes_nothing(tmp_path, capsys):
    gh = FakeGitHub()
    run(report(tmp_path, FAIL), gh, "failure", "--dry-run")
    assert gh.calls == [] and "[dry run] would open an issue" in capsys.readouterr().out


def test_a_skipped_audit_is_not_judged(tmp_path, capsys):
    gh = FakeGitHub()
    assert run(tmp_path / "none.json", gh, "skipped") == 0 and gh.calls == []
