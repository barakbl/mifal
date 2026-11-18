"""Runs check scripts as subprocesses in their own process group (docs/phase2.md §7)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import time
from pathlib import Path

from pydantic import ValidationError

from ..schemas import CheckResult, CheckRunResult
from .paths import STDERR_LOG, STDOUT_LOG
from .ports import CheckRequest
from .redact import Redactor

LOG_CAP_BYTES = 5 * 1024 * 1024
_DRAIN_TIMEOUT_S = 5.0
_NO_RESULT = "Check printed no valid JSON result"


class ScriptCheckRunner:
    def __init__(self, redactor: Redactor | None = None) -> None:
        self._redactor = redactor or Redactor()

    async def run(self, req: CheckRequest) -> CheckRunResult:
        started = time.monotonic()
        env = {**os.environ, **req.env}
        try:
            proc = await asyncio.create_subprocess_exec(
                str(req.script), cwd=str(req.cwd), env=env, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True,
                limit=1024 * 1024,
            )
        except OSError as e:
            self._write_logs(req.step_dir, b"", str(e).encode())
            return self._result("fail", f"Could not start check: {e}", None, started, error=str(e))

        timed_out = False
        out_task = asyncio.create_task(_read_capped(proc.stdout))
        err_task = asyncio.create_task(_read_capped(proc.stderr))
        try:
            try:
                await asyncio.wait_for(proc.wait(), timeout=req.timeout_s)
            except asyncio.TimeoutError:
                timed_out = True
                await _kill_group(proc)
            _, pending = await asyncio.wait({out_task, err_task}, timeout=_DRAIN_TIMEOUT_S)
            if pending:  # a leftover child still holds the pipes
                await _kill_group(proc)
            stdout, stderr = await asyncio.gather(out_task, err_task)
        except asyncio.CancelledError:
            await asyncio.shield(_kill_group(proc))
            for t in (out_task, err_task):
                t.cancel()
            raise
        finally:
            for t in (out_task, err_task):
                if not t.done():
                    t.cancel()

        self._write_logs(req.step_dir, stdout, stderr)
        if timed_out:
            msg = f"timeout after {req.timeout_s}s"
            return self._result("fail", f"Timed out after {req.timeout_s}s", proc.returncode, started, error=msg)
        parsed = parse_check_output(stdout.decode("utf-8", errors="replace"))
        if parsed is None:
            return self._result("fail", _NO_RESULT, proc.returncode, started, error=_NO_RESULT)
        return CheckRunResult(
            **parsed.model_dump(), exit_code=proc.returncode, duration_ms=_ms(started),
        )

    def _write_logs(self, step_dir: Path, stdout: bytes, stderr: bytes) -> None:
        self._redactor.write_text(step_dir / STDOUT_LOG, stdout.decode("utf-8", errors="replace"))
        self._redactor.write_text(step_dir / STDERR_LOG, stderr.decode("utf-8", errors="replace"))

    @staticmethod
    def _result(
        status: str, summary: str, exit_code: int | None, started: float, error: str
    ) -> CheckRunResult:
        return CheckRunResult(
            status=status, summary=summary, exit_code=exit_code, duration_ms=_ms(started), error=error,  # type: ignore[arg-type]
        )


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


async def _read_capped(stream: asyncio.StreamReader | None) -> bytes:
    """Read to EOF, keeping the last `LOG_CAP_BYTES` (the JSON result is printed last; the pipe is always drained)."""
    if stream is None:
        return b""
    buf = bytearray()
    while chunk := await stream.read(65536):
        buf += chunk
        if len(buf) > LOG_CAP_BYTES:
            del buf[: len(buf) - LOG_CAP_BYTES]
    return bytes(buf)


async def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """SIGKILL the whole process group and reap the leader."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    if proc.returncode is None:
        await proc.wait()
