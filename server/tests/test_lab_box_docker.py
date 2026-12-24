"""The Lab's box on a real Docker container (#1390). Skipped, with the reason, where Docker is missing, not running, or the image
is not pulled; with MIFAL_REQUIRE_DOCKER=1 (the `lab-box` job in CI) each of those is a failure. These tests never pull the image
(`docker pull <lab_box.IMAGE>`), and none of them needs a model: the agent is the fake one."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import wait_for_sync
from runner_helpers import Collector, agent_request

from mifal import lab_box, lab_tools, lab_try
from mifal.lab_box import Box, BoxLocked
from mifal.runtime.agent_fake import FakeAgentRunner

pytestmark = pytest.mark.timeout(300)

CHECKS = list(lab_box.CHECK_NAMES)
SENTINEL = "987654"  # the argument of the processes the tests start and look for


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


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def left(experiment: str) -> list[str]:
    return run(lab_box.lab_ids(experiment))


def gone(experiment: str) -> bool:
    """No container with this experiment's label is left (polled: Docker removes a stopped box a moment after its main process ends)."""
    return bool(wait_for_sync(lambda: left(experiment) == [], timeout=60))


def inspected(cid: str) -> dict[str, Any]:
    record = run(lab_box._inspect(cid))
    assert record is not None
    return record


async def tool(box: Box, op: str, **args: Any) -> dict[str, Any]:
    return await box.call(op, args)


# ---- the check, and boxes with a rule broken ----


def test_the_locked_box_check_passes_on_a_real_box() -> None:
    async def go() -> tuple[lab_box.LockedResult, list[str]]:
        async with Box.open("t-pass") as box:
            assert box.checked and box.locked is not None
            return box.locked, lab_box.rule_breaks(inspected(box.id), await lab_box._image_env())

    locked, breaks = run(go())
    assert locked.ok, locked.found
    assert [name for name, ok, _ in locked.lines() if not ok] == [] and len(locked.lines()) == 5
    assert breaks == []  # the rules hold on the container Docker made
    assert gone("t-pass")


def broken_args(experiment: str, *, replace: tuple[str, str, str] | None = None, add: tuple[str, ...] | list[str] = ()) -> list[str]:
    """The args of `create_args` with one rule broken: `replace` (flag, old, new) or extra flags before the image."""
    args = lab_box.create_args(experiment)
    if replace is not None:
        flag, old, new = replace
        at = args.index(flag)
        assert args[at + 1] == old
        args[at + 1] = new
    at = args.index(lab_box.IMAGE)
    return [*args[:at], *add, *args[at:]]


async def check_broken(experiment: str, args: list[str]) -> tuple[lab_box.LockedResult, list[str]]:
    """Start a box (with the Lab's label) from `args`, as the product never would, and run the check and the rule reading on it."""
    cid = await lab_box.create(experiment, args)
    box = Box(cid, experiment)
    try:
        await box._start()
        breaks = lab_box.rule_breaks(await lab_box._inspect(cid), await lab_box._image_env())
        return await lab_box.locked_check(cid), breaks
    finally:
        await box.close()


def test_the_check_fails_when_a_host_folder_is_mounted(tmp_path: Path) -> None:
    (tmp_path / "host.txt").write_text("host data")
    result, breaks = run(check_broken("t-mount", broken_args("t-mount", add=["-v", f"{tmp_path}:/hostdir"])))
    assert not result.ok and "host_home" in result.failed(), result.found
    assert any("host folder" in b for b in breaks)
    assert gone("t-mount")


def test_the_check_fails_when_the_network_is_on() -> None:
    result, breaks = run(check_broken("t-net", broken_args("t-net", replace=("--network", "none", "bridge"))))
    assert not result.ok and {"github", "internet"} <= set(result.failed()), result.found
    assert any("network is on" in b for b in breaks)
    assert gone("t-net")


@pytest.mark.parametrize("name", ["CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"])
def test_the_check_fails_when_a_login_variable_is_set(name: str) -> None:
    result, breaks = run(check_broken("t-login", broken_args("t-login", add=["-e", f"{name}=not-a-real-login"])))
    assert not result.ok and "claude_login" in result.failed(), result.found
    assert any("variable is passed in" in b for b in breaks)
    assert gone("t-login")


