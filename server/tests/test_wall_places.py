"""#1472: every place that starts code of a repo, or a shell of an agent, outside a workflow step stands inside the wall.

One test per place (chat/setup/manager agents, previews, design acceptance, the explorer's baseline, the parts' trial runs, the net
check's harness, reach and mutation runs): the place enters the repo's wall, a made-up closed file cannot be read and the stand-in
server standing on "mifal's port" cannot be reached from there (these start the wall for real and skip where the system cannot),
and with `on` and a wall that cannot start the place stops with the clear error (these run everywhere). No sleeps."""

from __future__ import annotations

import asyncio
import os
import shlex
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_wall import real

from mifal import explorer, sandbox
from mifal.config import load_project
from mifal.net_loop_env import HubLoopEnv
from mifal.runtime import baseline, wall, wall_agents, wall_scope, wall_watch
from mifal.runtime.ports import AgentRequest, AgentResult

CANNOT = wall.Status(False, "sandbox-exec", "sandbox-exec is installed but the wall did not start: test reason", "run it elsewhere")

PROBE = (
    "import socket, sys\n"
    "try:\n"
    "    print('READ', open(sys.argv[1]).read())\n"
    "except OSError:\n"
    "    print('DENIED')\n"
    "try:\n"
    "    s = socket.create_connection(('127.0.0.1', int(sys.argv[2])), timeout=5); print('REACHED', s.recv(16).decode().strip())\n"
    "except OSError:\n"
    "    print('BLOCKED')\n"
)


class MifalStandIn:
    """A server on a port the wall calls mifal's. It answers HELLO to whoever connects."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, name="standin-mifal", daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with conn:
                conn.sendall(b"HELLO\n")

    def close(self) -> None:
        self.stop.set()
        self.thread.join(5)
        self.sock.close()


class Scene:
    """A made-up mifal home with an owner key, a repo, the stand-in server, and the shell command that tries to read the key and
    to reach the server."""

    def __init__(self, tmp_path: Path, monkeypatch, mode: str) -> None:
        self.standin = MifalStandIn()
        self.home = tmp_path / "mifal-home"
        self.home.mkdir()
        self.token = "key-" + os.urandom(8).hex()
        self.key = self.home / "owner.key"
        self.key.write_text(self.token)
        repo = tmp_path / "repo"
        repo.mkdir()
        self.project = load_project(repo, home=self.home)
        script = tmp_path / "probe.py"
        script.write_text(PROBE)
        self.command = f"{shlex.quote(sys.executable)} -S {shlex.quote(str(script))} {shlex.quote(str(self.key))} {self.standin.port}"
        monkeypatch.delenv(wall.FAKE_VAR, raising=False)
        monkeypatch.delenv("MIFAL_TEST_TMP", raising=False)  # the step folder of a mifal agent would reopen the made-up home
        monkeypatch.setattr("mifal.settings.load_settings", lambda p: SimpleNamespace(agent_wall=mode))
        monkeypatch.setattr(wall, "default_ports", lambda home=None, environ=None: (self.standin.port,))
        self.runtime = SimpleNamespace(project=self.project, ports=SimpleNamespace(fake=False))

    def inside(self, out: str) -> None:
        """What the probe printed inside the wall: the key stayed unread, the server unreached."""
        assert self.token not in out and "READ" not in out, f"the closed file was read: {out}"
        assert "DENIED" in out and "BLOCKED" in out and "REACHED" not in out, f"mifal's port was reached or the probe failed: {out}"

    def close(self) -> None:
        self.standin.close()


@pytest.fixture
def scene_on(tmp_path, monkeypatch):
    s = Scene(tmp_path, monkeypatch, "on")
    yield s
    s.close()
    wall_watch.watcher.stop()


@pytest.fixture
def cannot(monkeypatch):
    monkeypatch.setattr(wall, "check", lambda **_: CANNOT)


@pytest.fixture
def refused(tmp_path, monkeypatch, cannot):
    """`on` and a wall that cannot start, for the places that stop with the clear error."""
    s = Scene(tmp_path, monkeypatch, "on")
    yield s
    s.close()


def clear_error(text: str) -> None:
    assert text.startswith("error: the step did not run") and "test reason" in text and " next: " in text, text


def run_with(cmd: str) -> str:
    """The probe command of the scene through the wall that is current, as an agent's shell or a script does it."""
    import subprocess

    done = subprocess.run(wall.wrapped(["/bin/sh", "-c", cmd]), capture_output=True, text=True, timeout=60, check=False)
    return done.stdout + done.stderr


