"""Umbrellas (docs/workflows.md, "Umbrellas"): detection, sub-issue links, Ready on an umbrella, ticks and auto-close."""

from __future__ import annotations

import asyncio

import pytest
from api_helpers import ctx_of, R, set_features
from engine_stubs import Harness
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.api.workflow_routes import _umbrella_body
from mifal.db import FollowUp, IssueRow, RunRow
from mifal.github.fake import FakeGitHub
from mifal.home import load_global_settings, open_home, save_global_settings
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.status_comment import UMBRELLA_MARKER, UMBRELLA_SUMMARY_MARKER
from mifal.runtime.umbrella import checklist_numbers, tick_body


def make(tmp_path, on: bool = True) -> Harness:
    h = Harness(tmp_path, defaults={})
    home = open_home()
    object.__setattr__(h.project, "home", home.root)
    set_features(home, umbrellas=on)
    return h


def row(h: Harness, number: int) -> IssueRow:
    with Session(h.engine) as s:
        r = s.get(IssueRow, number)
        assert r is not None
        s.expunge(r)
        return r


def checklist_umbrella(h: Harness, children: list[int], title: str = "Umbrella", labels=()) -> int:
    body = _umbrella_body([(n, f"Task {n}") for n in children])
    return h.gh.add_issue(title, body=body, labels=labels).number


def calls(h: Harness, prefix: str) -> list[str]:
    return [c for c in h.gh._state.calls if c.startswith(prefix)]


def comments(h: Harness, number: int) -> list[str]:
    return [c.body for c in h.gh.get_issue(number).comments]


def test_body_helpers():
    body = _umbrella_body([(3, "a"), (4, "b")])
    assert body.startswith(UMBRELLA_MARKER) and checklist_numbers(body) == [3, 4]
    ticked = tick_body(body, {4, 9})
    assert "- [ ] #3 a" in ticked and "- [x] #4 b" in ticked
    assert tick_body("no list here", {1}) == "no list here"
    assert tick_body(ticked, {4}) == ticked


