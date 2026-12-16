"""Agent-first `--help` for every command, `--help-human`, `mifal help --all`, and the shared exit codes (docs/cli.md)."""

from __future__ import annotations

import re

import pytest
import typer
from cli_helpers import runner
from typer.core import TyperGroup

from mifal import cli, cli_help
from mifal import issue_client as ic
from mifal.cli import app

ANSI = re.compile(r"\x1b|\[\d+(;\d+)*m")


def _walk(cmd, path: str):
    yield path, cmd
    if isinstance(cmd, TyperGroup):
        for name, sub in cmd.commands.items():
            yield from _walk(sub, f"{path} {name}")


def _all():
    return list(_walk(typer.main.get_command(app), "mifal"))


def _leaves():
    return [(p, c) for p, c in _all() if not isinstance(c, TyperGroup)]


def _help(path: str, env: dict[str, str] | None = None) -> str:
    argv = [*path.split()[1:], "--help"]
    res = runner.invoke(app, argv, env=env)
    assert res.exit_code == 0, (path, res.output)
    return res.output


def test_the_walk_sees_the_commands():
    paths = [p for p, _ in _leaves()]
    assert "mifal issue watch" in paths and "mifal board show" in paths and "mifal help" in paths and len(paths) > 40


@pytest.mark.parametrize("path", [p for p, _ in _all()])
def test_every_command_has_agent_help(path):
    text = _help(path)
    lines = text.splitlines()
    assert lines[0].startswith(path), text  # usage first
    assert len(lines) > 1 and lines[1].strip(), text  # then a summary
    assert not ANSI.search(text), text
    assert not cli_help.has_box(text), text
    cmd = dict(_all())[path]
    if isinstance(cmd, TyperGroup):
        assert "commands:" in text
        return
    for field in ("exit:", "changes:", "example:"):
        assert any(line.startswith(field) for line in lines), (path, field)


def missing_help_fields(commands) -> list[str]:
    """One message per missing agent help field of `(path, command)` pairs, saying what to add and where (#987)."""
    missing = []
    for path, cmd in commands:
        entry = cli_help.doc_of(cmd)
        if entry is None:
            missing.append(f"`{path}` has no agent help: add `@doc(changes=..., needs=..., output=..., example=...)` in cli.py")
            continue
        for field in ("changes", "output", "example", "exit"):
            if not getattr(entry, field).strip():
                missing.append(f"`{path}` has no `{field}:` agent help field; add it to its `@doc(...)` in cli.py")
        if not entry.example.startswith("mifal "):
            missing.append(f"`{path}`: the `example:` must be a mifal command")
    return missing


def test_every_command_declares_its_fields():
    missing = missing_help_fields(_leaves())
    assert not missing, "\n".join(missing)


def test_a_command_without_help_fields_fails_the_check_naming_the_field():
    fake = typer.Typer()

    @fake.command()
    def bare() -> None:
        """A fake command."""

    cmd = typer.main.get_command(fake)
    messages = missing_help_fields([("mifal bare", cmd)])
    assert messages and "`mifal bare`" in messages[0] and "@doc" in messages[0]


def test_help_is_the_same_in_a_terminal_wide_narrow_and_with_colour(monkeypatch):
    plain = _help("mifal issue watch")
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert _help("mifal issue watch") == plain
    assert _help("mifal issue watch", env={"COLUMNS": "30"}) == plain
    assert _help("mifal issue watch", env={"COLUMNS": "300"}) == plain
    assert not ANSI.search(plain)


def test_the_format_follows_the_issue():
    text = _help("mifal issue watch")
    lines = text.splitlines()
    assert lines[0] == "mifal issue watch N [--trace] [-r REPO] [--url URL] [--home PATH] [--json]"
    assert lines[2] == "args:" and lines[3].lstrip().startswith("N ") and "int, required" in lines[3]
    assert "options:" in lines
    order = [next(i for i, line in enumerate(lines) if line.startswith(f)) for f in ("output:", "exit:", "changes:", "needs:", "example:")]
    assert order == sorted(order)
    assert "exit: 0 run succeeded, 1 run failed or was cancelled or the server refused the request, 4 no such repo or issue" in text
    assert "changes: nothing (read-only)" in text
    assert "example: mifal issue watch 42 --trace" in text


def test_an_empty_field_is_left_out():
    text = _help("mifal version")
    assert "needs:" not in text and "args:" not in text
    assert [line.split()[0] for line in text.split("options:\n", 1)[1].splitlines() if line.startswith("  ")] == ["--json"]


