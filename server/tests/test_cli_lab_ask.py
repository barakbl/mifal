"""`mifal lab ask` against a fake client (#1462): the answers as text and JSON, --save, --dry-run, the agent refusal, the exit codes, Ctrl-C."""

from __future__ import annotations

import json
from typing import Any

import pytest
from cli_helpers import runner

from mifal import cli, features, lab
from mifal import issue_client as ic
from mifal.cli import app
from mifal.home import Home, home_dir

PLAN = {
    "mode": "trial", "source": "owner", "step": "planner", "question": "Does high effort name more of the right files?", "background": "Nothing known yet.",
    "h1": "High effort names more files.", "h0": "Both name the same files.", "other_explanations": "", "background_refs": [], "side_measures": ["cost_usd"],
    "change": {"field": "planner_effort", "a": {"model": "sonnet", "effort": "medium"}, "b": {"model": "sonnet", "effort": "high"}},
    "main_measure": "file_match", "min_difference": 0.1, "tickets": 20, "looks": [10, 20], "budget_usd": 40.0,
}
WHY = {"blocks": "Effort is the one difference.", "h1": "More thinking finds files.", "h0": "Otherwise nothing differs.", "min_difference": "Ten points matter.",
       "tickets": "Twenty give a fair look.", "budget": "Covers both sides."}
BEFORE = {
    "estimate": {"usd": 18.0, "hours": 3.0, "sides": {}, "text": "about $18 and 3 hours, from 40 past Planner steps"}, "budget_usd": 40.0, "power": 0.62,
    "power_text": "If B is really better by 0.1, this plan finds it in about 62 of 100 Trials.",
    "count": {"counted": 3, "with_difference": 1, "expected_false": 0.2, "text": "t", "chance_text": "3 Trials counted."},
    "trials_text": "3 Trials counted. By chance alone, expect 0 or 1 of them to show a difference that is not real.",
    "earlier": {"id": 2, "state": "counted", "verdict": "clear", "question": "q", "text": "Experiment #2 tested the same blocks and ended with a clear difference."},
}


def asked(result: dict[str, Any] | None, state: str = "done", **kw) -> dict[str, Any]:
    return {"id": "abc123", "state": state, "question": "does high effort help?", "started": "t", "finished": None, "cost_usd": 0.04, "max_usd": 0.5,
            "result": result, "code": None, "error": "", **kw}


DRAFT = {"answer": "draft", "plan": PLAN, "sides": {"a": {"model": "claude-sonnet", "effort": "medium"}, "b": {"model": "claude-sonnet", "effort": "high"}},
         "why": WHY, "before": BEFORE, "warnings": ["The plan uses 20 tickets, and the bench can give 12 now."], "missing": None, "ticket": None, "reason": "", "explore_note": ""}
MISSING = {**DRAFT, "answer": "missing_block", "missing": {"block": "Brain notes on or off", "why": "The Lab cannot switch notes."},
           "ticket": {"title": "Lab block: Brain notes on or off", "body": "The Lab could not test a question.\n\n**Question:** x"}}
CANNOT = {"answer": "cannot_test", "plan": None, "sides": None, "why": {}, "before": None, "warnings": [], "missing": None, "ticket": None,
          "reason": "Taste cannot be counted.", "explore_note": "An Explore may help."}


class Fake:
    repo = "o-r"
    base = "http://x"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.answers: list[Any] = []  # what POST /lab/ask and each poll answer, in order
        self.error: ic.ApiError | None = None

    def _url(self, path: str) -> str:
        return "http://x/api/repos/o-r" + path

    def _next(self) -> Any:
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, BaseException):
            raise a
        return a

    def _answer(self, method: str, path: str, body: Any) -> Any:
        self.calls.append((method, path, body))
        if self.error:
            raise self.error
        if path == "/lab/experiments":
            return {"id": 7, "state": "draft", "version": 1}
        if path.endswith("/cancel"):
            return asked(None, "cancelled")
        return self._next()

    def get(self, path: str) -> Any:
        return self._answer("GET", path, None)

    def post(self, path: str, body: Any = None) -> Any:
        return self._answer("POST", path, body)


