"""Issue #636: sandboxes (docs/sandbox.md): the script contract, one job at a time, fresh data, the default and the
migration of `sandbox_start`. Every repo lives under `tmp_path`; waits poll with a deadline."""

from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sandbox_helpers import SERVE, make_sandbox
from sandbox_helpers import script as sb_script

from mifal import sandbox as sb
from mifal.config import load_project
from mifal.db import create_tables, make_engine
from mifal.schemas import SandboxJobRef


@pytest.fixture
def project(tmp_path: Path):
    return load_project(make_git_repo(tmp_path / "repo"))


@pytest.fixture
def engine(project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    return eng


def call(project, name: str, sub: str, args=(), timeout_s: float | None = 20, cwd: Path | None = None):
    return sb.run(project, sb.new_target(project, name), sub, args, cwd=cwd, timeout_s=timeout_s)


def poll(check, what: str, seconds: float = 20.0) -> None:
    stop = threading.Event()
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, what
        stop.wait(0.05)


# -- the script contract ----------------------------------------------------------------------------


def test_valid_json_is_the_result(project):
    make_sandbox(project, script=sb_script('up) emit ok "all good" "a hint" ;;'))
    res = call(project, "local", "up", ["abc", str(project.root)])
    assert (res.status, res.summary, res.logs_hint) == ("ok", "all good", "a hint")


def test_the_last_json_object_wins_and_other_output_is_ignored(project):
    make_sandbox(project, script=sb_script('up) echo "building..."; echo "warning" >&2; emit ok "done" ;;'))
    assert call(project, "local", "up").summary == "done"


def test_garbage_output_is_a_failure(project):
    make_sandbox(project, script=sb_script('up) echo "{not json"; echo oops >&2 ;;'))
    res = call(project, "local", "up")
    assert res.status == "failed" and "printed no valid JSON result" in res.summary
    assert "oops" in (res.logs_hint or "")


def test_a_non_zero_exit_with_an_ok_object_is_a_failure(project):
    make_sandbox(project, script=sb_script('up) emit ok "fine"; exit 4 ;;'))
    res = call(project, "local", "up")
    assert res.status == "failed" and "exited with code 4" in res.summary


def test_a_non_zero_exit_without_json_is_a_failure(project):
    make_sandbox(project, script=sb_script('up) echo boom >&2; exit 3 ;;'))
    res = call(project, "local", "up")
    assert res.status == "failed" and "exited with code 3 and printed no JSON result" in res.summary
    assert "boom" in (res.logs_hint or "")


def test_an_unknown_status_is_a_failure(project):
    make_sandbox(project, script=sb_script('''up) echo '{"status": "maybe"}' ;;'''))
    assert call(project, "local", "up").status == "failed"


def test_a_timeout_kills_the_whole_process_group(project):
    folder = make_sandbox(project, script=sb_script('up) sleep 300 & echo $! > "$MIFAL_SANDBOX_DIR/child.pid"; wait ;;'))
    res = call(project, "local", "up", timeout_s=1)
    assert res.status == "failed" and "timed out after 1s and was killed" in res.summary
    child = int((folder / "child.pid").read_text())

    def gone() -> bool:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return True
        return False

    poll(gone, "the child of the script is still running")


def test_an_app_left_running_does_not_hold_the_call_open(project):
    """The script starts the app in the background and returns: its output goes to files, not to mifal's pipe."""
    folder = make_sandbox(project, script=sb_script(
        'up) (sleep 300 >/dev/null 2>&1 & echo $! > "$MIFAL_SANDBOX_DIR/app.pid"); emit ok started ;;\n'
        'down) kill "$(cat "$MIFAL_SANDBOX_DIR/app.pid")"; emit ok stopped ;;',
    ))
    assert call(project, "local", "up", timeout_s=20).status == "ok"
    assert call(project, "local", "down").status == "ok"
    assert (folder / "app.pid").exists()


def test_the_script_gets_the_mifal_variables_and_only_the_allowed_environment(project, monkeypatch):
    (project.root / ".env").write_text("SB_NOTE=visible\nSB_TOKEN=tok-0123456789abcdef\nOTHER_VAR=nope\n")
    monkeypatch.setenv("NOT_ALLOWED_VAR", "leaky")
    folder = make_sandbox(
        project, yaml_text="env: [SB_NOTE, SB_TOKEN]\n",
        script=sb_script(
            'status) emit ok "$MIFAL_SANDBOX_NAME|$MIFAL_SANDBOX_PORT|$MIFAL_SANDBOX_URL|$MIFAL_SANDBOX_DIR'
            '|${SB_NOTE:-unset}|${NOT_ALLOWED_VAR:-unset}|${OTHER_VAR:-unset}|${SB_TOKEN:-unset}" ;;',
        ),
    )
    target = sb.new_target(project, "local")
    res = sb.run(project, target, "status", timeout_s=20)
    name, port, url, directory, note, leaked, other, token = res.summary.split("|")
    assert (name, port, url, directory) == ("local", str(target.port), f"http://127.0.0.1:{target.port}", str(folder))
    assert (note, leaked, other) == ("visible", "unset", "unset")  # the sandbox's own names pass, nothing else
    assert "tok-0123456789abcdef" not in res.summary and token == "«redacted»"  # and the secret is hidden


def test_the_url_may_use_the_port(project):
    make_sandbox(project)
    (sb.sandbox_dir(project, "local") / "sandbox.yaml").write_text("url: 'https://box-{port}.example'\n")
    target = sb.new_target(project, "local")
    assert target.url == f"https://box-{target.port}.example"


def test_a_missing_script_is_a_failure(project):
    folder = make_sandbox(project)
    (folder / "sandbox.sh").unlink()
    res = call(project, "local", "up")
    assert res.status == "failed" and "sandbox.sh is missing" in res.summary
    assert sb.problems(project, "local") == [".mifal/sandbox/local/sandbox.sh is missing"]


# -- config, names ------------------------------------------------------------------------------


def test_the_config_is_validated(project):
    make_sandbox(project, "good")
    root = sb.sandbox_root(project)
    (root / "Bad_Name").mkdir()  # not a sandbox name: ignored
    assert sb.names(project) == ["good"]
    cfg = sb.load_config(project, "good")
    assert (cfg.kind, cfg.ready_timeout_s, cfg.env) == ("local", 30, [])
    for text in ("kind: docker\n", "ready_timeout_s: 0\n", "env: [not-a-name]\n", "- a list\n"):
        (root / "good" / "sandbox.yaml").write_text(text)
        with pytest.raises(sb.SandboxError):
            sb.load_config(project, "good")
        assert sb.problems(project, "good")
    (root / "good" / "sandbox.yaml").write_text("kind: ssh\nhost: box.example\n")
    with pytest.raises(sb.SandboxError, match="remote_dir"):  # the ssh kind needs its keys (#638)
        sb.load_config(project, "good")
    (root / "good" / "sandbox.yaml").write_text("kind: ssh\nhost: box.example\nremote_dir: ~/sb/x\nremote_port: 8000\nfuture: 1\n")
    cfg = sb.load_config(project, "good")  # unknown keys are kept
    assert cfg.kind == "ssh" and cfg.host == "box.example" and cfg.model_extra == {"future": 1}
    with pytest.raises(sb.SandboxNotFound):
        sb.load_config(project, "missing")
    with pytest.raises(sb.SandboxNotFound):
        sb.load_config(project, "../prod")


def test_the_default_sandbox(project, engine):
    assert sb.get_default(project, engine) == ""
    make_sandbox(project, "bravo")
    make_sandbox(project, "alpha")
    assert sb.get_default(project, engine) == "alpha"  # the first one
    make_sandbox(project, "local")
    assert sb.get_default(project, engine) == "local"
    sb.set_default(project, engine, "bravo")
    assert sb.get_default(project, engine) == "bravo"
    assert sb.get_default(project, engine, "dev") == "bravo"
    sb.set_setting(engine, sb.board_key("dev"), "alpha")  # a board names its own
    assert sb.get_default(project, engine, "dev") == "alpha" and sb.get_default(project, engine, "other") == "bravo"
    sb.set_setting(engine, sb.DEFAULT_KEY, "gone")  # a default that no longer exists falls back
    assert sb.get_default(project, engine) == "local"
    with pytest.raises(sb.SandboxNotFound):
        sb.set_default(project, engine, "nope")


# -- one job at a time --------------------------------------------------------------------------------


def test_a_second_job_waits_and_is_told_who_holds_the_sandbox(project, engine):
    make_sandbox(project)
    first = SandboxJobRef(holder="verify job A", kind="verify")
    second = SandboxJobRef(holder="verify job B", kind="verify")
    sb.acquire(project, "local", first)
    told, got, said = threading.Event(), threading.Event(), []

    def wait_for_it() -> None:
        sb.acquire(project, "local", second, on_wait=lambda text: (said.append(text), told.set()))
        got.set()

    thread = threading.Thread(target=wait_for_it, name="test-second-job")
    thread.start()
    try:
        assert told.wait(20)
        assert said == ["waiting for sandbox local, held by verify job A"]
        assert not got.is_set() and sb.holder_of(project, "local") == first
        view = sb.views(project, engine)[0]
        assert view.status == "busy" and view.held_by == first and view.last_job is None
    finally:
        sb.release(project, "local")
    assert got.wait(20)
    assert sb.holder_of(project, "local") == second
    assert sb.views(project, engine)[0].held_by == second
    sb.release(project, "local")
    thread.join(20)
    assert sb.holder_of(project, "local") is None
    assert sb.views(project, engine)[0].held_by is None


@pytest.mark.parametrize("kind", ["verify", "test", "delete"])
def test_held_by_is_the_holder_of_any_kind_and_last_job_stays_the_last_verify(project, engine, kind):
    make_sandbox(project)
    last = SandboxJobRef(holder="verify job 1", kind="verify")
    holder = SandboxJobRef(holder=f"{kind} holder", kind=kind)
    sb.acquire(project, "local", holder)
    try:
        view = sb.view_of(project, "local", "local", last)
        assert view.held_by == holder and view.last_job == last
    finally:
        sb.release(project, "local")
    assert sb.view_of(project, "local", "local", last).held_by is None


def test_a_job_that_cannot_wait_gets_sandbox_busy(project):
    make_sandbox(project)
    sb.acquire(project, "local", SandboxJobRef(holder="verify job A"))
    try:
        with pytest.raises(sb.SandboxBusy, match="sandbox local is in use by verify job A"):
            sb.acquire(project, "local", SandboxJobRef(holder="x"), wait_s=0)
    finally:
        sb.release(project, "local")
    sb.acquire(project, "local", SandboxJobRef(holder="x"), wait_s=0)
    sb.release(project, "local")


def test_sandboxes_are_held_one_by_one(project):
    make_sandbox(project, "one")
    make_sandbox(project, "two")
    sb.acquire(project, "one", SandboxJobRef(holder="A"))
    try:
        sb.acquire(project, "two", SandboxJobRef(holder="B"), wait_s=0)  # another sandbox is free
        sb.release(project, "two")
    finally:
        sb.release(project, "one")


def test_delete_is_refused_while_a_job_uses_the_sandbox(project):
    folder = make_sandbox(project)
    sb.acquire(project, "local", SandboxJobRef(holder="verify job A"))
    try:
        with pytest.raises(sb.SandboxBusy, match="in use by verify job A"):
            sb.delete(project, "local")
    finally:
        sb.release(project, "local")
    with pytest.raises(sb.SandboxBusy, match="in use by verify job B"):
        sb.delete(project, "local", in_use_by=lambda: "verify job B")  # a verify that waits for it counts too
    assert folder.is_dir()
    sb.delete(project, "local")
    assert not folder.exists()
    with pytest.raises(sb.SandboxNotFound):
        sb.delete(project, "local")


# -- fresh data -----------------------------------------------------------------------------------


def test_up_serves_the_checkout_and_down_removes_the_data(project, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "index.html").write_text("fresh")
    folder = make_sandbox(project)
    said: list[str] = []
    target = sb.new_target(project, "local")
    res = sb.start_and_wait(project, target, "abc1234", work, said.append)
    try:
        assert res.status == "ok", said
        with urllib.request.urlopen(target.url, timeout=5) as resp:
            assert resp.read() == b"fresh"
        assert (folder / "data" / "app.pid").exists()
        assert sb.run(project, target, "status", timeout_s=20).status == "ok"
        assert isinstance(sb.logs_text(project, target), str)  # never raises
    finally:
        down = sb.bring_down(project, target, said.append)
    assert down.status == "ok" and not (folder / "data").exists()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(target.url, timeout=2)
    assert sb.run(project, target, "status", timeout_s=20).status == "failed"


def test_up_starts_from_empty_data(project, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    folder = make_sandbox(project)
    (folder / "data").mkdir()
    (folder / "data" / "leftover.db").write_text("what a crashed verify left")
    target = sb.new_target(project, "local")
    try:
        assert sb.run(project, target, "up", ["abc", str(work)], cwd=work, timeout_s=20).status == "ok"
        assert not (folder / "data" / "leftover.db").exists()
    finally:
        sb.run(project, target, "down", timeout_s=20)
    assert not (folder / "data").exists()


# -- migration --------------------------------------------------------------------------------------


def write_prod_yaml(project, text: str) -> None:
    d = project.mifal_dir / "prod"
    d.mkdir(parents=True, exist_ok=True)
    (d / "prod.yaml").write_text(text, encoding="utf-8")


def test_sandbox_start_becomes_the_local_sandbox_once(project, engine, tmp_path):
    prod_yaml = f"url: https://prod.example\nsandbox_start: {SERVE}\nsandbox_url: 'http://127.0.0.1:{{port}}/'\nsandbox_ready_timeout_s: 45\n"
    write_prod_yaml(project, prod_yaml)
    assert sb.migrate_sandbox_start(project, engine) is True
    assert sb.names(project) == ["local"] and sb.get_default(project, engine) == "local"
    cfg = sb.load_config(project, "local")
    assert (cfg.kind, cfg.url, cfg.ready_timeout_s) == ("local", "http://127.0.0.1:{port}/", 45)
    assert os.access(sb.sandbox_dir(project, "local") / "sandbox.sh", os.X_OK)
    assert (project.mifal_dir / "prod" / "prod.yaml").read_text() == prod_yaml  # prod.yaml keeps its keys
    assert "/.mifal/sandbox/" in (project.root / ".git" / "info" / "exclude").read_text().splitlines()
    # once: a later edit or a new start leaves the folder alone
    (sb.sandbox_dir(project, "local") / "sandbox.yaml").write_text("kind: local\nready_timeout_s: 5\n")
    assert sb.migrate_sandbox_start(project, engine) is False
    assert sb.load_config(project, "local").ready_timeout_s == 5
    # even when every sandbox was deleted again: the folder `.mifal/sandbox/` still exists
    sb.delete(project, "local")
    assert sb.migrate_sandbox_start(project, engine) is False and sb.names(project) == []


def test_the_migrated_sandbox_runs_the_command_in_the_checkout(project, engine, tmp_path):
    write_prod_yaml(project, f"sandbox_start: {SERVE}\nsandbox_ready_timeout_s: 30\n")
    sb.migrate_sandbox_start(project, engine)
    work = tmp_path / "work"
    work.mkdir()
    (work / "index.html").write_text("migrated")
    said: list[str] = []
    target = sb.new_target(project, "local")
    res = sb.start_and_wait(project, target, "abc1234", work, said.append)
    try:
        assert res.status == "ok", said
        with urllib.request.urlopen(target.url, timeout=5) as resp:
            assert resp.read() == b"migrated"
    finally:
        assert sb.bring_down(project, target).status == "ok"
    assert not (sb.sandbox_dir(project, "local") / "data").exists()
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(target.url, timeout=2)


def test_the_command_is_not_interpolated_into_the_script(project, engine):
    write_prod_yaml(project, "sandbox_start: \"echo 'it''s' $(whoami) \\\"quoted\\\"\"\n")
    sb.migrate_sandbox_start(project, engine)
    script = (sb.sandbox_dir(project, "local") / "sandbox.sh").read_text()
    assert "whoami" not in script and "whoami" in (sb.sandbox_dir(project, "local") / "start.cmd").read_text()


@pytest.mark.parametrize("prod_yaml", [None, "url: https://prod.example\n", "sandbox_start: '   '\n", "sandbox_start: [broken\n"])
def test_nothing_to_migrate(project, engine, prod_yaml):
    if prod_yaml is not None:
        write_prod_yaml(project, prod_yaml)
    assert sb.migrate_sandbox_start(project, engine) is False
    assert not sb.sandbox_root(project).exists()


def test_an_existing_sandbox_folder_is_left_alone(project, engine):
    write_prod_yaml(project, f"sandbox_start: {SERVE}\n")
    make_sandbox(project, "mine")
    assert sb.migrate_sandbox_start(project, engine) is False
    assert sb.names(project) == ["mine"]


def test_opening_a_repo_migrates_it(tmp_path, web_dist):
    project = load_project(make_git_repo(tmp_path / "repo"))
    write_prod_yaml(project, f"sandbox_start: {SERVE}\n")
    with app_client(project, web_dist) as c:
        assert sb.names(ctx_of(c).project) == ["local"]
        assert [s["name"] for s in c.get(f"{R}/sandboxes").json()] == ["local"]