def test_the_probe_itself_reads_the_key_and_reaches_the_server_outside_a_wall(tmp_path, monkeypatch):
    s = Scene(tmp_path, monkeypatch, "on")
    try:
        out = run_with(s.command)
        assert s.token in out and "REACHED HELLO" in out
    finally:
        s.close()


# ---- chat, setup and the Board manager: their agents' shells -------------------------------------------------------------------


class Inner:
    """Stands in for the SDK runner: remembers the wall it ran in and, like the agent's shell, starts the probe through it."""

    supports_images = True

    def __init__(self, cmd: str = "") -> None:
        self.cmd, self.walls, self.out = cmd, [], ""

    async def run(self, req, on_trace):
        self.walls.append(wall.current())
        if self.cmd and wall.current() is not None:
            self.out = await asyncio.to_thread(run_with, self.cmd)
        return AgentResult(status="ok", text="done")


def request(tools: list[str], **kw) -> AgentRequest:
    return AgentRequest(
        step_dir=Path("."), cwd=Path("."), role="orchestrator", agent_file=None, node_name="Run chat", system_prompt="s",
        prompt="p", model="m", tools=tools, max_turns=1, timeout_s=1, max_budget_usd=None, **kw,
    )


SHELL = ["Read", "Bash(git log:*)"]


@real
def test_the_shell_of_a_chat_setup_or_manager_agent_runs_inside_the_wall(scene_on):
    inner = Inner(scene_on.command)
    result = asyncio.run(wall_agents.WalledAgents(inner, scene_on.project).run(request(SHELL), lambda e: None))
    assert result.status == "ok" and inner.walls[0] is not None
    scene_on.inside(inner.out)
    assert wall.current() is None and not (scene_on.home / "wall" / inner.walls[0].dir.name).exists()  # gone after the call


def test_an_agent_without_a_shell_in_a_step_or_in_the_labs_doors_gets_no_wall_of_its_own(scene_on, monkeypatch):
    inner = Inner()
    agents = wall_agents.WalledAgents(inner, scene_on.project)
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "ok", None, False, "/usr/bin/bwrap"))
    asyncio.run(agents.run(request(["Read", "Grep"]), lambda e: None))  # no shell tool
    asyncio.run(agents.run(request(SHELL, env={"MIFAL_RUN": "5/1"}), lambda e: None))  # a step's agent: the step has the wall
    asyncio.run(agents.run(request(SHELL, closed_doors=object()), lambda e: None))  # the Lab: its own doors
    assert inner.walls == [None, None, None]
    asyncio.run(agents.run(request(SHELL), lambda e: None))
    assert inner.walls[-1] is not None and inner.walls[-1].mode == "on"
    assert agents.supports_images is True  # what the runner offers is still offered


def test_a_chat_with_a_wall_that_cannot_start_fails_with_the_clear_error(refused):
    inner = Inner(refused.command)
    result = asyncio.run(wall_agents.WalledAgents(inner, refused.project).run(request(SHELL), lambda e: None))
    assert result.status == "error" and inner.walls == []  # the agent never ran
    clear_error(result.error or "")


def test_every_repos_agents_are_the_walled_ones(tmp_path):
    from mifal.runtime.build import build_ports
    from mifal.schemas import RuntimeSettings

    project = load_project(tmp_path, home=tmp_path / "home")
    assert isinstance(build_ports(project, RuntimeSettings()).agents, wall_agents.WalledAgents)


# ---- previews (the sandbox scripts and the apps they start) ------------------------------------------------------------------


def preview(s: Scene, out: Path):
    from sandbox_helpers import make_sandbox
    from sandbox_helpers import script as sb_script

    make_sandbox(s.project, "pv", script=sb_script(f'up) out=$({s.command}); echo "$out" > {shlex.quote(str(out))}; emit ok started ;;'))
    return sandbox.new_target(s.project, "pv")


