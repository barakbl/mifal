"""Issue #710: the pure rules of the "not done" gate (`mifal.runtime.not_done`)."""

from __future__ import annotations

from mifal.runtime.not_done import detect, is_test_or_doc, not_done_choice, set_issue_link, strip_plan
from mifal.schemas.stubs import Handoff


def run(**kw):
    base = dict(title="Fix the scraper", labels=[], plan_md="", coder_output="", handoff=None, pr_body="",
                files=["src/app.py"])
    return detect(**{**base, **kw})


def test_a_clean_run_has_no_reasons_and_an_empty_handoff_does_not_park():
    assert run() == []
    assert run(handoff=Handoff()) == []


def test_handoff_deviations_and_doubts_park():
    why = run(handoff=Handoff(deviations=["Skipped the live probe"]))
    assert len(why) == 1 and "Skipped the live probe" in why[0]
    assert "doubt" in run(handoff=Handoff(unsure=["is the site up?"]))[0]


def test_a_criterion_that_does_not_apply_or_is_not_met_parks():
    for text in ("Criterion 2 doesn't apply.", "Acceptance criteria 3 and 4 are not applicable here.",
                 "The criterion about speed does not apply", "criterion 1 was not met", "Criterion 2: n/a",
                 "criterion 2 doesn’t apply"):
        assert "criterion" in run(coder_output=f"Done.\n{text}\nBye")[0].lower(), text
    assert "not met" in run(pr_body="Closes #1\n\n- the criterion is not met")[0]
    assert run(coder_output="All criteria are met. Nothing else applies.") == []


def test_the_plan_section_of_the_pr_body_is_not_read_for_criteria():
    body = "Closes #1\n\n## Plan\n\nIf criterion 2 does not apply, say so.\n\n## Checks\n\nok\n"
    assert strip_plan(body).count("criterion") == 0
    assert run(pr_body=body) == []


def test_a_fix_ticket_that_touches_only_tests_or_docs_parks_a_feature_ticket_does_not():
    assert "only touches tests" in run(files=["tests/test_a.py", "docs/x.md"])[0]
    assert run(title="Add tests for the scraper", files=["tests/test_a.py"]) == []
    assert run(labels=["bug"], title="The scraper", files=["tests/test_a.py"]) != []
    assert run(files=["tests/test_a.py", "src/a.py"]) == []
    assert run(files=None) == []  # the diff is unknown: the rule is skipped


def test_a_nothing_to_fix_branch_the_coder_took_parks():
    plan = "(A) fix it, or (B) there is nothing to fix"
    assert "nothing to fix" in run(title="Update the page", plan_md=plan, coder_output="There is nothing to fix.")[0]
    assert run(title="Update the page", plan_md=plan, coder_output="Fixed it.") == []  # not taken
    assert run(title="Update the page", plan_md=plan, files=["tests/t.py"]) != []  # taken: only tests changed


def test_what_counts_as_a_test_or_a_doc():
    for p in ("tests/a.py", "server/tests/a.py", "test_a.py", "a_test.go", "web/src/a.test.tsx", "web/e2e/a.ts",
              "docs/a.md", "README.md", "server/__tests__/a.js", "conftest.py"):
        assert is_test_or_doc(p), p
    for p in ("src/app.py", "MIFAL_FAKE.md", "latest.py", "web/src/contest.ts"):
        assert not is_test_or_doc(p), p


def test_the_issue_link_line_switches_between_closes_and_refs():
    assert set_issue_link("Closes #7\n\nbody", 7, False) == "Refs #7\n\nbody"
    assert set_issue_link("Refs #7\n\nbody", 7, True) == "Closes #7\n\nbody"
    assert set_issue_link("no link", 7, False) == "Refs #7\n\nno link"
    assert set_issue_link("Closes #70\n", 7, False).startswith("Refs #7\n\nCloses #70")


def test_not_done_choice_takes_only_an_exact_token():
    for c in ("merge", "coder", "planner", "wontfix", "backlog"):
        assert not_done_choice(c) == c
    assert not_done_choice(" Merge. ") == "merge"
    # free text never picks a choice, whatever words it holds
    assert not_done_choice("I will close the loop later, merge it") == "coder"
    assert not_done_choice("Please don't merge this, close later") == "coder"
    assert not_done_choice("closing remarks: looks good, ship it") == "coder"
    assert not_done_choice("", "wontfix") == "coder"  # the note only explains
