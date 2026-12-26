"""The Planner blocks of #1461 from draft to verdict with fake agents: brain notes with or without, instructions old or new, the
turn limit, and the new measures (cost, minutes, turns, one number divided by another). No paid model runs: `Scripted` answers."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest
from lab_helpers import REPO, approved, body, git, prompt_text, prompt_with_notes
from test_lab_trial import (  # noqa: F401  (the fixtures of the Trial's tests apply to these too)
    NOON, Scripted, _differences, _fresh_bench, _normal, _text_side, jobs, lab_on, make, result, run, state, still, trial, until,
)

from mifal import lab, lab_blocks, lab_brain, lab_budget, lab_instructions, lab_trial
from mifal.models import OPUS, SONNET
from mifal.runtime.ports import AgentRequest, AgentResult

AGENT_FILE = "agent-planner.md"


def _alternating(with_notes_every: int):
    """A saved prompt with brain notes for every n-th ticket and none for the others."""
    count = {"n": 0}

    def prompt(start: str) -> str:
        count["n"] += 1
        return prompt_with_notes(start) if count["n"] % with_notes_every == 0 else prompt_text(start, brain=False)

    return prompt


def _stop_reason(h, i: int) -> str:
    return lab.get_row(h.engine, i).stop_reason


# -- brain notes -------------------------------------------------------------------------------------------------------------


def test_brain_notes_go_from_draft_to_verdict_and_the_two_prompts_differ_in_the_section_only(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14, prompt=prompt_with_notes)
        i = trial(h, change={"field": "planner_brain_notes", "a": True, "b": False})
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        by_ticket: dict[str, list[AgentRequest]] = {}
        for r in agent.requests:
            by_ticket.setdefault(r.ticket, []).append(r)
        assert len(by_ticket) == 10
        for pair in by_ticket.values():
            with_notes = next(r for r in pair if lab_brain.START in r.prompt)
            without = next(r for r in pair if lab_brain.START not in r.prompt)
            assert _differences(with_notes, without) == {"prompt"}
            assert "A note that must stay." in with_notes.prompt and "A note that must stay." not in without.prompt
            assert _normal(without)["prompt"] == lab_brain.cut(_normal(with_notes)["prompt"])[0]  # the same prompt, minus the section
            assert "## Your step" in without.prompt and "## Time limit" in without.prompt
        res = result(h, i)
        assert res["n"] == 10 and res["verdict"] and "file_match_check" not in res
        sides = lab_trial._sides_for_page(h.project, lab.get_row(h.engine, i))
        assert sides["a"]["brain_notes"] is True and sides["b"]["brain_notes"] is False
        await h.rt.stop()

    run(main())


def test_tickets_whose_prompt_had_no_notes_are_not_picked(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=30, prompt=_alternating(2))
        i = trial(h, change={"field": "planner_brain_notes", "a": True, "b": False})
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        picked = {e["ticket"] for e in lab.ticket_entries(lab.get_row(h.engine, i))}
        assert picked and all(lab_brain.cut(lab_trial.user_prompt(_saved(h, t)))[1] is None for t in picked)
        assert {int(r.ticket) for r in agent.requests} == picked  # only the tickets that were picked were planned
        assert sum(1 for r in agent.requests if lab_brain.START in r.prompt) == 10
        await h.rt.stop()

    run(main())


def _saved(h, ticket: int) -> str:
    from mifal.runtime.paths import PROMPT_MD, RuntimePaths

    return (RuntimePaths(h.project).step_dir(str(ticket), 1, "02-planner") / PROMPT_MD).read_text(encoding="utf-8")


def test_a_pool_without_enough_tickets_with_notes_says_how_many_had_none(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=30, prompt=_alternating(5))  # 6 of 30 have notes
        i = trial(h, change={"field": "planner_brain_notes", "a": True, "b": False})
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the Trial stops: too few tickets with notes")
        reason = _stop_reason(h, i)
        assert "only 6 old tickets are left" in reason and "24 had no brain notes in the saved prompt" in reason
        assert agent.requests == []
        await h.rt.stop()

    run(main())


def test_a_section_that_cannot_be_found_for_sure_is_not_used(tmp_path, monkeypatch):
    def unsure(start: str) -> str:
        return prompt_with_notes(start).replace("Before asking the person a question, check the decisions and conventions above, and do not ask about anything a note answers.", "")

    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14, prompt=unsure)
        i = trial(h, change={"field": "planner_brain_notes", "a": True, "b": False})
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the Trial stops: no ticket is sure")
        assert "had a brain section whose end could not be found for sure" in _stop_reason(h, i)
        await h.rt.stop()

    run(main())


def test_another_change_still_uses_tickets_without_notes(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14, prompt=_alternating(100))
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        await h.rt.stop()

    run(main())


# -- instructions ------------------------------------------------------------------------------------------------------------


def _agent_file(h, text: str) -> None:
    (h.project.agents_dir / AGENT_FILE).write_text(f"---\nname: Planner\nrole: planner\n---\n{text}\n", encoding="utf-8")


def _draft(h, **kw) -> int:
    """A draft written as the routes write it: the texts of the sides pinned into the change."""
    plan = {"tickets": 10, "looks": [10], "min_difference": None, "budget_usd": 100, "main_measure": "file_match", **kw}
    i = lab.create(h.engine, REPO, body(**plan), "owner", lab_instructions.pinned(h.project)).id
    lab.submit(h.engine, REPO, i, "owner")
    lab.approve(h.engine, REPO, i, "owner")
    return i


def test_instructions_old_and_new_go_from_draft_to_verdict_and_the_text_is_in_the_plan_hash(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        _agent_file(h, "Today's Planner instructions.")
        i = _draft(h, change={"field": "planner_instructions", "a": "today", "b": {"text": "A newer way to plan.", "name": "v2.md"}})
        row = lab.get_row(h.engine, i)
        change = lab.plan_of(row)["change"]
        assert change["a"]["text"] == "Today's Planner instructions." and change["b"]["text"] == "A newer way to plan."
        assert change["a"]["instructions"].startswith("today (") and change["b"]["instructions"].startswith("file v2.md (")
        before = row.plan_hash
        assert before == lab.plan_hash(row)
        _agent_file(h, "Edited after the draft was locked.")  # a later edit changes nothing
        assert lab.plan_hash(lab.get_row(h.engine, i)) == before
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        pair = agent.requests[:2]
        assert _differences(*pair) == {"system_prompt"}
        by_text = {("Today's Planner instructions." in r.system_prompt): r for r in pair}
        assert set(by_text) == {True, False} and "A newer way to plan." in by_text[False].system_prompt
        assert all("Edited after the draft" not in r.system_prompt and "## Runtime rules" in r.system_prompt for r in agent.requests)
        assert lab.plan_hash(lab.get_row(h.engine, i)) == before
        await h.rt.stop()

    run(main())


def test_instructions_at_a_commit(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        _agent_file(h, "The instructions of an older commit.")
        git(h.root, "add", "-f", ".mifal/agents/" + AGENT_FILE)
        git(h.root, "commit", "-q", "-m", "older planner")
        sha = git(h.root, "rev-parse", "HEAD")
        _agent_file(h, "Today's Planner instructions.")
        i = _draft(h, change={"field": "planner_instructions", "a": f"commit:{sha[:10]}", "b": "today"})
        change = lab.plan_of(lab.get_row(h.engine, i))["change"]
        assert change["a"]["source"] == "commit" and change["a"]["ref"] == sha[:10] and change["a"]["text"] == "The instructions of an older commit."
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        assert {("older commit" in r.system_prompt) for r in agent.requests} == {True, False}
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize(
    ("a", "b", "message"),
    [
        ("today", "today", "the two sides of the change are equal"),
        ("today", {"text": "Today's Planner instructions.", "name": "copy.md"}, "same instructions text"),
        ("today", {"text": "   ", "name": "x.md"}, "are empty"),
        ("today", "commit:nothex", "names a commit that is not one"),
        ("today", "commit:" + "a" * 40, "has no agent-planner.md"),
        ("today", {"file": "/etc/passwd"}, "does not read a file path"),
        ("today", {"text": "x" * 40_000, "name": "big.md"}, "longer than 32 KB"),
        ("today", "yesterday", "must be today, commit:<sha>"),
    ],
)
def test_a_bad_instructions_side_is_refused_in_one_line(tmp_path, a, b, message):
    from engine_stubs import Harness

    h = Harness(tmp_path, loops=(), defaults={})
    _agent_file(h, "Today's Planner instructions.")
    with pytest.raises(lab.LabError) as err:
        i = lab.create(h.engine, REPO, body(change={"field": "planner_instructions", "a": a, "b": b}), "owner", lab_instructions.pinned(h.project)).id
        lab_trial.PlannerTrial().check(lab.get_row(h.engine, i))
    assert err.value.status == 422 and message in err.value.message and err.value.message.startswith("error: ") and " next: " in err.value.message


def test_replicating_copies_the_stored_texts_and_does_not_read_the_agent_file_again(tmp_path):
    from engine_stubs import Harness

    h = Harness(tmp_path, loops=(), defaults={})
    _agent_file(h, "Today's Planner instructions.")
    i = lab.create(h.engine, REPO, body(change={"field": "planner_instructions", "a": "today", "b": {"text": "Other.", "name": "o.md"}}), "owner", lab_instructions.pinned(h.project)).id
    _agent_file(h, "Changed.")
    stored = lab.plan_of(lab.get_row(h.engine, i))["change"]
    assert stored["a"]["text"] == "Today's Planner instructions."
    # an edit of something else keeps the stored change; a pinned side given back as `today` is read again, so the draft shows the new text
    lab.edit(h.engine, REPO, i, {"question": "Does the new text help?"}, "owner", lab_instructions.pinned(h.project))
    assert lab.plan_of(lab.get_row(h.engine, i))["change"] == stored


# -- the turn limit ----------------------------------------------------------------------------------------------------------


class Turns(Scripted):
    """A side with fewer turns than `need` runs out of them, as the real agent does: status limit, no structured plan."""

    need = 30
    keep_plan = False

    async def run(self, req: AgentRequest, on_trace: Any) -> AgentResult:
        ok = await super().run(req, on_trace)
        if req.max_turns >= self.need:
            return dataclasses.replace(ok, num_turns=self.need)
        structured = ok.structured if self.keep_plan else None
        return dataclasses.replace(ok, status="limit", limit="agent_turns", structured=structured, error="Simulated limit: agent_turns", num_turns=req.max_turns)


def _turn_limit_world(tmp_path, monkeypatch, **flags):
    h, world, _agent = make(tmp_path, monkeypatch, tickets=14)
    agent = Turns(world)
    for k, v in flags.items():
        setattr(agent, k, v)
    h.ports.agents = agent  # type: ignore[assignment]
    return h, world, agent


def test_a_side_that_runs_out_of_turns_is_a_result_in_a_turn_limit_trial(tmp_path, monkeypatch):
    async def main():
        h, world, agent = _turn_limit_world(tmp_path, monkeypatch)
        i = trial(h, change={"field": "planner_turns", "a": 5, "b": 40}, main_measure="file_match")
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        assert _differences(*agent.requests[:2]) == {"max_turns"}
        assert {r.max_turns for r in agent.requests} == {5, 40}
        assert all(status == "done" for status, _ in jobs(h, i).values()) and len(jobs(h, i)) == 20  # no retry, no technical error
        res = result(h, i)
        assert res["n"] == 10 and res["left_out"] == []
        assert res["verdict"] == "clear" and res["sides"]["a"]["mean_file_match"] == 0.0 and res["sides"]["b"]["mean_file_match"] == 1.0
        limited = [json.loads(j.result_json) for j in lab_budget.jobs_of(h.engine, i) if json.loads(j.result_json).get("hit_turn_limit")]
        assert len(limited) == 10 and all(r["turns"] == 5 and r["cost_usd"] == 0.5 and r["files"] == [] for r in limited)
        await h.rt.stop()

    run(main())


def test_a_plan_that_came_before_the_limit_is_used(tmp_path, monkeypatch):
    async def main():
        h, world, agent = _turn_limit_world(tmp_path, monkeypatch, keep_plan=True)
        i = trial(h, change={"field": "planner_turns", "a": 5, "b": 40})
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        res = result(h, i)
        assert res["sides"]["a"]["mean_file_match"] == 1.0 and res["counts"]["equal"] == 10
        await h.rt.stop()

    run(main())


def test_the_same_limit_under_another_change_stays_a_technical_error(tmp_path, monkeypatch):
    async def main():
        h, world, agent = _turn_limit_world(tmp_path, monkeypatch)
        agent.need = 10**6  # every side runs out of turns
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the Trial stops after technical errors")
        assert "failed" in {s for s, _ in jobs(h, i).values()} and not any("hit_turn_limit" in (j.result_json or "") for j in lab_budget.jobs_of(h.engine, i))
        assert "technical error" in _stop_reason(h, i)
        await h.rt.stop()

    run(main())


# -- the new measures --------------------------------------------------------------------------------------------------------


class Priced(Scripted):
    """The opus side costs less, takes fewer turns and minutes, and names no files, so it is cheap and bad."""

    cheap = OPUS
    price = 0.1

    async def run(self, req: AgentRequest, on_trace: Any) -> AgentResult:
        ok = await super().run(req, on_trace)
        if req.model == self.cheap:
            return dataclasses.replace(ok, cost_usd=self.price, num_turns=3, duration_ms=30_000)
        return ok


def _priced_world(tmp_path, monkeypatch, *, cheap_names_files: bool, tickets: int = 14):
    h, world, _ = make(tmp_path, monkeypatch, tickets=tickets)
    agent = Priced(world)
    if not cheap_names_files:
        agent.files[OPUS] = []
    h.ports.agents = agent  # type: ignore[assignment]
    return h, world, agent


@pytest.mark.parametrize(("measure", "unit"), [("cost_usd", "USD"), ("minutes", "minutes"), ("turns", "turns")])
def test_cost_minutes_and_turns_are_main_measures_where_lower_is_better_and_show_the_file_match(tmp_path, monkeypatch, measure, unit):
    async def main():
        h, world, agent = _priced_world(tmp_path, monkeypatch, cheap_names_files=False)
        i = trial(h, main_measure=measure, side_measures=[])
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        res = result(h, i)
        assert res["verdict"] == "clear" and res["mean_difference"] < 0
        assert lab_trial.measure_ref(lab.get_row(h.engine, i)) == {"id": measure, "name": lab_blocks.measure(measure).name, "unit": unit, "direction": "lower"}
        check = res["file_match_check"]  # a cheap bad plan must not look like a win
        assert check == {"a": 1.0, "b": 0.0, "cheaper": "b", "text": "The cheaper side (B) was worse at naming the right files."}
        assert res["limit_note"] == lab_blocks.measure(measure).limit_note and "no win" in res["limit_note"]
        await h.rt.stop()

    run(main())


def test_the_file_match_note_has_no_sentence_when_the_cheaper_side_was_not_worse(tmp_path, monkeypatch):
    async def main():
        h, world, agent = _priced_world(tmp_path, monkeypatch, cheap_names_files=True)
        i = trial(h, main_measure="cost_usd", side_measures=[])
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        assert result(h, i)["file_match_check"] == {"a": 1.0, "b": 1.0, "cheaper": "b", "text": None}
        await h.rt.stop()

    run(main())


def test_cost_per_right_file_leaves_out_a_ticket_with_no_right_file_and_says_why(tmp_path, monkeypatch):
    async def main():
        h, world, agent = _priced_world(tmp_path, monkeypatch, cheap_names_files=True)
        none_for = {1, 4, 7}  # positions in the pick (the order the Trial first asks) where side B (opus) names no file at all
        agent.files[OPUS] = lambda t: [] if agent.ordinals[t] in none_for else world.merged[t]
        i = trial(h, main_measure="cost_usd/hits", side_measures=[])
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        row = lab.get_row(h.engine, i)
        res = result(h, i)
        entries = {e["ticket"] for e in lab.ticket_entries(row)}
        zero = sorted(agent.ticket_at(k) for k in none_for)
        assert set(zero) <= entries and len(entries) == 10 and res["n"] == 7
        left = {x["ticket"]: x["reason"] for x in res["left_out"]}
        assert sorted(left) == zero and all(r == "cost per right file has no value: side B has 0 right files" for r in left.values())
        assert "next look" not in res["reason"] and res["verdict"] != "" and "of 10 tickets" in res["reason"]
        assert lab_trial.measure_ref(row)["unit"] == "USD per right file"
        extra = lab_trial.ended_facts(h.engine, row, lab_budget.jobs_of(h.engine, i))
        assert {r["ticket"] for r in extra["ticket_rows"] if r["left_out"]} == set(zero)
        assert all(r["a"] is not None for r in extra["ticket_rows"] if not r["left_out"])
        assert res["file_match_check"] is not None  # cost is in the ratio
        assert sum(1 for j in lab_budget.jobs_of(h.engine, i)) == 2 * len(entries)  # no reserve ticket took the place of one
        await h.rt.stop()

    run(main())


def test_a_ratio_needs_numbers_of_opposite_directions_that_the_trial_stores():
    ratio = lab_blocks.measure("cost_usd/hits")
    assert (ratio.name, ratio.unit, ratio.direction, ratio.spread) == ("Cost per right file", "USD per right file", "lower", None)
    assert ratio.value({"cost_usd": 1.0, "hit": ["a", "b"]}) == 0.5
    with pytest.raises(ValueError):
        ratio.value({"cost_usd": 1.0, "hit": []})
    assert lab_blocks.measure("hits/cost_usd").direction == "higher"
    for bad in ("cost_usd/minutes", "hits/file_match", "cost_usd/cost_usd", "cost_usd/nothing", "cost_usd/hits/turns", "/hits", 3, None):
        assert lab_blocks.measure(bad) is None, bad


def test_a_ratio_of_numbers_the_trial_does_not_store_is_refused_with_the_form_that_works(tmp_path):
    from engine_stubs import Harness

    h = Harness(tmp_path, loops=(), defaults={})
    i = lab.create(h.engine, REPO, body(main_measure="cost_usd/minutes", side_measures=[]), "owner").id
    with pytest.raises(lab.LabError) as err:
        lab_trial.PlannerTrial().check(lab.get_row(h.engine, i))
    assert err.value.status == 422 and "one number divided by another" in err.value.message and "cost_usd/hits" in err.value.message


def test_the_final_test_on_fewer_pairs_never_says_the_next_look_is_at_n():
    from mifal import lab_verdict

    pairs = [(t, 1.0, 0.5 + (t % 3) * 0.1) for t in range(1, 8)]
    kw = {"tickets": 10, "looks": [10], "lower_is_better": True}
    assert "next look" in lab_verdict.judge(pairs, **kw).reason  # without `short`, 7 of 10 is between looks
    short = lab_verdict.judge(pairs, short=True, **kw)
    assert "next look" not in short.reason and short.p is not None and short.stop is True
    assert lab_verdict.judge(pairs, short=True, **kw).verdict == "clear"


# -- the two sides differ in the change only ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "block", [c for c in lab_blocks.changes("planner") if c.id in ("planner_brain_notes", "planner_instructions", "planner_turns")], ids=lambda c: c.id,
)
def test_the_catalog_says_what_each_new_change_touches(block):
    expected = {"planner_brain_notes": ("prompt",), "planner_instructions": ("system_prompt",), "planner_turns": ("max_turns",)}
    assert block.touches == expected[block.id]


def test_instruction_sides_hide_their_text_from_the_page_and_the_cli(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        _agent_file(h, "Today's Planner instructions.")
        i = _draft(h, change={"field": "planner_instructions", "a": "today", "b": _text_side("v2", "A newer way to plan.")})
        sides = lab_trial._sides_for_page(h.project, lab.get_row(h.engine, i))
        assert set(sides["a"]) >= {"model", "effort", "instructions"} and not {"text", "source", "ref"} & set(sides["a"])
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        row = lab.get_row(h.engine, i)
        assert not {"text", "source", "ref"} & set(lab_trial._sides_for_page(h.project, row)["b"])
        res = result(h, i)
        assert not {"text", "source", "ref"} & set(res["sides"]["a"])
        await h.rt.stop()

    run(main())


def test_a_ratio_with_no_value_on_any_ticket_still_shows_the_file_match(tmp_path, monkeypatch):
    async def main():
        h, world, agent = _priced_world(tmp_path, monkeypatch, cheap_names_files=True)
        agent.files[OPUS] = lambda t: []  # side B names no file on any ticket
        i = trial(h, main_measure="cost_usd/hits", side_measures=[])
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        res = result(h, i)
        assert res["n"] == 0 and res["file_match_check"] is not None
        await h.rt.stop()

    run(main())


def test_short_judges_at_the_last_look_even_when_the_pairs_equal_an_earlier_look():
    from mifal import lab_verdict

    pairs = [(t, 1.0, 0.5 + (t % 3) * 0.1) for t in range(1, 11)]
    res = lab_verdict.judge(pairs, tickets=20, looks=[10, 20], lower_is_better=True, short=True)
    assert res.stop is True and "not decided yet" not in res.reason