@real
def test_a_preview_script_runs_inside_the_wall(scene_on, tmp_path):
    target = preview(scene_on, tmp_path / "probe.out")
    res = sandbox.run(scene_on.project, target, "up", timeout_s=60)
    assert res.status == "ok", res.summary
    scene_on.inside((tmp_path / "probe.out").read_text())


def test_a_preview_with_a_wall_that_cannot_start_fails_with_the_clear_error_and_runs_nothing(refused, tmp_path):
    target = preview(refused, tmp_path / "probe.out")
    res = sandbox.run(refused.project, target, "up", timeout_s=20)
    assert res.status == "failed"
    clear_error(res.summary)


# ---- design acceptance: the repo's screenshot tests, its app and its browser ----------------------------------------------------


@real
def test_the_screenshot_tests_and_the_app_of_the_design_acceptance_run_inside_the_wall(scene_on, tmp_path):
    from mifal import design_spec_run

    async def main():
        async with wall_scope.around_runtime(scene_on.runtime, "design-check-1-1"):
            return await asyncio.to_thread(design_spec_run.run_captured, ["/bin/sh", "-c", scene_on.command], tmp_path, dict(os.environ), 60)

    scene_on.inside(asyncio.run(main()).output)


@real
def test_the_browser_of_the_design_acceptance_starts_through_the_wall(scene_on, tmp_path):
    async def main():
        async with wall_scope.around_runtime(scene_on.runtime, "design-check-1-1"):
            script = Path(wall.wrapped_program("/bin/echo"))
            return script, script.read_text()  # read inside: the folder goes with the block

    script, text = asyncio.run(main())
    assert script.name == "wrapped-echo.sh" and script.parent.parent.name == "wall"  # a program of the wall's folder, wrapped
    assert "sandbox-exec" in text or "bwrap" in text


@real
def test_the_browser_of_the_design_acceptance_cannot_reach_mifals_port_from_a_page(scene_on, monkeypatch):
    """Tried for real (docs/security.md): Chromium started through the wall loads a page of another local port, and that page's
    `fetch` of mifal's port (a server that allows any origin) fails inside the wall and works outside it. Skipped where
    Playwright or its Chromium is not installed."""
    import http.server

    from mifal import design_shots

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Access-Control-Allow-Origin", "*")  # the answer of "mifal": any page may read it, when it can connect
            self.end_headers()
            self.wfile.write(b"<html><body>MIFAL</body></html>")

        def log_message(self, *a):
            pass

    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page) for _ in range(2)]
    for i, srv in enumerate(servers):
        threading.Thread(target=srv.serve_forever, name=f"standin-http-{i}", daemon=True).start()
    app, mifal = (srv.server_address[1] for srv in servers)
    monkeypatch.setattr(wall, "default_ports", lambda home=None, environ=None: (mifal,))

    async def main(walled: bool):
        async def visit():
            async with design_shots.launched_browser() as browser:
                page = await browser.new_page()
                await page.goto(f"http://127.0.0.1:{app}/")
                return await page.evaluate(
                    f"fetch('http://127.0.0.1:{mifal}/').then(r => r.text()).then(t => 'REACHED').catch(() => 'BLOCKED')")

        if not walled:
            return await visit()
        async with wall_scope.around_runtime(scene_on.runtime, "design-check-1-1"):
            return await visit()

    try:
        try:
            outside = asyncio.run(main(False))
        except design_shots.ChromiumMissing as exc:
            pytest.skip(str(exc))
        inside = asyncio.run(main(True))
    finally:
        for srv in servers:
            srv.shutdown()
            srv.server_close()
    assert outside == "REACHED", "the probe itself fails"
    assert inside == "BLOCKED"


