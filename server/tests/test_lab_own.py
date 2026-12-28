"""The bring-your-own test (#1465) without Docker: the plan and its rules, the lock, the runner with a scripted box (`run_side`), the
gate, the routes. The real box is in `test_lab_own_docker.py`. No model is called."""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import yaml
from api_helpers import R, ctx_of
from engine_stubs import Harness, wait_for
from lab_helpers import REPO, install
from lab_own_helpers import draft, own_body
from sqlmodel import Session
from timing import StillClock

from mifal.db import create_tables, make_engine
from mifal import features, lab, lab_box, lab_budget, lab_files, lab_own, lab_trial
from mifal.db import LabExperimentRow
from mifal.home import Home, home_dir
from mifal.lab_runner import LabStop
from mifal.runtime import lab_loop

L = f"{R}/lab/experiments"
AGENT = {"X-Mifal-Agent": "1"}
FULL = "a" * 40


@pytest.fixture(autouse=True)
def still(monkeypatch) -> StillClock:
    clock = StillClock()
    monkeypatch.setattr(lab_loop, "asyncio", clock.asyncio())
    clock.go()
    return clock


@pytest.fixture
def on() -> None:
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


@pytest.fixture(autouse=True)
def lab_on(on) -> None:
    pass


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def pin(commit: Any) -> str:
    return FULL


def make(engine: Any, **kw: Any) -> int:
    return lab.create(engine, REPO, own_body(**kw), "owner", None, pin).id  # type: ignore[return-value]


def refused(status: int, fn: Any, *args: Any) -> str:
    with pytest.raises(lab.LabError) as err:
        fn(*args)
    assert err.value.status == status and err.value.message.startswith("error: ") and " next: " in err.value.message
    return err.value.message


# -- the plan --------------------------------------------------------------------------------------------------------


def test_the_plan_is_cleaned_and_the_server_sets_the_measure_the_cases_and_the_budget(engine) -> None:
    row = lab.get_row(engine, make(engine))
    assert (row.step, row.main_measure, row.tickets, row.budget_usd) == ("own", "score", 10, 0.0)
    own = json.loads(row.own_json)
    assert own == {"commit": FULL, "cases": {"repeat": 10}, "score": 'cat "$OUT/stdout.txt"', "unit": "points", "better": "higher", "time_limit_s": 30, "checked": []}
    assert lab.missing(row) == []


def test_two_equal_commands_are_the_check_of_the_test_itself_and_only_for_an_own_test(engine) -> None:
    assert lab.get_row(engine, make(engine, a="echo 1", b="echo 1")).state == "draft"
    refused(422, lab.create, engine, REPO, {"change": {"field": "planner_model", "a": "sonnet", "b": "sonnet"}}, "owner")


@pytest.mark.parametrize("given, why", [
    ({"own": {"cases": {"repeat": 9}}}, "repeat"),
    ({"own": {"cases": {"repeat": 61}}}, "repeat"),
    ({"own": {"cases": {"repeat": True}}}, "repeat"),
    ({"own": {"cases": [f"c{n}" for n in range(9)]}}, "9 names"),
    ({"own": {"cases": [f"c{n}" for n in range(61)]}}, "61 names"),
    ({"own": {"cases": ["same"] * 10}}, "twice"),
    ({"own": {"cases": [f"c{n}" for n in range(9)] + ["x" * 201]}}, "longer than 200"),
    ({"own": {"cases": [f"c{n}" for n in range(9)] + ["a\nb"]}}, "control character"),
    ({"own": {"cases": "c1"}}, "list of names"),
    ({"own": {"score": "echo 1\x00"}}, "control character"),
    ({"own": {"score": "echo 1\u202e"}}, "control character"),
    ({"own": {"score": "echo 1\r\n"}}, "control character"),
    ({"own": {"score": "  "}}, "empty"),
    ({"own": {"score": "x" * (16 * 1024 + 1)}}, "longer than"),
    ({"own": {"unit": "fraction"}}, "points"),
    ({"own": {"unit": ""}}, "empty"),
    ({"own": {"better": "bigger"}}, "higher or lower"),
    ({"own": {"time_limit_s": 0}}, "from 1 to 600"),
    ({"own": {"time_limit_s": 601}}, "from 1 to 600"),
    ({"own": {"checked": ["c1"]}}, "written by"),
    ({"own": {"surprise": 1}}, "unknown keys"),
    ({"change": {"field": "own_command", "a": "echo \x1b[31m", "b": "echo 2"}}, "control character"),
    ({"change": {"field": "own_command", "a": "x" * 4001, "b": "echo 2"}}, "longer than 4000"),
    ({"change": {"field": "own_command", "a": 5, "b": "echo 2"}}, "must be a word"),
    ({"change": {"field": "own_command", "a": {"x": 1}, "b": "echo 2"}}, "must be a command"),
    ({"tickets": 20}, "comes from own.cases"),
    ({"main_measure": "file_match"}, "main_measure is score"),
    ({"change": {"field": "planner_model", "a": "sonnet", "b": "opus"}}, "own_command"),
])
def test_a_plan_the_box_cannot_run_or_a_person_cannot_read_is_refused(engine, given, why) -> None:
    body = own_body()
    for key, value in given.items():
        body[key] = {**body[key], **value} if key == "own" else value
    assert why in refused(422, lab.create, engine, REPO, body, "owner", None, pin)


