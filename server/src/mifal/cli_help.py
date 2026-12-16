"""Agent-first `--help` for every `mifal` command (docs/cli.md).

`--help` prints compact plain text (no boxes, no colour, no wrapping) in a fixed field order; a field that is empty is
left out. `--help-human` prints the Rich-boxed help Typer gives. Each command declares what the text cannot be derived
from (`changes`, `needs`, `output`, `example`, optionally `exit`) with `@doc(...)` next to its definition in `cli.py`.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Any, Callable

import typing

import typer
from typer import _click as click  # Typer bundles its own copy of Click: its commands are not `click.Command`s
from typer.core import TyperArgument, TyperCommand, TyperGroup, TyperOption

from . import cli_json, cli_safe

# The shared exit codes (one table: `mifal --help`, docs/cli.md and the tests read it).
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_UNREACHABLE = 3
EXIT_NOT_FOUND = 4
EXIT_REFUSED = 5
EXIT_INTERRUPTED = 130

EXIT_CODES: list[tuple[int, str]] = [
    (EXIT_OK, "ok"),
    (EXIT_FAILED, "the command ran and the result is a failure (a check failed, the run failed)"),
    (EXIT_USAGE, "bad usage"),
    (EXIT_UNREACHABLE, "mifal serve is not reachable"),
    (EXIT_NOT_FOUND, "not found (repo, issue, workflow)"),
    (EXIT_REFUSED, "refused in this state (the server answered 409)"),
    (EXIT_INTERRUPTED, "interrupted"),
]

DEFAULT_EXIT = "0 ok, 1 failed, 2 bad usage"
HUMAN_FLAG = "--help-human"
_DOC_ATTR = "__mifal_doc__"
_BOX = set("─│╭╮╰╯┌┐└┘├┤┬┴┼━┃")


@dataclass(frozen=True)
class CommandDoc:
    changes: str  # `nothing (read-only)`, `local files: ...`, `GitHub: ...` or `the running server: ...`
    needs: str  # what must be true first; "" when nothing
    output: str
    example: str
    exit: str = DEFAULT_EXIT


def doc(*, changes: str, needs: str, output: str, example: str, exit: str = DEFAULT_EXIT) -> Callable[[Any], Any]:
    """Declare the agent-help fields of a command; put it under the `@app.command(...)` line."""
    entry = CommandDoc(changes=changes, needs=needs, output=output, example=example, exit=exit)

    def deco(fn: Any) -> Any:
        setattr(fn, _DOC_ATTR, entry)
        return fn

    return deco


def doc_of(cmd: click.Command) -> CommandDoc | None:
    fn: Any = cmd.callback
    while fn is not None:
        found = getattr(fn, _DOC_ATTR, None)
        if found is not None:
            return found
        fn = getattr(fn, "__wrapped__", None)
    return None


# -- rendering -------------------------------------------------------------------------------------


def _one_line(text: str | None) -> str:
    return " ".join((text or "").replace("\f", " ").split())


def summary_of(cmd: click.Command) -> str:
    """The first sentence of the command's help."""
    text = _one_line(cmd.help)
    m = re.search(r"(?<=[.!?])\s+(?=[A-Z`])", text)
    return text[: m.start()] if m else text


def _type_name(param: Any) -> str:
    desc = param.type_descriptor
    if desc.is_choice:
        return "|".join(str(c) for c in desc.choices)
    if desc.is_path:
        return "path"
    ann: Any = desc.annotation
    for _ in range(3):  # Optional[list[int]] -> int
        args = [a for a in typing.get_args(ann) if a is not type(None)]
        if not args:
            break
        ann = args[0]
    return {int: "int", float: "float", bool: "bool"}.get(ann, "str")


def _metavar(param: Any) -> str:
    if param.metavar:
        return param.metavar
    kind = _type_name(param)
    if kind == "path":
        return "PATH"
    if kind == "int":
        return "N" if isinstance(param, TyperArgument) else "INT"
    return (param.name or "value").upper()