def test_both_kinds_of_umbrella_are_detected_and_children_get_a_parent(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b, c, d = (h.issue(t, labels=()) for t in "abcd")
        native = h.issue("native umbrella", labels=())
        h.gh.set_sub_issues(native, [a, b])
        old = checklist_umbrella(h, [c, d])
        await h.rt.start()
        await h.rt.sync_now()
        assert row(h, native).umbrella and row(h, old).umbrella
        assert not row(h, a).umbrella
        assert (row(h, a).parent, row(h, b).parent) == (native, native)
        assert (row(h, c).parent, row(h, d).parent) == (old, old)  # linked by the backfill
        assert (row(h, native).sub_total, row(h, native).sub_done) == (2, 0)
        await h.rt.stop()

    asyncio.run(main())


def test_an_old_checklist_umbrella_gets_its_links_once(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = checklist_umbrella(h, [a, b])
        await h.rt.start()
        await h.rt.sync_now()
        await h.rt.sync_now()
        assert h.gh._state.sub_issues[u] == [a, b]
        assert calls(h, f"add_sub_issue {u}") == [f"add_sub_issue {u} {a}", f"add_sub_issue {u} {b}"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_link_is_logged_and_retried_next_sync(tmp_path):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        real = h.gh.add_sub_issue
        attempts: list[int] = []

        def flaky(parent: int, child: int) -> None:
            attempts.append(child)
            if len(attempts) == 1:
                raise RuntimeError("boom")
            real(parent, child)

        h.gh.add_sub_issue = flaky  # type: ignore[method-assign]
        await h.rt.start()
        await h.rt.sync_now()
        assert u not in h.gh._state.sub_issues and row(h, u).umbrella
        await h.rt.sync_now()
        assert h.gh._state.sub_issues[u] == [a]
        await h.rt.stop()

    asyncio.run(main())


def test_the_no_stack_label_is_stored(tmp_path):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = h.issue("u", labels=("mifal:no-stack",))
        h.gh.set_sub_issues(u, [a])
        await h.rt.start()
        await h.rt.sync_now()
        assert row(h, u).no_stack and not row(h, a).no_stack
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_runs_no_workflow_and_ready_queues_its_open_sub_tickets_in_order(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b, c, done = (h.issue(t, labels=()) for t in ("a", "b", "c", "done"))
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [c, done, a, b])
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.add_labels(done, ["mifal:ready"])  # one sub-ticket already ran to the end
        await h.run_to_idle()
        assert h.record(done).status == "succeeded"
        h.gh.add_labels(u, ["mifal:ready"])  # Ready on the umbrella
        await h.run_to_idle()
        await h.run_to_idle()
        # no workflow run: only its inspector run (#828)
        assert [x.kind for x in h.rt.index.list(ticket=str(u))] == ["umbrella"]
        assert "mifal:ready" not in h.gh.labels_of(u)
        assert row(h, u).tracking
        assert len(h.paths.list_seqs(str(done))) == 1  # not queued again
        starts = [(h.record(n).started_at, n) for n in (c, a, b)]
        assert [n for _, n in sorted(starts)] == [c, a, b]
        board = h.rt  # the card shows the Tracking state with a count
        from mifal import board as board_mod

        cards = {x.number: x for x in board_mod.build_board(h.project, h.engine, board, "default").cards}
        assert cards[u].tracking and cards[u].umbrella and cards[u].sub_total == 4
        assert cards[u].column not in ("backlog", "ready", "done", "failed")
        await h.rt.stop()

    asyncio.run(main())


def test_ready_on_an_umbrella_tells_how_many_sub_tickets_it_queued(tmp_path):
    from mifal.schemas import MoveIssueRequest

    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [a, b])
        await h.rt.start()
        await h.rt.sync_now()
        await h.rt.move_issue(u, MoveIssueRequest(to="ready", workflow="default"))
        assert h.rt.take_move_notice(u) == "Queued 2 of 2 sub-tickets"
        assert h.rt.take_move_notice(u) is None  # said once
        await h.run_to_idle()
        await h.rt.move_issue(u, MoveIssueRequest(to="ready", workflow="default"))  # every one is done or running now
        notice = h.rt.take_move_notice(u) or ""
        assert notice.startswith("Queued 0 of ") and "running, done or claimed" in notice
        await h.rt.stop()

    asyncio.run(main())


def test_moving_one_sub_ticket_to_ready_still_runs_it(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [a, b])
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.add_labels(a, ["mifal:ready"])
        await h.run_to_idle()
        assert h.record(a).status == "succeeded" and h.paths.list_seqs(str(b)) == []
        await h.rt.stop()

    asyncio.run(main())


def test_create_run_refuses_an_umbrella(tmp_path):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = h.issue("u", labels=())
        h.gh.set_sub_issues(u, [a])
        await h.rt.start()
        await h.rt.sync_now()
        with pytest.raises(ValueError, match="umbrella"):
            h.rt.create_run("issue", str(u), h.gh.get_issue(u), workflow_id="default")
        await h.rt.stop()

    asyncio.run(main())


def test_with_the_toggle_off_an_umbrella_is_a_plain_issue(tmp_path):
    async def main():
        h = make(tmp_path, on=False)
        a = h.issue("a", labels=())
        u = h.issue("u", labels=("mifal:ready",))
        h.gh.set_sub_issues(u, [a])
        await h.rt.start()
        await h.run_to_idle()
        assert not row(h, u).umbrella and h.record(u).status == "succeeded"
        await h.rt.stop()

    asyncio.run(main())


def test_boxes_tick_as_sub_tickets_close(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b, c = (h.issue(t, labels=()) for t in "abc")
        u = checklist_umbrella(h, [a, b, c])
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.close_issue(a)
        await h.rt.sync_now()
        body = h.gh.get_issue(u).body
        assert f"- [x] #{a}" in body and f"- [ ] #{b}" in body
        h.gh.close_issue(b, reason="not_planned")
        await h.rt.sync_now()
        body = h.gh.get_issue(u).body
        assert f"- [ ] #{b}" in body  # not planned: not ticked
        assert comments(h, u) == [] and h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_a_body_without_a_checklist_is_left_alone(tmp_path):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = h.issue("u", labels=())
        h.gh.set_sub_issues(u, [a])
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.close_issue(a)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).body == "Please fix." and not calls(h, f"update_issue {u}")
        await h.rt.stop()

    asyncio.run(main())


def _seed_run(h: Harness, ticket: int, **kw) -> None:
    with Session(h.engine) as s:
        s.add(RunRow(ticket=str(ticket), seq=1, kind="issue", status="succeeded", issue_number=ticket, **kw))
        s.add(FollowUp(summary=f"tidy #{ticket}", run_ticket=str(ticket), run_seq=1))
        s.commit()


def test_the_umbrella_closes_once_with_one_summary_when_the_last_sub_ticket_closes(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = checklist_umbrella(h, [a, b])
        await h.rt.start()
        await h.rt.sync_now()
        _seed_run(h, a, cost_usd=1.25, tokens_input=1000, tokens_output=200, pr_number=7, pr_url="https://x/pull/7",
                  pr_state="merged")
        h.gh.close_issue(a)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open" and comments(h, u) == []  # not before the last one
        h.gh.close_issue(b, reason="not_planned")
        await h.rt.sync_now()
        await h.rt.sync_now()
        issue = h.gh.get_issue(u)
        assert issue.state == "closed" and issue.state_reason == "completed"
        summaries = [c for c in comments(h, u) if UMBRELLA_SUMMARY_MARKER in c]
        assert len(comments(h, u)) == 1 and len(summaries) == 1
        text = summaries[0]
        assert "https://x/pull/7" in text and "merged" in text and "closed, not planned" in text
        assert "$1.25" in text and "1,000 in" in text and f"tidy #{a}" in text and "follow-ups" in text
        assert "/follow-ups`" not in text and "Follow-ups in mifal" in text  # no code path GitHub cannot link
        await h.rt.stop()

    asyncio.run(main())


def test_a_closed_umbrella_leaves_the_board_at_once_not_at_the_next_sync(tmp_path):
    from mifal.board import build_board
    from mifal.runtime import umbrella as umbrella_mod

    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        await h.rt.start()
        await h.rt.sync_now()
        h.rt.create_umbrella_run(u, "default", [a])
        h.gh.close_issue(a)
        subs = h.gh.list_sub_issues(u)
        await umbrella_mod._maybe_close(h.rt, h.gh, h.gh.get_issue(u), subs)  # no sync pass after it
        assert h.gh.get_issue(u).state == "closed" and row(h, u).state == "closed" and not row(h, u).tracking
        board = build_board(h.project, h.engine, h.rt, "default")
        assert u not in [c.number for c in board.cards if c.column == "backlog"]
        await h.rt.stop()

    asyncio.run(main())


def test_an_open_umbrella_that_stopped_tracking_is_not_a_backlog_card_but_a_plain_ticket_is(tmp_path):
    from mifal.board import build_board

    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        plain = h.issue("plain", labels=())
        await h.rt.start()
        await h.rt.sync_now()
        h.rt.create_umbrella_run(u, "default", [a])
        with Session(h.engine) as s:
            r = s.get(IssueRow, u)
            r.tracking = False
            s.add(r)
            p = s.get(IssueRow, plain)
            p.workflow_id = "default"
            s.add(p)
            s.commit()
        cards = build_board(h.project, h.engine, h.rt, "default").cards
        assert u not in [c.number for c in cards if c.column == "backlog"]
        assert plain in [c.number for c in cards if c.column == "backlog"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_reopened_umbrella_is_not_closed_again_until_a_sub_ticket_changes(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = checklist_umbrella(h, [a, b])
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.close_issue(a)
        h.gh.close_issue(b)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        with h.gh._mutate() as s:  # a person reopens it
            next(i for i in s.issues if i.number == u).state = "open"
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"
        h.gh.close_issue(b, reason="not_planned")  # a sub-ticket changed
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        assert len([c for c in comments(h, u) if UMBRELLA_SUMMARY_MARKER in c]) == 1  # the marker stops a second one
        await h.rt.stop()

    asyncio.run(main())


def _fake(live) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(ctx_of(live).project).fake_github_state)


def test_create_task_links_the_sub_issues_and_marks_the_umbrella(live):
    tasks = [{"key": k, "title": f"Task {k}", "body": f"## Summary\n{k}"} for k in "ab"]
    res = live.post(f"{R}/issues/batch", json={"tasks": tasks, "workflow": "default"})
    assert res.status_code == 200, res.text
    out = res.json()
    a, b = (i["number"] for i in out["items"])
    u = out["umbrella"]["number"]
    fake = _fake(live)
    assert fake.get_issue(u).body.startswith(UMBRELLA_MARKER)
    assert [x.number for x in fake.list_sub_issues(u)] == [a, b]
    assert out["umbrella_error"] is None


def test_stack_umbrellas_setting_round_trips(live):
    body = live.get(f"{R}/settings").json()
    assert body["effective"]["stack_umbrellas"] is True and body["overrides"]["stack_umbrellas"] is None
    assert live.put(f"{R}/settings", json={"stack_umbrellas": False}).status_code == 200
    body = live.get(f"{R}/settings").json()
    assert body["effective"]["stack_umbrellas"] is False and body["overrides"]["stack_umbrellas"] is False


NEW_COLUMNS = ("umbrella", "parent", "no_stack", "tracking", "sub_done", "sub_total")


def test_the_umbrella_columns_upgrade_downgrade_and_upgrade_again(tmp_path):
    """ensure_columns is the migration: upgrade an old issues table, drop the columns again (the downgrade), upgrade."""
    from sqlalchemy import create_engine

    from mifal.db import REPO_TABLES, ensure_columns

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    issues = next(t for t in REPO_TABLES if t.name == "issues")
    old = [c for c in issues.columns if c.name not in NEW_COLUMNS]
    with engine.begin() as conn:
        conn.exec_driver_sql(f'CREATE TABLE issues ({", ".join(f"{c.name} {c.type.compile(dialect=engine.dialect)}" for c in old)})')
        conn.exec_driver_sql("INSERT INTO issues (number, title) VALUES (7, 'kept')")

    def columns() -> set[str]:
        with engine.begin() as conn:
            return {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("issues")')}

    added = ensure_columns(engine, REPO_TABLES)
    assert {a.removeprefix("issues.") for a in added if a.startswith("issues.")} >= set(NEW_COLUMNS)
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT title, umbrella, parent, tracking, sub_total FROM issues").one() == ("kept", 0, None, 0, 0)
    assert ensure_columns(engine, REPO_TABLES) == []  # idempotent
    with engine.begin() as conn:  # downgrade
        conn.exec_driver_sql('DROP INDEX IF EXISTS "ix_issues_parent"')
        for name in NEW_COLUMNS:
            conn.exec_driver_sql(f'ALTER TABLE issues DROP COLUMN "{name}"')
    assert not set(NEW_COLUMNS) & columns()
    ensure_columns(engine, REPO_TABLES)
    assert set(NEW_COLUMNS) <= columns()
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT title FROM issues").scalar() == "kept"