def test_only_an_own_test_may_have_no_budget_and_own_goes_with_its_step(engine) -> None:
    refused(422, lab.create, engine, REPO, {"budget_usd": 0}, "owner")
    refused(422, lab.create, engine, REPO, {**own_body(), "step": "planner"}, "owner", None, pin)
    assert lab.get_row(engine, make(engine, budget_usd=5)).budget_usd == 5


def test_the_commit_is_written_as_a_full_hash_and_an_unknown_one_is_refused(tmp_path) -> None:
    h = Harness(tmp_path, loops=(), defaults={})
    head = lab_files._commit_of(h.root, "HEAD")
    i = draft(h.engine, h.project)
    assert json.loads(lab.get_row(h.engine, i).own_json)["commit"] == head and len(head) == 40
    short = lab.create(h.engine, REPO, own_body(own={"commit": head[:8]}), "owner", None, lab_own.commit_pin(h.project)).id
    assert json.loads(lab.get_row(h.engine, short).own_json)["commit"] == head
    assert "is not in the repo" in refused(422, lab.create, h.engine, REPO, own_body(own={"commit": "deadbeef" * 5}), "owner", None, lab_own.commit_pin(h.project))


def test_a_list_of_cases_loses_the_ones_that_were_tried_and_an_edit_keeps_the_tried_ones_that_are_still_listed(engine) -> None:
    names = [f"c{n}" for n in range(12)]
    i = make(engine, repeat=names)
    before = lab.plan_hash(lab.get_row(engine, i))
    assert lab.mark_checked(engine, i, "c0", before) and not lab.mark_checked(engine, i, "c1", before)  # the plan moved: nothing is written
    row = lab.get_row(engine, i)
    assert row.tickets == 11 and json.loads(row.own_json)["checked"] == ["c0"]
    assert not lab.mark_checked(engine, i, "c0", lab.plan_hash(row))  # already tried
    lab.edit(engine, REPO, i, {"own": own_body(repeat=names[:11])["own"]}, "owner", None, pin)
    row = lab.get_row(engine, i)
    assert json.loads(row.own_json)["checked"] == ["c0"] and row.tickets == 10
    lab.edit(engine, REPO, i, {"own": own_body(repeat=names[1:])["own"]}, "owner", None, pin)
    assert json.loads(lab.get_row(engine, i).own_json)["checked"] == [] and lab.get_row(engine, i).tickets == 11


def test_the_runner_refuses_a_plan_that_has_too_few_cases_after_the_check_and_one_without_min_difference(engine) -> None:
    names = [f"c{n}" for n in range(10)]
    i = make(engine, repeat=names)
    lab.mark_checked(engine, i, "c0", lab.plan_hash(lab.get_row(engine, i)))
    runner = lab_own.OwnTrial()
    assert "9 cases to run" in refused(422, runner.check, lab.get_row(engine, i))
    j = make(engine, min_difference=None)
    assert "min_difference" in refused(422, runner.check, lab.get_row(engine, j))


