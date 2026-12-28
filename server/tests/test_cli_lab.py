"""`mifal lab` against a fake client (the rules are covered by test_lab and test_lab_api)."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest
import yaml
from cli_helpers import add_repo, make_git_repo, runner, sh

from mifal import cli, features, lab, lab_blocks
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
        self.pdf = b"%PDF-1.4 fake"

    def _url(self, path: str) -> str:
        return "http://x/api/repos/o-r" + path

    def _answer(self, method: str, path: str, body: Any) -> Any:
        self.calls.append((method, path, body))
        if self.error:
            raise self.error
        if path == "/lab/bench":
            return BENCH
        if path == "/lab/blocks":
            return lab_blocks.catalog()
        if method == "GET" and path.startswith("/lab/experiments?") or path == "/lab/experiments" and method == "GET":
            return {"items": [{**DETAIL, "created": "2026-12-24T09:00:00+00:00"}], "count": COUNT}
        return {**DETAIL, "state": "decided" if path.endswith("/decide") else "waiting", "warnings": ["This result is not confirmed by a replication."] if path.endswith("/decide") else []}

    def get(self, path: str) -> Any:
        return self._answer("GET", path, None)

    def post(self, path: str, body: Any = None) -> Any:
        return self._answer("POST", path, body)

    def request(self, method: str, path: str, body: Any = None) -> Any:
        return self._answer(method, path, body)

    def get_bytes(self, path: str, timeout: float) -> bytes:
        self.calls.append(("GET", path, timeout))
        if self.error:
            raise self.error
        return self.pdf


@pytest.fixture
def fake(monkeypatch) -> Fake:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    client = Fake()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    return client


@pytest.fixture
def on(monkeypatch):
    monkeypatch.delenv("MIFAL_AGENT", raising=False)  # a person runs these (the tests may themselves run inside a mifal agent)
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
    assert "statistical power): not known yet: the usual spread of cost_usd is not known" in other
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


WARNING = lab.NO_WAIT_WARNING


def test_approve_with_no_wait_sends_the_option_and_prints_the_warning(fake):
    out = runner.invoke(app, ["lab", "approve", "3", "--no-wait"])
    assert out.exit_code == 0 and f"warning: {WARNING}" in out.stderr
    assert fake.calls[-1] == ("POST", "/lab/experiments/3/approve", {"no_wait": True})
    out = runner.invoke(app, ["lab", "approve", "3"])
    assert out.exit_code == 0 and "warning" not in out.stderr and fake.calls[-1] == ("POST", "/lab/experiments/3/approve", None)
    data = json.loads(runner.invoke(app, ["lab", "approve", "3", "--no-wait", "--json"]).stdout)
    assert data["warnings"] == [WARNING] and "no_wait" in data


def test_no_wait_switches_it_on_and_off_and_the_warning_comes_with_on_only(fake):
    out = runner.invoke(app, ["lab", "no-wait", "3"])
    assert out.exit_code == 0 and f"warning: {WARNING}" in out.stderr
    assert fake.calls[-1] == ("POST", "/lab/experiments/3/no-wait", {"on": True})
    out = runner.invoke(app, ["lab", "no-wait", "3", "--off"])
    assert out.exit_code == 0 and "warning" not in out.stderr
    assert fake.calls[-1] == ("POST", "/lab/experiments/3/no-wait", {"on": False})
    assert json.loads(runner.invoke(app, ["lab", "no-wait", "3", "--json"]).stdout)["warnings"] == [WARNING]
    assert not json.loads(runner.invoke(app, ["lab", "no-wait", "3", "--off", "--json"]).stdout).get("warnings")


def test_a_dry_run_of_no_wait_prints_the_warning_and_calls_nothing(fake, on):
    out = runner.invoke(app, ["lab", "no-wait", "3", "--dry-run"])
    assert out.exit_code == 0 and "dry run: would" in out.stdout and f"warning: {WARNING}" in out.stderr
    out = runner.invoke(app, ["lab", "approve", "3", "--no-wait", "--dry-run"])
    assert out.exit_code == 0 and f"warning: {WARNING}" in out.stderr and '{"no_wait": true}' in out.stdout
    data = json.loads(runner.invoke(app, ["lab", "no-wait", "3", "--dry-run", "--json"]).stdout)
    assert data["dry_run"] is True and data["warnings"] == [WARNING]
    assert "warning" not in runner.invoke(app, ["lab", "no-wait", "3", "--off", "--dry-run"]).stderr
    assert fake.calls == []


def test_list_and_show_say_that_it_does_not_wait_for_tickets(fake, monkeypatch):
    from mifal.cli_style import format_lab, format_lab_list

    on_ = {**DETAIL, "state": "paused", "no_wait": True}
    assert "does not wait for tickets" in "\n".join(format_lab(on_, color=False))
    assert "does not wait for tickets" in "\n".join(format_lab_list({"items": [on_], "count": COUNT}, color=False))
    assert "does not wait for tickets" not in "\n".join(format_lab({**on_, "no_wait": False}, color=False))
    assert "does not wait for tickets" not in "\n".join(format_lab_list({"items": [{**on_, "no_wait": False}], "count": COUNT}, color=False))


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


def test_blocks_prints_the_steps_the_changes_and_the_measures_with_their_limits(fake):
    out = runner.invoke(app, ["lab", "blocks"])
    assert out.exit_code == 0, out.stderr
    assert "planner: The Planner." in out.stdout
    assert "planner_effort (planner): The effort. How hard the Planner thinks." in out.stdout
    assert "low (Low effort), medium (Medium effort)" in out.stdout and "other values are accepted too" in out.stdout  # the model is open
    assert "combines planner_model, planner_effort" in out.stdout
    assert "file_match (planner): File match." in out.stdout and "Unit: fraction, higher is better, usual spread 0.29." in out.stdout
    assert "does not say: File match only says whether the plan named the right files." in out.stdout
    assert fake.calls == [("GET", "/lab/blocks", None)]


def test_blocks_json_is_the_server_answer(fake):
    out = runner.invoke(app, ["lab", "blocks", "--json"])
    data = json.loads(out.stdout)
    assert out.exit_code == 0 and data["measures"][0]["direction"] == "higher" and [c["id"] for c in data["changes"]][:1] == ["planner_model"]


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
    for argv in (["list"], ["bench"], ["blocks"], ["show", "3"], ["new", "--file", str(f)], ["new", "--replicates", "3"], ["edit", "3", "--submit"], ["edit", "3", "--new-version"],
                 ["edit", "3", "--file", str(f)], ["approve", "3"], ["stop", "3", "--reason", "x"], ["decide", "3", "adopted", "--note", "x"],
                 ["approve", "3", "--no-wait"], ["no-wait", "3"], ["no-wait", "3", "--off"], ["no-wait", "3", "--dry-run"], ["approve", "3", "--no-wait", "--dry-run"],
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


@pytest.mark.parametrize("argv", [["approve", "3"], ["approve", "3", "--no-wait"], ["no-wait", "3"], ["no-wait", "3", "--off"], ["stop", "3", "--reason", "x"], ["decide", "3", "adopted", "--note", "x"]])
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


# ---- mifal lab try-box (#1390) ----


class Marker:
    """A `docker` on PATH that only records that it was run: the refusals must never get here."""

    def __init__(self, tmp_path, monkeypatch, script: str | None = None) -> None:
        self.dir = tmp_path / "bin"
        self.dir.mkdir()
        self.ran = tmp_path / "docker-ran"
        docker = self.dir / "docker"
        docker.write_text(script or f"#!/bin/sh\ntouch {self.ran}\nexit 1\n")
        docker.chmod(0o755)
        monkeypatch.setenv("PATH", f"{self.dir}:/usr/bin:/bin")


class StubRun:
    """A stand-in for `lab_try.run_try`: records how it was called, answers with a report (or raises)."""

    def __init__(self, report=None, error: Exception | None = None) -> None:
        from mifal import lab_try

        self.calls: list[dict] = []
        self.error = error
        self.report = report or lab_try.TryReport(
            locked=[lab_try.Worked(n, True, "unreachable") for n in ("the host's home folder", "the Docker socket", "a Claude login", "GitHub", "another internet address")],
            worked=[lab_try.Worked("right result in the box", True, "x"), lab_try.Worked("a failed run, then a good one", True, "2 runs")],
            refused=["Bash"], calls=5, median_call_s=0.21, longest_call_s=0.4, cost_usd=0.1234, turns=6, model="claude-sonnet-x", status="ok", trace="/t/trace.jsonl", removed=True,
        )

    async def __call__(self, home, agents, *, check_only=False, say=None):
        self.calls.append({"check_only": check_only})
        if self.error:
            raise self.error
        if check_only:
            self.report.check_only, self.report.worked = True, []
        return self.report


@pytest.fixture
def stub(monkeypatch) -> StubRun:
    from mifal import lab_try

    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    run = StubRun()
    monkeypatch.setattr(lab_try, "run_try", run)
    return run


def test_try_box_prints_what_worked(on, stub):
    out = runner.invoke(app, ["lab", "try-box"])
    assert out.exit_code == 0, (out.stdout, out.stderr)
    text = out.stdout
    assert "The locked-box check" in text and "ok   GitHub: unreachable" in text
    assert "What worked (agent claude-sonnet-x, 6 turns)" in text and "ok   right result in the box" in text
    assert "Refused tool calls: 1 (Bash)" in text and "median 0.21 s, longest 0.40 s" in text
    assert "Cost: $0.1234" in text and "Trace: /t/trace.jsonl" in text and "Box removed: yes" in text
    assert stub.calls == [{"check_only": False}]


def test_try_box_check_only_starts_no_agent(on, stub):
    out = runner.invoke(app, ["lab", "try-box", "--check-only"])
    assert out.exit_code == 0 and "What worked" not in out.stdout and "Cost" not in out.stdout and "Box removed: yes" in out.stdout
    assert stub.calls == [{"check_only": True}]


def test_try_box_exits_1_when_the_task_did_not_work(on, stub):
    stub.report.worked[0].ok = False
    out = runner.invoke(app, ["lab", "try-box"])
    assert out.exit_code == 1 and "FAIL right result in the box" in out.stdout


def test_try_box_dry_run_starts_nothing(on, stub, tmp_path, monkeypatch):
    docker = Marker(tmp_path, monkeypatch)
    out = runner.invoke(app, ["lab", "try-box", "--dry-run"])
    assert out.exit_code == 0 and "dry run: would start one box" in out.stdout and "one agent" in out.stdout and "at most $1" in out.stdout
    only = runner.invoke(app, ["lab", "try-box", "--check-only", "--dry-run"])
    assert only.exit_code == 0 and "locked-box check" in only.stdout and "one agent" not in only.stdout
    assert stub.calls == [] and not docker.ran.exists()


def test_a_mifal_agent_cannot_run_the_paid_form(on, stub, tmp_path, monkeypatch):
    docker = Marker(tmp_path, monkeypatch)
    monkeypatch.setenv("MIFAL_AGENT", "1")
    out = runner.invoke(app, ["lab", "try-box"])
    assert out.exit_code == 5 and out.stderr.count("\n") == 1
    assert out.stderr.startswith("error: `mifal lab try-box` is refused inside a mifal agent") and " next: " in out.stderr
    assert stub.calls == [] and not docker.ran.exists()  # no `docker`, no model


def test_a_mifal_agent_may_check_the_box_and_dry_run(on, stub, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    assert runner.invoke(app, ["lab", "try-box", "--check-only"]).exit_code == 0
    assert stub.calls == [{"check_only": True}]
    assert runner.invoke(app, ["lab", "try-box", "--dry-run"]).exit_code == 0
    assert stub.calls == [{"check_only": True}]  # the dry run starts nothing


@pytest.mark.parametrize("argv", [[], ["--check-only"], ["--dry-run"], ["--check-only", "--dry-run"]])
def test_try_box_with_the_lab_off_never_touches_docker(argv, stub, tmp_path, monkeypatch):
    docker = Marker(tmp_path, monkeypatch)
    out = runner.invoke(app, ["lab", "try-box", *argv])
    assert out.exit_code == 5 and out.stderr.strip() == OFF
    assert stub.calls == [] and not docker.ran.exists()


def test_try_box_without_docker_is_one_line(on, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    out = runner.invoke(app, ["lab", "try-box", "--check-only"])
    assert out.exit_code == 1 and out.stderr.count("\n") == 1
    assert out.stderr.startswith("error: Docker is not installed. next: install Docker")


def test_try_box_with_docker_not_running_is_one_line(on, tmp_path, monkeypatch):
    Marker(tmp_path, monkeypatch, "#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n")
    out = runner.invoke(app, ["lab", "try-box", "--check-only"])
    assert out.exit_code == 1 and out.stderr.count("\n") == 1
    assert out.stderr.strip() == "error: Docker is not running. next: start Docker, then mifal lab try-box --check-only"


def test_try_box_names_what_a_box_could_reach(on, stub):
    from mifal import lab_box

    names = list(lab_box.CHECK_NAMES)
    stub.error = lab_box.BoxLocked("the locked-box check failed for: GitHub", {**{n: [] for n in names}, "github": ["github.com"]})
    out = runner.invoke(app, ["lab", "try-box", "--check-only"])
    assert out.exit_code == 1 and "FAIL GitHub: github.com" in out.stderr and "error: the locked-box check failed for: GitHub. next: " in out.stderr
    assert "no agent was started" in out.stderr


# -- the Trial of the Planner (#1388) ----------------------------------------------------------------------------------------

LIMIT = "The merged files were written by following an older plan, so this measure leans to the kind of Planner that wrote it."
SIDE_STATS = {"model": "claude-sonnet", "effort": "high", "tickets": 30, "cost_usd": 31.5, "mean_cost_usd": 1.05, "minutes": 240, "mean_minutes": 8.0, "mean_file_match": 0.55,
              "mean_recall": 0.6, "mean_precision": 0.5, "turns": 600, "questions": 2, "refused_calls": 14, "failed_tries": 1}
RESULT = {
    "verdict": "leaning", "reason": "after 30 of 30 tickets, B minus A is +0.08: it leans towards B but is not proven", "n": 30,
    "counts": {"n": 30, "b_better": 17, "a_better": 8, "equal": 5, "text": "better on 17, worse on 8, equal on 5 of 30"},
    "mean_difference": 0.08, "low": 0.01, "high": 0.15, "sides": {"a": SIDE_STATS, "b": {**SIDE_STATS, "model": "claude-opus", "cost_usd": 60.0, "mean_cost_usd": 2.0}},
    "left_out": [{"ticket": 9, "reason": "side A failed twice: timeout"}], "limit_note": LIMIT,
    "rows": [{"ticket": 4, "a": 0.5, "b": 1.0, "difference": 0.5}, {"ticket": 7, "a": 1.0, "b": 0.5, "difference": -0.5}],
}
PLANNER = {**DETAIL, "step": "planner", "limit_note": LIMIT, "change": {"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": {"model": "opus", "effort": "high"}}}


def test_show_prints_the_counts_the_range_the_cost_the_left_out_tickets_the_rows_and_always_the_limit(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {**PLANNER, "result": RESULT, "progress": {"tickets": 30, "counted": 30, "left_out": 1}})
    out = runner.invoke(app, ["lab", "show", "3"])
    assert out.exit_code == 0, out.stderr
    for text in ("sonnet, high effort against opus, high effort", "verdict: leaning: after 30 of 30 tickets", "better on 17, worse on 8, equal on 5 of 30 (better means side B)",
                 "mean difference (B minus A): +0.08 (90% range +0.01 to +0.15)", "side A (claude-sonnet, high effort): cost $31.50 in all, $1.05 a ticket; 8.0 minutes a ticket",
                 "side B (claude-opus, high effort): cost $60 in all, $2 a ticket", "left out: ticket #9: side A failed twice: timeout", "0.50 1.00 +0.50", f"limit: {LIMIT}"):
        assert text in out.stdout, text


def test_show_while_it_runs_prints_counts_only_and_no_result(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {**PLANNER, "state": "running", "verdict": None, "result": None, "progress": {"tickets": 30, "counted": 12, "left_out": 1}})
    out = runner.invoke(app, ["lab", "show", "3"])
    assert "progress: 12 of 30 tickets counted, 1 left out; no result is shown before a look" in out.stdout
    assert "verdict" not in out.stdout and f"limit: {LIMIT}" in out.stdout


def test_show_before_approval_prints_the_estimate_and_its_basis(fake, monkeypatch):
    est = {"usd": 48.0, "hours": 5.3, "text": "about $48 and 5.3 hours, from 12 past Planner steps with these models and efforts",
           "sides": {"a": {"basis": "history", "usd": 1.2, "minutes": 8, "samples": 12}, "b": {"basis": "price_ratio", "usd": 1.2, "minutes": None, "samples": 0}}}
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {**PLANNER, "state": "waiting", "verdict": None, "estimate": est, "self_check": "same_against_same"})
    out = runner.invoke(app, ["lab", "show", "3"])
    assert "estimate: about $48 and 5.3 hours, from 12 past Planner steps" in out.stdout
    assert "side A: $1.20 a ticket, 8 minutes (history, 12 past steps)" in out.stdout and "side B: $1.20 a ticket (price ratio, 0 past steps)" in out.stdout
    assert 'self-check: both sides are the same Planner, so it should end with "no difference seen"' in out.stdout


TICKET = {
    "ticket": 4, "first": "b", "left_out": None, "merged_files": ["server/a.py"],
    "a": {"model": "claude-sonnet", "effort": "high", "plan_md": "# Plan A\nChange a.", "files": ["server/a.py"], "file_match": 1.0, "recall": 1.0, "precision": 1.0,
          "cost_usd": 1.1, "minutes": 7.5, "turns": 20, "questions": 0, "refused_calls": 1, "error": ""},
    "b": None,
}


def test_show_a_ticket_prints_both_plans_and_calls_the_ticket_route(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: (fake.calls.append((method, path, body)), TICKET)[1])
    out = runner.invoke(app, ["lab", "show", "3", "--ticket", "4"])
    assert out.exit_code == 0, out.stderr
    assert fake.calls[-1][:2] == ("GET", "/lab/experiments/3/tickets/4")
    for text in ("ticket #4 (side B ran first)", "merged code files: server/a.py", "side A: claude-sonnet, high effort", "file match 1.00", "# Plan A", "side B: not run"):
        assert text in out.stdout, text
    as_json = runner.invoke(app, ["lab", "show", "3", "--ticket", "4", "--json"])
    assert json.loads(as_json.stdout)["ticket"] == 4


def test_show_a_ticket_before_the_trial_ended_is_a_refusal_with_next(fake):
    fake.error = ic.ApiError(409, "error: experiment 3 has not ended. next: mifal lab show 3", "lab_refused")
    out = runner.invoke(app, ["lab", "show", "3", "--ticket", "4"])
    assert out.exit_code == 5 and out.stderr.strip() == "error: experiment 3 has not ended. next: mifal lab show 3"


def test_new_with_the_template_name_makes_the_self_check_draft_and_a_bare_template_still_prints(fake, on):
    out = runner.invoke(app, ["lab", "new", "--template", "same-against-same", "--budget", "70"])
    assert out.exit_code == 0, out.stderr
    assert fake.calls[-1] == ("POST", "/lab/experiments", {"template": "same-against-same", "budget_usd": 70.0}) and "Created experiment #3" in out.stdout
    bare = runner.invoke(app, ["lab", "new", "--template"])
    assert bare.exit_code == 0 and bare.stdout == lab.TEMPLATE
    with_json = runner.invoke(app, ["lab", "new", "--template", "--json"])
    assert json.loads(with_json.stdout)["template"] == lab.TEMPLATE
    assert len(fake.calls) == 1  # printing the template calls nothing


def test_new_with_a_template_refuses_what_does_not_go_with_it(fake, on, tmp_path):
    f = tmp_path / "e.yaml"
    f.write_text("budget_usd: 5\n")
    for argv, why in ((["--template", "other"], "unknown template"), (["--template", "same-against-same", "--file", str(f)], "--template goes alone"),
                      (["--budget", "5", "--file", str(f)], "--budget goes with")):
        out = runner.invoke(app, ["lab", "new", *argv])
        assert out.exit_code == 2 and why in out.stderr and " next: " in out.stderr, argv


def test_new_with_a_template_and_dry_run_posts_nothing(fake, on):
    out = runner.invoke(app, ["lab", "new", "--template", "same-against-same", "--dry-run"])
    assert out.exit_code == 0 and not [c for c in fake.calls if c[0] == "POST"]


# -- mifal lab pdf (#1446) ---------------------------------------------------------------------------------------


@pytest.fixture
def folder(tmp_path, monkeypatch):
    work = tmp_path / "work"  # the mifal home is beside it, in tmp_path
    work.mkdir()
    monkeypatch.chdir(work)
    return work


@pytest.fixture
def repo_dir(folder, tmp_path):
    """The registered repo `o-r` (its .gitignore does not ignore .mifal/ after the first commit below)."""
    root = make_git_repo(tmp_path / "o-r", origin=True)
    sh("git", "rm", "-q", "--cached", ".gitignore", cwd=root)
    (root / ".gitignore").unlink()
    sh("git", "commit", "-qm", "no ignore", cwd=root)
    add_repo(root, "o-r")
    return root


def exp_dir(repo_dir):
    return repo_dir / ".mifal" / "experiments"


def untracked(root) -> str:
    return subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root, check=True, capture_output=True, text=True).stdout


def test_pdf_writes_into_mifal_experiments_of_the_repo_and_prints_the_path(fake, repo_dir):
    before = untracked(repo_dir)
    out = runner.invoke(app, ["lab", "pdf", "3"])
    assert out.exit_code == 0, out.stderr
    target = exp_dir(repo_dir) / "experiment-3.pdf"
    assert out.stdout.strip() == str(target)
    assert target.read_bytes() == b"%PDF-1.4 fake"
    assert fake.calls == [("GET", "/lab/experiments/3/pdf", cli.LAB_PDF_WAIT_S)]
    assert sorted(p.name for p in exp_dir(repo_dir).iterdir()) == [".gitignore", "experiment-3.pdf"]  # no temp file is left
    assert (exp_dir(repo_dir) / ".gitignore").read_text() == "*\n"
    assert untracked(repo_dir) == before  # git does not see the PDF, in a repo that does not ignore .mifal


def test_pdf_default_is_the_same_from_a_subfolder_the_root_and_outside_with_repo(fake, repo_dir, monkeypatch):
    (repo_dir / "sub").mkdir()
    for cwd, extra in ((repo_dir, []), (repo_dir / "sub", []), (repo_dir.parent, ["--repo", "o-r"])):
        monkeypatch.chdir(cwd)
        out = runner.invoke(app, ["lab", "pdf", "3", "--force", *extra])
        assert out.exit_code == 0, (cwd, out.stderr)
        assert out.stdout.strip() == str(exp_dir(repo_dir) / "experiment-3.pdf")
    assert not (repo_dir / "sub" / "experiment-3.pdf").exists() and not (repo_dir / "experiment-3.pdf").exists()


def test_pdf_an_existing_gitignore_in_the_default_folder_is_kept(fake, repo_dir):
    exp_dir(repo_dir).mkdir(parents=True)
    (exp_dir(repo_dir) / ".gitignore").write_text("mine\n")
    assert runner.invoke(app, ["lab", "pdf", "3"]).exit_code == 0
    assert (exp_dir(repo_dir) / ".gitignore").read_text() == "mine\n"


def test_pdf_repo_folder_not_on_this_machine_is_exit_4_naming_dir_and_writes_nothing(fake, folder):
    out = runner.invoke(app, ["lab", "pdf", "3"])  # no repo o-r in this home
    assert out.exit_code == 4 and out.stderr.strip().startswith("error: ") and "next: pass --dir" in out.stderr
    assert fake.calls == [] and list(folder.iterdir()) == []
    assert runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder / "d")]).exit_code == 0


def test_pdf_dir_existing_missing_and_relative(fake, folder):
    (folder / "have").mkdir()
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder / "have")])
    assert out.exit_code == 0 and out.stdout.strip() == str(folder / "have" / "experiment-3.pdf")
    assert [p.name for p in (folder / "have").iterdir()] == ["experiment-3.pdf"]  # no .gitignore: the person chose the place
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder / "a" / "b")])
    assert out.exit_code == 0 and (folder / "a" / "b" / "experiment-3.pdf").read_bytes() == b"%PDF-1.4 fake"
    out = runner.invoke(app, ["lab", "pdf", "4", "--dir", "rel/x"])
    assert out.exit_code == 0 and (folder / "rel" / "x" / "experiment-4.pdf").is_file()
    assert runner.invoke(app, ["lab", "pdf", "4", "--dir", "rel/x"]).exit_code == 5  # exists, no --force
    assert runner.invoke(app, ["lab", "pdf", "4", "--dir", "rel/x", "--force"]).exit_code == 0


def test_pdf_dir_that_is_a_file_is_bad_usage(fake, folder):
    (folder / "f").write_text("x")
    for d in (folder / "f", folder / "f" / "sub"):
        out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(d)])
        assert out.exit_code == 2 and " next: " in out.stderr, d
    assert fake.calls == []


def test_pdf_dir_without_write_permission_is_a_write_failure(fake, folder):
    import os

    if os.geteuid() == 0:
        pytest.skip("root can write anywhere")
    ro = folder / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(ro)])
        out2 = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(ro / "new")])
    finally:
        ro.chmod(0o700)
    for o in (out, out2):
        assert o.exit_code == 1 and o.stderr.strip().startswith("error: cannot write") and "next: choose another folder with --dir" in o.stderr


def test_pdf_dir_with_output_is_bad_usage(fake, folder):
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--output", str(folder / "x.pdf")])
    assert out.exit_code == 2 and " next: " in out.stderr and fake.calls == []


def set_pdf_dir(value: str) -> None:
    from mifal.home import Home, home_dir, load_global_settings, save_global_settings

    h = Home(home_dir())
    g = load_global_settings(h)
    g.lab.pdf_dir = value
    save_global_settings(h, g)


def test_pdf_setting_relative_counts_from_the_repo_and_absolute_is_used_as_is(fake, repo_dir, tmp_path):
    set_pdf_dir("docs/experiments")
    out = runner.invoke(app, ["lab", "pdf", "3"])
    assert out.exit_code == 0 and out.stdout.strip() == str(repo_dir / "docs" / "experiments" / "experiment-3.pdf")
    assert not (repo_dir / "docs" / "experiments" / ".gitignore").exists() and not exp_dir(repo_dir).exists()
    set_pdf_dir(str(tmp_path / "abs"))
    out = runner.invoke(app, ["lab", "pdf", "3"])
    assert out.exit_code == 0 and (tmp_path / "abs" / "experiment-3.pdf").is_file()


def test_pdf_setting_naming_the_default_folder_gets_its_gitignore(fake, repo_dir):
    before = untracked(repo_dir)
    set_pdf_dir(".mifal/./experiments/")
    out = runner.invoke(app, ["lab", "pdf", "3"])
    assert out.exit_code == 0, out.stderr
    assert (exp_dir(repo_dir) / ".gitignore").read_text() == "*\n"
    assert untracked(repo_dir) == before
    set_pdf_dir(".mifal/other")  # any other folder under .mifal gets none
    assert runner.invoke(app, ["lab", "pdf", "3"]).exit_code == 0
    assert not (repo_dir / ".mifal" / "other" / ".gitignore").exists()


def test_pdf_dir_and_output_win_over_the_setting(fake, repo_dir, tmp_path):
    set_pdf_dir("docs/experiments")
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(tmp_path / "d")])
    assert out.stdout.strip() == str(tmp_path / "d" / "experiment-3.pdf")
    out = runner.invoke(app, ["lab", "pdf", "3", "--output", str(tmp_path / "o.pdf")])
    assert out.stdout.strip() == str(tmp_path / "o.pdf")
    assert not (repo_dir / "docs").exists()


def test_pdf_setting_that_points_into_a_file_names_the_setting(fake, repo_dir):
    set_pdf_dir("README.md")
    out = runner.invoke(app, ["lab", "pdf", "3"])
    assert out.exit_code == 2 and "next: fix lab.pdf_dir on the Settings page, or pass --dir FOLDER" in out.stderr


class Viewer:
    """A stand-in viewer: a script that records the file it is given."""

    def __init__(self, tmp_path, monkeypatch, code: int = 0):
        import stat

        self.log = tmp_path / "viewer.log"
        script = tmp_path / "viewer.sh"
        script.write_text(f'#!/bin/sh\necho "$1" >> "{self.log}"\nexit {code}\n')
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        from mifal import cli_lab_pdf

        monkeypatch.setattr(cli_lab_pdf, "viewer_command", lambda: [str(script)])

    def opened(self) -> list[str]:
        return self.log.read_text().split() if self.log.exists() else []


def test_open_opens_the_written_path(fake, folder, tmp_path, monkeypatch):
    v = Viewer(tmp_path, monkeypatch)
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open"])
    assert out.exit_code == 0, out.stderr
    assert v.opened() == [str(folder / "experiment-3.pdf")] and out.stdout.strip() == str(folder / "experiment-3.pdf")


def test_open_opens_nothing_on_an_error_or_a_dry_run_or_inside_an_agent(fake, folder, tmp_path, monkeypatch, on):
    v = Viewer(tmp_path, monkeypatch)
    fake.error = ic.ApiError(503, "error: Chromium is not installed. next: install it", "chromium_missing")
    assert runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open"]).exit_code == 1
    fake.error = None
    assert runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open", "--dry-run"]).exit_code == 0
    (folder / "experiment-3.pdf").write_bytes(b"old")
    assert runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open"]).exit_code == 5
    monkeypatch.setenv("MIFAL_AGENT", "1")
    out = runner.invoke(app, ["lab", "pdf", "4", "--dir", str(folder), "--open"])
    assert out.exit_code == 0 and "warning: --open does nothing inside a mifal agent" in out.stderr
    assert v.opened() == []


def test_open_with_no_viewer_warns_and_still_succeeds(fake, folder, monkeypatch):
    from mifal import cli_lab_pdf

    monkeypatch.setattr(cli_lab_pdf, "viewer_command", lambda: None)
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open"])
    assert out.exit_code == 0 and out.stderr.startswith("warning: no viewer") and (folder / "experiment-3.pdf").is_file()
    doc = json.loads(runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open", "--force", "--json"]).stdout)
    assert doc["ok"] is True and doc["path"] == str(folder / "experiment-3.pdf") and doc["warnings"][0].startswith("no viewer")
    assert "warnings" not in json.loads(runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--force", "--json"]).stdout)


def test_open_with_a_failing_viewer_warns(fake, folder, tmp_path, monkeypatch):
    Viewer(tmp_path, monkeypatch, code=3)
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--open"])
    assert out.exit_code == 0 and "warning: the viewer" in out.stderr and "failed with exit code 3" in out.stderr


def test_pdf_waits_longer_than_both_server_limits_together():
    from mifal import lab_pdf

    assert cli.LAB_PDF_WAIT_S > lab_pdf.PDF_LIMIT_S + lab_pdf.QUEUE_LIMIT_S


def test_pdf_output_names_the_file(fake, folder):
    out = runner.invoke(app, ["lab", "pdf", "3", "--output", str(folder / "mine.pdf")])
    assert out.exit_code == 0 and out.stdout.strip() == str(folder / "mine.pdf")
    assert (folder / "mine.pdf").read_bytes() == b"%PDF-1.4 fake"


def test_pdf_refuses_a_file_that_exists_before_it_asks_the_server_and_force_replaces_it(fake, repo_dir):
    exp_dir(repo_dir).mkdir(parents=True)
    f = exp_dir(repo_dir) / "experiment-3.pdf"
    f.write_bytes(b"old")
    out = runner.invoke(app, ["lab", "pdf", "3"])
    assert out.exit_code == 5
    assert out.stderr.strip() == f"error: {f} exists. next: add --force or choose --output"
    assert f.read_bytes() == b"old" and fake.calls == []
    assert runner.invoke(app, ["lab", "pdf", "3", "--force"]).exit_code == 0
    assert f.read_bytes() == b"%PDF-1.4 fake"


def test_pdf_does_not_replace_a_file_that_appears_while_the_server_works(fake, folder):
    def appears(path: str, timeout: float) -> bytes:
        (folder / "experiment-3.pdf").write_bytes(b"new owner")
        return b"%PDF-1.4 fake"

    fake.get_bytes = appears  # type: ignore[method-assign]
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder)])
    assert out.exit_code == 5 and "next: add --force or choose --output" in out.stderr
    assert (folder / "experiment-3.pdf").read_bytes() == b"new owner"
    assert [p.name for p in folder.iterdir()] == ["experiment-3.pdf"]


def test_pdf_a_folder_or_a_missing_folder_is_bad_usage(fake, folder):
    (folder / "dir").mkdir()
    assert runner.invoke(app, ["lab", "pdf", "3", "-o", str(folder / "dir")]).exit_code == 2
    out = runner.invoke(app, ["lab", "pdf", "3", "-o", str(folder / "nope" / "x.pdf")])
    assert out.exit_code == 2 and "does not exist. next: create it or choose another --output" in out.stderr
    assert fake.calls == []


def test_pdf_json_has_the_path_and_the_size(fake, repo_dir):
    out = runner.invoke(app, ["lab", "pdf", "3", "--json"])
    assert out.exit_code == 0, out.stderr
    doc = json.loads(out.stdout)
    assert doc == {"schema": 1, "ok": True, "id": 3, "path": str(exp_dir(repo_dir) / "experiment-3.pdf"), "bytes": 13}


def test_pdf_dry_run_says_what_it_would_write_and_asks_no_server(fake, repo_dir, folder, on):
    out = runner.invoke(app, ["lab", "pdf", "3", "--dry-run"])
    assert out.exit_code == 0, out.stderr
    assert f"would write experiment #3 as a PDF to {exp_dir(repo_dir) / 'experiment-3.pdf'}" in out.stdout
    assert fake.calls == [] and list(folder.iterdir()) == [] and not exp_dir(repo_dir).exists()
    out = runner.invoke(app, ["lab", "pdf", "3", "--dry-run", "--dir", "new/x"])
    assert str(folder / "new" / "x" / "experiment-3.pdf") in out.stdout and not (folder / "new").exists()
    doc = json.loads(runner.invoke(app, ["lab", "pdf", "3", "--dry-run", "--json"]).stdout)
    assert doc["dry_run"] is True and len(doc["would"]) == 1


def test_pdf_dry_run_with_the_toggle_off_is_refused(fake, folder):
    out = runner.invoke(app, ["lab", "pdf", "3", "--dry-run"])
    assert out.exit_code == 5 and OFF in out.stderr


def test_pdf_dry_run_still_refuses_a_file_that_exists(fake, folder, on):
    (folder / "experiment-3.pdf").write_bytes(b"old")
    assert runner.invoke(app, ["lab", "pdf", "3", "--dry-run", "--dir", str(folder)]).exit_code == 5


@pytest.mark.parametrize("status,detail,reason,code", [
    (404, "error: no experiment 9. next: mifal lab list", "lab_refused", 4),
    (404, OFF, "feature_off", 5),
    (409, "error: another PDF is still being made. next: try again in a minute", "pdf_busy", 5),
    (502, "error: the page of experiment 3 could not be printed. next: open the experiment, then try again", "pdf_failed", 1),
    (503, "error: Chromium is not installed. next: install the browser with `python -m playwright install chromium`", "chromium_missing", 1),
    (503, "error: the web UI is not built. next: scripts/build.sh", "no_ui", 1),
    (503, "error: mifal is stopping. next: try again when it is back", "server_stopping", 1),
    (504, "error: the PDF was not ready after 60 seconds. next: try again", "pdf_timeout", 1),
])
def test_pdf_each_error_is_one_line_with_its_exit_code_and_writes_nothing(fake, folder, status, detail, reason, code):
    fake.error = ic.ApiError(status, detail, reason)
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder / "new")])
    assert out.exit_code == code, out.stderr
    assert out.stderr.strip().startswith("error: ") and " next: " in out.stderr and len(out.stderr.strip().splitlines()) == 1
    if reason != "feature_off":
        assert out.stderr.strip() == detail
    assert list(folder.iterdir()) == []  # not even the folder


def test_pdf_an_answer_that_is_not_a_pdf_is_a_failure(fake, folder):
    fake.pdf = b"<html>"
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder / "new")])
    assert out.exit_code == 1 and "did not send a PDF" in out.stderr and list(folder.iterdir()) == []


def test_pdf_json_error_has_the_reason_as_its_code(fake, folder):
    fake.error = ic.ApiError(503, "error: Chromium is not installed. next: install it", "chromium_missing")
    out = runner.invoke(app, ["lab", "pdf", "3", "--dir", str(folder), "--json"])
    assert out.exit_code == 1
    assert json.loads(out.stdout)["error"]["code"] == "chromium_missing"


def test_a_lab_error_of_500_or_more_exits_1_for_every_lab_command(fake):
    fake.error = ic.ApiError(500, "error: the store broke. next: mifal doctor", None)
    assert runner.invoke(app, ["lab", "list"]).exit_code == 1


# -- the Planner blocks of #1461 --------------------------------------------------------------------------------------------


INSTRUCTIONS = {
    **DETAIL, "state": "draft",
    "change": {
        "field": "planner_instructions",
        "a": {"instructions": "today (1a2b3c4d)", "source": "today", "ref": "", "text": "You are the Planner.\n\nPlan well."},
        "b": {"instructions": "file v2.md (5e6f7a8b)", "source": "file", "ref": "v2.md", "text": "You plan, version two."},
    },
}


def test_a_file_side_is_read_by_the_cli_and_sent_as_text_and_name(fake, on, tmp_path):
    (tmp_path / "v2.md").write_text("You plan, version two.\n")
    f = tmp_path / "e.yaml"
    f.write_text(yaml.safe_dump({**yaml.safe_load(lab.TEMPLATE), "change": {"field": "planner_instructions", "a": "today", "b": {"file": "v2.md"}}}))  # relative to the experiment file
    out = runner.invoke(app, ["lab", "new", "--file", str(f)])
    assert out.exit_code == 0, out.stderr
    sent = fake.calls[-1][2]["change"]
    assert sent == {"field": "planner_instructions", "a": "today", "b": {"text": "You plan, version two.\n", "name": "v2.md"}}


def test_a_file_side_that_cannot_be_read_is_one_line_with_next(fake, on, tmp_path):
    f = tmp_path / "e.yaml"
    f.write_text(yaml.safe_dump({**yaml.safe_load(lab.TEMPLATE), "change": {"field": "planner_instructions", "a": "today", "b": {"file": "missing.md"}}}))
    out = runner.invoke(app, ["lab", "new", "--file", str(f)])
    assert out.exit_code == 2 and out.stderr.startswith("error: change.b.file ") and " next: " in out.stderr


def test_show_instructions_prints_both_texts_and_json_has_the_labels(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: INSTRUCTIONS)
    out = runner.invoke(app, ["lab", "show", "3", "--instructions"])
    assert out.exit_code == 0, out.stderr
    for text in ("side A: today (1a2b3c4d) (today)", "You are the Planner.", "Plan well.", "side B: file v2.md (5e6f7a8b) (file)", "You plan, version two."):
        assert text in out.stdout, text
    as_json = json.loads(runner.invoke(app, ["lab", "show", "3", "--instructions", "--json"]).stdout)
    assert as_json["a"] == {"label": "today (1a2b3c4d)", "source": "today", "text": "You are the Planner.\n\nPlan well."}
    assert as_json["b"]["label"] == "file v2.md (5e6f7a8b)" and as_json["id"] == 3 and as_json["schema"]


def test_show_instructions_of_another_change_is_a_usage_error_in_one_line(fake):
    out = runner.invoke(app, ["lab", "show", "3", "--instructions"])
    assert out.exit_code == 2 and out.stderr.strip() == "error: experiment 3 does not change the Planner's instructions. next: mifal lab show 3"


def test_the_page_of_a_plan_names_the_instructions_without_their_text():
    from mifal.cli_lab_trial import side_text

    assert side_text(INSTRUCTIONS["change"]["a"]) == "instructions today (1a2b3c4d)"
    assert side_text({"brain_notes": False, "model": "opus", "effort": "high"}) == "opus, high effort, brain notes False"


def test_a_cost_verdict_prints_the_file_match_of_both_sides_next_to_it(fake, monkeypatch):
    from mifal.cli_lab_trial import trial_lines

    base = {**DETAIL, "step": "planner", "state": "counted", "measure": {"id": "cost_usd", "name": "Cost", "unit": "USD", "direction": "lower"}, "result": {
        "verdict": "clear", "reason": "B is cheaper", "counts": {"text": "better on 9, worse on 1, equal on 0 of 10"}, "mean_difference": -0.4, "low": -0.5, "high": -0.3, "sides": {}, "left_out": [], "rows": [],
    }}
    bad = {**base, "result": {**base["result"], "file_match_check": {"a": 0.61, "b": 0.42, "cheaper": "b", "text": "The cheaper side (B) was worse at naming the right files."}}}
    lines = trial_lines(bad, color=False)
    at = next(i for i, ln in enumerate(lines) if ln.startswith("  verdict:"))
    assert lines[at + 1] == "  file match: side A 0.61, side B 0.42"
    assert lines[at + 2] == "  watch out: The cheaper side (B) was worse at naming the right files. A cheap bad plan is no win."
    fine = {**base, "result": {**base["result"], "file_match_check": {"a": 0.5, "b": 0.6, "cheaper": "b", "text": None}}}
    out = "\n".join(trial_lines(fine, color=False))
    assert "file match: side A 0.50, side B 0.60" in out and "watch out" not in out
    stopped = {**base, "state": "stopped", "result": None, "file_match_check": {"a": 0.5, "b": 0.1, "cheaper": "b", "text": "x."}}
    assert any("file match: side A 0.50, side B 0.10" in ln for ln in trial_lines(stopped, color=False))
    assert not any("file match: side" in ln for ln in trial_lines({**base, "main_measure": "file_match"}, color=False))


def test_the_template_shows_the_sides_of_the_new_changes_and_the_ratio_form():
    for text in ("planner_brain_notes:", "planner_instructions:", "{file: instructions.md}", "planner_turns:", "cost_usd/hits", "0 has no value"):
        assert text in lab.TEMPLATE, text
    assert yaml.safe_load(lab.TEMPLATE)["change"]["field"] == "planner_model"


def test_blocks_prints_the_new_changes_and_measures(fake):
    out = runner.invoke(app, ["lab", "blocks"])
    assert out.exit_code == 0, out.stderr
    for text in ("planner_brain_notes (planner)", "planner_instructions (planner)", "planner_turns (planner)", "cost_usd (planner)", "minutes (planner)", "turns (planner)"):
        assert text in out.stdout, text


# -- a bring-your-own test (#1465) -------------------------------------------------------------------------------

OWN = {
    **DETAIL, "id": 7, "state": "waiting", "step": "own", "verdict": None, "result": None, "main_measure": "score", "side_measures": [],
    "change": {"field": "own_command", "a": "for i in $(seq 1 3)\ndo\n  expr $i + 1\ndone\n", "b": "echo $((1+1))"},
    "own": {"commit": "c" * 40, "cases": {"repeat": 20}, "score": '#!/bin/sh\ncat "$OUT/seconds.txt"\n', "unit": "seconds", "better": "lower", "time_limit_s": 60, "checked": []},
    "budget_usd": 0.0, "tickets": 20, "pause_reason": "",
}
SIDE = {"exit_code": 0, "score": 4.1, "error": "", "stdout": "\n".join(f"line {n}" for n in range(30)) + "\n", "stderr": "warn\n", "seconds": 4.1, "files": ["seconds.txt", "stdout.txt"]}
CHECK = {"id": 7, "case": "check", "first": "b", "excluded": False, "a": SIDE, "b": {**SIDE, "score": None, "exit_code": 1, "error": "the command exited with code 1", "stdout": ""}}


def test_the_own_template_is_printed_and_is_the_example_the_server_accepts(fake, on, tmp_path):
    out = runner.invoke(app, ["lab", "new", "--template", "own"])
    assert out.exit_code == 0 and out.stdout == lab.template_own() and not fake.calls
    body = yaml.safe_load(out.stdout)
    assert body["step"] == "own" and body["own"]["cases"] == {"repeat": 20} and body["budget_usd"] == 0
    assert json.loads(runner.invoke(app, ["lab", "new", "--template", "own", "--json"]).stdout)["template"] == lab.template_own()
    f = tmp_path / "test.yaml"
    f.write_text(out.stdout)
    assert runner.invoke(app, ["lab", "new", "--file", str(f)]).exit_code == 0
    assert fake.calls[-1] == ("POST", "/lab/experiments", body)


def test_a_score_script_and_a_command_can_be_files_and_the_server_gets_their_text(fake, on, tmp_path):
    (tmp_path / "score.sh").write_text("#!/bin/sh\necho 3\n")
    (tmp_path / "a.sh").write_text("echo a\n")
    body = yaml.safe_load(lab.template_own())
    body["own"]["score"] = {"file": "score.sh"}
    body["change"]["a"] = {"file": "a.sh"}
    f = tmp_path / "test.yaml"
    f.write_text(yaml.safe_dump(body))
    assert runner.invoke(app, ["lab", "new", "--file", str(f)]).exit_code == 0
    sent = fake.calls[-1][2]
    assert sent["own"]["score"] == "#!/bin/sh\necho 3\n" and sent["change"]["a"] == "echo a\n"
    (tmp_path / "score.sh").unlink()
    gone = runner.invoke(app, ["lab", "new", "--file", str(f)])
    assert gone.exit_code == 2 and "own.score.file" in gone.stderr and " next: " in gone.stderr


def test_show_prints_both_commands_and_the_score_script_in_full_before_approval(fake):
    fake.get = lambda path: OWN  # type: ignore[method-assign]
    out = runner.invoke(app, ["lab", "show", "7"])
    assert out.exit_code == 0, out.stderr
    for line in ("command A:", "      for i in $(seq 1 3)", "      do", "        expr $i + 1", "      done", "command B:", "      echo $((1+1))",
                 "score script", "      #!/bin/sh", '      cat "$OUT/seconds.txt"', "cases: 20 runs of each command", "time limit: 60 s for each command", "c" * 12):
        assert line in out.stdout, line
    assert "lower is better" in out.stdout


def test_show_of_an_ended_own_trial_prints_cases_scores_and_the_limit(fake):
    ended = {**OWN, "state": "counted", "verdict": "clear", "measure": {"id": "score", "name": "Score", "unit": "seconds", "direction": "lower"},
             "limit_note": "only what the script counts", "result": {
                 "verdict": "clear", "reason": "B is better", "counts": {"text": "better on 20, worse on 0, equal on 0 of 20"}, "mean_difference": -4.0, "low": -4.2, "high": -3.8,
                 "sides": {"a": {"mean_measure": 4.1, "mean_seconds": 4.1, "failed_tries": 1}, "b": {"mean_measure": 0.1, "mean_seconds": 0.1, "failed_tries": 0}},
                 "left_out": [{"ticket": 3, "reason": "command A failed twice: x"}], "rows": [{"ticket": 1, "case": "1", "a": 4.1, "b": 0.1, "difference": -4.0}]}}
    fake.get = lambda path: ended  # type: ignore[method-assign]
    out = runner.invoke(app, ["lab", "show", "7"])
    assert out.exit_code == 0
    assert "verdict: clear" in out.stdout and "lower is better" in out.stdout and "command A: mean score 4.100 seconds" in out.stdout
    assert "left out: case #3: command A failed twice: x" in out.stdout and "limit: only what the script counts" in out.stdout and "file match" not in out.stdout


def test_show_a_case_prints_both_commands(fake):
    case = {"ticket": 2, "case": "2", "first": "b", "left_out": None, "a": SIDE, "b": CHECK["b"]}
    fake.get = lambda path: case  # type: ignore[method-assign]
    out = runner.invoke(app, ["lab", "show", "7", "--ticket", "2"])
    assert out.exit_code == 0 and "case 2" in out.stdout and "side A: score 4.1" in out.stdout and "side B: no score" in out.stdout
    assert "error: the command exited with code 1" in out.stdout


def test_check_posts_with_a_long_wait_and_prints_both_sides_and_no_verdict(fake, on):
    waited: list[float] = []

    def get(path: str) -> Any:
        return OWN

    def post_slow(path: str, timeout: float, body: Any = None) -> Any:
        fake.calls.append(("POST", path, body))
        waited.append(timeout)
        return CHECK

    fake.get, fake.post_slow = get, post_slow  # type: ignore[method-assign, attr-defined]
    out = runner.invoke(app, ["lab", "check", "7"])
    assert out.exit_code == 0, out.stderr
    assert fake.calls[-1] == ("POST", "/lab/experiments/7/check", None) and waited == [4 * 60 + 600]
    assert "checked case check" in out.stdout and "side B ran first" in out.stdout and "no verdict is made" in out.stdout
    assert "side A: score 4.1" in out.stdout and "side B: no score" in out.stdout and "error: the command exited with code 1" in out.stdout
    assert "(the last 12 lines)" in out.stdout and "line 29" in out.stdout and "line 17" not in out.stdout and "verdict:" not in out.stdout.replace("no verdict is made", "")
    assert json.loads(runner.invoke(app, ["lab", "check", "7", "--json"]).stdout) == {"schema": 1, **CHECK}


def test_check_refuses_an_experiment_that_is_not_an_own_test_and_an_agent(fake, on, monkeypatch):
    out = runner.invoke(app, ["lab", "check", "3"])
    assert out.exit_code == 2 and "not a bring-your-own test" in out.stderr and " next: " in out.stderr
    monkeypatch.setenv("MIFAL_AGENT", "1")
    agent = runner.invoke(app, ["lab", "check", "7"])
    assert agent.exit_code == 5 and " next: " in agent.stderr


def test_check_with_dry_run_runs_nothing(fake, on):
    out = runner.invoke(app, ["lab", "check", "7", "--dry-run"])
    assert out.exit_code == 0 and "no verdict, no money" in out.stdout and fake.calls == []


# -- an Explore (#1464) ----------------------------------------------------------------------------------------------------

EXPLORE = {
    **DETAIL, "mode": "explore", "state": "counted", "verdict": None, "change": None, "main_measure": "", "side_measures": [], "tickets": None, "looks": [],
    "h1": "", "h0": "", "other_explanations": "", "min_difference": None, "earlier": [],
    "question": "Why does the Coder run long test suites several times?",
    "result": {
        "report": "This is exploration. Nothing here is proven.\n\n## What it tried\n\nIt ran 4 suites [runs/3/1/run.json] and 9 [not found in the files].\n",
        "end_reason": "the agent was done",
        "drafts": [
            {"ok": True, "text": "question: Does effort help?\nmode: trial\n", "reason": "", "id": 8},
            {"ok": False, "text": "question: Is it?\nchange: {field: planner_vibes}\n", "reason": "the Planner's change must be one of planner_model, not 'planner_vibes'", "id": None},
        ],
        "needs": ["a package index", "the site example.org"], "patch": {"path": "/x/_lab/3/results/files/changes.patch", "lines": 6}, "refused_calls": 2,
        "left_out": [{"path": "big.bin", "why": "not text"}], "numbers_not_found": 1,
    },
    "patch_text": "diff --git a/x b/x\n+x = 2\n",
}


def test_show_an_explore_prints_the_report_the_drafts_what_it_asked_for_and_the_patch(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: EXPLORE)
    out = runner.invoke(app, ["lab", "show", "3"])
    assert out.exit_code == 0, out.stderr
    lines = out.stdout.splitlines()
    assert "    This is exploration. Nothing here is proven." in lines
    for text in ("how it ended: the agent was done", "9 [not found in the files]", "drafts of Trials: 2", "1. draft Trial #8: Does effort help?",
                 "2. kept as text, not a draft: the Planner's change must be one of planner_model", "it asked for (shown to you; nothing is granted by itself):",
                 "- a package index", "- the site example.org", "patch: 6 lines, saved at /x/_lab/3/results/files/changes.patch; it is only shown and mifal never applies it",
                 "mifal lab show 3 --patch", "1 numbers in the report are marked: not found in the files", "refused: 2", "files left out of the results: 1"):
        assert text in out.stdout, text


def test_show_an_explore_that_has_no_report_yet_or_left_none(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {**EXPLORE, "state": "running", "result": None})
    assert "explore: no report yet" in runner.invoke(app, ["lab", "show", "3"]).stdout
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {**EXPLORE, "state": "stopped", "result": None})
    assert "explore: it left no report" in runner.invoke(app, ["lab", "show", "3"]).stdout


def test_show_an_explore_cleans_what_the_agent_wrote(fake, monkeypatch):
    dirty = {**EXPLORE, "result": {**EXPLORE["result"], "report": "This is exploration. Nothing here is proven.\n\x1b[31mred\x1b[0m text\n", "needs": ["a \x1b[2Jthing"]}}
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: dirty)
    out = runner.invoke(app, ["lab", "show", "3"])
    assert "\x1b" not in out.stdout and "red" in out.stdout and "a [2Jthing" in out.stdout


def test_show_patch_prints_the_patch_and_json_has_the_text(fake, monkeypatch):
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: EXPLORE)
    out = runner.invoke(app, ["lab", "show", "3", "--patch"])
    assert out.exit_code == 0 and out.stdout == "diff --git a/x b/x\n+x = 2\n"
    as_json = json.loads(runner.invoke(app, ["lab", "show", "3", "--patch", "--json"]).stdout)
    assert as_json["patch_text"] == EXPLORE["patch_text"] and as_json["id"] == 3
    full = json.loads(runner.invoke(app, ["lab", "show", "3", "--json"]).stdout)
    assert full["result"]["drafts"][0]["id"] == 8 and full["result"]["needs"] == ["a package index", "the site example.org"] and full["patch_text"]
    monkeypatch.setattr(fake, "_answer", lambda method, path, body: {**EXPLORE, "patch_text": None})
    none = runner.invoke(app, ["lab", "show", "3", "--patch"])
    assert none.exit_code == 2 and "left no patch" in none.stderr
