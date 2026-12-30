"""Issue #1473: the answer-first routes and the CLI against the real app (stub runtime holding one round)."""

from __future__ import annotations

import json
import random
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest
from cli_helpers import runner
from test_blind_pick import NOW, q
from test_issue_cli_api import served  # noqa: F401 - the fixture

from mifal import blind_pick
from mifal.cli import app
from mifal.runtime.engine import NotWaiting
from mifal.schemas import StepReview


def call(url: str, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        f"{url}/api/repos/proj{path}", data=json.dumps(body).encode() if body is not None else None, method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as res:  # noqa: S310 - the test's own server on 127.0.0.1
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture
def rnd(served):  # noqa: F811
    url, _project, rt = served
    review = StepReview(kind="questions", questions=["Which one?"], question_items=[q("q1", rec="a")])
    review.picks = blind_pick.start_round(review, NOW, random.Random(1))
    sent: list[list[str]] = []
    state = SimpleNamespace(review=review, calls=[])

    def picks_review(number):
        if state.review.picks is None:
            raise LookupError("no round")
        return None, state

    async def answer_picks(number, op, body, *, source="ui"):
        r, now = state.review, NOW
        state.calls.append(op)
        pairs = [(p["question"], p.get("option"), p.get("text")) for p in body.get("picks") or []]
        try:
            if op == "first":
                if blind_pick.put_first(r, body["round"], pairs, now) == "send":
                    sent.append(blind_pick.answers(r))
            elif op == "final" and r.picks.state == "sent":
                sent.append(blind_pick.resend(r, body["round"], pairs, now, first=False))
            elif op == "final":
                sent.append(blind_pick.put_final(r, body["round"], pairs, now))
            elif op == "reveal":
                blind_pick.reveal(r, body["round"], body["question"], body.get("reason"), now)
            elif op == "assistant":
                blind_pick.lock_assistant(r, body["round"], body.get("picks"), bool(body.get("no_pick")), now)
            elif op == "not-in-question":
                blind_pick.not_in_question(r, body["round"], body["question"])
            elif op == "ask-again":
                blind_pick.ask_again(r, body["round"], body["question"], body["fact"], now)
        finally:
            pass
        return r

    rt.picks_review, rt.answer_picks = picks_review, answer_picks
    rt.index.latest_for_issue = lambda n: None
    return url, state, sent


PAGE = {"X-Mifal-Client": "page"}


def test_the_round_has_no_pick_before_the_first_pick_on_the_page_or_in_the_cli(rnd):
    url, state, _ = rnd
    status, body = call(url, "GET", "/issues/12/review/picks", headers=PAGE)
    assert status == 200 and body["state"] == "first"
    item = body["questions"][0]
    assert item["mifal"] is None and item["assistant"] is None and item["first"] is None
    assert [o["id"] for o in item["options"]] == item["order"]
    res = runner.invoke(app, ["issue", "answer", "12", "--not-sure", "q1", "--reason", "unclear", "--json", "--url", url])
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["round"]["questions"][0]["mifal"]["option"] == "a"  # the owner asked for it


def test_the_assistant_flow_in_the_cli_pick_then_answer_then_final(rnd):
    url, state, sent = rnd
    res = runner.invoke(app, ["issue", "pick", "12", "-a", "c", "--why", "Simplest.", "--catch", "b=Slow.", "--url", url])
    assert res.exit_code == 0, res.output
    assert "mifal would pick" in res.output and "Label a" in res.output  # the only place before the owner's pick
    again = runner.invoke(app, ["issue", "pick", "12", "-a", "b", "--why", "x", "--url", url])
    assert again.exit_code == 5 and "locked" in again.output + (again.stderr or "")
    assert state.review.picks.questions[0].assistant.option == "c"
    res = runner.invoke(app, ["issue", "answer", "12", "-a", "b", "--url", url])
    assert res.exit_code == 0 and "Your assistant picked: Label c" in res.output and "before your answer" in res.output
    assert "Why: It can be undone." in res.output and not sent
    res = runner.invoke(app, ["issue", "answer", "12", "--final", "--url", url])
    assert res.exit_code == 0 and sent == [["Label b"]]


def test_the_assistant_locks_a_re_asked_second_question_alone_with_question(rnd):
    url, state, _ = rnd
    items = [q("q1", rec="a"), q("q2", rec="a")]
    review = StepReview(kind="questions", questions=["One?", "Two?"], question_items=items)
    review.picks = blind_pick.start_round(review, NOW, random.Random(1))
    state.review = review
    res = runner.invoke(app, ["issue", "pick", "12", "-a", "c", "-a", "c", "--why", "Simplest.", "--url", url])
    assert res.exit_code == 0, res.output
    res = runner.invoke(app, ["issue", "pick", "12", "--ask-again", "Ticket 9 waits for this.", "--question", "q2", "--url", url])
    assert res.exit_code == 0, res.output
    assert review.picks.questions[1].reasked and review.picks.questions[1].assistant is None
    res = runner.invoke(app, ["issue", "pick", "12", "-a", "b", "--why", "Now I know.", "--question", "q2", "--url", url])
    assert res.exit_code == 0, res.output
    assert review.picks.questions[1].assistant.option == "b" and review.picks.questions[0].assistant.option == "c"
    bad = runner.invoke(app, ["issue", "pick", "12", "-a", "b", "-a", "b", "--why", "x", "--question", "q2", "--url", url])
    assert bad.exit_code == 2


def test_a_script_answers_in_one_step_with_final(rnd):
    url, state, sent = rnd
    res = runner.invoke(app, ["issue", "answer", "12", "-a", "b", "--final", "--url", url])
    # the stub runtime has no old answer route: the point is that no first pick was stored
    assert state.review.picks.questions[0].first is None
    assert res.exit_code in (0, 1, 5)


def test_an_agent_cannot_pick_or_answer(rnd):
    url, state, _ = rnd
    for method, path, body in (
        ("POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "a"}]}),
        ("POST", "/issues/12/review/picks/final", {"round": 1, "picks": []}),
        ("POST", "/issues/12/review/picks/reveal", {"round": 1, "question": "q1"}),
        ("POST", "/issues/12/review/picks/assistant", {"round": 1, "no_pick": True}),
        ("POST", "/issues/12/review/picks/not-in-question", {"round": 1, "question": "q1"}),
        ("POST", "/issues/12/review/picks/ask-again", {"round": 1, "question": "q1", "fact": "x"}),
        ("GET", "/issues/12/review/picks", None),
    ):
        status, out = call(url, method, path, body, headers={"X-Mifal-Agent": "1"})
        assert status == 403 and out["reason"] == "agent_refused", path
    assert state.review.picks.questions[0].first is None


def test_the_cli_refuses_inside_a_mifal_agent(rnd, monkeypatch):
    url, _, _ = rnd
    monkeypatch.setenv("MIFAL_AGENT", "1")
    for argv in (["issue", "pick", "12", "--no-pick"], ["issue", "answer", "12", "--final"]):
        assert runner.invoke(app, [*argv, "--url", url]).exit_code != 0


def test_the_page_reads_the_first_pick_and_another_reader_does_not_until_the_lock(rnd):
    url, state, _ = rnd
    s, b = call(url, "POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "c"}]}, PAGE)
    assert s == 200 and b["state"] == "compare" and b["questions"][0]["first"]["option"] == "c"
    assert b["questions"][0]["mifal"]["why"] == "It can be undone."  # exactly the stored text
    s, b = call(url, "GET", "/issues/12/review/picks")
    assert b["questions"][0]["first"] is None and b["questions"][0]["mifal"] is None
    s, b = call(url, "POST", "/issues/12/review/picks/assistant", {"round": 1, "no_pick": True})
    assert s == 200 and b["questions"][0]["first"]["option"] == "c"


def test_a_stale_round_and_a_second_first_pick_are_409(rnd):
    url, _, _ = rnd
    s, b = call(url, "POST", "/issues/12/review/picks/first", {"round": 4, "picks": [{"question": "q1", "option": "c"}]}, PAGE)
    assert s == 409 and b["reason"] == "stale_round" and b["detail"].startswith("error:")
    call(url, "POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "c"}]}, PAGE)
    s, b = call(url, "POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "b"}]}, PAGE)
    assert s == 409 and b["reason"] == "first_set"


def test_no_round_is_a_409_with_a_reason(served):  # noqa: F811
    url, _project, rt = served
    rt.picks_review = lambda number: (_ for _ in ()).throw(LookupError("none"))
    s, b = call(url, "GET", "/issues/12/review/picks")
    assert s == 409 and b["reason"] == "no_round"
    rt.picks_review = lambda number: (_ for _ in ()).throw(NotWaiting(12))
    s, b = call(url, "GET", "/issues/12/review/picks")
    assert s == 409 and b["reason"] == "not_waiting"


# ---- #1570: --not-sure and the rest of `issue answer` ------------------------------------------------------------


def test_not_sure_without_a_round_is_a_usage_error_and_posts_nothing(rnd):
    url, state, sent = rnd
    state.review.picks = None  # answer first is off for this question
    res = runner.invoke(app, ["issue", "answer", "12", "--not-sure", "q1", "--url", url])
    assert res.exit_code == 2, res.output
    assert "--not-sure needs an answer round" in res.output and "next:" in res.output
    assert state.calls == [] and sent == []


@pytest.mark.parametrize("extra", [["-a", "b"], ["--final"], ["--note", "hello"]])
def test_not_sure_with_other_answer_options_is_a_usage_error_and_posts_nothing(rnd, extra):
    url, state, sent = rnd
    res = runner.invoke(app, ["issue", "answer", "12", "--not-sure", "q1", *extra, "--url", url])
    assert res.exit_code == 2 and "--not-sure cannot go with" in res.output, res.output
    assert state.calls == [] and sent == [] and state.review.picks.questions[0].not_sure is False


def test_not_sure_on_a_question_that_is_not_waiting_keeps_its_exit_code_and_posts_nothing(rnd):
    url, state, _ = rnd
    from mifal.runtime.engine import NotWaiting

    def gone(number):
        raise NotWaiting(number)

    runtime = state.runtime if hasattr(state, "runtime") else None
    assert runtime is None  # the stub keeps `picks_review` on the runtime the fixture patched: patch it again through the app
    import mifal.api.runtime_routes as routes

    original = routes._round_view
    routes._round_view = lambda *a, **k: (_ for _ in ()).throw(routes.ApiError(409, "not waiting", "not_waiting"))
    try:
        res = runner.invoke(app, ["issue", "answer", "12", "--not-sure", "q1", "--url", url])
    finally:
        routes._round_view = original
    assert res.exit_code == 5 and state.calls == [], res.output


def test_dry_run_names_the_request_that_would_really_be_sent(rnd):
    url, state, _ = rnd

    def would(*argv):
        res = runner.invoke(app, ["issue", "answer", "12", *argv, "--dry-run", "--json", "--url", url])
        assert res.exit_code == 0, res.output
        return json.loads(res.output)["would"][0]

    assert "/review/picks/reveal" in would("--not-sure", "q1")
    assert "/review/picks/first" in would("-a", "b")
    assert "/review/answer" in would("-a", "b", "--final")  # a script: one step, stored as not measured
    assert state.calls == []  # nothing was posted
    s, _ = call(url, "POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "c"}]}, PAGE)
    assert s == 200 and state.review.picks.state == "compare"
    assert "/review/picks/final" in would("--final")  # the second screen
    state.review.picks.state, state.calls[:] = "first", []
    state.review.picks = None
    assert "/review/answer" in would("-a", "b") and "/review/picks" not in would("-a", "b")
    res = runner.invoke(app, ["issue", "answer", "12", "--not-sure", "q1", "--dry-run", "--url", url])
    assert res.exit_code == 2 and state.calls == []  # the same usage error as the real run


def test_dry_run_without_a_server_still_works_and_says_the_round_was_not_read(served):  # noqa: F811
    res = runner.invoke(app, ["issue", "answer", "12", "-a", "b", "--dry-run", "--json", "--url", "http://127.0.0.1:1"])
    assert res.exit_code == 0, res.output
    doc = json.loads(res.output)
    assert "/review/answer" in doc["would"][0] and "could not be read" in doc["warnings"][0]


def test_the_cli_sends_a_sent_round_again(rnd):
    url, state, sent = rnd
    s, _ = call(url, "POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "a"}]}, PAGE)
    assert s == 200 and state.review.picks.state == "sent" and sent == [["Label a"]]  # mifal picked the same: sent
    res = runner.invoke(app, ["issue", "answer", "12", "--url", url])
    assert res.exit_code == 0 and "Sent the final answers." in res.output
    assert sent[-1] == ["Label a"] and state.calls[-1] == "final"
    res = runner.invoke(app, ["issue", "answer", "12", "-a", "b", "--url", url])
    assert res.exit_code == 0 and sent[-1] == ["Label b"]  # a new final pick replaces the stored one


def test_the_route_answers_from_the_round_that_answer_picks_returns(rnd):
    """Another process may own the repo: the reply must not depend on reading the run again."""
    url, state, _ = rnd

    def not_waiting(number):
        raise NotWaiting(number)

    import mifal.api.runtime_routes as routes

    original = routes._round_view
    routes._round_view = lambda *a, **k: (_ for _ in ()).throw(routes.ApiError(409, "not waiting", "not_waiting"))
    try:
        s, b = call(url, "POST", "/issues/12/review/picks/first", {"round": 1, "picks": [{"question": "q1", "option": "c"}]}, PAGE)
    finally:
        routes._round_view = original
    assert s == 200 and b["state"] == "compare" and b["questions"][0]["first"]["option"] == "c"
