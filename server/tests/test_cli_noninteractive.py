"""The CLI for agents: no prompt without a TTY, no colour off a TTY, `--dry-run`, idempotent re-runs, one-line errors
(docs/cli.md, "Non-interactive use"). Nothing here sleeps, starts a process or touches the real home."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import pytest
import typer
from cli_helpers import add_repo, make_git_repo, sh
from test_service import TOOLS, FakeLaunchctl
from typer.testing import CliRunner

from mifal import brain, cli, cli_help, cli_safe, service
from mifal import issue_client as ic
from mifal.cli import app
from mifal.home import dispose_home_engines, load_global_settings, open_home

runner = CliRunner()
ERROR_LINE = re.compile(r"^error: .+\. next: .+$")


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    for name in ("MIFAL_AGENT", "FORCE_COLOR", "NO_COLOR", "MIFAL_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    yield
    dispose_home_engines()


class RecordingClient:
    """A fake server client that records every POST (a dry run must leave the list empty)."""

    repo = "o-r"
    base = "http://127.0.0.1:8765"

    def __init__(self) -> None:
        self.posts: list[tuple[str, Any]] = []
        self.error: Exception | None = None

    def _url(self, path: str) -> str:
        return f"{self.base}/api/repos/{self.repo}{path}"

    def _raise(self) -> None:
        if self.error is not None:
            raise self.error

    def get(self, path: str) -> Any:
        self._raise()
        if path == "/workflows":
            return [{"meta": {"id": "default", "active_version": 1}, "counts": {"ready": 1}}]
        if path == "/workflows/default/board":
            return {"columns": [{"id": "ready", "kind": "ready", "title": "Ready"}], "cards": [{"number": 3, "title": "Fix it", "column": "ready"}]}
        if path == "/triage":
            return {"items": [{"number": 7, "title": "Crash"}], "recent": []}
        if path == "/deploy/merged":
            return {"tickets": [{"number": 14}], "expect": "abc", "target": {"sha": "2" * 40}, "live": {"known": True, "release": "abc1234"}}
        raise AssertionError(path)

    def get_global(self, path: str) -> Any:
        self._raise()
        return {"tickets": [{"number": 9, "title": "Done", "pr": 12, "url": "u", "merged_at": "2026-01-01T00:00:00Z"}]}

    def post(self, path: str, body: Any = None) -> Any:
        self._raise()
        self.posts.append((path, body))
        if path == "/triage/apply":
            return {"applied": body["numbers"], "skipped": []}
        return {"ticket": "12", "seq": 2, "status": "running"}

    def events(self):
        return ic.EventStream(io.BytesIO())

    def latest_run(self, number: int) -> dict | None:
        self._raise()
        return {"record": {"ticket": "12", "seq": 1, "status": "succeeded", "steps": [], "issue": {"number": 12, "title": "Add x", "url": "u"}}}


@pytest.fixture
def client(monkeypatch) -> RecordingClient:
    c = RecordingClient()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: c)
    monkeypatch.setattr(cli, "_server_client", lambda url, home: c)
    return c


@pytest.fixture
def svc(tmp_path: Path, monkeypatch):
    out: list[str] = []
    s = service.Service(
        home=tmp_path / "home", agents_dir=tmp_path / "agents", launchctl=FakeLaunchctl(), which=TOOLS.get,
        python="/venv/bin/python", workdir=tmp_path / "checkout", platform="darwin", echo=out.append,
        fetch=lambda url: {"version": "0"}, tailscale_check=lambda: True,
    )
    s.lines = out  # type: ignore[attr-defined]
    monkeypatch.setattr(cli, "_service", lambda home: s)
    return s


def _commands() -> dict[str, Any]:
    return {p.removeprefix("mifal "): c for p, c in cli_help._leaves(typer.main.get_command(app), "mifal")}


def _has(cmd: Any, flag: str) -> bool:
    return any(flag in getattr(p, "opts", ()) for p in cmd.params)


# -- no prompt without a TTY -------------------------------------------------------------------------

ASKING = {
    "repo remove": ["repo", "remove", "nope"],
    "service uninstall": ["service", "uninstall"],
    "issue cancel": ["issue", "cancel", "12"],
    "issue close": ["issue", "close", "12"],
    "issue accept-design": ["issue", "accept-design", "12", "--reason", "fine"],
    "triage undo": ["triage", "undo", "7"],
    "deploy merged": ["deploy", "merged"],
}


def test_the_asking_commands_are_the_ones_with_yes():
    with_yes = {path for path, cmd in _commands().items() if _has(cmd, "--yes")}
    assert with_yes == set(ASKING)
    assert all(_has(_commands()[p], "-y") for p in ASKING)


@pytest.mark.parametrize("argv", ASKING.values(), ids=ASKING.keys())
def test_a_command_that_asks_fails_at_once_without_a_terminal(client, svc, argv):
    result = runner.invoke(app, argv, input="")
    assert result.exit_code == 2
    assert result.stderr == "error: this needs confirmation. next: add --yes\n"
    assert client.posts == []
    assert not svc.plist.exists() and svc.launchctl.calls == []


@pytest.mark.parametrize("argv", ASKING.values(), ids=ASKING.keys())
def test_the_confirmation_failure_is_a_json_error_too(client, svc, argv):
    result = runner.invoke(app, [*argv, "--json"], input="")
    assert result.exit_code == 2
    error = json.loads(result.stdout)["error"]
    assert error == {"code": "usage", "message": "this needs confirmation", "next": "add --yes"}


@pytest.mark.parametrize("flag", ["--yes", "-y"])
def test_yes_answers_for_the_asking_commands(client, svc, tmp_path, flag):
    for argv in (ASKING["issue cancel"], ASKING["issue close"], ASKING["issue accept-design"], ASKING["triage undo"]):
        assert runner.invoke(app, [*argv, flag], input="").exit_code == 0, argv
    assert [p for p, _ in client.posts] == [
        "/issues/12/cancel", "/issues/12/review/close", "/issues/12/design-acceptance/accept", "/triage/7/undo",
    ]
    assert runner.invoke(app, ["service", "uninstall", flag], input="").exit_code == 0
    root = make_git_repo(tmp_path / "proj")
    add_repo(root, "proj")
    assert runner.invoke(app, ["repo", "remove", "proj", flag], input="").exit_code == 0
    assert "proj" not in runner.invoke(app, ["repo", "list"]).output


def test_a_terminal_gets_a_prompt(client, monkeypatch):
    monkeypatch.setattr(cli_safe, "stdin_is_tty", lambda: True)
    assert runner.invoke(app, ASKING["issue cancel"], input="n\n").exit_code == 1
    assert client.posts == []
    assert runner.invoke(app, ASKING["issue cancel"], input="y\n").exit_code == 0
    assert [p for p, _ in client.posts] == ["/issues/12/cancel"]


# -- no colour off a TTY -----------------------------------------------------------------------------


@pytest.mark.parametrize("argv", [["board", "show", "default"], ["triage", "list"], ["merged"], ["repo", "list"], ["--help"], ["issue", "--help"]])
@pytest.mark.parametrize("force", [False, True])
def test_no_ansi_codes_off_a_terminal(client, monkeypatch, argv, force):
    if force:  # NO_COLOR wins over FORCE_COLOR
        monkeypatch.setenv("FORCE_COLOR", "1")
        monkeypatch.setenv("NO_COLOR", "1")
    result = runner.invoke(app, argv)
    assert result.exit_code == 0, result.output
    assert "\x1b" not in result.stdout and "\x1b" not in result.stderr


# -- --dry-run ---------------------------------------------------------------------------------------

EXEMPT_FROM_DRY_RUN = {"serve", "ui", "run", "tui", "phone-audit"}  # they start a long-lived process or a screenshot tool


def test_every_writing_command_has_dry_run():
    missing = []
    for path, cmd in _commands().items():
        entry = cli_help.doc_of(cmd)
        writes = entry is not None and not entry.changes.startswith("nothing")
        if writes and path not in EXEMPT_FROM_DRY_RUN and not _has(cmd, "--dry-run"):
            missing.append(path)
    assert missing == []


ISSUE_DRY = [
    ["issue", "answer", "12", "-a", "yes"],
    ["issue", "close", "12"],
    ["issue", "cancel", "12"],
    ["issue", "retry", "12", "--mode", "scratch"],
    ["issue", "accept-design", "12", "--reason", "fine"],
    ["issue", "check-design", "12"],
    ["triage", "set", "7", "--board", "default", "-p", "high"],
    ["triage", "apply", "7", "8"],
    ["triage", "undo", "7"],
]


@pytest.mark.parametrize("argv", ISSUE_DRY, ids=[" ".join(a[:2]) for a in ISSUE_DRY])
def test_dry_run_of_the_server_commands_posts_nothing(client, argv):
    client.error = ic.ServerUnreachable("down", client.base)  # the server is not called at all
    text = runner.invoke(app, [*argv, "--dry-run"], input="")
    assert text.exit_code == 0, text.stderr
    assert text.stdout.startswith("dry run: would ") and "POST /api/repos/o-r/" in text.stdout
    as_json = runner.invoke(app, [*argv, "--dry-run", "--json"], input="")
    document = json.loads(as_json.stdout)
    assert as_json.exit_code == 0 and document["schema"] == 1 and document["dry_run"] is True and len(document["would"]) == 1
    assert client.posts == []


def test_dry_run_refuses_what_the_real_run_refuses(client):
    assert runner.invoke(app, ["issue", "retry", "12", "--mode", "bogus", "--dry-run"]).exit_code == 2
    assert runner.invoke(app, ["issue", "accept-design", "12", "--reason", " ", "--dry-run"]).exit_code == 2


def test_dry_run_of_the_repo_commands_changes_nothing(tmp_path):
    root = make_git_repo(tmp_path / "proj")
    listed = lambda: runner.invoke(app, ["repo", "list", "--json"]).stdout  # noqa: E731
    before = listed()
    result = runner.invoke(app, ["repo", "add", str(root), "--id", "proj", "--dry-run"])
    assert result.exit_code == 0, result.stderr
    assert "dry run: would register" in result.stdout and "queue the explorer" in result.stdout
    assert not (root / ".mifal").exists() and listed() == before
    document = json.loads(runner.invoke(app, ["repo", "add", str(root), "--dry-run", "--no-explore", "--json"]).stdout)
    assert document["dry_run"] is True and not any("explorer" in w for w in document["would"])
    assert not (root / ".mifal").exists() and listed() == before

    add_repo(root, "proj")
    before = listed()
    for argv in (["repo", "rename", "proj", "other", "--dry-run"], ["repo", "remove", "proj", "--dry-run"]):
        result = runner.invoke(app, argv, input="")
        assert result.exit_code == 0 and result.stdout.startswith("dry run: would "), (argv, result.stderr)
        assert listed() == before
    assert runner.invoke(app, ["repo", "remove", "ghost", "--dry-run"]).exit_code == 4
    # the dry run of an add that would fail says so
    assert runner.invoke(app, ["repo", "add", str(tmp_path / "missing"), "--dry-run"]).exit_code == 1


def test_dry_run_of_the_service_commands_changes_nothing(svc):
    for verb in ("install", "uninstall", "start", "stop", "restart"):
        result = runner.invoke(app, ["service", verb, "--dry-run"], input="")
        assert result.exit_code == 0 and result.stdout.startswith("dry run: would "), (verb, result.stderr)
    assert not svc.plist.exists() and svc.launchctl.calls == []
    document = json.loads(runner.invoke(app, ["service", "install", "--dry-run", "--tailscale", "--json"]).stdout)
    assert document["dry_run"] is True and any("tailscale" in w for w in document["would"])
    assert not load_global_settings(open_home(None)).tailscale_serve


def test_dry_run_of_the_tailscale_commands_changes_nothing(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("tailscale must not run in a dry run")

    monkeypatch.setattr(cli.ts_mod, "Tailscale", boom)
    before = load_global_settings(open_home(None))
    for argv in (["off"], ["allow", "a@x.com"], ["disallow", "a@x.com"]):
        result = runner.invoke(app, ["tailscale", *argv, "--dry-run"])
        assert result.exit_code == 0 and result.stdout.startswith("dry run: would "), (argv, result.stderr)
    assert load_global_settings(open_home(None)) == before


def test_dry_run_of_the_brain_commands_changes_nothing(tmp_path):
    repo = make_git_repo(tmp_path / "repo")
    (repo / ".mifal").mkdir(exist_ok=True)
    (repo / "server.py").write_text("x")
    vault = tmp_path / "vault"
    brain.Vault(vault).ensure()
    note = vault / "repos" / "o" / "n" / "gotchas" / "cites.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\ntype: gotcha\n---\n# Cites\n\nSee `server.py`.\n")
    sh("git", "add", "-A", cwd=vault)
    sh("git", "-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-m", "note", cwd=vault)
    head = lambda: sh_out("git", "rev-parse", "HEAD", cwd=vault) + sh_out("git", "status", "--porcelain", "--branch", cwd=vault)  # noqa: E731
    branches = lambda: sh_out("git", "branch", "--list", cwd=vault)  # noqa: E731
    before, before_branches = head(), branches()
    argv = ["brain", "scope-notes", "--repo", "o/n", "--repo-dir", str(repo), "--vault", str(vault), "--dry-run", "--json"]
    document = json.loads(runner.invoke(app, argv).stdout)
    assert document["dry_run"] is True and "repos/o/n/gotchas/cites.md" in document["would"][0]
    assert head() == before and branches() == before_branches and "paths" not in note.read_text()
    assert not (vault / ".mifal-pending").exists()

    result = runner.invoke(app, ["brain", "rebuild-usage", "--repo-dir", str(repo), "--dry-run"])
    assert result.exit_code == 0 and result.stdout.startswith("dry run: would recount"), result.stderr
    assert not (repo / ".mifal" / "mifal.db").exists()


def sh_out(*args: str, cwd: Path) -> str:
    import subprocess

    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


# -- idempotent re-runs ------------------------------------------------------------------------------


def test_repo_add_twice_changes_nothing(tmp_path):
    root = make_git_repo(tmp_path / "proj")
    first = runner.invoke(app, ["repo", "add", str(root), "--id", "proj", "--no-explore"])
    assert first.exit_code == 0 and "Added repo proj" in first.stdout
    again = runner.invoke(app, ["repo", "add", str(root), "--id", "proj"])  # explore is on: it must not queue a run
    assert again.exit_code == 0 and "already registered" in again.stdout and "nothing to do" in again.stdout
    assert "Explore run" not in again.stdout
    rows = json.loads(runner.invoke(app, ["repo", "list", "--json"]).stdout)["repos"]
    assert [r["id"] for r in rows] == ["proj"]
    document = json.loads(runner.invoke(app, ["repo", "add", str(root), "--json"]).stdout)
    assert document["ok"] is True and document["already"] is True and document["repo"]["id"] == "proj"
    assert document["explore_run"] is None
    # another id for a registered path is the same repo, not a new one
    assert runner.invoke(app, ["repo", "add", str(root), "--id", "second", "--no-explore"]).exit_code == 0
    assert len(json.loads(runner.invoke(app, ["repo", "list", "--json"]).stdout)["repos"]) == 1


def test_a_taken_id_is_still_an_error_with_a_next(tmp_path):
    add_repo(make_git_repo(tmp_path / "one"), "one")
    two = make_git_repo(tmp_path / "two")
    result = runner.invoke(app, ["repo", "add", str(two), "--id", "one", "--no-explore"])
    assert result.exit_code == 1 and ERROR_LINE.match(result.stderr.strip()), result.stderr


def test_service_install_twice_changes_nothing(svc):
    assert runner.invoke(app, ["service", "install"]).exit_code == 0
    plist, calls = svc.plist.read_bytes(), list(svc.launchctl.calls)
    lines = len(svc.lines)
    again = runner.invoke(app, ["service", "install"])
    assert again.exit_code == 0
    assert any("nothing to change" in line for line in svc.lines[lines:])
    assert svc.plist.read_bytes() == plist
    assert [c for c in svc.launchctl.calls[len(calls):] if c[1] != "print"] == []


# -- errors say what next ----------------------------------------------------------------------------


def _one_line(result, exit_code: int, next_: str | None = None) -> str:
    assert result.exit_code == exit_code, (result.stdout, result.stderr)
    err = result.stderr
    assert err.count("\n") == 1 and ERROR_LINE.match(err.strip()), err
    assert "Traceback" not in err
    if next_ is not None:
        assert err.strip().endswith(f"next: {next_}"), err
    return err


def test_server_down(client):
    client.error = ic.ServerUnreachable("refused", "http://127.0.0.1:8765")
    err = _one_line(runner.invoke(app, ["issue", "status", "12"]), 3, "mifal serve")
    assert err.startswith("error: mifal serve is not reachable at http://127.0.0.1:8765. ")
    _one_line(runner.invoke(app, ["merged"]), 3, "mifal serve")
    _one_line(runner.invoke(app, ["issue", "cancel", "12", "--yes"]), 3, "mifal serve")


def test_unknown_repo(tmp_path, monkeypatch):
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    monkeypatch.chdir(folder)
    err = _one_line(runner.invoke(app, ["issue", "status", "12"]), 4)
    assert f"no registered repo contains {folder.resolve()}" in err and f"next: mifal repo add {folder.resolve()}" in err
    _one_line(runner.invoke(app, ["repo", "remove", "ghost", "--yes"]), 4, "mifal repo list")
    _one_line(runner.invoke(app, ["doctor", "--repo", "ghost"]), 4, "mifal repo list")


def test_unknown_issue(client):
    client.error = ic.ApiError(404, "issue 99 not found")
    err = _one_line(runner.invoke(app, ["issue", "status", "99"]), 4)
    assert "issue 99 not found" in err


def test_gh_not_logged_in(client):
    client.error = ic.ApiError(502, "gh is not logged in: run `gh auth login`")
    err = _one_line(runner.invoke(app, ["triage", "apply", "7"]), 1, "gh auth login")
    assert err.startswith("error: gh is not logged in. ")


def test_a_409(client):
    client.error = ic.ApiError(409, "the run is busy")
    err = _one_line(runner.invoke(app, ["issue", "cancel", "12", "--yes"]), 5, "mifal issue status 12")
    assert "the server refused: the run is busy" in err
    _one_line(runner.invoke(app, ["triage", "undo", "7", "--yes"]), 5, "mifal triage list")
    document = json.loads(runner.invoke(app, ["issue", "cancel", "12", "--yes", "--json"]).stdout)["error"]
    assert document == {"code": "refused", "message": "the server refused: the run is busy", "next": "mifal issue status 12"}


def test_an_agent_refusal_is_a_one_line_error(client, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    _one_line(runner.invoke(app, ["issue", "cancel", "12", "--yes"]), 5, "ask the person to run it")


def test_an_unexpected_exception_has_no_traceback(client, monkeypatch):
    client.error = RuntimeError("boom")
    result = runner.invoke(app, ["board", "list"])
    err = _one_line(result, 1)
    assert "RuntimeError: boom" in err
    monkeypatch.setenv("MIFAL_DEBUG", "1")
    debug = runner.invoke(app, ["board", "list"])
    assert isinstance(debug.exception, RuntimeError)
