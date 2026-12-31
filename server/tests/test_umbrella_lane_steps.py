"""Issue #1583: the Coder of a lane's ticket builds its steps one by one, a fresh session and one commit for each, and the
reviewers look once (docs/autonomous-umbrella.md). Real git with a bare origin, scripted agents. No model, no clock."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from engine_stubs import Harness, sh

from mifal.runtime import lane_units, umbrella_lanes as ul
from mifal.schemas import LaneStep

STEPS = [("Post page", "BUILD-ALPHA make the post page"), ("Move a note (#72)", "BUILD-BETA move a note"), ("Last", "BUILD-GAMMA the end")]


def lane_body(steps=STEPS, owns: str = "- `web/a/**`") -> str:
    parts = [f"{lane_units.part_mark(i)}\n## Step {i} of {len(steps)}: {t}\n\n{text}" for i, (t, text) in enumerate(steps, 1)]
    return f"{lane_units.LANE_MARK}\nThis ticket is one lane.\n\n" + "\n\n".join(parts) + f"\n\n## Files this lane owns\n\n{owns}"


def step_rule(key: str, name: str, note: str, **extra) -> dict:
    return {"match": {"role": "coder", "prompt_has": key}, "text": f"{note}\n\nDone.", "edits": [{"path": f"{name}.txt", "content": f"{name}\n"}], **extra}


def rules(**extra_for) -> list[dict]:
    return [
        step_rule("BUILD-ALPHA", "alpha", "ALPHA-NOTE built the post page", **extra_for.get("alpha", {})),
        step_rule("BUILD-BETA", "beta", "BETA-NOTE moved the note", **extra_for.get("beta", {})),
        step_rule("BUILD-GAMMA", "gamma", "GAMMA-NOTE the end", **extra_for.get("gamma", {})),
    ]


def coder_prompts(h: Harness) -> list[str]:
    return [p for node, p, _ in h.agents.prompts_seen if node == "Coder"]


def commits(h: Harness, n: int) -> list[str]:
    return sh("git", "log", "--format=%s", f"mifal/issue-{n}", cwd=h.root).splitlines()  # the local branch: a failed run never pushed


def run(coro):
    return asyncio.run(coro)


async def started(tmp_path, *, body: str | None = None, responses=None, **kw) -> tuple[Harness, int]:
    h = Harness(tmp_path, responses=rules() if responses is None else responses, **kw)
    await h.rt.start()
    n = h.gh.add_issue("Lane one", body=lane_body() if body is None else body, labels=("mifal:ready",)).number
    return h, n


def coder_steps(rec):
    return [s for s in rec.steps if s.node_name == "Coder"]


def test_three_steps_make_three_sessions_and_three_commits_in_order(tmp_path):
    async def main():
        h, n = await started(tmp_path)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len(coder_prompts(h)) == 3
        titles = [t for t in commits(h, n) if "Step " in t]
        assert titles == [
            "mifal(#%d): Step 3 of 3: Last" % n, "mifal(#%d): Step 2 of 3: Move a note (#72)" % n, "mifal(#%d): Step 1 of 3: Post page" % n,
        ]
        assert len(coder_steps(rec)) == 1  # one Coder step of the graph, with three sessions inside
        assert [(s.n, s.status, bool(s.commit), s.session_done, s.step) for s in rec.lane_steps] == [
            (1, "succeeded", True, True, coder_steps(rec)[0].id), (2, "succeeded", True, True, coder_steps(rec)[0].id),
            (3, "succeeded", True, True, coder_steps(rec)[0].id),
        ]
        assert len({s.commit for s in rec.lane_steps}) == 3 and all(s.cost_usd > 0 and s.duration_ms is not None for s in rec.lane_steps)
        for node in {"Code review", "Spec review"} & {x for x, _, _ in h.agents.prompts_seen}:
            assert sum(1 for x, _, _ in h.agents.prompts_seen if x == node) == 1  # one review at the end
        await h.rt.stop()

    run(main())


def test_the_second_session_has_the_first_handover_and_not_its_transcript(tmp_path):
    async def main():
        trace = {"tool_calls": [{"tool": "Bash", "input": {"command": "ls"}, "output": "ONLY-IN-THE-TRACE-OF-STEP-ONE"}]}
        h, n = await started(tmp_path, responses=rules(alpha=trace))
        await h.run_to_idle()
        first, second, third = coder_prompts(h)
        assert "ALPHA-NOTE built the post page" in second and "BUILD-BETA" in second
        assert "BUILD-GAMMA" not in second and "BUILD-ALPHA" not in second  # the text of the other steps is not in it
        assert "ONLY-IN-THE-TRACE-OF-STEP-ONE" not in second
        assert "web/a/**" in second and "do not commit yourself" in second  # the files the lane owns, and who commits
        assert "[done] Post page" in second and "[this session] Move a note" in second and "[to do] Last" in second
        assert "BETA-NOTE" in third and "ALPHA-NOTE" in third
        assert "Step 1 of 3: Post page" in second  # the lane's git log names the first commit
        await h.rt.stop()

    run(main())


def test_every_session_has_the_full_time_limit(tmp_path):
    async def main():
        h, n = await started(tmp_path)
        await h.run_to_idle()
        seen = [lim for (node, _, _), (_, lim) in zip(h.agents.prompts_seen, h.agents.limits_seen) if node == "Coder"]
        assert len(seen) == 3 and len(set(seen)) == 1 and seen[0] is not None
        await h.rt.stop()

    run(main())


def test_the_reviewers_have_the_text_commit_and_handover_of_every_step(tmp_path):
    async def main():
        h, n = await started(tmp_path)
        await h.run_to_idle()
        rec = h.record(n)
        reviews = [p for node, p, _ in h.agents.prompts_seen if node not in ("Coder", "Planner") and "The steps of this lane" in p]
        assert reviews
        for p in reviews:
            for ls, key in zip(rec.lane_steps, ("ALPHA", "BETA", "GAMMA")):
                assert ls.commit[:7] in p and f"{key}-NOTE" in p and f"BUILD-{key}" in p  # text (the ticket), commit, handover
        await h.rt.stop()

    run(main())


def test_a_rebased_branch_keeps_its_finished_steps_and_a_resume_shows_them_on_the_new_run(tmp_path):
    async def main():
        h, n = await started(tmp_path, responses=rules(beta={"error": "boom"}))
        await h.run_to_idle()
        old = {s.n: s.commit for s in h.record(n).lane_steps}
        ref = f"mifal/issue-{n}"
        subject = sh("git", "log", "-1", "--format=%s", ref, cwd=h.root)
        tree = sh("git", "rev-parse", f"{ref}^{{tree}}", cwd=h.root)
        parent = sh("git", "rev-parse", f"{ref}^", cwd=h.root)
        moved = sh("git", "commit-tree", tree, "-p", parent, "-m", subject, "-m", "rebased", cwd=h.root)  # same subject, new SHA
        assert moved != old[1]
        sh("git", "update-ref", f"refs/heads/{ref}", moved, cwd=h.root)
        h.agents._rules = rules()
        before = len(coder_prompts(h))
        await h.rt.retry_issue(n, "resume")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        later = coder_prompts(h)[before:]
        assert len(later) == 2 and "BUILD-BETA" in later[0]  # step 1 was not built again
        assert rec.lane_steps[0].commit == moved
        ids = {s.id for s in rec.steps}
        assert all(s.step is None or s.step in ids for s in rec.lane_steps) and rec.lane_steps[2].step in ids
        await h.rt.stop()

    run(main())


def test_carry_keeps_the_coder_step_that_was_copied_into_the_new_run():
    from types import SimpleNamespace as NS

    old = NS(ticket="1", seq=1, lane_steps=[LaneStep(n=1, title="a", step="03-coder"), LaneStep(n=2, title="b", step="09-coder")])
    new = NS(ticket="1", seq=2, lane_steps=[], steps=[NS(id="03-coder")])
    paths = NS(run_dir=lambda t, q: Path("/nonexistent") / str(q))
    ul.carry(paths, old, new, clear_step=True)
    assert [s.step for s in new.lane_steps] == ["03-coder", None]


def test_a_failed_step_is_resumed_at_that_step_and_the_finished_commits_stay(tmp_path):
    async def main():
        h, n = await started(tmp_path, responses=rules(beta={"error": "boom"}))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed", rec.error
        assert [s.status for s in rec.lane_steps] == ["succeeded", "failed", "pending"]
        assert any("Step 1 of 3" in t for t in commits(h, n))  # the commit of the finished step stays on the branch
        h.agents._rules = rules()  # the step works this time
        before = len(coder_prompts(h))
        await h.rt.retry_issue(n, "resume")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        later = coder_prompts(h)[before:]
        assert len(later) == 2 and "BUILD-BETA" in later[0] and "BUILD-GAMMA" in later[1]  # step 1 did not run again
        assert [t for t in commits(h, n) if "Step " in t].count(f"mifal(#{n}): Step 1 of 3: Post page") == 1
        assert [s.status for s in rec.lane_steps] == ["succeeded"] * 3
        await h.rt.stop()

    run(main())


def test_a_crash_between_the_session_and_its_commit_repeats_only_the_commit(tmp_path, monkeypatch):
    from mifal.runtime.executor import RunExecutor

    async def main():
        h, n = await started(tmp_path)
        real, calls = RunExecutor._commit_step, []

        async def boom(self, step, step_dir, before=None, **kw):
            calls.append(kw.get("lane_step"))
            if len(calls) == 2:
                raise RuntimeError("crash before the commit of step 2")
            return await real(self, step, step_dir, before, **kw)

        monkeypatch.setattr(RunExecutor, "_commit_step", boom)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed"
        assert [(s.status, s.session_done) for s in rec.lane_steps] == [("succeeded", True), ("failed", True), ("pending", False)]
        monkeypatch.setattr(RunExecutor, "_commit_step", real)
        before = len(coder_prompts(h))
        await h.rt.retry_issue(n, "resume")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        later = coder_prompts(h)[before:]
        assert len(later) == 1 and "BUILD-GAMMA" in later[0]  # step 2 got its commit without a new session
        assert all(s.commit for s in rec.lane_steps)
        await h.rt.stop()

    run(main())


def test_a_step_that_changes_nothing_is_done_without_a_commit(tmp_path):
    async def main():
        quiet = {"match": {"role": "coder", "prompt_has": "BUILD-BETA"}, "text": "BETA-NOTE nothing to do", "edits": []}
        h, n = await started(tmp_path, responses=[rules()[0], quiet, rules()[2]])
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert [(s.status, bool(s.commit)) for s in rec.lane_steps] == [("succeeded", True), ("succeeded", False), ("succeeded", True)]
        await h.rt.stop()

    run(main())


def test_a_normal_ticket_and_one_with_only_the_mark_run_as_before(tmp_path):
    async def main():
        plain = {"match": {"role": "coder"}, "text": "Done.", "edits": [{"path": "x.txt", "content": "x\n"}]}
        h, n = await started(tmp_path, body="Please fix.", responses=[plain])
        m = h.gh.add_issue("Marked only", body=f"{lane_units.LANE_MARK}\nNo steps here.", labels=("mifal:ready",)).number
        await h.run_to_idle()
        for number, title in ((n, "Lane one"), (m, "Marked only")):
            rec = h.record(number)
            assert rec.status == "succeeded", rec.error
            assert rec.lane_steps == [] and f"mifal(#{number}): {title}" in commits(h, number)
        assert len(coder_prompts(h)) == 2  # one session for each ticket
        assert any("steps cannot be read" in e["message"] and e["type"] == "warning" for e in h.events(m))
        await h.rt.stop()

    run(main())


# -- the pure parts ----------------------------------------------------------------------------------------


def test_parse_reads_the_steps_by_their_marks_and_the_files_the_lane_owns():
    parts, owns = ul.parse(lane_body())
    assert [(p.n, p.title) for p in parts] == [(1, "Post page"), (2, "Move a note (#72)"), (3, "Last")]
    assert parts[1].text == "BUILD-BETA move a note" and owns == "- `web/a/**`"
    assert ul.parse("no marks") == ([], "")
    assert ul.parse(f"{lane_units.part_mark(2)}\n## Step 2 of 2: Late\n\ntext") == ([], "")  # steps start at 1
    body = lane_body().replace("## Step 2 of 3", "## Whatever")
    assert ul.parse(body) == ([], "")  # a heading that does not match its mark: not a lane we can read


def test_the_handovers_share_their_room_and_say_when_one_is_cut():
    big = "x" * 10_000
    out = ul.budget([big, "short", big, big, big, big])
    assert all(len(t.encode()) <= ul.HANDOVER_EACH + 100 for t in out) and out[1] == "short"
    assert "cut" in out[0] and sum(len(t.encode()) for t in out) <= ul.HANDOVER_TOTAL + 600 * 6
    assert ul.budget(["a"] * 3) == ["a"] * 3 and ul.budget([]) == []


def test_the_sections_of_each_role():
    steps = [LaneStep(n=1, title="A", status="succeeded", commit="a" * 40), LaneStep(n=2, title="B")]
    run_dir = Path("/nonexistent")
    assert "separate sessions" in ul.section(steps, run_dir, "planner")
    mine = ul.section(steps, run_dir, "coder", current=2, owns="- `x/**`", commits=[("a" * 40, "Step 1 of 2: A")])
    assert "[done] A (commit aaaaaaa)" in mine and "[this session] B" in mine and "`x/**`" in mine and "aaaaaaa Step 1 of 2: A" in mine
    assert "Build only this step" in mine
    fix = ul.section(steps, run_dir, "coder")
    assert "This round fixes" in fix and "Build only this step" not in fix
    assert "`## Step n of N`" in ul.section(steps, run_dir, "reviewer")
    assert ul.section([], run_dir, "coder") == ""


@pytest.mark.parametrize("deviation", ["went another way"])
def test_the_handovers_merge_with_the_step_in_front_of_each_text(deviation):
    from mifal.schemas import Handoff

    steps = [
        LaneStep(n=1, title="A", handoff=Handoff(deviations=[deviation], deviation_affects={deviation: "C1"}, unsure=["why?"])),
        LaneStep(n=2, title="B"), LaneStep(n=3, title="C", handoff=Handoff(deviations=["x"])),
    ]
    merged = ul.merge_handoffs(steps)
    assert merged.deviations == [f"Step 1: {deviation}", "Step 3: x"] and merged.unsure == ["Step 1: why?"]
    assert merged.deviation_affects == {f"Step 1: {deviation}": "C1"}
    assert ul.merge_handoffs([LaneStep(n=1, title="A")]) is None


def test_a_session_stopped_from_outside_continues_once_also_in_a_later_step(tmp_path):
    async def main():
        dies = {"match": {"role": "coder", "prompt_has": "BUILD-BETA", "resumed": False}, "killed_by": 15,
                "edits": [{"path": "beta.txt", "content": "half\n"}]}
        goes_on = {"match": {"role": "coder", "resumed": True}, "text": "BETA-NOTE continued", "edits": []}
        h, n = await started(tmp_path, responses=[dies, goes_on, *rules()])
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        resumed = [r for (node, _, _), (r, _) in zip(h.agents.prompts_seen, h.agents.limits_seen) if node == "Coder"]
        assert resumed == [None, None, "fake-session", None]  # step 2 continued once; step 3 started with a session of its own
        assert [s.status for s in rec.lane_steps] == ["succeeded"] * 3
        await h.rt.stop()

    run(main())
