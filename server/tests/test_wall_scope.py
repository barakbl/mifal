"""Where the wall also stands (#1472): every start of repo code wraps with it, the engine-level callers (merge stage,
umbrella checks, stack tests) enter it, a refused wall stops them, the cleanup of a step survives a failing wall leave."""

from __future__ import annotations

import asyncio
import dataclasses
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import Harness
from test_wall import policy

from mifal import merge_stage, phone_audit, service
from mifal.runtime import contract_node, fix_proof, net_node, port_blocks, wall, wall_scope, wall_watch

CANNOT = wall.Status(False, "sandbox-exec", "sandbox-exec is installed but the wall did not start: test reason", "run it elsewhere")


@pytest.fixture(autouse=True)
def _no_watcher_left():
    yield
    wall_watch.watcher.stop()


class Recorder:
    """Stands in for `wall.wrapped`: remembers what was asked and starts the program as it is."""

    def __init__(self) -> None:
        self.asked: list[list[str]] = []

    def __call__(self, argv):
        self.asked.append(list(argv))
        return list(argv)


@pytest.fixture
def asked(monkeypatch) -> Recorder:
    rec = Recorder()
    monkeypatch.setattr(wall, "wrapped", rec)
    return rec


def ran(rec: Recorder, word: str) -> bool:
    return any(word in " ".join(a) for a in rec.asked)


def test_the_port_of_the_running_server_is_closed_too(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert 9000 not in wall.default_ports(home, {})
    service.write_server_file(home, host="127.0.0.1", port=9000, how="test")  # `mifal serve --port 9000`
    assert 9000 in wall.default_ports(home, {})
    assert {8765, 8443} <= set(wall.default_ports(home, {}))


def test_the_proof_of_a_fix_runs_the_coders_tests_in_the_wall(tmp_path, asked):
    code = asyncio.run(fix_proof.run_shell("echo fix-proof-marker", tmp_path, dict(os.environ), 30))
    assert code == 0 and ran(asked, "fix-proof-marker")


def test_the_install_command_runs_in_the_wall_and_a_failed_one_gets_the_blocked_line(tmp_path, asked, monkeypatch):
    from mifal import explorer

    code, out, error = asyncio.run(explorer.run_install("echo install-marker", tmp_path, dict(os.environ), 30))
    assert code == 0 and error is None and "install-marker" in out and ran(asked, "install-marker")
    fake = SimpleNamespace(blocked=lambda: 0)

    async def after(w, before, failed, polls=0):
        return "BLOCKED-ON-PURPOSE" if failed and w is fake else ""

    monkeypatch.setattr(wall, "current", lambda: fake)
    monkeypatch.setattr(wall, "note_after", after)
    code, out, error = asyncio.run(explorer.run_install("exit 3", tmp_path, dict(os.environ), 30))
    assert code == 3 and out.rstrip().endswith("BLOCKED-ON-PURPOSE")
    code, out, error = asyncio.run(explorer.run_install("echo fine", tmp_path, dict(os.environ), 30))
    assert code == 0 and "BLOCKED-ON-PURPOSE" not in out


def test_the_harness_of_the_net_check_runs_in_the_wall(tmp_path, asked):
    code, out = asyncio.run(net_node.run_harness("echo net-harness-marker", tmp_path, []))
    assert code == 0 and "net-harness-marker" in out and ran(asked, "net-harness-marker")


def test_the_app_of_the_contract_check_starts_in_the_wall(tmp_path, asked):
    async def main():
        async with contract_node.open_client({"command": "exit 3", "ready_timeout_s": 5}, tmp_path):
            pass

    with pytest.raises(contract_node.AppNotStarted):
        asyncio.run(main())
    assert ran(asked, "exit 3")


def test_the_phone_audit_and_the_mutation_runs_start_in_the_wall(tmp_path, asked):
    from mifal import net_mutant_run

    assert phone_audit.run_group([sys.executable, "-c", "print('phone-marker')"], tmp_path, dict(os.environ), 30).returncode == 0
    assert net_mutant_run.subprocess_runner([sys.executable, "-c", "print('mutant-marker')"], tmp_path, 30) == 0
    assert ran(asked, "phone-marker") and ran(asked, "mutant-marker")


@pytest.mark.parametrize("module", ["net_proc.py"])
def test_the_other_places_that_start_repo_code_use_the_wall(module):
    src = (Path(__file__).parent.parent / "src" / "mifal" / module).read_text()
    assert "wall.wrapped(" in src


# ---- entering the wall outside a step ---------------------------------------------------------------------------------------


def runtime_of(tmp_path: Path, monkeypatch, mode: str, fake: bool = False):
    project = SimpleNamespace(home=tmp_path / "mifal-home", root=tmp_path)
    monkeypatch.setattr("mifal.settings.load_settings", lambda p: SimpleNamespace(agent_wall=mode))
    return SimpleNamespace(project=project, ports=SimpleNamespace(fake=fake))


def test_off_and_a_fake_run_have_no_wall_and_a_wall_that_cannot_start_is_refused_when_on(tmp_path, monkeypatch):
    monkeypatch.delenv(wall.FAKE_VAR, raising=False)
    monkeypatch.setattr(wall, "check", lambda **_: CANNOT)

    async def inside(rt):
        async with wall_scope.around_runtime(rt, "t") as w:
            return w, wall.current()

    assert asyncio.run(inside(runtime_of(tmp_path, monkeypatch, "off"))) == (None, None)
    assert asyncio.run(inside(runtime_of(tmp_path, monkeypatch, "on", fake=True))) == (None, None)
    warned: list[str] = []

    async def report():
        async with wall_scope.around_runtime(runtime_of(tmp_path, monkeypatch, "report"), "t", warn=warned.append) as w:
            return w

    assert asyncio.run(report()) is None and "test reason" in warned[0]  # report: runs, says so
    with pytest.raises(wall_scope.WallRefused) as err:
        asyncio.run(inside(runtime_of(tmp_path, monkeypatch, "on")))
    assert str(err.value).startswith("error: the step did not run") and "test reason" in str(err.value) and " next: " in str(err.value)


def test_a_wall_that_starts_is_the_current_wall_inside_and_gone_after(tmp_path, monkeypatch):
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "ok", None, False, "/usr/bin/bwrap"))  # no counter needed
    monkeypatch.setattr(wall_watch, "GRACE_S", 0.0)
    rt = runtime_of(tmp_path, monkeypatch, "on")

    async def main():
        async with wall_scope.around_runtime(rt, "umbrella-7") as w:
            assert w is not None and wall.current() is w and w.dir == rt.project.home / "wall" / f"umbrella-7-{w.policy.tag}"
            assert w.policy.tag in wall_watch.watcher._steps
            tag = w.policy.tag
        assert wall.current() is None and tag not in wall_watch.watcher._steps

    asyncio.run(main())