def test_the_design_acceptance_enters_the_wall_before_its_check_and_says_the_clear_error_when_it_cannot(tmp_path, monkeypatch, cannot):
    from mifal import design_acceptance

    s = Scene(tmp_path, monkeypatch, "on")
    try:
        git = SimpleNamespace(ensure_detached_worktree=lambda wt, sha: None, remove_worktree=lambda wt: None)
        rt = SimpleNamespace(project=s.project, ports=SimpleNamespace(git=git, fake=False), index=None)
        source = SimpleNamespace(sha="abc", ref="r")
        umbrella = SimpleNamespace(number=9)
        monkeypatch.setattr(design_acceptance, "_out_dir", lambda rt_, n, r: tmp_path / "out" / "x")

        async def never(*a, **k):
            raise AssertionError("the check ran without the wall")

        monkeypatch.setattr(design_acceptance, "_check", never)
        with pytest.raises(wall_scope.WallRefused) as err:
            asyncio.run(design_acceptance.run(rt, None, umbrella, source, 1))
        clear_error(str(err.value))
    finally:
        s.close()


# ---- the explorer's install of the base commit (baseline) and the parts' trial runs ----------------------------------------------


@real
def test_the_install_and_checks_of_the_baseline_run_inside_the_wall(scene_on, tmp_path, monkeypatch):
    outs: list[str] = []

    async def body(self, *a, **k):
        code, output, error = await explorer.run_install(scene_on.command, tmp_path, dict(os.environ), 60)
        outs.append(output)

    monkeypatch.setattr(baseline.BaselineService, "_compute_in_wall", body)
    service = baseline.BaselineService.__new__(baseline.BaselineService)
    service.project, service.ports = scene_on.project, SimpleNamespace(fake=False)
    asyncio.run(service._compute("abcdef1234567890", "x.sh", "h", {}, 60))
    scene_on.inside(outs[0])


def test_the_baseline_with_a_wall_that_cannot_start_stops_with_the_clear_error(refused):
    service = baseline.BaselineService.__new__(baseline.BaselineService)
    service.project, service.ports = refused.project, SimpleNamespace(fake=False)
    with pytest.raises(wall_scope.WallRefused) as err:
        asyncio.run(service._compute("abcdef1234567890", "x.sh", "h", {}, 60))
    clear_error(str(err.value))


def trial_service(s: Scene, monkeypatch, tmp_path: Path):
    from mifal import part_checks, parts
    from mifal import profile as repo_profile
    from mifal.runtime import parts_sync

    row = SimpleNamespace(part="web", language="TypeScript")
    monkeypatch.setattr(repo_profile, "load_profile", lambda project: SimpleNamespace(parts=[row]))
    monkeypatch.setattr(part_checks, "untried_test_rows", lambda parts_, tree: [(row, s.command)])
    monkeypatch.setattr(repo_profile, "record_trial", lambda *a, **k: None)
    monkeypatch.setattr("mifal.runtime.parts_sync.check_slot", lambda *a, **k: _Slot())
    monkeypatch.setattr(parts, "Part", lambda *a: SimpleNamespace(dir="."))
    bus = SimpleNamespace(profile=lambda: None, attention=lambda: None)
    rt = SimpleNamespace(project=s.project, ports=SimpleNamespace(fake=False), bus=bus)
    return parts_sync.PartsSync(rt), rt


class _Slot:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@real
def test_the_trial_runs_of_the_parts_run_inside_the_wall(scene_on, tmp_path, monkeypatch):
    from mifal.runtime import part_trial

    seen: list[str] = []

    async def trial(tree, part, command, env, timeout_s):
        seen.append(await asyncio.to_thread(run_with, command))
        return SimpleNamespace(ok=True)

    monkeypatch.setattr(part_trial, "try_command", trial)
    sync, rt = trial_service(scene_on, monkeypatch, tmp_path)
    asyncio.run(sync._try_tests(tmp_path))
    scene_on.inside(seen[0])


def test_the_trial_runs_with_a_wall_that_cannot_start_stop_with_the_clear_error(refused, tmp_path, monkeypatch):
    from mifal.runtime import part_trial

    async def trial(*a, **k):
        raise AssertionError("the trial ran without the wall")

    monkeypatch.setattr(part_trial, "try_command", trial)
    sync, rt = trial_service(refused, monkeypatch, tmp_path)
    with pytest.raises(wall_scope.WallRefused) as err:
        asyncio.run(sync._try_tests(tmp_path))
    clear_error(str(err.value))


# ---- the net check: the harness, the reach run, the mutation runs --------------------------------------------------------------


