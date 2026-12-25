"""Cards the owner can act on (#1276): a card with a proposal waits in `your_call` at once, at most 3 cards of the rules wait
per target, a case is a run (never a day), the rules write proposals that can be done, and "Do it" runs an own action once.
A fake clock, a fake agent, no sleeps."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R as API, ctx_of
from brain_impact_helpers import ALPHA_FAIL, OTHER, UNWARNED_FAIL, WARNS, seed_run
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_challenger_actions import _live_note
from test_challenger_brain import (  # noqa: F401  (fixtures and helpers)
    ENV_ERR, ENV_NOTE, NOTE, NOW, R, TITLE, _occur, _twins, age_brain_json, ago, brain_step, cases, engine, go, home, mkrun, paths,
    put_notes, restate, vault,
)
from test_challenger_look import _script, make, seed_run as seed_look_run
from test_challenger_followthrough import TICKET

from mifal import challenger_actions as ca
from mifal import challenges as ch
from mifal import features
from mifal.brain import Vault
from mifal.db import BrainRecheck, ChallengeCaseRow, ChallengeEventRow, ChallengeRow
from mifal.runtime import challenger_look as cl
from mifal.runtime import challenger_proposals as proposals
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.paths import RuntimePaths

C = f"{API}/challenges"


def rows(engine) -> list[ChallengeRow]:
    with Session(engine) as s:
        return list(s.exec(select(ChallengeRow).order_by(ChallengeRow.id)).all())


def states(engine, kind: str) -> list[str]:
    return [r.state for r in rows(engine) if r.kind == kind]


def case_count(engine, kind: str | None = None) -> int:
    with Session(engine) as s:
        return len([c for c in s.exec(select(ChallengeCaseRow)).all() if kind in (None, c.kind)])


def state_events(engine, cid: int) -> list[tuple[str | None, str | None]]:
    return [(e.from_state, e.to_state) for e in ch.events_of(engine, cid) if e.kind == "state"]


def mk_run_dir(paths, ticket="5", seq=1) -> str:
    paths.run_dir(ticket, seq).mkdir(parents=True, exist_ok=True)
    return f"{ticket}/{seq}"


def draft(paths, subject="a", target="run", kind="R6", proposal="ticket_draft", run_ref=None, **kw) -> ch.ChallengeDraft:
    ref = mk_run_dir(paths)
    return ch.ChallengeDraft(
        target=target, kind=kind, subject=subject, title=f"Why {subject}?", claim="x", proposal_kind=proposal,
        proposal_text="Fix it\n\nProblem: x" if proposal != "none" else "", evidence=[{"type": "run", "ref": ref, "fact": "x"}],
        run_ref=run_ref or ref, cost_usd=10.0, **kw,
    )


# ---- A: a card with a proposal waits at once ---------------------------------------------------------------------


def test_a_card_with_a_proposal_waits_for_the_owner_and_one_without_stays_new(engine, paths, home) -> None:
    a = ch.open_challenge(engine, paths, draft(paths, "a"), NOW, home=home)
    b = ch.open_challenge(engine, paths, draft(paths, "b", proposal="none"), NOW, home=home)
    by_id = {r.id: r for r in rows(engine)}
    assert (by_id[a.challenge_id].state, by_id[b.challenge_id].state) == ("your_call", "new")
    assert state_events(engine, a.challenge_id) == [("new", "your_call")] and state_events(engine, b.challenge_id) == []
    assert [c.id for c in ch.attention_cards(engine)] == [a.challenge_id]


def test_five_findings_of_a_target_three_wait_and_two_do_not(engine, paths, home) -> None:
    ids = [ch.open_challenge(engine, paths, draft(paths, f"s{i}"), NOW, home=home).challenge_id for i in range(5)]
    assert [r.state for r in rows(engine)] == ["your_call"] * 3 + ["new"] * 2
    # the 5th gets one more case than the 4th: it moves up first
    ch.open_challenge(engine, paths, draft(paths, "s4", run_ref="9/9"), NOW, home=home)
    ch.dismiss(engine, ids[0], NOW, "owner", "no")
    assert {r.id: r.state for r in rows(engine)}[ids[4]] == "your_call" and {r.id: r.state for r in rows(engine)}[ids[3]] == "new"
    assert state_events(engine, ids[4]) == [("new", "your_call")]
    ch.transition(engine, ids[1], "closed", NOW, who="owner", outcome="not_proven")
    assert {r.id: r.state for r in rows(engine)}[ids[3]] == "your_call"
    other = ch.open_challenge(engine, paths, draft(paths, "x", target="setup", kind="S1"), NOW, home=home).challenge_id
    assert {r.id: r.state for r in rows(engine)}[other] == "your_call"  # a target of its own


def test_a_look_waits_even_when_three_rule_cards_do(engine, paths, home) -> None:
    for i in range(3):
        ch.open_challenge(engine, paths, draft(paths, f"s{i}"), NOW, home=home)
    look = ch.open_challenge(engine, paths, draft(paths, "look"), NOW, home=home, who="challenger", force_card=True)
    four = ch.open_challenge(engine, paths, draft(paths, "four"), NOW, home=home)
    by_id = {r.id: r for r in rows(engine)}
    assert by_id[look.challenge_id].state == "your_call" and by_id[look.challenge_id].source == "look"
    assert by_id[four.challenge_id].state == "new"  # the look is not counted: the rules have no fourth place


def test_a_fact_check_does_not_hold_a_card_back(engine, paths, home) -> None:
    from mifal import fact_checks

    cid = ch.open_challenge(engine, paths, draft(paths, "a", proposal="none"), NOW, home=home).challenge_id
    row = fact_checks.create(engine, NOW, subject_kind="challenge", subject=str(cid), script="true", author="challenger", by_person=False)
    assert row.id is not None
    assert ch.adopt_proposal(engine, cid, NOW, "challenger", kind="ticket_draft", text="Do it\n\nProblem: x")
    assert ch.get_challenge(engine, cid).state == "your_call"


def test_adopting_a_proposal_never_replaces_one(engine, paths, home) -> None:
    keep = ch.open_challenge(engine, paths, draft(paths, "a"), NOW, home=home).challenge_id
    assert ch.adopt_proposal(engine, keep, NOW, "challenger", kind="setting_change", text="other") is False
    assert ch.get_challenge(engine, keep).proposal_kind == "ticket_draft"
    bare = ch.open_challenge(engine, paths, draft(paths, "b", proposal="none"), NOW, home=home).challenge_id
    assert ch.adopt_proposal(engine, bare, NOW, "challenger", kind="ticket_draft", text="T\n\nP", trade="less", ugly="maybe")
    row = ch.get_challenge(engine, bare)
    assert (row.state, row.proposal_text, row.trade, row.ugly, row.source) == ("your_call", "T\n\nP", "less", "maybe", "look")


# ---- the look, and the whole way -------------------------------------------------------------------------------------


@pytest.fixture
def api(client, tmp_path):
    from mifal.runtime.engine import Runtime
    from mifal.runtime.ports import Ports

    c = ctx_of(client)
    ports = Ports(github=None, git=None, agents=FakeAgentRunner(_script(tmp_path, "api", 0.2)), checks=None, fake=True)  # type: ignore[arg-type]
    rt = Runtime(c.project, c.engine, c.bus, loops=False, ports=ports)
    rt.manager_clock = lambda: NOW + timedelta(hours=1)
    c.runtime = rt
    features.set_feature(c.project.home, ch.TOGGLE, "on")
    return client, c


def _attention(client) -> list[str]:
    """The summaries of the Inbox items of cards: they end with `(mifal challenger show <id>)`."""
    return [i["summary"] for i in client.get("/api/attention", params={"repo": "test"}).json()["items"] if i["kind"] == "challenge"]


class _Marked:
    def __init__(self, inner, marker: str) -> None:
        self.inner, self.marker = inner, marker

    async def run(self, req, on_trace):
        req.prompt += f"\n{self.marker}"
        return await self.inner.run(req, on_trace)


def test_whole_way_a_look_to_an_applied_card(api) -> None:
    client, c = api
    c.runtime.ports.agents = _Marked(c.runtime.ports.agents, "[fake:look-ticket-draft]")
    ref = seed_look_run(RuntimePaths(c.project), c.engine, "7", 2.0)
    body = client.post(f"{C}/look", json={"run": ref}).json()
    cid = body["challenge_id"]
    card = client.get(f"{C}/{cid}").json()
    assert card["state"] == "your_call" and card["proposal_kind"] == "ticket_draft"
    assert [e["to_state"] for e in card["events"] if e["kind"] == "state"] == ["your_call"]
    assert any(i.endswith(f"show {cid})") for i in _attention(client))
    done = client.post(f"{C}/{cid}/ticket", json={"ticket": TICKET})
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "applied" and done.json()["linked_ticket"] == TICKET


def test_look_closer_on_a_card_without_a_proposal_gives_it_one(api) -> None:
    client, c = api
    ref = seed_look_run(RuntimePaths(c.project), c.engine, "7", 2.0)
    first = client.post(f"{C}/look", json={"run": ref}).json()
    cid = first["challenge_id"]
    assert client.get(f"{C}/{cid}").json()["state"] == "new"  # the look proposed nothing
    c.runtime.ports.agents = _Marked(c.runtime.ports.agents, "[fake:look-ticket-draft]")
    again = client.post(f"{C}/look", json={"challenge_id": cid}).json()
    assert again["outcome"] == "joined"
    row = client.get(f"{C}/{cid}").json()
    assert row["state"] == "your_call" and row["proposal_kind"] == "ticket_draft" and row["trade"].startswith("Fake trade")
    # a proposal that is there is not replaced
    c.runtime.ports.agents = _Marked(c.runtime.ports.agents, "[fake:look-own-action=queue_rewrite:nothing]")
    client.post(f"{C}/look", json={"challenge_id": cid})
    assert client.get(f"{C}/{cid}").json()["proposal_text"].startswith("Fix the rework")


def test_a_look_with_an_own_action_that_names_no_note_is_a_ticket_draft(api) -> None:
    client, c = api
    c.runtime.ports.agents = _Marked(c.runtime.ports.agents, "[fake:look-own-action=queue_rewrite:repos/x/notes/none]")
    ref = seed_look_run(RuntimePaths(c.project), c.engine, "7", 2.0)
    cid = client.post(f"{C}/look", json={"run": ref}).json()["challenge_id"]
    row = client.get(f"{C}/{cid}").json()
    assert (row["proposal_kind"], row["action"], row["action_note"], row["state"]) == ("ticket_draft", "", "", "your_call")


def test_whole_way_three_runs_a_rule_flags_to_an_applied_card(client, engine, paths, vault, home) -> None:
    # the rule runs on the repo's own engine and vault; the API answers for the same database
    c = ctx_of(client)
    features.set_feature(c.project.home, ch.TOGGLE, "on")
    for i in range(3):
        seed_run(paths.root, str(10 + i), at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    from mifal.runtime import challenger_brain as cb

    cb.run(c.engine, RuntimePaths(c.project), vault, R, NOW, home=c.project.home)
    (card,) = ch.list_challenges(c.engine, state="your_call")
    assert (card.kind, card.proposal_kind, card.action, card.action_note) == ("B4", "own_action", "queue_rewrite", WARNS)
    assert any(i.endswith(f"show {card.id})") for i in _attention(client))


# ---- B: a case is a run ----------------------------------------------------------------------------------------------


def seed_b4(paths, n: int, first: int = 10) -> None:
    for i in range(n):
        seed_run(paths.root, str(first + i), at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)


def test_four_daily_passes_on_unchanged_data_are_one_pass(engine, paths, vault, home) -> None:
    seed_b4(paths, 3)
    for i in range(3):
        brain_step(paths.root, str(100 + i), [WARNS] if i < 2 else [])
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    once = ([(r.kind, r.subject, r.state) for r in rows(engine)], case_count(engine))
    assert once[1] == 3
    for day in (1, 2, 3):
        go(engine, paths, vault, home, now=NOW + timedelta(days=day))
        assert ([(r.kind, r.subject, r.state) for r in rows(engine)], case_count(engine)) == once


def test_a_new_run_that_shows_the_finding_adds_exactly_one_case(engine, paths, vault, home) -> None:
    seed_b4(paths, 3)
    go(engine, paths, vault, home)
    before = case_count(engine, "B4")
    seed_b4(paths, 1, first=20)
    go(engine, paths, vault, home)
    go(engine, paths, vault, home)
    assert case_count(engine, "B4") == before + 1
    assert len(rows(engine)) == 1


def test_b4_one_case_per_run_with_the_proposal(engine, paths, vault, home) -> None:
    seed_b4(paths, 2)
    go(engine, paths, vault, home)
    assert rows(engine) == [] and case_count(engine, "B4") == 2  # two runs: notes, not yet a card
    seed_b4(paths, 1, first=20)
    go(engine, paths, vault, home)
    (card,) = rows(engine)
    assert (card.state, card.proposal_kind, card.action, card.action_note) == ("your_call", "own_action", "queue_rewrite", WARNS)
    assert "Rewrite" in card.proposal_text and case_count(engine, "B4") == 3


def test_b8_one_case_per_run(engine, paths, vault, home) -> None:
    for i in range(3):
        seed_run(paths.root, str(10 + i), at=ago(days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    go(engine, paths, vault, home)
    go(engine, paths, vault, home)
    (card,) = rows(engine)
    assert card.kind == "B8" and card.action == "queue_rewrite" and "paths or the failure text" in card.proposal_text
    assert case_count(engine, "B8") == 3


def test_b3_one_case_per_run(engine, paths, vault, home) -> None:
    for i in range(10):  # B3 needs 10 fix rounds that had the note
        seed_run(paths.root, str(10 + i), at=ago(days=1), coder_had=[OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    seed_run(paths.root, "30", at=ago(days=1), coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=True)
    go(engine, paths, vault, home)
    go(engine, paths, vault, home)
    (card,) = [r for r in rows(engine) if r.kind == "B3"]
    assert card.action == "queue_rewrite" and case_count(engine, "B3") == 10


def test_b1_restated_one_case_per_run_and_a_ticket_draft(engine, paths, brain_dir, home) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {NOTE: ({"title": TITLE, "updated": "2026-11-01"}, f"# {TITLE}\n\nUse `PYTHONPATH=tests:$PYTHONPATH`.")})
    restate(v, paths, 3)
    go(engine, paths, v, home)
    go(engine, paths, v, home, now=NOW + timedelta(days=2))
    (card,) = rows(engine)
    assert card.proposal_kind == "ticket_draft" and card.state == "your_call" and case_count(engine, "B1") == 3
    assert NOTE in card.proposal_text and "100/1" in card.proposal_text and "Done when:" in card.proposal_text
    assert _draft_title(card.proposal_text) == "Fix the cause behind " + TITLE
    restate(v, paths, 4)  # a new run (103/1) shows it
    go(engine, paths, v, home)
    assert case_count(engine, "B1") == 4


def _env_setup(engine, paths, brain_dir, n=2, ticket=None):
    v = Vault(brain_dir).ensure()
    put_notes(v, {ENV_NOTE: ({"kind": "environment", "updated": "2026-12-01"}, f"# Agent plugin\n\nIf you see:\n\n{ENV_ERR}\n\nkeep `tests` on PYTHONPATH.")})
    sig = None
    for i in range(n):
        sig = _occur(engine, paths, 200 + i, 1, ENV_ERR)
    if ticket:
        from mifal import env_problems

        env_problems.set_ticket(engine, sig, ticket, NOW)
    return v


def test_b1_environment_one_case_per_run_and_a_draft_with_the_failure_text(engine, paths, brain_dir, home) -> None:
    v = _env_setup(engine, paths, brain_dir, n=3)
    go(engine, paths, v, home)
    go(engine, paths, v, home)
    (card,) = rows(engine)
    assert case_count(engine, "B1") == 3 and card.proposal_kind == "ticket_draft"
    assert "modulenotfounderror" in card.proposal_text.lower() and "200/1" in card.proposal_text


def test_b1_environment_with_an_open_fix_ticket_makes_no_second_draft(engine, paths, brain_dir, home) -> None:
    v = _env_setup(engine, paths, brain_dir, n=3, ticket=77)
    go(engine, paths, v, home)
    (card,) = rows(engine)
    assert card.proposal_kind == "none" and card.linked_ticket == 77 and "#77" in card.proposal_text and card.state == "new"


def test_b11_stays_a_note(engine, paths, brain_dir, home) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {ENV_NOTE: ({"kind": "flaky-test", "updated": "2026-12-20"}, "# A note\n\nSome words that stand alone here.")})
    for day in range(4):
        go(engine, paths, v, home, now=NOW + timedelta(hours=day))
    assert case_count(engine) == 1 and rows(engine) == []


def test_b5_one_measurement_is_a_card_and_an_open_card_is_only_updated(engine, paths, vault, home) -> None:
    for i in range(10):
        brain_step(paths.root, str(100 + i), [WARNS] if i < 5 else [])
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    (card,) = rows(engine)
    assert (card.kind, card.state, card.action, card.action_note) == ("B5", "your_call", "queue_rewrite", WARNS)
    assert "Narrow" in card.proposal_text and case_count(engine, "B5") == 1 and card.source == "rule"
    for i in range(5, 8):  # more steps carry the note: the share grows, the card is updated
        brain_step(paths.root, str(100 + i), [WARNS])
    age_brain_json(paths.root)
    go(engine, paths, vault, home, now=NOW + timedelta(days=1))
    (card,) = rows(engine)
    assert case_count(engine, "B5") == 1 and "%" in card.claim and json.loads(card.measure_json)["share"] > 0.5


def test_b7_one_measurement_is_a_card_naming_the_other_note(engine, paths, brain_dir, home) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, _twins(3))
    go(engine, paths, v, home)
    go(engine, paths, v, home)
    (card,) = rows(engine)
    assert card.kind == "B7" and card.state == "your_call" and case_count(engine, "B7") == 1
    assert (card.action, card.action_note) == ("queue_rewrite", f"repos/{R}/gotchas/one")  # the shorter one
    assert f"repos/{R}/gotchas/two" in card.proposal_text


def test_b10_one_measurement_is_a_card_with_a_ticket_draft_and_the_numbers(engine, paths, vault, home) -> None:
    for i in range(6):
        brain_step(paths.root, str(100 + i), [WARNS, OTHER], reason="filler", size=8000)
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    go(engine, paths, vault, home)
    (card,) = [r for r in rows(engine) if r.kind == "B10"]  # the two notes are in every step: B5 fires for them too
    assert card.kind == "B10" and card.proposal_kind == "ticket_draft" and "8000 bytes" in card.proposal_text
    assert case_count(engine, "B10") == 1


def _dismiss_all(engine) -> None:
    for r in rows(engine):
        if r.state != "closed":
            ch.dismiss(engine, r.id, NOW, "owner", "not now")


def test_a_dismissed_card_comes_back_with_three_new_runs_only(engine, paths, vault, home) -> None:
    seed_b4(paths, 3)
    go(engine, paths, vault, home)
    _dismiss_all(engine)
    for day in (1, 2):
        go(engine, paths, vault, home, now=NOW + timedelta(days=day))
    assert states(engine, "B4") == ["closed"]
    seed_b4(paths, 2, first=20)
    go(engine, paths, vault, home)
    assert states(engine, "B4") == ["closed"]  # two new runs: not enough
    seed_b4(paths, 1, first=30)
    _dismiss_all(engine)  # the same note's B5 card (made by the new steps) would take the one waiting card of the note
    go(engine, paths, vault, home)
    assert states(engine, "B4") == ["closed", "your_call"]


def test_a_dismissed_measured_card_comes_back_when_the_text_changed_or_the_share_grew(engine, paths, vault, home) -> None:
    for i in range(10):
        brain_step(paths.root, str(100 + i), [WARNS] if i < 4 else [])
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    _dismiss_all(engine)
    go(engine, paths, vault, home, now=NOW + timedelta(days=1))
    assert states(engine, "B5") == ["closed"]  # nothing changed
    for i in range(4, 6):  # 6 of 10: 1.5 times the share of 4 of 10
        brain_step(paths.root, str(100 + i), [WARNS])
    age_brain_json(paths.root)
    go(engine, paths, vault, home, now=NOW + timedelta(days=2))
    assert states(engine, "B5") == ["closed", "your_call"]
    # the text of the note changed
    _dismiss_all(engine)
    go(engine, paths, vault, home, now=NOW + timedelta(days=3))
    assert states(engine, "B5") == ["closed", "closed"]
    put_notes(vault, {WARNS: ({}, "# Alpha\n\nA different text, now with words that were not there.")})
    go(engine, paths, vault, home, now=NOW + timedelta(days=4))
    assert states(engine, "B5")[-1] == "your_call"


def test_one_note_that_matches_b4_b3_and_b8_gets_one_waiting_card(engine, paths, vault, home) -> None:
    seed_b4(paths, 3)  # B4: failed with the note in the prompt
    for i in range(3):  # B8: failed without it
        seed_run(paths.root, str(40 + i), at=ago(days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    for i in range(3):  # B3: the note was in the fix round, the check still failed
        seed_run(paths.root, str(50 + i), at=ago(days=1), coder_had=[OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    seed_run(paths.root, "60", at=ago(days=1), coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=True)
    go(engine, paths, vault, home)
    go(engine, paths, vault, home)
    cards = [r for r in rows(engine) if r.state != "closed"]
    assert [(r.kind, r.state) for r in cards] == [("B4", "your_call")]
    refs = {(e["type"], e["ref"]) for e in json.loads(cards[0].evidence_json)}
    assert ("run", "40/1") in refs and ("run", "50/1") in refs  # the other rules are its evidence
    assert any(e.kind == "evidence_added" for e in ch.events_of(engine, cards[0].id))


def test_the_priority_order() -> None:
    from mifal.runtime import challenger_brain as cb

    assert cb.PRIORITY == ("B4", "B3", "B8", "B1", "B7", "B5")


def test_off_nothing_runs_and_nothing_is_written(engine, paths, vault) -> None:
    from mifal.home import Home, home_dir

    seed_b4(paths, 3)
    assert go(engine, paths, vault, Home(home_dir())) == []
    assert rows(engine) == [] and case_count(engine) == 0


# ---- C: the draft fits the Triage form -------------------------------------------------------------------------------


def _draft_title(text: str) -> str:
    """A Python mirror of `draftOf` in web/src/features/challenger/lib.ts."""
    first = (re.split(r"(?<=[.!?])\s|\n", text)[0] or "").strip()
    return first if len(first) <= 90 else first[:89] + "…"


def test_a_draft_has_a_title_the_problem_the_runs_and_what_done_means() -> None:
    long_title = "Fix " + "a very long thing. " * 10
    text = proposals.ticket_draft_text(long_title, "It happened 3 times.", ["1/1", "2/1"], "it stops.")
    title, _, rest = text.partition("\n\n")
    assert _draft_title(text) == title and len(title) <= 90 and ". " not in title
    assert "Problem: It happened 3 times." in rest and "Runs:\n- 1/1\n- 2/1" in rest and "Done when: it stops." in rest


# ---- D: "Do it" ------------------------------------------------------------------------------------------------------


def _own_card(ctx, nid: str) -> int:
    d = ch.ChallengeDraft(
        target="brain", kind="B4", subject=nid, title="Does it mislead?", claim="It does.", proposal_kind="own_action",
        proposal_text="Queue it for a rewrite.", action="queue_rewrite", action_note=nid,
        evidence=[{"type": "note", "ref": nid, "fact": "x"}], source="rule",
    )
    res = ch.open_challenge(ctx.engine, RuntimePaths(ctx.project), d, NOW, home=ctx.project.home, note_exists=lambda _n: True, force_card=True)
    assert res.challenge_id is not None
    return res.challenge_id


def _queued(engine) -> list[BrainRecheck]:
    with Session(engine) as s:
        return list(s.exec(select(BrainRecheck)).all())


def test_do_it_runs_the_action_once_even_after_a_double_click_and_undo_takes_it_back(live) -> None:  # noqa: F811
    nid, vault = _live_note(live)
    ctx = ctx_of(live)
    cid = _own_card(ctx, nid)
    assert _queued(ctx.engine) == []  # nothing is written before the click
    first = live.post(f"{C}/{cid}/accept")
    assert first.status_code == 200, first.text
    assert first.json()["state"] == "applied" and first.json()["action"] == "queue_rewrite"
    second = live.post(f"{C}/{cid}/accept")
    assert second.status_code == 409
    assert len(_queued(ctx.engine)) == 1
    with Session(ctx.engine) as s:
        events = [e for e in s.exec(select(ChallengeEventRow)).all() if e.kind == ca.KIND]
    assert len(events) == 1 and json.loads(events[0].data_json)["by_owner"] is True
    assert ca.week_count(ctx.engine, datetime.now(timezone.utc)) == 0  # the owner's yes is not the Challenger's own action
    back = live.post(f"{C}/{cid}/undo")
    assert back.status_code == 200 and _queued(ctx.engine) == []


def test_a_refused_action_leaves_the_card_in_your_call_with_the_reason(live) -> None:  # noqa: F811
    nid, vault = _live_note(live)
    ctx = ctx_of(live)
    cid = _own_card(ctx, nid)
    with Session(ctx.engine) as s:
        s.add(BrainRecheck(note_id=nid, reason="x", queued_at=datetime.now(timezone.utc)))
        s.commit()
    r = live.post(f"{C}/{cid}/accept")
    assert r.status_code == 409 and "already waits for a re-check" in r.json()["detail"] and "next:" in r.json()["detail"]
    assert ch.get_challenge(ctx.engine, cid).state == "your_call"
    assert len(_queued(ctx.engine)) == 1


def test_do_it_does_not_count_against_the_weekly_limit(live) -> None:  # noqa: F811
    from mifal.home import load_global_settings, save_global_settings

    nid, vault = _live_note(live)
    ctx = ctx_of(live)
    settings = load_global_settings(ctx.project.home)
    settings.challenger.own_actions_per_week = 1
    save_global_settings(ctx.project.home, settings)
    cid = _own_card(ctx, nid)
    assert live.post(f"{C}/{cid}/accept").status_code == 200
    assert live.get(f"{C}/actions").json()["count"] == 0


def test_setting_change_accept_changes_no_setting(live) -> None:  # noqa: F811
    from mifal.home import load_global_settings

    ctx = ctx_of(live)
    features.set_feature(ctx.project.home, ch.TOGGLE, "on")
    before = load_global_settings(ctx.project.home).model_dump()
    d = draft(RuntimePaths(ctx.project), "S1", target="setup", kind="S1", proposal="setting_change")
    cid = ch.open_challenge(ctx.engine, RuntimePaths(ctx.project), d, NOW, home=ctx.project.home).challenge_id
    assert live.post(f"{C}/{cid}/accept").json()["state"] == "applied"
    assert load_global_settings(ctx.project.home).model_dump() == before


# ---- the schema: upgrade, downgrade, upgrade --------------------------------------------------------------------------

NEW_COLUMNS = ("source", "action", "action_note", "measure_json")


def _columns(engine) -> set[str]:
    with engine.begin() as conn:
        return {row[1] for row in conn.exec_driver_sql('PRAGMA table_info("challenges")')}


def test_the_four_columns_round_trip_and_keep_the_cards(engine, paths, home) -> None:
    from mifal.db import create_tables

    cid = ch.open_challenge(engine, paths, draft(paths, "a"), NOW, home=home).challenge_id
    assert set(NEW_COLUMNS) <= _columns(engine)
    with engine.begin() as conn:  # the downgrade: the rollback plan drops them, the card stays
        for name in NEW_COLUMNS:
            conn.exec_driver_sql(f'ALTER TABLE "challenges" DROP COLUMN "{name}"')
    assert not set(NEW_COLUMNS) & _columns(engine)
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT title, state, proposal_kind FROM challenges").all() == [("Why a?", "your_call", "ticket_draft")]
    create_tables(engine)  # the upgrade again: the columns come back with their defaults
    assert set(NEW_COLUMNS) <= _columns(engine)
    row = ch.get_challenge(engine, cid)
    assert (row.source, row.action, row.action_note, row.measure_json) == ("", "", "", "{}")


def test_measured_cards_are_rule_cards_and_count_toward_the_wait_limit(engine, paths, home) -> None:
    for i in range(5):
        d = draft(paths, subject=f"n{i}", target="brain", kind="B5", run_ref=f"measure:B5:n{i}", measure={"share": 0.5})
        res = ch.open_measured(engine, paths, d, NOW, home=home, note_exists=lambda _n: True)
        assert res.outcome == "card"
    got = rows(engine)
    assert {r.source for r in got} == {"rule"}
    assert sorted(r.state for r in got) == ["new", "new", "your_call", "your_call", "your_call"]
