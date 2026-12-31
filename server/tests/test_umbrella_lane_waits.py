"""Issue #1584: a lane that changes a file of another lane waits for it, two lanes never wait for each other, and a lane that fails
holds only the tickets that wait for it (docs/autonomous-umbrella.md). Real git with a bare origin, FakeGitHub, scripted agents and
checks; nothing waits on a clock and no real model runs."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from engine_stubs import sh
from sqlmodel import Session
from test_autonomous_never_ask import build, fails, merge_into, rows, seqs, status_of, advance_to, until
from test_autonomous_umbrella import ctx_of, profile, req
from test_stacked_runs import Clone, git
from test_umbrella_lane_steps import lane_body

from mifal import autonomous
from mifal.runtime import integration, lane_units, lane_waits, never_ask, umbrella_contract as uc, umbrella_result
from mifal.runtime.executor import HOLD_REASONS

# (title, text) of the steps of each lane: the text names the step, the rule that builds it and the file it writes
OWNS_A, OWNS_B = "- `web/a/**`", "- `api/**`"


def step(key: str, text: str = "") -> tuple[str, str]:
    return (f"Step {key}", f"BUILD-{key} {text}".strip())


def edit(key: str, path: str, content: str | None = None) -> dict[str, Any]:
    """The Coder of the step `BUILD-<key>` writes `path`."""
    return {"match": {"role": "coder", "prompt_has": f"BUILD-{key}"}, "text": f"{key}-NOTE done.\n\nDone.",
            "edits": [{"path": path, "content": content or f"{key}\n"}]}


async def scenario(tmp_path, lanes: dict[str, tuple[list[tuple[str, str]], str]], rules: list[dict[str, Any]], *, built: list[str] | None = None,
                   after: dict[str, str] | None = None, base: dict[str, str] | None = None):
    """An autonomous umbrella with one ticket for each lane (`lanes`: key -> (steps, owns)), the contract saved as the opening of
    #1582 leaves it. `after`: a lane that waits for another one on GitHub. `base`: files that are on the shared branch already."""
    h = build(tmp_path, rules, autonomy=2)
    nums: dict[str, int] = {}
    for key, (steps, owns) in lanes.items():
        nums[key] = h.gh.add_issue(f"Lane {key}", body=lane_body(steps, owns), labels=()).number
    profile(h)
    await h.rt.pause()
    await h.rt.start()
    await h.rt.sync_now()
    out = await autonomous.start(ctx_of(h), req(list(nums.values())))
    h.gh.close_issue(out.contract_ticket, None, "completed")
    contract = {
        "promises": [], "new_tickets": [], "built": built or [],
        "lanes": [{"key": k, "title": f"Lane {k}", "owns": [o.strip("- `") for o in owns.splitlines()], "steps": [t for t, _ in steps], "blocked_by": []}
                  for k, (steps, owns) in lanes.items()],
    }
    uc.update(h.engine, out.umbrella, lambda d: d.update({
        "lock": {"contract": contract}, "opened": dict(nums), "lanes": {k: [t for t, _ in steps] for k, (steps, _) in lanes.items()},
        "opened_done": True,
    }))
    for blocked, blocker in (after or {}).items():
        h.gh.add_blocked_by(nums[blocked], nums[blocker])
    for path, content in (base or {}).items():
        clone = clone_of(h)
        (clone.dir / path).parent.mkdir(parents=True, exist_ok=True)
        clone.push_commit(out.branch, path, content)
    await h.rt.sync_now()
    await h.rt.resume()
    await h.rt.sync_now()
    return h, out, nums


def clone_of(h) -> Clone:
    """A second clone of origin, made once: what the merge stage does to the shared branch behind mifal's back."""
    if not hasattr(h, "lane_clone"):
        h.lane_clone = Clone(h)
    return h.lane_clone


def hold_of(h, n: int):
    latest = h.rt.index.latest_for_issue(n)
    return latest.stack_hold if latest is not None else None


def lane_log(h, umbrella: int) -> list[str]:
    return [e.text for e in rows(h, umbrella, "lane")]


def branch_files(h, n: int) -> list[str]:
    return sh("git", "ls-tree", "-r", "--name-only", f"mifal/issue-{n}", cwd=h.root).splitlines()


