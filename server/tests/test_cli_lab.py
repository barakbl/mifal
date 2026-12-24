"""`mifal lab` against a fake client (the rules are covered by test_lab and test_lab_api)."""

from __future__ import annotations

import json
from typing import Any

import pytest
import yaml
from cli_helpers import runner

from mifal import cli, features, lab
from mifal import issue_client as ic
from mifal.cli import app
from mifal.home import Home, home_dir

OFF = "error: the Lab is off. next: turn on mifal-1384-lab on the Toggles page"

DETAIL = {
    "id": 3, "mode": "trial", "state": "counted", "version": 2, "question": "Does Opus plan better than Sonnet?", "background": "Nothing known",
    "background_refs": ["run 5"], "h1": "Opus names more files", "h0": "Same share", "change": {"field": "planner_model", "a": "sonnet", "b": "opus"},
    "main_measure": "right_files", "side_measures": ["cost_usd"], "other_explanations": "longer plans", "tickets": 20, "looks": [10, 20], "budget_usd": 40.0,
    "min_difference": 0.1, "verdict": "clear", "replication": "not_repeated", "plan_hash": "a" * 64, "locked_at": "2026-12-24T10:00:00+00:00",
    "created": "2026-12-24T09:00:00+00:00", "updated": "2026-12-24T10:00:00+00:00", "stop_reason": "", "replicates": None, "decision": None, "decision_note": "",
    "events": [{"at": "2026-12-24T09:00:00+00:00", "kind": "created", "from_state": "", "to_state": "draft", "who": "owner", "note": ""}],
    "earlier": [{"id": 1, "state": "stopped", "verdict": None, "question": "Earlier?"}], "replications": [],
}
COUNT = {"counted": 20, "with_difference": 4, "expected_false": 1.0, "text": "20 Trials counted, 4 with a difference. Expected false results: 1.0. If nothing really differed, about 1 in 20 Trials would still show a difference by chance."}


BENCH = {
    "runs": 605, "usable": 407,
    "groups": [{"size": "1-3", "area": "server", "tickets": 120, "unused": 100, "explore": 5, "trial": 15}],
    "uses": [{"times": 0, "tickets": 385}, {"times": 1, "tickets": 22}],
    "left_out": [{"reason": "not_succeeded", "text": "the run did not succeed", "runs": 90}],
}


class Fake:
    repo = "o-r"
    base = "http://x"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.error: ic.ApiError | None = None

    def _url(self, path: str) -> str:
        return "http://x/api/repos/o-r" + path

    def _answer(self, method: str, path: str, body: Any) -> Any:
        self.calls.append((method, path, body))
        if self.error:
            raise self.error
        if path == "/lab/bench":
            return BENCH
        if method == "GET" and path.startswith("/lab/experiments?") or path == "/lab/experiments" and method == "GET":
            return {"items": [{**DETAIL, "created": "2026-12-24T09:00:00+00:00"}], "count": COUNT}
        return {**DETAIL, "state": "decided" if path.endswith("/decide") else "waiting", "warnings": ["This result is not confirmed by a replication."] if path.endswith("/decide") else []}

    def get(self, path: str) -> Any:
        return self._answer("GET", path, None)

    def post(self, path: str, body: Any = None) -> Any:
        return self._answer("POST", path, body)

    def request(self, method: str, path: str, body: Any = None) -> Any:
        return self._answer(method, path, body)


@pytest.fixture
def fake(monkeypatch) -> Fake:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    client = Fake()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    return client


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


def test_list_prints_the_count(fake):
    out = runner.invoke(app, ["lab", "list", "--state", "counted"])
    assert out.exit_code == 0 and "#3" in out.stdout and "Does Opus plan better than Sonnet?" in out.stdout
    assert out.stdout.strip().splitlines()[-1] == COUNT["text"]
    assert fake.calls[-1][1] == "/lab/experiments?state=counted"


def test_show_gives_the_scientific_word_next_to_the_plain_one(fake):
    out = runner.invoke(app, ["lab", "show", "3"])
    assert out.exit_code == 0, out.stderr
    for text in ("research hypothesis (research or alternative hypothesis, H1)", "null hypothesis (null hypothesis, H0)", "background (literature review, prior evidence)",
                 "the one change (independent variable)", "main measure (dependent variable, primary outcome)", "side measures (secondary outcomes)",
                 "other explanations (confounders)", "the locked plan (pre-registration)", "number of tickets (sample size)",
                 "smallest difference worth having (minimum effect of interest)", "looks (interim analyses, with corrected limits)", "earlier experiments", "#1 stopped no result", "replication: not_repeated"):
        assert text in out.stdout, text


PAUSED = {
    **DETAIL, "state": "paused", "pause_code": "ticket", "pause_reason": "ticket #12 is running", "verdict": None,
    "budget": {"limit_usd": 40.0, "spent_usd": 12.3, "held_usd": 2.0, "left_usd": 25.7, "by_billing": {"api": 0.0, "subscription": 12.3}},
    "jobs": {"open": 13, "running": 1, "done": 6, "failed": 1, "items": [
        {"key": "t7-a", "title": "ticket 7", "status": "failed", "max_usd": 2.0, "cost_usd": 2.0, "billing": "api", "error": "the box broke", "attempts": 1}]},
}


