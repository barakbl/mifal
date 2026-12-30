"""`run_command` (#1570): after a timeout the group is killed; a child that left the group and still holds the output must
not hold the caller for good. A fake `Popen`: no process runs, no clock is read."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from mifal import net_proc


class FakeStream:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeProc:
    """`communicate` times out at `first_timeout` seconds; after the kill it needs more than `DRAIN_S` when `held`."""

    pid = 4242

    def __init__(self, held: bool, exits: bool = False) -> None:
        self.held, self.exits, self.calls = held, exits, []
        self.stdout, self.stderr, self.returncode = FakeStream(), None, None
        self.waited = False

    def communicate(self, timeout: float | None = None):
        self.calls.append(timeout)
        if len(self.calls) == 1 and not self.exits:
            raise subprocess.TimeoutExpired("cmd", timeout or 0)
        if self.held:
            raise subprocess.TimeoutExpired("cmd", timeout or 0)
        self.returncode = -9
        return "partial output", None

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        return -9


@pytest.fixture
def killed(monkeypatch):
    seen: list[object] = []
    monkeypatch.setattr(net_proc, "kill_group", lambda proc: seen.append(proc))
    return seen


def run_with(monkeypatch, proc: FakeProc, timeout: float = 3.0):
    monkeypatch.setattr(net_proc.subprocess, "Popen", lambda *a, **k: proc)
    return net_proc.run_command("sleep 100", Path("."), timeout)


def test_a_child_that_holds_the_output_after_the_stop_ends_the_wait_with_a_clear_error(monkeypatch, killed):
    proc = FakeProc(held=True)
    with pytest.raises(net_proc.OutputHeld) as e:
        run_with(monkeypatch, proc)
    assert isinstance(e.value, subprocess.TimeoutExpired)  # the callers' handling of a timeout applies
    assert "still holds its output" in str(e.value) and "timed out after 3 seconds" in str(e.value)
    assert killed == [proc] and proc.stdout.closed and proc.waited  # the pipe is let go and the program reaped
    assert proc.calls == [3.0, net_proc.DRAIN_S]  # the second wait has a limit


def test_a_timeout_whose_output_ends_after_the_stop_is_the_plain_timeout(monkeypatch, killed):
    proc = FakeProc(held=False)
    with pytest.raises(subprocess.TimeoutExpired) as e:
        run_with(monkeypatch, proc)
    assert not isinstance(e.value, net_proc.OutputHeld) and proc.calls == [3.0, net_proc.DRAIN_S]


def test_a_command_that_ends_in_time_returns_its_output(monkeypatch, killed):
    proc = FakeProc(held=False, exits=True)
    assert run_with(monkeypatch, proc) == (-9, "partial output") and killed == []