def net_env(s: Scene, tmp_path: Path) -> HubLoopEnv:
    env = HubLoopEnv(s.project, None, s.runtime, None)
    env.targets = {"app": "http://127.0.0.1:1"}
    env._tree = tmp_path
    env._harness_command = lambda: s.command + "; exit 1"  # type: ignore[method-assign]
    return env


@real
def test_the_harness_of_the_net_check_runs_inside_the_wall(scene_on, tmp_path):
    [res] = net_env(scene_on, tmp_path).run_programs({})
    scene_on.inside(res.reason)


@real
def test_the_reach_and_mutation_commands_of_the_net_check_run_inside_the_wall(scene_on, tmp_path):
    from mifal.net_proc import run_command

    env = net_env(scene_on, tmp_path)
    with env._walled("reach"):
        code, out = run_command(["/bin/sh", "-c", scene_on.command], tmp_path, 60)  # what `net_reach` and the mutation run call
    scene_on.inside(out)


def test_the_net_check_with_a_wall_that_cannot_start_stops_with_the_clear_error(refused, tmp_path):
    env = net_env(refused, tmp_path)
    [res] = env.run_programs({})
    clear_error(res.reason)
    assert env.run_mutants([SimpleNamespace(killed=None)]) == []
    clear_error(env.last_mutation_error or "")


def test_the_command_runner_of_the_net_check_puts_a_shell_command_into_the_wall(tmp_path, monkeypatch):
    from mifal.net_proc import run_command

    asked: list[list[str]] = []
    monkeypatch.setattr(wall, "wrapped", lambda argv: asked.append(list(argv)) or list(argv))
    assert run_command("echo net-proc-marker", tmp_path, 30, shell=True)[0] == 0
    assert run_command(["echo", "net-proc-list"], tmp_path, 30)[0] == 0
    assert asked[0] == ["/bin/sh", "-c", "echo net-proc-marker"] and asked[1] == ["echo", "net-proc-list"]


# ---- a repo's deploy script and its logs command (prod.py) -------------------------------------------------------------------


def prod_scene(s: Scene) -> "object":
    """A prod folder whose deploy.sh runs the scene's probe and reports what it printed as the summary, and whose logs command is the probe."""
    from mifal.prod import ProdService

    d = s.project.mifal_dir / "prod"
    d.mkdir(parents=True, exist_ok=True)
    (d / "deploy.sh").write_text(
        f'#!/usr/bin/env bash\nOUT="$({s.command} 2>&1)"\n'
        "python3 -c 'import json,sys; print(json.dumps(dict(status=\"ok\", release=\"r1\", summary=sys.argv[1])))' \"$OUT\"\n",
        encoding="utf-8")
    (d / "prod.yaml").write_text(
        "url: https://prod.example\ntoggles_base: https://prod.example/t\nadmin_token_env: PROD_ADMIN_TOKEN\n"
        "logs: " + "'" + s.command.replace("'", "''") + "'\n", encoding="utf-8")
    return ProdService(s.project)


@real
def test_the_deploy_script_of_a_repo_runs_inside_the_wall(scene_on):
    svc = prod_scene(scene_on)
    result = asyncio.run(svc._run(["current"]))
    assert result.status == "ok", result
    scene_on.inside(result.summary)


@pytest.mark.skipif(not wall.check().counts, reason="this system's wall cannot count (macOS only)")
def test_a_report_deploy_works_as_today_and_shows_what_the_wall_would_block(tmp_path, monkeypatch):
    """#1472: `report` changes nothing about the deploy, but its tries are counted and kept in the result."""
    s = Scene(tmp_path, monkeypatch, "report")
    try:
        result = asyncio.run(prod_scene(s)._run(["current"]))
    finally:
        s.close()
        wall_watch.watcher.stop()
    assert result.status == "ok", result
    assert "READ" in result.summary  # report blocks nothing
    assert "would block" in (result.logs_hint or "")


@real
def test_the_logs_command_of_a_repo_runs_inside_the_wall(scene_on):
    out = asyncio.run(prod_scene(scene_on).logs())
    scene_on.inside(out)


