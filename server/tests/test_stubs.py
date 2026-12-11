"""Issue #532: stubs. The Coder declares stand-ins that wait on another ticket; mifal records them, re-queues or follows
up when that ticket merges, lists them on the umbrella and keeps the umbrella open. Fake GitHub and agents only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from api_helpers import set_features
from engine_stubs import Harness
from sqlmodel import Session, select
from test_issue_changes import Spy
from test_umbrellas import checklist_umbrella, row

from mifal.db import StubRow
from mifal.home import open_home
from mifal.runtime import stubs as stubs_mod
from mifal.runtime.stubs import MARK_END, MARK_START, render_block, replace_block


def run(coro):
    return asyncio.run(coro)


def handoff(*stubs: dict[str, Any]) -> str:
    return "Done.\n\n```mifal-handoff\n" + json.dumps({"stubs": list(stubs)}) + "\n```\n"


def stub(waits_on: int, what: str = "switch triageExitPath to the list route") -> dict[str, Any]:
    return {"file": "web/src/lib/repo.ts", "line": 12, "waits_on": waits_on, "what": what}


def coder(text: str, *paths: str) -> dict[str, Any]:
    return {"match": {"role": "coder"}, "text": text, "edits": [{"path": p, "content": f"{p}\n"} for p in paths]}


def make(tmp_path, responses, umbrellas: bool = False, waits: tuple[int, ...] = ()) -> tuple[Harness, Spy, int]:
    """`waits`: the tickets the stubs wait on; they exist and are open (a missing one orphans the stub, issue #651)."""
    h = Harness(tmp_path, responses=responses, defaults={} if umbrellas else None) if umbrellas else Harness(tmp_path, responses=responses)
    if umbrellas:
        home = open_home()
        object.__setattr__(h.project, "home", home.root)
        set_features(home, umbrellas=True)
    spy = Spy(h.agents)
    h.ports.agents = spy  # type: ignore[assignment]
    owner = h.issue()
    for number in waits:
        h.gh.add_issue(f"blocker {number}", labels=(), number=number)
    return h, spy, owner


def rows(h: Harness) -> list[StubRow]:
    with Session(h.engine) as s:
        out = list(s.exec(select(StubRow).order_by(StubRow.id)).all())
        for r in out:
            s.expunge(r)
        return out


def merge_blocker(h: Harness, number: int) -> None:
    """The ticket `number` has a PR that merges."""
    pr = h.gh.create_pr(f"mifal/issue-{number}", "main", f"t{number}", "")
    h.gh.merge_pr(pr.number)


async def sync_cleanup(h: Harness) -> None:
    h.rt._syncer._last_cleanup = float("-inf")
    await h.rt.sync_now()


def test_a_declared_stub_is_recorded_and_a_closed_owner_gets_a_follow_up_ticket(tmp_path):
    async def main():
        blocker = 9000
        h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], waits=(blocker,))
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        [r] = rows(h)
        assert (r.run_ticket, r.file, r.line, r.waits_on, r.status) == (str(n), "web/src/lib/repo.ts", 12, blocker, "open")
        h.gh.close_issue(n)  # the usual case: the owner's PR merged and the ticket is closed
        merge_blocker(h, blocker)
        before = {i.number for i in h.gh.list_open_issues()}
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "resolved" and r.resolved_ticket is not None and f"#{r.resolved_ticket}" in r.resolution
        new = h.gh.get_issue(r.resolved_ticket)
        assert new.number not in before
        assert "switch triageExitPath to the list route, now that #9000 merged" in new.title
        assert "web/src/lib/repo.ts:12" in new.body and f"#{n}" in new.body
        assert "mifal:wf:default" in new.labels  # claimed for the same board
        assert any(f"#{new.number}" in c.body for c in h.gh.get_issue(n).comments)  # linked from the owner
        await h.rt.stop()

    run(main())


def test_an_open_owner_gets_a_feedback_run_with_the_stub_text(tmp_path):
    async def main():
        blocker = 9001
        h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], waits=(blocker,))
        await h.rt.start()
        await h.run_to_idle()
        merge_blocker(h, blocker)
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "resolved" and "feedback run" in r.resolution
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.feedback is not None and rec.feedback.kind == "stub"
        assert rec.feedback.note == f"switch triageExitPath to the list route, now that #{blocker} merged"
        await h.run_to_idle()
        assert any("now that #9001 merged" in p for p in spy.prompts("coder"))
        await h.rt.stop()

    run(main())


def test_an_open_owner_whose_pr_merged_gets_a_follow_up_ticket(tmp_path):
    async def main():
        blocker = 9002
        h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], waits=(blocker,))
        await h.rt.start()
        await h.run_to_idle()
        own = h.gh.find_pr(f"mifal/issue-{n}")
        assert own is not None
        h.gh.merge_pr(own.number)  # the issue stays open, but its PR is merged
        merge_blocker(h, blocker)
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "resolved" and r.resolved_ticket is not None
        assert h.record(n).kind != "feedback"
        await h.rt.stop()

    run(main())


