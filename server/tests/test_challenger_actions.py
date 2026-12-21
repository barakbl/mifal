"""The Challenger's own actions (#1217): retire / filler / rewrite with Undo, the evidence gate, the weekly limit, the
Inbox notice and the toggle. Every test builds its own vault and database; `now` is passed in (a fake clock); no sleeps."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, ctx_of
from brain_impact_helpers import OTHER, WARNS, make_vault
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_brain_map import _seed

from mifal import brain, brain_index, brain_recheck
from mifal import challenger_actions as ca
from mifal import challenges as ch
from mifal import features
from mifal.attention import _challenger_action_items
from mifal.config import Project
from mifal.db import BrainFillerOff, BrainFillerOverride, BrainRecheck, ChallengeEventRow, ChallengeRow, FactCheckRunRow, FactCheckRow, create_tables, make_engine
from mifal.home import Home, home_dir
from mifal.runtime import brain_impact, daily_facts
from mifal.runtime.paths import RuntimePaths

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # a Monday
REPO = "acme/app"


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def home() -> Home:
    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    return h


@pytest.fixture
def vault(tmp_path):
    return make_vault(tmp_path / "brain", updated="2026-12-20")  # younger than 30 days: not off by itself


@pytest.fixture
def paths(project: Project) -> RuntimePaths:
    return RuntimePaths(project)


def flip(engine, note: str, kind: str = "note", results: tuple[str, ...] = ("holds", "flipped")) -> int:
    """A fact check with a history: by default it held, then flipped (a real flip)."""
    with Session(engine) as s:
        fc = FactCheckRow(subject_kind=kind, subject=note, script="false", last_result=results[-1])
        s.add(fc)
        s.commit()
        s.refresh(fc)
        for i, res in enumerate(results):
            s.add(FactCheckRunRow(fact_check_id=fc.id, at=f"2026-12-{10 + i:02d}T00:00:00+00:00", result=res))
        s.commit()
        return fc.id


def do(engine, paths, vault, home, action, note=WARNS, now=NOW, **kw):
    return ca.take(engine, paths, vault, REPO, home, action, note, "the claim flipped", now, **kw)


def events(engine, kind=ca.KIND):
    with Session(engine) as s:
        return list(s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == kind)).all())


def test_retire_and_undo_round_trip(engine, paths, vault, home):
    flip(engine, WARNS)
    out = do(engine, paths, vault, home, "retire_note")
    assert out["taken"] is True
    retired = f"repos/{REPO}/retired/warns.md"
    assert not (vault.path / f"{WARNS}.md").exists() and (vault.path / retired).is_file()
    meta, _ = brain.split_frontmatter((vault.path / retired).read_text())
    assert meta["retired_by"] == "challenger" and meta["retired_reason"] == "Challenger: the claim flipped"
    assert vault.pending_count(REPO) == 0  # it went through approve: nothing waits
    ca.undo(engine, vault, out["event"], NOW, "owner", home)
    assert (vault.path / f"{WARNS}.md").is_file() and not (vault.path / retired).exists()
    assert [e.kind for e in events(engine, ca.UNDONE)] == [ca.UNDONE]
    with pytest.raises(ch.ChallengeError) as exc:
        ca.undo(engine, vault, out["event"], NOW, "owner", home)
    assert exc.value.status == 409


def test_undo_is_refused_after_the_note_was_edited(engine, paths, vault, home):
    flip(engine, WARNS)
    out = do(engine, paths, vault, home, "retire_note")
    retired = f"repos/{REPO}/retired/warns.md"
    vault.write_main(retired, (vault.path / retired).read_text() + "\nedited by the owner\n", "owner edit")
    with pytest.raises(ch.ChallengeError) as exc:
        ca.undo(engine, vault, out["event"], NOW, "owner", home)
    assert exc.value.status == 409 and "edited" in exc.value.message and "next:" in exc.value.message
    assert (vault.path / retired).is_file() and events(engine, ca.UNDONE) == []


def test_evidence_level_one_takes_no_action(engine, paths, vault, home):
    for action in ca.ACTIONS:
        with pytest.raises(ch.ChallengeError) as exc:
            do(engine, paths, vault, home, action)
        assert exc.value.status == 422 and "level" in exc.value.message
    assert (vault.path / f"{WARNS}.md").is_file() and events(engine) == []


def _card(engine, paths, subject, evidence_level=2, ref=WARNS):
    d = ch.ChallengeDraft(target="brain", kind="B1", subject=subject, title="Why?", evidence_level=evidence_level,
                          cost_usd=10, evidence=[{"type": "note", "ref": ref, "fact": "x"}])
    res = ch.open_challenge(engine, paths, d, NOW, home=paths.project.home, note_exists=lambda _n: True, force_card=True)
    assert res.challenge_id, res.reason
    return res.challenge_id


def test_a_check_that_never_held_is_no_flip(engine, paths, vault, home):
    flip(engine, WARNS, results=("flipped",))
    flip(engine, WARNS, results=("error", "flipped"))
    assert ca.level(engine, WARNS) == 1
    with pytest.raises(ch.ChallengeError) as exc:
        do(engine, paths, vault, home, "retire_note")
    assert exc.value.status == 422 and events(engine) == [] and (vault.path / f"{WARNS}.md").is_file()


def test_a_flip_needs_the_newest_run_to_be_flipped(engine):
    flip(engine, WARNS, results=("holds", "flipped", "holds"))
    assert ca.level(engine, WARNS) == 1
    flip(engine, WARNS, results=("holds", "error", "flipped"))
    assert ca.level(engine, WARNS) == 2


def test_a_card_of_level_two_alone_is_not_evidence(engine, paths, vault, home):
    cid = _card(engine, paths, WARNS, evidence_level=2)  # e.g. a paid look: level 2, no fact check
    assert ca.level(engine, WARNS, cid) == 1
    with pytest.raises(ch.ChallengeError) as exc:
        do(engine, paths, vault, home, "queue_rewrite", challenge_id=cid)
    assert exc.value.status == 422 and events(engine) == []


def test_a_finished_experiment_of_a_card_that_names_the_note_is_level_two(engine, paths, vault, home):
    from mifal.db import ChallengeEffectRow
    cid = _card(engine, paths, WARNS)
    other = _card(engine, paths, "run:5/1", ref="run:5/1")
    with Session(engine) as s:
        s.add(ChallengeEffectRow(challenge_id=cid, status="worked"))
        s.add(ChallengeEffectRow(challenge_id=other, status="worked"))
        s.commit()
    assert ca.level(engine, WARNS, cid) == 2
    assert ca.level(engine, WARNS, other) == 1  # an experiment of a card about another note is no door


def test_a_pending_experiment_is_not_evidence(engine, paths, vault, home):
    from mifal.db import ChallengeEffectRow
    cid = _card(engine, paths, WARNS)
    with Session(engine) as s:
        s.add(ChallengeEffectRow(challenge_id=cid, status="pending"))
        s.commit()
    assert ca.level(engine, WARNS, cid) == 1


def test_a_card_about_another_note_is_no_door(engine, paths, vault, home):
    cid = _card(engine, paths, "run:5/1", ref="run:5/1")
    flip(engine, str(cid), kind="challenge")  # a flipped check, but of a card that does not name this note
    assert ca.level(engine, WARNS, cid) == 1
    assert ca.level(engine, OTHER, cid) == 1


def test_a_card_that_names_the_note_with_a_flipped_check_is_enough(engine, paths, vault, home):
    cid = _card(engine, paths, WARNS)
    flip(engine, str(cid), kind="challenge")
    out = do(engine, paths, vault, home, "queue_rewrite", challenge_id=cid)
    assert out["taken"] and events(engine)[0].challenge_id == cid


def test_a_linked_check_of_a_card_that_names_the_note_is_enough(engine, paths, vault, home):
    cid = _card(engine, paths, "other", ref=WARNS)
    fid = flip(engine, "elsewhere", kind="challenge")
    with Session(engine) as s:
        row = s.get(ChallengeRow, cid)
        row.linked_fact_checks_json = json.dumps([str(fid)])
        s.add(row)
        s.commit()
    assert ca.level(engine, WARNS, cid) == 2


def test_sixth_action_in_a_week_becomes_a_card(engine, paths, vault, home):
    flip(engine, WARNS)
    for i in range(5):
        out = do(engine, paths, vault, home, "filler_off" if i % 2 == 0 else "filler_on", now=NOW + timedelta(hours=i))
        assert out["taken"]
    assert ca.week_count(engine, NOW) == 5
    out = do(engine, paths, vault, home, "retire_note", now=NOW + timedelta(days=1))
    assert out["taken"] is False and out["card"]
    assert (vault.path / f"{WARNS}.md").is_file()  # nothing retired
    assert ca.week_count(engine, NOW) == 5
    card = ch.get_challenge(engine, out["card"])
    assert card.state == "your_call" and card.proposal_kind == "own_action" and "retired a note" in card.proposal_text.lower()
    assert [e.kind for e in ch.events_of(engine, card.id)][-1] == ca.OVER_LIMIT
    # a new week acts again
    again = do(engine, paths, vault, home, "retire_note", now=NOW + timedelta(days=7))
    assert again["taken"] is True


def test_over_limit_keeps_the_proposal_of_an_existing_card(engine, paths, vault, home):
    flip(engine, WARNS)
    for i in range(5):
        do(engine, paths, vault, home, "filler_off" if i % 2 == 0 else "filler_on", now=NOW + timedelta(hours=i))
    res = ch.open_challenge(
        engine, paths,
        ch.ChallengeDraft(target="brain", kind="B1", subject=WARNS, title="Is it stale?", evidence_level=2,
                          cost_usd=10, evidence=[{"type": "note", "ref": WARNS, "fact": "x"}],
                          proposal_kind="ticket_draft", proposal_text="open a ticket"),
        NOW, who="challenger", home=paths.project.home, note_exists=lambda _n: True, force_card=True,
    )
    assert res.challenge_id, res.reason
    out = do(engine, paths, vault, home, "retire_note", now=NOW + timedelta(days=1), challenge_id=res.challenge_id)
    assert out["taken"] is False and out["card"] != res.challenge_id
    kept = ch.get_challenge(engine, res.challenge_id)
    assert kept.proposal_kind == "ticket_draft" and kept.proposal_text == "open a ticket"
    assert ch.get_challenge(engine, out["card"]).proposal_kind == "own_action" and out["moved"] is True


def test_undo_does_not_refund_the_week(engine, paths, vault, home):
    flip(engine, WARNS)
    first = do(engine, paths, vault, home, "filler_off")
    ca.undo(engine, vault, first["event"], NOW, "owner", home)
    assert ca.week_count(engine, NOW) == 1


def test_filler_off_and_on_with_undo(engine, paths, vault, home):
    flip(engine, WARNS)
    assert WARNS not in brain_impact.filler_off(engine, vault, REPO, NOW)
    off = do(engine, paths, vault, home, "filler_off")
    assert WARNS in brain_impact.filler_off(engine, vault, REPO, NOW)
    with pytest.raises(ch.ChallengeError) as exc:  # nothing to do, not counted
        do(engine, paths, vault, home, "filler_off")
    assert exc.value.status == 409 and ca.week_count(engine, NOW) == 1
    ca.undo(engine, vault, off["event"], NOW, "owner", home)
    assert WARNS not in brain_impact.filler_off(engine, vault, REPO, NOW)
    off = do(engine, paths, vault, home, "filler_off")
    on = do(engine, paths, vault, home, "filler_on", now=NOW + timedelta(hours=1))
    assert WARNS not in brain_impact.filler_off(engine, vault, REPO, NOW + timedelta(hours=2))
    ca.undo(engine, vault, on["event"], NOW, "owner", home)
    assert WARNS in brain_impact.filler_off(engine, vault, REPO, NOW + timedelta(hours=2))
    ca.undo(engine, vault, off["event"], NOW, "owner", home)  # the rows are as the action left them again
    assert WARNS not in brain_impact.filler_off(engine, vault, REPO, NOW + timedelta(hours=2))


def test_filler_undo_refused_when_the_switch_changed(engine, paths, vault, home):
    flip(engine, WARNS)
    off = do(engine, paths, vault, home, "filler_off")
    brain_impact.turn_filler_on(engine, WARNS, NOW + timedelta(hours=1))  # the owner turned it back on
    with pytest.raises(ch.ChallengeError) as exc:
        ca.undo(engine, vault, off["event"], NOW, "owner", home)
    assert exc.value.status == 409 and "changed" in exc.value.message
    with Session(engine) as s:
        assert s.get(BrainFillerOff, WARNS) is not None and s.get(BrainFillerOverride, WARNS) is not None


def test_queue_rewrite_and_undo(engine, paths, vault, home):
    flip(engine, WARNS)
    out = do(engine, paths, vault, home, "queue_rewrite")
    due = brain_recheck.due(engine)
    assert [d.note_id for d in due] == [WARNS] and due[0].reasons == ["challenger"]
    with pytest.raises(ch.ChallengeError) as exc:
        do(engine, paths, vault, home, "queue_rewrite")
    assert exc.value.status == 409
    ca.undo(engine, vault, out["event"], NOW, "owner", home)
    assert brain_recheck.due(engine) == []


def test_rewrite_undo_refused_once_the_librarian_took_it(engine, paths, vault, home):
    flip(engine, WARNS)
    out = do(engine, paths, vault, home, "queue_rewrite")
    brain_recheck.mark_done(engine, WARNS, "confirmed", NOW)
    with pytest.raises(ch.ChallengeError) as exc:
        ca.undo(engine, vault, out["event"], NOW, "owner", home)
    assert exc.value.status == 409 and "librarian" in exc.value.message
    with Session(engine) as s:
        assert s.exec(select(BrainRecheck)).first() is not None


def test_rewrite_undo_refused_after_the_note_changed(engine, paths, vault, home):
    flip(engine, WARNS)
    out = do(engine, paths, vault, home, "queue_rewrite")
    vault.write_main(f"{WARNS}.md", (vault.path / f"{WARNS}.md").read_text() + "\nmore\n", "edit")
    with pytest.raises(ch.ChallengeError) as exc:
        ca.undo(engine, vault, out["event"], NOW, "owner", home)
    assert exc.value.status == 409


def test_unknown_note_and_action(engine, paths, vault, home):
    flip(engine, WARNS)
    with pytest.raises(ch.ChallengeError) as exc:
        do(engine, paths, vault, home, "retire_note", note=f"repos/{REPO}/gotchas/nope")
    assert exc.value.status == 404
    with pytest.raises(ch.ChallengeError) as exc:
        do(engine, paths, vault, home, "delete_everything")
    assert exc.value.status == 422


def test_toggle_off_runs_nothing(engine, paths, vault, home):
    flip(engine, WARNS)
    features.set_feature(home, ch.TOGGLE, "off", by="test")
    with pytest.raises(ch.ChallengerOff):
        do(engine, paths, vault, home, "retire_note")
    with pytest.raises(ch.ChallengerOff):
        ca.undo(engine, vault, 1, NOW, "owner", home)
    assert (vault.path / f"{WARNS}.md").is_file() and events(engine) == []


def test_the_daily_line_counts_a_retire(engine, paths, vault, home):
    flip(engine, WARNS)
    flip(engine, OTHER)
    do(engine, paths, vault, home, "retire_note")
    do(engine, paths, vault, home, "filler_off", note=OTHER)
    rows = events(engine)
    counted = [e for e in rows if '"action": "retire_note"' in e.data_json]
    assert len(counted) == 1 and daily_facts.json.loads(counted[0].data_json)["action"] == "retire_note"


def test_the_repo_of_the_note_must_match(engine, paths, vault, home):
    flip(engine, "repos/other/app/gotchas/x")
    with pytest.raises(ch.ChallengeError) as exc:
        do(engine, paths, vault, home, "retire_note", note="repos/other/app/gotchas/x")
    assert exc.value.status == 404


# ---- the API and the Inbox -------------------------------------------------------------------------


def _live_note(live: TestClient) -> tuple[str, brain.Vault]:  # noqa: F811
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    name = _seed(live)
    vault = brain.Vault(brain.brain_dir(None))
    p = vault.path / f"repos/{name}/gotchas/warns.md"
    p.write_text(brain.make_note({"type": "gotcha", "repos": [name], "sources": []}, "# Alpha\n\n`test_alpha` fails."))
    vault._commit_all("warns")
    brain_index.rebuild(vault)
    return f"repos/{name}/gotchas/warns", vault


def test_api_take_undo_and_the_inbox_notice(live: TestClient) -> None:  # noqa: F811
    nid, vault = _live_note(live)
    c = f"{R}/challenges"
    flip(ctx_of(live).engine, nid)
    r = live.post(f"{c}/actions", json={"action": "retire_note", "note": nid, "why": "its fact check flipped"})
    assert r.status_code == 200 and r.json()["taken"] is True
    event = r.json()["event"]
    listed = live.get(f"{c}/actions").json()
    assert listed["count"] == 1 and listed["limit"] == 5 and listed["actions"][0]["undoable"] is True
    items = _challenger_action_items(ctx_of(live), "app")
    assert len(items) == 1 and items[0].summary.startswith("The Challenger retired a note") and items[0].action == "undo_challenger_action"
    look = items[0].challenger  # #1203: the Inbox draws the retired note from this
    assert look is not None and look.look == "retired_note" and look.action_id == event and look.why == "its fact check flipped"
    assert look.undo_until is not None and listed["actions"][0]["undo_until"] == look.undo_until
    assert live.post(f"{c}/actions/{event}/undo").json()["undone"] is True
    assert _challenger_action_items(ctx_of(live), "app") == []
    again = live.post(f"{c}/actions/{event}/undo")
    assert again.status_code == 409 and "next:" in again.json()["detail"]
    assert (vault.path / f"{nid}.md").is_file()


def test_api_level_one_is_422_and_toggle_off_is_404(live: TestClient) -> None:  # noqa: F811
    nid, _vault = _live_note(live)
    c = f"{R}/challenges"
    r = live.post(f"{c}/actions", json={"action": "retire_note", "note": nid, "why": "a hunch"})
    assert r.status_code == 422 and r.json()["detail"].startswith("error: ")
    features.set_feature(Home(home_dir()), ch.TOGGLE, "off", by="test")
    for r in (live.get(f"{c}/actions"), live.post(f"{c}/actions", json={"action": "retire_note", "note": nid, "why": "x"}),
              live.post(f"{c}/actions/1/undo")):
        assert r.status_code == 404
    assert _challenger_action_items(ctx_of(live), "app") == []


def test_the_card_undo_route_reverses_an_own_action(live: TestClient) -> None:  # noqa: F811
    nid, vault = _live_note(live)
    ctx = ctx_of(live)
    paths = RuntimePaths(ctx.project)
    cid = _card(ctx.engine, paths, nid, ref=nid)
    flip(ctx.engine, str(cid), kind="challenge")
    c = f"{R}/challenges"
    r = live.post(f"{c}/actions", json={"action": "retire_note", "note": nid, "why": "its check flipped", "challenge_id": cid})
    assert r.status_code == 200 and r.json()["taken"] is True
    assert not (vault.path / f"{nid}.md").is_file()
    assert [e.kind for e in events(ctx.engine, ca.UNDONE)] == []
    # the card route reverses the retire too: the note is back and the action counts as undone
    back = live.post(f"{c}/{cid}/undo")
    assert back.status_code == 200, back.text
    assert (vault.path / f"{nid}.md").is_file() and len(events(ctx.engine, ca.UNDONE)) == 1


def test_the_card_undo_route_is_refused_when_the_note_changed(live: TestClient) -> None:  # noqa: F811
    nid, vault = _live_note(live)
    ctx = ctx_of(live)
    cid = _card(ctx.engine, RuntimePaths(ctx.project), nid, ref=nid)
    flip(ctx.engine, str(cid), kind="challenge")
    c = f"{R}/challenges"
    live.post(f"{c}/actions", json={"action": "retire_note", "note": nid, "why": "its check flipped", "challenge_id": cid})
    (vault.path / ca._data(events(ctx.engine)[0])["undo"]["retired"]).write_text("edited by hand")
    vault._commit_all("edit")
    r = live.post(f"{c}/{cid}/undo")
    assert r.status_code == 409 and "next:" in r.json()["detail"]
    assert events(ctx.engine, ca.UNDONE) == []


def test_a_listing_by_days_reaches_past_this_week_and_carries_the_undo_date(engine, paths, vault, home):  # #1203
    flip(engine, WARNS)
    out = do(engine, paths, vault, home, "retire_note", now=NOW - timedelta(days=5))  # last week
    later = NOW + timedelta(days=1)
    assert ca.list_actions(engine, home, later)["actions"] == []
    listed = ca.list_actions(engine, home, later, 30)["actions"]
    assert [a["id"] for a in listed] == [out["event"]]
    assert listed[0]["undo_until"] == (NOW - timedelta(days=5) + timedelta(days=ca.INBOX_DAYS)).isoformat()
    assert ca.list_actions(engine, home, NOW + timedelta(days=20), 7)["actions"] == []
