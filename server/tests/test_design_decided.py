"""#1155: a decided design-review finding leads with the decision, goes only to the tickets that own its screen, reaches
the split agent as its own list, and Finish refuses a criterion that restates it."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_design_finish import Calls, own_requirements, ready  # noqa: F401  (autouse fixture)
from test_design_review import dismiss, fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_changes as dc
from mifal import design_finish as df
from mifal.design_brief import LEFT_OUT_REASON, decided_line, old_decided_line, parse_decided
from mifal.schemas import DecisionRequest, FinishRequest, FinishTicket

SPARK = SimpleNamespace(
    text="On phone the search results open on the Spark tab, which is empty, instead of the first group that has results",
    fix="Open the first non-empty group tab", screen="Ideas page",
)
FILTERS = SimpleNamespace(
    text="On phone the Filters button uses the same magnifier icon as the search field",
    fix="Give Filters its own icon, distinct from the search magnifier", screen="Ideas page",
)
# the criterion the split agent wrote for #1143
CRITERION = (
    "On phone, search results show the first non-empty group tab, not an empty Spark tab; the Filters button has its "
    "own icon distinct from the search magnifier"
)
UNRELATED = "Search results list the idea title and its age on one line at 360 px"
SCREENS = [SimpleNamespace(name="Ideas page"), SimpleNamespace(name="Telegram")]


def finding(f, pin_id="p1") -> df.DecidedFinding:
    return df.DecidedFinding(line=decided_line(f.text, "x"), text=f.text, fix=f.fix, screen=f.screen, pin_id=pin_id)


def ticket(key, body):
    return FinishTicket(key=key, title=key, body=body)


def body(*criteria, screen="Ideas page"):
    return "## Goal\n\ng\n\n## Acceptance criteria\n\n" + "\n".join(f"- {c}" for c in criteria) + f"\n\n## Screens and states\n\n- {screen} · Empty: x\n"


# -- the decided line --------------------------------------------------------------------------------------------

def test_a_decided_line_leads_with_the_decision():
    assert decided_line("Spacing is uneven", LEFT_OUT_REASON) == "Decided: left as is (screen approved): Spacing is uneven"
    assert decided_line("Spacing is uneven", "on purpose") == "Decided: rejected (on purpose): Spacing is uneven"


@pytest.mark.parametrize("line", [
    "Decided: left as is (screen approved): Spacing is uneven",
    "Decided: Spacing is uneven — rejected: approved as is",
])
def test_both_forms_of_a_left_out_line_are_read(line):
    assert parse_decided(line) == ("Spacing is uneven", LEFT_OUT_REASON)


def test_both_forms_of_a_rejected_line_are_read_and_a_hand_written_one_has_no_reason():
    assert parse_decided("Decided: rejected (on purpose (really)): Spacing") == ("Spacing", "on purpose (really)")
    assert parse_decided(old_decided_line("Spacing — a b", "on purpose")) == ("Spacing — a b", "on purpose")
    assert parse_decided("Decided: never ship dark mode") == ("never ship dark mode", "")


def test_decided_lines_read_the_new_and_the_old_form():
    md = "## Decided\n- Decided: rejected (r): one\n- Decided: two — rejected: r\n- Decided: by hand\n"
    assert df.decided_lines(md) == ["rejected (r): one", "two — rejected: r", "by hand"]


def test_reopening_a_change_takes_out_its_line_in_the_new_and_in_the_old_form(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, dismiss_all=False)
        pins = rv.review_state(n, "a", "v1").findings
        dismiss(rv, n, pins[0].id, "on purpose")
        dismiss(rv, n, pins[1].id, "later")
        design = fin._ctx(n, "a", None, gate=False).design
        # a brief in progress keeps the old form for the second change
        old = (design / "brief.md").read_text().replace(
            decided_line(pins[1].text, "later"), old_decided_line(pins[1].text, "later"),
        )
        (design / "brief.md").write_text(old)
        assert old_decided_line(pins[1].text, "later") in old
        for pin in pins[:2]:
            rv.decide(n, "a", "v1", pin.id, DecisionRequest(action="reopen"))
        text = (design / "brief.md").read_text()
        assert "Decided:" not in text
        await h.rt.stop()

    run(main())


# -- who gets a decided finding ------------------------------------------------------------------------------------

def test_a_finding_goes_to_the_tickets_owning_its_screen_nothing_else_and_a_hand_line_to_all():
    a = df.DecidedFinding(line="on A", text="t", screen="Ideas page", pin_id="p1")
    nowhere = df.DecidedFinding(line="no screen", text="t", pin_id="p2")
    unowned = df.DecidedFinding(line="unowned", text="t", screen="Telegram", pin_id="p3")
    hand = df.DecidedFinding(line="by hand", text="t")
    owned = [("t1", ["Ideas page"]), ("t2", []), ("t3", ["Ideas page"])]
    got = df.decided_for_tickets([a, nowhere, unowned, hand], owned, SCREENS)
    assert got == {"t1": ["on A", "no screen", "unowned", "by hand"], "t2": ["by hand"], "t3": ["on A", "by hand"]}


def test_drafts_carry_each_finding_only_in_the_ticket_owning_its_screen(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, dismiss_all=False)
        pins = rv.review_state(n, "a", "v1").findings
        design = fin._ctx(n, "a", None, gate=False).design
        data = dc.read(design)
        by_id = {p["id"]: p for p in data["a"]}
        for pin, screen in zip(pins, ["Main screen", "Detail", "", "Elsewhere"]):
            by_id[pin.id]["screen"] = screen
            by_id[pin.id]["text"] = f"finding {pin.id} on {screen or 'nothing'}"
        dc.write(design, data)
        for pin in pins:
            dismiss(rv, n, pin.id, "fine as it is")
        studio.add_decision(n, "Decided: never ship dark mode", "## Decided")
        c = fin._ctx(n, "a", None, gate=False)
        structured = {"tickets": [
            {"title": "List", "goal": "g", "screens": [{"screen": "Main screen", "state": "Empty"}]},
            {"title": "Detail", "goal": "g", "screens": [{"screen": "Detail", "state": ""}]},
        ]}
        first, second = fin._drafts_from(c, structured)
        ids = [p.id for p in pins]
        assert f"finding {ids[0]} on Main screen" in first.body and f"finding {ids[0]}" not in second.body
        assert f"finding {ids[1]} on Detail" in second.body and f"finding {ids[1]}" not in first.body
        for i in range(2, len(ids)):  # no screen, or a screen no ticket owns: the first ticket
            assert f"finding {ids[i]}" in first.body and f"finding {ids[i]}" not in second.body
        assert "never ship dark mode" in first.body and "never ship dark mode" in second.body
        await h.rt.stop()

    run(main())


def test_the_split_prompt_lists_the_settled_findings_with_their_screens(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prompt = fin._split_prompt(fin._ctx(n, "a", None, gate=False))
        head = "## Settled in the design review: write no criterion that fixes or reverses these"
        assert head in prompt
        listed = prompt.split(head)[1].split("\n## ")[0]
        assert "spacing is uneven" in listed and "- [" in listed
        await h.rt.stop()

    run(main())


# -- the split check ---------------------------------------------------------------------------------------------

def test_the_criterion_written_for_1143_restates_the_spark_and_filters_findings_and_an_unrelated_one_does_not():
    findings = [finding(SPARK, "p1"), finding(FILTERS, "p2")]
    tickets = [ticket("t1", body(CRITERION, UNRELATED)), ticket("t2", body(CRITERION, screen="Telegram"))]
    found = df.check_restated(tickets, findings, SCREENS)
    assert {(r.ticket, r.criterion) for r in found} == {("t1", CRITERION)}
    assert {r.pin_id for r in found} == {"p1", "p2"}
    assert all(r.screen == "Ideas page" for r in found)
    assert df.RESTATE_THRESHOLD == 0.5 and df.restating(UNRELATED, f"{SPARK.text} {SPARK.fix}") < df.RESTATE_THRESHOLD


def test_carry_lines_and_hand_written_decisions_are_not_flagged():
    findings = [df.DecidedFinding(line="by hand", text=SPARK.text, fix=SPARK.fix)]
    tickets = [ticket("t1", body(CRITERION, f"Address: {CRITERION}"))]
    assert df.check_restated(tickets, findings, SCREENS) == []
    assert [r.criterion for r in df.check_restated(tickets, [finding(SPARK)], SCREENS)] == [CRITERION]


def test_a_finding_with_no_owner_is_checked_against_the_first_ticket():
    f = df.DecidedFinding(line="x", text=SPARK.text, fix=SPARK.fix, screen="", pin_id="p1")
    tickets = [ticket("t1", body(CRITERION, screen="Telegram")), ticket("t2", body(CRITERION, screen="Telegram"))]
    assert [r.ticket for r in df.check_restated(tickets, [f], SCREENS)] == ["t1"]


def test_finish_refuses_a_restating_criterion_until_it_is_dropped_or_the_finding_reopened(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, dismiss_all=False)
        pins = rv.review_state(n, "a", "v1").findings
        design = fin._ctx(n, "a", None, gate=False).design
        data = dc.read(design)
        for p in data["a"]:
            if p["id"] == pins[0].id:
                p.update(text=SPARK.text, fix=SPARK.fix, screen="Elsewhere")
        dc.write(design, data)
        for pin in pins:
            dismiss(rv, n, pin.id, "fine as it is")
        bad = FinishRequest(tickets=[ticket("t1", body(CRITERION, screen="Other"))])
        found = fin.check_restated_for(n, bad)
        assert [(r.ticket, r.criterion, r.pin_id) for r in found] == [("t1", CRITERION, pins[0].id)]
        calls = Calls(h.gh)
        with pytest.raises(df.RestatedCriteria, match="Drop the criterion"):
            await fin.finish(n, bad, create_tickets=calls, end_run=h.rt.finish_design)
        assert calls.calls == []  # nothing was made
        # reopening the finding takes it out of the brief: the criterion is no longer a restatement
        rv.decide(n, "a", "v1", pins[0].id, DecisionRequest(action="reopen"))
        assert fin.check_restated_for(n, bad) == []
        await h.rt.stop()

    run(main())


def test_a_dropped_criterion_lets_finish_through(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, dismiss_all=False)
        pins = rv.review_state(n, "a", "v1").findings
        design = fin._ctx(n, "a", None, gate=False).design
        data = dc.read(design)
        for p in data["a"]:
            if p["id"] == pins[0].id:
                p.update(text=SPARK.text, fix=SPARK.fix, screen="Elsewhere")
        dc.write(design, data)
        for pin in pins:
            dismiss(rv, n, pin.id, "fine as it is")
        ok = FinishRequest(tickets=[ticket("t1", body(UNRELATED, screen="Other"))])
        res = await fin.finish(n, ok, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.closed
        await h.rt.stop()

    run(main())