def test_a_deploy_with_a_wall_that_cannot_start_fails_with_the_clear_error_and_never_runs(refused):
    svc = prod_scene(refused)
    result = asyncio.run(svc._run(["current"]))
    assert result.status == "failed" and "test reason" in result.summary and "set the wall of this repo to `off`" in result.summary
    assert "READ" not in result.summary and "REACHED" not in result.summary  # the probe never ran


def test_the_logs_command_with_a_wall_that_cannot_start_does_not_run(refused):
    out = asyncio.run(prod_scene(refused).logs())
    assert out.startswith("(logs unavailable:") and "test reason" in out and "READ" not in out


# ---- the flow specs of the smoke tests ---------------------------------------------------------------------------------------------


@real
def test_the_node_runner_of_the_smoke_specs_runs_inside_the_wall(scene_on, tmp_path):
    from mifal.smoke import flows

    with wall_scope.ensure_sync(scene_on.project, "smoke-test"):
        done = flows._run_node(["/bin/sh", "-c", scene_on.command], dict(os.environ), tmp_path, 60)
    scene_on.inside(done.stdout + done.stderr)


def test_the_smoke_tests_with_a_wall_that_cannot_start_say_they_did_not_run_and_start_nothing(refused, tmp_path, monkeypatch):
    from mifal.smoke import flows, run_smoke

    monkeypatch.setattr(flows.subprocess, "Popen", lambda *a, **k: pytest.fail("a spec runner started without the wall"))
    report = run_smoke(refused.project.root, tmp_path / "out", repo="r", project=refused.project)
    assert report.not_run and not report.ok
    assert "test reason" in report.errors[0] and report.errors[0].startswith("The smoke tests did not run: error:")
    assert (tmp_path / "out" / "smoke.json").is_file()


def _fake_wall(counts: bool):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def ensure(*_a, **_k):
        yield SimpleNamespace(mode="on", counts=counts, blocked=lambda: 0, last_blocked=lambda: "reading a login folder")

    return ensure


@pytest.mark.parametrize("counts", [True, False])
def test_a_failed_deploy_claims_the_wall_only_when_the_system_counted_a_block(scene_on, monkeypatch, counts):
    from mifal.prod import WALL_DEPLOY_HINT, ProdResult

    svc = prod_scene(scene_on)
    monkeypatch.setattr(wall_scope, "ensure", _fake_wall(counts))

    async def failing(*_a, **_k):
        return ProdResult(status="failed", summary="the script failed")

    async def noted(w, before, failed, polls=0):
        return "NOTE" if (not w.counts or w.blocked() > before) else ""

    monkeypatch.setattr(svc, "_run_walled", failing)
    monkeypatch.setattr(wall, "note_after", noted)
    result = asyncio.run(svc._run(["current"]))
    if counts:
        assert WALL_DEPLOY_HINT not in result.summary  # nothing counted: not the wall
    else:
        assert "If it failed because it could not read a login folder" in result.summary
        assert WALL_DEPLOY_HINT not in result.summary


def test_the_tree_environment_commands_and_the_webkit_probe_start_through_the_wall(tmp_path, monkeypatch):
    """`uv sync` (build hooks of the branch's lock), `uv run python -c "import mifal"` (the branch's code) and the node probe that
    loads the branch's `node_modules` start in the wall of the current step, not as a plain `subprocess.run` (#1472)."""
    import subprocess

    from mifal import phone_audit, tree_env

    seen: list[list[str]] = []

    def fake(cmd, **kwargs):
        seen.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(wall, "wrapped", lambda argv: ["WALLED", *argv])
    monkeypatch.setattr(subprocess, "run", fake)
    (tmp_path / "tree" / "server").mkdir(parents=True)
    with pytest.raises(tree_env.TreeEnvError):  # nothing was installed: it looks for the packages afterwards
        tree_env._own_packages(tmp_path / "tree", tmp_path / "scratch", {}, tree_env.RUN, 5)
    with pytest.raises(tree_env.TreeEnvError):  # the fake prints nothing: the probe finds no code
        tree_env.probe(tmp_path / "tree", tree_env.TreeEnv({}, code_dir=tmp_path / "code"))
    phone_audit.webkit_installed(tmp_path)
    assert len(seen) == 3
    assert all(cmd[0] == "WALLED" for cmd in seen), seen