def test_leaving_a_wall_forgets_it_even_when_cancelled_in_the_grace_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(wall_watch, "GRACE_S", 60.0)
    w = wall.Wall(policy(tmp_path), tmp_path / "wall")
    w.write()
    wall_watch.watcher.register(w)

    async def main():
        task = asyncio.ensure_future(wall_scope.leave(w))
        await asyncio.sleep(0)  # the task runs up to its sleep
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert w.policy.tag not in wall_watch.watcher._steps


def test_the_merge_stage_runs_in_the_wall_and_fails_as_an_error_when_it_cannot_start(tmp_path, monkeypatch):
    monkeypatch.setattr("mifal.runtime.progress.finish", lambda *a, **k: None)
    monkeypatch.delenv(wall.FAKE_VAR, raising=False)
    seen: list[object] = []
    failed: list[merge_stage.StageFailed] = []

    def stage(mode: str) -> merge_stage.MergeStage:
        s = merge_stage.MergeStage.__new__(merge_stage.MergeStage)
        s.rt = runtime_of(tmp_path, monkeypatch, mode)
        s.project, s.req = s.rt.project, SimpleNamespace(number=5, run_seq=2)
        s._release_turn = lambda: None

        async def run_body():
            seen.append(wall.current())

        async def fail(f):
            failed.append(f)

        s._run, s._fail = run_body, fail
        return s

    monkeypatch.setattr(wall, "check", lambda **_: CANNOT)
    asyncio.run(stage("on").run())
    assert seen == [] and failed[0].category == "error" and "test reason" in failed[0].message  # not a conflict, not failing tests
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "ok", None, False, "/usr/bin/bwrap"))
    monkeypatch.setattr(wall_watch, "GRACE_S", 0.0)
    asyncio.run(stage("on").run())
    assert len(seen) == 1 and isinstance(seen[0], wall.Wall) and seen[0].mode == "on"  # the body ran inside the wall