def coder_prompts(h, key: str) -> list[str]:
    return [p for node, p, _ in h.agents.prompts_seen if node == "Coder" and f"BUILD-{key}" in p]


TWO = {"A": ([step("A1")], OWNS_A), "B": ([step("B1"), step("B2")], OWNS_B)}


def test_a_lane_that_changes_a_file_of_a_running_lane_pauses_after_its_commit_and_goes_on_once_it_has_merged(tmp_path):
    async def main():
        rules = [edit("A1", "web/a/one.txt"), edit("B1", "web/a/shared.txt", "from B\n"), edit("B2", "api/three.txt")]
        h, out, n = await scenario(tmp_path, TWO, rules)
        a, b = n["A"], n["B"]
        await h.run_to_idle()
        reason = f"Waits for lane #{a}: both change web/a/shared.txt"
        assert status_of(h, a) == "succeeded" and status_of(h, b) == "waiting"
        hold = hold_of(h, b)
        assert hold is not None and hold.kind == "lane" and hold.blocker == a and hold.reason == reason
        assert hold.card_text() == reason and h.record(b).error.reason == HOLD_REASONS["lane"]
        assert [s.status for s in h.record(b).lane_steps] == ["succeeded", "pending"]  # paused after the commit, before step 2
        assert len(coder_prompts(h, "B2")) == 0 and f"#{b}: {reason}" in lane_log(h, out.umbrella)
        assert lane_waits.pending(h.engine, b) == {"on": [a], "files": ["web/a/shared.txt"]}
        await h.rt.stack.tick()  # A is not merged: nothing happens
        await h.run_to_idle()
        assert status_of(h, b) == "waiting" and seqs(h, b) == [1]
        # A merges into the shared branch; B takes it in and builds its next step
        merge_into(h, clone_of(h), out.branch, a)
        await h.rt.stack.tick()
        await h.run_to_idle()
        assert seqs(h, b) == [1, 2] and status_of(h, b) == "succeeded", h.record(b).error
        assert "web/a/one.txt" in branch_files(h, b) and "api/three.txt" in branch_files(h, b)  # A's change is in B's branch
        assert [s.status for s in h.record(b).lane_steps] == ["succeeded", "succeeded"]
        assert len(coder_prompts(h, "B1")) == 1 and len(coder_prompts(h, "B2")) == 1  # a built step is not built again
        assert lane_waits.pending(h.engine, b) is None
        assert any(t.startswith(f"#{b}: lane #{a} is merged") for t in lane_log(h, out.umbrella))
        await h.rt.stop()

    asyncio.run(main())


