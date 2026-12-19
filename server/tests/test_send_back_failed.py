"""One more round (issue #1154): Send back works on a failed run with an open PR, hands the Coder the findings the
used-up review rounds left, and Resume of a `retries_exhausted` run is refused."""

from __future__ import annotations

import asyncio

import pytest

from engine_stubs import Harness
from mifal.runtime.engine import MoveRefused
from mifal.runtime.paths import FINDINGS_CHECK_JSON
from mifal.runtime.runindex import save_record
from mifal.schemas import FindingCheck, FindingsCheckGroup, FindingsCheckReport, RunError, StepRecord

EXHAUSTED = "error: resuming replays the used-up review rounds and fails the same way. next: send it back for one more round (mifal issue send-back {n}), or retry from scratch"


def run(coro):
    return asyncio.run(coro)


def group(i: int, status: str, summary: str, file: str = "a.py", line: int = 3) -> FindingsCheckGroup:
    return FindingsCheckGroup(
        id=i, severity="blocking", summary=summary, file=file, line=line, reviewers=["code"],
        check=FindingCheck(status=status, reason=f"reason {i}"),  # type: ignore[arg-type]
    )


def fail_run(h: Harness, n: int, reason: str = "retries_exhausted", status: str = "failed", with_findings: bool = True):
    """Turn the finished run of #n into one that failed (as if its review loop ran out)."""
    rec = h.record(n)
    rec.status = status  # type: ignore[assignment]
    rec.error = RunError(reason=reason, message="All reviews failed 4 times; limit is 3 retries")
    if with_findings:
        step = StepRecord(
            id="99-check-findings", index=99, node_id="check_findings", node_type="findings_check",
            node_name="Check findings", status="succeeded",
        )
        rec.steps.append(step)
        d = h.paths.step_dir(str(n), rec.seq, step.id)
        d.mkdir(parents=True, exist_ok=True)
        report = FindingsCheckReport(findings=[
            group(1, "confirmed", "Join drops the last verdict"),
            group(2, "unclear", "Maybe a race in the join", "b.py", 9),
            group(3, "not_confirmed", "Typo in a comment", "c.py", 1),
        ])
        (d / FINDINGS_CHECK_JSON).write_text(report.model_dump_json(), encoding="utf-8")
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


async def first_run(h: Harness) -> int:
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    assert h.record(n).status == "succeeded"
    return n


def coder_prompts(h: Harness, n: int, seq: int) -> list[str]:
    rec = h.record(n, seq)
    return [
        (h.paths.step_dir(str(n), seq, s.id) / "prompt.md").read_text()
        for s in rec.steps if s.role == "coder" and (h.paths.step_dir(str(n), seq, s.id) / "prompt.md").exists()
    ]


