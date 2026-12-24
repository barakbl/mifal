"""scripts/e2e_night.py: one issue about the night's browser tests (#1391), with a fake GitHub."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_spec = importlib.util.spec_from_file_location("e2e_night", Path(__file__).resolve().parents[2] / "scripts" / "e2e_night.py")
assert _spec and _spec.loader
en = importlib.util.module_from_spec(_spec)
sys.modules["e2e_night"] = en  # dataclasses look their module up here
_spec.loader.exec_module(en)

PARTS = ["desktop-chromium-1", "mobile-1"]
RUN = "https://github.com/o/r/actions/runs/1"


class FakeGitHub:
    """Open issues in memory; every write is kept in `calls`."""

    def __init__(self, issues: list[dict[str, Any]] | None = None, fail: bool = False) -> None:
        self.issues = list(issues or [])
        self.calls: list[tuple[str, Any]] = []
        self.fail = fail

    def open_issues(self) -> list[dict[str, Any]]:
        if self.fail:
            raise en.GitHubError("GET failed: 502")
        return [i for i in self.issues if i.get("state", "open") == "open"]

    def create(self, title: str, body: str) -> int:
        number = 100 + len(self.issues)
        self.issues.append({"number": number, "title": title, "body": body, "user": {"login": en.BOT}, "state": "open", "comments": []})
        self.calls.append(("create", number))
        return number

    def _get(self, number: int) -> dict[str, Any]:
        return next(i for i in self.issues if i["number"] == number)

    def update(self, number: int, body: str) -> None:
        self._get(number)["body"] = body
        self.calls.append(("update", number))

    def comment(self, number: int, body: str) -> None:
        self._get(number)["comments"].append(body)
        self.calls.append(("comment", number))

    def close(self, number: int) -> None:
        self._get(number)["state"] = "closed"
        self.calls.append(("close", number))

    def writes(self) -> list[str]:
        return [c[0] for c in self.calls]


def make_spec(file: str, line: int, title: str, status: str, project: str = "desktop-chromium", message: str = "") -> dict:
    results = [{"status": "failed", "errors": [{"message": message}]}] if message else [{"status": "passed"}]
    return {"title": title, "file": file, "line": line, "tests": [{"projectName": project, "status": status, "results": results}]}


def write_report(folder: Path, part: str, specs: list[dict] | None = None, errors: list[dict] | None = None, nest: bool = False) -> None:
    """A Playwright JSON report; `nest` puts the specs inside a `describe` like a real one."""
    specs = specs if specs is not None else []
    suite = {"title": "x.spec.ts", "file": "x.spec.ts", "specs": [], "suites": [{"title": "group", "file": "x.spec.ts", "specs": specs}]} if nest else {"title": "x.spec.ts", "file": "x.spec.ts", "specs": specs}
    # the artifact folder of a download: one folder per artifact
    target = folder / f"e2e-night-json-{part}"
    target.mkdir(parents=True, exist_ok=True)
    (target / f"e2e-night-{part}.json").write_text(json.dumps({"suites": [suite], "errors": errors or []}))


def passing(folder: Path, parts: list[str] = PARTS) -> None:
    for p in parts:
        write_report(folder, p, [make_spec("a.spec.ts", 1, "ok", "expected")])


def run(folder: Path, gh: FakeGitHub, *extra: str) -> int:
    args = ["--repo", "o/r", "--run-url", RUN, "--reports", str(folder), *extra]
    for p in PARTS:
        args += ["--expect", p]
    return en.main(args, gh=gh)


def red(folder: Path, *failing: tuple[int, str]) -> None:
    write_report(folder, PARTS[0], [make_spec("overview.spec.ts", n, t, "unexpected", message=f"\x1b[31mError:\x1b[0m {t} broke\n  more") for n, t in failing])
    write_report(folder, PARTS[1], [make_spec("m.spec.ts", 3, "fine", "expected", "mobile")])


def test_the_first_red_night_opens_one_issue_with_the_marker_the_tests_and_the_run(tmp_path, capsys):
    red(tmp_path, (14, "the repo card"), (36, "opens the board"))
    gh = FakeGitHub()
    assert run(tmp_path, gh) == 0
    assert gh.writes() == ["create"]
    body = gh.issues[0]["body"]
    assert en.MARKER in body and RUN in body
    assert "overview.spec.ts:14 the repo card [desktop-chromium]" in body and "overview.spec.ts:36 opens the board" in body
    assert "\x1b" not in body and "Error: the repo card broke" in body and "more" not in body  # the first error line only
    assert "opened #100" in capsys.readouterr().out


def test_the_second_red_night_updates_the_same_issue_and_comments_only_when_the_list_changed(tmp_path):
    red(tmp_path, (14, "the repo card"), (36, "opens the board"))
    gh = FakeGitHub()
    run(tmp_path, gh)
    gh.calls.clear()
    # the same two tests fail again: the body is replaced, no comment
    run(tmp_path, gh)
    assert gh.writes() == ["update"] and len(gh.issues) == 1 and gh.issues[0]["comments"] == []
    # one is fixed and a new one fails: one comment that says both
    red(tmp_path, (36, "opens the board"), (46, "counts update"))
    gh.calls.clear()
    run(tmp_path, gh)
    assert gh.writes() == ["update", "comment"] and len(gh.issues) == 1
    comment = gh.issues[0]["comments"][0]
    assert "New:" in comment and "counts update" in comment and "Fixed:" in comment and "the repo card" in comment
    assert "counts update" in gh.issues[0]["body"] and "the repo card" not in gh.issues[0]["body"]


def test_a_green_night_closes_the_issue_with_a_comment_and_does_nothing_without_one(tmp_path):
    red(tmp_path, (14, "the repo card"))
    gh = FakeGitHub()
    run(tmp_path, gh)
    passing(tmp_path)
    gh.calls.clear()
    run(tmp_path, gh)
    assert gh.writes() == ["comment", "close"]
    assert gh.issues[0]["state"] == "closed" and RUN in gh.issues[0]["comments"][-1]
    gh.calls.clear()
    assert run(tmp_path, gh) == 0
    assert gh.calls == []  # green and no open issue: nothing to do


def test_a_run_that_broke_before_any_test_ran_opens_an_issue_and_never_closes_one(tmp_path):
    # no report at all: Playwright never started
    gh = FakeGitHub()
    assert run(tmp_path, gh) == 0
    assert gh.writes() == ["create"]
    body = gh.issues[0]["body"]
    assert "broken" in body and "`desktop-chromium-1` wrote no report" in body and "`mobile-1` wrote no report" in body
    # a red night put the list on the issue; the next night breaks: the issue stays open and keeps the list as "last known"
    other = FakeGitHub()
    red(tmp_path / "red", (14, "the repo card"))
    run(tmp_path / "red", other)
    broken = tmp_path / "broken"
    write_report(broken, PARTS[0], [], errors=[{"message": "Timed out waiting for the web server"}])
    write_report(broken, PARTS[1], [make_spec("m.spec.ts", 3, "fine", "expected", "mobile")])
    other.calls.clear()
    run(broken, other)
    assert other.writes() == ["update"] and other.issues[0]["state"] == "open"
    text = other.issues[0]["body"]
    assert "Last known failing tests" in text and "overview.spec.ts:14 the repo card" in text
    assert "`desktop-chromium-1` ran no test" in text and "Timed out waiting for the web server" in text


def test_one_missing_part_is_not_green_and_an_unreadable_report_is_broken(tmp_path):
    passing(tmp_path, [PARTS[0]])  # mobile-1 never reported
    gh = FakeGitHub()
    run(tmp_path, gh)
    assert gh.writes() == ["create"] and "`mobile-1` wrote no report" in gh.issues[0]["body"]
    bad = tmp_path / "bad"
    passing(bad, [PARTS[0]])
    target = bad / "e2e-night-json-mobile-1"
    target.mkdir()
    (target / "e2e-night-mobile-1.json").write_text("{not json")
    other = FakeGitHub()
    run(bad, other)
    assert "`mobile-1` wrote a report that cannot be read" in other.issues[0]["body"]


def test_a_test_nested_in_describe_is_found_and_a_flaky_one_is_not_red(tmp_path):
    write_report(tmp_path, PARTS[0], [make_spec("a.spec.ts", 5, "deep", "unexpected", message="boom")], nest=True)
    write_report(tmp_path, PARTS[1], [make_spec("m.spec.ts", 9, "wobbly", "flaky", "mobile")])
    gh = FakeGitHub()
    run(tmp_path, gh)
    body = gh.issues[0]["body"]
    assert "a.spec.ts:5 deep [desktop-chromium]" in body and "## Passed on the retry (1)" in body and "m.spec.ts:9 wobbly [mobile]" in body
    only_flaky = tmp_path / "flaky"
    write_report(only_flaky, PARTS[0], [make_spec("a.spec.ts", 1, "ok", "expected")])
    write_report(only_flaky, PARTS[1], [make_spec("m.spec.ts", 9, "wobbly", "flaky", "mobile")])
    other = FakeGitHub()
    run(only_flaky, other)
    assert other.calls == []  # green: a test that passed on its retry does not open an issue


def test_skipped_tests_do_not_count_as_a_run(tmp_path):
    write_report(tmp_path, PARTS[0], [make_spec("a.spec.ts", 1, "later", "skipped")])
    write_report(tmp_path, PARTS[1], [make_spec("m.spec.ts", 3, "fine", "expected", "mobile")])
    gh = FakeGitHub()
    run(tmp_path, gh)
    assert "`desktop-chromium-1` ran no test" in gh.issues[0]["body"]


def test_a_marker_in_someone_elses_issue_or_a_pull_request_is_ignored(tmp_path):
    red(tmp_path, (14, "the repo card"))
    gh = FakeGitHub([
        {"number": 5, "body": en.MARKER, "user": {"login": "someone"}, "state": "open", "comments": []},
        {"number": 6, "body": en.MARKER, "user": {"login": en.BOT}, "pull_request": {}, "state": "open", "comments": []},
    ])
    run(tmp_path, gh)
    assert gh.writes() == ["create"]  # a new issue, none of the two touched
    passing(tmp_path)
    gh.calls.clear()
    run(tmp_path, gh)
    assert {n for _, n in gh.calls} == {gh.issues[-1]["number"]}


def test_a_long_list_is_cut_at_fifty(tmp_path):
    write_report(tmp_path, PARTS[0], [make_spec("a.spec.ts", i, f"t{i}", "unexpected", message="x") for i in range(1, 61)])
    write_report(tmp_path, PARTS[1], [make_spec("m.spec.ts", 3, "fine", "expected", "mobile")])
    gh = FakeGitHub()
    run(tmp_path, gh)
    body = gh.issues[0]["body"]
    assert body.count("- `a.spec.ts:") == 50 and "and 10 more" in body and "## Failing tests (60)" in body


def test_a_long_list_that_does_not_change_gets_no_comment(tmp_path):
    write_report(tmp_path, PARTS[0], [make_spec("a.spec.ts", i, f"t{i}", "unexpected", message="x") for i in range(1, 61)])
    write_report(tmp_path, PARTS[1], [make_spec("m.spec.ts", 3, "fine", "expected", "mobile")])
    gh = FakeGitHub()
    run(tmp_path, gh)
    gh.calls.clear()
    run(tmp_path, gh)
    assert gh.writes() == ["update"] and gh.issues[0]["comments"] == []


def test_a_red_and_broken_night_keeps_the_tests_it_cannot_see_and_calls_none_fixed(tmp_path):
    red(tmp_path / "one", (14, "the repo card"), (36, "opens the board"))
    gh = FakeGitHub()
    run(tmp_path / "one", gh)
    # tonight desktop-1 wrote no report; mobile-1 reports one failure
    two = tmp_path / "two"
    write_report(two, PARTS[1], [make_spec("m.spec.ts", 3, "mobile one", "unexpected", "mobile", message="boom")])
    gh.calls.clear()
    run(two, gh)
    assert gh.writes() == ["update", "comment"]
    comment = gh.issues[0]["comments"][0]
    assert "New:" in comment and "mobile one" in comment and "Fixed:" not in comment
    body = gh.issues[0]["body"]
    assert "Not confirmed tonight" in body and "the repo card" in body and "opens the board" in body and "wrote no report" in body
    assert issue_keys(body) >= {"overview.spec.ts:14 the repo card [desktop-chromium]", "m.spec.ts:3 mobile one [mobile]"}


def issue_keys(body: str) -> set[str]:
    return set(en.keys_in(body))


def test_dry_run_writes_nothing_and_says_what_it_would_do(tmp_path, capsys):
    red(tmp_path, (14, "the repo card"))
    gh = FakeGitHub()
    assert run(tmp_path, gh, "--dry-run") == 0
    assert gh.calls == [] and gh.issues == []
    assert "[dry run] would open an issue" in capsys.readouterr().out


def test_a_github_error_exits_with_one_and_the_two_part_message(tmp_path, capsys):
    passing(tmp_path)
    assert run(tmp_path, FakeGitHub(fail=True)) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "\nnext: " in err


def test_no_expected_part_is_a_usage_error(tmp_path, capsys):
    assert en.main(["--repo", "o/r", "--run-url", RUN, "--reports", str(tmp_path)], gh=FakeGitHub()) == 2
    assert "next:" in capsys.readouterr().err


@pytest.mark.parametrize("text,want", [("\x1b[31mred\x1b[0m `code`\nsecond", "red 'code'"), ("\n\n  ", ""), ("x" * 300, "x" * 199 + "…")])
def test_clean_keeps_one_short_plain_line(text, want):
    assert en.clean(text) == want


def test_700_long_failures_fit_in_the_body_and_a_second_identical_night_gets_no_comment(tmp_path):
    long = "a very long test title that goes on and on " * 2
    specs = [make_spec("big.spec.ts", i, f"{long}{i}", "unexpected", message="x") for i in range(1, 701)]
    write_report(tmp_path, PARTS[0], specs)
    write_report(tmp_path, PARTS[1], [make_spec("m.spec.ts", 3, "fine", "expected", "mobile")])
    gh = FakeGitHub()
    run(tmp_path, gh)
    body = gh.issues[0]["body"]
    assert len(body) <= 65536
    assert len(en.keys_in(body)) == 700  # the whole list survived, compressed
    gh.calls.clear()
    run(tmp_path, gh)
    assert gh.writes() == ["update"] and gh.issues[0]["comments"] == []