@pytest.fixture
def fake(monkeypatch) -> Fake:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli, "LAB_ASK_POLL_S", 0.0)
    client = Fake()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    return client


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


def ask(*argv: str):
    return runner.invoke(app, ["lab", "ask", *argv])


def test_a_draft_is_printed_with_a_reason_for_each_part_and_the_facts_before_approval(fake):
    fake.answers = [asked(DRAFT)]
    out = ask("does high effort help?")
    assert out.exit_code == 0, out.stderr
    assert fake.calls == [("POST", "/lab/ask", {"question": "does high effort help?"})]
    text = out.stdout
    for line in ("A draft of a Trial (nothing is saved yet)", "planner_effort: A claude-sonnet, medium effort, B claude-sonnet, high effort", "why: Effort is the one difference.", "Tickets: 20", "Budget: $40",
                 "It costs: about $18 and 3 hours", "Chance of finding it: If B is really better by 0.1", "Trials so far: 3 Trials counted.",
                 "Tested before: Experiment #2 tested the same blocks", "warning: The plan uses 20 tickets", "This question cost $0.04 of at most $0.50"):
        assert line in text, line
    # the next step opens this very answer: it does not ask again (and pay again) to save it
    assert "next: open http://x/r/o-r/lab/new?ask=abc123 to fill in this plan" in text
    assert "Asking again costs again" in text and "mifal lab ask 'does high effort help?' --save" not in text


def test_it_polls_a_running_question_until_it_ends(fake):
    fake.answers = [asked(None, "running"), asked(None, "running"), asked(DRAFT)]
    assert ask("does high effort help?").exit_code == 0
    assert [c[:2] for c in fake.calls] == [("POST", "/lab/ask"), ("GET", "/lab/ask/abc123"), ("GET", "/lab/ask/abc123")]


def test_a_missing_block_prints_the_nearest_test_and_the_ticket_text_and_opens_nothing(fake):
    fake.answers = [asked(MISSING)]
    out = ask("do brain notes help the Planner?")
    assert out.exit_code == 0
    assert "Not with today's blocks." in out.stdout and "Missing block: Brain notes on or off" in out.stdout and "The nearest test that is possible today" in out.stdout
    assert "title: Lab block: Brain notes on or off" in out.stdout and "(not opened)" in out.stdout
    assert [c[1] for c in fake.calls] == ["/lab/ask"]


def test_a_question_that_cannot_be_tested_says_why_and_that_explore_may_help(fake):
    fake.answers = [asked(CANNOT)]
    out = ask("is it nice?")
    assert out.exit_code == 0 and "This cannot be tested." in out.stdout and "Taste cannot be counted." in out.stdout and "An Explore may help." in out.stdout


def test_nothing_is_saved_without_save_and_save_posts_the_checked_plan_as_a_draft(fake):
    fake.answers = [asked(DRAFT)]
    ask("does high effort help?")
    assert all(c[1] != "/lab/experiments" for c in fake.calls)
    out = ask("does high effort help?", "--save")
    assert out.exit_code == 0 and ("POST", "/lab/experiments", PLAN) in fake.calls
    assert "Saved as draft #7. next: mifal lab show 7" in out.stdout


def test_save_with_another_answer_says_there_is_nothing_to_save(fake):
    for result in (MISSING, CANNOT):
        fake.calls.clear()
        fake.answers = [asked(result)]
        out = ask("q?", "--save")
        assert out.exit_code == 0 and "nothing was saved" in out.stderr and all(c[1] != "/lab/experiments" for c in fake.calls)


