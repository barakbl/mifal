"""The Challenger's store (#1208, docs/challenger.md): the evidence gate, the card rule, the state machine, dismiss and
rulings. A fixed `now` is passed in everywhere: no clock, no sleeps."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, select

from mifal import challenges as ch
from mifal import features
from mifal.config import Project
from mifal.db import FindingRow, create_tables, make_engine
from mifal.home import Home, home_dir
from mifal.runtime.paths import RuntimePaths

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def at(days: float = 0) -> datetime:
    return NOW + timedelta(days=days)


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def paths(project: Project) -> RuntimePaths:
    p = RuntimePaths(project)
    p.step_dir("5", 1, "01-planner").mkdir(parents=True)
    return p


@pytest.fixture
def home() -> Home:
    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    return h


NOTES = {"repos/acme/app/gotchas/g"}


def ev(*refs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"type": t, "ref": r, "fact": "seen"} for t, r in refs]


def draft(kind: str = "B1", subject: str = "n1", evidence=None, **kw) -> ch.ChallengeDraft:
    return ch.ChallengeDraft(
        target=kw.pop("target", "brain"), kind=kind, subject=subject, title=f"Why {subject}?",
        evidence=evidence if evidence is not None else ev(("run", "5/1")), **kw,
    )


def opened(engine, paths, home, d, now=NOW):
    return ch.open_challenge(engine, paths, d, now, home=home, note_exists=NOTES.__contains__)


def make_card(engine, paths, home, target="brain", **kw) -> int:
    r = opened(engine, paths, home, draft(target=target, cost_usd=10.0, **kw))
    assert r.outcome == "card"
    return r.challenge_id


# ---- evidence ------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [
    ("run", "5/9"), ("run", "nope"), ("step", "5/1/99-gone"), ("step", "5/1"), ("finding", "77"), ("finding", "x"),
    ("note", "repos/acme/app/gotchas/missing"), ("other", "1"), ("run", ""),
])
def test_a_missing_reference_drops_and_counts(engine, paths, home, bad):
    r = opened(engine, paths, home, draft(evidence=ev(("run", "5/1"), bad), cost_usd=50.0))
    assert r.outcome == "dropped" and r.reason
    assert ch.dropped_count(engine) == 1
    assert ch.list_challenges(engine) == []
    assert ch.cases_of(engine, 1) == []


def test_empty_evidence_is_dropped(engine, paths, home):
    assert opened(engine, paths, home, draft(evidence=[])).outcome == "dropped"
    assert ch.dropped_count(engine) == 1


def test_every_kind_of_reference_passes_when_it_exists(engine, paths, home):
    with Session(engine) as s:
        f = FindingRow(run_ticket="5", run_seq=1, step_id="01-planner", reviewer="r")
        s.add(f)
        s.commit()
        fid = f.id
    d = draft(evidence=ev(("run", "5/1"), ("step", "5/1/01-planner"), ("finding", str(fid)), ("note", "repos/acme/app/gotchas/g")), cost_usd=10)
    assert opened(engine, paths, home, d).outcome == "card"
    assert ch.dropped_count(engine) == 0


# ---- the card rule -------------------------------------------------------------------------------


def test_fewer_than_three_cases_are_notes(engine, paths, home):
    for i in range(2):
        r = opened(engine, paths, home, draft(), at(i))
        assert r.outcome == "note" and r.challenge_id is None
    assert ch.list_challenges(engine) == []


def test_three_cases_in_30_days_make_a_card_with_all_cases(engine, paths, home):
    for i in range(2):
        opened(engine, paths, home, draft(), at(i))
    r = opened(engine, paths, home, draft(), at(2))
    assert r.outcome == "card"
    [card] = ch.list_challenges(engine)
    assert card.state == "new" and card.pattern_key == "B1:n1" and len(ch.cases_of(engine, card.id)) == 3
    assert [e.kind for e in ch.events_of(engine, card.id)] == ["opened"]


def test_cases_more_than_30_days_apart_do_not_count(engine, paths, home):
    opened(engine, paths, home, draft(), at(0))
    opened(engine, paths, home, draft(), at(1))
    assert opened(engine, paths, home, draft(), at(31.5)).outcome == "note"


def test_one_expensive_case_is_a_card(engine, paths, home):
    assert opened(engine, paths, home, draft(subject="a", cost_usd=9.99)).outcome == "note"
    assert opened(engine, paths, home, draft(subject="b", cost_usd=10.0)).outcome == "card"


def test_other_subjects_do_not_add_up(engine, paths, home):
    for s in ("a", "b", "c"):
        assert opened(engine, paths, home, draft(subject=s)).outcome == "note"


def test_a_new_case_joins_the_open_card(engine, paths, home):
    cid = make_card(engine, paths, home)
    paths.run_dir("6", 2).mkdir(parents=True)
    r = opened(engine, paths, home, draft(evidence=ev(("run", "5/1"), ("run", "6/2"))), at(1))
    assert r.outcome == "joined" and r.challenge_id == cid
    [card] = ch.list_challenges(engine)
    assert [e["ref"] for e in json.loads(card.evidence_json)] == ["5/1", "6/2"]  # merged, no duplicate
    assert [e.kind for e in ch.events_of(engine, cid)] == ["opened", "case_added"]
    assert len(ch.cases_of(engine, cid)) == 2


def test_after_the_card_closes_the_rule_starts_again(engine, paths, home):
    cid = make_card(engine, paths, home)
    ch.dismiss(engine, cid, at(1), "owner", "no")
    assert opened(engine, paths, home, draft(), at(2)).outcome == "note"
    assert len(ch.list_challenges(engine)) == 1


def test_off_raises_and_writes_nothing(engine, paths):
    features.set_feature(Home(home_dir()), ch.TOGGLE, "off", by="test")
    with pytest.raises(ch.ChallengerOff):
        ch.open_challenge(engine, paths, draft(evidence=ev(("run", "9/9"))), NOW, home=Home(home_dir()))
    assert ch.dropped_count(engine) == 0 and ch.list_challenges(engine) == []
    with Session(engine) as s:
        assert s.exec(select(ch.ChallengeCaseRow)).all() == []


# ---- the state machine ---------------------------------------------------------------------------

STATES = ch.STATES
ALLOWED_PAIRS = [(a, b) for a, tos in ch.ALLOWED.items() for b in sorted(tos)]


def card_in(engine, paths, home, state: str) -> int:
    cid = make_card(engine, paths, home)
    path = {"new": [], "testing": ["testing"], "your_call": ["your_call"], "applied": ["your_call", "applied"], "closed": ["closed"]}[state]
    for to in path:
        ch.transition(engine, cid, to, NOW, who="challenger", outcome="not_proven" if to == "closed" else None)
    return cid


@pytest.mark.parametrize("src,dst", ALLOWED_PAIRS)
def test_every_allowed_transition_passes(engine, paths, home, src, dst):
    cid = card_in(engine, paths, home, src)
    outcome = None
    if dst == "closed":
        outcome = "worked" if src == "applied" else "not_proven"
    row = ch.transition(engine, cid, dst, at(1), who="challenger", why="because", outcome=outcome)
    assert row.state == dst and row.outcome == outcome
    last = ch.events_of(engine, cid)[-1]
    assert (last.kind, last.from_state, last.to_state, last.who, last.why) == ("state", src, dst, "challenger", "because")


@pytest.mark.parametrize("src,dst", [(a, b) for a in STATES for b in STATES if b not in ch.ALLOWED[a]])
def test_every_other_pair_is_refused(engine, paths, home, src, dst):
    cid = card_in(engine, paths, home, src)
    with pytest.raises(ch.ChallengeError) as e:
        ch.transition(engine, cid, dst, at(1), who="challenger", outcome="not_proven" if dst == "closed" else None)
    assert e.value.status == 409 and e.value.message.startswith("error: ") and ". next: " in e.value.message
    assert ch.get_challenge(engine, cid).state == src


def test_closing_needs_a_fitting_outcome(engine, paths, home):
    cid = make_card(engine, paths, home)
    for outcome in (None, "bogus", "worked"):
        with pytest.raises(ch.ChallengeError):
            ch.transition(engine, cid, "closed", NOW, who="x", outcome=outcome)
    ch.transition(engine, cid, "your_call", NOW, who="x")
    ch.transition(engine, cid, "applied", NOW, who="x")
    with pytest.raises(ch.ChallengeError) as e:  # an applied challenge closes as worked or did_not_work
        ch.transition(engine, cid, "closed", NOW, who="x", outcome="dismissed", why="no")
    assert e.value.status == 409
    assert ch.get_challenge(engine, cid).state == "applied"


def test_an_unknown_challenge_is_404(engine):
    with pytest.raises(ch.ChallengeError) as e:
        ch.accept(engine, 99, NOW, "owner")
    assert e.value.status == 404


def test_accept_only_from_your_call(engine, paths, home):
    cid = make_card(engine, paths, home)
    with pytest.raises(ch.ChallengeError) as e:
        ch.accept(engine, cid, NOW, "owner")
    assert e.value.status == 409 and "next:" in e.value.message
    ch.transition(engine, cid, "your_call", NOW, who="challenger")
    assert ch.accept(engine, cid, at(1), "owner").state == "applied"


# ---- dismiss and rulings -------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_dismiss_without_a_reason_is_refused(engine, paths, home, reason):
    cid = make_card(engine, paths, home)
    with pytest.raises(ch.ChallengeError) as e:
        ch.dismiss(engine, cid, NOW, "owner", reason)  # type: ignore[arg-type]
    assert e.value.status == 422
    assert e.value.message == 'error: a dismissal needs a reason. next: say why, e.g. --reason "already decided"'
    assert ch.get_challenge(engine, cid).state == "new"


def test_dismissing_an_owner_card_makes_a_ruling(engine, paths, home):
    cid = make_card(engine, paths, home, target="owner", pattern_key="plans:skipped")
    card = ch.dismiss(engine, cid, at(1), "owner", " I decided this ")
    assert (card.state, card.outcome) == ("closed", "dismissed")
    [ruling] = ch.list_rulings(engine)
    assert (ruling.pattern_key, ruling.reason, ruling.case_count, ruling.challenge_id) == ("plans:skipped", "I decided this", 1, cid)
    assert ch.active_ruling(engine, "plans:skipped").id == ruling.id
    assert "ruling" in [e.kind for e in ch.events_of(engine, cid)]


def test_dismissing_another_card_makes_no_ruling(engine, paths, home):
    cid = make_card(engine, paths, home, target="brain")
    ch.dismiss(engine, cid, NOW, "owner", "no")
    assert ch.list_rulings(engine, include_revoked=True) == []


def test_a_closed_card_cannot_be_dismissed_again(engine, paths, home):
    cid = make_card(engine, paths, home, target="owner")
    ch.dismiss(engine, cid, NOW, "owner", "no")
    with pytest.raises(ch.ChallengeError) as e:
        ch.dismiss(engine, cid, NOW, "owner", "again")
    assert e.value.status == 409
    assert len(ch.list_rulings(engine)) == 1


def test_revoking_a_ruling(engine, paths, home):
    cid = make_card(engine, paths, home, target="owner")
    ch.dismiss(engine, cid, NOW, "owner", "no")
    [ruling] = ch.list_rulings(engine)
    revoked = ch.revoke_ruling(engine, ruling.id, at(1), "me")
    assert (revoked.revoked_at, revoked.revoked_by) == (at(1).isoformat(), "me")
    assert ch.active_ruling(engine, ruling.pattern_key) is None
    assert ch.list_rulings(engine) == [] and len(ch.list_rulings(engine, include_revoked=True)) == 1
    assert ch.get_challenge(engine, cid).state == "closed"
    assert ch.events_of(engine, cid)[-1].kind == "ruling_revoked"
    with pytest.raises(ch.ChallengeError) as e:
        ch.revoke_ruling(engine, ruling.id, at(2), "me")
    assert e.value.status == 409
    with pytest.raises(ch.ChallengeError) as e:
        ch.revoke_ruling(engine, 999, at(2), "me")
    assert e.value.status == 404


def test_list_filters_and_attention_cards(engine, paths, home):
    a = make_card(engine, paths, home, target="brain", subject="a")
    b = make_card(engine, paths, home, target="owner", subject="b")
    c = make_card(engine, paths, home, target="run", subject="c")
    ch.transition(engine, c, "your_call", NOW, who="challenger")
    assert [r.id for r in ch.list_challenges(engine)] == [c, b, a]
    assert [r.id for r in ch.list_challenges(engine, target="owner")] == [b]
    assert [r.id for r in ch.list_challenges(engine, state="your_call")] == [c]
    assert sorted(r.id for r in ch.attention_cards(engine)) == sorted([b, c])
    with pytest.raises(ch.ChallengeError):
        ch.list_challenges(engine, state="nope")


# ---- a card whose note already waits for a re-check gives up its place (#1279) -----------------------


def _rewrite_card(engine, paths, home, n: int, **kw) -> int:
    return make_card(engine, paths, home, subject=f"n{n}", proposal_kind="own_action", proposal_text="queue it",
                     action="queue_rewrite", action_note=f"repos/acme/app/gotchas/n{n}", **kw)


def _queue(engine, note: str, done: bool = False) -> None:
    from mifal.db import BrainRecheck

    with Session(engine) as s:
        s.add(BrainRecheck(note_id=note, done_at=NOW if done else None))
        s.commit()


def _states(engine) -> dict[str, str]:
    with Session(engine) as s:
        return {r.subject: r.state for r in s.exec(select(ch.ChallengeRow)).all()}


def test_a_card_for_a_queued_note_stays_new_and_the_next_one_moves_up(engine, paths, home):
    _queue(engine, "repos/acme/app/gotchas/n1")
    for n in range(1, 5):
        _rewrite_card(engine, paths, home, n)
    assert _states(engine) == {"n1": "new", "n2": "your_call", "n3": "your_call", "n4": "your_call"}
    # the re-check is done and a place is free: the card moves up as usual
    with Session(engine) as s:
        from mifal.db import BrainRecheck
        row = s.exec(select(BrainRecheck)).first()
        row.done_at = NOW
        s.add(row)
        s.commit()
    ch.transition(engine, 2, "closed", NOW, who="owner", why="no", outcome="dismissed")
    assert _states(engine)["n1"] == "your_call"


def test_a_waiting_card_whose_note_gets_queued_steps_back_and_a_look_stays(engine, paths, home):
    ids = [_rewrite_card(engine, paths, home, n) for n in range(1, 5)]
    assert _states(engine) == {"n1": "your_call", "n2": "your_call", "n3": "your_call", "n4": "new"}
    _queue(engine, "repos/acme/app/gotchas/n1")
    ch.step_back_queued(engine, NOW)
    assert _states(engine) == {"n1": "new", "n2": "your_call", "n3": "your_call", "n4": "your_call"}
    with Session(engine) as s:
        look = s.get(ch.ChallengeRow, ids[1])
        look.source = "look"
        s.add(look)
        s.commit()
    _queue(engine, "repos/acme/app/gotchas/n2")
    ch.step_back_queued(engine, NOW)
    assert _states(engine)["n2"] == "your_call"


def test_the_owner_cannot_move_a_card_back_to_new(engine, paths, home):
    cid = _rewrite_card(engine, paths, home, 1)
    with pytest.raises(ch.ChallengeError) as e:
        ch.transition(engine, cid, "new", NOW, who="owner")
    assert e.value.status == 409
