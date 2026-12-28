"""#1480: the same tests against a second program. Two small servers in the repo: one answers, one fails; the page shows both."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness
from net_driver_repo import make_net_repo, merge_scenario

from mifal import net_harness
from mifal.net_loop import NetLoop
from mifal.schemas import NetConfig


def test_the_harness_names_its_programs(tmp_path) -> None:
    h = Harness(tmp_path)
    make_net_repo(h, targets={"python": "ok", "go": "bad"})
    found = net_harness.read_targets(h.root, NetConfig())
    assert list(found) == ["python", "go"] and found["go"].endswith("server.py bad")
    assert net_harness.read_targets(tmp_path / "nothing", NetConfig()) == {}


def test_a_passing_and_a_failing_program_are_both_shown_and_the_gauges_belong_to_the_first(tmp_path) -> None:
    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h, targets={"python": "ok", "go": "bad"})
        h.gh.add_issue("An earlier ticket", number=99)
        merge_scenario(h, 99, "a")  # a scenario already in the repo: there is something to run
        await h.rt.start()
        try:
            await h.rt.net_driver.wait_steps(0)
            s = NetLoop(h.project, h.gh, None).get(1)  # type: ignore[arg-type]
            by_name = {p.name: p for p in s.programs}
            assert list(by_name) == ["python", "go"]
            assert (by_name["python"].passed, by_name["python"].failed) == (1, 0)
            assert by_name["go"].failed == 1 and by_name["go"].passed == 0 and "a.spec.ts" in by_name["go"].reason
            assert s.measured_on == "python"  # reach and mutation were measured on the first program
            assert s.gauges.reach is not None and s.stop.state == "running"  # a failing second program blocks nothing
        finally:
            await h.rt.stop()

    asyncio.run(go())
