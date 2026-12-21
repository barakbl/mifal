"""#1264: a look asks the owner for a web page or more budget; the owner answers; one second look runs on the same card.
Fake agents, a fake transport and a fake resolver: no real web call, no paid model run, no sleep."""

from __future__ import annotations

import logging
from datetime import timedelta

import httpx
import pytest
from api_helpers import ctx_of
from sqlmodel import Session, select
from test_challenger_look import C, LATER, NOW, api, counted, events, go, make, seed_run, spend  # noqa: F401 - `api` is a fixture

from mifal import challenge_budget as cb
from mifal import challenges as ch
from mifal import features
from mifal.db import ChallengeRequestRow, ChallengeRow
from mifal.home import load_global_settings
from mifal.runtime import challenger_fetch as cf
from mifal.runtime import challenger_look as cl
from mifal.runtime import challenger_requests as cr
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import LookRequest

URL = "https://docs.example.org/guide/pagination"
PAGE = "<html><head><title>x</title><script>var a=1</script></head><body><h1>Guide</h1><p>Use cursors.</p></body></html>"
ASK = [
    {"kind": "web_page", "url": URL, "why": "the run cites this guide"},
    {"kind": "budget", "amount_usd": 3, "why": "the run is long"},
]


class Asking:
    """The fake agent, with `requests` added to every answer: so the second look asks again too."""

    def __init__(self, inner, requests) -> None:
        self.inner, self.requests, self.calls = inner, requests, []

    async def run(self, req, on_trace):
        self.calls.append(req)
        res = await self.inner.run(req, on_trace)
        if res.structured is not None:
            res.structured = {**res.structured, "requests": self.requests}
        return res


def asking(h, requests=ASK) -> Asking:
    spy = Asking(h.agents, requests)
    h.ports.agents = spy
    return spy


