"""The manager's own actions (#412, docs/manager.md, "Actions, levels and safety"): the levels, the 2-tries rule, Pause
and "never mid-flight". A stub runtime for the rules, a real failed run for the whole path. A fake clock; no sleep."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from manager_helpers import Spy, decision
from test_manager_agent import (
    Clock, events, failed_ticket, failing_harness, go, state_of, switch_on, the_problem, waiting,
)
from test_manager_detect import ctx  # noqa: F401  (fixture)

from mifal.runtime.manager import agent, apply, auto, levels, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.schemas import ManagerDecision, RepoSettings
from mifal.schemas.settings import ManagerSettings
from mifal.settings import load_repo_settings, save_repo_settings


class AutoRuntime:
    """What `auto.maybe_auto` and the actions ask of a runtime."""

    def __init__(self, ctx) -> None:
        self.engine, self.project, self.bus = ctx.engine, ctx.project, ctx.bus
        self.repo_key = "test"
        self.manager_ctx = None
        self.manager_clock = Clock()
        self.usage_limit = SimpleNamespace(active=lambda: self.limited)
        self.limited = False
        self.active: dict[int, object] = {}
        self.stages: set[int] = set()
        self.calls: list[tuple] = []
        self.ports = SimpleNamespace(github=None, git=None)
        self.runtime = self
        self.index = SimpleNamespace(latest_for_issue=lambda n: None)

    def _active_run(self, n):
        return self.active.get(n)

    def merge_stage_active(self, n) -> bool:
        return n in self.stages

    async def retry_issue(self, n, mode, **kw):
        self.calls.append(("retry", n, mode))
        return SimpleNamespace(seq=len(self.calls) + 1, status="queued")

    async def send_back(self, n, note, model=None, effort=None):
        self.calls.append(("send_back", n, note))
        return SimpleNamespace(seq=len(self.calls) + 1, status="queued")


def stub(ctx, levels_=None, paused=False):
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(
        enabled=True, paused=paused, levels=levels_ or {})))
    rt = AutoRuntime(ctx)
    return rt


def actions_of(engine, key):
    return events(engine, "action", key)


# ---- the levels ----------------------------------------------------------------------------------


def test_the_defaults_are_auto_for_seven_actions_and_suggest_for_the_rest():
    s = ManagerSettings()
    auto_names = {"resume", "send_back", "answer_environment_retry", "rerun_failed_jobs", "retry_merge", "stop_processes", "note_sibling"}  # pause_run and replan (#829) stay on suggest
    from mifal.schemas import ACTION_NAMES

    for name in ACTION_NAMES:
        assert levels.level_of(s, name) == ("auto" if name in auto_names else "suggest"), name
    assert not any(levels.level_of(s, n) == "off" for n in ACTION_NAMES)


def test_the_risky_actions_are_never_auto_unless_the_owner_says_so():
    assert all(levels.level_of(ManagerSettings(), n) != "auto" for n in levels.NEVER_AUTO_UNLESS_EXPLICIT)
    s = ManagerSettings(levels={"close_issue": "auto"})
    assert levels.level_of(s, "close_issue") == "auto" and levels.risky_auto(s) == ["close_issue"]
    assert levels.risky_auto(ManagerSettings()) == []


def test_levels_name_real_actions_only():
    with pytest.raises(ValueError):
        ManagerSettings(levels={"drop_database": "auto"})
    with pytest.raises(ValueError):
        ManagerSettings(levels={"resume": "always"})  # type: ignore[dict-item]


def test_pause_and_levels_survive_a_save(ctx):
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(paused=True, levels={"park": "off"})))
    got = load_repo_settings(ctx.project).manager
    assert got.paused is True and got.levels == {"park": "off"} and got.enabled is None


def test_an_auto_recommendation_is_applied_logged_and_shown_with_undo(ctx):
    rt = stub(ctx)
    key = waiting(ctx, ticket=3)
    assert go(auto.maybe_auto(rt, key)) is True
    assert rt.calls == [("retry", 3, "resume")]
    (event,) = actions_of(ctx.engine, key)
    data = store.data_of(event)
    assert event.text.startswith("Manager did: Resume the run") and data["auto"] is True and data["action"] == "resume"
    assert data["undo"]["undoable"] is True and data["undo"]["ticket"] == 3
    assert state_of(ctx.engine, key) == "handling" and store.get_problem(ctx.engine, key).auto_actions == 1


def test_a_suggest_recommendation_is_only_a_button(ctx):
    rt = stub(ctx, {"resume": "suggest"})
    key = waiting(ctx, ticket=3)
    assert go(auto.maybe_auto(rt, key)) is False
    assert rt.calls == [] and not actions_of(ctx.engine, key) and state_of(ctx.engine, key) == "waiting_owner"


def test_an_action_that_cannot_be_undone_says_so_in_its_event(ctx):
    rt = stub(ctx)
    key = waiting(ctx, ticket=3, kind="environment", options=[
        {"action": "answer_environment_retry", "params": {}, "label": "Retry", "why": "x"},
        {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}])

    async def answer(n, req, **kw):
        rt.calls.append(("answer", n))

    rt.answer_review = answer
    assert go(auto.maybe_auto(rt, key)) is True
    (event,) = actions_of(ctx.engine, key)
    assert "It cannot be undone" in event.text and store.data_of(event)["undo"]["undoable"] is False


def test_an_action_that_fails_leaves_the_suggestion(ctx):
    rt = stub(ctx)

    async def refuse(n, mode, **kw):
        from mifal.runtime.engine import MoveRefused

        raise MoveRefused("run_active", "busy")

    rt.retry_issue = refuse
    key = waiting(ctx, ticket=3)
    assert go(auto.maybe_auto(rt, key)) is False
    assert state_of(ctx.engine, key) == "waiting_owner" and not actions_of(ctx.engine, key)
    assert store.data_of(events(ctx.engine, "error", key)[-1])["auto_failed"] is True
    assert store.get_problem(ctx.engine, key).auto_actions == 0


# ---- the safety rules ----------------------------------------------------------------------------


def test_after_two_automatic_actions_on_a_cause_the_third_decision_is_a_suggestion(ctx):
    rt = stub(ctx)
    key = waiting(ctx, ticket=3)
    for _ in range(2):
        assert go(auto.maybe_auto(rt, key)) is True
        store.set_state(ctx.engine, key, "waiting_owner")  # decided again, the cause is still there
    assert go(auto.maybe_auto(rt, key)) is False
    assert len(rt.calls) == 2 and len(actions_of(ctx.engine, key)) == 2 and state_of(ctx.engine, key) == "waiting_owner"


def test_nothing_is_automatic_while_paused_and_it_is_again_after(ctx):
    rt = stub(ctx, paused=True)
    key = waiting(ctx, ticket=3)
    assert go(auto.maybe_auto(rt, key)) is False and rt.calls == []
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=True, paused=False)))
    assert go(auto.maybe_auto(rt, key)) is True


@pytest.mark.parametrize("what", ["run", "stage", "limit"])
def test_nothing_is_automatic_in_flight_or_during_the_usage_limit(ctx, what):
    rt = stub(ctx)
    key = waiting(ctx, ticket=3)
    if what == "run":
        rt.active[3] = object()
    elif what == "stage":
        rt.stages.add(3)
    else:
        rt.limited = True
    assert go(auto.maybe_auto(rt, key)) is False and rt.calls == [] and not actions_of(ctx.engine, key)
    assert auto.mid_flight(rt, 3) is not None
    rt.active.clear(), rt.stages.clear()
    rt.limited = False
    assert go(auto.maybe_auto(rt, key)) is True  # the same decision goes through once nothing is in flight


def test_an_answer_action_may_run_while_the_run_waits_for_the_owner(ctx):
    rt = stub(ctx)
    rt.active[3] = SimpleNamespace(status="waiting")
    assert auto.mid_flight(rt, 3, "answer_environment_retry") is None
    assert auto.mid_flight(rt, 3, "resume") is not None
    rt.active[3] = SimpleNamespace(status="running")
    assert auto.mid_flight(rt, 3, "answer_environment_retry") is not None


def test_a_real_waiting_run_does_not_block_the_auto_environment_retry(tmp_path):
    from mifal.runtime.runindex import save_record

    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        record = h.rt.index.latest_for_issue(n)
        record.status = "waiting"
        save_record(h.paths, record)
        assert auto.mid_flight(h.rt, n, "answer_environment_retry") is None
        assert auto.mid_flight(h.rt, n, "resume") is not None

    go(main())


def test_a_risky_action_is_applied_by_itself_only_when_the_owner_set_it(ctx):
    rt = stub(ctx)

    async def cancel(n):
        rt.calls.append(("cancel", n))
        return SimpleNamespace(seq=1)

    rt.cancel_issue = cancel
    opts = [{"action": "cancel_run", "params": {}, "label": "Cancel", "why": "x"},
            {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}]
    key = waiting(ctx, ticket=3, options=opts)
    assert go(auto.maybe_auto(rt, key)) is False and rt.calls == []
    rt = stub(ctx, {"cancel_run": "auto"})
    rt.cancel_issue = cancel
    assert go(auto.maybe_auto(rt, key)) is True and rt.calls == [("cancel", 3)]


# ---- off: never offered --------------------------------------------------------------------------


def test_an_off_action_is_taken_out_of_the_decision_even_when_the_agent_returns_it(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        await failed_ticket(h)
        switch_on(h.project, levels={"resume": "off"})
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        assert await agent.decide_pending(h.rt) == 1
        event = store.get_event(h.engine, store.get_problem(h.engine, key).last_decision_id)
        data = store.data_of(event)
        assert [o["action"] for o in data["options"]] == ["retry_scratch"]
        assert data["recommended"] == 0 and data["recommended_dropped"] is True
        assert state_of(h.engine, key) == "waiting_owner" and not events(h.engine, "action", key)  # nothing applied
        assert "`resume`" not in spy.calls[0].prompt and "`retry_scratch`" in spy.calls[0].prompt
        await h.rt.stop()

    go(main())


def test_a_decision_with_nothing_left_keeps_the_plain_item(tmp_path):
    only_off = decision(options=[
        {"action": "resume", "params": {}, "label": "Resume", "why": "x"},
        {"action": "retry_scratch", "params": {}, "label": "Back", "why": "x"}])

    async def main():
        h, c, spy, _ = failing_harness(tmp_path, reply=lambda req: only_off)
        await failed_ticket(h)
        switch_on(h.project, levels={"resume": "off", "retry_scratch": "off"})
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        assert await agent.decide_pending(h.rt) == 0
        assert state_of(h.engine, key) == "open" and not events(h.engine, "action", key)
        await h.rt.stop()

    go(main())


def test_the_owner_cannot_apply_an_off_action_either(ctx):
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=True, levels={"resume": "off"})))
    key = waiting(ctx, ticket=3)
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(ctx, key, 0))
    assert exc.value.status == 409 and "turned off" in exc.value.message


# ---- the whole path on a real failed run ---------------------------------------------------------


def test_a_failed_run_is_resumed_by_the_manager_and_undo_cancels_the_new_run(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()  # the new run stays queued
        switch_on(h.project, levels={})
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        assert await agent.decide_pending(h.rt) == 1
        (event,) = events(h.engine, "action", key)
        assert h.rt.index.latest_for_issue(n).seq == 2 and h.rt.index.latest_for_issue(n).status == "queued"
        assert state_of(h.engine, key) == "handling" and spy.models == [agent.SONNET]
        message = await apply.undo_event(c, event.id)
        assert "Cancelled run 2" in message and h.rt.index.latest_for_issue(n).status == "cancelled"
        (undo,) = events(h.engine, "undo", key)
        assert store.data_of(undo)["of"] == event.id and store.data_of(store.get_event(h.engine, event.id))["undone"] == undo.id
        row = store.get_problem(h.engine, key)
        assert row.state == "open" and row.auto_actions >= levels.MAX_AUTO_PER_CAUSE  # an Undo buys no new tries
        with pytest.raises(apply.ApplyError) as exc:
            await apply.undo_event(c, event.id)
        assert exc.value.status == 409

    go(main())


def test_a_decision_is_still_a_valid_schema_with_the_new_names():
    ManagerDecision.model_validate(decision())
    with pytest.raises(ValueError):
        ManagerDecision.model_validate(decision(options=[
            {"action": "retry_env", "params": {}, "label": "x", "why": ""},
            {"action": "send_back", "params": {}, "label": "y", "why": ""}]))
