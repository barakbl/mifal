"""Each catalog action says which run states it accepts (#495): the brief names them, the options the model returns
are checked against the ticket's run before they are shown, "Close" on an active run cancels it first, and a refusal at
apply time asks again. Real engine and fake GitHub; a spy agent; no sleep."""

from __future__ import annotations

import pytest
from manager_helpers import decision
from test_manager_actions import option
from test_manager_agent import (
    agent, apply, attention_mod, events, failed_ticket, failing_harness, go, state_of, store, switch_on, the_problem, waiting,
)

from mifal.runtime.manager import actions
from mifal.runtime.manager.sweep import sweep_once
from mifal.runtime.runindex import save_record

STATES = ("failed", "cancelled", "waiting", "running", "queued", "succeeded")
#: action -> the states (of STATES) it accepts
ACCEPTS = {
    "resume": {"failed", "cancelled"},
    "retry_scratch": {"failed", "cancelled"},
    "cancel_run": {"waiting", "running", "queued"},
    "close_issue": {"failed", "cancelled", "waiting", "running", "queued"},
    "answer": {"waiting"},
    "answer_environment_retry": {"waiting"},
    "send_back": {"succeeded"},
}
#: the actions whose success also needs something besides the run state (a question, a PR): only the refusal is checked
NEEDS_MORE = {"answer", "answer_environment_retry", "send_back"}


def put_in_state(h, n: int, state: str) -> None:
    record = h.rt.index.latest_for_issue(n)
    record.status = state
    save_record(h.paths, record)


def row_of(c, n: int):
    return store.get_problem(c.engine, waiting(c, key=f"row-{n}", ticket=n))


@pytest.mark.parametrize("name", sorted(ACCEPTS))
def test_the_catalog_states_match_the_table(name):
    action = actions.ACTIONS[name]
    assert {s for s in STATES if action.available(s)} == ACCEPTS[name]
    assert not action.available(None)


def test_an_action_without_a_state_rule_applies_everywhere():
    wait = actions.ACTIONS["wait"]
    assert wait.available(None) and all(wait.available(s) for s in STATES)


@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("name", sorted(ACCEPTS))
def test_an_option_is_shown_only_when_applying_it_would_succeed(tmp_path, name, state):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        put_in_state(h, n, state)
        params = {"text": "go"} if name == "answer" else {"note": "x"} if name == "send_back" else {}
        shown = agent.without_inapplicable(h.rt, row_of(c, n), decision(options=option(name, **params)))
        key = waiting(c, key=f"k-{name}-{state}", ticket=n, options=option(name, **params))
        if name in [o["action"] for o in shown["options"]]:
            assert state in ACCEPTS[name]
            if name not in NEEDS_MORE:
                await apply.apply_option(c, key, 0)  # must not raise
        else:
            assert state not in ACCEPTS[name]
            with pytest.raises(apply.ApplyError) as exc:
                await apply.apply_option(c, key, 0)
            assert exc.value.status in (404, 409)

    go(main())


# ---- the model's options are checked ----------------------------------------------------------------


def _decision_with(first: str, **params):
    return decision(options=[
        {"action": first, "params": params, "label": first, "why": "cancels the waiting run, then closes"},
        {"action": "send_back", "params": {"note": "n"}, "label": "Send back", "why": "x"},
        {"action": "wait", "params": {"minutes": 5, "for": "ci"}, "label": "Wait", "why": "x"},
    ], recommended=0)


def test_inapplicable_options_are_dropped_with_a_warning_and_the_recommendation_moves(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path, reply=lambda r: _decision_with("resume"))
        n = await failed_ticket(h)
        put_in_state(h, n, "waiting")
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        await agent.decide_pending(h.rt)
        assert state_of(h.engine, key) == "waiting_owner"
        items, _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert [o.action for o in items[0].options] == ["wait"]
        assert items[0].options[0].recommended
        (warning,) = events(h.engine, "warning", key)
        assert "resume" in warning.text and "send_back" in warning.text and "waiting" in warning.text
        await h.rt.stop()

    go(main())


