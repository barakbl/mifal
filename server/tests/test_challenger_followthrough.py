"""Follow-through (#1218): a 'fix the cause' ticket is linked to its note and its fact check; its merge runs the check; the
note is retired once (and undoable) and the card closes as worked, or the card goes back to your_call. `now` is passed in
(a fake clock), the fact check results are written by `fact_checks._record` (no script runs), no sleeps."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from api_helpers import R, ctx_of
from brain_impact_helpers import WARNS, make_vault
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_challenger_actions import _live_note

from mifal import challenger_actions as ca
from mifal import challenger_followthrough as ft
from mifal import challenges as ch
from mifal import env_problems, fact_checks as fc, features
from mifal.config import Project
from mifal.db import (
    ChallengeEventRow, ChallengeFollowupRow, ChallengeRow, EnvOccurrence, EnvProblemTicket, FactCheckRow, RunRow, create_tables,
    make_engine,
)
from mifal.home import Home, home_dir
from mifal.runtime.manager import actions
from mifal.runtime.paths import RuntimePaths

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # a Monday
REPO = "acme/app"
TICKET = 1300


def at(minutes: int = 0) -> datetime:
    return NOW + timedelta(minutes=minutes)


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
    return make_vault(tmp_path / "brain", updated="2026-12-20")


@pytest.fixture
def paths(project: Project) -> RuntimePaths:
    return RuntimePaths(project)


def card(engine, paths, home, note=WARNS) -> int:
    d = ch.ChallengeDraft(
        target="brain", kind="B1", subject=note, title="Why does the problem keep coming back?",
        evidence=[{"type": "note", "ref": note, "fact": "x"}],
    )
    res = ch.open_challenge(engine, paths, d, NOW, home=home, note_exists=lambda _n: True, force_card=True)
    assert res.challenge_id is not None
    return res.challenge_id


def make_check(engine, note=WARNS, result="holds", when=None) -> int:
    row = fc.create(engine, NOW, subject_kind="note", subject=note, script="grep -q x f", author="owner")
    fc._record(engine, row.id, fc.RawResult(result), when or NOW)  # noqa: SLF001
    return row.id or 0


def run_check(engine, check_id, result, when, output="") -> None:
    fc._record(engine, check_id, fc.RawResult(result, output=output), when)  # noqa: SLF001


def followup(engine, ticket=TICKET) -> ChallengeFollowupRow:
    with Session(engine) as s:
        return s.get(ChallengeFollowupRow, ticket)


def events(engine, kind):
    with Session(engine) as s:
        return list(s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == kind)).all())


def settle(engine, paths, vault, home, now):
    return ft.settle(engine, paths, vault, REPO, home, now)


def linked_card(engine, paths, home, check_id):
    cid = card(engine, paths, home)
    ch.transition(engine, cid, "your_call", NOW, who="rule")
    ch.accept(engine, cid, NOW, "owner")
    ft.link(engine, NOW, ticket=TICKET, note_id=WARNS, source="card", challenge_id=cid, fact_check_id=check_id, home=home)
    return cid


# ---- the two outcomes ------------------------------------------------------------------------------


def test_the_ticket_merges_the_check_flips_the_note_is_retired_and_the_card_closes_as_worked(engine, paths, vault, home):
    check = make_check(engine, result="holds")
    cid = linked_card(engine, paths, home, check)
    assert ft.on_merged(engine, TICKET, at(1), home) is True
    assert fc.is_due(fc.get(engine, check), at(1))  # the next upkeep pass runs it
    assert settle(engine, paths, vault, home, at(2)) == []  # the check has not run since the merge
    run_check(engine, check, "flipped", at(3), output="the line is gone")
    assert settle(engine, paths, vault, home, at(4)) == [{"ticket": TICKET, "result": "retired"}]

    assert not (vault.path / f"{WARNS}.md").exists() and (vault.path / f"repos/{REPO}/retired/warns.md").is_file()
    row = ch.get_challenge(engine, cid)
    assert (row.state, row.outcome) == ("closed", "worked")
    fixed = events(engine, "followthrough_fixed")
    assert len(fixed) == 1 and json.loads(fixed[0].data_json)["output"] == "the line is gone"
    actions_taken = events(engine, ca.KIND)
    assert len(actions_taken) == 1 and actions_taken[0].challenge_id == cid
    assert followup(engine).settled_at is not None and followup(engine).result == "retired"
    ca.undo(engine, vault, actions_taken[0].id, at(5), "owner", home)  # counted and undoable
    assert (vault.path / f"{WARNS}.md").is_file()


def test_the_check_still_holds_and_the_card_goes_back_to_your_call(engine, paths, vault, home):
    check = make_check(engine, result="holds")
    cid = linked_card(engine, paths, home, check)
    assert ch.get_challenge(engine, cid).state == "applied"
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "holds", at(3), output="still there")
    assert settle(engine, paths, vault, home, at(4)) == [{"ticket": TICKET, "result": "not_fixed"}]
    row = ch.get_challenge(engine, cid)
    assert (row.state, row.outcome) == ("your_call", None)
    back = events(engine, "followthrough_not_fixed")
    assert len(back) == 1 and back[0].why == "the fix did not change the fact"
    assert json.loads(back[0].data_json)["output"] == "still there"
    assert (vault.path / f"{WARNS}.md").is_file() and events(engine, ca.KIND) == []
    assert settle(engine, paths, vault, home, at(5)) == []


def test_a_note_is_never_retired_twice(engine, paths, vault, home):
    check = make_check(engine)
    cid = linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))
    assert len(settle(engine, paths, vault, home, at(3))) == 1
    ft.on_merged(engine, TICKET, at(4), home)  # a second merge event changes nothing
    assert settle(engine, paths, vault, home, at(5)) == []
    assert len(events(engine, ca.KIND)) == 1 and len(events(engine, "followthrough_fixed")) == 1
    assert ch.get_challenge(engine, cid).state == "closed"


def test_a_note_retired_by_hand_settles_without_a_second_action(engine, paths, vault, home):
    check = make_check(engine)
    cid = linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))
    ca.take(engine, paths, vault, REPO, home, "retire_note", WARNS, "by hand", at(2))
    assert settle(engine, paths, vault, home, at(3)) == [{"ticket": TICKET, "result": "already_retired"}]
    assert len(events(engine, ca.KIND)) == 1  # the hand-made one only
    assert ch.get_challenge(engine, cid).outcome == "worked"


def test_the_weekly_limit_leaves_the_card_with_the_owner_and_the_next_week_retries(engine, paths, vault, home):
    from mifal.home import load_global_settings, save_global_settings

    g = load_global_settings(home)
    save_global_settings(home, g.model_copy(update={"challenger": g.challenger.model_copy(update={"own_actions_per_week": 0})}))
    check = make_check(engine)
    cid = linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))
    assert settle(engine, paths, vault, home, at(3)) == []
    assert (vault.path / f"{WARNS}.md").is_file() and ch.get_challenge(engine, cid).state == "your_call"
    assert followup(engine).settled_at is None and followup(engine).result == "over_limit"
    assert settle(engine, paths, vault, home, at(4)) == []  # the limit still holds: no new over-limit event each pass
    assert len(events(engine, ca.OVER_LIMIT)) == 1
    save_global_settings(home, g)
    assert settle(engine, paths, vault, home, at(5)) == [{"ticket": TICKET, "result": "retired"}]
    assert ch.get_challenge(engine, cid).outcome == "worked"


def test_an_error_is_retried_and_then_given_up(engine, paths, vault, home):
    check = make_check(engine)
    cid = linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "error", at(2))
    assert settle(engine, paths, vault, home, at(3)) == [] and followup(engine).tries == 1
    assert fc.is_due(fc.get(engine, check), at(3))  # a new run is asked for
    assert settle(engine, paths, vault, home, at(4)) == [] and followup(engine).tries == 1  # same run: not counted again
    run_check(engine, check, "timeout", at(5))
    assert settle(engine, paths, vault, home, at(6)) == [] and followup(engine).tries == 2
    run_check(engine, check, "error", at(7))
    assert settle(engine, paths, vault, home, at(8)) == [{"ticket": TICKET, "result": "error"}]
    assert followup(engine).settled_at is not None and followup(engine).tries == 3
    assert ch.get_challenge(engine, cid).state == "applied" and (vault.path / f"{WARNS}.md").is_file()


def test_a_busy_librarian_is_not_a_failed_try(engine, paths, vault, home, monkeypatch):
    check = make_check(engine)
    linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))

    def busy(*_a, **_k):
        raise ch.refusal(409, "the librarian is running in this vault", "try again when it is done")

    monkeypatch.setattr(ca, "take", busy)
    assert settle(engine, paths, vault, home, at(3)) == []
    assert followup(engine).tries == 0 and followup(engine).settled_at is None
    monkeypatch.undo()
    assert settle(engine, paths, vault, home, at(4)) == [{"ticket": TICKET, "result": "retired"}]


def test_a_dismissed_card_is_settled_without_an_action(engine, paths, vault, home):
    from mifal.home import load_global_settings, save_global_settings

    g = load_global_settings(home)
    save_global_settings(home, g.model_copy(update={"challenger": g.challenger.model_copy(update={"own_actions_per_week": 0})}))
    check = make_check(engine)
    cid = linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))
    assert settle(engine, paths, vault, home, at(3)) == []
    assert ch.get_challenge(engine, cid).state == "your_call"
    ch.dismiss(engine, cid, at(4), "owner", "keep the note")
    save_global_settings(home, g)  # under the limit again
    assert settle(engine, paths, vault, home, at(5)) == [{"ticket": TICKET, "result": "dismissed"}]
    assert (vault.path / f"{WARNS}.md").is_file() and events(engine, ca.KIND) == []
    assert followup(engine).settled_at is not None and ch.get_challenge(engine, cid).outcome == "dismissed"


def test_a_ticket_merged_before_it_was_linked_is_picked_up_from_the_run_index(engine, paths, vault, home):
    check = make_check(engine)
    with Session(engine) as s:
        s.add(RunRow(ticket=str(TICKET), seq=1, kind="run", status="succeeded", pr_state="merged", pr_merged_at=at(-60).isoformat()))
        s.commit()
    ft.link(engine, at(0), ticket=TICKET, note_id=WARNS, source="relearn", fact_check_id=check, home=home)
    assert followup(engine).merged_at is None  # on_merged never saw it
    assert settle(engine, paths, vault, home, at(1)) == []
    assert followup(engine).merged_at == at(1).isoformat() and fc.is_due(fc.get(engine, check), at(1))
    run_check(engine, check, "flipped", at(2))
    assert settle(engine, paths, vault, home, at(3)) == [{"ticket": TICKET, "result": "retired"}]


def test_an_unmerged_ticket_is_not_picked_up(engine, paths, vault, home):
    check = make_check(engine)
    with Session(engine) as s:
        s.add(RunRow(ticket=str(TICKET), seq=1, kind="run", status="succeeded", pr_state="open"))
        s.commit()
    ft.link(engine, at(0), ticket=TICKET, note_id=WARNS, source="relearn", fact_check_id=check, home=home)
    assert settle(engine, paths, vault, home, at(1)) == [] and followup(engine).merged_at is None


def test_an_open_follow_up_holds_back_the_effect_sweep_and_a_second_accept_gets_a_new_deadline(engine, paths, vault, home):
    from mifal import challenge_effects as ce

    check = make_check(engine)
    cid = card(engine, paths, home)
    ch.transition(engine, cid, "your_call", NOW, who="rule")
    row = ch.get_challenge(engine, cid)
    ch.accept(engine, cid, NOW, "owner", ce.new_effect(row, NOW, (10.0, 12)))
    ft.link(engine, NOW, ticket=TICKET, note_id=WARNS, source="card", challenge_id=cid, fact_check_id=check, home=home)
    late = NOW + timedelta(days=30)
    assert ce.sweep(engine, lambda *_a: (1.0, 20), late) == []  # the window ended, the ticket has not settled
    assert ch.get_challenge(engine, cid).state == "applied"
    ch.send_back(engine, cid, late, who="challenger", why="x")
    assert ce.get(engine, cid).status == "ended"
    ch.accept(engine, cid, late, "owner", ce.new_effect(ch.get_challenge(engine, cid), late, (10.0, 12)))
    eff = ce.get(engine, cid)
    assert eff.status == "pending" and eff.applied_at == late.isoformat()


def test_a_card_closed_as_worked_by_the_fix_is_not_measured_later(engine, paths, vault, home):
    from mifal import challenge_effects as ce

    check = make_check(engine, result="holds")
    cid = card(engine, paths, home)
    ch.transition(engine, cid, "your_call", NOW, who="rule")
    ch.accept(engine, cid, NOW, "owner", ce.new_effect(ch.get_challenge(engine, cid), NOW, (10.0, 12)))
    ft.link(engine, NOW, ticket=TICKET, note_id=WARNS, source="card", challenge_id=cid, fact_check_id=check, home=home)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(3))
    assert settle(engine, paths, vault, home, at(4)) == [{"ticket": TICKET, "result": "retired"}]
    assert ce.get(engine, cid).status == "worked"
    assert ce.sweep(engine, lambda *_a: (99.0, 20), NOW + timedelta(days=30)) == []
    eff = ce.get(engine, cid)
    assert eff.status == "worked" and eff.undo_offered_at is None
    assert ch.get_challenge(engine, cid).outcome == "worked"


def test_a_ticket_with_no_check_stays_open(engine, paths, vault, home):
    ft.link(engine, NOW, ticket=TICKET, note_id=WARNS, source="relearn", home=home)
    ft.on_merged(engine, TICKET, at(1), home)
    assert settle(engine, paths, vault, home, at(2)) == []
    assert followup(engine).settled_at is None and followup(engine).merged_at is not None


# ---- the links -------------------------------------------------------------------------------------


def test_link_is_idempotent_and_fills_the_card(engine, paths, home):
    check = make_check(engine)
    cid = card(engine, paths, home)
    ft.link(engine, NOW, ticket=TICKET, note_id=WARNS, source="card", challenge_id=cid, home=home)
    ft.link(engine, at(1), ticket=TICKET, note_id=WARNS, source="card", challenge_id=cid, home=home)
    with Session(engine) as s:
        assert len(s.exec(select(ChallengeFollowupRow)).all()) == 1
        row = s.get(ChallengeRow, cid)
    assert row.linked_ticket == TICKET and json.loads(row.linked_fact_checks_json) == [str(check)]
    with pytest.raises(ch.ChallengeError) as exc:
        ft.link(engine, NOW, ticket=0, note_id=WARNS, source="card", home=home)
    assert exc.value.status == 422 and "next:" in exc.value.message


def _env(engine, signature="sig1", number=77, line="command not found: foo"):
    with Session(engine) as s:
        s.add(EnvProblemTicket(signature=signature, number=number))
        s.add(EnvOccurrence(signature=signature, target="t", cause="c", line=env_problems.normalize(line), sample="", ticket=1,
                            run_seq=1, step_id="s", at=NOW))
        s.commit()


def test_an_environment_problem_ticket_is_linked_to_its_note(engine, home):
    note = SimpleNamespace(id="repos/acme/app/environment/foo", kind="environment")
    other = SimpleNamespace(id="repos/acme/app/environment/bar", kind="environment")
    bodies = {note.id: "# Foo\n\nThe tool prints `command not found: foo` when PATH is short.", other.id: "# Bar\n\nnothing"}
    _env(engine)
    _env(engine, "sig2", 78, "a different error nobody wrote down")
    assert ft.link_env(engine, NOW, [note, other], bodies, home=home) == [77]
    assert ft.link_env(engine, at(1), [note, other], bodies, home=home) == []  # twice: one row
    with Session(engine) as s:
        rows = s.exec(select(ChallengeFollowupRow)).all()
    assert [(r.ticket, r.note_id, r.source) for r in rows] == [(77, note.id, "env")]


def test_a_relearning_ticket_is_linked_when_it_is_opened(engine, home, project):
    class Hub:
        def create_issue(self, title, body, labels):
            return SimpleNamespace(number=TICKET)

    ctx = SimpleNamespace(engine=engine, project=project, runtime=SimpleNamespace(ports=SimpleNamespace(github=Hub())))
    row = SimpleNamespace(detail_json=json.dumps({"track_record": "brain_recurring", "ref": WARNS}))
    out = asyncio.run(actions._open_ticket(ctx, row, actions.TicketParams(title="Fix the source", body="b"), "Open a ticket"))
    assert str(TICKET) in out.message
    got = followup(engine)
    assert (got.note_id, got.source, got.challenge_id) == (WARNS, "relearn", None)
    other = SimpleNamespace(detail_json=json.dumps({"track_record": "something_else", "ref": WARNS}))
    ctx.runtime.ports.github.create_issue = lambda *_a: SimpleNamespace(number=TICKET + 1)
    asyncio.run(actions._open_ticket(ctx, other, actions.TicketParams(title="x", body="b"), "Open"))
    assert followup(engine, TICKET + 1) is None


# ---- the toggle ------------------------------------------------------------------------------------


def test_with_the_toggle_off_nothing_is_linked_queued_or_settled(engine, paths, vault, home):
    check = make_check(engine)
    cid = linked_card(engine, paths, home, check)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))
    features.set_feature(home, ch.TOGGLE, "off", by="test")
    assert ft.link(engine, at(3), ticket=5, note_id=WARNS, source="env", home=home) is None
    assert ft.on_merged(engine, 5, at(3), home) is False
    assert ft.link_env(engine, at(3), [SimpleNamespace(id=WARNS, kind="environment")], {WARNS: "x"}, home=home) == []
    assert settle(engine, paths, vault, home, at(4)) == []
    assert ft.for_ticket(engine, TICKET, home) is None
    assert (vault.path / f"{WARNS}.md").is_file() and ch.get_challenge(engine, cid).state == "applied"
    assert followup(engine, 5) is None and followup(engine).settled_at is None


# ---- the API ---------------------------------------------------------------------------------------


def test_api_ticket_links_the_card_and_shows_the_follow_up(live: TestClient) -> None:  # noqa: F811
    nid, _vault = _live_note(live)
    ctx = ctx_of(live)
    d = ch.ChallengeDraft(target="brain", kind="B1", subject=nid, title="Why?", evidence=[{"type": "note", "ref": nid, "fact": "x"}])
    cid = ch.open_challenge(ctx.engine, RuntimePaths(ctx.project), d, NOW, home=ctx.project.home,
                            note_exists=lambda _n: True, force_card=True).challenge_id
    ch.transition(ctx.engine, cid, "your_call", NOW, who="rule")
    c = f"{R}/challenges"
    r = live.post(f"{c}/{cid}/ticket", json={"ticket": TICKET})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "applied" and body["linked_ticket"] == TICKET and body["linked_note"] == nid
    assert body["followup"] == {"ticket": TICKET, "merged_at": None, "result": None}
    assert body["effect"]["status"] == "pending" and body["effect"]["due_at"]  # a deadline, as the accept route sets
    assert live.post(f"{c}/{cid}/undo").status_code == 200  # and its Undo is there
    shown = live.get(f"{c}/{cid}").json()
    assert shown["linked_ticket"] == TICKET and shown["followup"]["ticket"] == TICKET
    assert live.post(f"{c}/{cid}/ticket", json={"ticket": 0}).status_code == 422
    d2 = ch.ChallengeDraft(target="brain", kind="B1", subject=f"{nid}-2", title="Why again?",
                           evidence=[{"type": "note", "ref": f"{nid}-2", "fact": "x"}])
    other = ch.open_challenge(ctx.engine, RuntimePaths(ctx.project), d2, NOW, home=ctx.project.home,
                              note_exists=lambda _n: True, force_card=True).challenge_id
    ch.transition(ctx.engine, other, "your_call", NOW, who="rule")
    taken = live.post(f"{c}/{other}/ticket", json={"ticket": TICKET})  # the ticket belongs to the first card
    assert taken.status_code == 409 and f"mifal challenger show {cid}" in taken.json()["detail"]
    assert live.get(f"{c}/{other}").json()["state"] == "your_call"
    assert live.post(f"{c}/9999/ticket", json={"ticket": TICKET}).status_code == 404
    ch.transition(ctx.engine, cid, "closed", NOW, who="owner", outcome="did_not_work")
    closed = live.post(f"{c}/{cid}/ticket", json={"ticket": TICKET})
    assert closed.status_code == 409 and "next:" in closed.json()["detail"]
    features.set_feature(Home(home_dir()), ch.TOGGLE, "off", by="test")
    assert live.post(f"{c}/{cid}/ticket", json={"ticket": TICKET}).status_code == 404


def test_a_flipped_check_with_a_missing_note_does_not_close_as_worked(engine, paths, vault, home):
    check = make_check(engine)
    cid = card(engine, paths, home)
    ch.transition(engine, cid, "your_call", NOW, who="rule")
    ch.accept(engine, cid, NOW, "owner")
    ft.link(engine, NOW, ticket=TICKET, note_id=f"repos/{REPO}/environment/nope", source="card", challenge_id=cid,
            fact_check_id=check, home=home)
    ft.on_merged(engine, TICKET, at(1), home)
    run_check(engine, check, "flipped", at(2))
    assert settle(engine, paths, vault, home, at(3)) == [{"ticket": TICKET, "result": "error"}]
    assert ch.get_challenge(engine, cid).state == "your_call"
    assert not events(engine, ca.KIND)


# ---- a card without a note (#1267) -------------------------------------------------------------------


def _run_card(ctx, subject: str = "run-1") -> int:
    paths = RuntimePaths(ctx.project)
    paths.step_dir("5", 1, "02").mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target="run", kind="R1", subject=subject, title="Why did this step fail twice?",
                          evidence=[{"type": "run", "ref": "5/1", "fact": "x"}, {"type": "step", "ref": "5/1/02", "fact": "y"}])
    cid = ch.open_challenge(ctx.engine, paths, d, NOW, home=ctx.project.home,
                            note_exists=lambda _n: True, force_card=True).challenge_id
    assert cid is not None
    ch.transition(ctx.engine, cid, "your_call", NOW, who="rule")
    return cid


def test_api_ticket_from_a_card_without_a_note(live: TestClient) -> None:  # noqa: F811
    _live_note(live)  # turns the Challenger on
    ctx = ctx_of(live)
    cid = _run_card(ctx)
    c = f"{R}/challenges"
    r = live.post(f"{c}/{cid}/ticket", json={"ticket": TICKET})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "applied" and body["linked_ticket"] == TICKET and not body["linked_note"]
    assert body["effect"]["status"] == "pending" and body["effect"]["due_at"]
    again = live.post(f"{c}/{cid}/ticket", json={"ticket": TICKET})  # the same card, same ticket: as before
    assert again.status_code == 200
    other = _run_card(ctx, "run-2")
    assert live.post(f"{c}/{other}/ticket", json={"ticket": TICKET}).status_code == 409
    ch.transition(ctx.engine, cid, "closed", NOW, who="owner", outcome="did_not_work")
    assert live.post(f"{c}/{cid}/ticket", json={"ticket": TICKET + 1}).status_code == 409


def test_the_merge_of_a_ticket_without_a_note_retires_nothing_and_fails_nothing(engine, paths, vault, home):
    paths.run_dir("5", 1).mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target="run", kind="R1", subject="run-1", title="Why did this step fail twice?",
                          evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    cid = ch.open_challenge(engine, paths, d, NOW, home=home, note_exists=lambda _n: True, force_card=True).challenge_id
    ch.transition(engine, cid, "your_call", NOW, who="rule")
    ch.accept(engine, cid, NOW, "owner")
    ft.link(engine, NOW, ticket=TICKET, note_id="", source="card", challenge_id=cid, home=home)
    ft.on_merged(engine, TICKET, at(1), home)
    assert settle(engine, paths, vault, home, at(2)) == [{"ticket": TICKET, "result": "no_note"}]
    assert followup(engine).settled_at is not None
    assert ch.get_challenge(engine, cid).state == "applied"
    assert not events(engine, ca.KIND)
    assert (vault.path / f"{WARNS}.md").is_file()