def _is_flag(p: Any) -> bool:
    return isinstance(p, TyperOption) and bool(p.is_flag)


def _visible_options(cmd: click.Command) -> list[TyperOption]:
    return [p for p in cmd.params if isinstance(p, TyperOption) and not p.hidden and p.name != "help"]


def _opt_label(opt: TyperOption) -> str:
    if opt.secondary_opts:  # --open/--no-open
        return f"{opt.opts[0]}/{opt.secondary_opts[0]}"
    shorts = [o for o in opt.opts if not o.startswith("--")]
    longs = [o for o in opt.opts if o.startswith("--")]
    return ", ".join([*shorts, *longs])


def _usage(cmd: click.Command, path: str) -> str:
    parts = [path]
    for p in cmd.params:
        if isinstance(p, TyperArgument):
            name = _metavar(p)
            if p.nargs == -1:
                name += "..."
            parts.append(name if p.required else f"[{name}]")
    for opt in _visible_options(cmd):
        flag = opt.opts[0] if opt.secondary_opts else (next((o for o in opt.opts if not o.startswith("--")), opt.opts[0]))
        if opt.secondary_opts:
            text = f"{opt.opts[0]}/{opt.secondary_opts[0]}"
        elif _is_flag(opt):
            text = flag
        else:
            text = f"{flag} {_metavar(opt)}"
        parts.append(text if opt.required else f"[{text}]")
    return " ".join(parts)


def _default_text(opt: TyperOption) -> str:
    d = opt.default
    if d is None or callable(d) or d is False or d == () or d == "" or _is_flag(opt) or isinstance(d, bool):
        return ""
    if isinstance(d, (list, tuple)):
        d = ",".join(str(x) for x in d)
    return f"default: {d}"


def _rows(rows: list[tuple[str, str, str]]) -> list[str]:
    w1 = max(len(r[0]) for r in rows)
    w2 = max(len(r[1]) for r in rows)
    out = []
    for name, kind, text in rows:
        out.append(f"  {name.ljust(w1)}  {kind.ljust(w2)}  {text}".rstrip())
    return out


def _arg_rows(cmd: click.Command) -> list[tuple[str, str, str]]:
    rows = []
    for p in cmd.params:
        if not isinstance(p, TyperArgument):
            continue
        kind = _type_name(p) + (", repeatable" if p.nargs == -1 else "") + (", required" if p.required else "")
        rows.append((_metavar(p) + ("..." if p.nargs == -1 else ""), kind, _one_line(getattr(p, "help", None))))
    return rows


def _opt_rows(cmd: click.Command) -> list[tuple[str, str, str]]:
    rows = []
    for opt in _visible_options(cmd):
        kind = "" if _is_flag(opt) else _type_name(opt)
        if kind and opt.multiple:
            kind += ", repeatable"
        if kind and opt.required:
            kind += ", required"
        elif opt.required:
            kind = "required"
        text = _one_line(opt.help)
        default = _default_text(opt)
        if default and "default" not in text.lower():
            text = f"{text}; {default}" if text else default
        rows.append((_opt_label(opt), kind, text))
    return rows


def display_path(ctx_or_path: click.Context | str) -> str:
    if isinstance(ctx_or_path, str):
        return ctx_or_path
    return " ".join(["mifal", *ctx_or_path.command_path.split()[1:]])


def agent_help(cmd: click.Command, path: str) -> str:
    """The agent help of a command (a group gets its command list instead of the fields)."""
    if isinstance(cmd, TyperGroup):
        return _group_help(cmd, path)
    entry = doc_of(cmd)
    lines = [_usage(cmd, path), summary_of(cmd)]
    for title, rows in (("args", _arg_rows(cmd)), ("options", _opt_rows(cmd))):
        if rows:
            lines.append(f"{title}:")
            lines += _rows(rows)
    if cmd.name in cli_json.EXEMPT:
        lines.append(f"json: not available: {cli_json.EXEMPT[cmd.name]}")
    if entry is not None:
        for field, value in (("output", entry.output), ("exit", entry.exit), ("changes", entry.changes), ("needs", entry.needs), ("example", entry.example)):
            if value:
                lines.append(f"{field}: {value}")
    return "\n".join(line for line in lines if line is not None) + "\n"


