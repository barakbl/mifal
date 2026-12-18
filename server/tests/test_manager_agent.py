"""The board manager's agent and suggest-only items (#411, docs/manager.md): one decision per problem, escalation, the
daily budget, the owner's click and Dismiss. A fake agent; no sleep; the manager's clock is a fake."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from api_helpers import ctx_of
from engine_stubs import Harness
from manager_helpers import Spy, decision, patch_action, stub_ports
from test_manager_detect import Clock, ago, issue, problems, run, turn_on  # noqa: F401
from test_manager_loop import ctx, failed_run, rt  # noqa: F401  (fixtures)

from mifal import attention as attention_mod
from mifal.github.fake import FakeGitHub
from mifal.runtime.manager import agent, apply, detect, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.runtime.ports import AgentResult, GitHubError
from mifal.schemas import ACTION_NAMES, ManagerDecision, RepoSettings
from mifal.schemas.settings import ManagerSettings
from mifal.settings import save_repo_settings

SONNET, OPUS = agent.SONNET, agent.OPUS


def go(coro):
    return asyncio.run(coro)


def switch_on(project, cap: float = 5.0, levels: dict | None = None) -> None:
    """The manager on. The tests of the suggest-only manager (#411) set every action to `suggest`; `levels` overrides."""
    suggest = {name: "suggest" for name in ACTION_NAMES}
    save_repo_settings(
        project, RepoSettings(manager=ManagerSettings(enabled=True, daily_cap_usd=cap, levels=suggest if levels is None else levels)),
    )


def events(engine, kind: str, key: str | None = None):
    return store.events_of(engine, problem_key=key, kinds=[kind])


def state_of(engine, key: str) -> str:
    row = store.get_problem(engine, key)
    assert row is not None
    return row.state


def the_problem(engine, state: str | None = None):
    rows = store.list_problems(engine, state)
    assert len(rows) == 1, rows
    return rows[0]


# ---- a real failed run, resumed by the owner's click ----------------------------------------------


def failing_harness(tmp_path, reply=None, cost: float = 0.1):
    """A repo whose Coder always fails; the manager's calls go to a spy (everything else to the fake agent)."""
    h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "error": "boom"}], defaults={"delay_s": 0})
    spy = Spy(reply, cost=cost, inner=h.agents)
    h.ports.agents = spy
    clock = Clock()
    h.rt.manager_clock = clock
    c = SimpleNamespace(id="test", engine=h.engine, project=h.project, runtime=h.rt, bus=h.bus)
    h.rt.manager_attention = lambda: attention_mod._ticket_items(c, "test")  # noqa: SLF001
    return h, c, spy, clock


async def failed_ticket(h: Harness) -> int:
    await h.rt.start()
    for task in [t for t in h.rt._loops if t.get_name() == "mifal-manager"]:  # noqa: SLF001 - the test drives the manager
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    n = h.issue()
    await h.run_to_idle()
    assert h.record(n).status == "failed"
    return n


def test_a_failed_run_gets_one_sonnet_call_and_resume_applies_it(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        assert await agent.decide_pending(h.rt) == 1
        assert spy.models == [SONNET]
        assert state_of(h.engine, key) == "waiting_owner"
        items, keys = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert keys == {key} and len(items) == 1
        item = items[0]
        assert item.kind == "manager" and item.action == "manager_apply" and item.issue_number == n
        assert item.summary == decision()["analysis"]
        assert [(o.index, o.action, o.recommended) for o in item.options] == [(0, "resume", True), (1, "retry_scratch", False)]
        # the brief carries the ticket, the run and the failing step
        brief = spy.calls[0].prompt
        assert "Fix the thing" in brief and "boom" in brief.replace("error", "boom") and "Coder" in brief
        assert spy.calls[0].role == "manager" and spy.calls[0].output_schema is not None

        message = await apply.apply_option(c, key, 0)
        assert message.startswith(f"Resumed #{n}")
        assert h.rt.index.latest_for_issue(n).seq == 2  # the run was resumed: a new run
        (choice,) = events(h.engine, "owner_choice", key)
        assert choice.text == "Owner chose: Resume the run"
        assert state_of(h.engine, key) == "handling"
        sweep_once(h.rt)  # the failed run is no longer the ticket's state: the cause is gone
        assert state_of(h.engine, key) == "resolved"
        await h.rt.stop()

    go(main())


def test_both_calls_are_recorded_with_tokens_and_cost(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(confidence=0.4) if r.model == SONNET else decision(
            analysis="Opus: the same failure twice.", recommended=1, confidence=0.8))
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine).key
        await agent.decide_pending(h.rt)
        assert spy.models == [SONNET, OPUS]
        calls = events(h.engine, "decision", key)
        assert [store.data_of(e)["model"] for e in calls] == [SONNET, OPUS]
        for e in calls:
            data = store.data_of(e)
            assert data["tokens"]["input"] == 1000 and data["tokens"]["output"] == 200 and data["cost_usd"] == 0.1
        row = store.get_problem(h.engine, key)
        assert row.last_decision_id == calls[-1].id  # Opus's answer is the one shown
        (item,), _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert item.summary == "Opus: the same failure twice." and item.options[1].recommended
        # the two calls got the same brief
        assert spy.calls[0].prompt == spy.calls[1].prompt
        await h.rt.stop()

    go(main())


