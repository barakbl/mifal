"""Self-update (docs/self-update.md): detection, preconditions, waiting for runs, rebuilds, restart, startup marker.

Everything runs against a temporary git repo cloned from a temporary local "origin". npm, uv and os.execv are mocked;
the real checkout is never touched."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from mifal import self_update
from mifal.app import create_app
from mifal.home import open_home, save_global_settings
from mifal.runtime.bus import EventBus
from mifal.schemas import GlobalSettings
from mifal.self_update import MARKER_NAME, SelfUpdater, UpdateError, classify

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
}


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


def commit(repo: Path, files: dict[str, str], message: str) -> None:
    for name, text in files.items():
        f = repo / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    for k, v in GIT_ENV.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def repos(tmp_path):
    """(checkout, upstream): `checkout` is what mifal runs from; `upstream` is another clone that pushes to origin."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    commit(seed, {
        "README.md": "hi", "web/package.json": "{}", "web/package-lock.json": "{}", "web/src/a.ts": "1",
        "server/pyproject.toml": "[project]", "server/uv.lock": "", "server/src/x.py": "1",
    }, "initial")
    git(seed, "remote", "add", "origin", str(origin))
    git(seed, "push", "-q", "origin", "main")
    checkout, upstream = tmp_path / "checkout", tmp_path / "upstream"
    for d in (checkout, upstream):
        subprocess.run(["git", "clone", "-q", str(origin), str(d)], check=True)
    (checkout / "web" / "dist").mkdir(parents=True)
    (checkout / "web" / "dist" / "index.html").write_text("old")
    return checkout.resolve(), upstream


def push(upstream: Path, files: dict[str, str], message: str) -> None:
    commit(upstream, files, message)
    git(upstream, "push", "-q", "origin", "main")


class FakeRuntime:
    def __init__(self, running: int = 0, paused: bool = False, merging: int = 0) -> None:
        self.running = running
        self.merging = merging
        self.paused = paused

    def is_paused(self) -> bool:
        return self.paused

    async def pause(self):
        self.paused = True

    async def resume(self):
        self.paused = False

    def status(self):
        return SimpleNamespace(running=self.running)

    def merge_stages_running(self) -> int:
        return self.merging


class StepsRuntime(FakeRuntime):
    """Reports steps in flight apart from runs: a parked run is `running` with no step."""

    def __init__(self, running: int = 0, steps: int = 0, paused: bool = False) -> None:
        super().__init__(running=running, paused=paused)
        self.steps = steps

    def steps_running(self) -> int:
        return self.steps


class FakeHub:
    def __init__(self, runtimes: dict[str, FakeRuntime]) -> None:
        self.home = open_home()
        self.bus = EventBus()
        self.events: list[dict] = []
        self.bus.publish = self.events.append  # type: ignore[method-assign]
        self.ctxs = {k: SimpleNamespace(id=k, runtime=v) for k, v in runtimes.items()}

    def contexts(self):
        return list(self.ctxs.values())

    def get(self, repo_id):
        return self.ctxs[repo_id]


