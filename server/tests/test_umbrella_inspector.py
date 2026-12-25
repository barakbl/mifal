"""Issue #828: the umbrella run, the flight inspector: the run, the map, sibling events, automatic notes and Undo."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from api_helpers import set_features
from engine_stubs import Harness, wait_for
from sqlmodel import Session
from test_issue_changes import Spy

from mifal.db import ManagerEventRow
from mifal.home import open_home
from mifal.runtime import inspector
from mifal.runtime.manager import apply, inspector_apply, store
from mifal.runtime.status_comment import INSPECTOR_MARKER
from mifal.schemas import AnswerReviewRequest, MoveIssueRequest

SHARED = "src/shared.py"


def handoff(*markers: str) -> str:
    text = "Changed the shared helper " + " ".join(markers)
    payload = json.dumps({"deviations": [{"text": text, "affects_criterion": None}], "deviation_affects": {text: "criterion 1"}})
    return f"Done.\n\n```mifal-handoff\n{payload}\n```\n"


def make(tmp_path, responses: list[dict[str, Any]] | None = None, **kw: Any) -> tuple[Harness, Spy]:
    h = Harness(tmp_path, defaults={}, responses=responses or [], **kw)
    home = open_home()
    object.__setattr__(h.project, "home", home.root)
    set_features(home, umbrellas=True)
    spy = Spy(h.agents)
    h.ports.agents = spy  # type: ignore[assignment]
    return h, spy


def coder_says(ticket: int, text: str) -> dict[str, Any]:
    return {"match": {"role": "coder", "ticket": str(ticket)}, "text": text}


def ready(h: Harness, number: int) -> Any:
    return h.rt.move_issue(number, MoveIssueRequest(to="ready", workflow="default"))


def umbrella_run(h: Harness, u: int):
    record = inspector.run_of(h.rt, u)
    assert record is not None
    return record


def inspector_calls(spy: Spy) -> list[Any]:
    return [r for r in spy.requests if r.role == "inspector"]


def waiting_runs(h: Harness) -> set[int]:
    return {int(r.ticket) for r in h.rt.index.waiting() if r.kind == "issue"}


def notes(h: Harness, u: int):
    return inspector.load_notes(h.paths, umbrella_run(h, u))


def comments(h: Harness, number: int) -> list[str]:
    return [c.body for c in h.gh.get_issue(number).comments if INSPECTOR_MARKER in c.body]


def action_events(h: Harness) -> list[ManagerEventRow]:
    return [e for e in store.events_of(h.engine, kinds=["action"]) if store.data_of(e).get("action") == "note_sibling"]


def test_ready_on_an_umbrella_creates_the_run_and_the_map(tmp_path):
    async def main():
        h, spy = make(tmp_path)
        a, b = h.issue("alpha", labels=()), h.issue("beta", labels=())
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [a, b])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await h.run_to_idle()
        record = umbrella_run(h, u)
        assert record.kind == "umbrella" and record.status == "waiting"
        assert [s.node_id for s in record.steps][0] == "map" and record.steps[0].status == "succeeded"
        text = (h.paths.run_dir(str(u), record.seq) / "map.md").read_text()
        assert f"#{a} alpha" in text and f"#{b} beta" in text
        assert (h.paths.run_dir(str(u), record.seq) / "journal.md").read_text().strip()
        assert inspector_calls(spy)[0].model == "claude-opus-5-6"
        await ready(h, u)  # a second Ready reuses the run
        await h.run_to_idle()
        assert [s.seq for s in h.rt.index.list(ticket=str(u)) if s.kind == "umbrella"] == [record.seq]
        await h.rt.stop()

    asyncio.run(main())


def test_no_run_when_the_toggle_is_off_and_none_for_a_plain_issue(tmp_path):
    async def main():
        h, _spy = make(tmp_path)
        set_features(open_home(), umbrellas=False)
        a = h.issue("alpha", labels=())
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [a])
        await h.rt.start()
        await h.rt.sync_now()
        await h.run_to_idle()
        assert inspector.run_of(h.rt, u) is None and inspector.run_of(h.rt, a) is None
        await h.rt.stop()

    asyncio.run(main())


def test_a_handoff_that_names_a_sibling_file_gives_one_note_in_one_wake_up(tmp_path):
    async def main():  # issue numbers: 1 is b, 2 is a (a fresh fake GitHub)
        # a's coder says its change touches b's file twice: one cause, one note
        h, spy = make(tmp_path, [coder_says(2, handoff("[fake:inspector-note=1]", "[fake:inspector-note=1]"))])
        b = h.issue(f"b [fake:files={SHARED}]")
        a = h.issue("a [fake:files=src/a.py]")
        assert (b, a) == (1, 2)
        await h.rt.start()
        await h.run_to_idle()  # both ran to the end: no umbrella yet
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b, a])
        await h.rt.sync_now()
        await ready(h, u)
        await h.run_to_idle()
        await h.run_to_idle()
        # the facts of both sub-tickets arrived together: one map call, one wake-up call
        assert len(inspector_calls(spy)) == 2
        got = notes(h, u)
        assert len(got) == 1 and got[0].sibling == b and got[0].state == "delivered" and got[0].source == a
        assert got[0].evidence.files == [SHARED]
        sent = comments(h, b)
        assert len(sent) == 1 and "Note from the umbrella inspector" in sent[0] and comments(h, a) == []
        events = [e for e in h.events(b) if e["type"] == "inspector.note"]
        assert len(events) == 1 and events[0]["data"]["evidence"]["files"] == [SHARED] and events[0]["data"]["why"]
        acts = action_events(h)
        assert len(acts) == 1 and store.data_of(acts[0])["why"] and store.data_of(acts[0])["auto"] is True
        assert acts[0].ticket == b
        journal = (h.paths.run_dir(str(u), umbrella_run(h, u).seq) / "journal.md").read_text()
        assert "note to #1 sent" in journal
        assert umbrella_run(h, u).status == "waiting"
        await h.rt.stop()

    asyncio.run(main())


def test_no_evidence_gives_no_note_and_the_page_says_why(tmp_path):
    async def main():
        h, spy = make(tmp_path, [coder_says(2, handoff("[fake:inspector-note=1:src/unrelated.py]"))])
        b = h.issue(f"b [fake:files={SHARED}]")
        a = h.issue("a [fake:files=src/a.py]")
        await h.rt.start()
        await h.run_to_idle()
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b, a])
        await h.rt.sync_now()
        await ready(h, u)
        await h.run_to_idle()
        await h.run_to_idle()
        assert notes(h, u) == [] and comments(h, b) == [] and action_events(h) == []
        why = [s.why for s in inspector.load_skipped(h.paths, umbrella_run(h, u))]
        assert any("does not name a file" in w for w in why)
        # a handoff that names nothing: the inspector acts on nothing
        assert not [e for e in h.events(b) if e["type"] == "inspector.note"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_note_reaches_a_live_run_and_a_run_that_has_not_started_and_undo_takes_it_back(tmp_path):
    async def main():
        # numbers: 1 blocker (not a sub-ticket), 2 b (asks, so it waits with its plan), 3 a (the one that deviates), 4 c (blocked)
        marks = "[fake:inspector-note=2] [fake:inspector-note=4:" + SHARED + "]"
        h, spy = make(tmp_path, [coder_says(3, handoff(marks))], autonomy=2, runtime_settings={"max_concurrent": 1})
        blocker = h.issue("somebody else's work", labels=())
        b = h.issue(f"b [fake:ask] [fake:files={SHARED}]", labels=())
        a = h.issue("a [fake:files=src/a.py]", labels=())
        c = h.gh.add_issue("c", body=f"Also changes {SHARED}.", labels=()).number
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        assert (blocker, b, a, c) == (1, 2, 3, 4)
        h.gh.set_sub_issues(u, [b, a, c])
        h.gh.set_blockers(c, [blocker])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        # a's Planner sees b's "[fake:ask]" title in the work in flight and asks too: it is answered, then it codes
        await wait_for(lambda: a in waiting_runs(h))
        await h.rt.answer_review(a, AnswerReviewRequest(answers=["ISO", "UTC"]))
        await wait_for(lambda: len(notes(h, u)) == 2 and umbrella_run(h, u).status == "waiting")
        got = {n.sibling: n for n in notes(h, u)}
        assert set(got) == {b, c} and all(n.state == "delivered" for n in got.values())
        assert h.record(b).status == "waiting" and h.record(c).status == "queued" and not h.record(c).steps
        assert len(comments(h, b)) == 1 and len(comments(h, c)) == 1
        assert got[c].delivered == "brief" and got[b].delivered.startswith("run ")
        # the live run keeps the note until its next step reads it
        pending = inspector.pending_notes(h.paths, h.record(b))
        assert list(pending) == [got[b].id]
        assert [e["type"] for e in h.events(c) if e["type"] == "inspector.note"] == ["inspector.note"]
        # Undo of the note to c: hidden, the comment is edited, it no longer reaches the brief
        by_ticket = {e.ticket: e for e in action_events(h)}
        ctx = _ctx(h)
        await apply.undo_event(ctx, by_ticket[c].id)
        assert {n.sibling: n.state for n in notes(h, u)}[c] == "hidden"
        assert comments(h, c) and "hidden" in comments(h, c)[0]
        assert inspector.notes_for_ticket(h.engine, h.rt.index, h.paths, c) == []
        assert store.data_of(store.get_event(h.engine, by_ticket[c].id))["undone"]
        # b answers its question: its next prompt carries the note, the one after does not
        await h.rt.answer_review(b, AnswerReviewRequest(answers=["ISO", "UTC"]))
        await wait_for(lambda: h.record(b).status == "succeeded")
        b_prompts = [r.prompt for r in spy.requests if r.ticket == str(b) and r.role in ("planner", "coder") and not r.resume_session]  # (#1474: not the repair of the questions, which resumes the Planner's session)
        assert "Fake: a sibling changed a shared file." in b_prompts[1]  # the re-plan
        assert all("Fake: a sibling changed a shared file." not in p for p in b_prompts[2:])
        assert inspector.pending_notes(h.paths, h.record(b)) == {}
        # c starts later: its Planner brief has no hidden note
        h.gh.set_blockers(c, [])
        await h.rt.sync_now()
        await wait_for(lambda: any(r.ticket == str(c) and r.role == "planner" for r in spy.requests))
        c_plan = next(r.prompt for r in spy.requests if r.ticket == str(c) and r.role == "planner")
        assert "From the umbrella inspector" not in c_plan
        await h.rt.stop()

    asyncio.run(main())


def test_a_note_for_a_sibling_without_a_run_is_in_its_planner_brief(tmp_path):
    async def main():
        h, spy = make(tmp_path, [coder_says(2, handoff("[fake:inspector-note=3:" + SHARED + "]"))], runtime_settings={"max_concurrent": 1})
        blocker = h.issue("elsewhere", labels=())
        a = h.issue("a [fake:files=src/a.py]", labels=())
        c = h.gh.add_issue("c", body=f"Also changes {SHARED}.", labels=()).number
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        assert (blocker, a, c) == (1, 2, 3)
        h.gh.set_sub_issues(u, [a, c])
        h.gh.set_blockers(c, [blocker])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await wait_for(lambda: len(notes(h, u)) == 1 if inspector.run_of(h.rt, u) else False)
        assert [n.sibling for n in notes(h, u)] == [c]
        h.gh.set_blockers(c, [])
        await h.rt.sync_now()
        await wait_for(lambda: h.record(c).status == "succeeded")
        brief = next(r.prompt for r in spy.requests if r.ticket == str(c) and r.role == "planner")
        assert "From the umbrella inspector" in brief and "Fake: a sibling changed a shared file." in brief
        await h.rt.stop()

    asyncio.run(main())


def test_off_sends_nothing_and_suggest_waits_for_a_click(tmp_path):
    async def main():
        for level in ("off", "suggest"):
            h, _spy = make(tmp_path / level, [coder_says(2, handoff("[fake:inspector-note=1]"))])
            _set_level(h, level)
            b = h.issue(f"b [fake:files={SHARED}]")
            a = h.issue("a [fake:files=src/a.py]")
            await h.rt.start()
            await h.run_to_idle()
            u = h.gh.add_issue("umbrella", body="", labels=()).number
            h.gh.set_sub_issues(u, [b, a])
            await h.rt.sync_now()
            await ready(h, u)
            await h.run_to_idle()
            await h.run_to_idle()
            assert comments(h, b) == [] and action_events(h) == []
            if level == "off":
                assert notes(h, u) == []
            else:
                pending = notes(h, u)
                assert [n.state for n in pending] == ["pending"]
                sent = await inspector_apply.send_pending(h.rt, u, pending[0].id)
                assert sent.state == "delivered" and len(comments(h, b)) == 1 and len(action_events(h)) == 1
            await h.rt.stop()

    asyncio.run(main())


def test_a_restart_while_parked_resumes_the_run_and_never_repeats_a_note(tmp_path):
    async def main():
        h, spy = make(tmp_path, [coder_says(2, handoff("[fake:inspector-note=1]"))])
        b = h.issue(f"b [fake:files={SHARED}]")
        a = h.issue("a [fake:files=src/a.py]")
        await h.rt.start()
        await h.run_to_idle()
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b, a])
        await h.rt.sync_now()
        await ready(h, u)
        await h.run_to_idle()
        await h.run_to_idle()
        assert len(notes(h, u)) == 1
        calls = len(inspector_calls(spy))
        await h.rt.stop()
        # a new runtime over the same home: the parked run is where it was, nothing is read or sent twice
        rt2 = h.make_runtime()
        h.rt = rt2
        await rt2.start()
        await h.run_to_idle()
        assert len(notes(h, u)) == 1 and len(comments(h, b)) == 1 and umbrella_run(h, u).status == "waiting"
        assert len(inspector_calls(spy)) == calls
        await h.rt.stop()

    asyncio.run(main())


def test_a_restart_with_unread_events_wakes_the_run(tmp_path):
    async def main():
        h, spy = make(tmp_path)
        b = h.issue(f"b [fake:files={SHARED}]", labels=())
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await h.run_to_idle()
        await h.run_to_idle()
        record = umbrella_run(h, u)
        done = len(inspector_calls(spy))
        # an event that arrived while the process was down: written to the list, not read
        events = inspector.load_events(h.paths, record)
        inspector._write(inspector.folder(h.paths, record) / "events.json", [*events, {
            "n": len(events) + 1, "at": "2026-01-01T00:00:00+00:00", "sub": b, "type": "plan_done", "detail": {"files": [SHARED]}}])
        await h.rt.stop()
        h.rt = h.make_runtime()
        await h.rt.start()
        await h.run_to_idle()
        assert len(inspector_calls(spy)) == done + 1
        assert inspector.pending_count(h.paths, umbrella_run(h, u)) == 0 and umbrella_run(h, u).status == "waiting"
        await h.rt.stop()

    asyncio.run(main())


def test_a_closed_umbrella_ends_its_run(tmp_path):
    async def main():
        h, _spy = make(tmp_path)
        b = h.issue("b")
        u = h.gh.add_issue("umbrella", body="", labels=()).number
        h.gh.set_sub_issues(u, [b])
        await h.rt.start()
        await h.rt.sync_now()
        await ready(h, u)
        await h.run_to_idle()
        h.gh.close_issue(b, None, "completed")
        await h.rt.sync_now()
        await h.rt.sync_now()
        assert umbrella_run(h, u).status == "succeeded"
        await h.rt.stop()

    asyncio.run(main())


def test_sibling_events_are_found_from_facts_and_filtered_by_the_plan(tmp_path):
    from mifal.schemas import InspectorEvidence, InspectorNoteOut

    out = lambda sibling, files, cause="c", source=1: InspectorNoteOut(  # noqa: E731
        sibling=sibling, cause=cause, source=source, evidence=InspectorEvidence(files=files))
    facts = {2: {"plan": {"files": ["src/api/", "web/*.ts"], "decisions": ["d1: Error format"], "contracts": ["orders"]}}, 3: {}}
    kept, dropped = inspector.filter_notes(
        [out(2, ["src/api/x.py"]), out(2, ["nope.py"], "other"), out(9, ["src/api/x.py"], "z"), out(2, ["web/a.ts"], "c"),
         out(2, [], "contract")], [2, 3], facts, {3: "mentions README.md"}, [])
    assert [(n.sibling, n.cause) for n in kept] == [(2, "c")]
    assert len(dropped) == 4  # no evidence, not a sub-ticket, the same (sibling, cause), no files
    n = out(2, [], "contract")
    n.evidence.contract = "orders"
    assert inspector.filter_notes([n], [2], facts, {}, [])[0] == [n]
    assert inspector.filter_notes([out(3, ["README.md"])], [3], facts, {3: "mentions README.md"}, [])[0]
    assert not inspector.filter_notes([out(2, ["src/api/x.py"], source=2)], [2], facts, {}, [])[0]  # not told about itself


def _ctx(h: Harness):
    from mifal.runtime.manager.inspector_apply import _Ctx

    return _Ctx(h.rt)


def _set_level(h: Harness, level: str) -> None:
    from mifal.schemas import RepoSettings
    from mifal.settings import load_repo_settings, save_repo_settings

    repo = load_repo_settings(h.project)
    manager = repo.manager.model_copy(update={"levels": {**repo.manager.levels, "note_sibling": level}})
    save_repo_settings(h.project, RepoSettings.model_validate({**repo.model_dump(), "manager": manager.model_dump()}))


def test_the_inspector_comment_is_not_an_issue_change():
    from mifal.runtime.issue_watch import diff_issue
    from mifal.runtime.ports import GhComment, GhIssueDetail

    base = {"number": 1, "title": "t", "body": "same", "url": "", "state": "open"}
    old = GhIssueDetail(**base, comments=[])
    new = GhIssueDetail(**base, comments=[GhComment(id=5, body=f"{INSPECTOR_MARKER}\n### Note", author="mifal", created_at="2026-01-01T00:00:00Z")])
    assert diff_issue(old, new) is None