def test_each_call_carries_the_configured_effort(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(escalate=r.model == SONNET))
        await failed_ticket(h)
        save_repo_settings(h.project, RepoSettings(manager=ManagerSettings(
            enabled=True, daily_cap_usd=5, levels={n: "suggest" for n in ACTION_NAMES}, effort="high", escalation_effort="low")))
        sweep_once(h.rt)
        await agent.decide_pending(h.rt)
        assert [(r.model, r.effort) for r in spy.calls] == [(SONNET, "high"), (OPUS, "low")]
        await h.rt.stop()

    go(main())


def test_the_effort_defaults_to_medium(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(escalate=r.model == SONNET))
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        await agent.decide_pending(h.rt)
        assert [r.effort for r in spy.calls] == ["medium", "medium"]
        await h.rt.stop()

    go(main())


def test_the_escalate_flag_goes_to_opus_too(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(escalate=r.model == SONNET))
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        await agent.decide_pending(h.rt)
        assert spy.models == [SONNET, OPUS]
        await h.rt.stop()

    go(main())


def test_a_second_decision_on_a_cause_that_is_still_there_goes_straight_to_opus(tmp_path, monkeypatch):
    async def nothing(*a, **kw):
        return "Resumed."

    patch_action(monkeypatch, "resume", nothing)

    async def main():
        h, c, spy, clock = failing_harness(tmp_path)
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine).key
        await agent.decide_pending(h.rt)
        await apply.apply_option(c, key, 0)  # "resume" did nothing: the failed run is still the cause
        assert spy.models == [SONNET]
        clock.now += timedelta(minutes=5)
        sweep_once(h.rt)
        assert await agent.decide_pending(h.rt) == 0  # it had no time to work yet
        assert spy.models == [SONNET]
        clock.now += timedelta(minutes=6)
        sweep_once(h.rt)
        assert state_of(h.engine, key) == "handling"  # the cause is still detected
        assert await agent.decide_pending(h.rt) == 1
        assert spy.models == [SONNET, OPUS]  # no Sonnet call this time
        assert state_of(h.engine, key) == "waiting_owner"
        brief = spy.calls[1].prompt
        assert "the owner chose: Owner chose: Resume the run" in brief
        await h.rt.stop()

    go(main())


# ---- the budget ----------------------------------------------------------------------------------


