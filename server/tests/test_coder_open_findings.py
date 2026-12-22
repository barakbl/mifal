"""Every Coder round gets every open review finding, whichever edge started it (#521)."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import wait_for
from mifal.runtime import ci_node, finding_merge
from mifal.schemas import Finding
from test_ci_node import RUN, checks, ci_harness, ci_steps, finish, pr_of, run, xml

FAST = {"delay_s": 0.001}


@pytest.fixture(autouse=True)
def github_shows_a_push_at_once(monkeypatch):
    """The CI step looks every 2 s whether GitHub shows the new head: 32 of the 46 s of one test here."""
    monkeypatch.setattr(ci_node, "_SYNC_S", 0.005)


SUMMARY = "is_scaffold_finding treats any text with 'unreachable' as scaffolding"


def should_fix(summary: str = SUMMARY, **match) -> dict:
    return {
        "match": {"node": "Code review", **match},
        "structured": {
            "verdict": "request_changes", "summary": "Code review wants one change after reading the diff",
            "findings": [{"severity": "should_fix", "summary": summary, "file": "design_review.py", "line": 102}],
        },
    }


class Gated:
    """Agent runner wrapper: call `n` of `node` waits on an event (and says when it started)."""

    def __init__(self, inner, holds: set[tuple[str, int]]) -> None:
        self.inner = inner
        self.calls: dict[str, int] = {}
        self.holds = {k: asyncio.Event() for k in holds}
        self.started = {k: asyncio.Event() for k in holds}

    async def run(self, req, on_trace):
        n = self.calls[req.node_name] = self.calls.get(req.node_name, 0) + 1
        key = (req.node_name, n)
        if key in self.holds:
            self.started[key].set()
            await self.holds[key].wait()
        return await self.inner.run(req, on_trace)


class Commits:
    """Agent runner wrapper: a Coder round after CI failed commits, so the PR head moves (#520)."""

    def __init__(self, inner, h) -> None:
        self.inner, self.h, self.coder_calls = inner, h, 0

    async def run(self, req, on_trace):
        result = await self.inner.run(req, on_trace)
        if req.node_name == "Coder":
            self.coder_calls += 1
            if self.coder_calls >= 2 and self.h.gh.state.prs:
                self.h.gh.set_head_sha(self.h.gh.state.prs[0].number, f"fix{self.coder_calls:04d}")
        return result


def head_of(h) -> str:
    return h.gh.state.prs[0].head_sha


def coders(h, n):
    return [s for s in h.record(n).steps if s.role == "coder"]


def prompt_of(h, n, step) -> str:
    return (h.paths.step_dir(str(n), 1, step.id) / "prompt.md").read_text()


def requested(prompt: str) -> str:
    return prompt[prompt.index("## Requested changes"):] if "## Requested changes" in prompt else ""


def ci_fails(h, sha: str, message: str = "assert 1 == 2") -> None:
    checks(h, sha, server="failure")
    h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", message)))


def ci_passes(h, sha: str) -> None:
    checks(h, sha, server="success")
    h.gh.set_run_report(RUN, "server-junit", xml(("tests.test_a", "test_x", None)))


def test_ci_fails_and_a_reviewer_asks_for_a_change_in_the_same_round(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[should_fix(attempt=1)], defaults=FAST)
        await h.rt.start()
        n = h.issue()

        async def driver():
            sha = (await pr_of(h)).head_sha
            await wait_for(lambda: sum(
                1 for s in h.record(n).steps if s.role == "reviewer" and s.status == "succeeded") >= 6)
            ci_fails(h, sha)
            await wait_for(lambda: len(ci_steps(h, n)) >= 2)
            ci_passes(h, sha)

        await finish(h, n, driver())
        text = prompt_of(h, n, coders(h, n)[1])
        assert "CI failed on" in text and "assert 1 == 2" in text
        assert SUMMARY in requested(text) and "design_review.py:102" in text
        assert "nice_to_have" not in text.split("## Requested changes")[1]  # the other reviewers' ideas are follow-ups
        assert requested(text).count("**should_fix**") == 1
        await h.rt.stop()

    run(main())


def test_a_review_that_finishes_after_the_ci_round_started_reaches_the_next_round(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[should_fix(attempt=1), should_fix(attempt=2)], defaults=FAST)
        gate = Gated(h.agents, {("Code review", 1), ("Coder", 2)})
        h.ports.agents = gate
        await h.rt.start()
        n = h.issue()

        async def driver():
            sha = (await pr_of(h)).head_sha
            ci_fails(h, sha)
            await asyncio.wait_for(gate.started[("Coder", 2)].wait(), 30)  # the CI round runs, the review is out
            assert SUMMARY not in prompt_of(h, n, coders(h, n)[1])
            gate.holds[("Code review", 1)].set()
            await wait_for(lambda: any("arrived during the Coder round" in e["message"] for e in h.events(n)))
            gate.holds[("Coder", 2)].set()
            await wait_for(lambda: len(ci_steps(h, n)) >= 2)
            ci_passes(h, sha)

        await finish(h, n, driver())
        cs = coders(h, n)
        assert len(cs) >= 3
        assert SUMMARY in requested(prompt_of(h, n, cs[2]))  # never lost
        await h.rt.stop()

    run(main())


def test_the_500_replay_a_finding_raised_again_is_marked_and_first(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[
            should_fix(attempt=1), should_fix(attempt=2), should_fix(attempt=3),
        ], defaults=FAST)
        h.ports.agents = Commits(h.agents, h)
        await h.rt.start()
        n = h.issue()

        async def driver():
            await pr_of(h)
            for round_no in (1, 2, 3):  # CI fails each round once that round's review is in
                await wait_for(lambda r=round_no: sum(
                    1 for s in h.record(n).steps if s.node_name == "Code review" and s.status == "succeeded") >= r)
                ci_fails(h, head_of(h), f"failure {round_no}")
                await wait_for(lambda r=round_no: len(coders(h, n)) > r)
                await wait_for(lambda r=round_no: len(ci_steps(h, n)) > r)
            ci_passes(h, head_of(h))

        await finish(h, n, driver())
        texts = [requested(prompt_of(h, n, c)) for c in coders(h, n)]
        assert SUMMARY in texts[1] and "raised" not in texts[1]
        assert "raised 2 times, not addressed" in texts[2]
        assert "raised 3 times, not addressed" in texts[3]
        await h.rt.stop()

    run(main())


def test_a_verdict_an_earlier_coder_round_already_had_is_not_sent_again(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[should_fix(attempt=1), should_fix(attempt=2)], defaults=FAST)
        gate = Gated(Commits(h.agents, h), {("Code review", 2)})  # the re-review of round 2 is still out when CI fails again
        h.ports.agents = gate
        await h.rt.start()
        n = h.issue()

        async def driver():
            sha = (await pr_of(h)).head_sha
            await wait_for(lambda: any(
                s.node_name == "Code review" and s.status == "succeeded" for s in h.record(n).steps))
            ci_fails(h, sha, "failure one")
            await asyncio.wait_for(gate.started[("Code review", 2)].wait(), 60)
            await wait_for(lambda: len(ci_steps(h, n)) >= 2)
            ci_fails(h, head_of(h), "failure two")
            await wait_for(lambda: len(coders(h, n)) >= 3)
            gate.holds[("Code review", 2)].set()
            await wait_for(lambda: len(ci_steps(h, n)) >= 3)
            ci_passes(h, head_of(h))

        await finish(h, n, driver())
        cs = coders(h, n)
        assert SUMMARY in requested(prompt_of(h, n, cs[1]))  # round B had it
        assert SUMMARY not in requested(prompt_of(h, n, cs[2]))  # round C does not get it again
        await h.rt.stop()

    run(main())


def f(summary: str, file: str = "a.py", line: int | None = 10) -> Finding:
    return Finding(severity="should_fix", summary=summary, file=file, line=line)


def test_the_step_detail_api_counts_how_often_a_reviewer_raised_a_finding(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mifal.api import runtime_routes
    from mifal.runtime.paths import VERDICT_JSON
    from mifal.schemas import RunRecord, StepRecord, VerdictOutput

    h = ci_harness(tmp_path)
    steps = []
    for i, step_id in enumerate(["05-code-review", "15-code-review", "25-code-review"], 1):
        steps.append(StepRecord(id=step_id, index=i * 10, node_id="n_review", node_type="agent",
                                node_name="Code review", role="reviewer", status="succeeded"))
        d = h.paths.step_dir("9", 1, step_id)
        d.mkdir(parents=True)
        verdict = VerdictOutput(verdict="request_changes", summary="s", findings=[f(SUMMARY, "design_review.py", 100 + i)])
        (d / VERDICT_JSON).write_text(verdict.model_dump_json())
    record = RunRecord.model_construct(ticket="9", seq=1, steps=steps)
    monkeypatch.setattr(runtime_routes, "_paths", lambda request: h.paths)
    findings = [f(SUMMARY, "design_review.py", 103)]
    assert runtime_routes._with_raised(SimpleNamespace(), record, "25-code-review", findings)[0].raised == 3
    assert runtime_routes._with_raised(SimpleNamespace(), record, "05-code-review", findings)[0].raised == 1


def test_repeat_counts_count_the_same_problem_in_earlier_rounds():
    problem = "The delete button is unreachable by keyboard"
    earlier = [[f(problem, line=10)], [f("The delete button is unreachable by keyboard.", line=12)], [f("other thing")]]
    assert finding_merge.repeat_counts(earlier, [f(problem, line=11)]) == [3]
    assert finding_merge.repeat_counts(earlier, [f(problem, file="b.py")]) == [1]  # other file
    assert finding_merge.repeat_counts(earlier, [f(problem, line=40)]) == [1]  # line too far
    assert finding_merge.repeat_counts(earlier, [f("Totally different words here")]) == [1]
    assert finding_merge.repeat_counts([], [f(problem)]) == [1]
