"""Non-interactive behaviour of `mifal` (docs/cli.md, "Non-interactive use").

- A command that would ask fails at once without a terminal (exit 2, `error: this needs confirmation. next: add --yes`).
- A command that changes something has `--dry-run`: it prints what it would do and changes nothing.
- Every error is one line on stderr: `error: <what happened>. next: <the command or action to try>`.
- No Python traceback unless `MIFAL_DEBUG=1`.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Annotated, NoReturn

import typer

from . import cli_json

DEBUG_ENV = "MIFAL_DEBUG"
EXIT_USAGE = 2

YesOpt = Annotated[bool, typer.Option("--yes", "-y", help="Answer yes to the confirmation (needed without a terminal).")]
DryRunOpt = Annotated[bool, typer.Option("--dry-run", help="Print what it would do and change nothing.")]

_ERROR_LINE = re.compile(r"^error: (?P<what>.*?)\. next: (?P<next>.*)$", re.S)


def debug() -> bool:
    return os.environ.get(DEBUG_ENV) == "1"


def error_line(what: str, next_: str) -> str:
    what = " ".join(what.split()).rstrip(".")
    return f"error: {what}. next: {next_}"


def parse_error_line(text: str) -> tuple[str, str] | None:
    """(what, next) of an `error: ... next: ...` line, or None."""
    m = _ERROR_LINE.match(text.strip())
    return (m["what"], m["next"]) if m else None


def fail(what: str, next_: str, exit_code: int = 1, *, code: str | None = None) -> NoReturn:
    """Print the one-line error on stderr and exit. `code` names the JSON error code (default: from the exit code)."""
    typer.echo(error_line(what, next_), err=True)
    if code is not None or next_:
        cli_json.fail_as(code or cli_json.CODES.get(exit_code, "failed"), next_)
    raise typer.Exit(exit_code)


def stdin_is_tty() -> bool:
    try:
        return bool(sys.stdin and sys.stdin.isatty())
    except ValueError:  # closed stdin
        return False


def confirm(question: str, yes: bool) -> None:
    """Return when the person agreed (`--yes`, or yes at the prompt). Without a terminal and without `--yes` it fails
    before anything is touched; a no at the prompt exits 1."""
    if yes:
        return
    if not stdin_is_tty():
        fail("this needs confirmation", "add --yes", EXIT_USAGE, code="usage")
    if not typer.confirm(question, err=True):
        fail("aborted", "run it again and answer yes, or add --yes", 1, code="aborted")


def dry_run_report(would: list[str]) -> None:
    """Print what a command would do (text, or `--json`: {"dry_run": true, "would": [...]}). The caller returns after it: exit 0."""
    if cli_json.active():
        cli_json.emit({"dry_run": True, "would": list(would)})
        return
    for line in would:
        typer.echo(f"dry run: would {line}")


def crash(exc: BaseException) -> NoReturn:
    """An unexpected exception: one error line, no traceback."""
    text = str(exc)
    if "not logged in" in text.lower():
        what, next_ = "gh is not logged in", "gh auth login"
    else:
        what, next_ = f"{type(exc).__name__}: {text}" if text else type(exc).__name__, f"mifal doctor (set {DEBUG_ENV}=1 for the traceback)"
    typer.echo(error_line(what, next_), err=True)
    raise SystemExit(1)