def web(monkeypatch, pages: dict[str, httpx.Response | Exception] | None = None, addresses: dict[str, list[str]] | None = None):
    """Serve pages by host header + path; resolve host names from `addresses` (default: a public address)."""
    seen: list[httpx.Request] = []
    table = {"docs.example.org/guide/pagination": httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, content=PAGE.encode())}
    table.update(pages or {})

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        got = table[request.headers["host"] + request.url.path]
        if isinstance(got, Exception):
            raise got
        return got

    async def resolver(host: str) -> list[str]:
        return (addresses or {}).get(host, ["93.184.216.34"])

    monkeypatch.setattr(cf, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(cf, "resolve", resolver)
    return seen


def first_look(h, requests=ASK):
    spy = asking(h, requests)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    res = go(cl.look(h.rt, ref, LATER))
    return spy, ref, res


def states(h, cid):
    return [(r.kind, r.state) for r in cr.requests_of(h.engine, cid)]


def answer(h, cid, rid, allow, who="owner", at=LATER):
    return go(cr.answer(h.rt, cid, rid, allow, who, at))


# ---- the look makes its card and keeps its requests -----------------------------------------------


def test_a_look_with_two_requests_makes_its_card_stores_both_open_and_does_not_wait(tmp_path):
    h = make(tmp_path)
    spy, _ref, res = first_look(h)
    assert res.outcome == "card" and res.requests == 2 and len(spy.calls) == 1
    got = cr.requests_of(h.engine, res.challenge_id)
    assert [(r.kind, r.state, r.url, r.amount_usd, r.answered_by) for r in got] == [
        ("web_page", "open", URL, None, None), ("budget", "open", "", 3.0, None)]
    kinds = [e.kind for e in events(h.engine, res.challenge_id)]
    assert kinds == ["opened", "look", "request_open", "request_open"]
    assert len(spend(h.engine)) == 1


def test_bad_requests_are_dropped_with_a_log_line_and_the_card_is_kept(tmp_path, caplog):
    h = make(tmp_path)
    bad = [
        {"kind": "web_page", "url": "http://docs.example.org/x", "why": "w"},
        {"kind": "web_page", "url": "https://127.0.0.1/x", "why": "w"},
        {"kind": "web_page", "url": "https://user:pw@docs.example.org/x", "why": "w"},
        {"kind": "web_page", "url": URL},
        {"kind": "budget", "amount_usd": 5.01, "why": "too much"},
        {"kind": "budget", "amount_usd": 0, "why": "nothing"},
        {"kind": "budget", "amount_usd": "lots", "why": "text"},
        {"kind": "email", "why": "w"},
        "a string",
        {"kind": "budget", "amount_usd": 5, "why": "ok"},
        {"kind": "budget", "amount_usd": 2, "why": "a second budget"},
    ]
    with caplog.at_level(logging.WARNING, logger="mifal.challenger"):
        _spy, _ref, res = first_look(h, bad)
    assert res.outcome == "card" and states(h, res.challenge_id) == [("budget", "open")]
    assert caplog.text.count("dropped") == len(bad) - 1


def test_at_most_three_requests_are_kept():
    many = [{"kind": "web_page", "url": f"https://a.example.org/{i}", "why": "w"} for i in range(5)]
    assert len(cr.parse_requests(many)) == 3


def test_requests_of_a_notes_look_are_not_stored(tmp_path):
    h = make(tmp_path)
    asking(h)
    res = go(cl.look_notes(h.rt, ["n1"], [], LATER))
    assert res.requests == 0 and res.challenge_id is not None and cr.requests_of(h.engine, res.challenge_id) == []


# ---- the second look -------------------------------------------------------------------------------


def test_allowing_both_runs_exactly_one_second_look_with_the_page_and_the_budget(tmp_path, monkeypatch):
    h = make(tmp_path)
    seen = web(monkeypatch)
    spy, ref, first = first_look(h)
    cid = first.challenge_id
    one = answer(h, cid, 1, True, who="barak")
    assert one.second_look is None and one.open_requests == 1 and len(spy.calls) == 1
    two = answer(h, cid, 2, True, who="barak", at=LATER + timedelta(minutes=1))
    assert two.open_requests == 0 and two.second_look.outcome == "joined" and two.second_look.challenge_id == cid
    assert len(spy.calls) == 2
    req = spy.calls[1]
    assert req.max_budget_usd == 3.0 and "<untrusted>" in req.prompt and "Use cursors." in req.prompt
    assert "var a=1" not in req.prompt and "<h1>" not in req.prompt and URL in req.prompt
    assert "second look" in req.prompt
    # the download was one GET of the allowed URL, no cookies, no login
    (got,) = seen
    assert got.method == "GET" and got.headers["host"] == "docs.example.org" and "cookie" not in got.headers
    assert "authorization" not in got.headers
    # the same card was updated; the ledger has a second row
    assert [e.kind for e in events(h.engine, cid)].count("look") == 2
    assert states(h, cid) == [("web_page", "allowed"), ("budget", "allowed")]
    assert len(spend(h.engine)) == 2 and [r.challenge_id for r in spend(h.engine)] == [None, cid]
    # the second look's own requests were ignored; and a retry never runs a third look
    assert [r.kind for r in cr.requests_of(h.engine, cid)] == ["web_page", "budget"]
    with pytest.raises(ch.ChallengeError):
        answer(h, cid, 2, True)
    assert len(spy.calls) == 2


def test_denying_both_runs_no_agent(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch)
    spy, _ref, first = first_look(h)
    cid = first.challenge_id
    answer(h, cid, 1, False)
    last = answer(h, cid, 2, False)
    assert last.second_look is None and len(spy.calls) == 1 and len(spend(h.engine)) == 1
    assert states(h, cid) == [("web_page", "denied"), ("budget", "denied")]
    kinds = [e.kind for e in events(h.engine, cid)]
    assert kinds.count("request_denied") == 2 and kinds.count("look") == 1


def test_one_allowed_and_one_denied_runs_the_second_look(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch)
    spy, _ref, first = first_look(h)
    answer(h, first.challenge_id, 1, False)
    last = answer(h, first.challenge_id, 2, True)
    assert last.second_look is not None and len(spy.calls) == 2
    assert spy.calls[1].max_budget_usd == 3.0 and "## Web page" not in spy.calls[1].prompt


def test_without_a_budget_request_the_look_maximum_holds(tmp_path, monkeypatch):
    h = make(tmp_path, look_max=1.0)
    web(monkeypatch)
    spy, _ref, first = first_look(h, [ASK[0]])
    answer(h, first.challenge_id, 1, True)
    assert spy.calls[1].max_budget_usd == 1.0


def test_the_answer_is_recorded_once_with_who_and_when(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch)
    _spy, _ref, first = first_look(h)
    answer(h, first.challenge_id, 1, False, who="barak@example.test")
    row = cr.requests_of(h.engine, first.challenge_id)[0]
    assert (row.state, row.answered_by, row.answered_at) == ("denied", "barak@example.test", LATER.isoformat())
    with pytest.raises(ch.ChallengeError) as exc:
        answer(h, first.challenge_id, 1, True)
    assert exc.value.status == 409
    with pytest.raises(ch.ChallengeError) as exc:
        answer(h, first.challenge_id, 99, True)
    assert exc.value.status == 404


def test_a_failed_download_fails_the_request_and_the_look_runs_without_the_page_when_another_was_allowed(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch, {"docs.example.org/guide/pagination": httpx.Response(200, headers={"content-type": "image/png"}, content=b"x")})
    spy, _ref, first = first_look(h)
    cid = first.challenge_id
    answer(h, cid, 1, True)
    last = answer(h, cid, 2, True)
    assert last.second_look is not None and len(spy.calls) == 2
    assert "## Web page" not in spy.calls[1].prompt
    page = cr.requests_of(h.engine, cid)[0]
    assert page.state == "failed" and "picture" in page.reason or "not text" in page.reason
    assert page.reason.startswith("error: ") and "next: " in page.reason
    assert "request_failed" in [e.kind for e in events(h.engine, cid)]


def test_when_only_the_page_was_allowed_and_it_fails_no_look_runs(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch, {"docs.example.org/guide/pagination": httpx.Response(404)})
    spy, _ref, first = first_look(h)
    cid = first.challenge_id
    answer(h, cid, 2, False)
    last = answer(h, cid, 1, True)
    assert last.second_look.outcome == "failed" and len(spy.calls) == 1 and len(spend(h.engine)) == 1
    assert cr.requests_of(h.engine, cid)[0].state == "failed"


def test_at_the_weekly_cap_the_second_look_is_refused_and_the_card_says_so(tmp_path, monkeypatch):
    h = make(tmp_path, cap=1.0, look_max=0.5)
    web(monkeypatch)
    spy, _ref, first = first_look(h, [{"kind": "budget", "amount_usd": 5, "why": "w"}])
    cid = first.challenge_id
    with pytest.raises(cb.BudgetRefused):
        answer(h, cid, 1, True)
    assert len(spy.calls) == 1
    refused = [e for e in events(h.engine, cid) if e.kind == "look_refused"]
    assert len(refused) == 1 and refused[0].why.startswith("error: ")
    assert states(h, cid) == [("budget", "allowed")]


def test_a_refused_second_look_can_be_run_again_once_the_cap_allows_it(tmp_path, monkeypatch):
    from mifal.home import save_global_settings

    h = make(tmp_path, cap=1.0, look_max=0.5)
    web(monkeypatch)
    spy, _ref, first = first_look(h, [{"kind": "budget", "amount_usd": 2, "why": "w"}])
    cid = first.challenge_id
    assert not cr.second_pending(h.engine, cid)
    with pytest.raises(cb.BudgetRefused):
        answer(h, cid, 1, True)
    assert cr.second_pending(h.engine, cid) and states(h, cid) == [("budget", "allowed")]
    settings = load_global_settings(h.project.home)
    settings.challenger.weekly_cap_usd = 25.0
    save_global_settings(h.project.home, settings)
    out = go(cr.retry_second(h.rt, cid, "owner", LATER))
    assert out.outcome == "joined" and len(spy.calls) == 2 and not cr.second_pending(h.engine, cid)
    with pytest.raises(ch.ChallengeError) as again:
        go(cr.retry_second(h.rt, cid, "owner", LATER))
    assert again.value.status == 409 and len(spy.calls) == 2


def test_retrying_is_refused_while_a_request_is_open_or_nothing_was_allowed(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch)
    _spy, _ref, first = first_look(h)
    cid = first.challenge_id
    with pytest.raises(ch.ChallengeError) as open_:
        go(cr.retry_second(h.rt, cid, "owner", LATER))
    assert open_.value.status == 409
    answer(h, cid, 1, False)
    answer(h, cid, 2, False)
    with pytest.raises(ch.ChallengeError) as none:
        go(cr.retry_second(h.rt, cid, "owner", LATER))
    assert none.value.status == 409


def test_a_closed_card_keeps_the_look_and_opens_nothing_new(tmp_path, monkeypatch):
    h = make(tmp_path)
    web(monkeypatch)
    _spy, _ref, first = first_look(h, [ASK[0]])
    cid = first.challenge_id
    ch.dismiss(h.engine, cid, LATER, "owner", "not now")
    last = answer(h, cid, 1, True)
    assert last.second_look.challenge_id == cid
    assert len(ch.list_challenges(h.engine)) == 1
    assert ch.get_challenge(h.engine, cid).state == "closed"


def test_the_toggle_off_runs_nothing(tmp_path):
    h = make(tmp_path)
    _spy, _ref, first = first_look(h)
    features.set_feature(h.project.home, ch.TOGGLE, "off")
    with pytest.raises(ch.ChallengerOff):
        answer(h, first.challenge_id, 1, True)
    assert states(h, first.challenge_id)[0] == ("web_page", "open")


# ---- the routes ------------------------------------------------------------------------------------


def test_the_routes_answer_once_and_show_the_whole_url(api, monkeypatch):
    client, c = api
    web(monkeypatch)
    features.set_feature(c.project.home, ch.TOGGLE, "on")
    spy = Asking(c.runtime.ports.agents, ASK)
    c.runtime.ports.agents = spy
    ref = seed_run(RuntimePaths(c.project), c.engine, "7", 2.0)
    cid = client.post(f"{C}/look", json={"run": ref}).json()["challenge_id"]
    detail = client.get(f"{C}/{cid}").json()
    assert [(r["kind"], r["state"], r["url"]) for r in detail["requests"]] == [("web_page", "open", URL), ("budget", "open", "")]
    first = client.post(f"{C}/{cid}/requests/1/answer", json={"answer": "deny"})
    assert first.status_code == 200 and first.json()["request"]["state"] == "denied" and first.json()["open_requests"] == 1
    again = client.post(f"{C}/{cid}/requests/1/answer", json={"answer": "allow"})
    assert again.status_code == 409 and again.json()["detail"].startswith("error: ")
    last = client.post(f"{C}/{cid}/requests/2/answer", json={"answer": "allow"}).json()
    assert last["second_look"]["outcome"] == "joined" and last["open_requests"] == 0
    assert client.post(f"{C}/{cid}/requests/9/answer", json={"answer": "allow"}).status_code == 404
    assert client.post(f"{C}/{cid}/requests/1/answer", json={"answer": "maybe"}).status_code == 422


def test_a_call_marked_as_a_mifal_agent_is_refused_by_the_routes(api):
    client, c = api
    features.set_feature(c.project.home, ch.TOGGLE, "on")
    spy = Asking(c.runtime.ports.agents, ASK)
    c.runtime.ports.agents = spy
    agent = {"X-Mifal-Agent": "1"}
    for path, body in ((f"{C}/1/requests/1/answer", {"answer": "allow"}), (f"{C}/1/second-look", None)):
        r = client.post(path, json=body, headers=agent) if body else client.post(path, headers=agent)
        assert r.status_code == 403 and r.json()["reason"] == "agent_refused" and "next:" in r.json()["detail"]
    assert spy.calls == []


def test_the_routes_are_404_feature_off_and_nothing_runs(api):
    client, c = api
    spy = Asking(c.runtime.ports.agents, ASK)
    c.runtime.ports.agents = spy
    r = client.post(f"{C}/1/requests/1/answer", json={"answer": "allow"})
    assert r.status_code == 404 and r.json()["reason"] == "feature_off" and "next:" in r.json()["detail"]
    assert spy.calls == []
    with Session(c.engine) as s:
        assert s.exec(select(ChallengeRequestRow)).all() == []


def test_the_cap_answers_429_with_todays_message(api, monkeypatch):
    client, c = api
    web(monkeypatch)
    features.set_feature(c.project.home, ch.TOGGLE, "on")
    c.runtime.ports.agents = Asking(c.runtime.ports.agents, [{"kind": "budget", "amount_usd": 5, "why": "w"}])
    ref = seed_run(RuntimePaths(c.project), c.engine, "7", 2.0)
    cid = client.post(f"{C}/look", json={"run": ref}).json()["challenge_id"]
    settings = load_global_settings(c.project.home)
    settings.challenger.weekly_cap_usd = 2.0
    from mifal.home import save_global_settings

    save_global_settings(c.project.home, settings)
    r = client.post(f"{C}/{cid}/requests/1/answer", json={"answer": "allow"})
    assert r.status_code == 429 and r.json()["detail"].startswith("error: ")
    assert any(e["kind"] == "look_refused" for e in client.get(f"{C}/{cid}").json()["events"])


def test_the_inbox_has_one_item_per_card_with_open_requests(api):
    from mifal import attention

    client, c = api
    features.set_feature(c.project.home, ch.TOGGLE, "on")
    c.runtime.ports.agents = Asking(c.runtime.ports.agents, ASK)
    ref = seed_run(RuntimePaths(c.project), c.engine, "7", 2.0)
    cid = client.post(f"{C}/look", json={"run": ref}).json()["challenge_id"]
    items = [i for i in attention._challenge_items(c, "repo") if i.challenger.look == "requests"]  # noqa: SLF001
    assert len(items) == 1
    item = items[0]
    assert item.challenger.challenge_id == cid and item.challenger.request_count == 2
    assert item.link.endswith(f"/challenger/{cid}")
    client.post(f"{C}/{cid}/requests/1/answer", json={"answer": "deny"})
    client.post(f"{C}/{cid}/requests/2/answer", json={"answer": "deny"})
    assert [i for i in attention._challenge_items(c, "repo") if i.challenger.look == "requests"] == []  # noqa: SLF001


# ---- the table: upgrade, downgrade, upgrade ---------------------------------------------------------


def test_the_requests_table_round_trips_and_an_older_database_gets_it(tmp_path):
    """The repo has no migration tool: `create_tables` adds a missing table and touches nothing else. The downgrade is
    dropping that one table (the other tables and their rows stay)."""
    from sqlalchemy import inspect, text

    from mifal.db import create_tables, make_engine

    engine = make_engine(tmp_path / "old.db")
    create_tables(engine)
    with Session(engine) as s:
        s.add(ChallengeRow(target="run", kind="R1", subject="7/1", title="Why?", state="new"))
        s.commit()
    with engine.begin() as conn:  # a database from before #1264
        conn.execute(text("DROP TABLE challenge_requests"))
    assert "challenge_requests" not in inspect(engine).get_table_names()
    create_tables(engine)  # upgrade
    assert "challenge_requests" in inspect(engine).get_table_names()
    cr.store(engine, 1, [LookRequest(kind="budget", amount_usd=2, why="w")], NOW)
    with engine.begin() as conn:  # downgrade
        conn.execute(text("DROP TABLE challenge_requests"))
    assert "challenges" in inspect(engine).get_table_names()
    assert ch.get_challenge(engine, 1).title == "Why?"
    create_tables(engine)  # upgrade again
    assert cr.requests_of(engine, 1) == []
