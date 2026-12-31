"""The spec run of the design acceptance (#1268): the repo's own Playwright specs that write screenshots to
`MIFAL_SPEC_SHOTS_DIR` (#953), run in the throwaway worktree at `origin/<base>`, on ports and in a home of their own.

The check never reaches the running mifal: `isolated_env` drops every `MIFAL_*` variable and every value that names the
service's port, and the specs start their own fake app (`PHONE_AUDIT_PORT`, `PHONE_AUDIT_ROOT`, `E2E_TOGGLES_PORT`).
Tests swap `RUNNER` / `INSTALLER` for functions that start no process."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import tree_env
from .phone_audit import _free_port
from .runtime import proc_group, spec_review, spec_shots, temp_folders, wall

#: the port of the installed mifal service (`mifal serve`); the env's `MIFAL_PORT` adds the one of this process
SERVICE_PORT = 8765
#: `npm ci` in the worktree has a time limit of its own, outside the one of the walk
WEB_INSTALL_TIMEOUT_S = 600.0
JSON_REPORT = "pw.json"
#: Playwright could not start the tests (an environment fault, not a failed test): by the greps of `spec_shots.SCRIPT`
_NOT_STARTED = re.compile(
    r"Executable doesn't exist|npx playwright install|Looks like Playwright|could not determine executable|"
    r"playwright: (?:command )?not found|Cannot find module '@playwright|webServer was not able to start|"
    r"Timed out waiting \d+ms from config\.webServer|EADDRINUSE|is already used|command not found"
)


@dataclass
class Ran:
    """What a process printed and how it ended (`output` is its whole output; the caller keeps the tail)."""

    code: int
    output: str = ""


@dataclass
class SpecRun:
    state: str  # ran | could_not_run
    specs: list[str] = field(default_factory=list)
    failed_specs: list[str] = field(default_factory=list)
    output_tail: str = ""
    reason: str = ""


def run_captured(cmd: list[str], cwd: Path, env: dict[str, str], timeout: float | None = None) -> Ran:
    """Run `cmd` in its own session (Playwright starts a server and browsers); at the timeout, a cancel or the normal end
    everything it started ends (`proc_group`, #1482): SIGTERM first, SIGKILL after 10 s. `subprocess.TimeoutExpired` at the
    timeout, with what it printed before the hang. `OSError` when it cannot start."""
    with tempfile.TemporaryFile() as sink:
        try:
            code = proc_group.run(wall.wrapped(cmd), cwd, env, timeout, stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            sink.seek(0)  # what it printed before the hang is the clue: keep it on the exception
            raise subprocess.TimeoutExpired(cmd, timeout, output=sink.read()) from exc
        sink.seek(0)
        return Ran(code, sink.read().decode("utf-8", "replace"))


#: the seams of the tests
RUNNER: Callable[..., Ran] = run_captured
INSTALLER: Callable[..., Ran] = run_captured


def _out(exc: subprocess.TimeoutExpired) -> str:
    out = exc.output
    return out.decode("utf-8", "replace") if isinstance(out, bytes) else (out or "")


def tail(text: str) -> str:
    return text.strip()[-spec_shots.MAX_OUTPUT:]


# -- isolation ---------------------------------------------------------------------------------------------------

def service_ports(environ: dict[str, str] | None = None) -> set[int]:
    env = os.environ if environ is None else environ
    ports = {SERVICE_PORT}
    raw = env.get("MIFAL_PORT", "")
    if raw.isdigit():
        ports.add(int(raw))
    return ports


def _names_port(value: str, ports: set[int]) -> bool:
    return any(re.search(rf"(?<!\d){p}(?!\d)", value) for p in ports)


def free_port(avoid: set[int]) -> int:
    """A free local port that is none of `avoid` (a few tries; `OSError` when there is none)."""
    for _ in range(20):
        port = _free_port()
        if port not in avoid:
            return port
    raise OSError("no free local port for the check's app")


def isolated_env(
    scratch: Path, shots: Path | None = None, environ: dict[str, str] | None = None, tree: Path | None = None,
) -> dict[str, str]:
    """The environment of the spec run and of the walk's app: that of this process without anything of the running
    service (every `MIFAL_*`, `PHONE_AUDIT_*`, `E2E_*`, and any value that names its port), then a port pair, a home
    folder and the shots folder of its own. `OSError` when no port or folder can be made: the check does not start.
    With `tree` (the checkout that is checked) `uv run mifal` runs that tree's server code in an environment of its own
    (`tree_env`, #1485), never the service's; `TreeEnvError` when that cannot be made or loads other code."""
    source = os.environ if environ is None else environ
    avoid = service_ports(source)
    env = {
        k: v for k, v in source.items()
        if not k.startswith(("MIFAL_", "PHONE_AUDIT_", "E2E_")) and not _names_port(v, avoid)
    }
    app = free_port(avoid)
    toggles = free_port(avoid | {app})
    root = scratch / "e2e"
    root.mkdir(parents=True, exist_ok=True)
    env.update({
        "PHONE_AUDIT_PORT": str(app), "PHONE_AUDIT_ROOT": str(root), "E2E_TOGGLES_PORT": str(toggles),
    })
    if tree is not None:
        made = tree_env.tree_env(tree, scratch, env)
        env = made.env
        tree_env.apply_expect(env, made)
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
        env[spec_review.SHOTS_ENV] = str(shots)
    return env


# -- the run -----------------------------------------------------------------------------------------------------

def find_specs(root: Path) -> list[str]:
    """The e2e spec files of the worktree that write screenshots (they mention `MIFAL_SPEC_SHOTS_DIR`)."""
    found = sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*.spec.*") if p.is_file() and "node_modules" not in p.parts
    )
    return spec_shots.screenshot_specs(root, "", found)


def _failed_files(report: Path) -> list[str] | None:
    """The spec files with a failed test in Playwright's JSON report; None when there is no (readable) report."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    failed: list[str] = []

    def walk(suite: dict[str, Any], parent: str) -> None:
        file = str(suite.get("file") or parent)
        for spec in suite.get("specs") or []:
            if isinstance(spec, dict) and spec.get("ok") is False:
                name = str(spec.get("file") or file)
                if name not in failed:
                    failed.append(name)
        for sub in suite.get("suites") or []:
            if isinstance(sub, dict):
                walk(sub, file)

    for top in (data.get("suites") if isinstance(data, dict) else None) or []:
        if isinstance(top, dict):
            walk(top, "")
    return failed


def _could_not(reason: str, output: str = "", specs: list[str] | None = None) -> SpecRun:
    return SpecRun("could_not_run", specs or [], [], tail(output), reason)


def run_specs(root: Path, specs: list[str], shots: Path, timeout_s: float) -> SpecRun:
    """Run `specs` of the worktree `root` with their shots in `shots`. Installs `node_modules` first (its own limit).
    A run that could not start is `could_not_run` with the reason and the tail of the output; a failed test is not."""
    cwd, rel = spec_shots.plan(root, specs)
    scratch = Path(tempfile.mkdtemp(prefix="mifal-design-check-"))
    temp_folders.mark(scratch)
    try:
        try:
            env = isolated_env(scratch, shots, tree=root)
        except OSError as exc:
            return _could_not(f"no isolated app could be made: {exc}", specs=specs)
        except tree_env.TreeEnvError as exc:
            return _could_not(f"the app's server code is not the tree's: {exc}", specs=specs)
        if not (cwd / "node_modules").is_dir():
            try:
                install = INSTALLER(["npm", "ci"], cwd=cwd, env=env, timeout=WEB_INSTALL_TIMEOUT_S)
            except subprocess.TimeoutExpired as exc:
                return _could_not(f"`npm ci` took longer than {int(WEB_INSTALL_TIMEOUT_S)} s", _out(exc), specs)
            except OSError as exc:
                return _could_not(f"`npm ci` could not start: {exc}", specs=specs)
            if install.code != 0:
                return _could_not(f"`npm ci` failed (exit {install.code})", install.output, specs)
        report = scratch / JSON_REPORT
        env["PLAYWRIGHT_JSON_OUTPUT_NAME"] = str(report)
        cmd = ["npx", "--no-install", "playwright", "test", *rel, "--reporter=line,json"]
        try:
            ran = RUNNER(cmd, cwd=cwd, env=env, timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            return _could_not(f"the screenshot tests took longer than {int(timeout_s)} s", _out(exc), specs)
        except OSError as exc:
            return _could_not(f"the screenshot tests could not start: {exc}", specs=specs)
        failed = _failed_files(report)
        if failed is None:  # no report: Playwright did not get to the end of the run
            if ran.code != 0 and _NOT_STARTED.search(ran.output):
                return _could_not("the screenshot tests could not start (Playwright, Chromium or the app is not available)", ran.output, specs)
            if ran.code != 0:
                return _could_not(f"the screenshot tests ended without a report (exit {ran.code})", ran.output, specs)
            failed = []
        elif ran.code != 0 and not failed:
            failed = list(rel)  # failed, but not in a test of its own (a setup): every file is suspect
        return SpecRun("ran", specs, failed, tail(ran.output))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
