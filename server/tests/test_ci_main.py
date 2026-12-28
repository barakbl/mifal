"""A failure that main has too does not send the ticket to the Coder (#1507, docs/ci.md). The case of 26 Dec 2026: two bars of
the dashboard overlapped by 11 px on main, and #1497 failed twice with exactly that. Fake GitHub, a real git origin."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness, wait_for
from test_ci_node import RUN, URL, ci_harness, ci_steps, finish, pr_of, run, still_clock  # noqa: F401  (fixture)
from test_main_moved import someone
from test_stacked_runs import coder, git

from mifal import merge_manager as mm
from mifal.runtime import ci_main
from mifal.runtime.ports import GhCheck

OVERLAP = "Error: /dashboard | 768 | light | overlap: the bars overlap by 11 px"
OVERLAP_ID = "/dashboard | 768 | light | overlap"
OWN = "Error: /settings | 768 | light | overflow: the form is 20 px wider than the screen"
OWN_ID = "/settings | 768 | light | overflow"
CHECK = "phone-audit-run (webkit 2)"
MAIN_RUN = 55
WAITING = "main has the same failure at {sha}: /dashboard, overlap. Waiting for main"


def url(n: int) -> str:
    return f"https://github.com/acme/widgets/actions/runs/{n}/job/1"


def main_checks(h: Harness, sha: str, n: int, state: str) -> None:
    """Main's commit: its push CI is green, and the nightly audit (a `schedule` run, the only one that audits pages since
    #1508) says `state`."""
    h.gh.set_checks(sha, [GhCheck(name="test", state="success", url=url(n + 1000)),
                          GhCheck(name=mm.PHONE_AUDIT_CHECK, state=state, url=url(n))])
    h.gh.set_run_event(n, "schedule")


def main_red(h: Harness, sha: str, n: int = MAIN_RUN, log: str = OVERLAP) -> None:
    main_checks(h, sha, n, "failure")
    h.gh.set_run_log(n, log)


def main_green(h: Harness, sha: str, n: int = 56) -> None:
    main_checks(h, sha, n, "success")


def pr_red(h: Harness, sha: str, log: str = OVERLAP) -> None:
    h.gh.set_checks(sha, [GhCheck(name=CHECK, state="failure", url=URL)])
    h.gh.set_run_log(RUN, log)


def pr_green(h: Harness, sha: str) -> None:
    h.gh.set_checks(sha, [GhCheck(name=CHECK, state="success", url=URL)])


def main_sha(h: Harness) -> str:
    return git(h.bare, "rev-parse", "main")


def coder_prompts(h: Harness, n: int) -> list[str]:
    rec = h.record(n)
    return [(h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text() for s in rec.steps if s.role == "coder"]


def waiting_step(h: Harness, n: int):
    return (s := ci_steps(h, n)) and s[0].waiting_on is not None and s[0]


def test_main_has_the_failure_so_the_step_waits_then_brings_main_in_and_no_coder_round_starts(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        push = someone(h)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)

        async def driver():
            pr = await pr_of(h)
            sha, pushed = pr.head_sha, git(h.bare, "rev-parse", f"mifal/issue-{n}")
            pr_red(h, sha)
            step = await wait_for(lambda: waiting_step(h, n))
            assert step.summary == WAITING.format(sha=old[:7]) and step.waiting_on.kind == "main"
            assert len([s for s in h.record(n).steps if s.role == "coder"]) == 1  # nobody was sent to look for it
            fixed = push("fix.txt", "fixed\n")  # main moves: the bars no longer overlap
            main_green(h, fixed)
            new = await wait_for(lambda: (x := git(h.bare, "rev-parse", f"mifal/issue-{n}")) != pushed and x)
            pr_green(h, new)
            h.gh.set_head_sha(pr.number, new)

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len([s for s in rec.steps if s.role == "coder"]) == 1
        assert rec.ci_main_merges == [git(h.bare, "rev-parse", "main")]
        assert ci_steps(h, n)[0].outcome == "pass" and ci_steps(h, n)[0].waiting_on is None
        await h.rt.stop()

    run(main())


def test_the_wait_ends_after_two_hours_and_the_coder_gets_the_failure_once_and_no_later_step_waits_again(tmp_path, still_clock):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha)
            await wait_for(lambda: waiting_step(h, n))
            still_clock.go(minutes=30)
            await wait_for(lambda: h.record(n).ci_main_wait_s >= 1800)
            mid = ci_steps(h, n)[0]
            assert mid.status == "running" and mid.outcome is None and mid.waiting_on is not None
            still_clock.go(minutes=240)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            second = "fixed0001"  # the Coder's round: the same failure again, and this time nobody waits
            pr_red(h, second)
            h.gh.set_head_sha(pr.number, second)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)[1:]))
            pr_green(h, "fixed0002")
            h.gh.set_head_sha(pr.number, "fixed0002")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first, second = ci_steps(h, n)[:2]
        assert first.outcome == "fail" and second.outcome == "fail"
        assert f"Main has it too at {old[:7]}: /dashboard, overlap" in first.summary and "waited" in first.summary
        assert OVERLAP_ID in coder_prompts(h, n)[1]
        assert rec.ci_main_wait_s >= ci_main.WAIT_MAX_S
        assert not any(e["message"].startswith("main has the same failure") for e in h.events(n)[-1:])  # no new wait
        await h.rt.stop()

    run(main())


