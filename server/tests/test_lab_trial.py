"""The Trial of the Planner (#1388): the runner `PlannerTrial` with a scripted agent. No paid model runs: `Scripted` answers every
request. Small repos and run records are built under `tmp_path`; the loop `mifal-lab` drives the jobs as it does for real."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness, wait_for
from lab_helpers import REPO, approved, commit, git, prompt_text, prompt_with_notes, write_run
from sqlmodel import Session, select
from timing import StillClock

from mifal import features, lab, lab_bench, lab_blocks, lab_budget, lab_copy, lab_trial, lab_verdict
from mifal.db import IssueRow, LabSpendRow, RunRow
from mifal.home import Home, home_dir
from mifal.lab_runner import LabStop
from mifal.models import OPUS, SONNET
from mifal.runtime import lab_loop
from mifal.runtime.ports import AgentRequest, AgentResult
from mifal.runtime.usage_limit import UsageLimit
from mifal.schemas import LabStoppedSides, LabTicketPlans, LabTicketRow

NOON = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
PLAN = "# Plan\n\n" + "Change the files named below, then test them. " * 12


@pytest.fixture(autouse=True)
def still(monkeypatch) -> StillClock:
    clock = StillClock()
    monkeypatch.setattr(lab_loop, "asyncio", clock.asyncio())
    clock.go()
    return clock


@pytest.fixture(autouse=True)
def lab_on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


@pytest.fixture(autouse=True)
def _fresh_bench():
    lab_bench.clear_cache()
    yield
    lab_bench.clear_cache()


def run(coro):
    asyncio.run(coro)


class World:
    """The repo of a Harness with old tickets: each is a start commit, one merged PR and a run record with a Planner step."""

    def __init__(self, h: Harness, prompt: Any = None) -> None:
        self.h = h
        self.merged: dict[int, list[str]] = {}
        self.prompt = prompt or prompt_text  # the saved Planner prompt of a ticket, from its start commit

    def ticket(self, n: int, files: dict[str, str | None] | None = None, plan_files: list[str] | None = None) -> None:
        files = files or {f"server/t{n}.py": "x\n"}
        start = git(self.h.root, "rev-parse", "HEAD")
        commit(self.h.root, files, f"Do it (#{1000 + n})")
        runtime = f"{self.h.root}/.mifal/runtime/{n}"
        saved = (  # what the executor saved: the old system prompt, the separator, then the brief with the old paths and limit
            "The old Planner body.\n\n## Runtime rules\n\n- an old rule\n\n---\n\n" + self.prompt(start)
            + f"\n## Where\n\nWork in {runtime}/worktree and write the plan to {runtime}/runs/1/steps/02-planner/plan.md.\n\n"
            + "## Time limit\n\nThis step has 5 minutes.\n"
        )
        write_run(self.h.project, n, 1, base_sha=start, pr=1000 + n, plan_files=plan_files or [f"server/t{n}.py"], prompt=saved)
        self.merged[n] = list(files)

    def tickets(self, count: int, first: int = 1) -> None:
        for n in range(first, first + count):
            self.ticket(n)
        self.publish()

    def publish(self) -> None:
        git(self.h.root, "update-ref", "refs/remotes/origin/main", "HEAD")  # the bench reads origin/main
        lab_bench.clear_cache()


class Scripted:
    """The agent of the Lab's tests. By default a side names the merged files of its ticket. The tickets are numbered in the order
    their first request comes (`ordinal`, from 0) and a ticket's requests from 1 (`n`), so a test can say what the n-th request
    of the k-th ticket does before the Trial starts: `script[(k, n)]` is `crash`, `silent_crash`, `timeout`, `usage` or
    `nothing`; anything else answers. `hold_at` makes one request wait until `release` is set."""

    supports_images = False

    def __init__(self, world: World) -> None:
        self.world = world
        self.requests: list[AgentRequest] = []
        self.files: dict[str, Any] = {}
        self.script: dict[tuple[int, int], str] = {}
        self.cost = 0.5
        self.hold_at: tuple[int, int] | None = None
        self.reached = asyncio.Event()
        self.release = asyncio.Event()
        self.limit_until: datetime | None = None
        self.questions = 0
        self.ordinals: dict[int, int] = {}
        self.counts: dict[int, int] = {}

    def ticket_at(self, ordinal: int) -> int:
        return next(t for t, k in self.ordinals.items() if k == ordinal)

    def calls(self, ticket: int, model: str | None = None) -> int:
        return sum(1 for r in self.requests if r.ticket == str(ticket) and (model is None or r.model == model))

    def sequence(self) -> list[tuple[int, str]]:
        return [(int(r.ticket), r.model) for r in self.requests]

    async def run(self, req: AgentRequest, on_trace: Any) -> AgentResult:
        self.requests.append(req)
        ticket = int(req.ticket)
        ordinal = self.ordinals.setdefault(ticket, len(self.ordinals))
        n = self.counts[ticket] = self.counts.get(ticket, 0) + 1
        if self.hold_at == (ordinal, n):
            self.reached.set()
            await self.release.wait()
        outcome = self.script.get((ordinal, n), "ok")
        if outcome == "crash":
            return AgentResult(status="error", error="the agent crashed", cost_usd=0.2, billing="api")
        if outcome == "silent_crash":  # the model worked (a trace line) but the result says 0
            on_trace(_entry("tool_use"))
            return AgentResult(status="error", error="the agent died", cost_usd=0.0)
        if outcome == "timeout":
            return AgentResult(status="limit", limit="agent_timeout", error="timeout", cost_usd=0.3, billing="api")
        if outcome == "usage":
            return AgentResult(status="usage_limited", error="limit", limit_until=self.limit_until)
        if outcome == "nothing":
            return AgentResult(status="ok", structured={"plan_md": "x", "risk": {"level": "low"}}, cost_usd=0.1, billing="api")
        named = self.files.get(req.model)
        files = named(ticket) if callable(named) else named if named is not None else self.world.merged[ticket]
        structured: dict[str, Any] = {"plan_md": PLAN, "risk": {"level": "low"}, "next": "code", "files": list(files)}
        if self.questions:
            structured["next"] = "ask"
            structured["questions"] = [
                {"id": f"q{i}", "question": "Which one?", "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]}
                for i in range(self.questions)
            ]
        return AgentResult(
            status="ok", structured=structured, cost_usd=self.cost, num_turns=7, duration_ms=120_000, model=req.model, billing="api",
            refused_calls=1,
        )


def _entry(kind: str):
    from mifal.schemas import TraceEntry

    return TraceEntry(seq=0, ts="", kind=kind, tool="Read", input={"file_path": "a"})


def make(tmp_path: Path, monkeypatch, tickets: int = 40, prompt: Any = None) -> tuple[Harness, World, Scripted]:
    h = Harness(tmp_path, loops=("lab",), defaults={})
    h.rt.lab_clock = lambda: NOON
    world = World(h, prompt)
    world.tickets(tickets)
    agent = Scripted(world)
    h.ports.agents = agent  # type: ignore[assignment]
    monkeypatch.setitem(lab.RUNNERS, ("trial", "planner"), lab_trial.PlannerTrial(copy_base=tmp_path / "copies"))
    return h, world, agent


def plain_copies(monkeypatch, tmp_path: Path) -> None:
    """Two folders instead of a git clone for each of 60 sides: the order and the counts of a long Trial do not depend on the
    copy (the tests of the request and of what a Trial leaves behind use the real one), and 60 clones are what a delayed run
    could not finish in time."""

    @contextlib.asynccontextmanager
    async def plain(source, entry, *, base=None):
        root = Path(tempfile.mkdtemp(dir=tmp_path))
        (root / "repo").mkdir()
        (root / "step").mkdir()
        try:
            yield lab_copy.Copy(root=root, repo=root / "repo", step=root / "step")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    monkeypatch.setattr(lab_copy, "clean_copy", plain)


def trial(h: Harness, **kw: Any) -> int:
    plan: dict[str, Any] = {"tickets": 10, "looks": [10], "min_difference": None, "budget_usd": 100, "main_measure": "file_match"}
    plan.update(kw)
    return approved(h.engine, **plan)


def state(h: Harness, i: int) -> str:
    return lab.get_row(h.engine, i).state


async def until(pred, what: str, timeout: float = 30.0):
    # every poll is a turn of the event loop, and a delayed turn (`-p chaos`) blocks the loop the Trial runs on: a poll every
    # 5 ms made a slow run slower still. 50 ms is far below what any wait here needs.
    await wait_for(pred, timeout=timeout, interval=0.05, describe=lambda: what)


def jobs(h: Harness, i: int) -> dict[str, tuple[str, float | None]]:
    return {j.key: (j.status, j.cost_usd) for j in lab_budget.jobs_of(h.engine, i)}


def ledger(h: Harness) -> list[tuple[str, float]]:
    with Session(h.engine) as s:
        return [(r.status, r.amount) for r in s.exec(select(LabSpendRow).order_by(LabSpendRow.id)).all()]


def result(h: Harness, i: int) -> dict[str, Any]:
    return lab.get_row(h.engine, i).result_json and __import__("json").loads(lab.get_row(h.engine, i).result_json)


SIDE = {"a": SONNET, "b": OPUS}


# -- the whole way -----------------------------------------------------------------------------------------------------


@pytest.mark.timeout(240)
def test_a_trial_of_30_tickets_goes_from_approve_to_counted_and_every_side_runs_once_in_the_stored_order(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=40)
        plain_copies(monkeypatch, tmp_path)
        i = trial(h, tickets=30, looks=[10, 20, 30])
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts", timeout=200)  # 60 jobs: a delayed run needs a minute or two
        row = lab.get_row(h.engine, i)
        raw = lab.ticket_list(row)
        entries = raw["tickets"]
        assert len(entries) == 30 and len(raw["reserve"]) == 6  # one in five is kept in reserve
        expected = [(e["ticket"], SIDE[side]) for e in entries for side in (e["first"], "b" if e["first"] == "a" else "a")]
        assert agent.sequence() == expected  # each side once, in the order of the list and the stored first side
        assert all(e["first"] == lab_bench.first_side(raw["seed"], e["ticket"]) for e in entries)  # and that is the seeded order
        assert {e["first"] for e in entries} == {"a", "b"}
        res = result(h, i)
        assert res["n"] == 30 and res["counts"]["text"] == "better on 0, worse on 0, equal on 30 of 30"
        assert row.verdict == res["verdict"] and res["limit_note"] == lab_trial.LIMIT_NOTE
        assert set(jobs(h, i).values()) == {("done", 0.5)} and len(jobs(h, i)) == 60
        assert not any(s == "reserved" for s, _ in ledger(h))
        await h.rt.stop()

    run(main())


def test_the_two_requests_of_a_ticket_differ_only_in_the_model_when_that_is_the_change(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        by_ticket: dict[str, list[AgentRequest]] = {}
        for r in agent.requests:
            by_ticket.setdefault(r.ticket, []).append(r)
        assert len(by_ticket) == 10
        for pair in by_ticket.values():
            one, two = pair
            assert _differences(one, two) == {"model"}
            assert {one.model, two.model} == {SONNET, OPUS} and one.effort == two.effort == "high"
            assert one.role == "planner" and one.timeout_s == 1200 and one.max_budget_usd == 5.0
            assert one.web is None and not one.images and one.resume_session is None
            assert one.closed_doors is not None and two.closed_doors is not one.closed_doors  # a guard of its own for each copy
        await h.rt.stop()

    run(main())


def test_the_two_requests_differ_in_model_and_effort_when_both_are_named_as_one_change(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        change = {"field": "planner_model_effort", "a": {"model": "sonnet", "effort": "medium"}, "b": {"model": "opus", "effort": "high"}}
        i = trial(h, change=change)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        first, second = agent.requests[:2]
        assert _differences(first, second) == {"model", "effort"}
        assert {(first.model, first.effort), (second.model, second.effort)} == {(SONNET, "medium"), (OPUS, "high")}
        await h.rt.stop()

    run(main())


def test_the_two_requests_differ_only_in_the_effort_when_that_is_the_change(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        change = {"field": "planner_effort", "a": "medium", "b": "high"}
        i = trial(h, change=change)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        first, second = agent.requests[:2]
        assert _differences(first, second) == {"effort"} and first.model == second.model
        await h.rt.stop()

    run(main())


#: sides for each change of the catalog; a block without an entry here fails the test below, so a new change must say how it is tried
def _text_side(label: str, text: str) -> dict[str, str]:
    return {"instructions": label, "source": "file", "ref": label, "text": text}


SAMPLE_SIDES: dict[str, tuple[Any, Any]] = {
    "planner_model": ("sonnet", "opus"),
    "planner_effort": ("medium", "high"),
    "planner_model_effort": ({"model": "sonnet", "effort": "medium"}, {"model": "opus", "effort": "high"}),
    "planner_brain_notes": (True, False),
    "planner_instructions": (_text_side("v1", "You are the Planner, version one."), _text_side("v2", "You plan, version two.")),
    "planner_turns": (20, 40),
}


@pytest.mark.parametrize("block", lab_blocks.changes("planner"), ids=lambda c: c.id)
def test_every_change_of_the_catalog_makes_the_two_requests_differ_in_what_it_touches_and_nothing_else(tmp_path, monkeypatch, block):
    assert block.id in SAMPLE_SIDES, f"add sample sides of {block.id} to SAMPLE_SIDES"

    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=12, prompt=prompt_with_notes)
        a, b = SAMPLE_SIDES[block.id]
        trial(h, change={"field": block.id, "a": a, "b": b})
        await h.rt.start()
        await until(lambda: len(agent.requests) >= 2, "a ticket is planned")
        first, second = agent.requests[:2]
        assert _differences(first, second) == set(block.touches)
        await h.rt.stop()

    run(main())


def _normal(req: AgentRequest) -> dict[str, Any]:
    """A request without what is different on purpose: the temporary copy, the trace folder and the guard object."""
    copy = str(req.cwd.parent)
    out = dataclasses.asdict(req) if False else {f.name: getattr(req, f.name) for f in dataclasses.fields(req)}
    out["cwd"] = "<copy>/" + req.cwd.name
    out["step_dir"] = "<trace>"
    out["prompt"] = req.prompt.replace(copy, "<copy>")
    out["env"] = {k: str(v).replace(copy, "<copy>") for k, v in req.env.items()}
    guard = req.closed_doors
    out["closed_doors"] = (type(guard).__name__, guard.plan_path.name if guard.plan_path else None)
    return out


def _differences(one: AgentRequest, two: AgentRequest) -> set[str]:
    a, b = _normal(one), _normal(two)
    assert a.keys() == b.keys()
    return {k for k in a if a[k] != b[k]}


def test_the_request_is_todays_planner_in_a_clean_copy_with_the_saved_prompt(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=12)
        trial(h)
        await h.rt.start()
        await until(lambda: len(agent.requests) >= 2, "a ticket is planned")
        req = agent.requests[0]
        copies = tmp_path / "copies"
        assert copies in req.cwd.parents and req.cwd.name == "repo"  # in a copy, never in the real repo or its worktrees
        assert str(h.root) not in req.prompt and str(req.cwd) in req.prompt  # the old worktree path became the copy's
        assert str(req.cwd.parent / "step" / "plan.md") in req.prompt  # and the plan goes to the step folder next to the copy
        assert "old Planner body" not in req.system_prompt and "an old rule" not in req.system_prompt
        assert "Plan it." in req.prompt and "A note that must stay." in req.prompt  # the saved prompt, brain notes and all
        assert "## Runtime rules" in req.system_prompt and "## Runtime rules" not in req.prompt
        assert req.output_schema is not None and req.output_schema["properties"]["next"]["enum"] == ["code"]
        assert req.tools and "Write" in req.tools and not any("brain" in t for t in req.tools)
        assert req.read_dirs == [] and req.bash_only == "" and req.open_dirs == []
        assert req.prompt.rstrip().endswith("This step has 20 minutes.")
        await h.rt.stop()

    run(main())


def test_user_prompt_drops_the_old_system_part_the_repair_note_and_the_old_time_limit():
    saved = (
        "agent body\n\n---\n\nmore body\n\n## Runtime rules\n\n- rule one\n\n---\n\n\n\n# Issue #5: x\n\nDo it.\n\n## Brain\n\nnote\n\n"
        "## Time limit\n\nThis step has 5 minutes.\n\n\n## Repair\n\nYour previous output was invalid."
    )
    out = lab_trial.user_prompt(saved)
    assert out.startswith("\n\n# Issue #5") or out.lstrip().startswith("# Issue #5")
    assert "agent body" not in out and "rule one" not in out and "Repair" not in out and "5 minutes" not in out
    assert "## Brain\n\nnote" in out and out.rstrip().endswith("This step has 20 minutes.") and out.count("## Time limit") == 1


def test_options_follow_what_the_saved_prompt_offered():
    assert lab_trial._options("- `code`: ready.\n") == (["code"], 10)
    both = "- `research`: ask up to 4 focused research questions in x\n- `ask`: ask the person\n"
    assert lab_trial._options(both) == (["code", "research", "ask"], 4)


# -- the measure in the result -------------------------------------------------------------------------------------------


def test_the_result_has_the_measure_the_side_measures_and_the_plans_of_each_ticket(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.files[SONNET] = lambda t: ["server/other.py"]  # side A names a file nobody changed
        agent.files[OPUS] = lambda t: [*world.merged[t], "server/extra.py"]
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        res = result(h, i)
        assert res["verdict"] in ("clear", "worse", "leaning", "not_proven")
        assert res["counts"]["text"] == "better on 10, worse on 0, equal on 0 of 10"
        a, b = res["sides"]["a"], res["sides"]["b"]
        assert (a["mean_file_match"], b["mean_recall"], b["mean_precision"]) == (0.0, 1.0, 0.5)
        assert b["mean_file_match"] == pytest.approx(2 * 1 / (2 + 1))
        assert (a["cost_usd"], b["mean_cost_usd"], a["mean_minutes"], b["turns"], b["refused_calls"]) == (5.0, 0.5, 2.0, 70, 10)
        assert len(res["rows"]) == 10 and res["rows"][0]["difference"] == pytest.approx(2 / 3)
        row = lab.get_row(h.engine, i)
        plans = lab_trial.ticket_plans(row, lab_budget.jobs_of(h.engine, i), res["rows"][0]["ticket"])
        LabTicketPlans.model_validate(plans)
        assert plans["a"]["file_match"] == 0.0 and plans["b"]["files"] == sorted([*world.merged[res["rows"][0]["ticket"]], "server/extra.py"])
        assert plans["b"]["plan_md"].startswith("# Plan") and plans["merged_files"] == world.merged[res["rows"][0]["ticket"]]
        with pytest.raises(lab.LabError) as err:
            lab_trial.ticket_plans(row, lab_budget.jobs_of(h.engine, i), 99999)
        assert err.value.status == 404
        await h.rt.stop()

    run(main())


def test_a_question_is_counted_and_never_answered_and_its_plan_is_used(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.questions = 2
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        res = result(h, i)
        assert res["sides"]["a"]["questions"] == 20 and res["sides"]["b"]["questions"] == 20
        assert len(agent.requests) == 20  # no side was asked again
        assert res["sides"]["a"]["mean_file_match"] == 1.0  # the plan it gave was used
        await h.rt.stop()

    run(main())


def test_the_plan_file_in_the_step_folder_is_read_when_the_structured_plan_is_empty(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=12)
        original = agent.run

        async def writes_the_file(req, on_trace):
            (req.cwd.parent / "step" / "plan.md").write_text("# The plan from the file\n\n" + "Do this. " * 60, encoding="utf-8")
            res = await original(req, on_trace)
            res.structured = {**res.structured, "plan_md": ""}
            return res

        agent.run = writes_the_file  # type: ignore[method-assign]
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        row = lab.get_row(h.engine, i)
        t = lab.ticket_entries(row)[0]["ticket"]
        assert lab_trial.ticket_plans(row, lab_budget.jobs_of(h.engine, i), t)["a"]["plan_md"].startswith("# The plan from the file")
        await h.rt.stop()

    run(main())


# -- errors -----------------------------------------------------------------------------------------------------------------


def _first(h: Harness, i: int, agent: Scripted) -> tuple[int, str]:
    """(the ticket the Trial planned first, its first side) once it has ended."""
    e = lab.ticket_list(lab.get_row(h.engine, i))["tickets"][0]
    assert agent.ordinals[e["ticket"]] == 0
    return e["ticket"], e["first"]


def test_a_crash_repeats_the_side_once_and_the_ticket_stays(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.script[(0, 1)] = "crash"
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        t, side = _first(h, i, agent)
        done = jobs(h, i)
        assert done[f"t{t}:{side}:1"] == ("failed", 0.2) and done[f"t{t}:{side}:2"] == ("done", 0.5)  # what ran is booked
        assert agent.calls(t, SIDE[side]) == 2 and agent.calls(t, SIDE["b" if side == "a" else "a"]) == 1
        res = result(h, i)
        assert res["left_out"] == [] and res["n"] == 10 and res["sides"][side]["cost_usd"] == pytest.approx(5.2)  # a failed try is in the cost
        assert res["sides"][side]["failed_tries"] == 1
        await h.rt.stop()

    run(main())


def test_a_timeout_is_a_technical_error_that_repeats_the_side_once(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.script[(0, 1)] = "timeout"
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        t, side = _first(h, i, agent)
        failed = [j for j in lab_budget.jobs_of(h.engine, i) if j.status == "failed"]
        assert [(j.key, j.cost_usd) for j in failed] == [(f"t{t}:{side}:1", 0.3)] and "timeout" in failed[0].error
        await h.rt.stop()

    run(main())


def test_no_valid_plan_is_a_technical_error(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.script[(0, 1)] = "nothing"
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        (failed,) = [j for j in lab_budget.jobs_of(h.engine, i) if j.status == "failed"]
        assert "no valid plan" in failed.error and failed.cost_usd == 0.1
        await h.rt.stop()

    run(main())


def test_a_second_crash_leaves_the_ticket_out_and_a_reserve_takes_its_place(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.script[(0, 1)] = agent.script[(0, 2)] = "crash"
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        t, side = _first(h, i, agent)
        other = "b" if side == "a" else "a"
        raw = lab.ticket_list(lab.get_row(h.engine, i))
        assert len(raw["tickets"]) == 11 and raw["tickets"][0].get("left_out") and len(raw["reserve"]) == 1
        res = result(h, i)
        assert res["n"] == 10 and [x["ticket"] for x in res["left_out"]] == [t] and "failed twice" in res["left_out"][0]["reason"]
        assert agent.calls(t, SIDE[side]) == 2 and agent.calls(t, SIDE[other]) == 0  # the second side never ran on a ticket that is out
        assert res["sides"][side]["failed_tries"] == 2 and res["sides"][side]["cost_usd"] == pytest.approx(5.0 + 0.4)
        row = lab.get_row(h.engine, i)
        assert lab_trial.ticket_plans(row, lab_budget.jobs_of(h.engine, i), t)["left_out"].startswith(f"side {side.upper()} failed twice")
        assert lab_trial.progress(row, lab_budget.jobs_of(h.engine, i)) == {"tickets": 10, "counted": 10, "left_out": 1, "to_come": 0}
        await h.rt.stop()

    run(main())


def test_more_than_one_in_five_left_out_stops_the_experiment_with_that_reason_and_holds_no_money(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=20)
        for k in range(3):  # the first three tickets crash twice
            agent.script[(k, 1)] = agent.script[(k, 2)] = "crash"
        i = trial(h, tickets=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the Trial stops")
        row = lab.get_row(h.engine, i)
        assert "3 of 10 tickets were left out" in row.stop_reason and "more than 1 in 5" in row.stop_reason
        assert not any(s == "reserved" for s, _ in ledger(h)) and not [j for j in lab_budget.jobs_of(h.engine, i) if j.status in ("open", "running")]
        assert len(lab_trial._tickets_left_out(row)) == 3
        await h.rt.stop()

    run(main())


def test_a_usage_limit_is_no_error_the_job_goes_back_to_open_and_no_try_is_used(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        clock = _Clock(NOON)
        h.rt.usage_limit = UsageLimit(clock)
        agent.limit_until = NOON + timedelta(hours=3)
        agent.script[(0, 1)] = "usage"
        i = trial(h)
        await h.rt.start()
        await until(lambda: lab.get_row(h.engine, i).pause_code == "usage_limit", "the Lab waits for the limit")
        first = lab.ticket_list(lab.get_row(h.engine, i))["tickets"][0]
        t, side = first["ticket"], first["first"]
        key = f"t{t}:{side}:1"
        assert jobs(h, i) == {key: ("open", None)} and ledger(h) == [("released", 5.0)]  # nothing was booked and nothing failed
        clock.at = NOON + timedelta(hours=4)  # the window is over
        assert h.rt.usage_limit.end()  # and the runs that waited have started again (no scheduler runs here)
        await until(lambda: state(h, i) == "counted", "the Trial goes on and counts")
        assert jobs(h, i)[key] == ("done", 0.5) and not [k for k in jobs(h, i) if k.endswith(":2")]  # the same job ran again: no second try
        assert agent.calls(t, SIDE[side]) == 2
        await h.rt.stop()

    run(main())


class _Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def test_a_failed_call_with_cost_zero_that_did_model_work_books_the_maximum(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.script[(0, 1)] = "silent_crash"
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        t, side = _first(h, i, agent)
        assert jobs(h, i)[f"t{t}:{side}:1"] == ("failed", 5.0)  # unknown cost: the whole maximum
        await h.rt.stop()

    run(main())


def test_a_ticket_whose_saved_prompt_is_gone_costs_nothing_and_is_left_out(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        seen: list[Path] = []
        real = lab_trial.PlannerTrial._read

        def vanishing(path: Path) -> str:
            seen.append(path)
            if path == seen[0]:
                path.unlink(missing_ok=True)  # the saved prompt of the first ticket is gone when its job reads it
            return real(path)

        monkeypatch.setattr(lab_trial.PlannerTrial, "_read", staticmethod(vanishing))
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        t = int(seen[0].parts[-6])
        side = first_side_of(h, i, t)
        assert agent.calls(t) == 0
        failed = [(j.key, j.cost_usd) for j in lab_budget.jobs_of(h.engine, i) if j.status == "failed"]
        assert failed == [(f"t{t}:{side}:1", 0.0), (f"t{t}:{side}:2", 0.0)]
        assert [x["ticket"] for x in result(h, i)["left_out"]] == [t]
        await h.rt.stop()

    run(main())


def test_a_copy_that_cannot_be_made_books_nothing_and_no_agent_runs(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        monkeypatch.setitem(lab.RUNNERS, ("trial", "planner"), lab_trial.PlannerTrial(copy_base=h.root / "inside"))  # inside the repo: refused
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the Trial stops: every ticket fails")
        assert agent.requests == []
        failed = [j for j in lab_budget.jobs_of(h.engine, i) if j.status == "failed"]
        assert failed and all(j.cost_usd == 0.0 and "lies inside the repo" in j.error for j in failed)
        assert not any(s == "reserved" for s, _ in ledger(h)) and all(a == 0.0 for s, a in ledger(h) if s == "booked")
        await h.rt.stop()

    run(main())


def first_side_of(h: Harness, i: int, ticket: int) -> str:
    return next(e["first"] for e in lab.ticket_list(lab.get_row(h.engine, i))["tickets"] if e["ticket"] == ticket)


# -- the looks ----------------------------------------------------------------------------------------------------------------


def test_the_verdict_is_asked_only_at_a_look_and_a_clear_difference_stops_the_trial_early(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=40)
        agent.files[SONNET] = lambda t: ["server/wrong.py"]  # A is always wrong, B always right
        seen: list[int] = []
        real = lab_verdict.judge

        def spy(pairs, **kw):
            seen.append(len(list(pairs)))
            return real(pairs, **kw)

        monkeypatch.setattr(lab_verdict, "judge", spy)
        i = trial(h, tickets=30, looks=[10, 20, 30], min_difference=0.1)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        assert set(seen) == {10}  # asked only at the first look, never in between
        row = lab.get_row(h.engine, i)
        assert row.verdict == "clear" and len(agent.requests) == 20  # it stopped after 10 tickets: 20 sides, not 60
        res = result(h, i)
        assert res["n"] == 10 and res["counts"]["text"] == "better on 10, worse on 0, equal on 0 of 10" and "clearly better" in res["reason"]
        await h.rt.stop()

    run(main())


def test_no_result_is_shown_before_the_trial_ends(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.hold_at = (0, 2)  # the second side of the first ticket waits
        i = trial(h)
        await h.rt.start()
        await until(agent.reached.is_set, "the second side begins")
        row = lab.get_row(h.engine, i)
        detail = lab.detail(h.engine, row)
        assert detail["result"] is None and detail["verdict"] is None
        assert all(set(j) == {"key", "title", "status", "max_usd", "cost_usd", "billing", "error", "attempts"} for j in detail["jobs"]["items"])
        assert all("file_match" not in str(j) and "plan" not in str(j["title"]) for j in detail["jobs"]["items"])
        extra = lab_trial.extras(h.project, h.engine, row)
        assert extra["progress"] == {"tickets": 10, "counted": 0, "left_out": 0, "to_come": 10} and extra["limit_note"] == lab_trial.LIMIT_NOTE
        assert extra["estimate"] is None  # a running Trial has no estimate any more
        assert extra["ticket_rows"] is None and extra["stopped_sides"] is None  # #1422: nothing per ticket until it has ended
        pinned = lab.ticket_list(row)["planner"]["sides"]
        assert extra["sides"] == pinned and set(pinned) == {"a", "b"}  # the tickets are picked: the page shows what was pinned (#1419)
        agent.release.set()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        await h.rt.stop()

    run(main())


def _titled(h: Harness, numbers: list[int]) -> None:
    with Session(h.engine) as s:
        for n in numbers:
            s.add(IssueRow(number=n, title=f"Ticket {n} title"))
        s.commit()


@pytest.mark.timeout(240)
def test_a_counted_trial_lists_its_tickets_with_titles_outcomes_and_the_hits_of_each_plan(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.files[SONNET] = lambda t: ["server/other.py"] if t % 3 == 0 else world.merged[t]  # A misses: B is better
        agent.files[OPUS] = lambda t: ["server/other.py"] if t % 3 == 1 else world.merged[t]  # B misses: B is worse
        _titled(h, list(range(1, 8)))
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        row = lab.get_row(h.engine, i)
        extra = lab_trial.extras(h.project, h.engine, row)
        rows = extra["ticket_rows"]
        res = result(h, i)
        assert [r["ticket"] for r in rows] == [r["ticket"] for r in res["rows"]]  # the order of the list
        for r in rows:
            LabTicketRow.model_validate(r)
            assert r["title"] == (f"Ticket {r['ticket']} title" if r["ticket"] <= 7 else "")  # an unknown ticket has no title
            assert r["outcome"] == ("better" if r["ticket"] % 3 == 0 else "worse" if r["ticket"] % 3 == 1 else "equal")
            assert r["left_out"] is None
        counts = res["counts"]
        assert [sum(r["outcome"] == k for r in rows) for k in ("better", "worse", "equal")] == [counts["b_better"], counts["a_better"], counts["equal"]]
        assert extra["stopped_sides"] is None  # a counted Trial has its result
        t = rows[0]["ticket"]
        plans = lab_trial.ticket_plans(row, lab_budget.jobs_of(h.engine, i), t)
        LabTicketPlans.model_validate(plans)
        assert plans["a"]["hit"] == (sorted(world.merged[t]) if t % 3 != 0 else []) and plans["b"]["hit"] == (sorted(world.merged[t]) if t % 3 != 1 else [])
        await h.rt.stop()

    run(main())


@pytest.mark.timeout(240)
def test_a_stopped_trial_lists_what_it_counted_then_the_left_out_tickets_and_has_its_own_averages(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=20)
        for k in (1, 3, 4):  # three tickets crash twice: more than 1 in 5 of 10 are left out
            agent.script[(k, 1)] = agent.script[(k, 2)] = "crash"
        _titled(h, list(range(1, 21)))
        i = trial(h, tickets=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the Trial stops")
        row = lab.get_row(h.engine, i)
        assert row.result_json in ("", None, "null")  # a stopped Trial has no result: the averages come from the jobs
        extra = lab_trial.extras(h.project, h.engine, row)
        rows = extra["ticket_rows"]
        out = [r for r in rows if r["left_out"]]
        assert len(out) == 3 and rows[-3:] == out  # the left-out tickets come last
        assert all(r["a"] is None and r["b"] is None and r["outcome"] is None and r["title"].startswith("Ticket ") for r in out)
        assert all(r["left_out"].startswith("side ") and "failed twice" in r["left_out"] for r in out)
        counted = [r for r in rows if not r["left_out"]]
        assert counted and all(r["outcome"] == "equal" for r in counted)
        LabStoppedSides.model_validate(extra["stopped_sides"])
        a, b = extra["stopped_sides"]["a"], extra["stopped_sides"]["b"]
        assert a["tickets"] == b["tickets"] == len(counted) and a["mean_file_match"] == 1.0
        assert a["cost_usd"] >= a["tickets"] * 0.5 and a["mean_cost_usd"] == 0.5 and a["mean_minutes"] == 2.0
        await h.rt.stop()

    run(main())


def test_a_trial_stopped_before_it_started_has_no_rows_and_no_sides(tmp_path, monkeypatch):
    h, _world, _agent = make(tmp_path, monkeypatch, tickets=14)
    i = trial(h)
    lab.stop(h.engine, REPO, i, "not now", "owner")
    row = lab.get_row(h.engine, i)
    assert row.state == "stopped"
    extra = lab_trial.extras(h.project, h.engine, row)
    assert not extra["ticket_rows"] and extra["stopped_sides"] is None


# -- restart ---------------------------------------------------------------------------------------------------------------


def test_after_a_restart_in_the_middle_of_a_ticket_the_finished_side_is_kept_and_the_open_one_runs_again(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        agent.hold_at = (0, 2)
        i = trial(h)
        await h.rt.start()
        await until(agent.reached.is_set, "the second side begins")
        first = lab.ticket_list(lab.get_row(h.engine, i))["tickets"][0]
        t, one, two = first["ticket"], first["first"], "b" if first["first"] == "a" else "a"
        assert jobs(h, i)[f"t{t}:{one}:1"][0] == "done"
        await h.rt.stop()  # the shutdown cuts the open side off
        assert jobs(h, i)[f"t{t}:{two}:1"] == ("open", None) and jobs(h, i)[f"t{t}:{one}:1"][0] == "done"
        assert not any(s == "reserved" for s, _ in ledger(h))
        agent.release.set()
        h.rt = h.make_runtime()
        h.rt.lab_clock = lambda: NOON
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial goes on and counts")
        assert agent.calls(t, SIDE[one]) == 1  # the finished side is kept
        assert agent.calls(t, SIDE[two]) == 2  # the open one ran again, from its start
        assert not [k for k in jobs(h, i) if k.endswith(":2")]  # a cut-off job is no failure and uses no try
        await h.rt.stop()

    run(main())


# -- a Trial leaves nothing behind -------------------------------------------------------------------------------------------


def _snapshot(h: Harness) -> dict[str, Any]:
    from mifal import board

    with Session(h.engine) as s:
        runs = sorted((r.ticket, r.seq, r.status) for r in s.exec(select(RunRow)).all())
        issues = sorted(r.number for r in s.exec(select(IssueRow)).all())
    built = board.build_board(h.project, h.engine, h.rt, "default").model_dump(mode="json")
    columns = {"columns": built["columns"], "cards": built["cards"]}  # not `runtime`: it holds the free disk space, which moves
    return {
        "runs": runs, "issues": issues, "tickets": h.paths.list_tickets(), "github": [list(getattr(h.gh, "calls", []))],
        "brain": (home_dir() / "brain").exists(), "board": columns,
    }


def test_a_trial_adds_nothing_to_the_runs_the_tickets_the_board_the_brain_the_bus_or_github(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=14)
        before = _snapshot(h)
        heard: list[dict[str, Any]] = []
        h.bus.listen(heard.append)
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        await h.rt.stop()
        assert _snapshot(h) == before
        assert [e for e in heard if "lab" in str(e.get("type", "")) or "planner" in str(e).lower()] == []
        runtime = h.project.mifal_dir / "runtime"
        assert sorted(p.name for p in runtime.iterdir() if not p.name.isdigit()) == ["_lab"]  # the traces, outside every ticket
        assert not list((tmp_path / "copies").iterdir())  # every copy is removed
        assert sorted(h.paths.list_tickets()) == sorted(str(n) for n in world.merged)  # and no ticket was added to the runtime folder

    run(main())


# -- the self-check ---------------------------------------------------------------------------------------------------------


def test_the_self_check_with_equal_plans_ends_with_no_difference_seen(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=30)
        row = lab.create(h.engine, REPO, {"template": "same-against-same", "budget_usd": 80}, "owner")
        assert (row.self_check, row.tickets, row.looks_json, row.min_difference, row.budget_usd) == ("same_against_same", 20, "[20]", 0.1, 80.0)
        lab.submit(h.engine, REPO, row.id, "owner")
        lab.approve(h.engine, REPO, row.id, "owner")
        await h.rt.start()
        await until(lambda: state(h, row.id) == "counted", "the self-check counts")
        done = lab.get_row(h.engine, row.id)
        assert done.verdict == "no_difference_seen" and result(h, row.id)["self_check"] == "same_against_same"
        assert {r.model for r in agent.requests} == {SONNET} and {r.effort for r in agent.requests} == {"high"}
        assert lab.count(lab._rows(h.engine, REPO))["counted"] == 0  # it is not counted among the Trials
        await h.rt.stop()

    run(main())


# -- the store and the plan -------------------------------------------------------------------------------------------------


def test_equal_sides_are_refused_for_an_owner_plan_and_allowed_only_in_the_self_check(tmp_path, monkeypatch):
    h, world, agent = make(tmp_path, monkeypatch, tickets=2)
    same = {"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": {"model": "sonnet", "effort": "high"}}
    with pytest.raises(lab.LabError) as err:
        lab.create(h.engine, REPO, lab_body(change=same), "owner")
    assert err.value.status == 422 and "equal" in err.value.message  # the store refuses it at the draft
    with pytest.raises(lab.LabError) as err:
        lab_trial.sides_of({"field": "planner_model", "a": "sonnet", "b": {"model": SONNET}})  # the same model under two names
    assert err.value.status == 422
    assert lab_trial.sides_of(same, equal_allowed=True)["a"] == lab_trial.sides_of(same, equal_allowed=True)["b"]


def lab_body(**kw: Any) -> dict[str, Any]:
    from lab_helpers import body

    return body(**kw)


@pytest.mark.parametrize("change, why", [
    ({"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": {"model": "opus", "effort": "low"}}, "effort must be equal"),
    ({"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": "opus"}, "both sides or on none"),
    ({"field": "planner_effort", "a": "low", "b": "high", "x": 1}, "unknown keys"),
    ({"field": "planner_effort", "a": "low", "b": "huge"}, "effort must be one of"),
    ({"field": "planner_model_effort", "a": "sonnet", "b": "opus"}, "both the model and the effort"),
    ({"field": "planner_prompt", "a": "x", "b": "y"}, "must be one of"),
    ({"field": "planner_model", "a": {"model": "sonnet", "tools": "x"}, "b": {"model": "opus"}}, "unknown settings"),
])
def test_a_change_the_planner_cannot_run_is_refused_at_submit_with_a_next(tmp_path, monkeypatch, change, why):
    h, world, agent = make(tmp_path, monkeypatch, tickets=2)
    try:
        row = lab.create(h.engine, REPO, lab_body(change=change), "owner")
    except lab.LabError as exc:  # the store itself refused it (an unknown key)
        assert why in exc.message
        return
    with pytest.raises(lab.LabError) as err:
        lab.submit(h.engine, REPO, row.id, "owner")
    assert err.value.status == 422 and why in err.value.message and " next: " in err.value.message


def test_the_self_check_takes_model_effort_tickets_and_budget_and_keeps_equal_sides(tmp_path, monkeypatch):
    h, world, agent = make(tmp_path, monkeypatch, tickets=2)
    row = lab.create(h.engine, REPO, {"template": "same-against-same", "model": "opus", "effort": "medium", "tickets": 30, "budget_usd": 15}, "owner")
    change = lab._get_field(row, "change")
    assert change == {"field": "planner_model", "a": {"model": "opus", "effort": "medium"}, "b": {"model": "opus", "effort": "medium"}}
    assert (row.tickets, row.budget_usd, lab._get_field(row, "looks")) == (30, 15.0, [30])
    row = lab.edit(h.engine, REPO, row.id, {"model": "haiku", "effort": "low", "tickets": 20}, "owner")
    assert lab._get_field(row, "change")["a"] == lab._get_field(row, "change")["b"] == {"model": "haiku", "effort": "low"}
    assert (row.tickets, row.budget_usd, lab._get_field(row, "looks")) == (20, 15.0, [20])
    assert lab.edit(h.engine, REPO, row.id, {"tickets": 10}, "owner").tickets == 10
    assert lab._get_field(lab.get_row(h.engine, row.id), "looks") == [10]
    assert lab.missing(lab.get_row(h.engine, row.id)) == []


@pytest.mark.parametrize("given", [
    {"tickets": 9}, {"tickets": 61}, {"tickets": 10.5}, {"tickets": "20"}, {"budget_usd": 0}, {"budget_usd": 100.01},
    {"model": 3}, {"effort": "huge"}, {"effort": 5}, {"model": "not a model"},
])
def test_the_self_check_refuses_values_outside_the_limits(tmp_path, monkeypatch, given):
    h, world, agent = make(tmp_path, monkeypatch, tickets=2)
    with pytest.raises(lab.LabError) as err:
        lab.create(h.engine, REPO, {"template": "same-against-same", **given}, "owner")
    assert err.value.status == 422
    row = lab.create(h.engine, REPO, {"template": "same-against-same"}, "owner")
    with pytest.raises(lab.LabError) as err:
        lab.edit(h.engine, REPO, row.id, given, "owner")
    assert err.value.status == 422


def test_the_self_check_cannot_be_edited_except_its_budget_and_cannot_be_replicated(tmp_path, monkeypatch):
    h, world, agent = make(tmp_path, monkeypatch, tickets=2)
    row = lab.create(h.engine, REPO, {"template": "same-against-same"}, "owner")
    assert row.budget_usd == 60.0
    with pytest.raises(lab.LabError) as err:
        lab.edit(h.engine, REPO, row.id, {"question": "Is it?"}, "owner")
    assert err.value.status == 422 and "fixed plan" in err.value.message
    assert lab.edit(h.engine, REPO, row.id, {"budget_usd": 70}, "owner").budget_usd == 70.0
    with pytest.raises(lab.LabError):
        lab.create(h.engine, REPO, {"template": "other"}, "owner")
    with pytest.raises(lab.LabError):
        lab.create(h.engine, REPO, {"template": "same-against-same", "tickets": 5}, "owner")
    lab.submit(h.engine, REPO, row.id, "owner")
    lab._move(h.engine, row.id, "running", "owner")
    lab._move(h.engine, row.id, "counted", "lab", verdict="no_difference_seen")
    with pytest.raises(lab.LabError) as err:
        lab.create(h.engine, REPO, {"replicates": row.id}, "owner")
    assert err.value.status == 409 and "self-check" in err.value.message
    assert lab.new_version(h.engine, REPO, row.id, "owner").self_check == "same_against_same"


def test_the_pick_keeps_a_reserve_that_counts_as_used_only_when_it_takes_a_place(tmp_path, monkeypatch):
    h, world, agent = make(tmp_path, monkeypatch, tickets=20)
    i = trial(h, tickets=10)
    row = lab.get_row(h.engine, i)
    picked = lab_bench.pick_for(h.engine, h.project, "main", i, 7, reserve=2, planner={"x": 1})
    raw = lab.ticket_list(lab.get_row(h.engine, i))
    assert [e["ticket"] for e in raw["tickets"]] == [e.ticket for e in picked] and len(raw["reserve"]) == 2 and raw["planner"] == {"x": 1}
    assert lab.ticket_entries(lab.get_row(h.engine, i)) == [{"ticket": e.ticket, "run": e.run, "use": "trial"} for e in picked]  # the stable shape
    spare = [e["ticket"] for e in raw["reserve"]]
    assert set(spare).isdisjoint(e.ticket for e in picked)
    assert all(lab.ticket_uses(h.engine, REPO).get(t) is None for t in spare)  # a reserve is not used until it takes a place
    gone = picked[0].ticket
    taken = lab.replace_ticket(h.engine, i, gone, "side A failed twice")
    assert taken["ticket"] == spare[0] and lab.replace_ticket(h.engine, i, gone, "again") is None  # idempotent
    after = lab.get_row(h.engine, i)
    entries = lab.ticket_list(after)["tickets"]
    assert entries[0]["left_out"] == "side A failed twice" and entries[-1]["ticket"] == spare[0]
    assert lab.ticket_uses(h.engine, REPO)[spare[0]] == {"explore": 0, "trial": 1}
    assert [e["ticket"] for e in lab.ticket_list(after)["reserve"]] == spare[1:]
    assert row.id == after.id


def test_a_reserve_ticket_another_replication_picked_meanwhile_is_dropped_not_used(tmp_path, monkeypatch):
    h, world, agent = make(tmp_path, monkeypatch, tickets=20)
    original = trial(h, tickets=10)
    lab.set_tickets(h.engine, original, list(range(1, 11)), seed=1)
    lab.finish(h.engine, original, "clear", {})

    def replication() -> int:
        i = lab.create(h.engine, REPO, {"replicates": original}, "owner").id
        lab.submit(h.engine, REPO, i, "owner")
        lab.approve(h.engine, REPO, i, "owner")
        return i

    a, b = replication(), replication()
    lab.set_tickets(h.engine, a, list(range(11, 21)), seed=2, reserve=[21, 22, 23])
    lab.set_tickets(h.engine, b, [21, *range(24, 33)], seed=3)  # B picked A's first reserve ticket: it is in no list of A
    taken = lab.replace_ticket(h.engine, a, 11, "side A failed twice")
    assert taken is not None and taken["ticket"] == 22  # 21 is B's: it is dropped, and 22 takes the place
    after = lab.ticket_list(lab.get_row(h.engine, a))
    assert [e["ticket"] for e in after["tickets"]][-1] == 22 and [e["ticket"] for e in after["reserve"]] == [23]
    assert lab.replace_ticket(h.engine, a, 12, "side A failed twice")["ticket"] == 23
    assert lab.replace_ticket(h.engine, a, 13, "side A failed twice") is None  # the reserve ran out: nothing of B's is pulled in
    mine = {e["ticket"] for e in lab.ticket_entries(lab.get_row(h.engine, a))}
    assert not mine & {e["ticket"] for e in lab.ticket_entries(lab.get_row(h.engine, b))}


def test_first_side_is_seeded_and_stable():
    assert lab_bench.first_side(5, 12) == lab_bench.first_side(5, 12)
    assert {lab_bench.first_side(5, t) for t in range(40)} == {"a", "b"}


def test_a_runner_that_stops_ends_the_experiment_with_its_reason_and_no_hold(tmp_path, monkeypatch):
    from lab_helpers import FakeRunner, install

    class Stops(FakeRunner):
        async def plan(self, engine, row, jobs):
            raise LabStop("too many tickets were left out")

    async def main():
        h = Harness(tmp_path, loops=("lab",), defaults={})
        h.rt.lab_clock = lambda: NOON
        install(monkeypatch, Stops())
        i = approved(h.engine)
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the experiment stops")
        assert lab.get_row(h.engine, i).stop_reason == "too many tickets were left out"
        assert ledger(h) == []
        await h.rt.stop()

    run(main())


def test_the_pool_is_too_small_stops_the_experiment_with_the_bench_message(tmp_path, monkeypatch):
    async def main():
        h, world, agent = make(tmp_path, monkeypatch, tickets=4)
        i = trial(h)
        await h.rt.start()
        await until(lambda: state(h, i) == "stopped", "the experiment stops")
        assert "only 4 old tickets are left" in lab.get_row(h.engine, i).stop_reason
        assert agent.requests == []
        await h.rt.stop()

    run(main())