def test_send_back_after_retries_exhausted_hands_over_the_findings_and_a_fresh_budget(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        first = h.record(n)
        fail_run(h, n)
        summary = await h.rt.send_back(n, "Please also check the empty case")
        assert summary.kind == "feedback" and summary.seq == 2
        started = h.record(n, 2)
        assert started.retries == {}
        await h.rt.run_until_idle()
        rec = h.record(n, 2)
        assert rec.status == "succeeded", rec.error
        assert rec.branch == first.branch and rec.pr.number == first.pr.number
        coder = coder_prompts(h, n, 2)
        assert coder
        for p in coder:
            assert "Join drops the last verdict" in p and "Maybe a race in the join" in p
            assert "Typo in a comment" not in p
            assert p.index("Join drops the last verdict") < p.index("Please also check the empty case")
        await h.rt.stop()

    run(main())


def test_send_back_skips_findings_the_note_already_holds(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        fail_run(h, n)
        left = h.rt._remaining_findings(h.record(n))
        assert left is not None
        await h.rt.send_back(n, left + "\nand more")
        assert h.record(n, 2).feedback.findings_text is None
        await h.rt.run_until_idle()
        await h.rt.stop()

    run(main())


def test_other_failures_carry_no_findings_text(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        fail_run(h, n, reason="step_error")
        await h.rt.send_back(n, "go on")
        assert h.record(n, 2).feedback.findings_text is None
        await h.rt.run_until_idle()
        await h.rt.stop()

    run(main())


def test_a_cancelled_run_is_accepted(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        fail_run(h, n, reason="cancelled", status="cancelled", with_findings=False)
        assert (await h.rt.send_back(n, "go on")).kind == "feedback"
        await h.rt.run_until_idle()
        await h.rt.stop()

    run(main())


def test_the_pr_is_found_on_an_earlier_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        pr = h.record(n).pr.number
        # run 2 failed with no PR of its own (a resume that died at its first step)
        second = h.record(n).model_copy(update={"seq": 2, "pr": None, "status": "failed", "steps": [],
                                                "error": RunError(reason="retries_exhausted", message="x")})
        h.paths.run_dir(str(n), 2).mkdir(parents=True, exist_ok=True)
        save_record(h.paths, second)
        h.rt.index.upsert(second)
        assert h.rt.index.latest_for_issue(n).seq == 2 and h.rt.index.latest_for_issue(n).pr is None
        summary = await h.rt.send_back(n, "one more")
        assert summary.seq == 3 and summary.kind == "feedback"
        assert h.record(n, 3).feedback.pr_number == pr
        await h.rt.run_until_idle()
        await h.rt.stop()

    run(main())


def test_refused_when_the_pr_is_closed_there_is_no_pr_or_a_run_is_active(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        fail_run(h, n)
        for state in ("merged", "closed"):
            h.gh.state.prs[0].state = state
            with pytest.raises(MoveRefused) as exc:
                await h.rt.send_back(n, "x")
            assert exc.value.code == "pr_not_open"
        h.gh.state.prs[0].state = "open"
        rec = h.record(n)
        rec.pr = None
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.send_back(n, "x")
        assert exc.value.code == "no_finished_run"
        rec = rec.model_copy(update={"status": "running"})
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.send_back(n, "x")
        assert exc.value.code == "run_active"
        await h.rt.stop()

    run(main())


def test_one_more_round_availability(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        assert (await h.rt.one_more_round(n))["available"] is False  # it succeeded
        fail_run(h, n)
        info = await h.rt.one_more_round(n)
        assert info["available"] is True and info["pr"] == h.record(n).pr.number
        assert "Join drops the last verdict" in info["note"] and "Typo" not in info["note"]
        h.gh.state.prs[0].state = "closed"
        assert (await h.rt.one_more_round(n))["available"] is False
        h.gh.state.prs[0].state = "open"
        fail_run(h, n, reason="step_error")
        assert (await h.rt.one_more_round(n))["available"] is False
        with pytest.raises(LookupError):
            await h.rt.one_more_round(999)
        await h.rt.stop()

    run(main())


def test_resume_of_a_retries_exhausted_run_is_refused_but_scratch_and_other_reasons_go_on(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        fail_run(h, n)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.retry_issue(n, "resume")
        assert exc.value.code == "retries_exhausted" and str(exc.value) == EXHAUSTED.format(n=n)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.retry_issue(n, "resume", from_seq=1)
        assert exc.value.code == "retries_exhausted"
        fail_run(h, n, reason="step_error", with_findings=False)
        rec = h.record(n)
        coder = next(st for st in rec.steps if st.role == "coder")
        coder.status = "failed"
        rec.error = RunError(reason="step_error", message="boom", step=coder.id)
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        resumed = await h.rt.retry_issue(n, "resume")
        assert resumed.seq == 2
        await h.rt.run_until_idle()
        await h.rt.stop()

    run(main())


def test_retry_blocker_sends_back_once_then_falls_back_to_scratch(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        fail_run(h, n)
        calls: list[str] = []
        real_send, real_retry = h.rt.send_back, h.rt.retry_issue

        async def send(number, note, **kw):
            calls.append("send_back")
            return await real_send(number, note, **kw)

        async def retry(number, mode, *a, **kw):
            calls.append(f"retry:{mode}")
            return await real_retry(number, mode, *a, **kw)

        h.rt.send_back, h.rt.retry_issue = send, retry  # type: ignore[method-assign]
        h.rt.stack._paused = lambda number: type("R", (), {"stack_hold": type("H", (), {"blocker": n})()})()  # type: ignore[method-assign]
        out = await h.rt.stack.retry_blocker(99)
        assert calls == ["retry:resume", "send_back"] and out.kind == "feedback"
        await h.rt.run_until_idle()
        # the PR is closed: send-back is refused, so one scratch run, no resume loop
        fail_run(h, n)
        h.gh.state.prs[0].state = "closed"
        calls.clear()
        out = await h.rt.stack.retry_blocker(99)
        assert calls == ["retry:resume", "send_back", "retry:scratch"]
        await h.rt.run_until_idle()
        await h.rt.stop()

    run(main())
