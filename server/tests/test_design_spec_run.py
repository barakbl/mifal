"""The design acceptance from the tests' own screenshots (#1268): the repo's e2e specs run in the worktree at `origin/<base>`
on ports and in a home of their own, their shots are paired with the design's, and a check that could not run says so.
A fake runner stands for Playwright and a fake reviewer for the model; no process, no real clock, no paid run."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import Harness, wait_for
from test_design_acceptance import REF, _sh, comments, make, umbrella, walker
from test_design_acceptance import finish as _finish

from mifal import attention
from mifal import design_acceptance as da
from mifal import design_spec_run as dsr

SPEC = "web/e2e/shots.spec.ts"
SPEC_TEXT = "import { test } from '@playwright/test'\n// writes to process.env.MIFAL_SPEC_SHOTS_DIR\n"


@pytest.fixture(autouse=True)
def _hooks():
    old = (da.WALKER, da.REVIEWER, da.WAIT_FOR, dsr.RUNNER, dsr.INSTALLER)
    yield
    da.WALKER, da.REVIEWER, da.WAIT_FOR, dsr.RUNNER, dsr.INSTALLER = old
    da._ACTIVE.clear()


def publish(h: Harness, files: dict[str, str]) -> None:
    other = h.tmp / "other"
    if not other.exists():
        _sh("git", "clone", "-q", str(h.bare), str(other), cwd=h.tmp)
        _sh("git", "config", "user.email", "t@example.com", cwd=other)
        _sh("git", "config", "user.name", "T", cwd=other)
    _sh("git", "pull", "-q", "origin", "main", cwd=other)
    for name, text in files.items():
        f = other / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    _sh("git", "add", "-A", cwd=other)
    _sh("git", "commit", "-q", "-m", "files", cwd=other)
    _sh("git", "push", "-q", "origin", "main", cwd=other)


def design_files(screens: list[tuple[str, str]]) -> dict[str, str]:
    """`docs/design/<REF>/screenshots/` with a 360 light shot per screen and state."""
    shots = []
    files = {}
    for screen, state in screens:
        name = f"{screen.lower().replace(' ', '-')}--{state or 'default'}.png"
        shots.append({"screen": screen, "state": state, "viewport": "360", "theme": "light", "file": name})
        files[f"docs/design/{REF}/screenshots/360-light/{name}"] = "png"
    files[f"docs/design/{REF}/screenshots/index.json"] = json.dumps({"shots": shots})
    return files


def repo_files(extra: dict[str, str] | None = None) -> dict[str, str]:
    return {
        "web/playwright.config.ts": "export default {}\n", SPEC: SPEC_TEXT,
        "web/e2e/plain.spec.ts": "import { test } from '@playwright/test'\n",  # does not write shots
        **(extra or {}),
    }


class FakeRunner:
    """Stands for `npx playwright test`: writes the shots and the JSON report like the specs and the reporter would."""

    def __init__(self, shots: list[tuple[str, str]] | None = None, failed: list[str] | None = None, code: int = 0,
                 output: str = "", report: bool = True) -> None:
        self.shots, self.failed, self.code, self.output, self.report = shots or [], failed or [], code, output, report
        self.calls: list[tuple[list[str], Path, dict[str, str]]] = []

    def __call__(self, cmd, cwd, env, timeout=None):
        self.calls.append((cmd, cwd, dict(env)))
        root = Path(env["MIFAL_SPEC_SHOTS_DIR"])
        entries = []
        for screen, state in self.shots:
            name = f"{screen.lower().replace(' ', '-')}--{state or 'default'}/360-light.png"
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(b"png")
            entries.append({"screen": screen, "state": state, "viewport": "360", "theme": "light", "file": name})
        (root / "index.json").write_text(json.dumps({"shots": entries}))
        if self.report:
            specs = [{"file": f, "ok": False} for f in self.failed]
            Path(env["PLAYWRIGHT_JSON_OUTPUT_NAME"]).write_text(json.dumps({"suites": [{"file": "x", "specs": specs}]}))
        return dsr.Ran(self.code, self.output)


def installer(code: int = 0, output: str = ""):
    calls: list[Path] = []

    def install(cmd, cwd, env, timeout=None):
        calls.append(cwd)
        return dsr.Ran(code, output)

    install.calls = calls  # type: ignore[attr-defined]
    return install


def collecting(findings=None, groups: list | None = None):
    async def review(rt, pairs, design, out, max_cost):
        if groups is not None:
            groups.append((pairs, max_cost))
        return findings or []

    return review


async def finish(h: Harness, u: int) -> dict:
    """The verdict, once the check is over (its guard is released after the state is saved)."""
    st = await _finish(h, u)
    await wait_for(lambda: not da._ACTIVE)
    return da.state(h.rt, u) or st


async def umbrella_closes(h: Harness):
    a = h.issue("a", labels=())
    u = umbrella(h, [a])
    await h.rt.start()
    await h.rt.sync_now()
    h.gh.close_issue(a)
    await h.rt.sync_now()
    return u


def item_of(h: Harness, n: int) -> list:
    return [i for i in attention._design_check_items(SimpleNamespace(engine=h.engine, id="test"), "test") if i.issue_number == n]


# Values that hold the service's port next to a digit, like the random ids a test runner or a CI machine sets (#1371)
RUNNER_IDS = {"PYTEST_XDIST_TESTRUNUID": "0a187650f", "GITHUB_RUN_ID": "187650", "RUNNER_TRACKING_ID": "github_187650"}


def _holding_port(env: dict[str, str]) -> list[str]:
    return [k for k, v in env.items() if "8765" in v]


def _spec_run(tmp_path, monkeypatch):
    """Runs the specs in an environment the test decides: only PATH and HOME are inherited, then the service's variables."""
    for k in list(os.environ):
        if k not in ("PATH", "HOME"):
            monkeypatch.delenv(k)
    ports = iter([8765, 40001, 40002, 40003, 40004])  # the service's port first: it must be avoided
    monkeypatch.setattr(dsr, "_free_port", lambda: next(ports))
    scratch = tmp_path / "scratch"  # a real random suffix could hold the digits too
    scratch.mkdir()
    monkeypatch.setattr(dsr, "tempfile", SimpleNamespace(mkdtemp=lambda prefix="": str(scratch)))
    service_home = tmp_path / "service-home"
    monkeypatch.setenv("MIFAL_HOME", str(service_home))
    monkeypatch.setenv("MIFAL_PORT", "8765")
    monkeypatch.setenv("MIFAL_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("VITE_API", "http://127.0.0.1:8765")
    monkeypatch.setenv("E2E_REUSE", "1")
    listener = socket.socket()
    try:  # a service "running" on 8765 (when the port is free here; the environment holds it either way)
        listener.bind(("127.0.0.1", 8765))
        listener.listen()
    except OSError:
        pass
    try:
        root = tmp_path / "wt"
        (root / "web" / "e2e").mkdir(parents=True)
        (root / "web" / "playwright.config.ts").write_text("export default {}\n")
        (root / "web" / "e2e" / "shots.spec.ts").write_text(SPEC_TEXT)
        runner = FakeRunner()
        dsr.RUNNER, dsr.INSTALLER = runner, installer()
        result = dsr.run_specs(root, dsr.find_specs(root), tmp_path / "out" / "spec-shots", 60)
    finally:
        listener.close()
    return result, runner, root, service_home


@pytest.mark.parametrize("inherited", [{}, RUNNER_IDS], ids=["clean", "runner-ids"])
def test_the_environment_and_the_ports_of_the_spec_run_hold_nothing_of_the_running_service(tmp_path, monkeypatch, inherited):
    for k, v in inherited.items():
        monkeypatch.setenv(k, v)
    result, runner, root, service_home = _spec_run(tmp_path, monkeypatch)
    assert result.state == "ran"
    (cmd, cwd, env), = runner.calls
    assert not [k for k in env if k.startswith("MIFAL_") and k != "MIFAL_SPEC_SHOTS_DIR"]
    assert not _holding_port(env), "nothing of the service's port"
    assert str(service_home) not in "".join(env.values())
    assert "E2E_REUSE" not in env
    ports = {env["PHONE_AUDIT_PORT"], env["E2E_TOGGLES_PORT"]}
    assert len(ports) == 2 and "8765" not in ports
    assert not Path(env["PHONE_AUDIT_ROOT"]).is_relative_to(service_home)
    assert cwd == root.resolve() / "web" and cmd[-3:] == ["e2e/shots.spec.ts", "--reporter=line,json"][-3:] or "e2e/shots.spec.ts" in cmd
    assert "e2e/plain.spec.ts" not in cmd


def test_the_spec_run_check_still_catches_the_services_port(tmp_path, monkeypatch):
    monkeypatch.setattr(dsr, "_names_port", lambda *_: False)  # the run's own filter lets VITE_API through
    _, runner, _, _ = _spec_run(tmp_path, monkeypatch)
    (_, _, env), = runner.calls
    assert "VITE_API" in _holding_port(env)


def test_the_walks_app_gets_the_same_isolation_and_never_the_address_of_the_service(tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "service-home"))
    seen = tmp_path / "env.txt"
    ctx = da.Ctx([], [], tmp_path, tmp_path, f"env > {seen}; sleep 0", "http://127.0.0.1:1", tmp_path)

    async def walked(_ctx):
        return da.Walk()

    def up(url, deadline_s):  # the app is up when it wrote its environment (polled with a deadline)
        end = time.monotonic() + 20
        while not seen.is_file() and time.monotonic() < end:
            time.sleep(0.05)
        time.sleep(0.2)
        return seen.is_file()

    monkeypatch.setattr(da, "_wait_up", up)
    monkeypatch.setattr(da, "_walk_app", walked)
    asyncio.run(da._playwright_walker(ctx))
    homes = [ln for ln in seen.read_text().splitlines() if ln.startswith("MIFAL_HOME=")]
    assert len(homes) == 1 and homes[0] != f"MIFAL_HOME={tmp_path / 'service-home'}" and "service-home" not in homes[0]
    refused = asyncio.run(da._playwright_walker(da.Ctx([], [], tmp_path, tmp_path, "true", "http://127.0.0.1:8765", tmp_path)))
    assert refused.status == "unavailable" and "running mifal" in refused.note