def _leaves(cmd: click.Command, path: str, *, hidden: bool = False):
    """(path, command) of every command below `cmd` that is not a group, in definition order."""
    if isinstance(cmd, TyperGroup):
        for name, sub in cmd.commands.items():
            if sub.hidden and not hidden:
                continue
            yield from _leaves(sub, f"{path} {name}", hidden=hidden)
    else:
        yield path, cmd


def _group_help(cmd: TyperGroup, path: str) -> str:
    is_root = path == "mifal"
    lines = [f"{path} [--help-human] COMMAND [ARGS]..." if is_root else f"{path} COMMAND [ARGS]...", summary_of(cmd)]
    entries = list(_leaves(cmd, path))
    names = [(p[len(path) + 1 :], sub) for p, sub in entries]  # relative to this group
    width = max((len(n) for n, _ in names), default=0)
    lines.append("commands:")
    for n, sub in names:
        lines.append(f"  {n.ljust(width)}  {summary_of(sub)}".rstrip())
    if is_root:
        lines.append("exit codes (every command):")
        lines += [f"  {code:<3}  {meaning}" for code, meaning in EXIT_CODES]
        lines.append('--json (every command but completion, serve, tui, phone-audit): one JSON document on stdout, "schema": 1 in it;')
        lines.append('  an error is {"schema": 1, "error": {"code", "message", "next"}} with the exit code above (docs/cli.md)')
        lines.append("more: mifal help --all prints every command's help; mifal COMMAND --help-human prints the boxed help for people")
        lines.append("tab completion: mifal completion zsh|fish")
    else:
        lines.append(f"more: {path} COMMAND --help")
    return "\n".join(lines) + "\n"


def render_all(root: click.Command, *, markdown: bool = False) -> str:
    """Every command's agent help, in order (`mifal help --all`; `--markdown` for docs/cli.md pages)."""
    blocks: list[tuple[str, str]] = [("mifal", agent_help(root, "mifal"))]
    blocks += [(p, agent_help(c, p)) for p, c in _leaves(root, "mifal")]
    if not markdown:
        return "\n".join(text for _, text in blocks)
    out = ["# mifal commands", ""]
    for p, text in blocks:
        out += [f"## {p}", "", "```text", text.rstrip("\n"), "```", ""]
    return "\n".join(out)


def find_command(root: click.Command, words: list[str]) -> tuple[click.Command, str] | None:
    cmd, path = root, "mifal"
    for word in words:
        if not isinstance(cmd, TyperGroup) or word not in cmd.commands:
            return None
        cmd = cmd.commands[word]
        path += f" {word}"
    return cmd, path


def has_box(text: str) -> bool:
    return any(ch in _BOX for ch in text)


# -- Click / Typer classes ---------------------------------------------------------------------------


class _AgentHelp:
    """Mixin: `--help` is the agent text, `--help-human` the boxed Typer help."""

    _human_at_start_only = False  # a group only reads it before its subcommand: `mifal issue watch --help-human` is watch's

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        if not ctx.resilient_parsing and HUMAN_FLAG in args and (not self._human_at_start_only or args[0] == HUMAN_FLAG):
            args = [a for a in args if a != HUMAN_FLAG]
            text = super().get_help(ctx)  # type: ignore[misc]  # Typer's Rich help prints itself and returns ""
            if text:
                click.echo(text, color=ctx.color)
            ctx.exit()
        return super().parse_args(ctx, args)  # type: ignore[misc]

    def get_help(self, ctx: click.Context) -> str:
        return agent_help(self, display_path(ctx)).rstrip("\n")  # type: ignore[arg-type]