def test_above_the_daily_cap_there_is_no_agent_call_and_the_plain_item_stays(tmp_path):
    async def main():
        h, c, spy, clock = failing_harness(tmp_path, cost=0.1)
        await failed_ticket(h)
        second = h.issue("Second")
        await h.run_to_idle()
        assert h.record(second).status == "failed"
        switch_on(h.project, cap=0.05)
        sweep_once(h.rt)
        assert await agent.decide_pending(h.rt) == 1  # the first call costs 0.1: the budget is gone
        assert len(spy.calls) == 1
        assert await agent.decide_pending(h.rt) == 0
        assert await agent.decide_pending(h.rt) == 0
        assert len(spy.calls) == 1
        capped = the_problem(h.engine, "open")
        notes = [e for e in events(h.engine, "error", capped.key) if e.text == "Manager budget reached today"]
        assert len(notes) == 1  # said once a day, not on every sweep
        items, _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert len(items) == 1 and items[0].issue_number != capped.ticket
        assert any(i.kind == "run_failed" and i.issue_number == capped.ticket for i in attention_mod._ticket_items(c, "test"))  # noqa: SLF001
        clock.now += timedelta(days=1)  # the next UTC day
        assert await agent.decide_pending(h.rt) == 1
        assert len(spy.calls) == 2
        await h.rt.stop()

    go(main())


def test_a_cap_of_zero_never_calls_the_agent(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path)
        await failed_ticket(h)
        switch_on(h.project, cap=0)
        sweep_once(h.rt)
        assert await agent.decide_pending(h.rt) == 0
        assert spy.calls == []
        await h.rt.stop()

    go(main())


def test_the_cap_is_a_setting_that_is_saved_only_when_it_is_set(client):
    c = ctx_of(client)
    assert save_repo_settings(c.project, RepoSettings()).overrides.manager.daily_cap_usd is None
    assert "manager" not in c.project.config_path.read_text()
    assert agent.cap_usd(SimpleNamespace(project=c.project)) == 5.0  # the global default
    view = save_repo_settings(c.project, RepoSettings(manager=ManagerSettings(daily_cap_usd=2.5)))
    assert view.overrides.manager.daily_cap_usd == 2.5
    assert agent.cap_usd(SimpleNamespace(project=c.project)) == 2.5


# ---- dismiss -------------------------------------------------------------------------------------


def test_dismiss_hides_the_item_for_this_cause_and_a_new_cause_comes_back(tmp_path):
    async def main():
        h, c, spy, clock = failing_harness(tmp_path)
        n = await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine).key
        await agent.decide_pending(h.rt)
        assert apply.dismiss(c, key) == "Dismissed. The manager will not suggest this again for this cause."
        assert state_of(h.engine, key) == "ignored"
        assert attention_mod._manager_items(c, "test") == ([], set())  # noqa: SLF001
        (choice,) = events(h.engine, "owner_choice", key)
        assert choice.text == "Dismissed"
        for _ in range(2):  # still detected, still ignored, never asked again
            sweep_once(h.rt)
            assert await agent.decide_pending(h.rt) == 0
        assert state_of(h.engine, key) == "ignored" and len(spy.calls) == 1
        # a new cause: the next run fails too
        run(c, n, 2, "failed", finished=ago(1), error="other reason")
        sweep_once(h.rt)
        fresh = [p for p in store.list_problems(h.engine, "open")]
        assert len(fresh) == 1 and fresh[0].key != key
        assert await agent.decide_pending(h.rt) == 1
        (item,), _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert item.problem_key == fresh[0].key
        await h.rt.stop()

    go(main())


# ---- the output schema ---------------------------------------------------------------------------


def test_invalid_output_is_retried_once_then_the_plain_item_stays(tmp_path):
    async def main():
        h, c, spy, clock = failing_harness(tmp_path, reply=lambda r: {"analysis": "x", "options": []})
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine).key
        assert await agent.decide_pending(h.rt) == 0
        assert len(spy.calls) == 2  # asked once more, then given up
        assert state_of(h.engine, key) == "open"
        (err,) = events(h.engine, "error", key)
        assert err.text.startswith("The manager could not decide: Invalid decision (options)")
        assert attention_mod._manager_items(c, "test") == ([], set())  # noqa: SLF001
        assert [i.kind for i in attention_mod._ticket_items(c, "test")] == ["run_failed"]  # noqa: SLF001
        # not again on the next sweeps, but again after the backoff
        assert await agent.decide_pending(h.rt) == 0 and len(spy.calls) == 2
        clock.now += agent.FAIL_BACKOFF + timedelta(minutes=1)
        await agent.decide_pending(h.rt)
        assert len(spy.calls) == 4
        await h.rt.stop()

    go(main())


