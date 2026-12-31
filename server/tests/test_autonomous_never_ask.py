"""Issue #1524: an autonomous umbrella never asks (docs/autonomous-umbrella.md, "Never ask"). Real git with a bare origin,
FakeGitHub, scripted agents and checks; nothing waits on a clock and no real model runs."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from engine_stubs import Harness, ScriptedChecks, sh, wait_for
from timing import limit
from sqlmodel import Session
from test_autonomous_umbrella import ctx_of, profile, req
from test_stacked_runs import Clone, git, settle
from test_question_repair import PLAN, RISK, good_question

from mifal import autonomous, features
from mifal.db import IssueRow
from mifal.home import open_home
from mifal.runtime import integration, never_ask
from mifal.runtime.runindex import save_record
from mifal.schemas import PrRef, ReviewKind, StepReview
from mifal.workflows import WorkflowStore


def build(tmp_path, responses: list[dict[str, Any]] | None = None, checks: dict[str, list[str]] | None = None,
          autonomy: int | None = None, **settings: Any) -> Harness:
    own = {"match": {"role": "coder"}, "edits": [{"path": "f-{ticket}.txt", "content": "ticket {ticket}\n"}]}
    h = Harness(
        tmp_path, defaults={}, responses=[*(responses or []), own], checks=ScriptedChecks(checks), autonomy=autonomy,
        runtime_settings={"max_concurrent": 4, "stack_umbrellas": False, **settings},
    )
    home = open_home()
    object.__setattr__(h.project, "home", home.root)
    features.set_feature(home, "mifal-167-umbrellas", "on", by="test")
    WorkflowStore(h.project).update_meta("default", backlog="all")
    return h


async def started(h: Harness, tickets: int = 1, *, contract: bool = False, after: dict[int, int] | None = None):
    """The autonomous umbrella with `tickets` work tickets (#1, #2, ..; the umbrella and its contract ticket follow). The
    contract ticket is closed at once, so the work tickets start (`contract=True`: it runs and they wait for it)."""
    nums = [h.issue(f"Work {i + 1}", labels=()) for i in range(tickets)]
    profile(h)
    await h.rt.pause()
    await h.rt.start()
    await h.rt.sync_now()
    out = await autonomous.start(ctx_of(h), req(nums))
    if not contract:
        h.gh.close_issue(out.contract_ticket, None, "completed")
    for blocked, blocker in (after or {}).items():  # a work ticket that waits for another one
        h.gh.add_blocked_by(blocked, blocker)
    await h.rt.sync_now()
    await h.rt.resume()
    await h.rt.sync_now()
    return out, nums


def merge_into(h: Harness, clone: Clone, branch: str, number: int) -> None:
    """What the merge stage does to a sub-PR: merge it into the shared branch on origin; the PR is `merged` on the run."""
    pr = h.gh.find_pr(f"mifal/issue-{number}")
    git(clone.dir, "fetch", "origin")
    git(clone.dir, "checkout", "-q", "-B", branch, f"origin/{branch}")
    git(clone.dir, "merge", "-q", "--no-ff", "-m", f"#{number}", f"origin/mifal/issue-{number}")
    git(clone.dir, "push", "-q", "origin", branch)
    h.gh.merge_pr(pr.number)
    rec = h.record(number)
    rec.pr = PrRef(number=pr.number, url=pr.url, state="merged")
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


def rows(h: Harness, umbrella: int, kind: str = "decided") -> list[Any]:
    return [e for e in autonomous.read_log(h.rt, umbrella) if e.kind == kind]


def steps(rec: Any, kind: str) -> list[Any]:
    return [s for s in rec.steps if s.review is not None and s.review.kind == kind]


def asks(ticket: int) -> list[dict[str, Any]]:
    """The Planner of `ticket` asks one question (with a recommended answer); after an answer it goes on to code."""
    return [
        {"match": {"role": "planner", "ticket": str(ticket), "prompt_has": "Answer:"},
         "structured": {"plan_md": PLAN, "risk": RISK, "next": "code"}},
        {"match": {"role": "planner", "ticket": str(ticket)},
         "structured": {"plan_md": PLAN, "risk": RISK, "next": "ask", "questions": [good_question()]}},
    ]


def fails(ticket: int) -> dict[str, Any]:
    """The Coder of `ticket` always ends in an error."""
    return {"match": {"role": "coder", "ticket": str(ticket)}, "error": "the Coder crashed"}


async def until(h: Harness, pred: Any, timeout: float = 30.0) -> None:
    await h.rt.sync_now()
    await wait_for(pred, timeout)


def status_of(h: Harness, n: int) -> str | None:
    latest = h.rt.index.latest_for_issue(n)
    return latest.status if latest is not None else None


async def advance_to(h: Harness, umbrella: int, phase: str, timeout: float = 30.0) -> None:
    """Advance the umbrella until it is in `phase`. A pass that starts while the engine's own pass is running returns at once, so
    one call can find the phase unchanged: ask again, yielding in between, until the deadline."""
    async def go() -> None:
        while integration.phase_of(h.engine, umbrella) != phase:
            await integration.advance(h.rt, umbrella)
            await asyncio.sleep(0)  # a yield, not a wait

    await asyncio.wait_for(go(), limit(timeout))


def waited(h: Harness, n: int) -> bool:
    """Some run of the ticket became `waiting` (the event is written the moment a run parks)."""
    return any(e["type"] == "run.waiting" for seq in h.paths.list_seqs(str(n)) for e in h.events(n, seq))


@pytest.mark.parametrize("level", [1, 2, 3])
def test_a_question_is_answered_at_once_with_the_recommended_option_whatever_the_autonomy(tmp_path, level):
    async def main():
        h = build(tmp_path, asks(1), autonomy=level)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        rec = h.record(a)
        assert not waited(h, a)  # the run never became `waiting`
        if level == 3:  # "decide for me": the Planner is never allowed to ask, so there is nothing to answer
            assert not steps(rec, "questions")
            await h.rt.stop()
            return
        (step,) = steps(rec, "questions")
        assert step.status == "succeeded" and step.outcome == "answered"
        assert step.review.answer_source == "autonomous" and step.review.answered_by is None
        assert step.review.answers == ["SSE"]  # the recommended option
        mine = [e for e in rows(h, out.umbrella) if e.ticket == a]
        assert len(mine) == 1 and "questions" in mine[0].text and "SSE" in mine[0].text
        assert not any("Which transport" in c.body for c in h.gh.get_issue(a).comments)  # no comment asks the owner
        assert not any(e["type"] == "label.added" and e["data"].get("label") == "mifal:needs-input" for e in h.events(a))
        await h.rt.stop()

    asyncio.run(main())


def test_without_the_flag_the_same_question_still_waits(tmp_path):
    async def main():
        h = build(tmp_path, asks(1), autonomy=2)
        a = h.issue("Work")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(a)
        assert rec.status == "waiting" and steps(rec, "questions")[0].review.answered_at is None
        assert not never_ask.applies(h.engine, rec)
        await h.rt.stop()

    asyncio.run(main())


def test_an_environment_problem_goes_on_and_the_check_counts_as_passed(tmp_path):
    from test_phase6_runtime import Checks, StubBaseline

    async def main():
        h = build(tmp_path, autonomy=2)
        h.ports.checks = Checks({"lint.sh": ["env"]})  # type: ignore[assignment]  # lint runs in every work ticket (#1526: tests only run near the change)
        h.rt._baseline = StubBaseline()  # type: ignore[assignment]
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) in ("succeeded", "failed"))
        rec = h.record(a)
        assert rec.status == "succeeded", rec.error
        (env,) = steps(rec, "environment")
        assert env.review.answer_source == "autonomous" and env.status == "succeeded"
        assert not waited(h, a)
        assert sum(1 for e in rows(h, out.umbrella) if e.ticket == a and "environment" in e.text) == 1
        await h.rt.stop()

    asyncio.run(main())


DOESNT_APPLY = "Done.\n\nAcceptance criterion 2 doesn't apply to this ticket."


def test_a_run_that_looks_unfinished_is_delivered_and_what_is_missing_goes_to_the_log(tmp_path):
    async def main():
        h = build(tmp_path, [{"match": {"role": "coder", "ticket": "1"}, "text": DOESNT_APPLY}], autonomy=2)
        out, (a,) = await started(h)
        h.gh.create_pr(f"mifal/issue-{a}", out.branch, f"mifal(#{a}): x", f"Closes #{a}\n\nbody\n")
        await until(h, lambda: status_of(h, a) in ("succeeded", "failed"))
        rec = h.record(a)
        assert rec.status == "succeeded", rec.error
        (step,) = steps(rec, "not_done")
        assert step.review.answers == ["merge"] and step.review.answer_source == "autonomous"
        (row,) = [e for e in rows(h, out.umbrella) if e.ticket == a and "not_done" in e.text]
        assert "doesn't apply" in row.text and "Missing" in row.text  # what is missing, for the gate
        assert not waited(h, a)
        await h.rt.stop()

    asyncio.run(main())


# -- the table ---------------------------------------------------------------------------------------


def test_every_review_kind_has_an_answer():
    missing = never_ask.unanswered_kinds()
    assert not missing, f"never_ask.ANSWERS has no answer for the review kind(s): {', '.join(missing)}"
    assert set(get_args(ReviewKind)) <= set(never_ask.ANSWERS)


def test_the_guard_names_a_kind_that_has_no_answer(monkeypatch):
    monkeypatch.delitem(never_ask.ANSWERS, "overlap")
    assert never_ask.unanswered_kinds() == ["overlap"]
    with pytest.raises(LookupError, match="overlap"):
        never_ask.decide(StepReview(kind="overlap"), SimpleNamespace(step_time={}, steps=[]))


def web_host(host: str) -> Any:
    from mifal.schemas import WebHostRequest

    return WebHostRequest(id="r1", host=host, status="open")


def review_of(kind: str) -> StepReview:
    from mifal.schemas import Overlap, PlannerQuestion, QuestionOption

    q = PlannerQuestion(
        id="q1", question="Which one?", options=[QuestionOption(id="a", label="Small"), QuestionOption(id="b", label="Large")],
        recommended="b",
    )
    return StepReview(
        kind=kind,  # type: ignore[arg-type]
        question_items=[q] if kind == "questions" else [], questions=["Which one?"] if kind == "questions" else [],
        reasons=["No test was added"] if kind in ("not_done", "no_change") else [],
        web_hosts=[web_host("example.com")] if kind in ("approval", "web_access") else [],
        overlaps=[Overlap(ticket=9, kind="same_change", note="")] if kind == "overlap" else [], target="node-a",
    )


EXPECTED: dict[str, tuple[list[str], bool]] = {  # kind -> (the stored answers, set aside)
    "questions": (["Large"], False), "verify": ([], False), "approval": ([], False), "screenshots": (["accept"], False),
    "environment": ([], False), "not_done": (["merge"], False), "no_change": (["accept"], False), "overlap": (["go"], False),
    "ticket_changed": (["ignore"], False), "text_changed": (["old"], False), "web_access": ([], False),
    "more_time": (["stop"], False), "studio": ([], True), "net": ([], True),
}


def test_the_table_answers_as_the_ticket_says():
    assert set(EXPECTED) == set(get_args(ReviewKind))
    for kind, (answers, aside) in EXPECTED.items():
        got = never_ask.decide(review_of(kind), SimpleNamespace(step_time={}, steps=[]))
        assert (got.answers, got.set_aside) == (answers, aside), kind
        assert got.text
    assert [c.choice for c in never_ask.decide(review_of("web_access"), SimpleNamespace(step_time={}, steps=[])).web_choices] == ["deny"]
    assert [c.choice for c in never_ask.decide(review_of("approval"), SimpleNamespace(step_time={}, steps=[])).web_choices] == ["deny"]
    unrecommended = review_of("questions")
    unrecommended.question_items[0].recommended = None
    assert never_ask.decide(unrecommended, SimpleNamespace(step_time={}, steps=[])).answers == [never_ask.YOURS]


def test_more_time_is_given_once_per_node():
    from mifal.schemas import StepTime

    record = SimpleNamespace(step_time={"node-a": StepTime(base_s=1800)}, steps=[])
    assert never_ask.decide(review_of("more_time"), record).answers == ["extend:30"]
    # the automatic extensions for progress raise `extra_s` too: they are not the one "yes" of this table
    record.step_time["node-a"].extra_s, record.step_time["node-a"].extensions = 1800, 2
    assert never_ask.decide(review_of("more_time"), record).answers == ["extend:30"]
    # after the table said yes for the node, the next ask is a stop; another node still gets its own
    said_yes = review_of("more_time")
    said_yes.answers, said_yes.answer_source = ["extend:30"], "autonomous"
    record.steps = [SimpleNamespace(review=said_yes)]
    assert never_ask.decide(review_of("more_time"), record).answers == ["stop"]
    other = review_of("more_time")
    other.target = "node-b"
    record.step_time["node-b"] = StepTime(base_s=600)
    assert never_ask.decide(other, record).answers == ["extend:10"]


def test_a_stop_of_every_kind_is_answered_at_once_with_one_row_in_the_log(tmp_path):
    from mifal.runtime.deliver import RunFailure
    from mifal.runtime.executor import RunExecutor
    from mifal.schemas import Activation, StepTime

    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        rec = h.record(a)
        rec.step_time["node-a"] = StepTime(base_s=1800)
        ex = RunExecutor(h.rt._exec_env(), rec, None)
        for kind in sorted(EXPECTED):
            step = ex._new_step(Activation(node_id="node-a", parents=[]), ("review", f"Test {kind}", None, None))
            before = len(rows(h, out.umbrella))
            if EXPECTED[kind][1]:  # nobody can answer it: the ticket is set aside, and that is its own log row
                with pytest.raises(RunFailure) as exc:
                    await ex._wait_for_answer(step, review_of(kind), "content")
                assert exc.value.reason == "set_aside" and len(rows(h, out.umbrella)) == before, kind
                continue
            await ex._wait_for_answer(step, review_of(kind), "content")
            assert step.review.answer_source == "autonomous" and step.review.answered_at and step.review.answered_by is None, kind
            assert step.status == "waiting" and rec.waiting_step is None and rec.status == "succeeded", kind  # the run does not wait
            got = rows(h, out.umbrella)[before:]
            assert len(got) == 1 and got[0].ticket == a and kind in got[0].text, (kind, got)
            if kind == "more_time":
                assert step.review.answers == ["extend:30"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_question_gets_the_pick_as_a_limit_and_is_never_the_owners_answer():
    from mifal import ticket_questions as tq
    from mifal.schemas import Decision, PlannerQuestion

    t = tq.TicketQuestion("tq1", "Which colour?", "open")
    item = PlannerQuestion(id="tq1", question="Which colour?", about="Which colour?")
    rv = StepReview(kind="questions", question_items=[item], answers=["Blue"], answered_at="2026-12-27T10:00:00+00:00", answer_source="autonomous")
    (done,) = tq.resolve([t], [rv])
    assert (done.state, done.constraint, done.where) == ("coder_decides", "Blue", "autonomous") and not done.pending
    (d,) = tq.settle([], [done], [rv], now="2026-12-27T10:00:00+00:00")
    assert d.settled_by == "coder_decides" and "nobody was asked" in tq.label(d)
    own = Decision(id="d1", title="Transport", choice="SSE", kind="product")
    rv2 = StepReview(kind="questions", question_items=[PlannerQuestion(id="d1", question="Transport?", about="Transport")],
                     answers=["SSE"], answered_at="2026-12-27T10:00:00+00:00", answer_source="autonomous")
    (settled,) = tq.settle([own], [], [rv2], now="2026-12-27T10:00:00+00:00")
    assert settled.settled_by == "planner" and "nobody was asked" in tq.label(settled)


# -- a run that fails: one more try, then set aside ---------------------------------------------------


def attention_of(h: Harness, n: int) -> list[Any]:
    from mifal import attention

    return [i for i in attention._ticket_items(ctx_of(h), "test") if i.issue_number == n]  # noqa: SLF001


def seqs(h: Harness, n: int) -> list[int]:
    return h.paths.list_seqs(str(n))


async def two_tickets_one_fails(tmp_path, monkeypatch=None):
    """#1 always fails, #2 waits for it. Returns the harness, the start and the two numbers."""
    h = build(tmp_path, [fails(1)], autonomy=2)
    out, (a, b) = await started(h, 2, after={2: 1})
    return h, out, a, b


def test_a_ticket_that_fails_twice_is_set_aside_and_the_umbrella_goes_on_to_its_last_stage(tmp_path):
    async def main():
        h, out, a, b = await two_tickets_one_fails(tmp_path)
        await until(h, lambda: status_of(h, a) == "cancelled" and status_of(h, b) == "succeeded")
        # the first run failed, the second one is the last try: it ends cancelled with its reason, never "failed"
        assert seqs(h, a) == [1, 2]
        first, second = h.record(a, 1), h.record(a, 2)
        assert first.status == "failed" and second.status == "cancelled" and second.error.reason == "set_aside"
        assert "failed twice" in second.error.message and "mifal:failed" not in h.gh.labels_of(a)
        # the second try had a stronger Coder, and was told why the first one failed
        from mifal import model_override

        assert model_override.get_ticket(h.engine, a)[0] == "opus"
        assert [c.by for c in second.model_changes] == ["mifal"]
        prompts = [p for _n, p, _s in h.agents.prompts_seen]
        assert any("## The first try failed" in p and "the Coder crashed" in p for p in prompts)
        # the ticket that waited for it ran, and was told what is missing
        assert any("## Set aside in this umbrella" in p and f"#{a}" in p for p in prompts)
        # the log says so, and nobody is asked: no Inbox item for the set-aside ticket or for its first failure
        assert [e.ticket for e in rows(h, out.umbrella, "set_aside")] == [a]
        assert any(e.ticket == a and "second try" in e.text for e in rows(h, out.umbrella))
        assert attention_of(h, a) == [] and not waited(h, a)
        board = [c for c in __import__("mifal.board", fromlist=["x"]).build_board(h.project, h.engine, h.rt, "default").cards if c.number == a]
        assert board and board[0].column != "failed"
        # the other ticket merges; the umbrella opens its final PR without the set-aside ticket, and says so
        clone = Clone(h)
        merge_into(h, clone, out.branch, b)
        await advance_to(h, out.umbrella, "your_turn")  # the gate (#1532) checked the branch and gave it to the owner
        assert integration.phase_of(h.engine, out.umbrella) == "your_turn"
        final = h.gh.find_pr(out.branch)
        assert f"Closes #{b}" in final.body and f"Closes #{a}" not in final.body and f"- #{a}:" in final.body
        h.gh.merge_pr(final.number)
        await advance_to(h, out.umbrella, "done")
        assert h.gh.get_issue(a).state == "open" and h.gh.get_issue(b).state == "closed"  # the gate tries it once more
        await h.rt.stop()

    asyncio.run(main())


def test_the_second_try_of_a_lane_goes_on_at_its_first_unfinished_step_and_keeps_the_commits(tmp_path):
    """#1583: a scratch run would reset the branch and throw the finished steps away."""
    from test_umbrella_lane_steps import lane_body, step_rule

    async def main():
        h = build(tmp_path, [step_rule("BUILD-ALPHA", "alpha", "ALPHA-NOTE"), {"match": {"role": "coder", "prompt_has": "BUILD-BETA"}, "error": "beta crashed"}], autonomy=2)
        h.issue = lambda title, labels=(), **kw: h.gh.add_issue(title, body=lane_body(), labels=labels).number  # type: ignore[method-assign]
        out, (a,) = await started(h, 1)
        await until(h, lambda: status_of(h, a) == "cancelled")
        assert seqs(h, a) == [1, 2]
        first, second = h.record(a, 1), h.record(a, 2)
        assert first.status == "failed" and second.error.reason == "set_aside"
        assert second.resume_of is not None and second.resume_of.seq == 1  # a resume, not a fresh start
        assert [s.status for s in second.lane_steps] == ["succeeded", "failed", "pending"]
        alpha = [p for node, p, _s in h.agents.prompts_seen if node == "Coder" and "BUILD-ALPHA" in p]
        assert len(alpha) == 1  # the first step did not run again
        assert any("Step 1 of 3" in t for t in sh("git", "log", "--format=%s", f"mifal/issue-{a}", cwd=h.root).splitlines())
        await h.rt.stop()

    asyncio.run(main())


def test_a_restart_between_the_two_tries_gives_no_extra_try(tmp_path, monkeypatch):
    async def main():
        async def never(rt: Any) -> None:
            return None

        monkeypatch.setattr(never_ask, "sweep", never)  # the first run fails and nobody starts the second one yet
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "failed")
        assert seqs(h, a) == [1] and never_ask.tries_of(h.engine, out.umbrella)[str(a)]["seq"] == 1
        await h.rt.stop()
        monkeypatch.undo()
        h2 = h.make_runtime()  # the restarted server
        h.rt = h2
        await h2.start()
        await until(h, lambda: status_of(h, a) == "cancelled")
        for _ in range(3):  # every later sweep finds a run that is set aside, and starts nothing
            await never_ask.sweep(h2)
        assert seqs(h, a) == [1, 2] and h.record(a, 2).error.reason == "set_aside"
        await h2.stop()

    asyncio.run(main())