def test_main_had_it_but_its_newest_commit_is_green_so_the_failed_jobs_run_again_once_and_green_passes(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        push = someone(h)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)
        newest = push("lucky.txt", "green by luck\n")
        main_green(h, newest)

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha)
            await wait_for(lambda: h.gh.state.reruns)
            assert h.gh.state.reruns == [RUN]
            pr_green(h, pr.head_sha)

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len([s for s in rec.steps if s.role == "coder"]) == 1 and ci_steps(h, n)[0].outcome == "pass"
        (note,) = rec.ci_rerun_notes.values()
        assert note.why == f"main had the same failure at {old[:7]}: /dashboard, overlap"
        await h.rt.stop()

    run(main())


def test_main_had_it_and_it_fails_again_after_the_rerun_so_the_coder_gets_it_with_the_commit_of_main(tmp_path, still_clock):
    async def main():
        h = ci_harness(tmp_path)
        push = someone(h)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)
        main_green(h, push("lucky.txt", "green by luck\n"))

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha)
            await wait_for(lambda: h.gh.state.reruns)
            still_clock.go(minutes=10)  # past the wait for the re-run to show: the same red
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            pr_green(h, "fixed0001")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = ci_steps(h, n)[0]
        assert first.outcome == "fail" and h.gh.state.reruns == [RUN]
        assert f"Main had it too at {old[:7]}: /dashboard, overlap" in first.summary
        assert f"Main had it too at {old[:7]}" in coder_prompts(h, n)[1] and OVERLAP_ID in coder_prompts(h, n)[1]
        await h.rt.stop()

    run(main())


def test_with_mixed_failures_the_coder_gets_only_the_ones_main_did_not_have(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha, OVERLAP + "\n" + OWN)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            pr_green(h, "fixed0001")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = ci_steps(h, n)[0]
        assert first.waiting_on is None and h.gh.state.reruns == []
        assert f"Main has these too, not from this ticket: /dashboard, overlap (at {old[:7]})" in first.summary
        result = (h.paths.step_dir(str(n), 1, first.id) / "result.json").read_text()
        assert f'"failed_tests": [\n  "{OWN_ID}"\n ]' in result  # the own failure only
        prompt = coder_prompts(h, n)[1]
        assert f"- `{OWN_ID}`" in prompt and f"- `{OVERLAP_ID}`" not in prompt  # the list of open failures
        assert "Main has these too, not from this ticket: /dashboard, overlap" in prompt
        await h.rt.stop()

    run(main())


