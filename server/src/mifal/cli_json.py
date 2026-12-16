"""`--json` for every `mifal` command (docs/cli.md, "JSON output").

With `--json` a command prints one JSON document on stdout (JSON Lines for a stream: `issue watch`, `service logs -f`).
Every object has `"schema": 1`. An error is `{"schema": 1, "error": {"code", "message", "next"}}` on stdout with the
shared exit code; progress and warnings go to stderr. `cli_help.AgentCommand` adds the option to every command that does
not declare it and runs the command through `run()`, which:

- captures what the command prints on stdout; when the command did not print its own JSON (`emit`), a successful
  command answers `{"schema": 1, "ok": true, "lines": [...]}` (the text it printed, one entry per line) and a failed
  one answers the error object built from what it printed on stderr;
- lets stderr through (and keeps a copy for the error message).
"""

from __future__ import annotations

import io
import json
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, TextIO

SCHEMA = 1

#: commands without `--json`, with the reason (shown as the `json:` line of their agent help)
EXEMPT: dict[str, str] = {
    "completion": "it prints a shell script, not data",
    "serve": "it runs the server and logs until interrupted",
    "ui": "alias of serve",
    "tui": "it is a full-screen terminal app",
    "phone-audit": "it writes screenshots; its own --json is not part of this contract",
}

#: shared exit code -> error code
CODES: dict[int, str] = {1: "failed", 2: "usage", 3: "server_unreachable", 4: "not_found", 5: "refused", 130: "interrupted"}

NEXT_SERVE = "mifal serve"
NEXT_REPOS = "mifal repo list"


@dataclass
class _State:
    active: bool = False
    out: TextIO | None = None
    emitted: bool = False
    code: str | None = None  # a more precise error code than the exit code's (`not_waiting`, `agent_refused`)
    next: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


_state = _State()

_ERROR_LINE = re.compile(r"^error: (?P<what>.*?)\. next: (?P<next>.*)$", re.S)


def active() -> bool:
    """True while a command runs with `--json`."""
    return _state.active


def stdout() -> TextIO:
    """The real stdout (what the command's own `typer.echo` would have written to, before the capture)."""
    return _state.out or sys.stdout


def _dump(obj: dict[str, Any], *, indent: int | None) -> str:
    body = obj if obj.get("schema") == SCHEMA else {"schema": SCHEMA, **obj}
    return json.dumps(body, indent=indent, ensure_ascii=False, default=str)


def emit(data: dict[str, Any]) -> None:
    """Print the one JSON document of the command (`schema` first)."""
    out = stdout()
    out.write(_dump(data, indent=2) + "\n")
    out.flush()
    _state.emitted = True


def emit_line(obj: dict[str, Any]) -> None:
    """Print one JSON Lines object (a streaming command) and flush it."""
    out = stdout()
    out.write(_dump(obj, indent=None) + "\n")
    out.flush()
    _state.emitted = True


def streamed() -> None:
    """The command writes its JSON Lines itself (to `stdout()`): do not add an envelope or an error object."""
    _state.emitted = True


def error_object(code: str, message: str, next_: str = "") -> dict[str, Any]:
    return {"schema": SCHEMA, "error": {"code": code, "message": message, "next": next_}}


def emit_error(code: str, message: str, next_: str = "") -> None:
    out = stdout()
    out.write(_dump(error_object(code, message, next_), indent=2) + "\n")
    out.flush()
    _state.emitted = True


def fail_as(code: str, next_: str | None = None) -> None:
    """Name the error code (and the next step) of the failure the command is about to exit with."""
    _state.code = code
    if next_ is not None:
        _state.next = next_


def next_for(exit_code: int, path: str, params: dict[str, Any]) -> str:
    """What to do after a failure with this exit code."""
    if exit_code == 3:
        return NEXT_SERVE
    if exit_code == 4:
        return NEXT_REPOS
    if exit_code == 2:
        return f"{path} --help"
    if exit_code == 5:
        number = params.get("number")
        if path.startswith("mifal issue") and number is not None:
            return f"mifal issue status {number}"
        if path.startswith("mifal triage"):
            return "mifal triage list"
        return f"{path} --help"
    if exit_code == 130:
        return ""
    return "mifal doctor"


class _Tee(io.TextIOBase):
    """stderr in JSON mode: written through at once, and kept for the error message."""

    def __init__(self, real: TextIO) -> None:
        self._real = real
        self.kept = io.StringIO()

    def write(self, s: str) -> int:
        self.kept.write(s)
        self._real.write(s)
        return len(s)

    def flush(self) -> None:
        try:
            self._real.flush()
        except ValueError:  # the real stream is closed already (the object is finalized after the command)
            pass

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False


def _lines(text: str) -> list[str]:
    return text.splitlines()


def run(fn: Callable[[], Any], *, path: str, params: dict[str, Any]) -> int:
    """Run a command body in JSON mode and print the result or the error. Returns the exit code (0 when fine)."""
    from typer import _click as click
    from typer.exceptions import Exit

    real_out, real_err = sys.stdout, sys.stderr
    buf = io.StringIO()
    tee = _Tee(real_err)
    previous = _State(**_state.__dict__)
    _state.active, _state.out, _state.emitted, _state.code, _state.next = True, real_out, False, None, None
    sys.stdout, sys.stderr = buf, tee
    code = 0
    message = ""
    err_code: str | None = None
    try:
        try:
            fn()
        except Exit as e:
            code = e.exit_code
        except KeyboardInterrupt:
            code = 130
        except click.exceptions.ClickException as e:
            code = e.exit_code
            message = e.format_message()
        except Exception as e:  # noqa: BLE001 - JSON mode answers with an error object instead of a traceback
            code = 1
            err_code = "internal"
            message = f"{type(e).__name__}: {e}"
    finally:
        sys.stdout, sys.stderr = real_out, real_err
    text = buf.getvalue()
    emitted, named_code, named_next = _state.emitted, _state.code, _state.next
    _state.active, _state.out, _state.emitted, _state.code, _state.next = previous.active, previous.out, previous.emitted, None, None
    if emitted:
        if text.strip():  # text a command printed next to its JSON is not lost, but it is not on stdout
            real_err.write(text)
        return code
    if code == 0:
        out = real_out
        out.write(_dump({"ok": True, "lines": _lines(text)}, indent=2) + "\n")
        out.flush()
        return 0
    message = message or tee.kept.getvalue().strip() or text.strip() or f"{path} failed (exit {code})"
    one_line = _ERROR_LINE.match(message)  # `error: <what>. next: <next>` (cli_safe.fail): the JSON carries the two parts
    if one_line:
        message = one_line["what"]
        named_next = named_next if named_next is not None else one_line["next"]
    error_code = named_code or err_code or CODES.get(code, "failed")
    next_ = named_next if named_next is not None else next_for(code, path, params)
    real_out.write(_dump(error_object(error_code, message, next_), indent=2) + "\n")
    real_out.flush()
    return code