def test_show_says_why_it_waits_how_much_money_is_used_and_left_and_the_jobs(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: PAUSED)
    out = runner.invoke(app, ["lab", "show", "3"])
    assert out.exit_code == 0, out.stderr
    assert "trial · paused: ticket #12 is running" in out.stdout
    assert "budget: $40, used $12.30 (measured on the subscription, not a bill), held $2, left $25.70" in out.stdout
    assert "jobs: 6 done, 1 running, 13 open, 1 failed" in out.stdout and "failed t7-a: the box broke" in out.stdout


def test_show_names_both_billings_and_leaves_out_nothing_when_nothing_is_held(fake, monkeypatch):
    both = {**PAUSED, "budget": {"limit_usd": 40.0, "spent_usd": 5.0, "held_usd": 0.0, "left_usd": 35.0, "by_billing": {"api": 3.0, "subscription": 2.0}}}
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: both)
    out = runner.invoke(app, ["lab", "show", "3"])
    assert "budget: $40, used $5 ($3 billed, $2 measured on the subscription, not a bill), left $35" in out.stdout


def test_show_works_on_an_answer_without_the_new_keys(fake):
    out = runner.invoke(app, ["lab", "show", "3"])  # DETAIL has no budget, jobs or pause: the plain budget line stays
    assert out.exit_code == 0 and "budget: $40" in out.stdout and "jobs:" not in out.stdout and "paused" not in out.stdout


def test_list_says_why_a_paused_experiment_waits(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {"items": [PAUSED], "count": COUNT})
    out = runner.invoke(app, ["lab", "list"])
    assert "paused   ticket #12 is running" in out.stdout


def test_show_prints_the_power_of_a_draft_but_not_of_a_counted_trial(fake):
    from mifal.cli_style import format_lab

    draft = "\n".join(format_lab({**DETAIL, "state": "draft", "tickets": 30, "looks": [10, 20, 30], "min_difference": 0.15}, color=False))
    assert "chance of finding it (statistical power): a real difference of 0.15 passes the limit in about 7" in draft
    assert "`clear` also needs the mean to reach 0.15" in draft
    other = "\n".join(format_lab({**DETAIL, "state": "draft", "main_measure": "cost_usd"}, color=False))
    assert "statistical power): not known: no spread for cost_usd" in other
    assert "statistical power" not in "\n".join(format_lab({**DETAIL, "state": "counted"}, color=False))


def test_the_writers_call_the_server(fake):
    assert runner.invoke(app, ["lab", "edit", "3", "--submit"]).exit_code == 0
    assert fake.calls[-1][:2] == ("POST", "/lab/experiments/3/submit")
    assert runner.invoke(app, ["lab", "edit", "3", "--new-version"]).exit_code == 0
    assert fake.calls[-1][:2] == ("POST", "/lab/experiments/3/new-version")
    assert runner.invoke(app, ["lab", "approve", "3"]).exit_code == 0
    assert fake.calls[-1][:2] == ("POST", "/lab/experiments/3/approve")
    out = runner.invoke(app, ["lab", "stop", "3", "--reason", "too costly"])
    assert out.exit_code == 0 and fake.calls[-1] == ("POST", "/lab/experiments/3/stop", {"reason": "too costly"})
    out = runner.invoke(app, ["lab", "decide", "3", "adopted", "--note", "good"])
    assert out.exit_code == 0 and "warning: This result is not confirmed by a replication." in out.stderr
    assert fake.calls[-1] == ("POST", "/lab/experiments/3/decide", {"decision": "adopted", "note": "good"})
    out = runner.invoke(app, ["lab", "new", "--replicates", "3", "--budget", "20"])
    assert out.exit_code == 0 and fake.calls[-1] == ("POST", "/lab/experiments", {"replicates": 3, "budget_usd": 20.0})


def test_edit_sends_the_file_as_a_patch(fake, tmp_path):
    f = tmp_path / "e.yaml"
    f.write_text("budget_usd: 50\n")
    assert runner.invoke(app, ["lab", "edit", "3", "--file", str(f)]).exit_code == 0
    assert fake.calls[-1] == ("PATCH", "/lab/experiments/3", {"budget_usd": 50})


def test_a_dry_run_calls_nothing(fake, on):
    for argv in (["approve", "3"], ["stop", "3", "--reason", "x"], ["decide", "3", "rejected", "--note", "x"], ["edit", "3", "--submit"], ["new", "--replicates", "3"]):
        out = runner.invoke(app, ["lab", *argv, "--dry-run"])
        assert out.exit_code == 0 and "dry run" in (out.stdout + out.stderr).lower(), (argv, out.stdout, out.stderr)
    assert fake.calls == []