def test_a_ticket_that_names_the_page_is_not_stuck_the_coder_gets_it_at_once(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.gh.add_issue("Fix the overlap on the dashboard", body="The two bars on `/dashboard` overlap by 11 px.",
                           labels=("mifal:ready",)).number
        main_red(h, main_sha(h))

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            pr_green(h, "fixed0001")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = ci_steps(h, n)[0]
        assert first.summary.startswith("CI failed on ") and OVERLAP_ID in first.summary
        assert "Main" not in first.summary and h.gh.state.reruns == [] and rec.ci_main_wait_s == 0
        assert OVERLAP_ID in coder_prompts(h, n)[1]
        await h.rt.stop()

    run(main())


def test_a_failed_job_that_names_no_test_matches_the_same_job_of_main(tmp_path):
    log = "##[mifal-job] lint\nruff: 3 errors\n##[error]lint failed in src/a.py\n##[error]Process completed with exit code 1.\n"

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        main_red(h, main_sha(h), log=log)
        h.gh.set_checks(main_sha(h), [GhCheck(name="lint", state="failure", url=url(MAIN_RUN))])
        h.gh.set_run_event(MAIN_RUN, "push")  # a failed job of main's own push CI

        async def driver():
            pr = await pr_of(h)
            h.gh.set_checks(pr.head_sha, [GhCheck(name="lint", state="failure", url=URL)])
            h.gh.set_run_log(RUN, log)
            step = await wait_for(lambda: waiting_step(h, n))
            assert step.summary.startswith(f"main has the same failure at {main_sha(h)[:7]}: ")
            assert h.gh.state.reruns == []
            h.gh.set_checks(pr.head_sha, [GhCheck(name="lint", state="success", url=URL)])
            h.gh.set_checks(main_sha(h), [GhCheck(name="lint", state="success", url=url(56))])

        await finish(h, n, driver())
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_an_unreadable_job_next_to_a_failure_of_main_is_the_tickets_own_so_nobody_waits(tmp_path):
    log = OVERLAP + "\n##[mifal-job] lint\nruff: 3 errors\n##[error]lint failed in src/a.py\n##[error]Process completed with exit code 1.\n"

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        main_red(h, main_sha(h))

        async def driver():
            pr = await pr_of(h)
            h.gh.set_checks(pr.head_sha, [GhCheck(name=CHECK, state="failure", url=URL), GhCheck(name="lint", state="failure", url=URL)])
            h.gh.set_run_log(RUN, log)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            pr_green(h, "fixed0001")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.ci_main_wait_s == 0 and h.gh.state.reruns == []
        await h.rt.stop()

    run(main())


def test_main_that_moves_with_a_conflict_sends_the_files_to_the_coder(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "shared.txt", "mine\n")])
        push = someone(h)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha)
            await wait_for(lambda: waiting_step(h, n))
            fixed = push("shared.txt", "theirs\n")
            main_green(h, fixed)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            pr_green(h, "fixed0001")
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = ci_steps(h, n)[0]
        assert "conflicts in shared.txt" in first.summary
        assert "- `shared.txt`" in coder_prompts(h, n)[1]
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("route,text,found", [
    ("/dashboard", "The two bars on `/dashboard` overlap", True),
    ("/dashboard", "Fix the page /dashboard.", True),
    ("/dashboard", "The page /dashboard/x is broken", False),
    ("/dashboard", "Fix /dashboardish", False),
    ("/", "The route / is the home page", False),
    ("/", "The route `/` is the home page", True),
    ("/dashboard", "nothing about it", False),
])
def test_a_page_is_named_in_the_ticket_as_a_whole_path(route, text, found):
    assert ci_main.named_in_ticket(f"{route} | 768 | light | overlap", text) is found


@pytest.mark.parametrize("tid,text,found", [
    ("tests/test_a.py::test_x", "tests/test_a.py::test_x fails", True),
    ("tests/test_a.py::test_x", "test_a.py is flaky", True),
    ("tests/test_a.py::test_race", "the test_race_condition test", False),
    ("tests/test_a.py::test_race", "the `test_race` test", True),
    ("tests/test_a.py::test_x", "unrelated", False),
])
def test_a_test_is_named_by_its_id_file_or_name(tid, text, found):
    assert ci_main.named_in_ticket(tid, text) is found


def test_a_playwright_test_is_named_by_its_spec_file():
    tid = "[chromium] e2e/board.spec.ts:12 › the board opens"
    assert ci_main.named_in_ticket(tid, "board.spec.ts fails on main") and not ci_main.named_in_ticket(tid, "other.spec.ts")


def test_labels_show_page_and_rule_once_at_most_three_and_count_the_rest():
    ids = [f"/dashboard | {w} | light | overlap" for w in (390, 768, 1280)] + [f"/p{i} | 390 | dark | clipped" for i in range(4)]
    assert ci_main.label(ids[0]) == "/dashboard, overlap"
    assert ci_main.labels(ids) == "/dashboard, overlap, /p0, clipped, /p1, clipped, +2 more"