class Tools:
    """Records npm/uv invocations; `fail_build` makes `npm run build` fail."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail_build = False


@pytest.fixture
def tools(monkeypatch):
    t = Tools()
    real = self_update._run

    def fake(args, cwd, *, timeout=self_update.GIT_TIMEOUT_S):
        if args[0] not in ("npm", "uv"):
            return real(args, cwd, timeout=timeout)
        t.calls.append(list(args))
        if args[:3] == ["npm", "run", "build"]:
            if t.fail_build:
                (Path(args[args.index("--outDir") + 1])).mkdir(parents=True, exist_ok=True)
                raise UpdateError("`npm run build` failed: type error")
            out = Path(args[args.index("--outDir") + 1])
            out.mkdir(parents=True)
            (out / "index.html").write_text("new")
        return ""

    monkeypatch.setattr(self_update, "_run", fake)
    monkeypatch.setattr(self_update, "detect_install", lambda root: (["uv", "sync"], root / "server"))
    return t


def make(repos, runtimes=None, mode="notify", **kw):
    checkout, _ = repos
    save_global_settings(open_home(), GlobalSettings(self_update=mode))
    hub = FakeHub(runtimes if runtimes is not None else {"r": FakeRuntime()})
    restarts: list[int] = []
    smokes: list[Path] = []
    u = SelfUpdater(
        hub, root=checkout, restart=lambda: restarts.append(1), smoke=smokes.append, poll_s=0.01, **{"reload": False, **kw}
    )
    u.restarts, u.smokes = restarts, smokes  # type: ignore[attr-defined]
    return u


def run(coro):
    return asyncio.run(coro)


async def settle(u: SelfUpdater) -> None:
    if u._task is not None:
        await u._task


# ---- detection ---------------------------------------------------------------------------------


def test_up_to_date(repos):
    u = make(repos)
    assert run(u.check()).status == "up_to_date"


def test_available_lists_commit_subjects(repos):
    _, up = repos
    push(up, {"web/src/a.ts": "2"}, "Add the thing")
    push(up, {"README.md": "2"}, "Tweak docs")
    st = run(make(repos).check())
    assert st.status == "available" and st.behind == 2
    assert [c.subject for c in st.commits] == ["Tweak docs", "Add the thing"]
    assert st.needs_reload and not st.needs_restart


def test_not_on_base_blocks(repos):
    checkout, up = repos
    git(checkout, "checkout", "-q", "-b", "feature")
    push(up, {"README.md": "2"}, "x")
    st = run(make(repos).check())
    assert st.status == "blocked" and st.blocker == "not_on_base" and "feature" in (st.reason or "")


def test_uncommitted_changes_block(repos):
    checkout, up = repos
    (checkout / "README.md").write_text("edited")
    (checkout / "untracked.txt").write_text("fine")
    push(up, {"web/src/a.ts": "2"}, "x")
    st = run(make(repos).check())
    assert st.status == "blocked" and st.blocker == "dirty"


def test_untracked_files_do_not_block(repos):
    checkout, up = repos
    (checkout / "untracked.txt").write_text("fine")
    push(up, {"web/src/a.ts": "2"}, "x")
    assert run(make(repos).check()).status == "available"


def test_local_commits_block(repos):
    checkout, up = repos
    commit(checkout, {"local.txt": "1"}, "local work")
    push(up, {"README.md": "2"}, "x")
    st = run(make(repos).check())
    assert st.status == "blocked" and st.blocker == "local_commits"


def test_not_fast_forward_is_refused(repos):
    checkout, up = repos
    commit(checkout, {"local.txt": "1"}, "local work")
    push(up, {"README.md": "2"}, "x")
    git(checkout, "fetch", "-q", "origin", "main")
    with pytest.raises(UpdateError, match="fast-forward"):
        SelfUpdater.fast_forward(checkout, "main")
    assert (checkout / "local.txt").exists()


def test_unrecognised_install_blocks_dependency_change(repos, monkeypatch):
    _, up = repos
    monkeypatch.setattr(self_update, "detect_install", lambda root: None)
    push(up, {"server/uv.lock": "2"}, "bump deps")
    st = run(make(repos).check())
    assert st.status == "blocked" and st.blocker == "manual_deps" and "uv sync" in (st.command or "")


def test_unavailable_cases(repos, tmp_path, monkeypatch):
    u = make(repos, mode="off")
    st = run(u.check())
    assert st.status == "unavailable" and "off" in (st.reason or "")
    # --reload turns it off
    u = make(repos, reload=True)
    assert "reload" in (run(u.check()).reason or "")
    # not a git checkout (a normal install)
    u = make(repos)
    u._root = None
    u._injected = True
    import mifal

    # a scratch dir inside a checkout is not that repo: stop git walking up from it
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve().parent))
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.delenv("GIT_WORK_TREE", raising=False)
    monkeypatch.setattr(mifal, "__file__", str(tmp_path / "site-packages" / "mifal" / "__init__.py"))
    (tmp_path / "site-packages" / "mifal").mkdir(parents=True)
    st = run(u.check())
    assert st.status == "unavailable" and "git checkout" in (st.reason or "")


def test_disabled_without_ui_process(repos, monkeypatch):
    monkeypatch.delenv(self_update.HOST_ENV, raising=False)
    u = SelfUpdater(FakeHub({}))
    assert not u.enabled
    assert u.state().status == "up_to_date"
    assert run(u.check()).status == "unavailable"


# ---- classification ----------------------------------------------------------------------------


def test_classify():
    assert classify(["web/src/a.ts"]).web_changed and not classify(["web/src/a.ts"]).needs_restart
    assert classify(["server/src/mifal/x.py"]).needs_restart
    assert classify(["server/uv.lock"]).deps_changed
    c = classify(["web/package-lock.json"])
    assert c.lock_changed and c.web_changed
    assert not classify(["README.md"]).web_changed


# ---- applying ----------------------------------------------------------------------------------


def apply(u: SelfUpdater, force=False):
    async def go():
        await u.check()
        await u.apply(force=force)
        await settle(u)
        return u.state()

    return run(go())


def test_web_only_update_builds_swaps_dist_and_does_not_restart(repos, tools):
    checkout, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    rt = FakeRuntime()
    u = make(repos, {"r": rt})
    st = apply(u)
    assert st.status == "done" and st.needs_reload
    assert u.restarts == [] and u.smokes == []
    assert tools.calls == [["npm", "run", "build", "--", "--outDir", str(checkout / "web" / ".dist-next"), "--emptyOutDir"]]
    assert (checkout / "web" / "dist" / "index.html").read_text() == "new"
    assert not (checkout / "web" / ".dist-next").exists()
    assert git(checkout, "rev-parse", "HEAD") == git(checkout, "rev-parse", "origin/main")
    assert not rt.paused and not (u.hub.home.root / MARKER_NAME).exists()


def test_lock_change_runs_npm_ci_first(repos, tools):
    _, up = repos
    push(up, {"web/package-lock.json": "{\"a\":1}"}, "deps")
    apply(make(repos))
    assert tools.calls[0] == ["npm", "ci"] and tools.calls[1][:3] == ["npm", "run", "build"]


def test_server_change_smoke_checks_and_restarts_with_marker(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    a, b = FakeRuntime(), FakeRuntime(paused=True)
    u = make(repos, {"a": a, "b": b})
    st = apply(u)
    assert u.smokes and u.restarts == [1]
    assert st.status == "applying" and st.step == "restarting"
    assert tools.calls == []
    marker = json.loads((u.hub.home.root / MARKER_NAME).read_text())
    assert marker["paused"] == ["a"] and marker["from"] and marker["to"]  # only what the update paused
    assert a.paused and b.paused  # still paused until the new process starts


def test_dependency_change_reinstalls(repos, tools):
    _, up = repos
    push(up, {"server/uv.lock": "2"}, "deps")
    u = make(repos)
    apply(u)
    assert tools.calls == [["uv", "sync"]] and u.restarts == [1]


def test_failed_web_build_keeps_dist_and_resumes(repos, tools):
    checkout, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    tools.fail_build = True
    rt = FakeRuntime()
    u = make(repos, {"r": rt})
    st = apply(u)
    assert st.status == "failed" and "type error" in (st.error or "")
    assert (checkout / "web" / "dist" / "index.html").read_text() == "old"
    assert not (checkout / "web" / ".dist-next").exists()
    assert not rt.paused and u.restarts == []
    assert not (u.hub.home.root / MARKER_NAME).exists()


def test_failed_smoke_check_means_no_restart(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = FakeRuntime()
    u = make(repos, {"r": rt})

    def boom(root):
        raise UpdateError("ImportError: nope")

    u._smoke = boom
    st = apply(u)
    assert st.status == "failed" and "ImportError" in (st.error or "") and (st.target or "") in (st.error or "")
    assert u.restarts == [] and not rt.paused
    assert not (u.hub.home.root / MARKER_NAME).exists()


def test_waits_for_running_runs_then_applies(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = FakeRuntime(running=2)
    u = make(repos, {"r": rt})

    async def go():
        await u.check()
        await u.apply()
        for _ in range(50):
            await asyncio.sleep(0.01)
        waiting = u.state()
        assert waiting.status == "waiting" and waiting.running == 2
        assert rt.paused and u.restarts == [] and not (await asyncio.sleep(0) or u.smokes)
        rt.running = 0
        await settle(u)

    run(go())
    assert u.restarts == [1]


def test_parked_runs_do_not_hold_the_update(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = StepsRuntime(running=3, steps=0)  # three runs parked between steps by the pause
    u = make(repos, {"r": rt})
    apply(u)
    assert u.restarts == [1]


def test_waits_for_steps_in_flight_not_for_runs(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = StepsRuntime(running=2, steps=2)
    u = make(repos, {"r": rt})

    async def go():
        await u.check()
        await u.apply()
        for _ in range(50):
            await asyncio.sleep(0.01)
        waiting = u.state()
        assert waiting.status == "waiting" and waiting.running == 2 and u.restarts == []
        rt.steps = 0  # the steps ended; the runs stay `running`, parked
        await settle(u)

    run(go())
    assert u.restarts == [1]


def test_a_user_paused_runtime_with_parked_runs_does_not_wait_and_stays_paused(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = StepsRuntime(running=1, steps=0, paused=True)
    u = make(repos, {"r": rt})
    apply(u)
    assert u.restarts == [1] and rt.paused
    assert json.loads((u.hub.home.root / MARKER_NAME).read_text())["paused"] == []


def test_waits_for_a_running_merge_stage_then_applies(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = FakeRuntime(running=0, merging=1)
    u = make(repos, {"r": rt})

    async def go():
        await u.check()
        await u.apply()
        for _ in range(50):
            await asyncio.sleep(0.01)
        waiting = u.state()
        assert waiting.status == "waiting" and waiting.running == 0 and waiting.merging == 1
        assert u.restarts == []
        rt.merging = 0
        await settle(u)

    run(go())
    assert u.restarts == [1]


def test_force_applies_with_a_running_merge_stage(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    u = make(repos, {"r": FakeRuntime(merging=1)})

    async def go():
        await u.check()
        await u.apply()
        await asyncio.sleep(0.05)
        assert u.state().status == "waiting"
        await u.apply(force=True)
        await settle(u)

    run(go())
    assert u.restarts == [1]


def test_force_applies_with_running_runs(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    rt = FakeRuntime(running=3)
    u = make(repos, {"r": rt})

    async def go():
        await u.check()
        await u.apply()
        await asyncio.sleep(0.05)
        assert u.state().status == "waiting"
        await u.apply(force=True)
        await settle(u)

    run(go())
    assert u.restarts == [1]


def test_force_immediately(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    u = make(repos, {"r": FakeRuntime(running=1)})
    apply(u, force=True)
    assert u.restarts == [1]


def test_runs_waiting_for_review_do_not_block(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    u = make(repos, {"r": FakeRuntime(running=0)})  # a waiting-for-review run is not `running`
    apply(u)
    assert u.restarts == [1]


def test_notify_never_applies_on_its_own(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    u = make(repos, mode="notify")
    st = run(u.check())
    assert st.status == "available" and u._task is None and u.restarts == []


def test_auto_applies_when_idle(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")
    u = make(repos, mode="auto")

    async def go():
        await u.check()
        await settle(u)

    run(go())
    assert u.restarts == [1]


def test_apply_without_update_is_refused(repos):
    u = make(repos)

    async def go():
        await u.check()
        with pytest.raises(SelfUpdater.NotApplicable):
            await u.apply()

    run(go())


def test_precondition_rechecked_at_apply(repos, tools):
    checkout, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    rt = FakeRuntime()
    u = make(repos, {"r": rt})

    async def go():
        await u.check()
        (checkout / "README.md").write_text("dirty now")  # edited while the update was pending
        await u.apply()
        await settle(u)

    run(go())
    assert u.state().status == "failed" and "uncommitted" in (u.state().error or "")
    assert not rt.paused


# ---- startup -----------------------------------------------------------------------------------


def test_marker_resumes_paused_repos_and_is_cleared_on_start(repos, caplog):
    a, b = FakeRuntime(paused=True), FakeRuntime(paused=True)
    u = make(repos, {"a": a, "b": b})
    (u.hub.home.root).mkdir(parents=True, exist_ok=True)
    (u.hub.home.root / MARKER_NAME).write_text(json.dumps({"paused": ["a"], "from": "aaaaaaaaaa", "to": "bbbbbbbbbb"}))
    with caplog.at_level("INFO", logger="mifal.self_update"):
        run(u.finish_restart())
    assert not a.paused and b.paused  # b was paused by the user before the update
    assert not (u.hub.home.root / MARKER_NAME).exists()
    assert "self-update: aaaaaaaaa -> bbbbbbbbb" in caplog.text


def test_hub_start_runs_finish_restart(repos, tmp_path):
    from mifal.hub import Hub

    home = open_home()
    home.root.mkdir(parents=True, exist_ok=True)
    (home.root / MARKER_NAME).write_text(json.dumps({"paused": ["gone"], "from": None, "to": None}))

    async def go():
        hub = Hub(home, start_runtime=False)
        await hub.start()
        await hub.stop()

    run(go())
    assert not (home.root / MARKER_NAME).exists()


# ---- API ---------------------------------------------------------------------------------------


def test_api_state_apply_and_settings(repos, tools, tmp_path):
    _, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    app = create_app(start_runtime=False, web_dist=tmp_path)
    hub = app.state.hub
    hub.updater = make(repos)
    hub.updater.hub = hub
    with TestClient(app) as c:
        assert c.get("/api/update").json()["status"] == "up_to_date"
        assert c.post("/api/update/apply", json={"force": False}).status_code == 409
        run(hub.updater.check())
        body = c.get("/api/update").json()
        assert body["status"] == "available" and body["commits"][0]["subject"] == "ui"
        assert c.post("/api/update/apply", json={"force": False}).status_code == 202
        s = c.get("/api/settings").json()
        assert s["self_update"] == "notify" and s["self_update_interval_s"] == 120
        s["self_update"] = "auto"
        assert c.put("/api/settings", json=s).json()["self_update"] == "auto"
        assert c.put("/api/settings", json={**s, "self_update": "bogus"}).status_code == 422


def test_failed_update_stays_visible_and_can_be_retried(repos, tools):
    _, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    tools.fail_build = True
    u = make(repos)

    async def go():
        await u.check()
        await u.apply()
        await settle(u)
        assert u.state().status == "failed"
        await u.check()  # the next periodic check must not wipe the error
        assert u.state().status == "failed"
        tools.fail_build = False
        await u.apply()
        await settle(u)

    run(go())
    assert u.state().status == "done"


# ---- restart now -------------------------------------------------------------------------------


def restart_now(u: SelfUpdater):
    async def go():
        await u.apply(restart=True)
        await settle(u)
        return u.state()

    return run(go())


def test_restart_when_up_to_date_restarts_without_pulling(repos, tools):
    u = make(repos)
    st = restart_now(u)
    assert u.restarts == [1] and tools.calls == [] and u.smokes == []
    assert st.status == "applying" and st.step == "restarting"
    marker = json.loads((u.hub.home.root / MARKER_NAME).read_text())
    assert marker["paused"] == ["r"]


def test_restart_pulls_and_restarts_even_for_web_only_change(repos, tools):
    checkout, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    u = make(repos)
    restart_now(u)
    assert u.restarts == [1]
    assert tools.calls and tools.calls[0][:3] == ["npm", "run", "build"]
    assert git(checkout, "rev-parse", "HEAD") == git(checkout, "rev-parse", "origin/main")


def test_restart_does_not_wait_for_running_runs(repos, tools):
    u = make(repos, {"r": FakeRuntime(running=3)})
    restart_now(u)
    assert u.restarts == [1]


def test_restart_refused_when_blocked_or_unavailable(repos, tools):
    checkout, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    git(checkout, "checkout", "-b", "feature")
    u = make(repos)
    with pytest.raises(SelfUpdater.NotApplicable):
        run(u.apply(restart=True))
    off = make(repos, mode="off")
    with pytest.raises(SelfUpdater.NotApplicable):
        run(off.apply(restart=True))
    assert u.restarts == [] and off.restarts == []


def test_restart_build_failure_resumes_and_does_not_restart(repos, tools):
    _, up = repos
    push(up, {"web/src/a.ts": "2"}, "ui")
    tools.fail_build = True
    rt = FakeRuntime()
    u = make(repos, {"r": rt})
    st = restart_now(u)
    assert st.status == "failed" and u.restarts == [] and not rt.paused


def test_boot_id_is_stable_and_published(repos):
    u = make(repos)
    assert u.state().boot_id and u.state().boot_id == u.state().boot_id == self_update.BOOT_ID


def test_progress_steps_in_order(repos, tools):
    _, up = repos
    push(up, {"server/src/x.py": "2", "web/src/a.ts": "2"}, "both")
    u = make(repos)
    steps: list[str | None] = []
    orig = u._set

    def spy(state):
        steps.append(state.step)
        orig(state)

    u._set = spy  # type: ignore[method-assign]
    restart_now(u)
    seen = [x for i, x in enumerate(steps) if x and x not in steps[:i]]
    assert seen == ["pausing runs", "updating", "pulling main", "building UI", "checking new code", "restarting"]


def test_api_restart_flag(repos, tools, tmp_path):
    app = create_app(start_runtime=False, web_dist=tmp_path)
    hub = app.state.hub
    hub.updater = make(repos)
    hub.updater.hub = hub
    with TestClient(app) as c:
        assert c.post("/api/update/apply", json={"restart": True}).status_code == 202
        assert c.get("/api/update").json()["boot_id"]


# ---- the drain against a real runtime (harness, fake agents): steps finish, runs park, restart, runs continue ----


def _planner_done_and_parked(h, n):
    def pred():
        try:
            rec = h.record(n)
        except (FileNotFoundError, IndexError):
            return None
        return rec.status == "running" and any(s.node_name == "Planner" and s.status == "succeeded" for s in rec.steps)

    return pred


def _planner_running(h, n):
    def pred():
        try:
            return any(s.node_name == "Planner" and s.status == "running" for s in h.record(n).steps)
        except (FileNotFoundError, IndexError):
            return False

    return pred


def test_update_waits_for_the_step_not_the_run_and_the_parked_run_resumes(repos, tools, tmp_path):
    from engine_stubs import Harness, slow, wait_for

    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")

    async def go():
        h = Harness(tmp_path / "h", responses=[slow("Planner", 0.5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(_planner_running(h, n))
        u = make(repos, {"r": h.rt})
        await u.check()
        await u.apply()
        await wait_for(lambda: u.state().status == "waiting")
        assert u.state().running == 1 and h.rt.is_paused()
        await wait_for(lambda: u.restarts, describe=lambda: f"{u.state()}")  # the step ends; no wait for the next one
        assert h.record(n).status == "running"  # parked between steps, not ended
        assert h.rt.steps_running() == 0 and h.rt.is_paused()
        assert [s.node_name for s in h.record(n).steps if s.status == "running"] == []
        marker = json.loads((u.hub.home.root / MARKER_NAME).read_text())
        assert marker["paused"] == ["r"]
        # the restart (faked): the new process resumes what the update paused
        await h.rt.resume()
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(go())


def test_update_with_a_user_paused_runtime_and_a_parked_run_does_not_wait(repos, tools, tmp_path):
    from engine_stubs import Harness, slow, wait_for

    _, up = repos
    push(up, {"server/src/x.py": "2"}, "server")

    async def go():
        h = Harness(tmp_path / "h", responses=[slow("Planner", 0.3)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(_planner_running(h, n))
        await h.rt.pause()  # the user pauses; the run parks after its step
        await wait_for(_planner_done_and_parked(h, n))
        u = make(repos, {"r": h.rt})
        await u.check()
        await u.apply()
        await wait_for(lambda: u.restarts, describe=lambda: f"{u.state()}")
        assert h.rt.is_paused() and h.record(n).status == "running"
        assert json.loads((u.hub.home.root / MARKER_NAME).read_text())["paused"] == []
        await h.rt.resume()
        await h.rt.run_until_idle(30)
        await h.rt.stop()

    run(go())