def test_the_second_try_is_never_made_twice(tmp_path, monkeypatch):
    async def main():
        async def never(rt: Any) -> None:
            return None

        monkeypatch.setattr(never_ask, "sweep", never)
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "failed")
        monkeypatch.undo()
        await never_ask.sweep(h.rt)
        await never_ask.sweep(h.rt)
        assert seqs(h, a) == [1, 2]
        await h.rt.stop()

    asyncio.run(main())


def test_the_usage_limit_the_full_disk_and_a_stop_stay_as_they_are(tmp_path):
    from mifal.runtime.deliver import RunFailure

    async def main():
        h = build(tmp_path, autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        rec = h.record(a)
        env = h.rt._exec_env()
        for reason in ("usage_limit", "disk_full", "cancelled", "replan"):
            failure = RunFailure(reason, "x")
            assert never_ask.on_failure(env, rec, failure) == ("failed", failure)
        assert never_ask.tries_of(h.engine, out.umbrella) == {}
        # the umbrella's own runs fail as today: the owner decides
        umbrella_run = h.rt.index.load(str(out.umbrella), 1)
        failure = RunFailure("step_error", "x")
        assert never_ask.on_failure(env, umbrella_run, failure) == ("failed", failure)
        assert never_ask.tries_of(h.engine, out.umbrella) == {}
        await h.rt.stop()

    asyncio.run(main())


def test_a_phase_save_of_the_umbrella_does_not_lose_the_tries(tmp_path, monkeypatch):
    async def main():
        async def never(rt: Any) -> None:
            return None

        monkeypatch.setattr(never_ask, "sweep", never)
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        stale = integration.state(h.engine, out.umbrella)  # a phase reads the state, awaits, and saves its copy
        await until(h, lambda: status_of(h, a) == "failed")
        integration._set_phase(h.rt, out.umbrella, stale, "pr")  # noqa: SLF001
        assert never_ask.tries_of(h.engine, out.umbrella)[str(a)]["seq"] == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_set_aside_without_a_merged_ticket_makes_the_umbrella_stuck_with_the_reason(tmp_path):
    async def main():
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "cancelled")
        await advance_to(h, out.umbrella, "stuck")
        st = integration.state(h.engine, out.umbrella)
        assert st["phase"] == "stuck" and "set aside" in st["failure"] and h.gh.find_pr(out.branch) is None
        await h.rt.stop()

    asyncio.run(main())