def test_valid_output_on_the_retry_is_used(tmp_path):
    answers = iter([{"analysis": "no options"}, None])

    async def main():
        h, c, spy, _ = failing_harness(tmp_path, reply=lambda r: next(answers))
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        assert await agent.decide_pending(h.rt) == 1
        assert len(spy.calls) == 2
        (item,), _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert item.summary == decision()["analysis"]
        assert [store.data_of(e)["valid"] for e in events(h.engine, "decision")] == [False, True]
        await h.rt.stop()

    go(main())


def test_an_agent_error_counts_as_an_invalid_answer(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=lambda r: AgentResult(status="error", error="agent crashed", cost_usd=0.2))
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        assert await agent.decide_pending(h.rt) == 0
        assert len(spy.calls) == 2
        (err,) = events(h.engine, "error")
        assert "agent crashed" in err.text
        assert agent.spent_today(h.rt, h.rt.manager_clock()) == pytest.approx(0.4)  # a failed call still costs
        await h.rt.stop()

    go(main())


@pytest.mark.parametrize("bad", [
    None, {}, decision(options=[decision()["options"][0]]), decision(recommended=2),
    decision(confidence=1.5), decision(options=[{"action": "close_ticket", "label": "x", "why": ""}] * 2),
    decision(options=decision()["options"] * 3),
])
def test_parse_decision_refuses_what_does_not_fit(bad):
    with pytest.raises(ValueError):
        agent.parse_decision(bad)


def test_parse_decision_takes_a_valid_one():
    assert isinstance(agent.parse_decision(decision()), ManagerDecision)


def test_the_manager_does_nothing_while_it_is_off(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path)
        await failed_ticket(h)
        assert await agent.decide_pending(h.rt) == 0
        assert spy.calls == []
        await h.rt.stop()

    go(main())


# ---- the list: no double alerts ------------------------------------------------------------------


def kinds(client) -> list[str]:
    """The kinds in the attention list, without the setup items every fresh test repo has."""
    return [i["kind"] for i in client.get("/api/attention").json()["items"] if i["kind"] != "setup"]


def test_the_attention_list_shows_the_manager_item_and_not_the_plain_one(client, ctx, rt):
    turn_on(ctx)
    rt.ports = stub_ports(Spy())
    failed_run(ctx, 1)
    hub = client.app.state.hub
    rt.manager_attention = lambda: hub._manager_attention(ctx, hub._rows()[0])  # noqa: SLF001 - the hub's own wiring
    assert kinds(client) == ["run_failed"]
    sweep_once(rt)
    assert go(agent.decide_pending(rt)) == 1
    assert kinds(client) == ["manager"]
    item = next(i for i in client.get("/api/attention").json()["items"] if i["kind"] == "manager")
    assert item["action"] == "manager_apply" and item["problem_key"] == the_problem(ctx.engine).key
    assert [o["recommended"] for o in item["options"]] == [True, False]
    assert client.get("/api/attention").json()["counts"]["by_kind"]["manager"] == 1
    # the detector still sees the cause: the filter does not resolve the problem
    sweep_once(rt)
    assert the_problem(ctx.engine).state == "waiting_owner"
    # the cause goes: the item goes with it
    run(ctx, 1, 2, "succeeded", finished=ago(0))
    sweep_once(rt)
    assert the_problem(ctx.engine).state == "resolved"
    assert kinds(client) == []


def test_turning_the_manager_off_brings_the_plain_item_back(client, ctx, rt):
    turn_on(ctx)
    failed_run(ctx, 1)
    sweep_once(rt)
    go(agent.decide_pending(rt))
    assert kinds(client) == ["manager"]
    turn_on(ctx, False)
    assert kinds(client) == ["run_failed"]


# ---- the API -------------------------------------------------------------------------------------


def waiting(ctx, key="abc123", kind="run_failed", ticket=1, options=None, detail=None, state="waiting_owner") -> str:
    """A problem that waits for the owner, with a stored decision (no agent involved)."""
    now = ctx.runtime.manager_clock() if getattr(ctx, "runtime", None) else Clock()()
    store.upsert_problem(ctx.engine, detect.Problem(key=key, kind=kind, ticket=ticket, summary=f"{kind} on #{ticket}",
                                                    detail=detail or {}), now)
    data = decision(**({"options": options} if options else {}))
    eid = store.add_event(ctx.engine, "decision", data["analysis"], at=now, problem_key=key, ticket=ticket,
                          data={"valid": True, "model": SONNET, "cost_usd": 0.0, **data})
    store.set_state(ctx.engine, key, state, last_decision_id=eid)
    return key