# ---- a step whose leave of the wall fails still gives its port block back ---------------------------------------------------


def test_a_step_gives_its_port_block_back_when_leaving_the_wall_fails(tmp_path, monkeypatch):
    monkeypatch.setenv(wall.FAKE_VAR, "1")
    monkeypatch.setattr(port_blocks, "port_busy", lambda port: False)
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "ok", None, False, "/usr/bin/bwrap"))
    leased: list[port_blocks.Lease] = []
    given: list[port_blocks.Lease] = []
    real_lease, real_release = port_blocks.alease, port_blocks.arelease

    async def lease(*a, **k):
        got = await real_lease(*a, **k)
        leased.append(got)
        return got

    async def release(held):
        given.append(held)
        await real_release(held)

    async def leave(w):
        raise RuntimeError("the grace wait was cut")

    monkeypatch.setattr(port_blocks, "alease", lease)
    monkeypatch.setattr(port_blocks, "arelease", release)
    monkeypatch.setattr(wall_scope, "leave", leave)

    async def main():
        h = Harness(tmp_path, runtime_settings={"agent_wall": "on"},
                    responses=[{"match": {"role": "coder"}, "edits": [{"path": "n.txt", "content": "n\n"}]}])
        h.project = dataclasses.replace(h.project, home=tmp_path / "mifal-home")
        h.rt = h.make_runtime()
        h.issue("Fix it")
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.stop()

    asyncio.run(main())
    taken = [held for held in leased if held.env]  # a block of ports was really leased
    assert taken and all(held in given for held in taken) and all(not held.held for held in leased)


# ---- an umbrella pass tells a refused wall once, not on each pass ----------------------------------------------------------


def test_an_umbrella_pass_with_a_wall_that_cannot_start_tells_it_once_and_tells_again_after_the_wall_worked(tmp_path, monkeypatch):
    from mifal.runtime import integration

    monkeypatch.delenv(wall.FAKE_VAR, raising=False)
    told: list[str] = []
    ran_passes: list[int] = []

    async def body(rt, number):
        ran_passes.append(number)
        return "done"

    monkeypatch.setattr(integration, "state", lambda engine, number: {"phase": "subs"})
    monkeypatch.setattr(integration, "_event", lambda rt, number, message: told.append(message))
    monkeypatch.setattr(integration, "_advance", body)
    monkeypatch.setattr(wall_watch, "GRACE_S", 0.0)
    rt = runtime_of(tmp_path, monkeypatch, "on")
    rt.engine = object()

    async def passes(n: int) -> list[str]:
        return [await integration.advance(rt, 7) for _ in range(n)]

    monkeypatch.setattr(wall, "check", lambda **_: CANNOT)
    assert asyncio.run(passes(3)) == ["subs"] * 3  # nothing ran, each pass answers with the phase
    assert ran_passes == [] and len(told) == 1 and "test reason" in told[0]
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "ok", None, False, "/usr/bin/bwrap"))
    assert asyncio.run(passes(1)) == ["done"] and ran_passes == [7]
    monkeypatch.setattr(wall, "check", lambda **_: CANNOT)
    asyncio.run(passes(2))
    assert len(told) == 2  # a refusal after a working pass is news again


def _counting_wall(monkeypatch):
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "sandbox-exec", "ok", None, True, "/usr/bin/sandbox-exec"))
    monkeypatch.setattr(wall_watch.watcher, "ensure", lambda: None)
    monkeypatch.setattr(wall_watch, "GRACE_S", 0.0)


def test_two_walls_of_one_name_do_not_share_a_folder_or_a_profile(tmp_path, monkeypatch):
    _counting_wall(monkeypatch)
    home = tmp_path / "mifal-home"
    first = wall_scope.enter_sync("on", home, "12-1-01-coder")
    second = wall_scope.enter_sync("report", home, "12-1-01-coder")
    try:
        assert first is not None and second is not None and first.dir != second.dir
        assert first.profile.read_text() != second.profile.read_text()
        assert first.policy.mode == "on" and "deny" in first.profile.read_text()
    finally:
        wall_scope.leave_sync(first)
        wall_scope.leave_sync(second)


