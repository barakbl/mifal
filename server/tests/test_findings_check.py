"""Before a fix round (#252): duplicates are merged, and one read-only step checks the blocking findings."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness, reviewer
from mifal.runtime import finding_merge
from mifal.runtime.paths import FINDINGS_CHECK_JSON
from mifal.workflows import WorkflowStore
from sqlmodel import Session, select

from mifal.db import FindingRow
from mifal.schemas import FindingsCheckReport, JoinNode


def run(coro):
    return asyncio.run(coro)


def configure(h: Harness, *, check: bool = True) -> None:
    store = WorkflowStore(h.project)
    graph = store.latest("default").graph.model_copy(deep=True)
    for node in graph.nodes:
        if node.type == "join":
            node.check_blocking_findings = check
    store.set_active("default", store.publish("default", graph).version)


def rule(node: str, severity: str, summary: str, file: str = "a.py", line: int = 3, attempt: int = 1) -> dict:
    return {
        "match": {"node": node, "attempt": attempt},
        "structured": {
            "verdict": "request_changes", "summary": f"{node} says request_changes after reading the whole diff",
            "findings": [{"severity": severity, "summary": summary, "file": file, "line": line}],
        },
    }


def checks_of(rec):
    return [s for s in rec.steps if s.node_type == "findings_check"]


def coder_prompt(h: Harness, rec, n: int, whole: bool = False) -> str:
    coders = [s for s in rec.steps if s.node_name == "Coder"]
    text = (h.paths.step_dir(str(n), 1, coders[1].id) / "prompt.md").read_text()
    return text if whole or "## Requested changes" not in text else text[text.index("## Requested changes"):]


def test_old_workflow_without_the_key_defaults_on():
    node = JoinNode.model_validate({"id": "j", "type": "join", "name": "J", "position": {"x": 0, "y": 0}})
    assert node.check_blocking_findings is True


def test_two_reviewers_one_finding_confirmed_runs_the_check_once(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1), reviewer("Security review", attempt=1)])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        checks = checks_of(rec)
        assert len(checks) == 1 and checks[0].role == "checker" and checks[0].status == "succeeded"
        assert checks[0].cost_usd >= 0 and checks[0].summary.startswith("1 confirmed")
        prompt = coder_prompt(h, rec, n)
        assert "(Code review, Security review)" in prompt
        assert prompt.count("a.py:3") == 1  # one finding, not two
        assert "Checker: confirmed" in prompt
        report = FindingsCheckReport.model_validate_json(
            (h.paths.step_dir(str(n), 1, checks[0].id) / FINDINGS_CHECK_JSON).read_text())
        assert report.findings[0].reviewers == ["Code review", "Security review"]
        with Session(h.engine) as sess:
            rows = sess.exec(select(FindingRow).where(FindingRow.round == 1)).all()
        dup = [r for r in rows if r.outcome == "duplicate_of"]
        assert len(dup) == 1 and dup[0].reviewer == "Security review"
        assert dup[0].duplicate_of == f"{[r for r in rows if r.reviewer == 'Code review'][0].step_id}:0"
        await h.rt.stop()

    run(main())


def test_findings_at_the_same_place_with_different_problems_stay_apart(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            rule("Code review", "blocking", "The parser drops the last line of input"),
            rule("Security review", "blocking", "SQL built from user text allows injection"),
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        prompt = coder_prompt(h, rec, n)
        assert prompt.count("a.py:3") == 2
        assert len(checks_of(rec)) == 1
        await h.rt.stop()

    run(main())


def test_not_confirmed_finding_is_left_out_and_nothing_left_passes(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            rule("Security review", "blocking", "Phantom bug [fake:check:not_confirmed]"),
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        join = [s for s in rec.steps if s.node_type == "join"]
        assert [s.outcome for s in join] == ["pass"]
        assert "1 blocking finding not confirmed" in join[0].summary
        assert len([s for s in rec.steps if s.node_name == "Coder"]) == 1  # no fix round
        groups = finding_merge.load(h.paths.step_dir(str(n), 1, join[0].id))
        assert groups is not None and groups[0].finding.check.status == "not_confirmed"
        assert "guard is already there" in groups[0].finding.check.reason
        with Session(h.engine) as s:
            rows = s.exec(select(FindingRow).where(FindingRow.reviewer == "Security review")).all()
        assert [r.outcome for r in rows] == ["not_confirmed"]
        await h.rt.stop()

    run(main())


def test_not_confirmed_blocking_with_a_should_fix_left_gives_one_soft_round(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            rule("Security review", "blocking", "Phantom bug [fake:check:not_confirmed]", file="b.py"),
            rule("Code review", "should_fix", "Rename the helper"),
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        prompt = coder_prompt(h, rec, n)
        assert "Phantom bug" not in coder_prompt(h, rec, n, whole=True)  # not in the reviewer verdicts either
        assert "Rename the helper" in prompt
        assert len(checks_of(rec)) == 1  # the second join has no blocking finding
        await h.rt.stop()

    run(main())


def test_unclear_finding_stays_blocking(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[rule("Security review", "blocking", "Maybe a bug [fake:check:unclear]")])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        prompt = coder_prompt(h, rec, n)
        assert "Maybe a bug" in prompt and "Checker: unclear" in prompt
        await h.rt.stop()

    run(main())


def test_a_failed_check_step_leaves_every_finding_as_given(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[rule("Security review", "blocking", "Real bug [fake:check:fail]")])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        checks = checks_of(rec)
        assert len(checks) == 1 and checks[0].status == "failed"
        prompt = coder_prompt(h, rec, n)
        assert "Real bug" in prompt and "Checker:" not in prompt
        await h.rt.stop()

    run(main())


def test_a_check_cut_short_by_the_usage_limit_leaves_no_step_running(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            rule("Security review", "blocking", "Real bug"),
            {"match": {"role": "checker"},
             "usage_limit": "You've hit your 5-hour limit \u00b7 resets 7:20pm (Asia/Jerusalem) (HTTP 429)"},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        checks = checks_of(rec)
        assert len(checks) == 1 and checks[0].status == "cancelled", [(s.node_name, s.status) for s in rec.steps]
        assert not [s for s in rec.steps if s.status == "running"]
        await h.rt.stop()

    run(main())


def test_setting_off_skips_the_check_but_still_merges(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            reviewer("Code review", attempt=1), rule("Security review", "blocking", "Phantom [fake:check:not_confirmed]"),
        ])
        configure(h, check=False)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert checks_of(rec) == []
        prompt = coder_prompt(h, rec, n)
        assert "Phantom" in prompt and "Code review found a problem" in prompt
        await h.rt.stop()

    run(main())


def test_no_blocking_finding_runs_no_check(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[rule("Security review", "should_fix", "Rename it")])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert checks_of(h.record(n)) == []
        await h.rt.stop()

    run(main())


def test_one_check_per_failed_join(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Security review")])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        joins = [s for s in rec.steps if s.node_type == "join"]
        assert len(joins) == 4 and len(checks_of(rec)) == 4
        assert all(c.parents == [j.id] for c, j in zip(checks_of(rec), joins))
        await h.rt.stop()

    run(main())