def test_a_newer_commit_without_a_phone_audit_does_not_clear_a_browser_finding_of_the_nightly_run(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        push = someone(h)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)  # the nightly audit found the overlap on this commit
        newest = push("later.txt", "a push to main audits no pages\n")
        h.gh.set_checks(newest, [GhCheck(name="test", state="success", url=url(70)),
                                 GhCheck(name=mm.PHONE_AUDIT_CHECK, state="success", url=url(71))])  # skipped: audited nothing

        async def driver():
            pr = await pr_of(h)
            pr_red(h, pr.head_sha)
            step = await wait_for(lambda: waiting_step(h, n))
            assert step.summary == WAITING.format(sha=old[:7]) and h.gh.state.reruns == []
            assert len([s for s in h.record(n).steps if s.role == "coder"]) == 1
            pr_green(h, "fixed0001")  # the PR moves on (a push of its own)
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_a_job_of_the_pr_next_to_the_job_main_fails_is_the_tickets_own(tmp_path, still_clock):
    log = "##[mifal-job] lint\nruff: 3 errors\n##[error]lint failed in src/a.py\n##[error]Process completed with exit code 1.\n"
    both = log + "##[mifal-job] build\nboom\n##[error]build failed in src/b.py\n##[error]Process completed with exit code 1.\n"

    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        h.gh.set_checks(main_sha(h), [GhCheck(name="lint", state="failure", url=url(MAIN_RUN))])
        h.gh.set_run_event(MAIN_RUN, "push")
        h.gh.set_run_log(MAIN_RUN, log)

        async def driver():
            pr = await pr_of(h)
            h.gh.set_checks(pr.head_sha, [GhCheck(name="lint", state="failure", url=URL), GhCheck(name="build", state="failure", url=URL)])
            h.gh.set_run_log(RUN, both)
            await wait_for(lambda: h.gh.state.reruns)  # a job that names no test: the one re-run, as always
            still_clock.go(minutes=10)
            await wait_for(lambda: any(s.outcome == "fail" for s in ci_steps(h, n)))
            first = ci_steps(h, n)[0]
            assert first.waiting_on is None and "Not main's, from this ticket: build" in first.summary
            h.gh.set_checks("fixed0001", [GhCheck(name="lint", state="success", url=URL)])
            h.gh.set_head_sha(pr.number, "fixed0001")

        await finish(h, n, driver())
        assert h.record(n).ci_main_wait_s == 0
        await h.rt.stop()

    run(main())


def test_unaudited_moves_of_main_keep_the_last_merge_for_the_end_of_the_wait(tmp_path, still_clock):
    async def main():
        h = ci_harness(tmp_path)
        push = someone(h)
        await h.rt.start()
        n = h.issue()
        old = main_sha(h)
        main_red(h, old)  # the nightly audit found the overlap; pushes to main audit no pages

        def unaudited(name: str) -> str:
            sha = push(name, "a push to main\n")
            h.gh.set_checks(sha, [GhCheck(name="test", state="success", url=url(900 + len(name)))])
            return sha

        async def red_again(pr, previous: str) -> str:
            head = await wait_for(lambda: (x := git(h.bare, "rev-parse", f"mifal/issue-{n}")) != previous and x)
            pr_red(h, head)
            h.gh.set_head_sha(pr.number, head)
            await wait_for(lambda: waiting_step(h, n))
            return head

        async def driver():
            pr = await pr_of(h)
            head = pr.head_sha
            pr_red(h, head)
            await wait_for(lambda: waiting_step(h, n))
            for i in range(2):  # two moves that cannot tell: both are merged
                unaudited(f"m{i}.txt")
                head = await red_again(pr, git(h.bare, "rev-parse", f"mifal/issue-{n}") if i == 0 else head)
            merged = len(h.record(n).ci_main_merges)
            assert merged == 2
            for i in range(2, 4):  # more moves: the last merge is not spent on them
                last = unaudited(f"m{i}.txt")
            before = h.record(n).ci_main_wait_s
            still_clock.go(minutes=10)
            await wait_for(lambda: h.record(n).ci_main_wait_s > before)
            assert len(h.record(n).ci_main_merges) == 2
            still_clock.go(minutes=240)  # the limit: the reserved merge brings in main's newest commit
            await wait_for(lambda: len(h.record(n).ci_main_merges) == 3)
            assert h.record(n).ci_main_merges[-1] == last
            new = await wait_for(lambda: (x := git(h.bare, "rev-parse", f"mifal/issue-{n}")) != head and x)
            pr_green(h, new)
            h.gh.set_head_sha(pr.number, new)

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len([s for s in rec.steps if s.role == "coder"]) == 1
        await h.rt.stop()

    run(main())