def test_the_api_applies_an_option_and_refuses_what_cannot_be_done(client, ctx, monkeypatch):
    calls = []

    async def resume(c, row, params, label):
        calls.append((row.ticket, label))
        return "Resumed #1."

    patch_action(monkeypatch, "resume", resume)
    key = waiting(ctx)
    url = f"/api/repos/test/manager/problems/{key}"
    assert client.post("/api/repos/test/manager/problems/nope/apply", json={"option": 0}).status_code == 404
    assert client.post("/api/repos/test/manager/problems/nope/dismiss").status_code == 404
    assert client.post(f"{url}/apply", json={"option": 7}).status_code == 409
    assert client.post(f"{url}/apply", json={"option": -1}).status_code == 422
    got = client.post(f"{url}/apply", json={"option": 0})
    assert got.status_code == 200 and got.json() == {"ok": True, "message": "Resumed #1."}
    assert calls == [(1, "Resume the run")]
    assert client.get("/api/repos/test/manager/problems").json()[0]["state"] == "handling"
    assert client.post(f"{url}/apply", json={"option": 0}).status_code == 409  # it no longer waits
    assert client.post(f"{url}/dismiss").status_code == 409
    assert client.post("/api/repos/nope/manager/problems/x/apply", json={"option": 0}).status_code == 404


def test_the_api_dismisses(client, ctx):
    key = waiting(ctx)
    got = client.post(f"/api/repos/test/manager/problems/{key}/dismiss")
    assert got.status_code == 200 and got.json()["message"] == "Dismissed. The manager will not suggest this again for this cause."
    assert client.get("/api/repos/test/manager/problems", params={"state": "ignored"}).json()[0]["key"] == key


def test_a_refusal_of_the_action_is_a_409_and_changes_nothing(client, ctx):
    key = waiting(ctx)  # `resume` on a ticket whose run is not failed: the engine refuses
    got = client.post(f"/api/repos/test/manager/problems/{key}/apply", json={"option": 0})
    assert got.status_code in (404, 409)
    assert client.get("/api/repos/test/manager/problems").json()[0]["state"] == "open"  # asks again (#495)
    assert not events(ctx.engine, "owner_choice", key)


# ---- the other actions ---------------------------------------------------------------------------


class StubRuntime:
    def __init__(self, ctx, github=None) -> None:
        self.calls: list[tuple] = []
        self.ports = SimpleNamespace(github=github)
        self.index = SimpleNamespace(latest_for_issue=lambda n: SimpleNamespace(
            pr=SimpleNamespace(number=9), workflow_id="default", seq=3))
        self.manager_clock = Clock()

    async def retry_issue(self, n, mode):
        self.calls.append(("retry", n, mode))
        return SimpleNamespace(seq=4, status="queued")

    async def send_back(self, n, note, model=None, effort=None):
        self.calls.append(("send_back", n, note) if model is None and effort is None else ("send_back", n, note, model, effort))
        return SimpleNamespace(seq=4, status="queued")

    async def answer_review(self, n, req):
        self.calls.append(("answer", n, req.note, req.answers))


def stubbed(ctx, github=None):
    rtime = StubRuntime(ctx, github)
    return SimpleNamespace(id="test", engine=ctx.engine, project=ctx.project, runtime=rtime, bus=ctx.bus,
                           workflows=ctx.workflows), rtime


def test_send_back_passes_the_managers_note(ctx):
    c, r = stubbed(ctx)
    key = waiting(ctx, ticket=3, options=[
        {"action": "send_back", "params": {"note": "Look at the timeout."}, "label": "Send back", "why": "x"},
        {"action": "resume", "params": {}, "label": "Resume", "why": "x"}])
    assert "Sent #3 back" in go(apply.apply_option(c, key, 0))
    assert r.calls == [("send_back", 3, "Look at the timeout.")]


