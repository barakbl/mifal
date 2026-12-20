"""scripts/install.sh: the auto-merge question (#1187). Build and `uv sync` are skipped; `gh` and `mifal` are stubs."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "install.sh"

# The stub keeps the "configured" state in a file and records every call in a log.
MIFAL_STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_DIR/calls"
if [ "$*" = "merge defaults --json" ]; then
  if [ -f "$STUB_DIR/configured" ]; then echo '{"configured": true}'; else echo '{"configured": false}'; fi
  exit 0
fi
touch "$STUB_DIR/configured"
"""
GH_STUB = """#!/usr/bin/env bash
echo "$*" >> "$STUB_DIR/gh_calls"
echo yoav
"""


@pytest.fixture
def env(tmp_path):
    stub = tmp_path / "stub"
    stub.mkdir()
    for name, body in (("mifal", MIFAL_STUB), ("gh", GH_STUB)):
        path = stub / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return {
        **os.environ,
        "STUB_DIR": str(stub),
        "MIFAL_BIN_DIR": str(tmp_path / "bin"),
        "MIFAL_INSTALL_SKIP_BUILD": "1",
        "MIFAL_INSTALL_MIFAL": str(stub / "mifal"),
        "MIFAL_GH": str(stub / "gh"),
        "NO_COLOR": "1",
    }


def install(env, *args: str, stdin: str = "", tty: bool = False):
    run_env = {**env, **({"MIFAL_INSTALL_TTY_FORCE": "1"} if tty else {})}
    return subprocess.run(["bash", str(SCRIPT), *args], env=run_env, input=stdin, capture_output=True, text=True, timeout=60)


def calls(env) -> list[str]:
    path = Path(env["STUB_DIR"]) / "calls"
    return [line for line in path.read_text().splitlines() if line != "merge defaults --json"] if path.exists() else []


def test_without_a_terminal_it_changes_nothing_and_prints_the_command(env):
    result = install(env)
    assert result.returncode == 0, result.stderr
    assert calls(env) == []
    assert "mifal merge defaults --on --auto low,medium --author yoav" in result.stdout
    assert "Turn on auto-merge?" not in result.stdout


def test_no_prompt_when_the_defaults_exist(env):
    (Path(env["STUB_DIR"]) / "configured").touch()
    result = install(env, stdin="n\n", tty=True)
    assert result.returncode == 0, result.stderr
    assert "Turn on auto-merge?" not in result.stdout and calls(env) == []


def test_the_flag_saves_without_a_prompt(env):
    result = install(env, "--auto-merge", "low,medium")
    assert result.returncode == 0, result.stderr
    assert calls(env) == ["merge defaults --on --auto low,medium --author yoav"]
    assert "Turn on auto-merge?" not in result.stdout


def test_the_flag_off_turns_it_off(env):
    assert install(env, "--auto-merge", "off").returncode == 0
    assert calls(env) == ["merge defaults --off --auto low,medium --author yoav"]


def test_a_bad_flag_value_fails_before_anything_is_saved(env):
    result = install(env, "--auto-merge", "everything")
    assert result.returncode == 1 and "--auto-merge must be" in result.stderr
    assert calls(env) == []


def test_it_asks_once_in_a_terminal_and_saves_the_answer(env):
    result = install(env, stdin="y\n2\n", tty=True)
    assert result.returncode == 0, result.stderr
    assert "yoav" in result.stdout and "Turn on auto-merge?" in result.stdout and "low and medium (default)" in result.stdout
    assert calls(env) == ["merge defaults --on --auto low,medium --author yoav"]
    again = install(env, stdin="y\n2\n", tty=True)  # the answer is saved: no second question
    assert "Turn on auto-merge?" not in again.stdout and len(calls(env)) == 1


def test_enter_alone_takes_low_and_medium_and_a_no_turns_it_off(env):
    install(env, stdin="\n\n", tty=True)
    assert calls(env) == ["merge defaults --on --auto low,medium --author yoav"]
    install(env, "--reconfigure", stdin="n\n", tty=True)
    assert calls(env)[-1] == "merge defaults --off --auto low,medium --author yoav"


def test_reconfigure_asks_again(env):
    (Path(env["STUB_DIR"]) / "configured").touch()
    result = install(env, "--reconfigure", stdin="y\n3\n", tty=True)
    assert result.returncode == 0, result.stderr
    assert "Turn on auto-merge?" in result.stdout
    assert calls(env) == ["merge defaults --on --auto all --author yoav"]
