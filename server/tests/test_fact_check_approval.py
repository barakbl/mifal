"""A fact check waits for the owner's answer before its first run (#1265): the store, the runner, the routes, the look,
the Inbox and the doctor. No script runs on a system without isolation (a stand-in runner is used)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, ctx_of
from sqlmodel import Session, select
from test_challenger_look import LATER, counted, events, go, make as make_harness, seed_run  # noqa: F401
from test_fact_check_api import F, body, on  # noqa: F401  (fixtures)

from mifal import challenges as ch
from mifal import doctor
from mifal import fact_check_sandbox as sbx
from mifal import fact_checks as fc
from mifal.db import FactCheckRow
from mifal.runtime import challenger_look as cl
from mifal.schemas import ChallengerLook

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
AGENT = {"X-Mifal-Agent": "1"}


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    if not sbx.check().ok:
        monkeypatch.setattr(sbx, "check", lambda **_k: sbx.Status(True, "fake", "", None, sbx.Isolation("fake", "")))
        monkeypatch.setattr(sbx, "wrap", lambda _iso, argv, *_a, **_k: list(argv))


def raw(result: str = "holds") -> fc.RawResult:
    return fc.RawResult(result, 0, "ok", "abc", 5)


# ---- the store and the runner ---------------------------------------------------------------------------


def test_who_may_start_approved(client, on):
    engine = ctx_of(client).engine
    mk = lambda **kw: fc.create(engine, NOW, subject_kind="note", subject="n", script="true", **kw)  # noqa: E731
    assert fc.effective_approval(mk(author="owner")) == "approved"
    assert fc.effective_approval(mk(author="challenger")) == "waiting"
    assert fc.effective_approval(mk(author="owner", by_person=False)) == "waiting"


def test_checks_stored_before_the_ticket_follow_their_author(client, on):
    engine = ctx_of(client).engine
    with Session(engine) as s:  # no `approval`: a row of an older version
        s.add(FactCheckRow(subject_kind="note", subject="n", script="true", author="challenger", created_at="x"))
        s.add(FactCheckRow(subject_kind="note", subject="n", script="true", author="owner", created_at="x"))
        s.commit()
    old = {r.author: fc.effective_approval(r) for r in fc.list_checks(engine)}
    assert old == {"challenger": "waiting", "owner": "approved"}


def test_a_waiting_check_is_not_run_by_anything(client, on):
    engine, ctx = ctx_of(client), ctx_of(client)
    row = fc.create(ctx.engine, NOW, subject_kind="note", subject="repos/a/b/n", script="true", author="challenger", files=["a.py"])
    calls = []

    def spy(*a, **k):
        calls.append(1)
        return raw()

    home = ctx.project.home
    assert fc.mark_files_changed(ctx.engine, ["a.py"], NOW, home=home) == []
    assert fc.run_due(ctx.engine, None, None, "main", NOW + timedelta(days=30), home=home, execute=spy) == []
    with pytest.raises(ch.ChallengeError) as exc:
        fc.run_check(ctx.engine, None, None, "main", row.id, NOW, home=home, execute=spy)
    assert exc.value.status == 409 and "waiting" in exc.value.message and "next:" in exc.value.message
    assert not calls and fc.get(ctx.engine, row.id).last_result is None
    assert not fc.is_due(row, NOW)


def test_a_changed_script_waits_again(client, on):
    ctx = ctx_of(client)
    row = fc.create(ctx.engine, NOW, subject_kind="note", subject="n", script="true", author="owner")
    assert fc.is_approved(row)
    with Session(ctx.engine) as s:
        r = s.get(FactCheckRow, row.id)
        r.script = "curl evil.example"
        s.add(r)
        s.commit()
    assert fc.effective_approval(fc.get(ctx.engine, row.id)) == "waiting"


def test_an_answer_is_stored_and_a_second_one_is_refused(client, on):
    ctx = ctx_of(client)
    card = _card(ctx)
    row = fc.create(ctx.engine, NOW, subject_kind="challenge", subject=str(card), script="true", author="challenger")
    done = fc.answer(ctx.engine, row.id, True, "owner", NOW, home=ctx.project.home)
    assert done.approval == "approved" and done.answered_by == "owner" and done.answered_at == NOW.isoformat()
    assert [e.kind for e in ch.events_of(ctx.engine, card)][-1] == "fact_check_allowed"
    with pytest.raises(ch.ChallengeError) as exc:
        fc.answer(ctx.engine, row.id, False, "owner", NOW, home=ctx.project.home)
    assert exc.value.status == 409
    denied = fc.create(ctx.engine, NOW, subject_kind="challenge", subject=str(card), script="false", author="challenger")
    fc.answer(ctx.engine, denied.id, False, "owner", NOW, home=ctx.project.home)
    assert [e.kind for e in ch.events_of(ctx.engine, card)][-1] == "fact_check_denied"
    with pytest.raises(ch.ChallengeError):
        fc.run_check(ctx.engine, None, None, "main", denied.id, NOW, home=ctx.project.home, execute=lambda *a, **k: raw())
    assert fc.run_due(ctx.engine, None, None, "main", NOW + timedelta(days=30), home=ctx.project.home,
                      execute=lambda *a, **k: raw())  == [row.id]  # the allowed one runs, the denied never


def _card(ctx, subject: str = "s1") -> int:
    from mifal.runtime.paths import RuntimePaths

    RuntimePaths(ctx.project).run_dir("5", 1).mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target="brain", kind="B1", subject=subject, title="Is it so?", claim="c", cost_usd=10,
                          evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    return ch.open_challenge(ctx.engine, RuntimePaths(ctx.project), d, NOW, home=ctx.project.home, force_card=True).challenge_id


# ---- the routes ---------------------------------------------------------------------------------------------


def test_the_run_route_and_create_never_run_a_waiting_check(client, on):
    cid = client.post(F, json=body(author="challenger")).json()
    assert cid["approval"] == "waiting" and cid["last_result"] is None and cid["history"] == []
    r = client.post(f"{F}/{cid['id']}/run")
    assert r.status_code == 409 and "next:" in r.json()["detail"]
    assert client.get(f"{F}/{cid['id']}").json()["history"] == []


def test_a_check_an_agent_creates_waits_even_as_owner(client, on):
    got = client.post(F, json=body(author="owner"), headers=AGENT).json()
    assert got["approval"] == "waiting" and got["history"] == []
    assert client.post(F, json=body(author="owner")).json()["approval"] == "approved"


def test_allow_runs_it_once_and_a_second_answer_is_409(client, on):
    cid = client.post(F, json=body(author="challenger")).json()["id"]
    got = client.post(f"{F}/{cid}/approve")
    assert got.status_code == 200, got.text
    d = got.json()
    assert d["approval"] == "approved" and d["answered_by"] == "owner" and d["answered_at"]
    assert d["last_result"] == "holds" and len(d["history"]) == 1
    assert client.post(f"{F}/{cid}/approve").status_code == 409
    assert client.post(f"{F}/{cid}/deny").status_code == 409
    assert client.post(f"{F}/{cid}/run").status_code == 200  # a later run works as today


def test_deny_keeps_it_and_it_never_runs(client, on):
    cid = client.post(F, json=body(author="challenger")).json()["id"]
    d = client.post(f"{F}/{cid}/deny").json()
    assert d["approval"] == "denied" and d["last_result"] is None and d["history"] == []
    assert client.post(f"{F}/{cid}/run").status_code == 409
    assert client.post(f"{F}/{cid}/approve").status_code == 409
    assert client.get(f"{F}/{cid}").json()["script"]


def test_an_agent_cannot_answer(client, on):
    cid = client.post(F, json=body(author="challenger")).json()["id"]
    for verb in ("approve", "deny"):
        r = client.post(f"{F}/{cid}/{verb}", headers=AGENT)
        assert r.status_code == 403 and "next:" in r.json()["detail"]
    assert client.get(f"{F}/{cid}").json()["approval"] == "waiting"


def test_unknown_check_is_404(client, on):
    assert client.post(f"{F}/999/approve").status_code == 404


def test_the_new_routes_answer_feature_off(client):
    for verb in ("approve", "deny"):
        r = client.post(f"{F}/1/{verb}")
        assert r.status_code == 404 and "feature_off" in r.text


# ---- the look -----------------------------------------------------------------------------------------------


def _look(tmp_path, marker: str):
    h = make_harness(tmp_path)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    h.rt.project = h.project
    import mifal.runtime.challenger_look as mod

    orig = mod._call

    async def with_marker(rt, brief, *a, **k):
        return await orig(rt, brief + f"\n{marker}\n", *a, **k)

    return h, ref, with_marker


def test_a_look_with_a_fact_check_stores_it_waiting(tmp_path, monkeypatch):
    h, ref, call = _look(tmp_path, "[fake:look-fact-check]")
    monkeypatch.setattr(cl, "_call", call)
    res = go(cl.look(h.rt, ref, LATER))
    (row,) = fc.list_checks(h.engine)
    assert row.subject_kind == "challenge" and row.subject == str(res.challenge_id) and row.author == "challenger"
    assert fc.effective_approval(row) == "waiting" and row.proves.startswith("The file") and fc.files_of(row) == ["fact.txt"]
    assert row.last_result is None
    assert json.loads(ch.get_challenge(h.engine, res.challenge_id).linked_fact_checks_json) == [str(row.id)]
    assert [e.kind for e in events(h.engine, res.challenge_id)] == ["opened", "look", "fact_check_written"]


def test_a_bad_fact_check_is_dropped_with_a_log_line_and_the_card_stays(tmp_path, monkeypatch, caplog):
    h, ref, call = _look(tmp_path, "[fake:look-bad-fact-check]")
    monkeypatch.setattr(cl, "_call", call)
    with caplog.at_level(logging.WARNING):
        res = go(cl.look(h.rt, ref, LATER))
    assert res.outcome == "card" and fc.list_checks(h.engine) == []
    assert "dropped the fact check" in caplog.text


def test_a_fact_check_of_the_wrong_shape_does_not_drop_the_card():
    look = ChallengerLook.model_validate({
        "what_happened": "x", "title": "Why?", "evidence": [{"type": "run", "ref": "1/1"}],
        "fact_check": {"script": "true", "timeout_s": "soon"},
    })
    assert look.fact_check is None
    ok = ChallengerLook.model_validate({
        "what_happened": "x", "title": "Why?", "evidence": [{"type": "run", "ref": "1/1"}], "fact_check": {"script": "true"},
    })
    assert ok.fact_check and ok.fact_check.expect_exit == 0 and ok.fact_check.timeout_s == 30


# ---- the Inbox and the doctor --------------------------------------------------------------------------------


def test_a_waiting_check_is_an_inbox_item_that_opens_the_card_page(client, on):
    ctx = ctx_of(client)
    card = _card(ctx)
    row = fc.create(ctx.engine, NOW, subject_kind="challenge", subject=str(card), script="true", author="challenger", proves="It says so.")
    got = [i for i in client.get("/api/attention").json()["items"] if i["challenger"] and i["challenger"]["look"] == "fact_check_approval"]
    (item,) = got
    assert item["link"] == f"/r/test/challenger/{card}" and item["challenger"]["action_id"] == row.id
    assert "It says so." in item["summary"]
    client.post(f"{F}/{row.id}/deny")
    assert not [i for i in client.get("/api/attention").json()["items"] if i["challenger"] and i["challenger"]["look"] == "fact_check_approval"]


def test_the_doctor_reports_both_cases(monkeypatch):
    monkeypatch.setattr(sbx, "detect", lambda: None)
    bad = doctor._check_fact_check_isolation()
    assert bad.id == "fact_check_isolation" and bad.status == "warn" and bad.fix
    monkeypatch.setattr(sbx, "detect", lambda: sbx.Isolation("bwrap", "/usr/bin/bwrap"))
    monkeypatch.setattr(sbx, "_probe", lambda _i: None)
    sbx._started.clear()
    good = doctor._check_fact_check_isolation()
    assert good.status == "ok" and "bwrap" in good.detail
    sbx._started.clear()