def test_the_clash_in_the_last_step_pauses_too_and_a_merge_conflict_is_resolved_by_one_session(tmp_path):
    async def main():
        resolve = {"match": {"role": "coder", "prompt_has": "Merge main and resolve the conflicts"}, "text": "Resolved.\n\nDone.",
                   "edits": [{"path": "web/a/base.txt", "content": "A line\nB line\n"}]}
        rules = [resolve, edit("A1", "web/a/base.txt", "A line\n"), edit("B1", "web/a/base.txt", "B line\n")]
        lanes = {"A": ([step("A1")], OWNS_A), "B": ([step("B1")], OWNS_B)}
        h, out, n = await scenario(tmp_path, lanes, rules, base={"web/a/base.txt": "base\n"})
        a, b = n["A"], n["B"]
        await h.run_to_idle()
        assert status_of(h, b) == "waiting" and hold_of(h, b).reason == f"Waits for lane #{a}: both change web/a/base.txt"
        assert [s.status for s in h.record(b).lane_steps] == ["succeeded"]  # every step is built: the pause is before the review
        assert not any(node in ("Code review", "Spec review") and "BUILD-B1" in p for node, p, _ in h.agents.prompts_seen)
        merge_into(h, clone_of(h), out.branch, a)
        await h.rt.stack.tick()
        await h.run_to_idle()
        assert status_of(h, b) == "succeeded", h.record(b).error
        assert sh("git", "show", f"mifal/issue-{b}:web/a/base.txt", cwd=h.root) == "A line\nB line"
        assert sum(1 for node, p, _ in h.agents.prompts_seen if node == "Coder" and "Merge main and resolve the conflicts" in p) == 1
        assert len(coder_prompts(h, "B1")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_the_session_that_resolves_a_merge_conflict_cannot_change_a_locked_test(tmp_path):
    async def main():
        resolve = {"match": {"role": "coder", "prompt_has": "Merge main and resolve the conflicts"}, "text": "Resolved.\n\nDone.",
                   "edits": [{"path": "web/a/base.txt", "content": "A line\nB line\n"}, {"path": "tests/locked.txt", "content": "weakened\n"}]}
        rules = [resolve, edit("A1", "web/a/base.txt", "A line\n"), edit("B1", "web/a/base.txt", "B line\n")]
        lanes = {"A": ([step("A1")], OWNS_A), "B": ([step("B1")], OWNS_B)}
        h, out, n = await scenario(tmp_path, lanes, rules, base={"web/a/base.txt": "base\n", "tests/locked.txt": "locked\n"})
        a, b = n["A"], n["B"]
        locked = {"tests/locked.txt": {"hash": uc._sha("locked\n"), "text": "locked\n"}}  # noqa: SLF001
        uc.update(h.engine, out.umbrella, lambda d: d["lock"].__setitem__("files", locked))
        await h.run_to_idle()
        assert status_of(h, b) == "waiting"
        merge_into(h, clone_of(h), out.branch, a)
        await h.rt.stack.tick()
        await h.run_to_idle()
        assert status_of(h, b) == "succeeded", h.record(b).error
        assert sum(1 for node, p, _ in h.agents.prompts_seen if node == "Coder" and "Merge main and resolve the conflicts" in p) == 1
        assert sh("git", "show", f"mifal/issue-{b}:web/a/base.txt", cwd=h.root) == "A line\nB line"  # the resolution is kept
        assert sh("git", "show", f"mifal/issue-{b}:tests/locked.txt", cwd=h.root) == "locked"  # the locked test is not
        merge = sh("git", "log", "-1", "--format=%H", "--grep", "Merge .* into the lane", f"mifal/issue-{b}", cwd=h.root)
        assert merge, "the resolution is a commit of its own"
        assert sh("git", "show", f"{merge}:tests/locked.txt", cwd=h.root) == "locked"  # not even in the commit of the resolution
        await h.rt.stop()

    asyncio.run(main())


def test_two_lanes_that_change_each_others_files_do_not_both_wait(tmp_path):
    async def main():
        rules = [edit("A1", "api/from-a.txt"), edit("B1", "web/a/from-b.txt")]
        lanes = {"A": ([step("A1")], OWNS_A), "B": ([step("B1")], OWNS_B)}
        h, out, n = await scenario(tmp_path, lanes, rules)
        await h.run_to_idle()
        a, b = n["A"], n["B"]
        waiting = [x for x in (a, b) if status_of(h, x) == "waiting"]
        done = [x for x in (a, b) if status_of(h, x) == "succeeded"]
        assert len(waiting) == 1 and len(done) == 1, (status_of(h, a), status_of(h, b))
        other = done[0]
        assert hold_of(h, waiting[0]).blocker == other
        assert lane_waits.pending(h.engine, other) is None
        text = [t for t in lane_log(h, out.umbrella) if "already waits" in t]
        assert len(text) == 1 and f"Lane #{waiting[0]} already waits for lane #{other}" in text[0]
        merge_into(h, clone_of(h), out.branch, other)
        await h.rt.stack.tick()
        await h.run_to_idle()
        assert status_of(h, a) == "succeeded" and status_of(h, b) == "succeeded"
        await h.rt.stop()

    asyncio.run(main())


def test_a_pause_holds_across_a_restart(tmp_path):
    async def main():
        rules = [edit("A1", "web/a/one.txt"), edit("B1", "web/a/shared.txt"), edit("B2", "api/three.txt")]
        h, out, n = await scenario(tmp_path, TWO, rules)
        a, b = n["A"], n["B"]
        await h.run_to_idle()
        assert status_of(h, b) == "waiting"
        await h.rt.stop()
        h2 = h.make_runtime()  # the restarted server
        h.rt = h2
        await h2.start()
        await h.run_to_idle()
        await h2.stack.tick()
        await h.run_to_idle()
        assert status_of(h, b) == "waiting" and hold_of(h, b).blocker == a and seqs(h, b) == [1]  # still held, and no new run
        assert lane_waits.pending(h.engine, b) is not None
        merge_into(h, clone_of(h), out.branch, a)
        await h2.stack.tick()
        await h.run_to_idle()
        assert status_of(h, b) == "succeeded"
        await h2.stop()

    asyncio.run(main())


def test_a_file_that_no_lane_owns_is_logged_once_for_each_file_and_lane_and_pauses_nothing(tmp_path):
    async def main():
        rules = [edit("A1", "web/a/one.txt"), edit("B1", "docs/loose.txt", "one\n"), edit("B2", "docs/loose.txt", "two\n")]
        h, out, n = await scenario(tmp_path, TWO, rules)
        await h.run_to_idle()
        b = n["B"]
        assert status_of(h, b) == "succeeded" and hold_of(h, b) is None
        text = [t for t in lane_log(h, out.umbrella) if "docs/loose.txt" in t]
        assert text == [f"#{b} changed docs/loose.txt, a file that no lane owns. Nothing waits for it."]
        await h.rt.stop()

    asyncio.run(main())


def test_a_file_of_the_built_list_pauses_nothing_and_is_not_logged(tmp_path):
    async def main():
        rules = [edit("A1", "web/a/one.txt"), edit("B1", "web/a/dist/app.js"), edit("B2", "api/three.txt")]
        h, out, n = await scenario(tmp_path, TWO, rules, built=["web/a/dist/**"])
        await h.run_to_idle()
        assert status_of(h, n["B"]) == "succeeded" and lane_log(h, out.umbrella) == []
        await h.rt.stop()

    asyncio.run(main())


def test_a_clash_with_a_lane_that_was_set_aside_pauses_nothing_and_says_so(tmp_path):
    async def main():
        rules = [fails_lane("A1"), edit("B1", "api/one.txt"), edit("B2", "api/two.txt")]
        h, out, n = await scenario(tmp_path, TWO, rules)
        a, b = n["A"], n["B"]
        await until(h, lambda: status_of(h, a) == "cancelled" and status_of(h, b) == "succeeded")
        assert never_ask.is_set_aside(h.engine, a)
        verdict = lane_waits.after_step(h.engine, h.rt.index, b, ["web/a/shared.txt"])  # a later step of B changes a file of A
        assert verdict.hold is None and lane_waits.pending(h.engine, b) is None
        text = f"#{b} changes web/a/shared.txt, a file of lane #{a}, which is set aside. #{b} does not wait for it."
        assert verdict.lines == [text]
        assert lane_waits.after_step(h.engine, h.rt.index, b, ["web/a/shared.txt"]).lines == []  # said once
        await h.rt.stop()

    asyncio.run(main())


def fails_lane(key: str) -> dict[str, Any]:
    return {"match": {"role": "coder", "prompt_has": f"BUILD-{key}"}, "error": "the Coder crashed"}


# The deadline of a wait that polls (it ends the moment the condition holds). This test runs three lane runs and the gate's second try of
# the failed lane; with random delays before every database statement (`-p chaos`) that takes minutes, not seconds.
SLOW = 240.0


@pytest.mark.timeout(600)
def test_a_lane_that_fails_holds_only_what_waits_for_it_and_the_final_check_still_runs(tmp_path):
    async def main():
        rules = [fails_lane("A1"), edit("B1", "api/b.txt"), edit("C1", "docs/c.txt")]
        lanes = {"A": ([step("A1")], OWNS_A), "B": ([step("B1")], OWNS_B), "C": ([step("C1")], "- `docs/**`")}
        h, out, n = await scenario(tmp_path, lanes, rules, after={"B": "A"})
        a, b, c = n["A"], n["B"], n["C"]
        await until(h, lambda: status_of(h, a) == "cancelled" and status_of(h, c) == "succeeded", SLOW)
        assert never_ask.is_set_aside(h.engine, a)
        assert status_of(h, b) == "queued" and h.record(b).started_at is None  # the lane that waits for it did not start
        assert seqs(h, b) == [1] and coder_prompts(h, "B1") == []
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {b: a}
        assert integration.sub_unblocked(h.engine, h.rt.index, b, [a]) is False
        # the third lane merges: only a lane that failed and what waits for it are left, and the umbrella goes to its final check
        merge_into(h, clone_of(h), out.branch, c)
        await advance_to(h, out.umbrella, "your_turn", SLOW)
        final = h.gh.find_pr(out.branch)
        assert f"Closes #{c}" in final.body and f"Closes #{b}" not in final.body
        assert f"- #{b}: waits for lane #{a}" in final.body and "## Not built" in final.body
        result = umbrella_result.result(h.rt, out.umbrella)
        assert [(x["ticket"]) for x in result["set_aside"]] == [a]
        assert result["not_built"] == [{"ticket": b, "reason": f"Waits for lane #{a}, which was not built"}]
        assert status_of(h, b) == "queued"  # still no run
        await h.rt.stop()

    asyncio.run(main())


def test_trying_the_failed_lane_again_releases_the_lane_that_waits_for_it(tmp_path):
    async def main():
        rules = [fails_lane("A1"), edit("B1", "api/b.txt")]
        lanes = {"A": ([step("A1")], OWNS_A), "B": ([step("B1")], OWNS_B)}
        h, out, n = await scenario(tmp_path, lanes, rules, after={"B": "A"})
        a, b = n["A"], n["B"]
        await until(h, lambda: status_of(h, a) == "cancelled")
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {b: a}
        h.agents._rules.insert(0, edit("A1", "web/a/one.txt"))  # noqa: SLF001 - the second attempt works
        await h.rt.retry_issue(a, "scratch", ask_replace=False)
        await until(h, lambda: status_of(h, a) == "succeeded")
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {}
        assert status_of(h, b) == "queued"  # an ordinary blocker: it waits for the merge of A
        merge_into(h, clone_of(h), out.branch, a)
        assert integration.sub_unblocked(h.engine, h.rt.index, b, [a]) is True
        await until(h, lambda: status_of(h, b) == "succeeded")
        await h.rt.stop()

    asyncio.run(main())


def test_without_lanes_a_ticket_that_waits_for_a_set_aside_ticket_goes_on(tmp_path):
    async def main():
        h = build(tmp_path, [{"match": {"role": "coder", "ticket": "1"}, "error": "the Coder crashed"}], autonomy=2)
        from test_autonomous_never_ask import started

        out, (a, b) = await started(h, 2, after={2: 1})
        await until(h, lambda: status_of(h, a) == "cancelled" and status_of(h, b) == "succeeded")
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {} and lane_waits.not_built(h.engine, h.rt.index, out.umbrella) == []
        await h.rt.stop()

    asyncio.run(main())


def test_what_waits_for_a_failed_lane_stays_held_through_a_pause_from_a_clash_and_through_other_tickets(tmp_path):
    async def main():
        rules = [fails_lane("A1"), edit("B1", "api/b.txt"), edit("C1", "docs/c.txt"), edit("D1", "tools/d.txt")]
        lanes = {"A": ([step("A1")], OWNS_A), "B": ([step("B1")], OWNS_B), "C": ([step("C1")], "- `docs/**`"), "D": ([step("D1")], "- `tools/**`")}
        h, out, n = await scenario(tmp_path, lanes, rules, after={"C": "B"})  # C waits for B on GitHub
        a, b, c, d = n["A"], n["B"], n["C"], n["D"]
        await until(h, lambda: status_of(h, a) == "cancelled" and status_of(h, b) == "succeeded" and status_of(h, d) == "succeeded")
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {}  # B did not wait for A
        uc_row = lane_waits.read(h.engine, out.umbrella)
        uc_row["waits"][str(b)] = {"on": [a], "files": ["web/a/x.txt"]}  # what a pause for A leaves (B paused before A failed)
        lane_waits._write(h.engine, out.umbrella, uc_row)  # noqa: SLF001
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {b: a, c: a}  # D is neither: it goes on
        assert lane_waits.not_built(h.engine, h.rt.index, out.umbrella) == [(b, a), (c, a)]
        await h.rt.stack.tick()  # the lane it waits for is not merged: nothing resumes
        assert seqs(h, b) == [1]
        # a lane that is merged is not stranded any more, and C waited only for B
        merge_into(h, clone_of(h), out.branch, b)
        assert lane_waits.stranded(h.engine, h.rt.index, out.umbrella) == {}
        await h.rt.stop()

    asyncio.run(main())
