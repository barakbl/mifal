"""mifal's own process markers never reach the commands it starts (runtime/childenv.py)."""

from __future__ import annotations

import asyncio

from mifal.runtime.checks_runner import run_shell
from mifal.runtime.childenv import PROCESS_MARKERS, child_environ, masked_markers


def test_child_environ_drops_the_markers_and_keeps_the_rest(monkeypatch):
    for name in PROCESS_MARKERS:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("SOME_TOOL_HOME", "/opt/tool")
    env = child_environ({"EXTRA": "x"})
    assert not any(n in env for n in PROCESS_MARKERS)
    assert env["SOME_TOOL_HOME"] == "/opt/tool" and env["EXTRA"] == "x"
    assert child_environ({"MIFAL_RELOAD": "1"})["MIFAL_RELOAD"] == "1"  # set on purpose by the caller


def test_masked_markers_blank_only_what_is_set(monkeypatch):
    monkeypatch.setenv("MIFAL_UI_PROCESS", "1")
    assert masked_markers() == {"MIFAL_UI_PROCESS": ""}


def test_shell_commands_do_not_see_the_ui_process_marker(monkeypatch, tmp_path):
    monkeypatch.setenv("MIFAL_UI_PROCESS", "1")
    monkeypatch.setenv("MIFAL_BIND_HOST", "127.0.0.1")
    res = asyncio.run(run_shell('echo "ui=${MIFAL_UI_PROCESS-unset} bind=${MIFAL_BIND_HOST-unset}"', cwd=tmp_path, env={}, timeout_s=10))
    assert res.output.strip() == "ui=unset bind=unset"
