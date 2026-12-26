"""The manager's action catalog (#412): the settings allowlist, Undo of every undoable action, and the API. Real
engine and fake GitHub where an action moves a card; a stub runtime where only the call matters. No sleep."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, timezone

import pytest
from sqlmodel import Session
from manager_helpers import patch_action
from test_manager_agent import events, failed_ticket, failing_harness, go, waiting
from test_manager_auto import AutoRuntime, stub
from test_manager_detect import ctx  # noqa: F401  (fixture)

from mifal.db import IssueRow
from mifal.home import load_global_settings, save_global_settings
from mifal.runtime.manager import actions, apply, store
from mifal.runtime.runindex import save_record
from mifal.schemas import ACTION_NAMES, MoveIssueRequest, RepoSettings, RunError
from mifal.schemas.settings import ManagerSettings
from mifal.settings import load_repo_settings, save_repo_settings


def option(name: str, **params) -> list[dict]:
    return [{"action": name, "params": params, "label": name, "why": "x"},
            {"action": "send_back", "params": {}, "label": "Send back", "why": "x"}]


def choose(c, name: str, ticket: int = 3, **params) -> int:
    """The owner applies `name`; the id of the event that carries its Undo."""
    key = waiting(c, key=f"k-{name}-{ticket}", ticket=ticket, options=option(name, **params))
    go(apply.apply_option(c, key, 0))
    return events(c.engine, "owner_choice", key)[-1].id


def undo(c, event_id: int) -> str:
    return go(apply.undo_event(c, event_id))


def test_the_catalog_has_every_action_with_an_undo_or_a_reason_for_none():
    assert list(actions.ACTIONS) == list(ACTION_NAMES) and len(ACTION_NAMES) == 32
    for a in actions.ACTIONS.values():
        assert a.description and (a.undo is not None or a.no_undo), a.name
    assert actions.prompt_lines(["resume"]) == [
        f"- `resume`: {actions.ACTIONS['resume'].description} (only while the ticket's latest run is failed or cancelled)"]


def test_parameters_are_checked_before_an_action_runs(ctx):
    c = stub(ctx)
    for name, params in (("open_ticket", {}), ("quarantine_test", {"test_id": ""}), ("answer", {})):
        key = waiting(ctx, key=f"k{name}", ticket=3, options=option(name, **params))
        with pytest.raises(apply.ApplyError) as exc:
            go(apply.apply_option(c, key, 0))
        assert exc.value.status == 409 and "Invalid parameters" in exc.value.message


# ---- change_setting ------------------------------------------------------------------------------


def test_change_setting_refuses_a_key_outside_the_allowlist_and_writes_nothing(ctx):
    c = stub(ctx)
    before = ctx.project.config_path.read_text() if ctx.project.config_path.exists() else ""
    for key in ("dry_run", "repo", "env_allow", "nope"):
        k = waiting(ctx, key=f"k-{key}", ticket=3, options=option("change_setting", key=key, value=1))
        with pytest.raises(apply.ApplyError) as exc:
            go(apply.apply_option(c, k, 0))
        assert exc.value.status == 409 and "may not change" in exc.value.message
    after = ctx.project.config_path.read_text() if ctx.project.config_path.exists() else ""
    assert after == before


def test_change_setting_changes_the_four_allowed_keys_and_undo_restores_them(ctx):
    c = stub(ctx)
    c.project.home  # the global settings of this test's home
    for key, value in (("max_concurrent", 5), ("local_tests", "near_change"), ("merge_tests", "ci"),
                       ("max_concurrent_checks", 4)):
        old = actions._setting_now(c, key)  # noqa: SLF001
        event = choose(c, "change_setting", key=key, value=value)
        assert actions._setting_now(c, key) == value  # noqa: SLF001
        assert "Changed" in store.data_of(store.get_event(ctx.engine, event))["result"]
        undo(c, event)
        assert actions._setting_now(c, key) == old, key  # noqa: SLF001
    assert load_global_settings(c.project.home).max_concurrent_checks == 2
    assert load_repo_settings(c.project).max_concurrent is None


def test_change_setting_tests_in_ci_needs_a_workflow_that_runs_the_tests(ctx):
    from test_merge_tests_default import add_test_workflow

    c = stub(ctx)
    k = waiting(ctx, key="tests-in", ticket=3, options=option("change_setting", key="tests_in", value="ci"))
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(c, k, 0))
    assert exc.value.status == 409 and "tests_in=ci" in exc.value.message
    assert load_repo_settings(c.project).tests_in is None
    add_test_workflow(c.project)
    choose(c, "change_setting", ticket=4, key="tests_in", value="ci")
    assert load_repo_settings(c.project).tests_in == "ci"


def test_change_setting_refuses_an_invalid_value(ctx):
    c = stub(ctx)
    k = waiting(ctx, key="bad", ticket=3, options=option("change_setting", key="max_concurrent", value=99))
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(c, k, 0))
    assert exc.value.status == 409 and load_repo_settings(c.project).max_concurrent is None


# ---- Undo of the board actions -------------------------------------------------------------------


@pytest.mark.parametrize("name", ["retry_scratch", "resume"])
def test_the_run_actions_undo_by_cancelling_a_run_that_has_not_started(tmp_path, name):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        key = waiting(c, key=f"k-{name}", ticket=n, options=option(name))
        await apply.apply_option(c, key, 0)
        event = events(h.engine, "owner_choice", key)[-1]
        seq = h.rt.index.latest_for_issue(n).seq
        assert h.rt.index.latest_for_issue(n).status == "queued"
        assert store.data_of(event)["undo"] == {"undoable": True, "kind": "cancel_run", "ticket": n, "seq": seq}
        await apply.undo_event(c, event.id)
        assert h.rt.index.load(str(n), seq).status == "cancelled"

    go(main())


def test_undo_of_a_run_that_has_started_is_refused(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        key = waiting(c, key="k", ticket=n, options=option("resume"))
        await apply.apply_option(c, key, 0)
        event = events(h.engine, "owner_choice", key)[-1]
        record = h.rt.index.latest_for_issue(n)
        record.status, record.started_at = "running", "2026-01-01T00:00:00+00:00"
        save_record(h.paths, record)
        with pytest.raises(apply.ApplyError) as exc:
            await apply.undo_event(c, event.id)
        assert exc.value.status == 409 and "started" in exc.value.message
        assert not events(h.engine, "undo")

    go(main())


def ready(h, c, *numbers):
    async def move():
        for n in numbers:
            await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))

    go(move())


def test_park_undo_puts_the_card_back_in_ready_at_its_place(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        a, b, d = h.issue(labels=()), h.issue(labels=()), h.issue(labels=())
        for n in (a, b, d):
            await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        assert actions._next_in_ready(c, b) == d  # noqa: SLF001
        key = waiting(c, key="kp", ticket=b, options=option("park"))
        await apply.apply_option(c, key, 0)
        with Session(h.engine) as s:
            row = s.get(IssueRow, b)
            assert row.workflow_id == "default" and row.ready_since is None  # Backlog of its board, not Triage
        event = events(h.engine, "owner_choice", key)[-1]
        assert "cancel" in store.data_of(event)["result"] or h.rt.index.latest_for_issue(b) is None
        assert store.data_of(event)["undo"]["before"] == d
        await apply.undo_event(c, event.id)
        with Session(h.engine) as s:
            assert s.get(IssueRow, b).workflow_id == "default"
        assert actions._next_in_ready(c, b) == d and actions._next_in_ready(c, a) == b  # noqa: SLF001

    go(main())


def test_park_of_a_ticket_without_a_workflow_is_refused_and_moves_nothing(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = h.issue(labels=())
        key = waiting(c, key="kpw", ticket=n, options=option("park"))
        with pytest.raises(apply.ApplyError) as exc:
            await apply.apply_option(c, key, 0)
        assert exc.value.status == 409 and "Triage" in exc.value.message
        with Session(h.engine) as s:
            row = s.get(IssueRow, n)
            assert row is None or row.workflow_id is None
        assert h.rt.index.latest_for_issue(n) is None

    go(main())


def test_park_falls_back_to_the_workflow_of_the_latest_run(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        with Session(h.engine) as s:
            row = s.get(IssueRow, n)
            row.workflow_id = None
            s.add(row)
            s.commit()
        workflow = h.rt.index.latest_for_issue(n).workflow_id
        assert workflow
        key = waiting(c, key="kpl", ticket=n, options=option("park"))
        await apply.apply_option(c, key, 0)
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id == workflow

    go(main())


def test_the_park_texts_say_the_active_run_is_cancelled():
    from mifal.runtime.manager.catalog import _META

    assert "cancel" in actions.ACTIONS["park"].description.lower()
    assert "cancel" in _META["park"][1].lower()


def test_park_undo_of_a_card_with_a_failed_run_starts_no_run(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        key = waiting(c, key="kpf", ticket=n, options=option("park"))
        await apply.apply_option(c, key, 0)
        before = h.rt.index.latest_for_issue(n).seq
        with pytest.raises(apply.ApplyError) as exc:
            await apply.undo_event(c, events(h.engine, "owner_choice", key)[-1].id)
        assert exc.value.status == 409 and h.rt.index.latest_for_issue(n).seq == before

    go(main())


def test_park_of_a_card_with_no_active_run_offers_no_undo(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        key = waiting(c, key="kpn", ticket=n, options=option("park"))
        await apply.apply_option(c, key, 0)
        undo_data = store.data_of(events(h.engine, "owner_choice", key)[-1])["undo"]
        assert undo_data["undoable"] is False and "put back" in undo_data["why"]

    go(main())


def gated_park(monkeypatch, calls: dict, started: asyncio.Event, gate: asyncio.Event) -> None:
    """`park` replaced by an action that counts its runs and undos, and waits on `gate` inside both."""
    async def run(ctx, row, params, label):
        calls["run"] += 1
        started.set()
        await gate.wait()
        return actions.Outcome("parked", {"kind": "fake"})

    async def undo_fn(ctx, data):
        calls["undo"] += 1
        started.set()
        await gate.wait()
        return "unparked"

    monkeypatch.setitem(actions.ACTIONS, "park", dataclasses.replace(actions.ACTIONS["park"], run=run, undo=undo_fn))


def test_two_concurrent_option_clicks_run_the_action_once(ctx, monkeypatch):
    async def main():
        c = stub(ctx)
        calls = {"run": 0, "undo": 0}
        started, gate = asyncio.Event(), asyncio.Event()
        gated_park(monkeypatch, calls, started, gate)
        key = waiting(ctx, key="kdc", ticket=3, options=option("park"))
        first = asyncio.create_task(apply.apply_option(c, key, 0))
        await started.wait()
        with pytest.raises(apply.ApplyError) as exc:
            await apply.apply_option(c, key, 0)
        assert exc.value.status == 409
        gate.set()
        assert await first == "parked"
        assert calls["run"] == 1 and len(events(ctx.engine, "owner_choice", key)) == 1
        with pytest.raises(apply.ApplyError):  # a late click: the problem no longer waits
            await apply.apply_option(c, key, 0)
        assert calls["run"] == 1

    go(main())


def test_two_concurrent_undo_clicks_undo_once(ctx, monkeypatch):
    async def main():
        c = stub(ctx)
        calls = {"run": 0, "undo": 0}
        started, gate = asyncio.Event(), asyncio.Event()
        gate.set()
        gated_park(monkeypatch, calls, started, gate)
        key = waiting(ctx, key="kdu", ticket=3, options=option("park"))
        await apply.apply_option(c, key, 0)
        event_id = events(ctx.engine, "owner_choice", key)[-1].id
        gate.clear()
        started.clear()
        first = asyncio.create_task(apply.undo_event(c, event_id))
        await started.wait()
        with pytest.raises(apply.ApplyError) as exc:
            await apply.undo_event(c, event_id)
        assert exc.value.status == 409
        gate.set()
        assert await first == "unparked"
        assert calls["undo"] == 1 and len(events(ctx.engine, "undo", key)) == 1
        with pytest.raises(apply.ApplyError) as late:
            await apply.undo_event(c, event_id)
        assert "undone already" in late.value.message and calls["undo"] == 1

    go(main())


def test_reorder_ready_undo_of_a_failed_card_only_changes_the_place(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        other = h.issue(labels=())
        await h.rt.move_issue(other, MoveIssueRequest(to="ready", workflow="default"))
        with Session(h.engine) as s:  # the failed card sits in Ready, as a card sent back does
            row = s.get(IssueRow, n)
            row.ready_since, row.queue_pos = datetime.now(timezone.utc), 0.0
            s.add(row)
            s.commit()
        data = {"kind": "position", "ticket": n, "before": other}
        seq = h.rt.index.latest_for_issue(n).seq
        await actions._undo_reorder_ready(c, data)  # noqa: SLF001
        assert actions._next_in_ready(c, n) == other and h.rt.index.latest_for_issue(n).seq == seq  # noqa: SLF001

    go(main())


def test_reorder_ready_undo_restores_the_position(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        a, b, d = h.issue(labels=()), h.issue(labels=()), h.issue(labels=())
        for n in (a, b, d):
            await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        key = waiting(c, key="kr", ticket=a, options=option("reorder_ready", before=None))
        await apply.apply_option(c, key, 0)
        assert actions._next_in_ready(c, a) is None and actions._next_in_ready(c, d) == a  # noqa: SLF001
        await apply.undo_event(c, events(h.engine, "owner_choice", key)[-1].id)
        assert actions._next_in_ready(c, a) == b and actions._next_in_ready(c, b) == d  # noqa: SLF001

    go(main())


def test_reorder_merge_line_undo_puts_the_card_back(ctx, monkeypatch):
    c = stub(ctx)
    moves = []
    line = {4: {"pos": 1, "after": None, "base": "main"}, 5: {"pos": 2, "after": 4, "base": "main"},
            6: {"pos": 3, "after": 5, "base": "main"}}
    monkeypatch.setattr(actions.mm, "line_view", lambda engine, rt: line)
    monkeypatch.setattr(actions.mm, "line_move", lambda engine, rt, n, before: moves.append((n, before)))
    event = choose(c, "reorder_merge_line", ticket=5, before=None)
    undo(c, event)
    assert moves == [(5, None), (5, 6)]


def test_a_refused_merge_line_move_is_a_409(ctx, monkeypatch):
    c = stub(ctx)

    def refuse(engine, rt, n, before):
        raise actions.mm.LineMoveRefused("in_turn", "in turn")

    monkeypatch.setattr(actions.mm, "line_view", lambda engine, rt: {})
    monkeypatch.setattr(actions.mm, "line_move", refuse)
    key = waiting(ctx, key="kl", ticket=5, options=option("reorder_merge_line", before=None))
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(c, key, 0))
    assert exc.value.status == 409


def test_close_issue_undo_reopens_it(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        key = waiting(c, key="kc", ticket=n, options=option("close_issue", reason="Not needed"))
        await apply.apply_option(c, key, 0)
        assert h.gh.get_issue(n).state == "closed"
        event = events(h.engine, "owner_choice", key)[-1]
        message = await apply.undo_event(c, event.id)
        assert h.gh.get_issue(n).state == "open" and "run records were deleted" in message

    go(main())


def test_open_ticket_undo_closes_the_new_issue(tmp_path):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        key = waiting(c, key="ko", ticket=1, options=option("open_ticket", title="Follow up", body="Details"))
        assert "Opened #" in await apply.apply_option(c, key, 0)
        event = events(h.engine, "owner_choice", key)[-1]
        new = store.data_of(event)["undo"]["ticket"]
        assert h.gh.get_issue(new).title == "Follow up" and h.gh.get_issue(new).state == "open"
        await apply.undo_event(c, event.id)
        assert h.gh.get_issue(new).state == "closed"

    go(main())


def test_an_action_without_undo_is_refused_with_its_reason(ctx):
    c = stub(ctx)
    c.runtime.answer_review = _answer
    event = choose(c, "answer_environment_retry")
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.undo_event(c, event))
    assert exc.value.status == 409 and "cannot be undone" in exc.value.message
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.undo_event(c, 9999))
    assert exc.value.status == 404


async def _answer(n, req):
    return None


def test_quarantine_test_opens_the_pr_and_marks_the_registry(ctx, monkeypatch):
    from mifal import flaky, merge_ci

    c = stub(ctx)
    c.ports.github = object()
    seen = []

    async def fake_open(rt, git, hub, test_id):
        seen.append(test_id)
        return 77

    monkeypatch.setattr(merge_ci, "open_quarantine_pr", fake_open)
    monkeypatch.setattr(flaky, "quarantine", lambda engine, test_id: seen.append(("q", test_id)) or True)
    key = waiting(ctx, key="kq", ticket=3, options=option("quarantine_test", test_id="tests/test_x.py::test_y"))
    assert "PR #77" in go(apply.apply_option(c, key, 0))
    assert seen == ["tests/test_x.py::test_y", ("q", "tests/test_x.py::test_y")]
    assert store.data_of(events(ctx.engine, "owner_choice", key)[-1])["undo"]["undoable"] is False


# ---- the API -------------------------------------------------------------------------------------


def test_the_api_pauses_the_manager_and_undoes_an_action(client, ctx):
    url = "/api/repos/test/manager"
    assert client.get(f"{url}/status").json() == {"enabled": False, "paused": False, "waiting": 0}
    assert client.put(f"{url}/pause", json={"paused": True}).json() == {"enabled": False, "paused": True, "waiting": 0}
    assert load_repo_settings(ctx.project).manager.paused is True
    assert client.put(f"{url}/pause", json={"paused": False}).json()["paused"] is False
    assert load_repo_settings(ctx.project).manager.paused is None  # resuming clears the override: inherit again
    # a paused global would shadow a cleared override, so then the resume is an explicit False
    g = load_global_settings(ctx.project.home)
    save_global_settings(ctx.project.home, g.model_copy(update={"manager": g.manager.model_copy(update={"paused": True})}))
    assert client.put(f"{url}/pause", json={"paused": False}).json()["paused"] is False
    assert load_repo_settings(ctx.project).manager.paused is False

    assert client.post(f"{url}/events/999/undo").status_code == 404
    key = waiting(ctx, ticket=1)
    store.add_event(ctx.engine, "action", "Manager did: x", at=datetime.now(timezone.utc), problem_key=key, ticket=1, data={"action": "resume", "undo": {"undoable": False, "why": "no"}})
    event = client.get(f"{url}/events").json()[0]
    assert event["data"]["undo"]["undoable"] is False
    got = client.post(f"{url}/events/{event['id']}/undo")
    assert got.status_code == 409 and "cannot be undone" in got.text


@pytest.mark.parametrize("name", ["resume"])
def test_resume_of_a_retries_exhausted_run_is_reported_not_retried(tmp_path, name):
    async def main():
        h, c, spy, _ = failing_harness(tmp_path)
        n = await failed_ticket(h)
        await h.rt.stop()
        rec = h.record(n)
        rec.error = RunError(reason="retries_exhausted", message="All reviews failed 4 times; limit is 3 retries")
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        key = waiting(c, key="k-exhausted", ticket=n, options=option(name))
        with pytest.raises(apply.ApplyError) as exc:
            await apply.apply_option(c, key, 0)
        assert exc.value.status == 409 and "send it back for one more round" in exc.value.message
        assert h.rt.index.latest_for_issue(n).seq == rec.seq  # no new run

    go(main())