def test_the_brief_names_the_run_state_and_only_the_actions_that_apply(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        put_in_state(h, n, "waiting")
        brief = agent.build_brief(h.rt, row_of(c, n))
        assert "latest run is **waiting**" in brief
        offered = brief.split("## Actions you may offer")[1]
        assert "- `close_issue`" in offered and "cancelled first" in offered
        assert "- `resume`" not in offered and "- `retry_scratch`" not in offered
        await h.rt.stop()

    go(main())


def test_every_option_refused_shows_the_analysis_without_options(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(
            options=[{"action": "resume", "params": {}, "label": "Resume", "why": "x"},
                     {"action": "retry_scratch", "params": {}, "label": "Again", "why": "x"}], recommended=0))
        n = await failed_ticket(h)
        put_in_state(h, n, "waiting")
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        await agent.decide_pending(h.rt)
        assert state_of(h.engine, key) == "waiting_owner"
        items, _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        assert len(items) == 1 and items[0].options == []
        assert events(h.engine, "warning", key)
        await h.rt.stop()

    go(main())


# ---- "Close" on an active run -----------------------------------------------------------------------


@pytest.mark.parametrize("state", ["waiting", "running", "queued"])
def test_close_on_an_active_run_cancels_it_then_closes(tmp_path, state):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        put_in_state(h, n, state)
        key = waiting(c, key="kc", ticket=n, options=option("close_issue", reason="fixed on main"))
        message = await apply.apply_option(c, key, 0)
        assert message.startswith(f"Cancelled the {state} run and closed #{n}")
        assert h.gh.get_issue(n).state == "closed"

    go(main())


def test_close_on_a_succeeded_run_is_refused(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        put_in_state(h, n, "succeeded")
        key = waiting(c, key="kc", ticket=n, options=option("close_issue"))
        with pytest.raises(apply.ApplyError) as exc:
            await apply.apply_option(c, key, 0)
        assert exc.value.status == 409 and h.gh.get_issue(n).state == "open"

    go(main())


# ---- the state changed after the options were shown ---------------------------------------------------


def test_a_refusal_at_apply_says_why_and_asks_again(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(options=option("retry_scratch")))
        n = await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        await agent.decide_pending(h.rt)
        assert state_of(h.engine, key) == "waiting_owner"
        put_in_state(h, n, "waiting")  # the run came back to life in between
        with pytest.raises(apply.ApplyError) as exc:
            await apply.apply_option(c, key, 0)
        assert exc.value.status == 409 and "waiting" in exc.value.message
        assert state_of(h.engine, key) == "open"
        assert any("waiting" in e.text for e in events(h.engine, "warning", key))
        await h.rt.stop()

    go(main())


# ---- #492 ---------------------------------------------------------------------------------------------


def test_a_waiting_run_whose_fix_is_on_main_is_offered_cancel_and_close_and_applying_it_closes(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(
            tmp_path, reply=lambda r: _decision_with("close_issue", reason="fixed by #488"))
        n = await failed_ticket(h)
        put_in_state(h, n, "waiting")
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine, "open").key
        await agent.decide_pending(h.rt)
        items, _ = attention_mod._manager_items(c, "test")  # noqa: SLF001
        first = items[0].options[0]
        assert first.action == "close_issue" and first.recommended and "cancels the waiting run" in first.why
        message = await apply.apply_option(c, key, 0)
        assert "Cancelled the waiting run and closed" in message
        assert h.gh.get_issue(n).state == "closed"
        await h.rt.stop()

    go(main())


# ---- rebase_onto_base that cannot fix the cause (#930) -----------------------------------------------------


class _Git:
    def __init__(self, commits, fail=False):
        self.commits, self.fail = commits, fail

    def commits_ahead(self, base, head, cwd=None):
        if self.fail:
            raise actions_error()
        return list(self.commits)


def actions_error():
    from mifal.runtime.ports import GitError

    return GitError("boom")


CARRIED_OWN_CARRIED = [("d4444444", "mifal(#873): Coder"), ("c3333333", "mifal(#{n}): Coder"), ("a1111111", "mifal(#873): Coder")]
LEADING_ONLY = [("c3333333", "mifal(#{n}): Coder"), ("b2222222", "mifal(#873): Coder"), ("a1111111", "mifal(#873): Coder")]


def _unable(tmp_path, commits, fail=False):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        record = h.rt.index.latest_for_issue(n)
        record.branch = f"mifal/issue-{n}"
        save_record(h.paths, record)
        h.rt.index.upsert(record)
        h.rt.ports.git = _Git([(s, t.format(n=n)) for s, t in commits], fail)
        opts = option("rebase_onto_base")
        return agent.with_unable_notes(h.rt, row_of(c, n), decision(options=opts, recommended=0))

    return go(main())


def test_rebase_onto_base_with_a_stranded_carried_commit_is_marked_and_not_recommended(tmp_path):
    out = _unable(tmp_path, CARRIED_OWN_CARRIED)
    first = out["options"][0]
    assert first["why"].startswith("Cannot fix the cause") and "d444444" in first["unable"]
    assert out["recommended"] == 1 and out["recommended_dropped"] is True


def test_rebase_onto_base_with_only_leading_carried_commits_is_unchanged(tmp_path):
    out = _unable(tmp_path, LEADING_ONLY)
    assert "unable" not in out["options"][0] and out["recommended"] == 0 and not out.get("recommended_dropped")


def test_a_git_error_leaves_the_decision_unchanged(tmp_path):
    out = _unable(tmp_path, CARRIED_OWN_CARRIED, fail=True)
    assert "unable" not in out["options"][0] and out["recommended"] == 0


def test_the_catalog_text_of_rebase_onto_base_says_leading():
    from mifal.runtime.manager import catalog

    assert "leading" in actions.ACTIONS["rebase_onto_base"].description.lower()
    assert "leading" in catalog._META["rebase_onto_base"][1].lower()