def test_help_human_prints_the_boxed_help():
    res = runner.invoke(app, ["issue", "watch", "--help-human"])
    assert res.exit_code == 0 and "Usage:" in res.output and "Arguments:" in res.output
    assert "changes:" not in res.output
    res = runner.invoke(app, ["--help-human"])
    assert res.exit_code == 0 and "Usage:" in res.output and "Commands:" in res.output


def test_root_help_lists_every_command_the_exit_codes_and_help_all():
    text = _help("mifal")
    for path, cmd in _leaves():
        if not cmd.hidden:
            assert path[len("mifal ") :] in text, path
    for code, meaning in cli_help.EXIT_CODES:
        assert f"{code}" in text and meaning in text
    assert "mifal help --all" in text
    assert "phone-audit" in text and "\n  ui " not in text  # hidden commands stay out of the list


def test_help_all_and_markdown():
    res = runner.invoke(app, ["help", "--all"])
    assert res.exit_code == 0 and not ANSI.search(res.output)
    for path, cmd in _leaves():
        assert cmd.hidden or path in res.output, path
    assert "mifal ui" not in res.output  # the deprecated alias stays out of the listing
    md = runner.invoke(app, ["help", "--all", "--markdown"])
    assert md.exit_code == 0 and "## mifal issue watch" in md.output and "```text" in md.output


def test_help_for_one_command_equals_its_help():
    assert runner.invoke(app, ["help", "issue", "watch"]).output == _help("mifal issue watch")
    assert runner.invoke(app, ["help", "nope"]).exit_code == 4
    assert runner.invoke(app, ["help", "--markdown"]).exit_code == 2


def test_completion_still_lists_the_commands():
    zsh = runner.invoke(app, ["completion", "zsh"])
    assert zsh.exit_code == 0 and "_MIFAL_COMPLETE" in zsh.output


# -- shared exit codes ---------------------------------------------------------------------------------


class _Client:
    repo = "o-r"

    def __init__(self, error: Exception | None = None, runs: dict | None = None) -> None:
        self.error = error
        self.runs = runs

    def latest_run(self, number: int):
        if self.error:
            raise self.error
        return self.runs

    def get(self, path: str):
        if self.error:
            raise self.error
        return []

    get_global = get

    def post(self, path: str, body=None):
        if self.error:
            raise self.error
        return {}


def _use(monkeypatch, client: _Client) -> None:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)


def test_exit_code_table_matches_the_docs_constants():
    assert [c for c, _ in cli_help.EXIT_CODES] == [0, 1, 2, 3, 4, 5, 130]
    assert (cli.EXIT_AGENT_REFUSED, cli.EXIT_NOT_WAITING) == (5, 5)


@pytest.mark.parametrize("argv", [["issue", "status", "7"], ["board", "show", "default"], ["board", "list"], ["merged"]])
def test_server_down_exits_3(monkeypatch, argv):
    _use(monkeypatch, _Client(ic.ServerUnreachable("connection refused")))
    monkeypatch.setattr(cli, "_server_client", lambda url, home: _Client(ic.ServerUnreachable("connection refused")))
    res = runner.invoke(app, argv)
    assert res.exit_code == 3 and "mifal serve" in res.output, argv


def test_server_down_for_real_exits_3(tmp_path):
    res = runner.invoke(app, ["issue", "status", "7", "--repo", "x", "--url", "http://127.0.0.1:1"])
    assert res.exit_code == 3 and "mifal serve" in res.output
    res = runner.invoke(app, ["board", "show", "default", "--repo", "x", "--url", "http://127.0.0.1:1"])
    assert res.exit_code == 3


@pytest.mark.parametrize("argv", [["issue", "status", "7"], ["board", "show", "default"]])
def test_not_found_exits_4(monkeypatch, argv):
    _use(monkeypatch, _Client(ic.ApiError(404, "no such thing")))
    res = runner.invoke(app, argv)
    assert res.exit_code == 4 and "next: " in res.output, argv


def test_issue_without_a_run_exits_4(monkeypatch):
    _use(monkeypatch, _Client(runs=None))
    assert runner.invoke(app, ["issue", "status", "7"]).exit_code == 4


def test_409_exits_5(monkeypatch):
    _use(monkeypatch, _Client(ic.ApiError(409, "busy")))
    assert runner.invoke(app, ["issue", "cancel", "7", "--yes"]).exit_code == 5


def test_other_server_errors_stay_1(monkeypatch):
    _use(monkeypatch, _Client(ic.ApiError(500, "boom")))
    assert runner.invoke(app, ["issue", "cancel", "7", "--yes"]).exit_code == 1


def test_agents_are_refused_with_5(monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    assert runner.invoke(app, ["issue", "cancel", "7", "--yes"]).exit_code == 5
