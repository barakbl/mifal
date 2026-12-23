"""#1351: an accepted finding stays accepted: other words for the same point, the reviewers' and checker's briefs, the
"Not done?" gate and the PR text. Pure code and the fake runner only."""

from __future__ import annotations

from mifal.runtime import finding_merge
from mifal.runtime.brief import BriefContext, _accepted_section, _phone_result_section, build_findings_check_brief
from mifal.runtime.deliver import _accepted_section as pr_accepted
from mifal.runtime.not_done import detect
from mifal.schemas import AcceptedFinding, Finding
from mifal.schemas.stubs import Handoff

ACCEPTED = (
    "Waiting message: no double space or colon, and it names the job that holds the sandbox: Only partly met. "
    "The empty-name label is fixed. The holding job is not named, because DeployJob has no holder field."
)
LATER = (
    "Waiting message: no double space or colon, and it names the job that holds the sandbox: Only partly met. "
    "The empty-name part is fixed and tested. The holder is not named, but SandboxView.last_job.holder is "
    "documented as 'who holds a sandbox now'."
)


def accepted(summary: str = ACCEPTED, **kw) -> AcceptedFinding:
    item, kind, _ = finding_merge.item_of(summary)
    return AcceptedFinding(by="ui", why="No holder field exists", at="now", summary=summary, item=item, kind=kind, **kw)


def blocking(summary: str, file: str | None = None) -> Finding:
    return Finding(severity="blocking", summary=summary, file=file)


def test_item_of_reads_the_label_of_a_spec_finding():
    assert finding_merge.item_of("[R3] Not met. No button.") == ("R3", "missing", "No button.")
    assert finding_merge.item_of(ACCEPTED)[:2] == (
        "Waiting message: no double space or colon, and it names the job that holds the sandbox", "partial")
    assert finding_merge.item_of("The guard is missing")[:2] == ("", "")


def test_the_second_text_of_764_counts_as_accepted():
    assert finding_merge.same_accepted(blocking(LATER), accepted())


def test_a_new_problem_on_the_same_item_still_blocks():
    head = ACCEPTED.split("Only partly met.")[0]
    assert not finding_merge.same_accepted(blocking(head + "Not met. Nothing was built."), accepted())  # other kind
    assert not finding_merge.same_accepted(
        blocking(head + "Only partly met. The message still shows a double space before the colon."), accepted())
    assert not finding_merge.same_accepted(blocking(head + "Only partly met. The name is not shown."), accepted())  # short
    assert not finding_merge.same_accepted(blocking(LATER, file="web/src/a.tsx"), accepted())  # other file
    assert not finding_merge.same_accepted(blocking(LATER.replace("Waiting message", "Other item")), accepted())


def test_a_finding_without_an_item_keeps_the_old_rule_and_old_records_load():
    old = AcceptedFinding.model_validate({"by": "ui", "why": "x", "at": "t", "summary": "The guard is missing here", "file": "a.py"})
    assert old.item == "" and old.kind == ""
    assert finding_merge.same_accepted(Finding(severity="blocking", summary="The guard is missing here", file="a.py"), old)
    assert not finding_merge.same_accepted(Finding(severity="blocking", summary="Something else entirely", file="a.py"), old)


def test_the_accepted_points_reach_the_reviewer_and_checker_briefs():
    lines = finding_merge.accepted_lines([accepted()])
    assert "No holder field exists" in lines and "accepted by ui" in lines
    ctx = BriefContext.__new__(BriefContext)
    object.__setattr__(ctx, "accepted", lines)
    text = _accepted_section(ctx)
    assert "Do not raise these again, unless the code has changed there." in text and "No holder field exists" in text
    object.__setattr__(ctx, "accepted", "")
    assert _accepted_section(ctx) == ""

    class Run:
        seq, ticket = 1, "9"

    brief = build_findings_check_brief(None, Run(), "T", [(1, blocking(LATER))], accepted=lines)  # type: ignore[arg-type]
    assert "this is the accepted one" in brief.prompt and "No holder field exists" in brief.prompt
    assert "this is the accepted one" not in build_findings_check_brief(None, Run(), "T", [(1, blocking(LATER))]).prompt  # type: ignore[arg-type]


def _phone(role: str, agent: str, result):
    class Step:
        pass

    ctx = BriefContext.__new__(BriefContext)
    step = Step()
    step.agent = agent  # type: ignore[attr-defined]
    for k, v in (("role", role), ("step", step), ("phone_audit", result)):
        object.__setattr__(ctx, k, v)
    return _phone_result_section(ctx)


def test_the_spec_review_brief_has_the_phone_audit_result_or_says_there_is_none():
    from mifal.runtime import spec_review

    agent = spec_review.SPEC_AGENT
    text = _phone(agent=agent, role="reviewer", result=("abcdef1234", "success", "https://ci/run/1"))
    assert "abcdef1" in text and "success" in text and "https://ci/run/1" in text and "not a finding" in text
    assert "no result yet" in _phone(agent=agent, role="reviewer", result=None)
    assert _phone(agent="code-review", role="reviewer", result=None) == ""


HANDOFF = Handoff(deviations=["Waiting message names the job: the holder is not named, DeployJob has no holder field"])
BODY = "- [ ] Waiting message names the job\n- [ ] Footer shows the version\n"


def run_gate(accepted_list, handoff=HANDOFF):
    return detect(
        title="Add", labels=[], plan_md="", coder_output="", handoff=handoff, pr_body="", files=["a.py"],
        issue_body=BODY, accepted=accepted_list,
    )


def test_an_accepted_deviation_is_not_asked_about_again_but_another_one_is():
    acc = accepted("Waiting message names the job: Only partly met. The holder is not named")
    assert len(run_gate([])) == 1
    assert run_gate([acc]) == []
    other = Handoff(deviations=[*HANDOFF.deviations, "Footer shows the version: not done"])
    got = run_gate([acc], other)
    assert len(got) == 1 and "Footer" in got[0]


def test_the_pr_text_lists_the_accepted_points_with_the_reason():
    class Rec:
        accepted_findings = [accepted()]

    text = "\n".join(pr_accepted(Rec()))  # type: ignore[arg-type]
    assert "## Accepted by the owner" in text and "No holder field exists" in text and "holds the sandbox" in text

    class Empty:
        accepted_findings: list = []

    assert pr_accepted(Empty()) == []  # type: ignore[arg-type]