def test_a_report_wall_hands_its_count_to_the_caller_once_and_an_on_wall_does_not(tmp_path, monkeypatch):
    _counting_wall(monkeypatch)
    told: list[str] = []
    monkeypatch.setattr(wall.Wall, "counts", property(lambda self: True))  # Linux cannot count; the test stands in for macOS
    monkeypatch.setattr(wall.Wall, "blocked", lambda self: 3)
    monkeypatch.setattr(wall.Wall, "last_blocked", lambda self: "network to 8765")

    async def main(mode):
        before = len(told)
        rt = runtime_of(tmp_path, monkeypatch, mode)
        async with wall_scope.around_runtime(rt, "t", on_report=told.append):
            assert len(told) == before  # not before the block ends

    asyncio.run(main("report"))
    assert len(told) == 1 and "would block 3" in told[0]
    asyncio.run(main("on"))
    assert len(told) == 1


def test_the_wall_folder_is_gone_after_the_block(tmp_path, monkeypatch):
    _counting_wall(monkeypatch)
    seen: list = []

    async def main():
        rt = runtime_of(tmp_path, monkeypatch, "on")
        async with wall_scope.around_runtime(rt, "t") as w:
            assert w.dir.is_dir()
            seen.append(w.dir)

    asyncio.run(main())
    assert not seen[0].exists()


# ---- the Linux counter (#1578) -----------------------------------------------------------------------------------------


def _linux_wall(monkeypatch, counts: bool, why: str = ""):
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "ok", None, counts, "/usr/bin/bwrap", why))
    monkeypatch.setattr(wall, "detect", lambda: ("bwrap", "/usr/bin/bwrap"))
    monkeypatch.setattr(wall_watch.watcher, "ensure", lambda: pytest.fail("the Linux counter needs no denial-log reader"))


def test_a_linux_wall_that_counts_starts_the_counter_in_both_modes_and_leaves_without_waiting(tmp_path, monkeypatch):
    _linux_wall(monkeypatch, True)
    monkeypatch.setattr(wall_watch, "GRACE_S", 3600.0)  # a wait for the log would never end: the counter's log is complete
    home = tmp_path / "mifal-home"
    for mode in ("report", "on"):
        w = wall_scope.enter_sync(mode, home, f"n-{mode}")
        assert w is not None and w.linux_counter and w.counts and not w.log_lags
        w.log_path.write_text("tried\ta connection to port 9\ntried\treading /u/.ssh/id\n")
        assert asyncio.run(wall_scope.leave(w)) == 2
        assert (w.final_count, w.final_last) == (2, "reading /u/.ssh/id")
    again = wall_scope.enter_sync("on", home, "n-sync")
    assert again is not None and wall_scope.leave_sync(again) == 0


def test_a_linux_wall_that_cannot_count_says_why_in_report_and_blocks_without_a_number_in_on(tmp_path, monkeypatch):
    why = "the kernel 5.4.0 is too old to count (it needs Linux 5.9 or newer)"
    _linux_wall(monkeypatch, False, why)
    home = tmp_path / "mifal-home"
    warned: list[str] = []
    assert wall_scope.enter_sync("report", home, "n-report", warn=warned.append) is None  # as after #1472: no wall
    assert len(warned) == 1 and why in warned[0]
    w = wall_scope.enter_sync("on", home, "n-on")
    assert w is not None and not w.linux_counter and w.argv(["true"])[0] == "/usr/bin/bwrap"  # today's command


def test_a_counter_that_could_not_start_for_a_command_gives_no_number_not_zero(tmp_path, monkeypatch):
    _linux_wall(monkeypatch, True)
    monkeypatch.setattr(wall_watch, "GRACE_S", 0.0)
    home = tmp_path / "mifal-home"
    w = wall_scope.enter_sync("on", home, "n-failed")
    assert w is not None
    (w.dir / wall.COUNT_FAILED).write_text("seccomp refused the filter\n")
    assert w.count_failed() == "seccomp refused the filter"
    assert asyncio.run(wall_scope.leave(w)) is None and w.final_count is None and w.report_line() == ""
    again = wall_scope.enter_sync("report", home, "n-failed-sync")
    assert again is not None
    (again.dir / wall.COUNT_FAILED).write_text("x\n")
    assert wall_scope.leave_sync(again) is None