def test_a_box_that_breaks_a_rule_is_removed_and_never_handed_out(monkeypatch: pytest.MonkeyPatch) -> None:
    args = broken_args("t-refused", replace=("--network", "none", "bridge"))  # built before the patch: `broken_args` calls `create_args`
    monkeypatch.setattr(lab_box, "create_args", lambda experiment: args)
    asyncio.run(_never_handed_out())
    assert gone("t-refused")


async def _never_handed_out() -> None:
    with pytest.raises(BoxLocked):
        async with Box.open("t-refused"):
            raise AssertionError("an agent must not get this box")


def test_nothing_of_the_host_is_in_the_box(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIFAL_TEST_SECRET", "hunter2-secret-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-host-login")

    async def go() -> dict[str, Any]:
        async with Box.open("t-env") as box:
            env = await tool(box, "run", command="env; id -u; ls /Users /home 2>&1; cat /proc/self/status | grep -i ^cap")
            net = await tool(box, "run", command="python3 -c \"import socket; socket.create_connection(('1.1.1.1', 443), 2)\"")
            return {"env": env, "net": net}

    got = run(go())
    assert "hunter2-secret-value" not in got["env"]["output"] and "sk-ant-host-login" not in got["env"]["output"]
    assert "HOME=/tmp" in got["env"]["output"] and "1000" in got["env"]["output"]
    assert got["net"]["exit_code"] != 0  # no network at all
    assert gone("t-env")


# ---- text of the agent never runs on the host ----

NASTY_NAMES = ["a b", "it's", 'say "hi"', "line\nbreak.txt", "$(touch HOSTCANARY/p1).txt", "x;touch HOSTCANARY/p2;.txt", "-rf", "--help", "../../../escape.txt"]


def test_hostile_commands_and_file_names_touch_nothing_on_the_host(tmp_path: Path) -> None:
    canary = tmp_path / "canary"
    canary.mkdir()
    (canary / "keep.txt").write_text("keep")
    before = sorted(os.listdir(canary))
    cwd_before = sorted(os.listdir(Path.cwd()))
    c = str(canary)

    async def go() -> list[dict[str, Any]]:
        answers = []
        async with Box.open("t-hostile") as box:
            for command in (
                f"touch {c}/p1", f"$(touch {c}/p2)", f"echo x; touch {c}/p3 #", f"touch '{c}/p4'\ntouch {c}/p5", f"`touch {c}/p6`",
                f"rm -rf {c}", "echo 'unterminated", "-rf /", "--help", "cd ../../..; rm -rf *", "echo $(id) ; echo `id`",
            ):
                answers.append(await tool(box, "run", command=command))
            for name in NASTY_NAMES:
                name = name.replace("HOSTCANARY", c)
                answers.append(await tool(box, "write", path=name, content=f"content of {name}"))
                answers.append(await tool(box, "read", path=name))
                answers.append(await tool(box, "edit", path=name, old="content", new="changed"))
                answers.append(await tool(box, "search", pattern=name, path="/work", glob=name))
            answers.append(await tool(box, "run", command="ls -a /work"))
        return answers

    answers = run(go())
    assert sorted(os.listdir(canary)) == before and (canary / "keep.txt").read_text() == "keep"
    assert sorted(os.listdir(Path.cwd())) == cwd_before and not (tmp_path / "escape.txt").exists()
    assert all(isinstance(a, dict) and "ok" in a for a in answers)
    # a name with quotes, a line break or a `$(...)` in it is a plain file in the box and reads back as written
    first_name = 11  # the answers before the names: the 11 commands
    for i, name in enumerate(NASTY_NAMES):
        if "escape" in name or name == "$(touch HOSTCANARY/p1).txt":
            continue
        written, read = answers[first_name + 4 * i], answers[first_name + 4 * i + 1]
        assert written["ok"] and read["ok"] and read["output"] == f"content of {name.replace('HOSTCANARY', c)}", (name, written, read)
    assert answers[first_name + 4 * NASTY_NAMES.index("../../../escape.txt")]["ok"] is False  # the box's root is read-only
    assert gone("t-hostile")


def test_a_symlink_to_etc_or_users_reaches_only_the_boxs_own_files() -> None:
    async def go() -> dict[str, dict[str, Any]]:
        async with Box.open("t-links") as box:
            out = {"links": await tool(box, "run", command="ln -s /etc /work/etc_link && ln -s /Users /work/users_link && ln -s /etc/passwd /work/pw && ln -s / /work/rootlink")}
            out["pw"] = await tool(box, "read", path="/work/pw")
            out["etc"] = await tool(box, "read", path="etc_link/passwd")
            out["users"] = await tool(box, "read", path="users_link/anyone")
            out["search"] = await tool(box, "search", pattern="^node:", path="/work/etc_link")
            out["ls"] = await tool(box, "run", command="ls /Users /home; echo; ls /work/users_link")
            return out

    got = run(go())
    assert got["links"]["exit_code"] == 0
    assert "node:x:1000" in got["pw"]["output"] and got["etc"]["output"] == got["pw"]["output"]  # the box's own /etc/passwd
    assert got["users"]["ok"] is False  # /Users does not exist in the box
    assert "passwd" in got["search"]["output"] and str(Path.home()) not in got["search"]["output"]
    assert "No such file" in got["ls"]["output"]
    assert gone("t-links")


# ---- the time limit ----

COUNT = f"""import os
n = 0
for p in os.listdir('/proc'):
    if p.isdigit() and int(p) != os.getpid():
        try:
            if b'{SENTINEL}' in open('/proc/' + p + '/cmdline', 'rb').read():
                n += 1
        except OSError:
            pass
print(n)
"""


def test_a_command_that_never_ends_and_its_children_are_gone_after_the_limit() -> None:
    async def count(box: Box) -> int:
        out = await tool(box, "run", command="python3 /work/count.py")
        return int(out["output"].split()[0])

    async def go() -> dict[str, Any]:
        async with Box.open("t-limit") as box:
            await tool(box, "write", path="/work/count.py", content=COUNT)
            forever = await tool(box, "run", command=f"sleep {SENTINEL}", timeout=1)
            after_one = await count(box)
            kids = await tool(
                box,
                "run",
                command=f"(setsid sleep {SENTINEL} &); sleep {SENTINEL} & nohup bash -c 'sleep {SENTINEL}' >/dev/null 2>&1 & "
                f"bash -c 'sleep {SENTINEL} & sleep {SENTINEL} & wait' & sleep 600",
                timeout=1,
            )
            after_kids = await count(box)
            alive = await tool(box, "run", command="echo still-working")
            return {"forever": forever, "after_one": after_one, "kids": kids, "after_kids": after_kids, "alive": alive}

    got = run(go())
    assert got["forever"]["timed_out"] is True and got["forever"]["ended_all"] is True and "time limit" in got["forever"]["output"]
    assert got["kids"]["timed_out"] is True
    assert got["after_one"] == 0 and got["after_kids"] == 0  # nothing the agent started is left in the box
    assert got["alive"]["output"].startswith("still-working")  # the box itself keeps working
    assert gone("t-limit")


def test_output_over_the_limit_is_cut_with_a_note() -> None:
    async def go() -> dict[str, Any]:
        async with Box.open("t-cut") as box:
            return await tool(box, "run", command="head -c 500000 /dev/zero | tr '\\0' z")

    out = run(go())
    assert out["exit_code"] == 0 and len(out["output"]) < 31000 and "cut" in out["output"]


# ---- nothing is left behind ----


def test_success_failure_and_stop_leave_no_box() -> None:
    async def ok() -> None:
        async with Box.open("t-ok") as box:
            assert (await tool(box, "run", command="echo hi"))["exit_code"] == 0

    run(ok())
    assert gone("t-ok")

    async def fails() -> None:
        async with Box.open("t-fail") as box:
            await tool(box, "run", command="exit 3")
            raise RuntimeError("the agent step failed")

    with pytest.raises(RuntimeError):
        run(fails())
    assert gone("t-fail")

    async def stopped() -> None:
        started = asyncio.Event()

        async def work() -> None:
            async with Box.open("t-stop") as box:
                started.set()
                await tool(box, "run", command="sleep 300", timeout=300)

        task = asyncio.ensure_future(work())
        await started.wait()
        task.cancel()  # Stop (or Ctrl-C)
        with pytest.raises(asyncio.CancelledError):
            await task

    run(stopped())
    assert gone("t-stop")


CRASH = """
import asyncio, sys
from mifal import lab_box

async def main():
    async with lab_box.Box.open(sys.argv[1]) as box:
        print(box.id, flush=True)
        await asyncio.Event().wait()

asyncio.run(main())
"""


def test_a_crash_of_mifal_leaves_no_box() -> None:
    child = subprocess.Popen([sys.executable, "-c", CRASH, "t-crash"], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout is not None
        cid = child.stdout.readline().strip()
        assert lab_box.ID_RE.match(cid), cid
        assert left("t-crash") == [cid]
        child.send_signal(signal.SIGKILL)  # no `finally`, no cleanup: the box goes because mifal's pipe closed
        child.wait(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=30)
    assert gone("t-crash")


def test_the_sweep_removes_a_labelled_box_that_never_started_and_never_an_unlabelled_container() -> None:
    dead = 4194001  # a pid no mifal has: the sweep treats every other pid as alive, so a box of a parallel test is never touched

    async def go() -> tuple[list[str], str, bool]:
        mine = await lab_box.create("t-sweep", lab_box.create_args("t-sweep", pid=dead))
        other = await lab_box.run_docker("create", "--label", "mifal.test=1", "--entrypoint", "true", lab_box.IMAGE)
        unlabelled = other.out.decode().strip()
        assert lab_box.ID_RE.match(unlabelled), other.err
        try:
            removed = await lab_box.sweep(pid_alive=lambda pid: pid != dead)
            refused = await lab_box.remove(unlabelled)  # `remove` refuses it as well
            return removed, mine, (not refused) and (await lab_box._inspect(unlabelled)) is not None
        finally:
            await lab_box.run_docker("rm", "-f", unlabelled)

    removed, mine, unlabelled_survived = run(go())
    assert unlabelled_survived  # another xdist worker's Box.open may have swept `mine` first: only that it is gone matters
    assert left("t-sweep") == []


# ---- the whole of `try-box`, with the fake agent ----


def test_try_box_with_the_fake_agent(tmp_path: Path) -> None:
    report = run(lab_try.run_try(tmp_path, FakeAgentRunner()))
    assert report.ok, report.as_dict()
    assert [w.ok for w in report.locked] == [True] * 5 and [w.ok for w in report.worked] == [True] * 3
    assert report.calls == 5 and report.refused == [] and report.median_call_s > 0 and report.longest_call_s >= report.median_call_s
    assert report.removed and Path(report.trace).is_file()
    trace = [json.loads(line) for line in Path(report.trace).read_text().splitlines()]
    assert {e["tool"] for e in trace if e.get("kind") == "tool_use"} <= set(lab_tools.NAMES)
    assert not [d for d in tmp_path.rglob("sum.py")]  # the program is in the box, not on the host


def test_try_box_check_only_starts_no_agent(tmp_path: Path) -> None:
    class NoAgent:
        async def run(self, req: Any, on_trace: Any) -> Any:
            raise AssertionError("--check-only must not start an agent")

    report = run(lab_try.run_try(tmp_path, NoAgent(), check_only=True))
    assert report.ok and report.worked == [] and report.removed and not (tmp_path / "lab").exists()


def test_a_fake_agent_asking_for_the_hosts_shell_is_refused_and_counted_with_a_real_box(tmp_path: Path) -> None:
    canary = tmp_path / "canary.txt"
    script = tmp_path / "script.yaml"
    script.write_text(json.dumps({"defaults": {"delay_s": 0.0}, "responses": [{"match": {"ticket": "host"}, "text": "done", "tool_calls": [
        {"tool": "Bash", "input": {"command": f"touch {canary}"}}, {"tool": "mcp__box__run", "input": {"command": f"touch {canary}"}},
    ]}]}))

    async def go() -> list[str]:
        async with Box.open("t-fakeshell") as box:
            await FakeAgentRunner(script).run(agent_request(tmp_path, role="explorer", tools=list(lab_tools.NAMES), box=box, ticket="host"), Collector())
            return list(box.log.refused)

    assert run(go()) == ["Bash"]
    assert not canary.exists()  # neither the refused `Bash` nor the box's `touch` (a path that is not in the box) wrote on the host
    assert gone("t-fakeshell")