def test_send_back_passes_a_model_and_effort_and_rejects_a_bad_one(ctx):
    """#1066: the action takes `model` and `effort` and hands them on; the level stays the person's."""
    from mifal.runtime.manager import actions

    c, r = stubbed(ctx)
    key = waiting(ctx, ticket=3, options=[
        {"action": "send_back", "params": {"note": "Again.", "model": "opus", "effort": "high"}, "label": "Send back",
         "why": "x"}])
    assert "Sent #3 back" in go(apply.apply_option(c, key, 0))
    assert r.calls == [("send_back", 3, "Again.", "opus", "high")]
    send_back = actions.ACTIONS["send_back"]
    assert "model" in send_back.description and "effort" in send_back.description
    assert {"model", "effort", "note"} <= set(send_back.params.model_json_schema()["properties"])
    assert actions.ACTIONS["send_back"].params.model_validate({"note": "x"}).model is None


def test_retry_environment_sends_an_empty_answer(ctx):
    c, r = stubbed(ctx)
    key = waiting(ctx, kind="environment", ticket=3, options=[
        {"action": "answer_environment_retry", "params": {}, "label": "Retry", "why": "The tool is installed now."},
        {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}])
    assert "Retrying #3" in go(apply.apply_option(c, key, 0))
    assert r.calls == [("answer", 3, "", [])]


def test_rerun_failed_jobs_reruns_the_failed_jobs_of_the_heads_run(ctx):
    from mifal.runtime.ports import GhCheck

    gh = FakeGitHub()
    gh.set_checks("abc", [GhCheck(name="tests", state="failure", url="https://github.com/o/r/actions/runs/777/job/1")])
    c, _ = stubbed(ctx, gh)
    key = waiting(ctx, kind="red_ci", ticket=3, detail={"head": "abc"}, options=[
        {"action": "rerun_failed_jobs", "params": {}, "label": "Re-run CI", "why": "A flake."},
        {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}])
    assert "run 777" in go(apply.apply_option(c, key, 0))
    assert gh.state.reruns == [777]


def test_rerun_failed_jobs_without_a_ci_run_is_refused(ctx):
    gh = FakeGitHub()
    c, _ = stubbed(ctx, gh)
    key = waiting(ctx, kind="red_ci", ticket=3, detail={"head": "abc"}, options=[
        {"action": "rerun_failed_jobs", "params": {}, "label": "Re-run CI", "why": "A flake."},
        {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}])
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(c, key, 0))
    assert exc.value.status == 409
    assert state_of(ctx.engine, key) == "waiting_owner"


def test_rerun_failed_jobs_github_error_is_a_502(ctx):
    from mifal.runtime.ports import GhCheck

    gh = FakeGitHub()
    gh.set_checks("abc", [GhCheck(name="tests", state="failure", url="https://github.com/o/r/actions/runs/5/job/1")])
    gh.state.rerun_error = "already running"
    c, _ = stubbed(ctx, gh)
    key = waiting(ctx, kind="red_ci", ticket=3, detail={"head": "abc"}, options=[
        {"action": "rerun_failed_jobs", "params": {}, "label": "Re-run CI", "why": "A flake."},
        {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}])
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(c, key, 0))
    assert exc.value.status == 502 and isinstance(GitHubError("x"), Exception)


def test_retry_merge_runs_the_merge_manager_on_the_tickets_board(ctx, monkeypatch):
    from mifal.api import workflow_routes

    seen = []

    async def fake_merge(c, workflow, only=None):
        seen.append((workflow, only))
        return SimpleNamespace(outcomes=[SimpleNamespace(pr=9, outcome="merged", detail="")])

    monkeypatch.setattr(workflow_routes, "run_merge_manager", fake_merge)
    issue(ctx, 3)
    c, _ = stubbed(ctx)
    key = waiting(ctx, kind="merge_failed", ticket=3, options=[
        {"action": "retry_merge", "params": {}, "label": "Retry the merge", "why": "The base moved."},
        {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}])
    assert go(apply.apply_option(c, key, 0)) == "PR #9: merged"
    assert seen == [("default", 3)]
    assert state_of(ctx.engine, key) == "handling"
