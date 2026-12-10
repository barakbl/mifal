"""The `contract` check node, "Contract tests" (issue #624, docs/workflows.md).

After Run tests it starts the app with the repo's run instructions (the `contract:` block of `.mifal/config.yaml`) and
checks requests, responses and stream messages against the contract fragment the Coder committed under
`docs/api/<issue>-<slug>/`. It passes with a note, and the step is marked skipped, when the plan has no contract or the
app cannot be started. It fails when the plan has a contract that is not committed, or when the app and the fragment differ;
the mismatches are in the step's result, so the Coder gets them like a failed test."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import yaml

from ..schemas import CheckRunResult, StepRecord
from . import contract_check
from .paths import RESULT_JSON

if TYPE_CHECKING:
    from .executor import RunExecutor

log = logging.getLogger("mifal.contract")

API_DIR = "docs/api"
FRAGMENT_NAMES = ("openapi.yaml", "asyncapi.yaml")
READY_TIMEOUT_S = 60.0
READY_POLL_S = 0.25
STOP_GRACE_S = 5.0

#: the clock and the sleep of the readiness poll, so tests run it without real waits
_clock = time.monotonic
_sleep = asyncio.sleep


class AppNotStarted(Exception):
    """The app cannot be started (no run instructions, the command failed, it never became ready)."""


def fragment_files(worktree: Path, issue: int) -> list[Path]:
    """`docs/api/<issue>-*/openapi.yaml|asyncapi.yaml` of the worktree, sorted."""
    base = worktree / API_DIR
    if not base.is_dir():
        return []
    return sorted(
        f for d in base.glob(f"{issue}-*") if d.is_dir() for n in FRAGMENT_NAMES if (f := d / n).is_file()
    )


def load_docs(files: list[Path]) -> tuple[list[dict[str, Any]], list[str]]:
    """(parsed documents, one error line per file that is not a YAML mapping)."""
    docs: list[dict[str, Any]] = []
    errors: list[str] = []
    for f in files:
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            errors.append(f"{f.parent.name}/{f.name}: cannot be read ({exc})")
            continue
        if isinstance(doc, dict):
            docs.append(doc)
        else:
            errors.append(f"{f.parent.name}/{f.name}: is not a YAML mapping")
    return docs, errors


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _stop(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    for sig, wait in ((signal.SIGTERM, STOP_GRACE_S), (signal.SIGKILL, STOP_GRACE_S)):
        try:
            os.killpg(proc.pid, sig)  # the app's own process group (it was started in a new session)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), wait)
            return
        except asyncio.TimeoutError:
            continue


@contextlib.asynccontextmanager
async def open_client(config: Any, worktree: Path) -> AsyncIterator[httpx.AsyncClient]:
    """Start the app of `config` (`command`, `ready_path`, `port_env`, `ready_timeout_s`) in `worktree`, wait until it
    answers, yield a client on it, and stop it (its whole process group) afterwards. `AppNotStarted` says why not."""
    if not isinstance(config, dict) or not str(config.get("command") or "").strip():
        raise AppNotStarted("no run instructions: add a `contract:` block with a `command` to .mifal/config.yaml")
    port = _free_port()
    env = {**os.environ, str(config.get("port_env") or "PORT"): str(port)}
    command = str(config["command"]).replace("{port}", str(port))
    ready = str(config.get("ready_path") or "/")
    timeout = float(config.get("ready_timeout_s") or READY_TIMEOUT_S)
    base = f"http://127.0.0.1:{port}"
    try:
        proc = await asyncio.create_subprocess_shell(
            command, cwd=worktree, env=env, start_new_session=True,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise AppNotStarted(f"the app command could not be started: {exc}") from exc
    try:
        async with httpx.AsyncClient(base_url=base, timeout=30.0) as client:
            deadline = _clock() + timeout
            while True:
                if proc.returncode is not None:
                    raise AppNotStarted(f"the app exited with code {proc.returncode} before it was ready")
                try:
                    if (await client.get(ready)).status_code < 500:
                        break
                except httpx.HTTPError:
                    pass
                if _clock() >= deadline:
                    raise AppNotStarted(f"the app did not answer on {ready} within {int(timeout)}s")
                await _sleep(READY_POLL_S)
            yield client
    finally:
        await _stop(proc)


def _write(ex: "RunExecutor", step: StepRecord, result: CheckRunResult) -> None:
    step_dir = ex.paths.step_dir(ex.record.ticket, ex.record.seq, step.id)
    ex.redactor.write_text(step_dir / RESULT_JSON, result.model_dump_json(indent=1))
    step.files.result = RESULT_JSON


def _skip(ex: "RunExecutor", step: StepRecord, why: str) -> str:
    step.summary = f"Skipped: {why}"
    ex._skipped.add(step.id)
    ex._event("info", f"{step.node_name}: {step.summary}", step=step.id)
    return "pass"


def _fail(ex: "RunExecutor", step: StepRecord, why: str, details: dict[str, object]) -> str:
    step.summary = why
    _write(ex, step, CheckRunResult(status="fail", summary=why, details=details))
    ex._event("error", why, step=step.id)
    return "fail"


async def run(ex: "RunExecutor", step: StepRecord) -> str:
    """Judge the committed fragments against the running app. Returns `pass` or `fail`."""
    step.check_kind = "contract"
    r = ex.record
    worktree = ex.worktree
    planned = await asyncio.to_thread(ex.planned_contracts)
    files = await asyncio.to_thread(fragment_files, worktree, r.ticket)
    if not files:
        if planned:
            return _fail(
                ex, step, "The plan has an API contract that is not committed",
                {"missing": [f"{API_DIR}/{r.ticket}-{c.slug}/{c.format}.yaml" for c in planned],
                 "fix": "Commit the contract fragment from the plan under docs/api/<issue>-<slug>/ and make the code match it"},
            )
        return _skip(ex, step, "this ticket has no API contract")
    docs, errors = await asyncio.to_thread(load_docs, files)
    if errors:
        return _fail(ex, step, "A contract fragment cannot be read", {"errors": errors})
    try:
        async with open_client(ex.env.project.config.get("contract"), worktree) as client:
            report = await contract_check.validate(client, docs)
    except AppNotStarted as exc:
        return _skip(ex, step, f"the app cannot be started ({exc})")
    if not report.ok:
        return _fail(
            ex, step, f"The app differs from the API contract: {report.summary()}",
            {"mismatches": report.mismatches, "checked": report.checked, "not_checked": report.not_checked,
             "files": [f.relative_to(worktree).as_posix() for f in files]},
        )
    step.summary = report.summary()
    _write(ex, step, CheckRunResult(
        status="pass", summary=step.summary, details={"checked": report.checked, "not_checked": report.not_checked},
    ))
    return "pass"
