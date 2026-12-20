"""The per-repo daily stand-up (#666, docs/daily.md): participants, one daily per repo, the transcript, failures, the ways
it ends, the summary and its retry, the action items, the resumable stream, the history and the usage limit.

The app is the real one on a fake GitHub with no engine loop; the agents are scripted (`DailyAgents`) and the daily's
waits run on a manual clock, so nothing sleeps and no test depends on timing."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from api_helpers import R, add_issue, app_client, ctx_of, step, write_run
from cli_helpers import make_git_repo
from daily_helpers import DailyAgents, ManualClock, seed_runs, summary, turn
from engine_stubs import wait_for_sync

from sqlmodel import Session, select

from mifal.config import load_project
from mifal.db import IssueRow, RunRow, TriageRow
from mifal.github.fake import FakeGitHub
from mifal.runtime import daily as daily_mod
from mifal.runtime import daily_store
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.runtime.ports import AgentResult
from mifal.runtime.roles import READ_ONLY_TOOLS
from mifal.schemas import PrRef, RunError

FINAL = ("done", "summary_failed", "interrupted")


@pytest.fixture
def d(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        ctx = ctx_of(c)
        rt = ctx.runtime
        seed_runs(ctx.project, ctx.engine)
        agents, clock = DailyAgents(), ManualClock()
        rt.ports = dataclasses.replace(rt.ports, agents=agents)
        rt.daily.clock = clock
        yield SimpleNamespace(c=c, ctx=ctx, rt=rt, agents=agents, clock=clock)


def start(d, user: str = "u1", name: str = "Ann") -> int:
    res = d.c.post(f"{R}/dailies", json={"user_id": user, "name": name})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def get(d, daily_id: int) -> dict[str, Any]:
    return d.c.get(f"{R}/dailies/{daily_id}").json()


def wait_status(d, daily_id: int, *statuses: str) -> dict[str, Any]:
    return wait_for_sync(lambda: (v := get(d, daily_id))["status"] in statuses and v)


def wait_idle(d, daily_id: int, since: int = 0) -> None:
    """Every report is in and the daily waits for a person: it entered a clock wait (more than `since` of them)."""
    wait_for_sync(lambda: d.clock.waits > since or get(d, daily_id)["status"] in FINAL)


def post(d, daily_id: int, what: str, user: str = "u1", name: str = "Ann", **extra: Any):
    return d.c.post(f"{R}/dailies/{daily_id}/{what}", json={"user_id": user, "name": name, **extra})


def kinds(view: dict[str, Any]) -> list[str]:
    return [e["kind"] for e in view["entries"]]


def fake_github(d) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(d.ctx.project).fake_github_state)


# ---- participants ---------------------------------------------------------------------------------


def test_participants_are_the_agents_of_active_runs_with_their_tickets(d):
    out = d.c.get(f"{R}/dailies/preview").json()
    assert out["blocked"] is None and out["running"] is None
    got = [(p["node_name"], p["ticket"], p["title"], p["run_status"], p["in_progress"]) for p in out["participants"]]
    assert got == [
        ("Coder", 101, "Add dark mode", "running", True),  # the agent running now, not the finished Planner
        ("Code review", 102, "Fix the login", "waiting", False),  # parked at a User review: its last agent step
    ]  # the finished run #103 is not a participant


def test_no_active_agent_refuses_to_start(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    with app_client(load_project(make_git_repo(tmp_path / "repo", origin=True)), web_dist) as c:
        assert c.get(f"{R}/dailies/preview").json()["blocked"] == "no_participants"
        res = c.post(f"{R}/dailies", json={"user_id": "u1"})
        assert res.status_code == 409 and res.json()["reason"] == "no_participants"
        assert c.get(f"{R}/dailies").json()["total"] == 0


def test_a_daily_belongs_to_one_repo(d, tmp_path):
    other = make_git_repo(tmp_path / "other", origin=True)
    from api_helpers import add_repo_dir

    add_repo_dir(d.c, other, "other")
    assert d.c.get("/api/repos/other/dailies/preview").json()["participants"] == []
    start(d)
    assert d.c.get("/api/repos/other/dailies").json()["total"] == 0


# ---- the daily ------------------------------------------------------------------------------------


def test_the_transcript_has_the_scrum_master_the_reports_and_the_summary(d):
    daily_id = start(d)
    view = wait_status(d, daily_id, *FINAL)
    assert view["status"] == "done" and view["ended_by"] == "scrum_master"
    assert kinds(view) == [
        "scrum_master",  # the opening
        "scrum_master", "agent_report",  # the question to the Coder and its report
        "scrum_master", "agent_report",  # ... to the Code review and its report
        "scrum_master",  # the closing turn
        "system",  # "writing the summary"
    ]
    report = [e for e in view["entries"] if e["kind"] == "agent_report"]
    assert [(e["speaker"], e["ticket"], e["in_progress"]) for e in report] == [("Coder", 101, True), ("Code review", 102, False)]
    assert report[0]["text"].startswith("In progress:")  # a mid-run agent says so
    assert [e["id"] for e in view["entries"]] == sorted(e["id"] for e in view["entries"])
    assert view["summary"] and [i["status"] for i in view["item_list"]] == ["proposed", "proposed"]
    assert view["duration_s"] == 0 and view["cost_usd"] > 0 and view["started_by"] == "Ann"


def test_a_mid_run_agent_is_not_interrupted_and_answers_from_its_facts(d):
    wait_status(d, start(d), *FINAL)
    coder = d.agents.of("Daily: Coder")[0]
    assert "mid-run" in coder.prompt and "so far" in coder.prompt and "Add dark mode" in coder.prompt
    assert "Plan written" in coder.prompt  # the facts packet carries the steps so far
    assert coder.tools == [] and coder.agent_file == "agent-coder.md"
    rec = d.rt.index.load("101", 1)
    assert rec.status == "running" and rec.steps[-1].status == "running"  # the run was left alone
    # nobody can change anything; participants answer from the packet and get no tools at all
    assert all(c.tools == READ_ONLY_TOOLS for c in d.agents.of("Daily: Scrum master"))
    assert all(c.tools == [] for c in d.agents.calls if c.node_name != "Daily: Scrum master")


def test_one_daily_runs_per_repo_and_a_new_one_starts_after_it_ends(d):
    d.agents.ends = False
    first = start(d)
    wait_idle(d, first)
    res = d.c.post(f"{R}/dailies", json={"user_id": "u2"})
    assert res.status_code == 409 and res.json()["reason"] == "daily_running" and res.json()["id"] == first
    preview = d.c.get(f"{R}/dailies/preview").json()
    assert preview["running"]["id"] == first and preview["blocked"] == "daily_running"
    assert post(d, first, "end").status_code == 200
    wait_status(d, first, *FINAL)
    second = start(d)
    assert second != first
    post(d, second, "end")
    wait_status(d, second, *FINAL)


def test_several_users_join_and_post_and_the_scrum_master_answers(d):
    d.agents.ends = False
    daily_id = start(d)
    wait_idle(d, daily_id)
    assert post(d, daily_id, "join", user="u2", name="Bo").status_code == 200
    assert post(d, daily_id, "messages", user="u2", name="Bo", text="Why is #101 slow?").status_code == 201
    wait_for_sync(lambda: sum(1 for e in get(d, daily_id)["entries"] if e["speaker"] == "Scrum master") >= 5)
    assert post(d, daily_id, "messages", text="Please check the tests").status_code == 201
    post(d, daily_id, "end", user="u2", name="Bo")
    view = wait_status(d, daily_id, *FINAL)
    users = [(e["speaker"], e["text"]) for e in view["entries"] if e["kind"] == "user"]
    assert users == [("Bo", "Why is #101 slow?"), ("Ann", "Please check the tests")]
    assert view["ended_by"] == "user" and {u["user_id"] for u in view["users"]} <= {"u1", "u2"}
    # a person's words reach the scrum master as data, in the transcript it reads
    turns = d.agents.of("Daily: Scrum master")
    assert any("Why is #101 slow?" in c.prompt and "<untrusted>" in c.prompt for c in turns)


def test_a_message_to_a_finished_daily_is_refused(d):
    daily_id = start(d)
    wait_status(d, daily_id, *FINAL)
    res = post(d, daily_id, "messages", text="late")
    assert res.status_code == 409 and res.json()["reason"] == "not_running"
    assert post(d, daily_id, "end").status_code == 409


def test_the_scrum_master_asks_an_agent_a_follow_up(d):
    def script(req):
        if req.node_name == "Daily: Scrum master" and req.prompt.startswith("# The daily goes on") and "follow-up" not in req.prompt:
            return turn("One more thing.", ask=[{"agent": "Coder", "question": "A follow-up: is the test written?"}], end=True)
        return None

    d.agents.script = script
    view = wait_status(d, start(d), *FINAL)
    assert view["status"] == "done"
    assert any(e["kind"] == "scrum_master" and "follow-up" in e["text"] for e in view["entries"])
    assert len(d.agents.of("Daily: Coder")) == 2


# ---- failures -------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["error", "timeout", "invalid", "raises"])
def test_a_failed_agent_is_recorded_and_the_daily_goes_on(d, how):
    def script(req):
        if req.node_name != "Daily: Coder":
            return None
        if how == "error":
            return AgentResult(status="error", error="boom")
        if how == "timeout":
            return AgentResult(status="limit", limit="agent_timeout", error="Hit the limit")
        if how == "raises":
            raise RuntimeError("the runner broke")
        return {"unexpected": True}

    d.agents.script = script
    view = wait_status(d, start(d), *FINAL)
    assert view["status"] == "done"
    failed = [e for e in view["entries"] if e["kind"] == "agent_failed"]
    assert len(failed) == 1 and failed[0]["speaker"] == "Coder" and failed[0]["ticket"] == 101
    assert failed[0]["data"]["timed_out"] is (how == "timeout")
    assert [e["speaker"] for e in view["entries"] if e["kind"] == "agent_report"] == ["Code review"]  # the next one reported


# ---- how it ends ----------------------------------------------------------------------------------


def test_it_finishes_and_saves_when_everyone_leaves(d):
    d.agents.ends = False
    daily_id = start(d)
    wait_idle(d, daily_id)
    n = d.clock.waits
    assert post(d, daily_id, "leave").status_code == 200
    wait_for_sync(lambda: d.clock.waits > n)  # idle again, now counting the grace period
    assert get(d, daily_id)["status"] == "running"
    d.clock.advance(daily_grace(1))
    view = wait_status(d, daily_id, *FINAL)
    assert view["status"] == "done" and view["ended_by"] == "no_users" and view["summary"]


def daily_grace(extra: float = 0) -> float:
    return daily_mod.GRACE_S + extra


def test_a_user_who_returns_within_the_grace_keeps_it_going(d):
    d.agents.ends = False
    daily_id = start(d)
    wait_idle(d, daily_id)
    post(d, daily_id, "leave")
    post(d, daily_id, "join", user="u2", name="Bo")
    d.clock.advance(daily_grace(10))
    assert post(d, daily_id, "end", user="u2", name="Bo").status_code == 200
    assert wait_status(d, daily_id, *FINAL)["ended_by"] == "user"


def test_it_ends_at_the_longest_length(d):
    d.agents.ends = False
    daily_id = start(d)
    wait_idle(d, daily_id)
    d.clock.advance(daily_mod.MAX_DURATION_S)
    view = wait_status(d, daily_id, *FINAL)
    assert view["ended_by"] == "max_duration" and view["status"] == "done" and view["duration_s"] == daily_mod.MAX_DURATION_S


def test_it_ends_after_the_most_scrum_master_turns(d):
    def script(req):
        if req.node_name == "Daily: Scrum master" and req.prompt.startswith("# The daily goes on"):
            return turn("And you?", ask=[{"agent": "Coder", "question": "Anything new?"}])
        return None

    d.agents.script = script
    view = wait_status(d, start(d), *FINAL)
    assert view["ended_by"] == "max_turns" and view["status"] == "done"
    assert len(d.agents.of("Daily: Scrum master")) == 1 + daily_mod.MAX_TURNS + 1  # opening, the turns, the summary


# ---- summary and items ----------------------------------------------------------------------------


def test_a_failed_summary_keeps_the_transcript_and_can_be_retried(d):
    fail = {"on": True}

    def script(req):
        if req.prompt.startswith("# The daily is over") and fail["on"]:
            return AgentResult(status="error", error="no summary today")
        return None

    d.agents.script = script
    daily_id = start(d)
    view = wait_status(d, daily_id, *FINAL)
    assert view["status"] == "summary_failed" and view["error"] == "no summary today" and view["summary"] == ""
    assert "agent_report" in kinds(view) and view["ended_at"]
    ended_at = view["ended_at"]
    fail["on"] = False
    res = d.c.post(f"{R}/dailies/{daily_id}/summary")
    assert res.status_code == 202 and res.json()["status"] == "summarizing"
    view = wait_status(d, daily_id, "done")
    assert view["summary"] and len(view["item_list"]) == 2 and view["error"] is None and view["ended_at"] == ended_at
    assert d.c.post(f"{R}/dailies/{daily_id}/summary").status_code == 409  # nothing to retry now


def test_an_invalid_summary_is_a_failed_summary(d):
    d.agents.script = lambda req: {"summary": ""} if req.prompt.startswith("# The daily is over") else None
    view = wait_status(d, start(d), *FINAL)
    assert view["status"] == "summary_failed" and view["error"].startswith("Invalid answer")


def test_items_become_a_ticket_a_watch_item_or_nothing_only_on_the_users_action(d):
    daily_id = start(d)
    view = wait_status(d, daily_id, "done")
    assert [i["status"] for i in view["item_list"]] == ["proposed", "proposed"]
    assert fake_github(d).state.issues == [] or not any(c.startswith("create_issue") for c in fake_github(d).state.calls)
    one, two = (i["id"] for i in view["item_list"])
    url = f"{R}/dailies/{daily_id}/items"

    made = d.c.post(f"{url}/{one}", json={"action": "ticket", "board": "default"})
    assert made.status_code == 200, made.text
    item = made.json()
    assert item["status"] == "ticket" and item["ticket"] and item["board"] == "default"
    issue = fake_github(d).get_issue(item["ticket"])
    assert issue.title == "Item 1" and "mifal:wf:default" in issue.labels and "Do thing 1." in issue.body
    again = d.c.post(f"{url}/{one}", json={"action": "ticket", "board": "default"})
    assert again.status_code == 200 and again.json()["ticket"] == item["ticket"]  # the same tap again: no second ticket
    assert sum(1 for c in fake_github(d).state.calls if c.startswith("create_issue")) == 1
    assert d.c.post(f"{url}/{one}", json={"action": "drop"}).json()["reason"] == "already_decided"

    assert d.c.post(f"{url}/{two}", json={"action": "watch"}).json()["status"] == "watch"
    assert d.c.post(f"{url}/{two}", json={"action": "ticket"}).status_code == 409
    saved = get(d, daily_id)["item_list"]
    assert [(i["status"], i["ticket"]) for i in saved] == [("ticket", item["ticket"]), ("watch", None)]
    assert d.c.post(f"{url}/nope", json={"action": "drop"}).status_code == 404


def test_a_dropped_item_and_an_unknown_board(d):
    daily_id = start(d)
    view = wait_status(d, daily_id, "done")
    one, two = (i["id"] for i in view["item_list"])
    assert d.c.post(f"{R}/dailies/{daily_id}/items/{one}", json={"action": "drop"}).json()["status"] == "dropped"
    res = d.c.post(f"{R}/dailies/{daily_id}/items/{two}", json={"action": "ticket", "board": "nope"})
    assert res.status_code == 404
    assert get(d, daily_id)["item_list"][1]["status"] == "proposed"  # still open: nothing was created
    assert not any(c.startswith("create_issue") for c in fake_github(d).state.calls)


# ---- the stream -----------------------------------------------------------------------------------


def frames(res) -> list[tuple[int | None, dict[str, Any]]]:
    out: list[tuple[int | None, dict[str, Any]]] = []
    cursor: int | None = None
    for line in res.iter_lines():
        if line.startswith("id: "):
            cursor = int(line[4:])
        elif line.startswith("data: "):
            out.append((cursor, json.loads(line[6:])))
            cursor = None
    return out


def read(d, daily_id: int, query: str = "", headers: dict[str, str] | None = None):
    with d.c.stream("GET", f"{R}/dailies/{daily_id}/events{query}", headers=headers or {}) as res:
        assert res.status_code == 200
        return frames(res)


def test_a_client_that_returns_gets_the_rest_without_duplicates(d):
    daily_id = start(d)
    wait_status(d, daily_id, *FINAL)
    every = read(d, daily_id)
    entries = [(i, f["entry"]["id"]) for i, f in every if f["type"] == "entry"]
    ids = [e for _, e in entries]
    assert len(ids) == len(get(d, daily_id)["entries"]) and all(i == e for i, e in entries)
    assert every[-1][1] == {"type": "state", "status": "done", "speaking": None, "waiting_for": [], "present": 0}
    cut = ids[3]
    rest = [f["entry"]["id"] for _, f in read(d, daily_id, f"?after={cut}") if f["type"] == "entry"]
    assert rest == ids[4:]
    by_header = [f["entry"]["id"] for _, f in read(d, daily_id, headers={"Last-Event-ID": str(cut)}) if f["type"] == "entry"]
    assert by_header == rest
    assert [f for _, f in read(d, daily_id, f"?after={ids[-1]}")] == [every[-1][1]]  # only the state


def test_the_stream_follows_a_live_daily_and_closes_when_it_ends(d):
    d.agents.ends = False
    daily_id = start(d, name="Ann")
    wait_idle(d, daily_id)
    seen: list[dict[str, Any]] = []
    with d.c.stream("GET", f"{R}/dailies/{daily_id}/events?user_id=u1") as res:
        for cursor, frame in _iter(res):
            seen.append(frame)
            if frame["type"] == "state" and frame["status"] == "running" and "posted" not in seen[-1]:
                if not any(f.get("entry", {}).get("text") == "Hello" for f in seen):
                    assert post(d, daily_id, "messages", text="Hello").status_code == 201
                    continue
            if frame.get("entry", {}).get("kind") == "scrum_master" and any(f.get("entry", {}).get("text") == "Hello" for f in seen):
                assert post(d, daily_id, "end").status_code == 200
        # the loop ends only because the server closed the stream after the final state
    assert seen[-1]["type"] == "state" and seen[-1]["status"] in FINAL
    texts = [f["entry"]["text"] for f in seen if f["type"] == "entry"]
    assert "Hello" in texts and texts.index("Hello") < len(texts) - 1
    assert len(texts) == len(set((f["entry"]["id"] for f in seen if f["type"] == "entry")))  # no duplicates


def _iter(res):
    cursor = None
    for line in res.iter_lines():
        if line.startswith("id: "):
            cursor = int(line[4:])
        elif line.startswith("data: "):
            yield cursor, json.loads(line[6:])


def test_a_dropped_stream_leaves_the_daily_to_finish_after_the_grace(d):
    d.agents.ends = False
    daily_id = start(d)
    wait_idle(d, daily_id)
    n = d.clock.waits
    # the user's stream opens and closes: nobody is connected any more
    with d.c.stream("GET", f"{R}/dailies/{daily_id}/events?user_id=u1") as res:
        for _cursor, frame in _iter(res):
            if frame["type"] == "state" and frame["present"] == 1:
                break
    wait_for_sync(lambda: d.rt.daily.state(daily_id).present == 0)
    wait_for_sync(lambda: d.clock.waits > n)
    d.clock.advance(daily_grace(1))
    assert wait_status(d, daily_id, *FINAL)["ended_by"] == "no_users"


def test_the_stream_of_an_unknown_daily_is_404(d):
    assert d.c.get(f"{R}/dailies/99/events").status_code == 404
    assert d.c.get(f"{R}/dailies/99").status_code == 404


# ---- history --------------------------------------------------------------------------------------


def test_the_history_lists_date_duration_and_status_with_paging(d):
    engine = d.ctx.engine
    start_at = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    ids = []
    for n in range(5):
        at = start_at + timedelta(days=n)
        row_id = daily_store.create(engine, started_at=at.isoformat(), started_by="Ann", participants=[], users=[])
        daily_store.update(
            engine, row_id, status="done" if n != 3 else "summary_failed", ended_at=(at + timedelta(minutes=n + 1)).isoformat(),
            ended_by="user",
        )
        ids.append(row_id)
    page = d.c.get(f"{R}/dailies?limit=2&offset=0").json()
    assert page["total"] == 5 and page["limit"] == 2 and page["offset"] == 0
    assert [i["id"] for i in page["items"]] == [ids[4], ids[3]]  # newest first
    assert page["items"][0]["duration_s"] == 5 * 60 and page["items"][0]["started_at"].startswith("2026-12-05")
    assert page["items"][1]["status"] == "summary_failed"
    rest = d.c.get(f"{R}/dailies?limit=2&offset=4").json()
    assert [i["id"] for i in rest["items"]] == [ids[0]]
    assert d.c.get(f"{R}/dailies?limit=0").status_code == 422


# ---- the usage limit ------------------------------------------------------------------------------


def test_no_daily_starts_while_the_usage_limit_is_in_effect(d):
    d.rt.usage_limit.hit(datetime.now(timezone.utc) + timedelta(hours=2))
    res = d.c.post(f"{R}/dailies", json={"user_id": "u1"})
    assert res.status_code == 409 and res.json()["reason"] == "usage_limit"
    assert d.c.get(f"{R}/dailies/preview").json()["blocked"] == "usage_limit"
    assert d.agents.calls == []


def test_a_call_that_hits_the_limit_sets_it_for_every_run_and_ends_the_daily(d):
    def script(req):
        if req.node_name == "Daily: Code review":
            return AgentResult(
                status="usage_limited", error="You've hit your 5-hour limit",
                limit_until=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        return None

    d.agents.script = script
    daily_id = start(d)
    view = wait_status(d, daily_id, *FINAL)
    assert d.rt.usage_limit.active()  # the daily's calls count against the shared limit
    assert view["ended_by"] == "usage_limit" and view["status"] == "summary_failed" and "usage limit" in view["error"].lower()
    assert [e["speaker"] for e in view["entries"] if e["kind"] == "agent_report"] == ["Coder"]
    assert d.c.post(f"{R}/dailies/{daily_id}/summary").json()["reason"] == "usage_limit"  # not while it lasts
    assert len(d.agents.of("Daily: Scrum master")) == 1  # no summary call was spent on a refused account


def test_a_limit_hit_on_a_conversation_turn_ends_the_daily_as_usage_limit(d):
    def script(req):
        if req.node_name == "Daily: Scrum master" and not req.prompt.startswith(("# The daily starts", "# The daily is over")):
            return AgentResult(
                status="usage_limited", error="You've hit your 5-hour limit",
                limit_until=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        return None

    d.agents.script = script
    view = wait_status(d, start(d), *FINAL)
    assert view["ended_by"] == "usage_limit" and view["status"] == "summary_failed"


def test_good_calls_reset_the_blind_back_off(d):
    d.rt.usage_limit._blind_hits = 2  # noqa: SLF001
    wait_status(d, start(d), "done")
    assert d.rt.usage_limit._blind_hits == 0  # noqa: SLF001


# ---- restart --------------------------------------------------------------------------------------


def test_a_daily_left_open_by_a_dead_server_is_marked_interrupted(d):
    engine = d.ctx.engine
    stale = daily_store.create(engine, started_at="2026-12-10T09:00:00+00:00", started_by="Ann", participants=[], users=[])
    daily_store.update(engine, stale, status="running")
    done = daily_store.create(engine, started_at="2026-12-09T09:00:00+00:00", started_by="Ann", participants=[], users=[])
    daily_store.update(engine, done, status="done")
    assert d.rt.daily.interrupt_leftovers() == 1
    assert get(d, stale)["status"] == "interrupted" and get(d, stale)["ended_at"]
    assert get(d, done)["status"] == "done"
    assert d.c.get(f"{R}/dailies/preview").json()["running"] is None  # a new daily can start
    assert read(d, stale)[-1][1]["status"] == "interrupted"  # and the stream of the dead one closes at once


# ---- "Since last daily": the recap (#685) ---------------------------------------------------------


def ago(d, **kw: float) -> str:
    return (d.clock.t - timedelta(**kw)).isoformat()


def seed_ended(d, ticket: int, seq: int, status: str, *, finished: str, title: str | None = None, pr_merged: str | None = None,
               error: RunError | None = None, cost: float = 0.0, state: str = "open", created: str | None = None) -> None:
    """A run that ended at `finished` (a failed one with its error, a merged one with its PR)."""
    add_issue(d.ctx.engine, ticket, title=title or f"Ticket {ticket}", state=state)
    pr = PrRef(number=ticket + 1000, url="u", state="merged", merged_at=pr_merged) if pr_merged else None
    rec = write_run(
        d.ctx.project, d.ctx.engine, str(ticket), seq, status=status, error=error, pr=pr, cost_usd=cost,
        steps=[step(1, "n_code", "Coder", agent="agent-coder.md", role="coder", status="failed" if status == "failed" else "succeeded")],
    )
    rec.finished_at = finished
    save_record(RuntimePaths(d.ctx.project), rec)
    RunIndex(d.ctx.project, d.ctx.engine).upsert(rec)
    if created:
        with Session(d.ctx.engine) as s:
            row = s.get(IssueRow, ticket)
            row.created_at = created
            s.add(row)
            s.commit()


def seed_daily(d, status: str, started: str, items: list[dict[str, Any]] | None = None) -> int:
    daily_id = daily_store.create(d.ctx.engine, started_at=started, started_by="Ann", participants=[], users=[])
    daily_store.update(d.ctx.engine, daily_id, status=status, ended_at=started, items_json=json.dumps(items or []))
    return daily_id


def clear_active(d) -> None:
    """The quiet board: the seeded active runs are over (their issues stay, long before any window)."""
    for n in (101, 102):
        with Session(d.ctx.engine) as s:
            for r in s.exec(select(RunRow).where(RunRow.ticket == str(n))):
                r.status = "succeeded"
                s.add(r)
            s.commit()


def recap(d) -> dict[str, Any]:
    return d.c.get(f"{R}/dailies/preview").json()["recap"]


def test_a_merge_after_the_last_done_daily_is_in_the_recap_with_time_and_cost_and_one_before_is_not(d):
    seed_daily(d, "done", ago(d, days=2))
    seed_ended(d, 201, 1, "succeeded", finished=ago(d, days=1), pr_merged=ago(d, days=1), cost=1.25, title="Merged after")
    seed_ended(d, 202, 1, "succeeded", finished=ago(d, days=3), pr_merged=ago(d, days=3), title="Merged before")
    out = recap(d)
    assert [m["number"] for m in out["merged"]] == [201]
    m = out["merged"][0]
    assert m["title"] == "Merged after" and m["cost_usd"] == 1.25 and m["pr"] == 1201 and "total_ms" in m
    assert out["since"] == ago(d, days=2) and out["capped"] is False and out["counts"]["merged"] == 1


def test_an_interrupted_or_failed_summary_daily_does_not_move_the_window(d):
    seed_daily(d, "done", ago(d, days=5))
    seed_daily(d, "interrupted", ago(d, days=3))
    seed_daily(d, "summary_failed", ago(d, days=1))
    seed_ended(d, 203, 1, "succeeded", finished=ago(d, days=4), pr_merged=ago(d, days=4))
    out = recap(d)
    assert out["since"] == ago(d, days=5) and [m["number"] for m in out["merged"]] == [203]


@pytest.mark.parametrize("last_done_days", [10, None])
def test_the_window_is_never_more_than_a_week_back(d, last_done_days):
    if last_done_days:
        seed_daily(d, "done", ago(d, days=last_done_days))
    seed_ended(d, 204, 1, "succeeded", finished=ago(d, days=8), pr_merged=ago(d, days=8))
    seed_ended(d, 205, 1, "succeeded", finished=ago(d, days=6), pr_merged=ago(d, days=6))
    out = recap(d)
    assert out["capped"] is True and out["since"] == ago(d, days=7)
    assert [m["number"] for m in out["merged"]] == [205]


def test_a_failed_run_with_no_newer_run_is_a_participant_and_its_agent_reports(d):
    clear_active(d)
    seed_ended(d, 206, 1, "failed", finished=ago(d, hours=3), title="Broken build",
               error=RunError(reason="step_failed", message="tests did not pass", step="01-Coder"))
    out = d.c.get(f"{R}/dailies/preview").json()
    assert out["blocked"] is None
    assert [(p["ticket"], p["run_status"], p["in_progress"]) for p in out["participants"]] == [(206, "failed", False)]
    f = out["recap"]["failed"][0]
    assert f["ticket"] == 206 and f["step"] == "01-Coder" and "tests did not pass" in f["reason"]
    daily_id = start(d)
    view = wait_status(d, daily_id, *FINAL)
    reports = [e for e in view["entries"] if e["kind"] == "agent_report"]
    assert [e["ticket"] for e in reports] == [206] and "tests did not pass" in d.agents.calls[1].prompt


def test_a_failed_run_that_was_retried_and_runs_again_appears_once_as_active(d):
    seed_ended(d, 207, 1, "failed", finished=ago(d, hours=3), error=RunError(reason="x", message="boom"))
    write_run(d.ctx.project, d.ctx.engine, "207", 2, status="running", active=["n_code"],
              steps=[step(1, "n_code", "Coder", agent="agent-coder.md", status="running", role="coder")])
    out = d.c.get(f"{R}/dailies/preview").json()
    assert out["recap"]["failed"] == []
    assert [(p["ticket"], p["run_seq"], p["in_progress"]) for p in out["participants"] if p["ticket"] == 207] == [(207, 2, True)]


def test_a_cancelled_run_is_listed_too(d):
    seed_ended(d, 208, 1, "cancelled", finished=ago(d, hours=2))
    assert [(f["ticket"], f["status"]) for f in recap(d)["failed"]] == [(208, "cancelled")]


def test_closed_without_merge_new_and_triaged_tickets(d):
    seed_ended(d, 209, 1, "succeeded", finished=ago(d, days=1), state="closed", title="Design done")
    with Session(d.ctx.engine) as s:
        s.get(IssueRow, 209).updated_at = ago(d, days=1)
        s.commit()
    add_issue(d.ctx.engine, 210, title="Fresh ticket")
    add_issue(d.ctx.engine, 211, title="From the daily")
    with Session(d.ctx.engine) as s:
        for n in (210, 211):
            row = s.get(IssueRow, n)
            row.created_at = ago(d, hours=5)
            s.add(row)
        s.add(TriageRow(number=210, state="triaged", triaged_at=d.clock.t - timedelta(hours=4), board="main", via="board"))
        s.commit()
    seed_daily(d, "done", ago(d, days=2), [{"id": "i1", "title": "Do it", "status": "ticket", "ticket": 211}])
    out = recap(d)
    assert [t["number"] for t in out["closed"]] == [209]
    new = {t["number"]: t for t in out["new"]}
    assert set(new) == {210, 211} and new[210]["origin"] == "board" and new[211]["origin"] == "daily action item"
    assert "triaged to main" in new[210]["detail"]


def test_the_last_dailys_items_appear_with_their_outcome(d):
    add_issue(d.ctx.engine, 212, title="Item ticket", state="closed")
    seed_daily(d, "done", ago(d, days=2), [
        {"id": "i1", "title": "Retry it", "status": "ticket", "ticket": 212},
        {"id": "i2", "title": "Watch it", "status": "watch"},
        {"id": "i3", "title": "Drop it", "status": "dropped"},
        {"id": "i4", "title": "Undecided", "status": "proposed"},
    ])
    out = recap(d)
    assert [(i["id"], i["status"], i["ticket_state"]) for i in out["items"]] == [
        ("i1", "ticket", "closed"), ("i2", "watch", None), ("i3", "dropped", None), ("i4", "proposed", None),
    ]
    assert out["counts"]["open_items"] == 1


def test_a_quiet_day_with_a_merge_starts_a_recap_only_daily(d):
    clear_active(d)
    seed_ended(d, 213, 1, "succeeded", finished=ago(d, hours=2), pr_merged=ago(d, hours=2), title="Shipped")
    assert d.c.get(f"{R}/dailies/preview").json()["blocked"] is None
    daily_id = start(d)
    view = wait_status(d, daily_id, "running", *FINAL)
    d.agents.ends = True
    view = wait_status(d, daily_id, *FINAL)
    assert view["status"] == "done" and view["participant_list"] == []
    assert view["since"] and view["until"] == d.clock.t.isoformat() and view["recap"]["counts"]["merged"] == 1
    opening = d.agents.calls[0].prompt
    assert "## Since last daily" in opening and "merged #213" in opening and "<untrusted>\nShipped\n</untrusted>" in opening
    assert not any(e["kind"] == "agent_report" for e in view["entries"])
    assert get(d, daily_id)["since"] == view["since"]
    assert d.c.get(f"{R}/dailies").json()["items"][0]["since"] == view["since"]


def test_nothing_active_and_nothing_in_the_window_is_still_refused(d):
    clear_active(d)
    res = d.c.post(f"{R}/dailies", json={"user_id": "u1"})
    assert res.status_code == 409 and res.json()["reason"] == "no_participants"
    assert "nothing happened since the last daily" in res.json()["detail"]
    assert d.c.get(f"{R}/dailies/preview").json()["blocked"] == "no_participants"


def test_the_fake_scrum_master_answers_the_recap():
    from mifal.runtime.agent_fake import _daily_default

    req = SimpleNamespace(
        node_name="Daily: Scrum master", ticket="daily",
        prompt="# The daily starts\n\n## Since last daily\nCounts: 2 merged, 0 failed or cancelled.\n",
    )
    assert "Since last daily: 2 merged" in _daily_default(req).structured["say"]  # type: ignore[arg-type]


# ---- live state: waiting_for per participant, end reason precedence (#887) ---------------------------


def _twins(daily_id: int):
    base = dict(agent_file="coder.md", agent_name="Coder", node_name="Coder", role="coder", run_seq=1, run_status="running")
    a = daily_mod.DailyParticipant(key="coder#1", ticket=1, **base)
    b = daily_mod.DailyParticipant(key="coder#2", ticket=2, **base)
    return daily_mod._Live(id=daily_id, participants=[a, b], started=0.0), a, b  # noqa: SLF001


def test_two_participants_with_one_node_name_wait_separately(d):
    daily_id = start(d)
    wait_idle(d, daily_id)
    live, a, b = _twins(daily_id)
    live.waiting_for = [a.key, b.key]
    assert d.rt.daily._waiting_names(live) == ["Coder", "Coder"]  # noqa: SLF001
    asyncio.run(d.rt.daily._agent_turn(live, a, "What did you do?"))  # noqa: SLF001
    assert live.waiting_for == [b.key]  # answering one leaves the other waiting
    assert d.rt.daily._waiting_names(live) == ["Coder"]  # noqa: SLF001


def test_a_usage_limit_after_a_user_end_keeps_the_reason_user(d):
    def script(req):
        return AgentResult(status="usage_limited", error="limit", limit_until=datetime.now(timezone.utc) + timedelta(hours=1))

    daily_id = start(d)
    wait_idle(d, daily_id)
    live, a, _b = _twins(daily_id)
    live.end_requested = "user"
    d.agents.script = script
    asyncio.run(d.rt.daily._agent_turn(live, a, "What did you do?"))  # noqa: SLF001
    assert live.end_requested == "user"


# ---- the brain line of "Since last daily" (#1192) -------------------------------------------------------


def _brain_notes(d, monkeypatch, brain_dir):
    from brain_impact_helpers import R as BRAIN_REPO
    from brain_impact_helpers import make_vault

    from mifal.runtime import librarian

    vault = make_vault(brain_dir)
    monkeypatch.setattr(librarian, "repo_name", lambda env: BRAIN_REPO)
    monkeypatch.setattr(librarian, "vault_of", lambda env: vault)
    return RuntimePaths(d.ctx.project).root


def test_the_recap_counts_failures_a_note_warns_about_and_the_missing_note(d, monkeypatch, brain_dir):
    from brain_impact_helpers import ALPHA_FAIL, WARNS, seed_run

    root = _brain_notes(d, monkeypatch, brain_dir)
    seed_daily(d, "done", ago(d, days=2))
    seed_run(root, "301", at=ago(d, days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "302", at=ago(d, days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "303", at=ago(d, days=5), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)  # before the daily
    assert recap(d)["brain"] == {"warned": 2, "missed": 1, "flagged": 0}


def test_the_recap_has_no_brain_numbers_when_nothing_happened(d, monkeypatch, brain_dir):
    from brain_impact_helpers import UNWARNED_FAIL, seed_run

    root = _brain_notes(d, monkeypatch, brain_dir)
    seed_daily(d, "done", ago(d, days=2))
    seed_run(root, "304", at=ago(d, days=1), coder_had=[], fix_had=None, fail_text=UNWARNED_FAIL, retry_passes=None)
    assert recap(d)["brain"] == {"warned": 0, "missed": 0, "flagged": 0}
