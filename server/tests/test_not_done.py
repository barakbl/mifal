"""Issue #710: the pure rules of the "not done" gate (`mifal.runtime.not_done`)."""

from __future__ import annotations

from mifal.runtime.not_done import detect, is_test_or_doc, not_done_choice, nothing_fixed, set_issue_link, strip_plan
from mifal.runtime.where_to_look import parse_handoff
from mifal.schemas.stubs import Handoff


def run(**kw):
    base = dict(title="Fix the scraper", labels=[], plan_md="", coder_output="", handoff=None, pr_body="",
                files=["src/app.py"])
    return detect(**{**base, **kw})


def test_a_clean_run_has_no_reasons_and_an_empty_handoff_does_not_park():
    assert run() == []
    assert run(handoff=Handoff()) == []


BODY = "Do these:\n\n- [2429] the card\n- [2430] the form\n\n- [ ] Resize the composers on mobile\n- [x] Short\n"


def test_doubts_never_park_and_a_plain_deviation_does_not():
    assert run(handoff=Handoff(unsure=["is the site up?"]), issue_body=BODY) == []
    assert run(handoff=Handoff(deviations=["Skipped the live probe"]), issue_body=BODY) == []
    assert run(handoff=Handoff(deviations=["Skipped the live probe"])) == []


def test_a_deviation_that_affects_a_criterion_parks():
    h = Handoff(deviations=["Skipped the live probe"], deviation_affects={"Skipped the live probe": "2"})
    why = run(handoff=h)
    assert len(why) == 1 and "Skipped the live probe" in why[0] and "criterion 2" in why[0]
    assert not nothing_fixed(why)


def test_a_deviation_naming_a_ticket_item_parks_by_id_or_exact_line_only():
    assert len(run(handoff=Handoff(deviations=["Did not do [2429]: no API"]), issue_body=BODY)) == 1
    assert len(run(handoff=Handoff(deviations=["Left out: Resize the composers on mobile"]), issue_body=BODY)) == 1
    assert run(handoff=Handoff(deviations=["Did not do [9999]"]), issue_body=BODY) == []  # not in the ticket's list
    assert run(handoff=Handoff(deviations=["Did not do 2429"]), issue_body=BODY) == []  # no brackets
    assert run(handoff=Handoff(deviations=["Left out: resize composers on mobile"]), issue_body=BODY) == []  # not exact
    assert run(handoff=Handoff(deviations=["Short"]), issue_body=BODY) == []  # a line under 8 characters is not matched


def test_nothing_fixed_is_only_for_signals_3_and_4():
    assert nothing_fixed(run(files=["tests/test_a.py"]))
    plan = "(A) fix it, or (B) there is nothing to fix"
    assert nothing_fixed(run(title="Update the page", plan_md=plan, coder_output="There is nothing to fix."))
    assert not nothing_fixed(run(coder_output="Criterion 2 doesn't apply."))
    assert not nothing_fixed([])


def _block(payload: str) -> str:
    return f"Done.\n\n```mifal-handoff\n{payload}\n```\n"


def test_the_handoff_takes_plain_and_object_deviations():
    h = parse_handoff(_block('{"deviations": ["plain", {"text": "obj", "affects_criterion": null}, '
                             '{"text": "crit", "affects_criterion": 3}, {"text": "named", "affects_criterion": "Resize it"}]}'))
    assert h is not None and h.deviations == ["plain", "obj", "crit", "named"]
    assert h.deviation_affects == {"crit": "3", "named": "Resize it"}
    assert parse_handoff(_block('{"deviations": [{"affects_criterion": 1}]}')) is None  # no text
    assert parse_handoff(_block('{"deviations": [5]}')) is None


# the four parks of #740, replayed (handoffs shortened from the runs)
def test_replay_734_and_722_pass_730_parks_on_its_skipped_items_only():
    r734 = Handoff(deviations=["spec uses process.cwd() instead of __dirname"],
                   unsure=["couldn't view the screenshots", "screenshots not committed"])
    r722a = Handoff(deviations=["removed a native title because the no-info-title test forbids it"],
                    unsure=["CI excerpt empty", "full server suite not run"])
    r722b = Handoff(deviations=["removed a native title because the no-info-title test forbids it"],
                    unsure=["full suite not run locally; CI passed"])
    for h in (r734, r722a, r722b):
        assert run(handoff=h, title="Polish the page") == []
    skipped = ["composers not resized", "UnreachedBox key unchanged"]
    r730 = Handoff(
        deviations=[*skipped, "uses a flex gap instead of margin", "kept the old test id"],
        unsure=["real iOS not tested", "screenshots not captured", "mobile layout unchecked"],
        deviation_affects={s: "2" for s in skipped},
    )
    why = run(handoff=r730, title="Polish the page")
    assert len(why) == 2 and all(any(s in w for w in why) for s in skipped)
    assert not nothing_fixed(why)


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


def test_a_flaky_test_fix_may_touch_only_tests_but_an_empty_diff_is_nothing_done():
    from mifal import flaky

    marked = flaky.marker_of("tests/a.py::t")
    title = flaky.FIX_TITLE.format("tests/a.py::t")
    assert run(title=title, issue_body=marked, files=["tests/test_a.py"]) == []
    assert run(title=title, issue_body="no marker", files=["tests/test_a.py"]) == []  # old title only
    assert run(title="Update the page", issue_body=marked, files=["tests/test_a.py"]) == []
    plan = "Not reproducible locally."
    assert run(title=title, issue_body=marked, plan_md=plan, files=["tests/test_a.py"]) == []
    assert nothing_fixed(run(title=title, issue_body=marked, files=[]))
    assert "only touches tests" in run(title="Fix the X bug", issue_body="x", files=["tests/test_a.py"])[0]


def test_is_fix_ticket():
    from mifal import flaky

    assert flaky.is_fix_ticket("x", flaky.marker_of("a::b"))
    assert flaky.is_fix_ticket(flaky.FIX_TITLE.format("a::b"), "")
    assert not flaky.is_fix_ticket("Fix the X bug", "body")
    assert not flaky.is_fix_ticket("Fix flaky test ``", "")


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


def test_a_sentence_about_a_criterion_in_general_does_not_park():
    for text in ("Its Coder says a criterion doesn't apply, which makes the not-done gate hold the run.",
                 "Any criterion is n/a for the fake agent.", "The criteria are not met by the fixture."):
        assert run(coder_output=f"Done.\n{text}\nBye") == [], text


def test_a_sentence_naming_a_ticket_item_by_id_or_exact_line_parks():
    body = "## Acceptance criteria\n\n- [R12] the card shows the cost\n- [3] ok\n- [ ] The card shows the cost of the round\n"
    for text in ("A criterion [R12] does not apply.", "Any criterion [3] is not met.",
                 "A criterion, The card shows the cost of the round, is not met."):
        assert run(coder_output=text, issue_body=body) != [], text
    for text in ("A criterion [R99] does not apply.", "Any criterion [4] is not met."):
        assert run(coder_output=text, issue_body=body) == [], text