# -- into the shared branch ---------------------------------------------------------------------------


def replace_head(h: Harness, n: int) -> None:
    """The run of `n` replaced the head of its open PR (what a second try from scratch does)."""
    from mifal.schemas import ReplacedPr

    rec = h.record(n)
    pr = h.gh.find_pr(f"mifal/issue-{n}")
    rec.replaced = ReplacedPr(pr=pr.number, old_head="a" * 40, new_head="b" * 40)
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


def merge_line(h: Harness) -> dict[int, str]:
    from mifal import merge_manager
    from mifal.home import load_global_settings, save_global_settings

    home = open_home()
    save_global_settings(home, load_global_settings(home).model_copy(update={"merge_manager": True}))
    result = merge_manager.run(h.project, h.engine, h.rt, "default")
    return {o.number: o.outcome for o in result.outcomes}


@pytest.mark.parametrize("flag", [True, False])
def test_a_sub_pr_with_a_replaced_head_goes_into_the_shared_branch_without_a_mark_only_when_autonomous(tmp_path, flag):
    from test_umbrella_integration import UMBRELLA, integrated_run

    async def main():
        h, (a, b) = await integrated_run(tmp_path)
        if flag:
            integration.save_state(h.engine, UMBRELLA, {**integration.state(h.engine, UMBRELLA), "autonomous": True, "limit_usd": 150})
        replace_head(h, a)
        out = await asyncio.to_thread(merge_line, h)
        if flag:
            assert out[a] != "needs_review" and out[b] != "needs_review", out
        else:
            assert out[a] == "needs_review" and out[b] != "needs_review", out  # a replaced head waits for a person, as before
        await h.rt.stop()

    asyncio.run(main())


