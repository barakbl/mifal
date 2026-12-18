"""The track record's two offers (#1033, docs/manager.md, "Learning"): the demotion offer, the harness review with its
three options, the stored briefs and the eval snapshots. A fake clock, the fake GitHub, no sleep, no agent."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from manager_evals import snapshot_problems
from manager_helpers import Spy, decision, stub_ports
from sqlmodel import Session, select
from test_manager_agent import events, go, switch_on, waiting
from test_manager_detect import Clock, ctx  # noqa: F401  (fixture)
from test_manager_learning import REPO, lctx, options as learn_options, pick, quick_actions, raw_entries  # noqa: F401
from test_manager_ledger import decided, rows

from mifal.db import SuggestionRow
from mifal.github.fake import FakeGitHub
from mifal.runtime.manager import agent, apply, learn, ledger, store, track
from mifal.settings import load_manager, load_repo_settings, save_repo_settings

DAY = timedelta(days=1)


@pytest.fixture
def tctx(lctx):  # noqa: F811
    """`lctx` with `resume` automatic and a fake GitHub on the runtime."""
    switch_on(lctx.project, levels={"resume": "auto", "retry_scratch": "suggest"})
    lctx.runtime.ports = stub_ports(Spy(), github=FakeGitHub())
    return lctx


def now_of(c):
    return c.runtime.manager_clock()


def mark(c, eid, *, outcome, chosen="resume", source="auto", agreed=True, at=None, applied=True):
    """Settle the ledger row of a decision the way the ledger would have."""
    with Session(c.engine) as s:
        row = s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == eid)).one()
        row.chosen, row.source, row.agreed, row.outcome = chosen, source, agreed, outcome
        row.person = None if source == "auto" else "owner"
        row.outcome_reason = f"{outcome} for the test"
        if applied:
            row.applied_action, row.applied_at = chosen, (at or ledger._dt(row.at)).isoformat()  # noqa: SLF001
        s.add(row)
        s.commit()


def auto_failure(c, n, *, days_ago=1, outcome="failed", kind="run_failed", action="resume"):
    at = now_of(c) - days_ago * DAY
    eid = decided(c, key=f"auto-{n}", kind=kind, ticket=n, at=at, prompt_sha=f"auto-{n}",
                  options=[{"action": action, "params": {}, "label": action, "why": "x"}])
    mark(c, eid, outcome=outcome, chosen=action, at=at)
    return eid


def items(c, prefix):
    return [p for p in store.list_problems(c.engine) if p.key.startswith(prefix)]


# ---- the demotion offer ----------------------------------------------------------------------------


def test_one_failure_raises_nothing_and_two_in_30_days_raise_the_offer_once(tctx):
    auto_failure(tctx, 1)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0
    auto_failure(tctx, 2, outcome="undone")
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 1
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0  # idempotent
    (item,) = items(tctx, "track:demote:")
    assert item.kind == "track_record" and item.state == "waiting_owner"
    assert item.summary == "Stop doing resume automatically for run_failed?"
    data = store.data_of(store.get_event(tctx.engine, item.last_decision_id))
    assert [o["action"] for o in data["options"]] == ["demote"]
    assert "failed for the test" in data["analysis"] and "undone for the test" in data["analysis"]
    assert item.key.endswith(f":{max(r.id for r in rows(tctx.engine))}")  # the newest case is in the key
    assert load_repo_settings(tctx.project).manager.levels["resume"] == "auto"  # the manager changed no level


def test_failures_older_than_30_days_or_of_a_suggested_action_do_not_count(tctx):
    auto_failure(tctx, 1, days_ago=31)
    auto_failure(tctx, 2, days_ago=40)
    auto_failure(tctx, 3, days_ago=1, action="retry_scratch")
    auto_failure(tctx, 4, days_ago=2, action="retry_scratch")  # retry_scratch is `suggest`: nothing to take back
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0


def test_approve_sets_suggest_and_undo_puts_auto_back(tctx):
    auto_failure(tctx, 1)
    auto_failure(tctx, 2)
    track.raise_offers(tctx.runtime, now_of(tctx))
    (item,) = items(tctx, "track:demote:")
    message = go(apply.demote(tctx, item.key))
    assert "suggestion" in message
    assert load_repo_settings(tctx.project).manager.levels["resume"] == "suggest"
    assert store.get_problem(tctx.engine, item.key).state == "resolved"
    (choice,) = events(tctx.engine, "owner_choice", item.key)
    assert store.data_of(choice)["undo"]["undoable"] is True
    assert any("track_record" in e for e in raw_entries())  # a brain feedback entry, like every choice
    go(apply.undo_event(tctx, choice.id))
    assert load_repo_settings(tctx.project).manager.levels["resume"] == "auto"
    assert load_manager(tctx.project).levels["resume"] == "auto"
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0  # the same cases do not raise it again


def test_dismiss_holds_until_a_newer_failure(tctx):
    auto_failure(tctx, 1, days_ago=3)
    auto_failure(tctx, 2, days_ago=2)
    track.raise_offers(tctx.runtime, now_of(tctx))
    (first,) = items(tctx, "track:demote:")
    apply.dismiss(tctx, first.key)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0
    auto_failure(tctx, 3, days_ago=0)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 1
    keys = {p.key for p in items(tctx, "track:demote:")}
    assert len(keys) == 2 and first.key in keys


def test_a_promotion_after_the_failures_starts_the_count_again(tctx):
    auto_failure(tctx, 1, days_ago=3)
    auto_failure(tctx, 2, days_ago=2)
    store.add_event(tctx.engine, "owner_choice", "Owner made resume automatic", at=now_of(tctx) - DAY,
                    data={"promoted": True, "promoted_action": "resume", "kind": "run_failed"})
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0
    auto_failure(tctx, 3, days_ago=0)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0  # one since the promotion
    auto_failure(tctx, 4, days_ago=0, outcome="undone")
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 1


def test_demote_refuses_what_is_not_an_offer_or_not_automatic_any_more(tctx):
    key = waiting(tctx, key="plain", options=learn_options())
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.demote(tctx, key))
    assert exc.value.status == 409
    auto_failure(tctx, 1)
    auto_failure(tctx, 2)
    track.raise_offers(tctx.runtime, now_of(tctx))
    (item,) = items(tctx, "track:demote:")
    switch_on(tctx.project, levels={"resume": "suggest"})
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.demote(tctx, item.key))
    assert exc.value.status == 409 and "not automatic" in exc.value.message


def test_the_api_demotes(client, tctx):
    auto_failure(tctx, 1)
    auto_failure(tctx, 2)
    track.raise_offers(tctx.runtime, now_of(tctx))
    (item,) = items(tctx, "track:demote:")
    got = client.post(f"/api/repos/test/manager/problems/{item.key}/demote")
    assert got.status_code == 200, got.text
    assert load_repo_settings(tctx.project).manager.levels["resume"] == "suggest"
    assert client.post(f"/api/repos/test/manager/problems/{item.key}/demote").status_code == 409


def test_an_offer_is_never_made_automatic_and_never_decided_by_the_model(tctx):
    auto_failure(tctx, 1)
    auto_failure(tctx, 2)
    track.raise_offers(tctx.runtime, now_of(tctx))
    (item,) = items(tctx, "track:demote:")
    assert learn.promotion_for(tctx, item) is None
    assert go(agent.decide_pending(tctx.runtime)) == 0
    assert tctx.runtime.ports.agents.calls == []


# ---- promotion ------------------------------------------------------------------------------------


def test_promotion_is_not_offered_when_one_of_the_three_picks_failed(tctx):
    switch_on(tctx.project)  # every action suggest
    keys = [pick(tctx, n) for n in (1, 2, 3)]
    row = store.get_problem(tctx.engine, waiting(tctx, key="next", ticket=9, options=learn_options()))
    assert learn.promotion_for(tctx, row) is not None
    picked = store.get_problem(tctx.engine, keys[1])
    with Session(tctx.engine) as s:
        s.add(SuggestionRow(at=now_of(tctx).isoformat(), kind="run_failed", problem_key=keys[1],
                            decision_event_id=picked.last_decision_id, outcome="failed", applied_action="resume"))
        s.commit()
    assert learn.promotion_for(tctx, row) is None


# ---- the harness review ----------------------------------------------------------------------------


def overruled_case(c, n, *, sha="p1", kind="run_failed", days_ago=0, outcome="worked", dismissed=False):
    at = now_of(c) - days_ago * DAY - timedelta(minutes=60 - n)
    eid = decided(c, key=f"rev-{sha}-{n}", kind=kind, ticket=n, at=at, prompt_sha=sha)
    if dismissed:
        ledger.on_dismissed(c.engine, eid, at, "inbox", "owner")
    else:
        mark(c, eid, outcome=outcome, chosen="retry_scratch", source="inbox", agreed=False, at=at)
    return eid


def taken_case(c, n, *, sha="p1", outcome="worked", days_ago=0):
    at = now_of(c) - days_ago * DAY - timedelta(minutes=60 - n)
    eid = decided(c, key=f"rev-{sha}-{n}", ticket=n, at=at, prompt_sha=sha)
    mark(c, eid, outcome=outcome, chosen="resume", source="inbox", agreed=True, at=at)
    return eid


def reviews(c):
    return items(c, "track:review:")


def test_two_overrules_raise_nothing_and_three_in_a_row_raise_a_review(tctx):
    overruled_case(tctx, 1)
    overruled_case(tctx, 2)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0
    overruled_case(tctx, 3, dismissed=True)  # a dismissal is an overrule
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 1
    (item,) = reviews(tctx)
    assert item.key == "track:review:run_failed:p1" and item.kind == "track_record" and item.state == "waiting_owner"
    data = store.data_of(store.get_event(tctx.engine, item.last_decision_id))
    assert "3 times in a row" in data["analysis"]
    assert "Recommended: resume" in data["analysis"] and "Chosen: retry_scratch by owner" in data["analysis"]
    assert "Outcome: worked" in data["analysis"] and "run_failed on #1" in data["analysis"]
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0


def test_a_taken_recommendation_breaks_the_row(tctx):
    overruled_case(tctx, 1)
    overruled_case(tctx, 2)
    taken_case(tctx, 3)
    overruled_case(tctx, 4)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0


def test_three_applied_recommendations_that_failed_or_were_undone_raise_a_review(tctx):
    taken_case(tctx, 1, outcome="failed")
    taken_case(tctx, 2, outcome="undone")
    taken_case(tctx, 3, outcome="worked")
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0
    taken_case(tctx, 4, outcome="failed")
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 1
    assert "failed or was undone 3 times in 30 days" in store.data_of(store.get_event(tctx.engine, reviews(tctx)[0].last_decision_id))["analysis"]


def test_old_misses_do_not_count(tctx):
    for n in (1, 2, 3):
        taken_case(tctx, n, outcome="failed", days_ago=31)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0


def test_a_dismissed_review_is_never_raised_again_and_a_new_prompt_counts_afresh(tctx):
    for n in (1, 2, 3):
        overruled_case(tctx, n)
    track.raise_offers(tctx.runtime, now_of(tctx))
    apply.dismiss(tctx, reviews(tctx)[0].key)
    overruled_case(tctx, 4)
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0
    overruled_case(tctx, 5, sha="p2")
    overruled_case(tctx, 6, sha="p2")
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 0  # the new prompt has two
    overruled_case(tctx, 7, sha="p2")
    assert track.raise_offers(tctx.runtime, now_of(tctx)) == 1
    assert {p.key for p in reviews(tctx)} == {"track:review:run_failed:p1", "track:review:run_failed:p2"}


def option_names(c, item):
    return [o["action"] for o in store.data_of(store.get_event(c.engine, item.last_decision_id))["options"]]


def raise_review(c):
    for n in (1, 2, 3):
        overruled_case(c, n)
    track.raise_offers(c.runtime, now_of(c))
    return reviews(c)[0]


def test_the_options_follow_the_repo_and_the_setting(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    (tctx.project.agents_dir / track.AGENT_FILE).unlink()  # the seeded copy: none of its own
    item = raise_review(tctx)
    assert option_names(tctx, item) == ["teach_repo", "report_mifal"]  # no own copy of the prompt
    for_item = {o["action"]: o for o in store.data_of(store.get_event(tctx.engine, item.last_decision_id))["options"]}
    assert for_item["report_mifal"]["params"]["title"] == "Manager: recommendations for run_failed miss"


def test_a_repo_with_its_own_prompt_offers_the_ticket(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    assert (tctx.project.agents_dir / track.AGENT_FILE).is_file()  # init copies the seed: it is the repo's own
    item = raise_review(tctx)
    assert option_names(tctx, item) == ["teach_repo", "open_ticket", "report_mifal"]


def test_report_misses_false_hides_the_report(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    settings = load_repo_settings(tctx.project)
    save_repo_settings(tctx.project, settings.model_copy(update={"manager": settings.manager.model_copy(update={"report_misses": False})}))
    assert "report_mifal" not in option_names(tctx, raise_review(tctx))


def test_in_mifals_own_repo_the_two_ticket_options_are_one(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: True)
    item = raise_review(tctx)
    assert option_names(tctx, item) == ["teach_repo", "open_ticket"]


def test_teach_this_repo_writes_the_cases_to_the_brain(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    item = raise_review(tctx)
    go(apply.apply_option(tctx, item.key, 0))
    lesson = [e for e in raw_entries() if "recommendations for run_failed problems missed" in e]
    assert lesson and "Recommended: resume" in lesson[0] and "How the owner handles run_failed" in lesson[0]
    assert tctx.woken  # the librarian was woken
    assert store.get_problem(tctx.engine, item.key).state == "resolved"


def test_fix_the_prompt_opens_a_ticket_with_cases_and_snapshots(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    assert (tctx.project.agents_dir / track.AGENT_FILE).is_file()  # init copies the seed: it is the repo's own
    for n in (1, 2, 3):
        eid = overruled_case(tctx, n)
        assert track.write_brief(tctx.engine, tctx.project, eid, f"brief of case {n}")
    track.raise_offers(tctx.runtime, now_of(tctx))
    item = reviews(tctx)[0]
    go(apply.apply_option(tctx, item.key, 1))
    issue = tctx.runtime.ports.github.list_open_issues()[0]
    assert issue.title == "Manager: recommendations for run_failed miss"
    assert "## Cases" in issue.body and "Recommended: resume" in issue.body
    assert "<details>" in issue.body and "brief of case 1" in issue.body and "retry_scratch" in issue.body


def test_report_sends_nothing_until_the_click_and_what_it_sends_is_redacted(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    for n in (1, 2, 3):
        eid = overruled_case(tctx, n)
        track.write_brief(tctx.engine, tctx.project, eid, f"brief with {secret}")
    track.raise_offers(tctx.runtime, now_of(tctx))
    item = reviews(tctx)[0]
    github = tctx.runtime.ports.github
    assert github._state.calls == []  # noqa: SLF001
    assert github._state.outside_issues == [] and github.list_open_issues() == []  # noqa: SLF001
    data = store.data_of(store.get_event(tctx.engine, item.last_decision_id))
    assert secret not in json.dumps(data)  # the text shown is redacted
    assert "The issue that \"Report to mifal\" would open" in data["analysis"]
    index = option_names(tctx, item).index("report_mifal")
    go(apply.apply_option(tctx, item.key, index))
    (sent,) = github._state.outside_issues  # noqa: SLF001
    assert sent["repo"] == "barakbl/mifal" and sent["title"] == "Manager: recommendations for run_failed miss"
    assert secret not in sent["body"]
    assert github.list_open_issues() == []  # nothing went to this repo


def test_report_is_refused_when_the_setting_was_turned_off_after_the_item_was_raised(tctx, monkeypatch):
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    item = raise_review(tctx)
    index = option_names(tctx, item).index("report_mifal")
    settings = load_repo_settings(tctx.project)
    save_repo_settings(tctx.project, settings.model_copy(update={"manager": settings.manager.model_copy(update={"report_misses": False})}))
    with pytest.raises(apply.ApplyError) as err:
        go(apply.apply_option(tctx, item.key, index))
    assert err.value.status == 409
    assert tctx.runtime.ports.github._state.outside_issues == []  # noqa: SLF001


def test_a_chat_cannot_run_a_track_only_action_on_another_problem(tctx):
    key = waiting(tctx)
    with pytest.raises(apply.ApplyError) as err:
        go(apply.apply_action(tctx, key, "report_mifal", {"title": "t", "body": "b"}, "x"))
    assert err.value.status == 409


def test_a_settled_review_survives_the_prune_and_is_not_raised_again(tctx):
    item = raise_review(tctx)
    apply.dismiss(tctx, item.key)
    store.prune(tctx.engine, now_of(tctx) + timedelta(days=100))
    assert store.get_problem(tctx.engine, item.key) is not None
    assert track.raise_offers(tctx.runtime, now_of(tctx) + timedelta(days=100)) == 0


def test_the_option_set_is_not_offered_to_the_board_manager(tctx):
    from mifal.runtime.manager import actions

    assert set(actions.TRACK_ONLY) == {
        "demote", "teach_repo", "report_mifal", "keep_review_model", "review_back_to_sonnet", "ask_again_later",
    }
    assert all(name in actions.ACTIONS for name in actions.TRACK_ONLY)


# ---- briefs and snapshots --------------------------------------------------------------------------


def test_a_decision_stores_its_redacted_brief_and_the_row_takes_it_along(tctx):
    eid = decided(tctx, key="b1", ticket=1)
    row = rows(tctx.engine)[0]
    assert track.write_brief(tctx.engine, tctx.project, eid, "the brief")
    assert track.brief_path(tctx.project, row.id).read_text(encoding="utf-8") == "the brief"
    assert track.brief_path(tctx.project, row.id).parent.as_posix().endswith(".mifal/runtime/manager/briefs")
    ledger.sweep(tctx.engine, now_of(tctx) + timedelta(days=ledger.RETENTION_DAYS_LEDGER + 10), tctx.project)
    assert rows(tctx.engine) == []
    assert not track.brief_path(tctx.project, row.id).exists()


def test_the_agent_keeps_the_brief_it_decided_on(tctx):
    tctx.runtime.ports = stub_ports(Spy(lambda req: decision()))
    store.upsert_problem(tctx.engine, agent.detect.Problem(key="live", kind="run_failed", ticket=None, summary="boom"), now_of(tctx))
    assert go(agent.decide(tctx.runtime, "live")) == "decided"
    (row,) = rows(tctx.engine)
    brief = track.read_brief(tctx.project, row.id)
    assert brief and "boom" in brief


def test_snapshot_cases_have_the_shape_and_the_size_limit(tctx, tmp_path):
    good = overruled_case(tctx, 1, outcome="worked")
    bad = taken_case(tctx, 2, outcome="failed")
    nothing = overruled_case(tctx, 3, outcome="failed")  # the chosen option failed: no expectation to state
    for eid, text in ((good, "brief good"), (bad, "brief bad " * 1000), (nothing, "brief none")):
        track.write_brief(tctx.engine, tctx.project, eid, text)
    cases = track.snapshot_cases(tctx.engine, tctx.project, "run_failed")
    assert len(cases) == 2
    by_expected = {c["brief"][:10]: c["expected"] for c in cases}
    assert by_expected["brief good"] == {"recommended_action": "retry_scratch", "must_not": []}
    assert by_expected["brief bad "] == {"recommended_action": None, "must_not": ["resume"]}
    block = track.snapshots_block(cases, limit=1500)
    assert block.startswith("<details>") and "more not shown" in block and len(block) < 2500
    files = track.export_snapshots(tctx.engine, tctx.project, "run_failed", None, tmp_path)
    assert len(files) == 2
    for path in files:
        case = json.loads(path.read_text(encoding="utf-8"))
        assert set(case) == {"kind", "brief", "expected"} and snapshot_problems(case) == []


def test_snapshot_problems_names_what_is_wrong():
    assert snapshot_problems({"kind": "k", "brief": "b", "expected": {"recommended_action": "wait", "must_not": []}}) == []
    assert snapshot_problems([]) == ["not an object"]
    assert "no brief" in snapshot_problems({"kind": "k", "expected": {"recommended_action": "w", "must_not": []}})
    assert snapshot_problems({"kind": "k", "brief": "b", "expected": {"recommended_action": None, "must_not": []}}) \
        == ["a case needs a recommended_action or a must_not"]


def test_a_fake_agent_decides_an_exported_snapshot(tctx, tmp_path):
    """The snapshot run's path with a fake agent: the stored brief goes to the agent as it is."""
    eid = overruled_case(tctx, 1, outcome="worked")
    track.write_brief(tctx.engine, tctx.project, eid, "the stored brief")
    (path,) = track.export_snapshots(tctx.engine, tctx.project, "run_failed", None, tmp_path)
    case = json.loads(path.read_text(encoding="utf-8"))
    spy = Spy(lambda req: decision(recommended=1))
    tctx.runtime.ports = stub_ports(spy)
    import mifal.runtime.manager.agent as agent_mod

    original = agent_mod.build_brief
    agent_mod.build_brief = lambda rt, row, redactor=None: case["brief"]
    try:
        store.upsert_problem(tctx.engine, agent_mod.detect.Problem(key="snap", kind=case["kind"], ticket=None, summary="s"), now_of(tctx))
        assert go(agent_mod.decide(tctx.runtime, "snap")) == "decided"
    finally:
        agent_mod.build_brief = original
    assert "the stored brief" in spy.calls[0].prompt
    data = store.data_of(store.get_event(tctx.engine, store.get_problem(tctx.engine, "snap").last_decision_id))
    assert data["options"][data["recommended"]]["action"] == case["expected"]["recommended_action"] == "retry_scratch"