def test_json_has_the_schema_the_answer_and_what_was_saved(fake):
    fake.answers = [asked(DRAFT)]
    doc = json.loads(runner.invoke(app, ["lab", "ask", "does high effort help?", "--json", "--save"]).stdout)
    assert doc["schema"] == 1 and doc["ok"] is True and doc["state"] == "done" and doc["cost_usd"] == 0.04 and doc["max_usd"] == 0.5
    assert doc["result"]["answer"] == "draft" and doc["result"]["plan"] == PLAN and doc["saved"] == {"id": 7, "state": "draft"}
    fake.answers = [asked(CANNOT)]
    assert json.loads(runner.invoke(app, ["lab", "ask", "q?", "--json"]).stdout)["saved"] is None


@pytest.mark.parametrize("code,exit_code", [("agent_failed", 1), ("draft_refused", 1), ("cost_limit", 1), ("usage_limit", 5), ("cancelled", 1)])
def test_a_question_that_ended_without_an_answer_has_the_error_line_and_a_shared_exit_code(fake, code, exit_code):
    fake.answers = [asked(None, "failed", code=code, error="error: the model said no. next: ask again in other words")]
    out = ask("q?")
    assert out.exit_code == exit_code and out.stderr.strip() == "error: the model said no. next: ask again in other words"
    doc = json.loads(runner.invoke(app, ["lab", "ask", "q?", "--json"]).stdout)
    assert doc["error"]["code"] == code and doc["error"]["next"] == "ask again in other words"


def test_the_amount_a_failed_question_spent_is_in_the_error_line_the_cli_prints(fake):
    line = "error: the agent's draft was refused twice: tickets must be 10 to 60; $0.09 was spent (it counts in no experiment's budget). next: ask again in other words"
    fake.answers = [asked(None, "failed", code="draft_refused", error=line, cost_usd=0.09)]
    out = ask("q?")
    assert out.exit_code == 1 and "$0.09 was spent" in out.stderr
    doc = json.loads(runner.invoke(app, ["lab", "ask", "q?", "--json"]).stdout)
    assert "$0.09 was spent" in doc["error"]["message"]


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001])
def test_an_empty_or_long_question_is_bad_usage_and_nothing_is_sent(fake, question):
    out = ask(question)
    assert out.exit_code == 2 and out.stderr.startswith("error: ") and " next: " in out.stderr and fake.calls == []


def test_the_toggle_off_and_another_running_question_are_refusals(fake):
    fake.error = ic.ApiError(404, "error: the Lab is off. next: turn on mifal-1384-lab on the Toggles page", "feature_off")
    assert ask("q?").exit_code == 5
    fake.error = ic.ApiError(409, "error: another question is still running. next: wait for it, or cancel it", "lab_refused")
    out = ask("q?")
    assert out.exit_code == 5 and "another question is still running" in out.stderr


def test_it_is_refused_inside_a_mifal_agent_but_a_dry_run_is_not(fake, on, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    out = ask("q?")
    assert out.exit_code == 5 and "refused inside a mifal agent" in out.stderr and fake.calls == []
    out = ask("q?", "--dry-run")
    assert out.exit_code == 0 and "dry run" in (out.stdout + out.stderr).lower() and "at most $0.50" in out.stdout + out.stderr and fake.calls == []


def test_a_dry_run_with_the_toggle_off_says_how_to_turn_it_on(fake):
    out = ask("q?", "--dry-run")
    assert out.exit_code == 5 and "turn on mifal-1384-lab" in out.stderr and fake.calls == []


def test_ctrl_c_cancels_the_question_and_exits_130(fake):
    fake.answers = [asked(None, "running"), KeyboardInterrupt()]
    out = ask("q?")
    assert out.exit_code == 130 and "the question was cancelled" in out.stderr
    assert fake.calls[-1][:2] == ("POST", "/lab/ask/abc123/cancel")


def test_a_question_that_runs_past_the_deadline_is_cancelled(fake, monkeypatch):
    monkeypatch.setattr(cli, "LAB_ASK_DEADLINE_S", -1.0)
    fake.answers = [asked(None, "running")]
    out = ask("q?")
    assert out.exit_code == 1 and "more than 5 minutes" in out.stderr and fake.calls[-1][:2] == ("POST", "/lab/ask/abc123/cancel")