def test_a_risky_decision_of_a_ticket_that_goes_into_the_shared_branch_is_logged(tmp_path):
    from mifal.schemas import Decision

    async def main():
        plan = {"plan_md": PLAN, "risk": RISK, "next": "code", "decisions": [
            {"id": "d1", "title": "Drop the old table", "choice": "Drop it", "alternatives": ["Keep it"], "reason": "Unused.",
             "kind": "technical", "risk": "high"}]}
        h = build(tmp_path, [{"match": {"role": "planner", "ticket": "1"}, "structured": plan}], autonomy=3)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "succeeded")
        got = [e for e in rows(h, out.umbrella) if e.ticket == a and "High-risk decision" in e.text]
        assert len(got) == 1 and "Drop the old table" in got[0].text and "no wait" in got[0].text
        assert Decision.model_validate(plan["decisions"][0]).risk == "high"
        await h.rt.stop()

    asyncio.run(main())


# -- a Coder that changes nothing, the Inbox, a ticket that runs again -----------------------------------


def test_a_coder_that_changes_nothing_closes_the_ticket_and_does_not_loop(tmp_path):
    async def main():
        h = build(tmp_path, [{"match": {"role": "coder", "ticket": "1"}, "edits": [], "text": "Nothing to change; already done."}], autonomy=2)
        out, (a, b) = await started(h, 2, after={2: 1})
        await until(h, lambda: status_of(h, a) == "succeeded")
        assert h.gh.get_issue(a).state == "closed"
        await until(h, lambda: status_of(h, b) == "succeeded")  # the sync sees the closed blocker: the ticket that waited runs
        rec = h.record(a)
        # one round only: the `answered` edge from Verify back to Start is not followed
        names = [s.node_name for s in rec.steps]
        assert (names.count("Start"), names.count("Coder"), names.count("Verify task")) == (1, 1, 1)
        (verify,) = steps(rec, "verify")
        assert verify.status == "succeeded" and verify.review.answer_source == "autonomous" and not waited(h, a)
        assert rec.pr is None and h.gh.get_issue(a).state == "closed" and "mifal:needs-input" not in h.gh.labels_of(a)
        assert "nothing to do" in h.gh.get_issue(a).comments[-1].body
        mine = [e for e in rows(h, out.umbrella) if e.ticket == a and "nothing to do" in e.text]
        assert mine, "the log tells the gate"
        assert attention_of(h, a) == []
        # the ticket left the open ones, and the one that waited for it ran
        assert a not in await integration._open_subs(h.rt, out.umbrella)  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_run_that_no_second_try_follows_keeps_its_card(tmp_path, monkeypatch):
    from mifal.db import RunRow

    async def main():
        async def never(rt: Any) -> None:
            return None

        monkeypatch.setattr(never_ask, "sweep", never)
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "failed")
        assert attention_of(h, a) == []  # an issue run that a second try follows: no card
        for column, value in (("error_reason", "usage_limit"),):  # nothing follows this (#1571: a failed fix run of the merge line is followed too)
            with Session(h.engine) as s:
                row = s.exec(__import__("sqlmodel").select(RunRow).where(RunRow.issue_number == a)).one()
                before = getattr(row, column)
                setattr(row, column, value)
                s.add(row)
                s.commit()
            assert [i.kind for i in attention_of(h, a)] == ["run_failed"], column
            with Session(h.engine) as s:
                row = s.exec(__import__("sqlmodel").select(RunRow).where(RunRow.issue_number == a)).one()
                setattr(row, column, before)
                s.add(row)
                s.commit()
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_set_aside_by_the_sweep_is_cancelled_not_failed(tmp_path, monkeypatch):
    async def main():
        async def never(rt: Any) -> None:
            return None

        monkeypatch.setattr(never_ask, "sweep", never)
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "failed")
        monkeypatch.undo()

        async def refuse(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("no second run today")

        monkeypatch.setattr(h.rt, "retry_issue", refuse)
        await never_ask.sweep(h.rt)
        latest = h.rt.index.latest_for_issue(a)
        assert latest.status == "cancelled" and latest.error.reason == "set_aside" and seqs(h, a) == [1]
        assert "mifal:failed" not in h.gh.labels_of(a) and never_ask.is_set_aside(h.engine, a)
        assert attention_of(h, a) == [] and [e.ticket for e in rows(h, out.umbrella, "set_aside")] == [a]
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_that_ran_again_after_it_was_set_aside_is_not_set_aside_any_more(tmp_path):
    async def main():
        h = build(tmp_path, [fails(1)], autonomy=2)
        out, (a,) = await started(h)
        await until(h, lambda: status_of(h, a) == "cancelled")
        assert never_ask.is_set_aside(h.engine, a) and never_ask.set_aside_lines(h.engine, out.umbrella)
        later = h.record(a, 2).model_copy(update={"seq": 3, "status": "failed", "error": None})
        save_record(h.paths, later)
        h.rt.index.upsert(later)
        assert never_ask.is_set_aside(h.engine, a)  # a newer run that failed is no news: set aside as before
        again = later.model_copy(update={"seq": 4, "status": "running"})
        save_record(h.paths, again)
        h.rt.index.upsert(again)
        assert not never_ask.is_set_aside(h.engine, a) and never_ask.set_aside_lines(h.engine, out.umbrella) == []
        assert "## Set aside" not in integration._pr_body(h.rt, out.umbrella, out.branch, [a], "goal")  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())