def test_a_check_that_leaves_fewer_cases_than_a_look_is_refused(engine) -> None:
    i = make(engine, repeat=[f"c{n}" for n in range(20)], looks=[10, 20])
    lab.mark_checked(engine, i, "c0", lab.plan_hash(lab.get_row(engine, i)))
    msg = refused(422, lab_own.OwnTrial().check, lab.get_row(engine, i))
    assert "a look comes after 20 cases" in msg and "next:" in msg


def test_the_check_slot_is_taken_once_and_given_back(project) -> None:
    assert lab_own.claim(project)
    try:
        assert not lab_own.claim(project) and lab_own.checking()
    finally:
        lab_own.release(project)
    assert not lab_own.checking() and lab_own.claim(project)
    lab_own.release(project)


def test_a_trial_of_a_question_cannot_be_an_own_test_and_an_own_test_is_not_replicated(engine, monkeypatch) -> None:
    refused(422, lab.check_plan, REPO, own_body())
    install(monkeypatch)
    monkeypatch.setitem(lab.RUNNERS, ("trial", "own"), lab_own.OwnTrial())
    i = make(engine)
    lab.submit(engine, REPO, i, "owner")
    lab.approve(engine, REPO, i, "owner")
    lab.finish(engine, i, "clear", {})
    assert "bring-your-own" in refused(409, lab.create, engine, REPO, {"replicates": i}, "owner")


# -- the lock --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path, value", [
    (("change", "a"), "echo changed"), (("change", "b"), "echo changed"), (("own", "score"), "echo 99"), (("own", "cases"), {"repeat": 11}),
    (("own", "commit"), "b" * 40), (("own", "unit"), "ms"), (("own", "better"), "lower"), (("own", "time_limit_s"), 31),
])
def test_the_plan_hash_covers_each_command_the_script_the_cases_and_the_commit(engine, path, value) -> None:
    row = lab.get_row(engine, make(engine))
    base = lab.plan_hash(row)
    plan = lab.plan_of(row)
    plan[path[0]] = {**plan[path[0]], path[1]: value}
    other = lab.get_row(engine, make(engine))
    lab._apply(other, plan)
    assert lab.plan_hash(other) != base


