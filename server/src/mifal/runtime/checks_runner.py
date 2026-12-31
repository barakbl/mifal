"""Runs check scripts as subprocesses in their own process group (docs/phase2.md §7)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import signal
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..schemas import CheckResult, CheckRunResult
from . import proc_group
from .check_slots import check_slot
from . import wall
from .childenv import child_environ
from .leftovers import JOB_VAR
from .paths import STDERR_LOG, STDOUT_LOG
from .progress import POLL_S as PROGRESS_POLL_S
from .progress import read_file as read_progress
from .ports import CheckRequest
from .redact import Redactor, allowed_values

LOG_CAP_BYTES = 5 * 1024 * 1024
#: terminal colour/cursor codes some tools print even without a tty (pytest, npm): stripped from the result details
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_DRAIN_TIMEOUT_S = 5.0
_NO_RESULT = "Check printed no valid JSON result"
_ARG_TOO_LONG = "Argument list too long"
_NO_RESULT_ARG_TOO_LONG = (
    "Check printed no valid JSON result: its script passed all of its output to python3 as one argument, "
    f"which is longer than the system allows ('{_ARG_TOO_LONG}'). mifal does not change the repo's own script: "
    "delete the script in .mifal/checks/ and re-run the explorer to regenerate it (new scripts cap the output), "
    "or cap the output in this one."
)


class ScriptCheckRunner:
    def __init__(self, redactor: Redactor | None = None) -> None:
        self._redactor = redactor or Redactor()

    async def run(self, req: CheckRequest) -> CheckRunResult:
        w = wall.current()
        before = w.blocked() if w is not None else 0
        async with check_slot(req.slots_dir if req.use_slot else None, req.max_parallel, req.on_wait, req.on_acquired, req.on_queue):
            result = await self._run(req)
        # #1472: a check that failed inside a wall that blocks says so in its summary (after the output was parsed)
        note = await wall.note_after(w, before, result.status == "fail")
        return result.model_copy(update={"summary": f"{result.summary}\n{note}"}) if note else result

    async def _run(self, req: CheckRequest) -> CheckRunResult:
        started = time.monotonic()
        job = uuid.uuid4().hex[:12]
        env = {**_work_env(), **child_environ(req.env), JOB_VAR: job}
        if req.progress_file is not None:  # a file of an earlier attempt must not read as this run's progress
            with contextlib.suppress(OSError):
                req.progress_file.unlink(missing_ok=True)
        try:
            proc = await asyncio.create_subprocess_exec(
                *wall.wrapped([str(req.script)]), cwd=str(req.cwd), env=env, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True,
                limit=1024 * 1024,
            )
        except OSError as e:
            self._write_logs(req.step_dir, b"", str(e).encode(), req.env)
            return self._result("fail", f"Could not start check: {e}", None, started, error=str(e))

        timed_out = False
        out_task = asyncio.create_task(_read_capped(proc.stdout))
        err_task = asyncio.create_task(_read_capped(proc.stderr))
        poller = start_progress(req.progress_file, req.on_progress)
        try:
            try:
                await asyncio.wait_for(wait_exited(proc), timeout=req.timeout_s)
            except asyncio.TimeoutError:
                timed_out = True
                await _end(proc, job)
            _, pending = await asyncio.wait({out_task, err_task}, timeout=_DRAIN_TIMEOUT_S)
            if pending:  # a leftover child still holds the pipes
                await _end(proc, job)
            stdout, stderr = await asyncio.gather(out_task, err_task)
            await _end(proc, job)  # #1482: a normal end too: a server the script left running goes with it
        except asyncio.CancelledError:
            await asyncio.shield(_end(proc, job))
            for t in (out_task, err_task):
                t.cancel()
            raise
        finally:
            for t in (out_task, err_task):
                if not t.done():
                    t.cancel()
            await stop_progress(poller, req.progress_file, req.on_progress)

        self._write_logs(req.step_dir, stdout, stderr, req.env)
        if timed_out:
            msg = f"timeout after {req.timeout_s}s"
            return self._result("fail", f"Timed out after {req.timeout_s}s", proc.returncode, started, error=msg).model_copy(update={"timed_out": True})
        parsed = parse_check_output(stdout.decode("utf-8", errors="replace"))
        if parsed is None:
            if _ARG_TOO_LONG in stderr.decode("utf-8", errors="replace"):
                # a script defect (not a broken environment): an old script that passes its output as an argument
                return self._result(
                    "fail", _NO_RESULT_ARG_TOO_LONG, proc.returncode, started,
                    error=_NO_RESULT_ARG_TOO_LONG, category="code",
                )
            return self._result("fail", _NO_RESULT, proc.returncode, started, error=_NO_RESULT)
        data = parsed.model_dump()
        data["details"] = {k: _ANSI_RE.sub("", v) if isinstance(v, str) else v for k, v in data["details"].items()}
        result = CheckRunResult(**data, exit_code=proc.returncode, duration_ms=_ms(started))
        extra = _passed_values(req.env)
        if not extra:
            return result
        # the script's JSON can echo an allow-listed value (its output tail): never hand it back unredacted
        return CheckRunResult.model_validate(Redactor(extra_values=extra).obj(result.model_dump(mode="json")))

    def _write_logs(self, step_dir: Path, stdout: bytes, stderr: bytes, env: dict[str, str] | None = None) -> None:
        """stdout/stderr logs, redacted (also the values of the env passed to the script: the allow-listed env)."""
        extra = _passed_values(env or {})
        red = Redactor(extra_values=extra) if extra else self._redactor
        red.write_text(step_dir / STDOUT_LOG, stdout.decode("utf-8", errors="replace"))
        red.write_text(step_dir / STDERR_LOG, stderr.decode("utf-8", errors="replace"))

    @staticmethod
    def _result(
        status: str, summary: str, exit_code: int | None, started: float, error: str,
        category: str | None = None,
    ) -> CheckRunResult:
        return CheckRunResult(
            status=status, summary=summary, exit_code=exit_code, duration_ms=_ms(started), error=error,  # type: ignore[arg-type]
            category=category,  # type: ignore[arg-type]
        )


def _report(path: Path | None, cb: Callable[[dict[str, Any] | None], None] | None) -> None:
    """One read of the progress file, handed to `cb`. Nothing here ever raises: progress is only a hint."""
    if path is None or cb is None:
        return
    try:
        cb(read_progress(path))
    except Exception:  # noqa: BLE001
        pass


def start_progress(
    path: Path | None, cb: Callable[[dict[str, Any] | None], None] | None,
) -> asyncio.Task[None] | None:
    if path is None or cb is None:
        return None

    async def loop() -> None:
        while True:
            await asyncio.sleep(PROGRESS_POLL_S)
            _report(path, cb)

    return asyncio.create_task(loop())


async def stop_progress(
    task: asyncio.Task[None] | None, path: Path | None, cb: Callable[[dict[str, Any] | None], None] | None,
) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task
    _report(path, cb)  # the last state


def _passed_values(env: dict[str, str]) -> list[str]:
    """Values of the env a check gets beyond mifal's own `MIFAL_*` paths: the repo's allow-listed env (§8)."""
    return allowed_values({k: v for k, v in env.items() if not k.startswith("MIFAL_")})


def parse_check_output(stdout: str) -> CheckResult | None:
    """The last JSON object in `stdout` that validates as a `CheckResult`."""
    decoder = json.JSONDecoder()
    found: CheckResult | None = None
    i = stdout.find("{")
    while i != -1:
        try:
            obj, end = decoder.raw_decode(stdout, i)
        except ValueError:
            i = stdout.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            with contextlib.suppress(ValidationError):
                found = CheckResult.model_validate(obj)
        i = stdout.find("{", end)
    return found


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


async def _read_capped(stream: asyncio.StreamReader | None, cap: int | None = None) -> bytes:
    """Read to EOF, keeping the last `cap` bytes (the JSON result is printed last; the pipe is always drained)."""
    if stream is None:
        return b""
    cap = cap or LOG_CAP_BYTES
    buf = bytearray()
    while chunk := await stream.read(65536):
        buf += chunk
        if len(buf) > cap:
            del buf[: len(buf) - cap]
    return bytes(buf)


@dataclass
class ShellResult:
    exit_code: int | None  # None: could not start, or killed by the timeout
    output: str  # stdout and stderr interleaved
    timed_out: bool = False
    error: str | None = None
    duration_ms: int = 0


async def run_shell(
    command: str, *, cwd: Path, env: dict[str, str], timeout_s: int, cap: int = 1024 * 1024, keep_running: bool = False,
) -> ShellResult:
    """`bash -c <command>` in its own process group (worktree setup, docs/repo-knowledge.md §4). Output is capped to
    its last `cap` bytes. Never raises for command failures; re-raises CancelledError after ending the command and all
    that it started (SIGTERM, 10 s, SIGKILL: #1482). That also happens after a normal end, unless `keep_running` (a setup
    command may start a database that later checks need)."""
    started = time.monotonic()
    w = wall.current()
    before = w.blocked() if w is not None else 0
    job = uuid.uuid4().hex[:12]
    try:
        proc = await asyncio.create_subprocess_exec(
            *wall.wrapped(["bash", "-c", command]), cwd=str(cwd), env={**_work_env(), **child_environ(env), JOB_VAR: job}, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True, limit=1024 * 1024,
        )
    except OSError as e:
        return ShellResult(None, str(e), error=str(e), duration_ms=_ms(started))
    reader = asyncio.create_task(_read_capped(proc.stdout, cap))
    timed_out = False
    try:
        try:
            await asyncio.wait_for(wait_exited(proc), timeout=timeout_s)
        except asyncio.TimeoutError:
            timed_out = True
            await _end(proc, job)
        _, pending = await asyncio.wait({reader}, timeout=_DRAIN_TIMEOUT_S)
        if pending and not keep_running:  # a leftover child still holds the pipe
            await _end(proc, job)
        elif pending:
            await _kill_group(proc)
        output = await reader
        if not keep_running:
            await _end(proc, job)
    except asyncio.CancelledError:
        await asyncio.shield(_end(proc, job))
        reader.cancel()
        raise
    finally:
        if not reader.done():
            reader.cancel()
    code = None if timed_out else proc.returncode
    text = output.decode("utf-8", errors="replace")
    if note := await wall.note_after(w, before, code != 0):  # #1472: what the wall blocked, so nobody tries again
        text = f"{text.rstrip(chr(10))}\n{note}\n"
    return ShellResult(code, text, timed_out=timed_out, duration_ms=_ms(started))


async def wait_exited(proc: asyncio.subprocess.Process, poll_s: float = 0.05) -> int:
    """Wait until the process itself exits; its return code.

    Not `proc.wait()`: before CPython's gh-119710 fix (3.12, 3.13 and early 3.14) it only returns once the stdout and
    stderr pipes close too, so a background child that keeps them open (`sleep 60 &`, a dev server) holds it until
    the timeout. `returncode` is set as soon as the child watcher sees the exit, on every version."""
    while proc.returncode is None:
        await asyncio.sleep(poll_s)
    return proc.returncode


def _work_env() -> dict[str, str]:
    """The mark of the `proc_group.work(...)` this runs in (a merge stage, an integration check), if any."""
    w = proc_group.current()
    return dict(w.env) if w is not None else {}


async def _end(proc: asyncio.subprocess.Process, job: str) -> None:
    """End the command and everything of its job (SIGTERM, up to 10 s, SIGKILL), then reap the leader (#1482)."""
    await proc_group.end_async(proc, job)
    await wait_exited(proc)


async def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """SIGKILL the whole process group and reap the leader."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    await wait_exited(proc)
