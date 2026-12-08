"""Every command and option has help text; the completion scripts exist (docs/cli.md)."""

from __future__ import annotations

import click
import typer
from cli_helpers import runner

from mifal.cli import app


def _walk(cmd: click.Command, path: str):
    yield path, cmd
    if isinstance(cmd, click.Group):
        for name, sub in cmd.commands.items():
            yield from _walk(sub, f"{path} {name}")


def test_every_command_and_option_has_help():
    missing = []
    for path, cmd in _walk(typer.main.get_command(app), "mifal"):
        if not (cmd.help or "").strip():
            missing.append(path)
        for param in cmd.params:
            if isinstance(param, click.Option) and not (param.help or "").strip():
                missing.append(f"{path} {param.name}")
    assert not missing, missing


def test_completion_scripts():
    zsh = runner.invoke(app, ["completion", "zsh"])
    fish = runner.invoke(app, ["completion", "fish"])
    assert zsh.exit_code == 0 and "compdef" in zsh.output and "_MIFAL_COMPLETE" in zsh.output
    assert fish.exit_code == 0 and "complete" in fish.output and "_MIFAL_COMPLETE" in fish.output
    assert runner.invoke(app, ["completion", "bash"]).exit_code == 2