def test_bench_prints_the_pool_the_uses_and_the_reasons(fake):
    out = runner.invoke(app, ["lab", "bench"])
    assert out.exit_code == 0, out.stderr
    assert "407 of 605 runs can be replayed" in out.stdout
    assert "1-3" in out.stdout and "server" in out.stdout and "120" in out.stdout
    assert "385 tickets" in out.stdout and "1 time: 22 tickets" in out.stdout
    assert "90  not_succeeded: the run did not succeed" in out.stdout
    assert fake.calls == [("GET", "/lab/bench", None)]


def test_bench_json_is_the_server_answer(fake):
    out = runner.invoke(app, ["lab", "bench", "--json"])
    assert out.exit_code == 0 and json.loads(out.stdout)["usable"] == 407


def test_the_template_is_accepted_by_new_file(fake, on, tmp_path):
    out = runner.invoke(app, ["lab", "new", "--template"])
    assert out.exit_code == 0 and out.stdout == lab.TEMPLATE
    assert "# " in out.stdout and yaml.safe_load(out.stdout)["change"]["b"] == {"model": "opus", "effort": "high"}
    f = tmp_path / "e.yaml"
    f.write_text(out.stdout)
    assert runner.invoke(app, ["lab", "new", "--file", str(f)]).exit_code == 0
    assert fake.calls[-1] == ("POST", "/lab/experiments", yaml.safe_load(lab.TEMPLATE))
    assert json.loads(runner.invoke(app, ["lab", "new", "--template", "--json"]).stdout)["template"] == lab.TEMPLATE


def test_with_the_toggle_off_every_command_says_how_to_turn_it_on(fake, tmp_path):
    f = tmp_path / "e.yaml"
    f.write_text("budget_usd: 50\n")
    fake.error = ic.ApiError(404, OFF, "feature_off")
    for argv in (["list"], ["bench"], ["show", "3"], ["new", "--file", str(f)], ["new", "--replicates", "3"], ["edit", "3", "--submit"], ["edit", "3", "--new-version"],
                 ["edit", "3", "--file", str(f)], ["approve", "3"], ["stop", "3", "--reason", "x"], ["decide", "3", "adopted", "--note", "x"],
                 ["new", "--template"], ["new", "--file", str(f), "--dry-run"], ["approve", "3", "--dry-run"], ["stop", "3", "--reason", "x", "--dry-run"],
                 ["decide", "3", "adopted", "--note", "x", "--dry-run"], ["edit", "3", "--submit", "--dry-run"]):
        out = runner.invoke(app, ["lab", *argv])
        assert out.exit_code == 5 and out.stderr.strip() == "error: the Lab is off. next: turn on mifal-1384-lab on the Toggles page", argv


def test_a_refusal_keeps_the_server_line_and_exit_codes(fake):
    fake.error = ic.ApiError(409, "error: experiment 3 is still a draft. next: mifal lab edit 3 --submit", "lab_refused")
    out = runner.invoke(app, ["lab", "approve", "3"])
    assert out.exit_code == 5 and out.stderr.strip() == "error: experiment 3 is still a draft. next: mifal lab edit 3 --submit"
    fake.error = ic.ApiError(404, "error: no experiment 9. next: mifal lab list", "lab_refused")
    assert runner.invoke(app, ["lab", "show", "9"]).exit_code == 4
    fake.error = ic.ApiError(422, "error: the draft is not complete: missing h1. next: mifal lab edit 3 --file <file>", "lab_refused")
    assert runner.invoke(app, ["lab", "edit", "3", "--submit"]).exit_code == 2


def test_usage_errors(fake, tmp_path):
    for argv in (["new"], ["new", "--file", str(tmp_path / "none.yaml")], ["new", "--budget", "5"], ["edit", "3"], ["stop", "3"], ["decide", "3", "maybe", "--note", "x"], ["decide", "3", "adopted"]):
        out = runner.invoke(app, ["lab", *argv])
        assert out.exit_code == 2 and out.stderr.startswith("error: ") and " next: " in out.stderr, argv
    f = tmp_path / "bad.yaml"
    f.write_text("- a\n- b\n")
    assert runner.invoke(app, ["lab", "new", "--file", str(f)]).exit_code == 2
    assert fake.calls == []


@pytest.mark.parametrize("argv", [["approve", "3"], ["stop", "3", "--reason", "x"], ["decide", "3", "adopted", "--note", "x"]])
def test_a_mifal_agent_cannot_approve_stop_or_decide(fake, monkeypatch, argv):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    out = runner.invoke(app, ["lab", *argv])
    assert out.exit_code == 5 and f"`mifal lab {argv[0]}`" in out.stderr and "mifal issue" not in out.stderr and fake.calls == []


def test_lab_power_is_a_share_for_a_draft_and_none_otherwise():
    from mifal.cli_style import lab_power

    draft = {**DETAIL, "state": "draft", "tickets": 30, "looks": [10, 20, 30], "min_difference": 0.15}
    share = lab_power(draft)
    assert share is not None and 0.5 < share <= 1
    assert lab_power({**draft, "state": "counted"}) is None
    assert lab_power({**draft, "main_measure": "cost_usd"}) is None
    assert lab_power({**draft, "tickets": None}) is None
    assert lab_power({"id": 1, "state": "counted"}) is None
