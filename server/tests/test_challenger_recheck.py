"""The Challenger checks a card's claim again (#1447): a case that turns untrue stops counting, a card under the card rule
closes itself as `not_proven`, Accept checks first, the tickets list their runs and findings, the clean-up runs once. Made-up
runs, a fixed clock, no sleeps, no model."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from api_helpers import R as API, ctx_of
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_challenger_runs import CLOCK, NOW, after, engine, finding, home, paths, record, seed, step  # noqa: F401

from mifal import challenger_texts, challenges
from mifal.db import ChallengeCaseRow, ChallengeEffectRow, ChallengeEventRow, ChallengeRow, SettingRow
from mifal.runtime import challenger_proposals as proposals
from mifal.runtime import challenger_recheck as rc
from mifal.runtime import challenger_tickets as tickets
from mifal.runtime import finding_outcomes, scorecard
from mifal.runtime.paths import VERDICT_JSON, RuntimePaths

C = f"{API}/challenges"


def write_verdict(paths, ticket: str, severities: list[str], name: str = "code-review") -> None:
    d = paths.step_dir(ticket, 1, f"01-{name}")
    d.mkdir(parents=True, exist_ok=True)
    findings = [{"severity": sv, "summary": f"Finding {i} of {ticket}", "file": f"a{i}.py", "line": i + 1} for i, sv in enumerate(severities)]
    (d / VERDICT_JSON).write_text(json.dumps({"verdict": "request_changes", "summary": "s", "findings": findings}))


def delivered(paths, engine, ticket: str, severities=("should_fix", "should_fix"), name: str = "Code review") -> dict:
    """A run that was delivered with serious findings of `name` still open (one review round, so none is fixed)."""
    rec = record(ticket=ticket, steps=[step(1, "reviewer", name)])
    write_verdict(paths, ticket, list(severities), name.lower().replace(" ", "-"))
    finding_outcomes.record_run(engine, paths, rec)
    return seed(paths, engine, rec)


def r5_cards(paths, engine, home, tickets_: list[str], name: str = "Code review") -> None:
    for t in tickets_:
        after(paths, engine, home, delivered(paths, engine, t, name=name))


def card_rows(engine, kind: str = "R5") -> list[ChallengeRow]:
    with Session(engine) as s:
        return [r for r in s.exec(select(ChallengeRow).order_by(ChallengeRow.id)).all() if r.kind == kind]


def case_ids(engine, card_id: int | None) -> list[str]:
    with Session(engine) as s:
        return [c.run_ref for c in s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.challenge_id == card_id)
                                           .order_by(ChallengeCaseRow.id)).all()]


def events(engine, card_id: int, kind: str) -> list[ChallengeEventRow]:
    return [e for e in challenges.events_of(engine, card_id) if e.kind == kind]


def ctx_of_run(paths, engine, home) -> rc.Ctx:
    return rc.Ctx(engine, paths, home, CLOCK)


# ---- a case that turns untrue --------------------------------------------------------------------------------------


def test_a_case_that_turns_untrue_stops_counting_and_a_card_that_holds_stays(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202", "203", "204"])
    (card,) = card_rows(engine)
    assert card.state == "your_call" and len(case_ids(engine, card.id)) == 4
    # a check of a card that still holds writes nothing
    seen = (challenges.get_challenge(engine, card.id).updated_at, len(challenges.events_of(engine, card.id)))
    assert rc.recheck_card(ctx_of_run(paths, engine, home), card.id).status == "same"
    assert (challenges.get_challenge(engine, card.id).updated_at, len(challenges.events_of(engine, card.id))) == seen
    # the reviewer's findings of run 201 are not open any more: the scorecard changes, the case is computed again
    write_verdict(paths, "201", [])
    scorecard.make(paths, engine, "201", 1)
    assert case_ids(engine, card.id) == ["202/1", "203/1", "204/1"]
    (dropped,) = events(engine, card.id, "case_dropped")
    assert dropped.why == rc.REASON["R5"] and json.loads(dropped.data_json)["run"] == "201/1"
    now = challenges.get_challenge(engine, card.id)
    assert now.state == "your_call" and now.outcome is None
    assert "201/1" not in now.proposal_text and "202/1" in now.proposal_text


def test_a_card_under_the_card_rule_closes_as_not_proven_with_one_plain_sentence(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202", "203"])
    (card,) = card_rows(engine)
    write_verdict(paths, "201", [])
    scorecard.make(paths, engine, "201", 1)
    row = challenges.get_challenge(engine, card.id)
    assert (row.state, row.outcome) == ("closed", "not_proven")
    why = challenges.closing_sentence(engine, card.id)
    assert why.startswith("1 of its 3 cases are no longer true") and "The 2 that are left are too few for a card" in why
    assert not challenger_texts.FORBIDDEN.search(why)
    assert case_ids(engine, None) == ["202/1", "203/1"]  # the true cases may count for a new card
    # a third true run makes a new card
    after(paths, engine, home, delivered(paths, engine, "204"))
    (old, new) = card_rows(engine)
    assert old.state == "closed" and new.state == "your_call" and sorted(case_ids(engine, new.id)) == ["202/1", "203/1", "204/1"]


def test_cards_nobody_may_touch_stay_as_they_are(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202", "203"])
    r5_cards(paths, engine, home, ["301", "302", "303"], name="Spec review")
    accepted, dismissed = card_rows(engine)
    challenges.accept(engine, accepted.id, CLOCK, "user:ann")
    challenges.dismiss(engine, dismissed.id, CLOCK, "user:ann", "already decided")
    for t, name in (("201", "code-review"), ("301", "spec-review")):
        write_verdict(paths, t, [], name)
        scorecard.make(paths, engine, t, 1)
    for card in (accepted, dismissed):
        assert not challenges.recheckable(engine, challenges.get_challenge(engine, card.id))
        assert len(case_ids(engine, card.id)) == 3 and not events(engine, card.id, "case_dropped")
    assert challenges.get_challenge(engine, accepted.id).state == "applied"
    assert challenges.get_challenge(engine, dismissed.id).outcome == "dismissed"


def test_a_look_a_card_about_the_owner_and_a_second_look_are_never_checked(engine):
    def card(source: str, target: str = "run") -> ChallengeRow:  # noqa: RET504
        with Session(engine) as s:
            row = ChallengeRow(target=target, kind="R5", subject=source + target, pattern_key=source + target, title="t", state="your_call",
                               source=source, proposal_kind="ticket_draft", created_at="x", updated_at="x")
            s.add(row)
            s.commit()
            s.refresh(row)
            rid, subject = row.id, row.subject
            s.add(ChallengeCaseRow(kind="R5", subject=subject, target=target, run_ref="1/1", at="x", challenge_id=rid))
            s.commit()
        return challenges.get_challenge(engine, rid)

    assert challenges.recheckable(engine, card("rule"))
    assert not challenges.recheckable(engine, card("look"))
    assert not challenges.recheckable(engine, card("owner", "owner"))
    second = card("rule", "setup")
    challenges.add_event(engine, second.id, CLOCK, "look", "challenger", "again", {"second": True})
    assert not challenges.recheckable(engine, challenges.get_challenge(engine, second.id))


def test_missing_data_is_unknown_and_counts_as_true(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202", "203", "204"])
    (card,) = card_rows(engine)
    (paths.step_dir("201", 1, "01-code-review") / VERDICT_JSON).unlink()  # an old run folder without its verdict file
    scorecard.make(paths, engine, "201", 1)
    paths.run_json("202", 1).unlink()  # a run folder without run.json
    assert rc.recheck_card(ctx_of_run(paths, engine, home), card.id).status == "same"
    assert len(case_ids(engine, card.id)) == 4 and not events(engine, card.id, "case_dropped")


def test_an_unchanged_scorecard_does_not_start_a_check(paths, engine, home, monkeypatch):
    r5_cards(paths, engine, home, ["201", "202", "203"])
    called = []
    monkeypatch.setattr(rc, "recheck_run", lambda *a, **k: called.append(a))
    scorecard.make(paths, engine, "201", 1)
    assert called == []
    write_verdict(paths, "201", [])
    scorecard.make(paths, engine, "201", 1)
    assert len(called) == 1


def test_an_off_toggle_checks_nothing(paths, engine, home):
    from mifal import features

    r5_cards(paths, engine, home, ["201", "202", "203"])
    (card,) = card_rows(engine)
    features.set_feature(home, challenges.TOGGLE, "off")
    write_verdict(paths, "201", [])
    scorecard.make(paths, engine, "201", 1)
    assert len(case_ids(engine, card.id)) == 3
    rc.before_accept(ctx_of_run(paths, engine, home), card.id)  # does nothing


# ---- a loose case --------------------------------------------------------------------------------------------------


def test_a_loose_case_that_is_untrue_is_dropped_so_it_cannot_help_a_card(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202"])
    assert card_rows(engine) == [] and len(case_ids(engine, None)) == 2
    write_verdict(paths, "201", [])
    scorecard.make(paths, engine, "201", 1)
    assert case_ids(engine, None) == ["202/1"]
    r5_cards(paths, engine, home, ["203"])  # 2 true cases only: no card
    assert card_rows(engine) == []


# ---- accept checks first -------------------------------------------------------------------------------------------


def _live_card(live, tickets_: list[str]):
    from mifal import features

    ctx = ctx_of(live)
    features.set_feature(ctx.project.home, challenges.TOGGLE, "on")
    paths, engine = RuntimePaths(ctx.project), ctx.engine
    r5_cards(paths, engine, ctx.project.home, tickets_)
    (card,) = card_rows(engine)
    return ctx, paths, engine, card


def test_accept_on_a_claim_that_is_gone_creates_nothing_and_says_why(live):
    ctx, paths, engine, card = _live_card(live, ["201", "202", "203"])
    write_verdict(paths, "201", [])  # the files changed; no scorecard was rebuilt yet
    r = live.post(f"{C}/{card.id}/accept")
    assert r.status_code == 409 and r.json()["reason"] == "claim_gone"
    detail = r.json()["detail"]
    assert detail.startswith(f"error: challenge {card.id} no longer holds: ") and "next: nothing was created; see mifal challenger show" in detail
    row = challenges.get_challenge(engine, card.id)
    assert (row.state, row.outcome) == ("closed", "not_proven")
    assert not [e for e in challenges.events_of(engine, card.id) if e.to_state == "applied"]
    with Session(engine) as s:
        assert s.exec(select(ChallengeEffectRow)).all() == []


def test_accept_goes_on_with_the_corrected_text_when_only_some_cases_were_dropped(live):
    ctx, paths, engine, card = _live_card(live, ["201", "202", "203", "204"])
    write_verdict(paths, "201", [])
    r = live.post(f"{C}/{card.id}/accept")
    assert r.status_code == 200 and r.json()["state"] == "applied"
    assert "201/1" not in r.json()["proposal_text"] and "204/1" in r.json()["proposal_text"]


def test_check_returns_the_fresh_card_and_a_look_card_comes_back_unchanged(live):
    ctx, paths, engine, card = _live_card(live, ["201", "202", "203", "204"])
    write_verdict(paths, "201", [])
    got = live.post(f"{C}/{card.id}/check")
    assert got.status_code == 200 and "201/1" not in got.json()["proposal_text"] and got.json()["state"] == "your_call"
    with Session(engine) as s:
        look = ChallengeRow(target="run", kind="R5", subject="look", pattern_key="look", title="t", state="your_call", source="look",
                            proposal_kind="ticket_draft", proposal_text="text", created_at="x", updated_at="x")
        s.add(look)
        s.commit()
        s.refresh(look)
    same = live.post(f"{C}/{look.id}/check")
    assert same.status_code == 200 and same.json()["proposal_text"] == "text"
    write_verdict(paths, "202", [])
    write_verdict(paths, "203", [])
    gone = live.post(f"{C}/{card.id}/check")
    assert gone.status_code == 409 and gone.json()["reason"] == "claim_gone"
    assert live.post(f"{C}/{card.id}/check").json()["reason"] == "challenge_refused"  # now it is closed
    assert live.post(f"{C}/999/check").status_code == 404


# ---- the tickets ---------------------------------------------------------------------------------------------------


def test_a_ticket_of_a_card_with_twelve_cases_lists_ten_and_two_more():
    text = proposals.ticket_draft_text("Fix it", "It happened.", [f"{n}/1" for n in range(12)], "it stops.")
    assert text.count("\n- ") == 11 and "- 9/1" in text and "- 10/1" not in text and "- and 2 more" in text
    assert text.rstrip().endswith("No model and no person has checked it.")
    assert proposals.with_runs(text, ["1/1"]).count("\n- ") == 1


def test_r5_counts_blocking_and_should_fix_and_does_not_tune_the_reviewer(paths, engine, home):
    for t, severities in (("201", ("blocking", "should_fix")), ("202", ("should_fix",)), ("203", ("should_fix",))):
        rec = record(ticket=t, steps=[step(1, "reviewer", "Code review")])
        write_verdict(paths, t, list(severities))
        finding_outcomes.record_run(engine, paths, rec)
        after(paths, engine, home, seed(paths, engine, rec))
    (card,) = card_rows(engine)
    assert "4 serious finding(s) of Code review still open: 1 blocking, 3 should-fix" in card.claim
    assert "mifal delivers with should-fix findings when the review rounds are used up" in card.proposal_text
    assert "Tune the reviewer" not in card.proposal_text and "agent file" not in card.proposal_text
    assert card.proposal_text.index("blocking a0.py:1") < card.proposal_text.index("should-fix a0.py:1")
    assert "- 201/1" in card.proposal_text and "Finding 0 of 202" in card.proposal_text
    assert "1 of them blocking and 3 should-fix" in challenger_texts.plain_of(card, {})["summary"]


def test_r4_names_the_findings_and_both_rounds(paths, engine, home):
    steps = [step(1, "reviewer", "Code review"), step(2, "coder", "Coder"), step(3, "reviewer", "Code review")]
    for t in ("201", "202", "203"):
        rec = record(ticket=t, steps=steps)
        for sid in ("01-code-review", "03-code-review"):
            d = paths.step_dir(t, 1, sid)
            d.mkdir(parents=True, exist_ok=True)
            (d / VERDICT_JSON).write_text(json.dumps({"verdict": "request_changes", "summary": "s", "findings": [
                {"severity": "should_fix", "summary": "The cap is not applied", "file": "a.py", "line": 3}]}))
        finding_outcomes.record_run(engine, paths, rec)
        after(paths, engine, home, seed(paths, engine, rec))
    (card,) = card_rows(engine, "R4")
    assert "Find out why the fix was partial" in card.proposal_text and "Tune the reviewer" not in card.proposal_text
    assert "raised in round 1 and again in round 2" in card.proposal_text and "a.py:3" in card.proposal_text
    assert "reviewer only repeated itself" in card.ugly


def test_an_at_name_in_a_finding_pings_nobody():
    row = type("F", (), dict(severity="blocking", file="a.py", line=1, round=1, summary="ask @someone about it"))()
    assert "@someone" not in tickets._finding_line("R5", row)  # noqa: SLF001


# ---- the clean-up --------------------------------------------------------------------------------------------------


def test_the_clean_up_closes_stale_cards_once_and_a_second_run_changes_nothing(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202", "203"])
    r5_cards(paths, engine, home, ["301", "302", "303", "304"], name="Spec review")
    stale, holds = card_rows(engine)
    # the files change behind the cards' back: no scorecard was rebuilt
    write_verdict(paths, "201", [])
    write_verdict(paths, "301", [], "spec-review")
    assert rc.clean_up(ctx_of_run(paths, engine, home)) == (1, 0)
    assert challenges.get_challenge(engine, stale.id).outcome == "not_proven"
    assert challenges.get_challenge(engine, holds.id).state == "your_call" and len(case_ids(engine, holds.id)) == 3
    snapshot = _snapshot(engine)
    assert rc.clean_up(ctx_of_run(paths, engine, home)) == (0, 0)
    assert _snapshot(engine) == snapshot
    assert not [c for c in card_rows(engine) if c.id not in (stale.id, holds.id)]  # it never opens a card


def _snapshot(engine):
    with Session(engine) as s:
        return (
            [(r.id, r.state, r.outcome, r.updated_at, r.claim, r.proposal_text) for r in s.exec(select(ChallengeRow)).all()],
            [(e.id, e.kind) for e in s.exec(select(ChallengeEventRow)).all()],
            [(c.id, c.challenge_id) for c in s.exec(select(ChallengeCaseRow)).all()],
        )


def test_the_clean_up_goes_through_new_cards_before_waiting_ones(paths, engine, home):
    r5_cards(paths, engine, home, ["201", "202", "203"])
    (card,) = card_rows(engine)
    with Session(engine) as s:
        row = s.get(ChallengeRow, card.id)
        row.state = "new"
        s.add(row)
        s.commit()
    write_verdict(paths, "201", [])
    last = challenges.events_of(engine, card.id)[-1].id
    rc.clean_up(ctx_of_run(paths, engine, home))
    assert challenges.attention_cards(engine) == []  # a stale card never reached the Inbox on its way out
    assert not [e for e in challenges.events_of(engine, card.id) if e.id > last and e.to_state == "your_call"]
    assert challenges.get_challenge(engine, card.id).outcome == "not_proven"


def test_the_engine_clean_up_is_marked_per_findings_version(live):
    import asyncio

    from mifal.runtime import findings_backfill
    from mifal.settings import get_setting

    ctx = ctx_of(live)
    from mifal import features

    features.set_feature(ctx.project.home, challenges.TOGGLE, "on")
    rt = ctx.runtime
    asyncio.run(rt._challenger_clean_up())  # noqa: SLF001 - the findings recount is not done yet: nothing is marked
    if not findings_backfill.is_done(rt):
        assert get_setting(ctx.engine, "challenger_recheck", None) is None
        from mifal.settings import set_setting

        set_setting(ctx.engine, findings_backfill.SETTING_KEY, {"done": True, "version": findings_backfill.VERSION})
    asyncio.run(rt._challenger_clean_up())  # noqa: SLF001
    assert get_setting(ctx.engine, "challenger_recheck", None) == {"done": True, "findings_version": findings_backfill.VERSION}


# ---- old cards, trimmed cards, missing run files (#1447 review) -----------------------------------------------------


def _hand_card(engine, kind: str, text: str, refs: list[str]) -> int:
    with Session(engine) as s:
        row = ChallengeRow(target="brain", kind=kind, subject="n", pattern_key=f"{kind}:n", title="t", claim="old claim", state="your_call",
                           source="rule", proposal_kind="ticket_draft", proposal_text=text, created_at="x", updated_at="x")
        s.add(row)
        s.commit()
        s.refresh(row)
        rid = row.id
        for i, ref in enumerate(refs):
            s.add(ChallengeCaseRow(kind=kind, subject="n", target="brain", run_ref=ref, at=(NOW - timedelta(days=i)).isoformat(), challenge_id=rid))
        s.commit()
    return rid


def test_an_old_open_card_gets_the_rule_line_once_and_a_second_refresh_writes_nothing(engine):
    old = "Look at n\n\nProblem: p\n\nRuns: none: the numbers above are over many steps\n\nDone when: d"
    for kind in ("B10", "R6", "B1"):
        rid = _hand_card(engine, kind, old, ["1/1", "2/1", "3/1"] if kind != "B10" else ["measure:B10"])
        assert tickets.refresh(engine, rid)
        text = challenges.get_challenge(engine, rid).proposal_text
        assert text.endswith(proposals.RULE_LINE) and text.count(proposals.RULE_LINE) == 1
        if kind == "B10":
            assert "Runs: none" in text  # its Runs section is left alone
        assert not tickets.refresh(engine, rid)


def test_a_trimmed_card_takes_its_claim_and_ticket_text_from_the_draft_that_still_holds(engine):
    rid = _hand_card(engine, "R6", "Fix\n\nProblem: old\n\nRuns:\n- 1/1\n\nDone when: d", ["1/1", "2/1", "3/1", "4/1"])
    ids = [c.id for c in challenges.cases_of(engine, rid)]
    fresh = challenges.ChallengeDraft(target="run", kind="R6", subject="n", title="t", claim="Run 4/1 failed.",
                                      proposal_text="Fix\n\nProblem: Run 4/1 failed.\n\nRuns:\n- 4/1\n\nDone when: d")
    res = challenges.settle_cases(engine, rid, {ids[0]: "gone"}, CLOCK, {ids[3]: fresh})
    assert res.status == "trimmed"
    row = challenges.get_challenge(engine, rid)
    assert row.claim == "Run 4/1 failed." and "Problem: Run 4/1 failed." in row.proposal_text


def test_a_case_whose_run_file_is_missing_is_unknown_not_gone(paths, engine, home, monkeypatch):
    rec = record(ticket="501", steps=[step(1, "reviewer", "Code review")])
    seed(paths, engine, rec)
    monkeypatch.setattr(rc, "_brain", lambda _ctx: __import__("types").SimpleNamespace(known={"n"}, vault=None, repo="r"))
    monkeypatch.setattr(rc.challenger_brain, "_impact_drafts", lambda *a, **k: [])
    ctx = ctx_of_run(paths, engine, home)
    case = ChallengeCaseRow(id=1, kind="B4", subject="n", target="brain", run_ref="501/1", at=NOW.isoformat())
    assert rc._impact_check(ctx, case, 30, [case]) == rc.REASON["B4"]  # the run is there and the rule no longer says it
    paths.run_json("501", 1).unlink()
    ctx = ctx_of_run(paths, engine, home)
    assert rc._impact_check(ctx, case, 30, [case]) is None
    # B3: one unreadable run of the note makes every case of it unknown
    rec2 = record(ticket="502", steps=[step(1, "reviewer", "Code review")])
    seed(paths, engine, rec2)
    b3 = ChallengeCaseRow(id=2, kind="B3", subject="n", target="brain", run_ref="502/1", at=NOW.isoformat())
    other = ChallengeCaseRow(id=3, kind="B3", subject="n", target="brain", run_ref="501/1", at=NOW.isoformat())
    assert rc._impact_check(ctx, b3, 30, [b3, other]) is None


def test_recheck_run_judges_the_whole_card_so_a_trimmed_r6_card_loses_the_dropped_run_from_its_text(paths, engine, home, monkeypatch):
    rid = _hand_card(engine, "R6", "Fix\n\nProblem: Run 1/1 failed.\n\nRuns:\n- 1/1\n\nDone when: d", ["1/1", "2/1", "3/1", "4/1"])
    ids = {c.run_ref: c.id for c in challenges.cases_of(engine, rid)}
    fresh = challenges.ChallengeDraft(target="run", kind="R6", subject="n", title="t", claim="Run 4/1 failed.",
                                      proposal_text="Fix\n\nProblem: Run 4/1 failed.\n\nRuns:\n- 4/1\n\nDone when: d")

    def judge(ctx, cases):  # a real judge fills ctx.fresh for the cases that still hold, whichever cases it is given
        ctx.fresh[ids["4/1"]] = fresh
        return {c.id: "resumed" for c in cases if c.run_ref == "1/1"}

    monkeypatch.setattr(rc, "judge", judge)
    assert rc.recheck_run(engine, paths, "1", 1, CLOCK, home) == 1
    row = challenges.get_challenge(engine, rid)
    assert row.claim == "Run 4/1 failed." and "1/1" not in row.proposal_text.split("Runs:")[0]
    assert case_ids(engine, rid) == ["2/1", "3/1", "4/1"]
