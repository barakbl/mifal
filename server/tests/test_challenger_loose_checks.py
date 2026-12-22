"""Three loose checks around the Challenger (#1320): the stand-up applies "accept/dismiss #N" only when a person tells mifal
to, an evidence reference cannot leave the runs folder, and adopting a look on a waiting rule card moves the next card up.
No clock, no sleeps."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlmodel import Session

from test_challenger_brain import NOW, engine, home, paths  # noqa: F401  (fixtures)
from test_challenger_cards_act import draft, rows

from mifal import challenges as ch
from mifal.db import ChallengeRow
from mifal.runtime.daily import DailyService
from mifal.schemas.daily import ChallengeAnswerOut

# ---- 1. the stand-up ----------------------------------------------------------------------------------------------


def _said(messages: list[str], action: str, cid: int = 5, reason: str = "") -> str | None:
    report = SimpleNamespace(kind="agent_report", text="", speaker="", data={"challenges": [cid]})
    entries = [report] + [SimpleNamespace(kind="user", text=m, speaker="dana", data={}) for m in messages]
    stub = SimpleNamespace(_transcript=lambda live: entries)
    return DailyService._said_by(stub, None, ChallengeAnswerOut(id=cid, action=action, reason=reason))


REASON = "too little data"
TABLE = [
    (["accept #5"], True, False),
    (["yes, accept #5"], True, False),
    (["I accept #5"], True, False),
    (["accept #4 and #5"], True, False),
    (["accept #4, #5"], True, False),
    (["don't accept #5"], False, False),
    (["don’t accept #5"], False, False),
    (["do not accept #5"], False, False),
    (["I would not accept #5"], False, False),
    (["should we accept #5?"], False, False),
    (["why dismiss #5?"], False, False),
    ([f"dismiss #5: {REASON}"], False, True),
    ([f"don't accept #5, dismiss #5: {REASON}"], False, True),
    (["accept #5", "no, don't accept #5"], False, False),
    (["accept #55"], False, False),
]


@pytest.mark.parametrize(("messages", "accepts", "dismisses"), TABLE)
def test_the_standup_applies_an_answer_only_when_a_person_tells_mifal_to(messages, accepts, dismisses) -> None:
    assert (_said(messages, "accept") is not None) is accepts
    assert (_said(messages, "dismiss", reason=REASON) is not None) is dismisses


def test_a_dismissal_needs_its_reason_in_the_message() -> None:
    assert _said(["dismiss #5"], "dismiss", reason=REASON) is None


# ---- 2. the evidence gate -----------------------------------------------------------------------------------------


def _gate(engine, paths, ref: str, kind: str = "run") -> str | None:
    return ch.check_evidence(engine, paths, [{"type": kind, "ref": ref}], lambda _r: True)


def test_a_reference_that_climbs_out_of_the_runs_folder_does_not_exist(engine, paths) -> None:
    paths.run_dir("T", 1).mkdir(parents=True)
    paths.step_dir("T", 1, "s").mkdir(parents=True)
    paths.run_dir("x", 1).mkdir(parents=True)
    (paths.root / "1").mkdir(exist_ok=True)
    for ref, kind in [("T/1/../..", "step"), ("../x/1", "run"), ("../1", "run"), ("T/1/a/b", "step"), ("T/1/../s", "step"),
                      ("T/1/a\\b", "step"), ("./1", "run"), ("T/1/.", "step")]:
        assert _gate(engine, paths, ref, kind) == f"the {kind} {ref} does not exist", ref


def test_a_real_run_and_step_and_a_name_ticket_pass(engine, paths) -> None:
    paths.run_dir("5", 2).mkdir(parents=True)
    paths.step_dir("5", 2, "03-coder").mkdir(parents=True)
    paths.run_dir("repo-run", 1).mkdir(parents=True)
    assert _gate(engine, paths, "5/2") is None
    assert _gate(engine, paths, "5/2/03-coder", "step") is None
    assert _gate(engine, paths, "repo-run/1") is None


# ---- 3. a freed waiting place -------------------------------------------------------------------------------------


def test_adopting_a_look_on_a_waiting_rule_card_moves_the_next_card_up(engine, paths, home) -> None:
    ids = [ch.open_challenge(engine, paths, draft(paths, f"s{i}"), NOW, home=home).challenge_id for i in range(4)]
    assert [r.state for r in rows(engine)] == ["your_call"] * ch.RULE_WAIT_MAX + ["new"]
    with Session(engine) as s:  # a waiting rule card that has no proposal (yet)
        row = s.get(ChallengeRow, ids[0])
        row.proposal_kind, row.proposal_text = "none", ""
        s.add(row)
        s.commit()
    assert ch.adopt_proposal(engine, ids[0], NOW, "challenger", kind="ticket_draft", text="T\n\nP")
    by_id = {r.id: r for r in rows(engine)}
    assert by_id[ids[0]].source == "look" and by_id[ids[3]].state == "your_call"


def test_a_refused_adoption_moves_no_card(engine, paths, home) -> None:
    for i in range(4):
        ch.open_challenge(engine, paths, draft(paths, f"s{i}"), NOW, home=home)
    before = [(r.id, r.state) for r in rows(engine)]
    first = before[0][0]
    assert ch.adopt_proposal(engine, first, NOW, "challenger", kind="ticket_draft", text="x") is False  # it has a proposal
    assert ch.adopt_proposal(engine, first, NOW, "challenger", kind="none", text="x") is False
    assert [(r.id, r.state) for r in rows(engine)] == before
