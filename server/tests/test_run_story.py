"""The run story (runtime/run_story.py): built by code from a run record, every sentence links to a step."""

from __future__ import annotations

from mifal.runtime.run_story import DiffTotals, build_story, story_markdown
from mifal.runtime.status_comment import render
from mifal.schemas import MergeStageRecord, PrRef, Risk, RunError, RunRecord, StepRecord
from mifal.schemas.runs import FindingCounts


def _step(index: int, name: str, ntype: str = "agent", **kw) -> StepRecord:
    base = dict(id=f"{index:02d}-{name.lower()}", index=index, node_id=name.lower(), node_type=ntype, node_name=name,
                status="succeeded")
    base.update(kw)
    return StepRecord.model_validate(base)


def _record(steps: list[StepRecord], **kw) -> RunRecord:
    base = dict(ticket="7", seq=1, kind="issue", created_at="t", status="succeeded", steps=steps,
                risk=Risk(level="medium", note=""), pr=PrRef(number=201, url="u"))
    base.update(kw)
    return RunRecord.model_validate(base)


def _review(index: int, name: str, verdict: str, blocking: int = 0, should_fix: int = 0) -> StepRecord:
    return _step(index, name, role="reviewer", verdict=verdict, findings=FindingCounts(blocking=blocking, should_fix=should_fix))


def _assert_links_exist(record: RunRecord, story) -> None:
    ids = {s.id for s in record.steps}
    for sentence in story:
        assert sentence.step_id in ids or sentence.anchor is not None, sentence


def _stage(status: str, **kw) -> MergeStageRecord:
    return MergeStageRecord.model_validate({"n": 1, "status": status, "pr": 201, **kw})


def test_one_round_run() -> None:
    rec = _record([_step(1, "Planner", role="planner"), _step(2, "Coder", role="coder", commit="abcdef1234"),
                   _review(3, "Security", "approve"), _review(4, "Tests", "approve"), _step(5, "Done", "end")])
    story = build_story(rec, diff=DiffTotals(3, 40, 5))
    assert [s.text for s in story] == [
        "Planned as medium risk.",
        "The Coder changed 3 files (+40 −5) and committed `abcdef1`.",
        "2 reviewers looked at it in 1 round; none asked for changes.",
        "Opened PR #201.",
    ]
    assert [s.step_id for s in story] == ["01-planner", "02-coder", "04-tests", "05-done"]
    _assert_links_exist(rec, story)


def test_fix_round_and_toggle() -> None:
    rec = _record([
        _step(1, "Planner", role="planner"), _step(2, "Coder", role="coder", commit="aaaaaaa1"),
        _review(3, "Security", "request_changes", blocking=2), _review(4, "Tests", "approve"),
        _step(5, "Coder2", role="coder", commit="bbbbbbb2", node_id="coder"),
        _review(6, "Security", "approve"), _review(7, "Tests", "approve"),
    ])
    story = build_story(rec, toggle="new-flow")
    assert story[0].text == "Planned as medium risk, behind the feature toggle `new-flow`."
    assert story[1].text == "The Coder committed `bbbbbbb` in 2 rounds."
    assert story[1].step_id == "05-coder2"
    assert story[2].text == "2 reviewers looked at it in 2 rounds; Security asked for changes (2 findings), nothing stayed open."
    _assert_links_exist(rec, story)


def test_open_findings_stay_open() -> None:
    rec = _record([_step(1, "Coder", role="coder"), _review(2, "Security", "request_changes", blocking=1, should_fix=2)])
    story = build_story(rec)
    assert "3 findings still open" in story[-2].text


def test_a_run_that_never_has_a_pr_does_not_say_it_finished_without_one() -> None:
    steps = [_step(1, "Check", "check"), _step(2, "End", "end")]
    for kind in ("verify", "review"):
        story = build_story(_record(steps, kind=kind, pr=None))
        assert not any("without a pull request" in s.text for s in story)
    story = build_story(_record(steps, pr=None))  # an issue run still says it
    assert story[-1].text == "Finished without a pull request."


def test_failed_run_names_step_and_reason() -> None:
    rec = _record([_step(1, "Planner", role="planner"), _step(2, "Coder", role="coder", status="failed")],
                  status="failed", pr=None, error=RunError(reason="step_error", message="Claude ran out of turns", step="02-coder"))
    story = build_story(rec)
    assert story[-1].text == "Failed at Coder: Claude ran out of turns."
    assert story[-1].step_id == "02-coder"
    _assert_links_exist(rec, story)


def test_waiting_run() -> None:
    rec = _record([_step(1, "Planner", role="planner"), _step(2, "Questions", "review", status="waiting")],
                  status="waiting", pr=None, waiting_step="02-questions")
    story = build_story(rec)
    assert story[-1].text == "Waiting for your answer at Questions."
    assert story[-1].step_id == "02-questions"


def test_merge_states() -> None:
    rec = _record([_step(1, "Coder", role="coder", commit="abcdef1"), _step(2, "Done", "end")])
    assert build_story(rec, merge_stages=[_stage("running")])[-1].text == "Opened PR #201, and it is being merged."
    assert build_story(rec, merge_stages=[_stage("succeeded")])[-1].text == "Opened PR #201, and it is merged."
    failed = build_story(rec, merge_stages=[_stage("failed", summary="CI failed on lint")])[-1]
    assert failed.text == "Opened PR #201, but the merge failed: CI failed on lint."
    assert failed.anchor == "merge" and failed.step_id is None
    assert "waiting for CI" in build_story(rec, merge_stages=[_stage("failed", waiting=True)])[-1].text
    merged = rec.model_copy(update={"pr": PrRef(number=201, url="u", state="merged")})
    assert build_story(merged)[-1].text == "Opened PR #201, and it is merged."
    # no stage records: no Merge section on the page, so the sentence links to the end step
    no_stages = build_story(merged)[-1]
    assert no_stages.anchor is None
    assert no_stages.step_id in {s.id for s in merged.steps}
    # the latest stage decides
    both = [_stage("failed", summary="x"), _stage("succeeded", n=2)]
    assert "is merged" in build_story(rec, merge_stages=both)[-1].text


def test_old_record_gives_fewer_sentences_without_crashing() -> None:
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", status="succeeded", steps=[_step(1, "Coder", role="coder")])
    story = build_story(rec)
    assert [s.text for s in story] == ["Finished without a pull request."]
    assert build_story(RunRecord(ticket="explore", seq=1, kind="explore", created_at="t")) == []


def test_status_comment_starts_with_the_story() -> None:
    rec = _record([_step(1, "Planner", role="planner"), _step(2, "Done", "end")])
    body = render(rec)
    first_paragraph = body.split("\n\n")[1]
    assert first_paragraph == story_markdown(build_story(rec)) == "Planned as medium risk. Opened PR #201."