def test_spec_files_that_write_shots_are_compared_and_the_flows_are_listed_as_not_walked(tmp_path):
    async def main():
        h = make(tmp_path, walk=False)
        publish(h, {**repo_files(), **design_files([("Triage list", "default"), ("Ticket detail", "default")])})
        runner = FakeRunner(shots=[("Triage list", "default"), ("Elsewhere", "")])
        groups: list = []
        dsr.RUNNER, dsr.INSTALLER = runner, installer()
        da.REVIEWER = collecting(groups=groups)
        da.WALKER = walker(set())  # never called: the repo sets no command
        u = await umbrella_closes(h)
        st = await finish(h, u)
        (cmd, cwd, _env), = runner.calls
        assert cwd.name == "web" and "e2e/shots.spec.ts" in cmd and "e2e/plain.spec.ts" not in cmd
        (pairs, _), = groups
        assert [(p["screen"], p["state"]) for p in pairs] == [("Triage list", "default")]  # "Elsewhere" is no screen of the design
        assert st["status"] == da.PASSED, "a missing shot is should_fix: it does not fail the check"
        assert [f["severity"] for f in st["findings"]] == ["should_fix"] and st["findings"][0]["screen"] == "Ticket detail"
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        mine = [c for c in comments(h, u) if "passed" in c][0]
        assert "not walked" in mine and "✓" not in mine and "Ticket detail" in mine and "should_fix" in mine
        await h.rt.stop()

    asyncio.run(main())