def test_a_later_round_replaces_the_declared_stubs_of_the_run(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [coder(handoff(stub(7001), stub(7002, "other")), "src/a.py")], waits=(7001, 7002))
        await h.rt.start()
        await h.run_to_idle()
        assert [r.waits_on for r in rows(h)] == [7001, 7002]
        rec = h.record(n)
        step = next(s for s in rec.steps if s.role == "coder")
        stubs_mod.record(h.rt, str(n), rec.seq, step.id, step.handoff.stubs[:1])
        assert [r.waits_on for r in rows(h)] == [7001]
        stubs_mod.record(h.rt, str(n), rec.seq, step.id, [])  # a round that declares none drops the rest
        assert rows(h) == []
        await h.rt.stop()

    run(main())


def test_a_stub_feedback_run_fits_the_dashboard_and_pr_comment_schemas():
    from mifal.schemas import DashRun, FeedbackRef

    assert DashRun(seq=1, kind="feedback", feedback_kind="stub", status="succeeded", created_at="x").feedback_kind == "stub"
    assert FeedbackRef(kind="stub", pr_number=0, review_id=0, reviewer="mifal", submitted_at="x", note="x").kind == "stub"


def test_the_reviewer_prompt_lists_the_stubs_and_asks_for_undeclared_ones(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [coder(handoff(stub(7001)), "src/a.py")], waits=(7001,))
        await h.rt.start()
        await h.run_to_idle()
        reviews = spy.prompts("reviewer")
        assert reviews
        for p in reviews:
            assert "## Declared stubs" in p and "`web/src/lib/repo.ts:12` waits on #7001" in p
            assert "until #N" in p and "should_fix" in p
        assert "stubs" in spy.prompts("coder")[0] and "waits_on" in spy.prompts("coder")[0]
        await h.rt.stop()

    run(main())


def test_an_undeclared_stand_in_gets_a_should_fix(tmp_path):
    async def main():
        review = {"match": {"role": "reviewer", "node": "Code review", "attempt": 1}, "structured": {
            "verdict": "request_changes", "summary": "A stand-in waits on #12",
            "findings": [{"severity": "should_fix", "summary": "'until #12 lands' has no declared stub", "file": "src/a.py", "line": 1}]}}
        h, spy, n = make(tmp_path, [coder("Done.", "src/a.py"), review])
        await h.rt.start()
        await h.run_to_idle()
        reviews = [p for p in spy.prompts("reviewer") if "## Declared stubs" in p]
        assert reviews and all("The Coder declared no stubs." in p for p in reviews)
        step = next(s for s in h.record(n).steps if s.verdict == "request_changes")
        assert step.findings is not None and step.findings.should_fix == 1
        await h.rt.stop()

    run(main())


def test_the_reviewer_seed_and_the_coder_request_carry_the_rule():
    from mifal.runtime.brief import HANDOFF_REQUEST
    import mifal
    from pathlib import Path

    seed = (Path(mifal.__file__).parent / "seeds" / "agents" / "agent-reviewer.md").read_text()
    assert "Undeclared stand-ins" in seed and "until #N" in seed and "`should_fix`" in seed
    assert "waits_on" in HANDOFF_REQUEST


def test_the_block_helpers_add_replace_and_remove():
    r = StubRow(run_ticket="5", run_seq=1, file="a.py", line=3, waits_on=9, what="swap it")
    block = render_block([r])
    assert block.startswith(MARK_START) and block.endswith(MARK_END) and "`a.py:3` waits on #9 (from #5): swap it" in block
    body = replace_block("Intro\n\n- [ ] #5 x\n", block)
    assert "## Open stubs" in body and body.startswith("Intro")
    assert replace_block(body, block) == body
    assert replace_block(body, "") == "Intro\n\n- [ ] #5 x\n"
    assert render_block([]) == ""


def test_the_umbrella_body_lists_open_stubs_and_drops_them_when_resolved_and_stays_open(tmp_path):
    async def main():
        blocker = 9100
        h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], umbrellas=True, waits=(blocker,))
        other = h.issue("other", labels=())
        u = checklist_umbrella(h, [n, other])
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.sync_now()
        assert row(h, n).parent == u
        body = h.gh.get_issue(u).body
        assert MARK_START in body and "## Open stubs" in body and f"waits on #{blocker} (from #{n})" in body
        h.gh.close_issue(n)
        h.gh.close_issue(other)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"  # an open stub keeps the umbrella open
        merge_blocker(h, blocker)
        await sync_cleanup(h)  # resolves the stub (a follow-up ticket: the owner is closed)
        await h.rt.sync_now()
        assert "## Open stubs" not in h.gh.get_issue(u).body
        await h.rt.stop()

    run(main())