_JSON_META = "mifal.json"
JSON_HELP = "Print one JSON document (schema 1) instead of text; an error is {\"error\": {code, message, next}} on stdout."


def _remember_json(ctx: click.Context, param: Any, value: Any) -> Any:
    ctx.meta[_JSON_META] = bool(value)  # `expose_value=False`: the command function never sees the option
    return value


def _json_option() -> TyperOption:
    from typer.main import resolve_type_descriptor
    from typer.models import OptionInfo

    desc = resolve_type_descriptor(annotation=bool, parameter_info=OptionInfo())
    return TyperOption(
        param_decls=["mifal_json", "--json"], type_descriptor=desc, is_flag=True, default=False, help=JSON_HELP,
        expose_value=False, callback=_remember_json,
    )


def _json_param(cmd: click.Command) -> str | None:
    """The name of the command's `--json` parameter, or None."""
    for p in cmd.params:
        if isinstance(p, TyperOption) and "--json" in p.opts:
            return p.name
    return None


class AgentCommand(_AgentHelp, TyperCommand):
    """A command that has `--json` (added here when the command does not declare it) and runs through `cli_json.run`."""

    def __init__(self, name: str | None, **kwargs: Any) -> None:
        params = list(kwargs.pop("params", None) or [])
        if name not in cli_json.EXEMPT and not any(isinstance(p, TyperOption) and "--json" in p.opts for p in params):
            params.append(_json_option())
        super().__init__(name, params=params, **kwargs)

    def invoke(self, ctx: click.Context) -> Any:
        param = _json_param(self)
        wanted = ctx.meta.get(_JSON_META) or (param is not None and ctx.params.get(param))
        if self.name in cli_json.EXEMPT or not wanted:
            return super().invoke(ctx)
        code = cli_json.run(lambda: super(AgentCommand, self).invoke(ctx), path=display_path(ctx), params=dict(ctx.params))
        if code:
            raise typer.Exit(code)
        return None


class AgentGroup(_AgentHelp, TyperGroup):
    _human_at_start_only = True

    def main(self, *args: Any, **kwargs: Any) -> Any:
        """No traceback for an unexpected exception (one `error:` line) unless `MIFAL_DEBUG=1`."""
        try:
            return self._main(*args, **kwargs)
        except (SystemExit, KeyboardInterrupt):
            raise
        except Exception as exc:  # noqa: BLE001 - the one-line error is the contract (docs/cli.md)
            if cli_safe.debug():
                raise
            cli_safe.crash(exc)

    def _main(self, *args: Any, **kwargs: Any) -> Any:
        """With `--json` anywhere in the arguments a usage error (unknown command, missing argument) is a JSON error too."""
        argv = list(kwargs.get("args") if kwargs.get("args") is not None else sys.argv[1:])
        if not kwargs.get("standalone_mode", True) or "--json" not in argv or HUMAN_FLAG in argv:
            return super().main(*args, **kwargs)
        kwargs["standalone_mode"] = False
        try:
            result = super().main(*args, **kwargs)
        except click.exceptions.ClickException as e:
            cli_json.emit_error(cli_json.CODES.get(e.exit_code, "usage"), e.format_message(), "mifal --help")
            sys.exit(e.exit_code)
        except typer.Abort:
            cli_json.emit_error("interrupted", "aborted", "")
            sys.exit(130)
        sys.exit(result if isinstance(result, int) and not isinstance(result, bool) else 0)


class AgentTyper(typer.Typer):
    """A Typer app whose groups and commands use the agent help."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("cls", AgentGroup)
        kwargs.setdefault("rich_markup_mode", None)
        super().__init__(*args, **kwargs)

    def command(self, name: str | None = None, *, cls: Any = None, **kwargs: Any):  # type: ignore[override]
        return super().command(name, cls=cls or AgentCommand, **kwargs)