def test_with_an_acceptance_command_the_walk_still_runs_beside_the_spec_run(tmp_path):
    async def main():
        h = make(tmp_path)
        publish(h, {**repo_files(), **design_files([("Triage list", "")])})
        dsr.RUNNER, dsr.INSTALLER = FakeRunner(shots=[("Triage list", "")]), installer()
        da.WALKER, da.REVIEWER = walker({"f1"}), collecting()
        u = await umbrella_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.FAILED and st["not_walked"] == []
        assert "f1" in h.gh.get_issue(st["fix_ticket"]).body
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_spec_file_is_blocking_and_leads_to_one_fix_ticket(tmp_path):
    async def main():
        h = make(tmp_path, walk=False)
        publish(h, {**repo_files(), **design_files([("Triage list", "")])})
        dsr.RUNNER = FakeRunner(shots=[("Triage list", "")], failed=["shots.spec.ts"], code=1, output="1 failed")
        dsr.INSTALLER = installer()
        da.REVIEWER = collecting()
        u = await umbrella_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.FAILED and st["failed_specs"] == ["shots.spec.ts"]
        assert [f["severity"] for f in st["findings"]] == ["blocking"]
        issue = h.gh.get_issue(st["fix_ticket"])
        assert "shots.spec.ts" in issue.body and "Blocking findings" in issue.body
        assert h.gh.get_issue(u).state == "open"
        assert len([i for i in h.gh.state.issues if i.title == da.FIX_TITLE.format(n=u)]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_ninety_images_go_to_the_reviewer_in_groups_of_at_most_forty(tmp_path):
    async def main():
        h = make(tmp_path, walk=False, flows_file="flows_499.json")
        screens = [(f"Screen {i:02d}", "") for i in range(45)]
        publish(h, {**repo_files(), **design_files(screens)})
        dsr.RUNNER, dsr.INSTALLER = FakeRunner(shots=screens), installer()
        groups: list = []
        da.REVIEWER = collecting([da.Finding("nice_to_have", "x", "", "icon")], groups)
        u = await umbrella_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.PASSED and st["compared"] == 45
        assert [len(pairs) * 2 for pairs, _ in groups] == [40, 40, 10]
        assert sum(cost for _, cost in groups) <= 2.0 + 1e-9
        assert len(st["findings"]) == 3  # merged
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("how", ["chromium", "npm"])
def test_a_run_that_could_not_start_says_why_and_is_one_inbox_item_until_it_runs(tmp_path, how):
    async def main():
        h = make(tmp_path, walk=False)
        publish(h, {**repo_files(), **design_files([("Triage list", "")])})
        lines = "\n".join(f"line {i}" for i in range(400))
        if how == "chromium":
            dsr.RUNNER = FakeRunner(code=1, output=f"{lines}\nError: Executable doesn't exist at /x/chromium", report=False)
            dsr.INSTALLER = installer()
        else:
            dsr.RUNNER = FakeRunner()
            dsr.INSTALLER = installer(1, f"{lines}\nnpm ERR! network down")
        u = await umbrella_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.UNAVAILABLE and st["inbox"] is True
        assert ("Executable doesn't exist" if how == "chromium" else "network down") in st["output_tail"]
        assert "line 0\n" not in st["output_tail"]  # only the last lines
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        [c] = [c for c in comments(h, u) if "could not run" in c]
        assert st["output_tail"][-40:] in c and "check-design" in c
        [item] = item_of(h, u)
        assert f"#{u}" in item.summary and "mifal issue check-design" in item.summary
        # run again, now it works: the item is gone
        dsr.RUNNER, dsr.INSTALLER = FakeRunner(shots=[("Triage list", "")]), installer()
        da.REVIEWER = collecting()
        await h.rt.recheck_design(u)
        st = await finish(h, u)
        assert st["status"] == da.PASSED and item_of(h, u) == []
        assert h.gh.get_issue(u).state == "closed"
        await h.rt.stop()

    asyncio.run(main())


def test_neither_tests_nor_a_command_gives_a_comment_and_no_inbox_item(tmp_path):
    async def main():
        h = make(tmp_path, walk=False)
        u = await umbrella_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.UNAVAILABLE and not st["inbox"]
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        assert any("could not run" in c and "acceptance_command" in c for c in comments(h, u))
        assert item_of(h, u) == []
        await h.rt.stop()

    asyncio.run(main())


def test_the_check_again_on_a_closed_umbrella_runs_once_keeps_it_closed_and_makes_one_ticket(tmp_path):
    async def main():
        h = make(tmp_path, walk=False)
        publish(h, {**repo_files(), **design_files([("Triage list", "")])})
        runner = FakeRunner(shots=[("Triage list", "")], failed=["shots.spec.ts"], code=1)
        dsr.RUNNER, dsr.INSTALLER = runner, installer()
        da.REVIEWER = collecting()
        a = h.issue("a", labels=())
        u = umbrella(h, [a])
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.close_issue(u)  # the umbrella is closed, with no check made
        assert not runner.calls
        round_no = await h.rt.recheck_design(u)
        st = await finish(h, u)
        assert round_no == 1 and len(runner.calls) == 1
        assert st["status"] == da.FAILED and h.gh.get_issue(u).state == "closed"
        fix = st["fix_ticket"]
        assert [i.number for i in h.gh.state.issues if i.title == da.FIX_TITLE.format(n=u)] == [fix]
        # a second request while the fix ticket is open makes no second ticket
        assert await h.rt.recheck_design(u) == 2
        st = await finish(h, u)
        assert len(runner.calls) == 2 and st["fix_ticket"] == fix and h.gh.get_issue(u).state == "closed"
        assert len([i for i in h.gh.state.issues if i.title == da.FIX_TITLE.format(n=u)]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_the_check_again_is_refused_for_what_cannot_be_checked(tmp_path):
    async def main():
        h = make(tmp_path, walk=False)
        await h.rt.start()
        plain = h.gh.add_issue("Plain", body="no design").number
        with pytest.raises(ValueError, match="not a design umbrella"):
            await h.rt.recheck_design(plain)
        a = h.issue("a", labels=())
        u = umbrella(h, [a])
        da._ACTIVE.add((str(h.rt.project.root), u))
        with pytest.raises(ValueError, match="already running"):
            await h.rt.recheck_design(u)
        await h.rt.stop()

    asyncio.run(main())


def test_find_specs_takes_only_the_files_that_mention_the_variable(tmp_path):
    (tmp_path / "web" / "e2e").mkdir(parents=True)
    (tmp_path / "web" / "node_modules" / "x" / "e2e").mkdir(parents=True)
    (tmp_path / "web" / "e2e" / "a.spec.ts").write_text("MIFAL_SPEC_SHOTS_DIR")
    (tmp_path / "web" / "e2e" / "b.spec.ts").write_text("nothing")
    (tmp_path / "web" / "node_modules" / "x" / "e2e" / "c.spec.ts").write_text("MIFAL_SPEC_SHOTS_DIR")
    assert dsr.find_specs(tmp_path) == ["web/e2e/a.spec.ts"]


def test_the_web_packages_are_installed_first_with_a_limit_of_their_own(tmp_path):
    root = tmp_path / "wt"
    (root / "web" / "e2e").mkdir(parents=True)
    (root / "web" / "playwright.config.ts").write_text("")
    (root / "web" / "e2e" / "s.spec.ts").write_text("MIFAL_SPEC_SHOTS_DIR")
    limits: list = []

    def install(cmd, cwd, env, timeout=None):
        limits.append((cmd, timeout))
        return dsr.Ran(0)

    dsr.RUNNER, dsr.INSTALLER = FakeRunner(), install
    assert dsr.run_specs(root, ["web/e2e/s.spec.ts"], tmp_path / "shots", 5).state == "ran"
    assert limits == [(["npm", "ci"], dsr.WEB_INSTALL_TIMEOUT_S)] and dsr.WEB_INSTALL_TIMEOUT_S == 600
    (root / "web" / "node_modules").mkdir()
    limits.clear()
    dsr.run_specs(root, ["web/e2e/s.spec.ts"], tmp_path / "shots", 5)
    assert limits == []


def test_a_timed_out_run_could_not_run(tmp_path):
    root = tmp_path / "wt"
    (root / "web" / "node_modules").mkdir(parents=True)
    (root / "web" / "playwright.config.ts").write_text("")

    def slow(cmd, cwd, env, timeout=None):
        raise subprocess.TimeoutExpired(cmd, timeout)

    dsr.RUNNER, dsr.INSTALLER = slow, installer()
    result = dsr.run_specs(root, ["web/e2e/s.spec.ts"], tmp_path / "shots", 5)
    assert result.state == "could_not_run" and "longer than 5 s" in result.reason
    assert os.environ.get("MIFAL_SPEC_SHOTS_DIR") is None



def test_a_timed_out_run_keeps_what_it_printed(tmp_path):
    root = tmp_path / "wt"
    (root / "web" / "e2e").mkdir(parents=True)
    (root / "web" / "playwright.config.ts").write_text("")

    def hung_install(cmd, cwd, env, timeout=None):
        raise subprocess.TimeoutExpired(cmd, timeout, output=b"npm http fetch GET stuck")

    dsr.RUNNER, dsr.INSTALLER = FakeRunner(), hung_install
    result = dsr.run_specs(root, ["web/e2e/s.spec.ts"], tmp_path / "shots", 5)
    assert result.state == "could_not_run" and "stuck" in result.output_tail
    (root / "web" / "node_modules").mkdir()

    def hung(cmd, cwd, env, timeout=None):
        raise subprocess.TimeoutExpired(cmd, timeout, output="line 1\nwaiting for the server")

    dsr.RUNNER = hung
    result = dsr.run_specs(root, ["web/e2e/s.spec.ts"], tmp_path / "shots", 5)
    assert result.state == "could_not_run" and "waiting for the server" in result.output_tail


def test_run_captured_returns_the_output_printed_before_a_timeout(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        dsr.run_captured(["sh", "-c", "echo hello-before-hang; exec sleep 30"], tmp_path, dict(os.environ), timeout=1)
    assert b"hello-before-hang" in caught.value.output