def test_a_plan_without_own_has_the_hash_it_had_before_the_own_test_existed(engine) -> None:
    row = lab.get_row(engine, lab.create(engine, REPO, {"question": "Is it?"}, "owner").id)
    assert "own" not in lab.plan_of(row) and lab.view(row)["own"] is None
    old = {k: v for k, v in lab.plan_of(row).items()}
    assert lab.plan_hash(row) == __import__("hashlib").sha256(json.dumps(old, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def test_after_approval_the_plan_cannot_change_and_a_record_that_does_not_match_its_hash_runs_nothing(tmp_path, monkeypatch) -> None:
    h = Harness(tmp_path, loops=(), defaults={})
    monkeypatch.setitem(lab.RUNNERS, ("trial", "own"), lab_own.OwnTrial())
    i = draft(h.engine, h.project)
    lab.submit(h.engine, REPO, i, "owner")
    lab.approve(h.engine, REPO, i, "owner")
    refused(409, lab.edit, h.engine, REPO, i, {"own": own_body(score="echo 99")["own"]}, "owner", None, pin)
    refused(409, lab.edit, h.engine, REPO, i, {"change": {"field": "own_command", "a": "x", "b": "y"}}, "owner")
    with Session(h.engine) as s:  # somebody writes the database by hand
        row = s.get(LabExperimentRow, i)
        own = json.loads(row.own_json)
        own["score"] = "echo 99"
        row.own_json = json.dumps(own)
        s.add(row)
        s.commit()
    with pytest.raises(LabStop, match="not the plan that was approved"):
        run(lab_own.OwnTrial().prepare(h.rt, lab.get_row(h.engine, i)))


# -- one score -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, value", [("3", 3.0), (" 4.5\n", 4.5), ("-2e3\n", -2000.0), (".5", 0.5), ("+7.", 7.0), ("1e-3", 0.001)])
def test_a_score_is_one_decimal_number(text, value) -> None:
    assert lab_own.parse_score(text) == value


@pytest.mark.parametrize("text, why", [
    ("", "printed nothing"), ("  \n", "printed nothing"), ("hello", "not one number"), ("1 2", "printed 2 numbers"), ("1\n2\n", "printed 2 numbers"),
    ("nan", "not one number"), ("inf", "not one number"), ("-Infinity", "not one number"), ("1e999", "not a finite number"), ("0x10", "not one number"),
    ("1,5", "not one number"), ("score: 3", "not one number"), ("1_000", "not one number"),
])
def test_a_score_that_is_not_one_number_is_an_error_with_its_reason(text, why) -> None:
    with pytest.raises(lab_own.OwnError, match=why):
        lab_own.parse_score(text)


def test_the_two_boxes_of_a_side_are_asked_the_same_way_for_both_sides(tmp_path, monkeypatch) -> None:
    """The score box gets the same requests for A and for B: nothing in them (the files put in, the variables, the arguments) names
    the side or holds a command. Only the output files differ, and here they are the same."""
    boxes: list[dict[str, Any]] = []

    class FakeBox:
        def __init__(self) -> None:
            self.record: dict[str, Any] = {"puts": [], "calls": []}
            boxes.append(self.record)

        async def put(self, tar: Path) -> None:
            import tarfile

            with tarfile.open(tar) as t:
                # the copy of the repo is the same commit but a new copy each time (git writes times in it): its file names count, not its bytes
                self.record["puts"].append(sorted((m.name, m.mode, b"" if m.name.startswith("repo") else t.extractfile(m).read() if m.isfile() else b"") for m in t.getmembers()))

        async def call(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            self.record["calls"].append((op, json.dumps(args, sort_keys=True)))
            if op == "run":
                return {"ok": True, "exit_code": 0, "timed_out": False, "output": ""}
            return {"ok": True, "output": "3\n"}

        async def take(self) -> Any:
            import io
            import tarfile

            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as t:
                for name, body in (("stdout.txt", b"3\n"), ("stderr.txt", b""), ("seconds.txt", b"0.100\n")):
                    info = tarfile.TarInfo(name)
                    info.size = len(body)
                    t.addfile(info, io.BytesIO(body))
            return lab_box.Done(0, buf.getvalue())

    @contextlib.asynccontextmanager
    async def opener(experiment: str, say: Any = None, check: bool = True):
        yield FakeBox()

    monkeypatch.setattr(lab_box.Box, "open", opener)
    h = Harness(tmp_path, loops=(), defaults={})
    own = {"time_limit_s": 30, "score": "echo 3"}

    async def go(command: str) -> dict[str, Any]:
        async with lab_files.repo_tar(h.project, "HEAD", base=tmp_path / "copies") as (tar, _full):
            return await lab_own.run_side(h.project, 1, tar, own, command, "7", tar.parent)

    a, b = run(go("echo AAAA-command")), run(go("echo BBBB-command"))
    assert a["score"] == b["score"] == 3.0 and len(boxes) == 4
    score_a, score_b = boxes[1], boxes[3]
    assert score_a == score_b
    assert "AAAA-command" not in json.dumps(score_a, default=str) and "BBBB-command" not in json.dumps(score_b, default=str)
    assert boxes[0] != boxes[2]  # the command boxes differ in the command, as they must


# -- the runner, with a scripted box ---------------------------------------------------------------------------------


class Box:
    """Stands in for `run_side`: a command is `A` or `B`; the score of a side is what the test scripts for (command, case)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []  # (command, case, score script)
        self.fail: dict[tuple[str, str], list[str]] = {}  # (command, case) -> the errors of the first tries
        self.score = {"A": 1.0, "B": 2.0}
        self.limits: list[int] = []

    async def run_side(self, project, experiment, tar, own, command, case, work, say=None) -> dict[str, Any]:
        self.calls.append((command, case, own["score"]))
        self.limits.append(own["time_limit_s"])
        errors = self.fail.get((command, case)) or []
        if errors:
            return {"exit_code": 1, "score": None, "error": errors.pop(0), "stdout": "", "stderr": "", "seconds": 0.1, "files": ["stdout.txt"]}
        return {"exit_code": 0, "score": self.score[command], "error": "", "stdout": f"{self.score[command]}\n", "stderr": "", "seconds": 0.5, "files": ["stdout.txt"]}


def build(tmp_path: Path, monkeypatch, **kw: Any) -> tuple[Harness, Box]:
    h = Harness(tmp_path, loops=("lab",), defaults={})
    h.rt.lab_clock = lambda: datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    box = Box()
    monkeypatch.setattr(lab_own, "run_side", box.run_side)
    monkeypatch.setitem(lab.RUNNERS, ("trial", "own"), lab_own.OwnTrial(copy_base=tmp_path / "copies", seed=11))

    @contextlib.asynccontextmanager
    async def tar(project, commit, say=None, *, base=None):
        yield tmp_path / "in.tar", FULL

    monkeypatch.setattr(lab_files, "repo_tar", tar)
    return h, box


def approve(h: Harness, **kw: Any) -> int:
    kw.setdefault("a", "A")
    kw.setdefault("b", "B")
    i = draft(h.engine, h.project, **kw)
    lab.submit(h.engine, REPO, i, "owner")
    lab.approve(h.engine, REPO, i, "owner")
    return i


async def ends(h: Harness, i: int, want: tuple[str, ...] = ("counted", "stopped")) -> Any:
    await h.rt.start()
    try:
        await wait_for(lambda: lab.get_row(h.engine, i).state in want, timeout=60, interval=0.05, describe=lambda: f"experiment {i} ends")
    finally:
        await h.rt.stop()
    return lab.get_row(h.engine, i)


def test_every_side_runs_once_in_the_stored_balanced_order_and_the_trial_costs_nothing(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    i = approve(h, repeat=20, looks=[20])
    row = run(ends(h, i))
    entries = lab.ticket_list(row)["tickets"]
    assert [e["first"] for e in entries].count("a") == 10 and [e["case"] for e in entries] == [str(n) for n in range(1, 21)]
    expected = [(cmd, e["case"]) for e in entries for cmd in (("A", "B") if e["first"] == "a" else ("B", "A"))]
    assert [(c, case) for c, case, _ in box.calls] == expected
    assert {s for _c, _case, s in box.calls} == {'cat "$OUT/stdout.txt"'} and set(box.limits) == {30}
    assert row.verdict == "clear" and json.loads(row.result_json)["n"] == 20
    summary = lab_budget.summary(h.engine, row)
    assert summary["budget"]["spent_usd"] == 0 and {j["status"] for j in summary["jobs"]["items"]} == {"done"}
    assert lab.ticket_seed(row) == 11  # the order is stored with the seed it came from


def test_a_side_that_fails_once_is_tried_again_and_a_case_that_fails_twice_is_left_out_with_its_reason(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    box.fail[("A", "2")] = ["the command exited with code 1"]
    box.fail[("B", "4")] = ["the command ran out of time (30 s)", "the score script printed nothing: it must print one number"]
    i = approve(h, repeat=20, looks=[20])
    row = run(ends(h, i))
    jobs = {j.key: j.status for j in lab_budget.jobs_of(h.engine, i)}
    assert jobs["t2:a:1"] == "failed" and jobs["t2:a:2"] == "done"
    assert jobs["t4:b:1"] == "failed" and jobs["t4:b:2"] == "failed" and "t4:b:3" not in jobs
    res = json.loads(row.result_json)
    assert res["n"] == 19 and [x["ticket"] for x in res["left_out"]] == [4]
    assert res["left_out"][0]["reason"] == "command B failed twice: the score script printed nothing: it must print one number"
    again = lab_own.ended_facts(h.engine, row, lab_budget.jobs_of(h.engine, i))
    assert [r["left_out"] is None for r in again["ticket_rows"]].count(False) == 1
    assert next(r for r in again["ticket_rows"] if r["ticket"] == 4)["title"] == "4"


def test_more_than_one_case_in_five_left_out_stops_the_trial(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    for case in ("1", "2", "3"):
        box.fail[("A", case)] = ["the command exited with code 1"] * 2
    i = approve(h, repeat=10)
    row = run(ends(h, i))
    assert row.state == "stopped" and "3 of 10 cases were left out" in row.stop_reason and "more than 1 in 5" in row.stop_reason


def test_the_score_script_and_the_commands_that_run_are_the_approved_ones(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    i = approve(h, score="echo 5", a="A", b="B")
    refused(409, lab.edit, h.engine, REPO, i, {"own": own_body(score="echo 6")["own"]}, "owner", None, pin)
    run(ends(h, i))
    assert {s for _c, _case, s in box.calls} == {"echo 5"} and {c for c, _case, _s in box.calls} == {"A", "B"}


def test_no_usage_limit_stops_a_test_that_calls_no_model_and_it_does_not_end_one(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    until = datetime.now(timezone.utc) + timedelta(hours=3)
    h.rt.usage_limit.hit(until)
    i = approve(h)
    row = run(ends(h, i))
    assert row.state == "counted" and h.rt.usage_limit.until is not None and h.rt.usage_limit.active()  # still in effect


def test_while_docker_is_down_the_experiment_is_paused_with_its_own_code_and_goes_on_by_itself(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    up = {"ok": False}

    async def status() -> tuple[str, str]:
        return ("ok", "Docker 29") if up["ok"] else ("not_running", "Cannot connect to the Docker daemon")

    monkeypatch.setattr(lab_box, "status", status)
    i = approve(h)

    async def go() -> Any:
        await h.rt.start()
        try:
            await wait_for(lambda: lab.get_row(h.engine, i).state == "paused", timeout=30, interval=0.05, describe=lambda: "paused")
            paused = lab.get_row(h.engine, i)
            assert box.calls == [] and lab_budget.jobs_of(h.engine, i)[0].status == "open"
            up["ok"] = True
            await wait_for(lambda: lab.get_row(h.engine, i).state == "counted", timeout=60, interval=0.05, describe=lambda: "counted")
            return paused
        finally:
            await h.rt.stop()

    paused = run(go())
    assert paused.pause_code == "docker" and "Docker is not ready" in paused.pause_reason and "start Docker" in paused.pause_reason


def test_a_box_that_cannot_be_made_while_docker_is_gone_gives_the_job_back_and_uses_no_try(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    state = {"ok": True, "broke": 1}
    real = box.run_side

    async def flaky(*args: Any, **kw: Any) -> dict[str, Any]:
        if state["broke"]:
            state["broke"] = 0
            state["ok"] = False
            raise lab_box.BoxError("the box could not be created")
        return await real(*args, **kw)

    async def status() -> tuple[str, str]:
        return ("ok", "Docker") if state["ok"] else ("not_running", "gone")

    monkeypatch.setattr(lab_own, "run_side", flaky)
    monkeypatch.setattr(lab_box, "status", status)

    async def go() -> None:
        i = approve(h, repeat=10)
        await h.rt.start()
        try:
            await wait_for(lambda: lab.get_row(h.engine, i).state == "paused", timeout=30, interval=0.05, describe=lambda: "paused")
            assert [j.status for j in lab_budget.jobs_of(h.engine, i)] == ["open"]  # given back, not failed
            state["ok"] = True
            await wait_for(lambda: lab.get_row(h.engine, i).state == "counted", timeout=60, interval=0.05, describe=lambda: "counted")
            assert all(j.status == "done" and j.key.endswith(":1") for j in lab_budget.jobs_of(h.engine, i))  # no try was used
        finally:
            await h.rt.stop()

    run(go())


def test_a_box_that_fails_while_docker_is_fine_is_an_error_of_the_side(tmp_path, monkeypatch) -> None:
    h, _box = build(tmp_path, monkeypatch)

    async def broken(*args: Any, **kw: Any) -> dict[str, Any]:
        raise lab_box.BoxError("the box did not start")

    async def status() -> tuple[str, str]:
        return "ok", "Docker"

    monkeypatch.setattr(lab_own, "run_side", broken)
    monkeypatch.setattr(lab_box, "status", status)
    i = approve(h, repeat=10)
    row = run(ends(h, i))
    assert row.state == "stopped" and "the box failed: the box did not start" in lab_budget.jobs_of(h.engine, i)[0].error


def test_a_ended_case_shows_both_sides_and_the_page_facts_have_no_file_match(tmp_path, monkeypatch) -> None:
    h, box = build(tmp_path, monkeypatch)
    box.fail[("A", "3")] = ["the command exited with code 1"] * 2
    i = approve(h, repeat=20, looks=[20])
    row = run(ends(h, i))
    jobs = lab_budget.jobs_of(h.engine, i)
    case = lab_own.ticket_case(row, jobs, 1)
    assert case["case"] == "1" and case["first"] in ("a", "b") and case["left_out"] is None
    assert case["a"] == {"exit_code": 0, "score": 1.0, "error": "", "stdout": "1.0\n", "stderr": "", "seconds": 0.5, "files": ["stdout.txt"]}
    assert lab_own.ticket_case(row, jobs, 3)["left_out"].startswith("command A failed twice") and lab_own.ticket_case(row, jobs, 3)["a"]["error"]
    assert "not in experiment" in refused(404, lab_own.ticket_case, row, jobs, 99)
    facts = lab_trial.extras(h.project, h.engine, row)
    assert facts["measure"] == {"id": "score", "name": "Score", "unit": "points", "direction": "higher"} and facts["limit_note"] == lab_own.LIMIT_NOTE
    assert facts["progress"]["counted"] == 19 and facts["sides"] is None and facts["estimate"] is None
    rows = facts["ticket_rows"]
    assert len(rows) == 20 and rows[0] == {"ticket": 1, "title": "1", "a": 1.0, "b": 2.0, "outcome": "better", "left_out": None}
    assert lab_trial.measure_ref(row)["unit"] == "points"
    assert "mean_file_match" not in json.dumps(json.loads(row.result_json)["sides"])


def test_an_own_trial_is_left_out_of_the_bench_counts_of_old_tickets(engine, monkeypatch) -> None:
    monkeypatch.setitem(lab.RUNNERS, ("trial", "own"), lab_own.OwnTrial())
    i = make(engine)
    lab.submit(engine, REPO, i, "owner")
    lab.approve(engine, REPO, i, "owner")
    lab.set_tickets(engine, i, list(range(1, 11)), seed=1, extra={n: {"case": str(n), "first": "a"} for n in range(1, 11)})
    assert lab.ticket_uses(engine, REPO) == {} and lab.excluded_tickets(engine, lab.get_row(engine, i)) == set()


# -- the routes ------------------------------------------------------------------------------------------------------


@pytest.fixture
def pinned(monkeypatch) -> None:
    monkeypatch.setattr(lab_files, "_commit_of", lambda root, commit: FULL)


def test_the_routes_make_show_and_edit_an_own_draft_and_the_page_facts_come_with_it(client, pinned) -> None:
    r = client.post(L, json=own_body())
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["step"] == "own" and d["tickets"] == 10 and d["main_measure"] == "score" and d["own"]["commit"] == FULL and d["own"]["checked"] == []
    assert d["measure"] == {"id": "score", "name": "Score", "unit": "points", "direction": "higher"} and d["sides"] is None and d["budget_usd"] == 0
    assert client.get(f"{L}/{d['id']}").json()["own"]["score"] == 'cat "$OUT/stdout.txt"'
    bad = client.post(L, json=own_body(own={"checked": ["x"]}))
    assert bad.status_code == 422 and bad.json()["detail"].startswith("error: ") and bad.json()["reason"] == "lab_refused"
    patched = client.patch(f"{L}/{d['id']}", json={"own": own_body(repeat=12)["own"]})
    assert patched.status_code == 200 and patched.json()["tickets"] == 12


def test_check_is_for_a_person_for_an_own_draft_and_gives_both_outputs_and_no_verdict(client, pinned, monkeypatch) -> None:
    seen: list[int] = []
    side = {"exit_code": 0, "score": 1.0, "error": "", "stdout": "1\n", "stderr": "", "seconds": 0.2, "files": ["stdout.txt"]}

    async def fake(project, engine, row, **kw):
        seen.append(row.id)
        return {"id": row.id, "case": "check", "first": "b", "excluded": False, "a": side, "b": {**side, "score": 2.0}}

    monkeypatch.setattr(lab_own, "check_case", fake)
    i = client.post(L, json=own_body()).json()["id"]
    r = client.post(f"{L}/{i}/check", headers=AGENT)
    assert r.status_code == 403 and r.json()["reason"] == "agent_refused" and seen == []
    r = client.post(f"{L}/{i}/check")
    assert r.status_code == 200 and r.json() == {"id": i, "case": "check", "first": "b", "excluded": False, "a": side, "b": {**side, "score": 2.0}}
    assert "verdict" not in r.json() and seen == [i]
    planner = client.post(L, json={**yaml.safe_load(lab.TEMPLATE)}).json()["id"]
    r = client.post(f"{L}/{planner}/check")
    assert r.status_code == 409 and "not a bring-your-own test" in r.json()["detail"]
    assert client.post(f"{L}/999/check").status_code == 404


def test_check_says_when_docker_is_not_there_and_when_something_else_runs(client, pinned, monkeypatch) -> None:
    i = client.post(L, json=own_body()).json()["id"]

    async def no_docker(*args, **kw):
        raise lab_box.DockerNotRunning()

    async def status():
        return "not_running", "no daemon"

    monkeypatch.setattr(lab_own, "check_case", no_docker)
    monkeypatch.setattr(lab_box, "status", status)
    r = client.post(f"{L}/{i}/check")
    assert r.status_code == 503 and r.json()["reason"] == "docker" and r.json()["detail"].startswith("error: ")
    lab_own._checking.add("another repo")
    try:
        r = client.post(f"{L}/{i}/check")
        assert r.status_code == 409 and "another check is running" in r.json()["detail"]
    finally:
        lab_own._checking.discard("another repo")


def test_while_a_check_runs_the_loop_waits(tmp_path, monkeypatch) -> None:
    h, _box = build(tmp_path, monkeypatch)
    i = approve(h)
    lab_own._checking.add("a repo")
    try:
        gate = lab_loop.may_start(h.rt, lab.get_row(h.engine, i), 0.0)
        assert not gate.ok and gate.code == "experiment" and "check" in gate.reason
    finally:
        lab_own._checking.discard("a repo")
    assert lab_loop.may_start(h.rt, lab.get_row(h.engine, i), 0.0).ok


# -- the column -------------------------------------------------------------------------------------------------------


def test_the_column_goes_and_comes_back_and_an_old_experiment_keeps_its_plan_hash(tmp_path) -> None:
    """Upgrade, downgrade, upgrade on a copy of the schema: `create_tables` adds `own_json` to a file that lacks it (`ensure_columns`),
    and the column can be dropped again (the rollback) without touching any other column."""
    e = make_engine(tmp_path / "old.db")
    create_tables(e)
    i = lab.create(e, REPO, {"question": "Does it?", "background": "none", "h1": "x", "h0": "y"}, "owner").id
    hash_before = lab.plan_hash(lab.get_row(e, i))
    with e.begin() as c:  # the downgrade: the schema before #1465
        c.exec_driver_sql("ALTER TABLE lab_experiments DROP COLUMN own_json")
        names = [r[1] for r in c.exec_driver_sql('PRAGMA table_info("lab_experiments")')]
    assert "own_json" not in names and "plan_hash" in names
    create_tables(e)  # the upgrade
    with e.begin() as c:
        assert dict((r[1], r[4]) for r in c.exec_driver_sql('PRAGMA table_info("lab_experiments")'))["own_json"] == "'null'"
    row = lab.get_row(e, i)
    assert row.own_json == "null" and lab.plan_hash(row) == hash_before and lab.view(row)["own"] is None
    own = lab.get_row(e, lab.create(e, REPO, own_body(), "owner", None, pin).id)
    assert json.loads(own.own_json)["commit"] == FULL
    e.dispose()


def test_the_case_route_gives_both_commands_of_a_case_in_the_shape_of_the_contract(client, pinned, monkeypatch) -> None:
    i = client.post(L, json=own_body()).json()["id"]
    assert client.get(f"{L}/{i}/tickets/1").status_code == 409  # before the end nothing is shown
    with Session(ctx_of(client).engine) as s:
        row = s.get(LabExperimentRow, i)
        row.state = "counted"
        s.add(row)
        s.commit()
    side = {"exit_code": 0, "score": 4.1, "error": "", "stdout": "x\n", "stderr": "", "seconds": 4.1, "files": ["stdout.txt"]}
    monkeypatch.setattr(lab_own, "ticket_case", lambda row, jobs, ticket: {"ticket": ticket, "case": "1", "first": "a", "left_out": None, "a": side, "b": None})
    r = client.get(f"{L}/{i}/tickets/1")
    assert r.status_code == 200
    body = r.json()
    assert body["case"] == "1" and body["first"] == "a" and body["b"] is None
    assert {k: body["a"][k] for k in side} == side
