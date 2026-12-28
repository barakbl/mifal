"""The bring-your-own test on a real Docker container (#1465). Skipped, with the reason, where Docker is missing, not running, or the
image is not pulled; with MIFAL_REQUIRE_DOCKER=1 (the `lab-box` job in CI) each of those is a failure. No test needs a model."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness, wait_for
from lab_helpers import REPO
from lab_own_helpers import SCORE, approved, draft, own_body
from timing import StillClock

from mifal import features, lab, lab_box, lab_budget, lab_files, lab_own
from mifal.home import Home, home_dir
from mifal.runtime import lab_loop

pytestmark = pytest.mark.timeout(600)


def _problem() -> str | None:
    state, detail = asyncio.run(lab_box.status())
    if state != "ok":
        return f"Docker is {state.replace('_', ' ')}: {detail}"
    image = asyncio.run(lab_box.run_docker("image", "inspect", "--format", "{{.Id}}", lab_box.IMAGE))
    if image.code != 0:
        return f"the box image is not pulled: run `{lab_box.PULL_COMMAND}`"
    return None


@pytest.fixture(scope="module", autouse=True)
def docker() -> None:
    problem = _problem()
    if problem is None:
        return
    if os.environ.get("MIFAL_REQUIRE_DOCKER") == "1":
        pytest.fail(problem)
    pytest.skip(problem)


@pytest.fixture(autouse=True)
def still(monkeypatch) -> StillClock:
    clock = StillClock()
    monkeypatch.setattr(lab_loop, "asyncio", clock.asyncio())
    clock.go()
    return clock


@pytest.fixture(autouse=True)
def lab_on() -> None:
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def make(tmp_path: Path, monkeypatch, seed: int = 7) -> Harness:
    h = Harness(tmp_path, loops=("lab",), defaults={})
    monkeypatch.setitem(lab.RUNNERS, ("trial", "own"), lab_own.OwnTrial(copy_base=tmp_path / "copies", seed=seed))
    return h


async def one_side(h: Harness, command: str, score: str = SCORE, case: str = "1", **own: Any) -> dict[str, Any]:
    """One side of one case, run by `run_side` itself."""
    base = {"time_limit_s": 30, "score": score, **own}
    async with lab_files.repo_tar(h.project, "HEAD", base=h.tmp / "copies") as (tar, _full):
        return await lab_own.run_side(h.project, 1, tar, base, command, case, tar.parent)


def test_one_side_gives_its_output_and_its_score(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    out = run(one_side(h, "echo 41; echo oops >&2"))
    assert out["error"] == "" and out["score"] == 41.0 and out["exit_code"] == 0
    assert out["stdout"] == "41\n" and out["stderr"] == "oops\n"
    assert set(out["files"]) == {"stdout.txt", "stderr.txt", "seconds.txt"}
    assert lab_box.lab_ids is not None and run(lab_box.lab_ids()) == []


# -- a Trial from approval to its verdict ----------------------------------------------------------------------------


def trial(h: Harness, **kw: Any) -> int:
    return approved(h.engine, h.project, **kw)


async def finish(h: Harness, i: int, want: tuple[str, ...] = ("counted",)) -> Any:
    await h.rt.start()
    try:
        await wait_for(lambda: lab.get_row(h.engine, i).state in want, timeout=400, interval=0.1, describe=lambda: f"experiment {i} ends")
    finally:
        await h.rt.stop()
    return lab.get_row(h.engine, i)


def result_of(row: Any) -> dict[str, Any]:
    return json.loads(row.result_json)


def test_a_trial_where_b_is_really_better_is_clear_and_costs_nothing(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    i = trial(h, a="echo 1", b="echo 2")
    row = run(finish(h, i))
    res = result_of(row)
    assert row.verdict == "clear" and res["n"] == 10 and res["mean_difference"] == 1.0
    assert res["counts"]["b_better"] == 10 and res["sides"]["a"]["mean_measure"] == 1.0 and res["sides"]["b"]["mean_measure"] == 2.0
    assert lab_budget.summary(h.engine, row)["budget"]["spent_usd"] == 0
    entries = lab.ticket_list(row)["tickets"]
    assert {e["first"] for e in entries} == {"a", "b"} and [e["case"] for e in entries] == [str(n) for n in range(1, 11)]
    assert run(lab_box.lab_ids()) == []


def test_the_same_command_on_both_sides_is_no_difference(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    i = trial(h, a="echo 5", b="echo 5")
    row = run(finish(h, i))
    assert row.verdict == "no_difference_seen" and result_of(row)["counts"]["equal"] == 10


def test_a_lower_score_is_better_when_the_plan_says_so(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    i = trial(h, a="echo 2", b="echo 1", better="lower")
    row = run(finish(h, i))
    res = result_of(row)
    assert row.verdict == "clear" and res["counts"]["b_better"] == 10 and res["mean_difference"] == -1.0
    assert res["sides"]["a"]["mean_measure"] == 2.0 and res["sides"]["b"]["mean_measure"] == 1.0


def test_a_case_that_fails_twice_is_left_out_with_its_reason_and_the_others_count(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    i = trial(h, a="echo 1", b='[ "$CASE" = 3 ] && exit 4; echo 2', repeat=12, looks=[10])  # the look at 10 counted cases ends it: clear
    row = run(finish(h, i))
    res = result_of(row)
    assert res["n"] == 10 and [(x["ticket"], "exited with code 4" in x["reason"]) for x in res["left_out"]] == [(3, True)]
    assert "command B failed twice" in res["left_out"][0]["reason"]
    keys = [j.key for j in lab_budget.jobs_of(h.engine, i)]
    assert "t3:b:1" in keys and "t3:b:2" in keys and "t3:b:3" not in keys  # tried once more, then left out
    assert row.verdict is not None


def test_more_than_one_case_in_five_left_out_stops_the_trial(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    i = trial(h, a="echo 1", b='[ "$CASE" -le 3 ] && exit 4; echo 2', repeat=10)
    row = run(finish(h, i, ("stopped", "counted")))
    assert row.state == "stopped" and "more than 1 in 5" in row.stop_reason


# -- what one side can do ----------------------------------------------------------------------------------------------


def side(tmp_path, monkeypatch, command: str, **kw: Any) -> dict[str, Any]:
    return run(one_side(make(tmp_path, monkeypatch), command, **kw))


@pytest.mark.parametrize("command, why", [
    ("echo partial; exit 3", "the command exited with code 3"),
    ("echo started; sleep 60", "ran out of time (1 s)"),
])
def test_a_command_that_fails_or_hangs_is_an_error_with_its_reason(tmp_path, monkeypatch, command, why) -> None:
    out = side(tmp_path, monkeypatch, command, time_limit_s=1)
    assert why in out["error"] and out["score"] is None
    assert run(lab_box.lab_ids()) == []  # the box that held the hanging command is gone


def test_a_command_that_prints_megabytes_still_scores_and_one_over_the_limit_is_an_error(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    few = run(one_side(h, "head -c 3000000 /dev/zero | tr '\\0' x", score='wc -c < "$OUT/stdout.txt"'))
    assert few["error"] == "" and few["score"] == 3000000.0 and len(few["stdout"]) <= lab_own.TAIL + 20
    many = run(one_side(h, "head -c 60000000 /dev/zero | tr '\\0' x", score='wc -c < "$OUT/stdout.txt"'))
    assert many["score"] is None and "stdout.txt was left out" in many["error"]


def test_a_command_that_writes_more_than_200_files_is_an_error_and_the_case_is_left_out(tmp_path, monkeypatch) -> None:
    many = 'for n in $(seq 1 250); do echo x > "$OUT/f$n.txt"; done; echo 1'
    h = make(tmp_path, monkeypatch)
    out = run(one_side(h, many))
    assert out["score"] is None and "was not taken whole" in out["error"]
    i = trial(h, a="echo 1", b=f'[ "$CASE" = 3 ] && {{ {many}; exit 0; }}; echo 2', repeat=12, looks=[10])
    res = result_of(run(finish(h, i)))
    assert [x["ticket"] for x in res["left_out"]] == [3] and "was not taken whole" in res["left_out"][0]["reason"] and res["n"] == 10


def test_a_command_that_leaves_processes_behind_is_ended_and_no_box_is_left(tmp_path, monkeypatch) -> None:
    out = side(tmp_path, monkeypatch, "(sleep 600 &) ; nohup sleep 601 >/dev/null 2>&1 & echo 7")
    assert out["error"] == "" and out["score"] == 7.0
    assert run(lab_box.lab_ids()) == []


@pytest.mark.parametrize("script, why", [
    ("true", "printed nothing"),
    ("echo hello", "is not one number"),
    ("echo 1 2", "printed 2 numbers"),
    ("echo nan", "is not one number"),
    ("echo 1; exit 2", "exited with code 2"),
    ("echo 1; echo 2", "printed 2 numbers"),
])
def test_a_score_that_is_not_one_number_is_an_error(tmp_path, monkeypatch, script, why) -> None:
    out = side(tmp_path, monkeypatch, "echo 1", score=script)
    assert why in out["error"] and out["score"] is None


def test_the_score_script_cannot_find_out_which_side_it_scores(tmp_path, monkeypatch) -> None:
    """The score is a checksum of everything the script can see that does not come from the command's own output: its environment,
    its arguments, its folder and the files of the box. Two different commands give the same number."""
    probe = (
        "{ env | grep -v '^HOSTNAME=' | sort; echo \"args: $#: $@\"; pwd; echo \"$0\"; "
        "find /work -not -path '/work/repo/*' -not -name seconds.txt | sort; ls -aR /work/out | grep -v seconds.txt; "
        "cat /proc/self/cmdline | tr '\\0' ' '; ps -eo args | sort; cat /proc/1/cmdline | tr '\\0' ' '; } 2>&1 | cksum | cut -d' ' -f1"
    )
    h = make(tmp_path, monkeypatch)
    scores = [run(one_side(h, command, score=probe))["score"] for command in ("echo 1", "echo 22; echo side-b >&2", "echo 1")]
    assert scores[0] is not None and scores[0] == scores[1] == scores[2]


# -- `mifal lab check` ----------------------------------------------------------------------------------------------


def test_check_runs_the_template_on_both_sides_and_gives_no_verdict(tmp_path, monkeypatch) -> None:
    import yaml

    h = make(tmp_path, monkeypatch)
    i = lab.create(h.engine, REPO, yaml.safe_load(lab.template_own()), "owner", None, lab_own.commit_pin(h.project)).id
    got = run(lab_own.check_case(h.project, h.engine, lab.get_row(h.engine, i), base=h.tmp / "copies", seed=1))
    assert got["case"] == "check" and got["excluded"] is False and "verdict" not in got and got["first"] in ("a", "b")
    assert got["a"]["error"] == got["b"]["error"] == "" and got["a"]["score"] > got["b"]["score"]
    row = lab.get_row(h.engine, i)
    assert row.tickets == 20 and json.loads(row.own_json)["checked"] == []  # an extra case: nothing is used up


def test_check_of_a_list_excludes_the_case_it_tried_and_reuses_it_the_second_time(tmp_path, monkeypatch) -> None:
    h = make(tmp_path, monkeypatch)
    names = [f"n{k}" for k in range(1, 12)]
    i = draft(h.engine, h.project, a='echo "${CASE#n}"', b='echo "$(( ${CASE#n} + 1 ))"', repeat=names, score=SCORE)
    first = run(lab_own.check_case(h.project, h.engine, lab.get_row(h.engine, i), base=h.tmp / "copies", seed=2))
    assert first["case"] == "n1" and first["excluded"] is True and (first["a"]["score"], first["b"]["score"]) == (1.0, 2.0)
    row = lab.get_row(h.engine, i)
    assert json.loads(row.own_json)["checked"] == ["n1"] and row.tickets == 10
    second = run(lab_own.check_case(h.project, h.engine, row, base=h.tmp / "copies", seed=3))
    assert second["case"] == "n1" and lab.get_row(h.engine, i).tickets == 10  # no second case is used up


def test_the_search_example_of_the_guide_runs_and_counts_files(tmp_path, monkeypatch) -> None:
    """The second example of docs/lab.md: two search commands, the score is the number of lines they print (`|| true` keeps a search
    that finds nothing from being an error)."""
    h = make(tmp_path, monkeypatch)
    exact = run(one_side(h, 'grep -rlw "$CASE" . --exclude-dir=.git || true', score='wc -l < "$OUT/stdout.txt"', case="demo"))
    blind = run(one_side(h, 'grep -rliw "$CASE" . --exclude-dir=.git || true', score='wc -l < "$OUT/stdout.txt"', case="DEMO"))
    nothing = run(one_side(h, 'grep -rlw "$CASE" . --exclude-dir=.git || true', score='wc -l < "$OUT/stdout.txt"', case="no-such-word"))
    assert (exact["error"], exact["score"]) == ("", 1.0) and (blind["error"], blind["score"]) == ("", 1.0) and (nothing["error"], nothing["score"]) == ("", 0.0)
    plain = run(one_side(h, 'grep -rlw "$CASE" . --exclude-dir=.git', score='wc -l < "$OUT/stdout.txt"', case="no-such-word"))
    assert plain["score"] is None and "exited with code 1" in plain["error"]  # without `|| true` a search that finds nothing is an error
