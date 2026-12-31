"""Claude Agent SDK implementation of `ports.AgentRunner` (docs/phase2.md §6)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import os
import re
import shlex
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    CLINotFoundError,
    HookMatcher,
    Message,
    RateLimitEvent,
    ResultMessage,
    TERMINAL_TASK_STATUSES,
    TaskNotificationMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from ..models import DEFAULT_EFFORT, family_of
from ..schemas import TokenUsage, TraceEntry, TraceResultData
from .bash_guard import PATH_HINT, UNKNOWN_CWD, command_denial, strip_quoted_heredocs
from .childenv import masked_markers
from .context_report import COMPACTION_DROP, estimate_tokens
from .coder_tip import SYNTHETIC_MODEL
from . import leftovers, step_time, usage_limit, wall
from .ports import SCHEMA_FAILED, SCHEMA_FAILED_MESSAGE, UNFINISHED_TESTS_SUMMARY, AgentRequest, AgentResult, TraceSink
from .read_only_shell import is_read_only
from .roles import DENIED_TOOLS, READ_ONLY_TOOLS, builtin_tools
from . import web_access as _web
from .web_access import WebAccess

_INTERRUPT_WAIT_S = 5.0
_PATH_TOOLS = {"Read", "Edit", "Write", "MultiEdit", "Glob", "Grep", "NotebookEdit"}
_PATH_KEYS = ("file_path", "path", "notebook_path")
#: #751: the SDK reads one CLI message (a Read of an image is one, as base64) into a buffer of this size; its own default
#: is 1 MB and a bigger message kills the step
MAX_BUFFER_BYTES = 16 * 1024 * 1024
#: #751: a Read of an image over this size is refused (base64 grows it by a third and the model downsizes it anyway)
IMAGE_READ_LIMIT_BYTES = 700 * 1024
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
_BUFFER_ERROR_RE = re.compile(r"exceeded maximum buffer size of (\d+) bytes")
#: tools that may also read under `AgentRequest.read_dirs` (Claude Code's memory and temp dirs); writes stay in `cwd`
_READ_ONLY_PATH_TOOLS = {"Read", "Glob", "Grep"}
#: tools whose `command` input is a shell command (Monitor runs a script and streams its output)
_SHELL_TOOLS = {"Bash", "Monitor"}
_HOOK_MATCHER = "|".join([*sorted(_PATH_TOOLS), *sorted(_SHELL_TOOLS), "WebFetch", "WebSearch"])
_GIT_PUSH_RE = re.compile(r"\bgit\b[^;&|\n]*\bpush\b")
_GH_RE = re.compile(r"(?<![\w./-])gh\s")
_MIFAL_WRITE_RE = re.compile(r"(?:\bcd\s+|>>?\s*|\btee\s+(?:-a\s+)?)\S*\.mifal(?:/|\s|$|['\"])")
#: `.mifal/prod/` is the operator's production setup (docs/prod.md): no agent tool may name it, even through read_dirs
_MIFAL_PROD_RE = re.compile(r"\.mifal[\"']*/+[\"']*(?:prod|sandbox)\b", re.IGNORECASE)
#: without a working directory to resolve against, a climb is judged by its text (`bash_guard` resolves it otherwise)
_CLIMB_RE = re.compile(
    r"\.\.(?:/+\.\.)+"  # ../.. climbs at least two levels, out of the worktree
    r"|\bcd\s+[\"']?\.\.(?![\w.])"  # `cd ..` chains
)
#: best-effort: a shell can reach `.mifal/prod/` without naming it (globs, $PWD)
_PROD_REACH_RE = re.compile(
    r"(?:\$\{?PWD\}?|\$\(\s*pwd\s*\)|`\s*pwd\s*`|\$OLDPWD)\S*\.\."
    r"|\.mifal[\"']*/+\S*[*?\[{]"  # globs under .mifal/
    r"|\.mifal[\"']*/+[\"']*(?:p|s|\*|\?|\[)",  # .mifal/p*, .mifal/pr?d, .mifal/s* ...
    re.IGNORECASE,
)
_PROD_DENIAL = ".mifal/prod/ and .mifal/sandbox/ are private to the operator; agents cannot read or write them."
_OWNER_KEY_RE = re.compile(r"owner\.key", re.IGNORECASE)
_OWNER_KEY_DENIAL = "owner.key is the owner's key of mifal (docs/security.md); agents cannot read, write or print it."
# `tailscale serve status` prints the secret path of mifal's entry, and `ps` shows it on the command line of `tailscale serve`
_CMD_START = r"(?:^|[;&|(\n`]|\$\()\s*(?:sudo\s+(?:-\S+\s+)*)?(?:\S*/)?"
_TAILSCALE_RE = re.compile(
    _CMD_START + r"tailscale\s+(?:-\S+\s+)*(?:serve|status|funnel)\b"
    + "|" + _CMD_START + r"ps\s+(?:-\S+\s+)*(?:[a-z]*aux[a-z]*|-[a-z]*[ef][a-z]*)(?![\w-])"
    + "|" + _CMD_START + r"ps\s+[a-z]*aux[a-z]*\b",
    re.IGNORECASE,
)
_TAILSCALE_DENIAL = "tailscale and the process list show the secret path of mifal's phone entry (docs/security.md); agents cannot run them."
_AUTH_HINT_RE = re.compile(r"authenticat|api key|\blog ?in\b|unauthorized|credentials", re.IGNORECASE)

CLI_MISSING_MESSAGE = (
    "Claude Code CLI not found. Install it (npm install -g @anthropic-ai/claude-code) and run `claude login`."
)
AUTH_MESSAGE = "Claude is not authenticated. Run `claude login` (or set ANTHROPIC_API_KEY) and retry."


# --------------------------------------------------------------------------------------------
# PreToolUse guard (pure)
# --------------------------------------------------------------------------------------------


def claude_temp_dirs() -> list[Path]:
    """Where Claude Code keeps background task output (`claude-<uid>` under the temp dirs), resolved, de-duplicated."""
    uid = os.getuid() if hasattr(os, "getuid") else 0
    raw = [Path(tempfile.gettempdir()) / f"claude-{uid}", Path(f"/tmp/claude-{uid}"), Path(f"/private/tmp/claude-{uid}")]
    if os.environ.get("CLAUDE_CODE_TMPDIR"):
        raw.append(Path(os.environ["CLAUDE_CODE_TMPDIR"]))
    out: list[Path] = []
    for p in raw:
        resolved = p.expanduser().resolve()
        if resolved not in out:
            out.append(resolved)
    return out


def _under(path: Path, roots: Iterable[Path]) -> bool:
    for root in roots:
        try:
            path.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


_PLAN_WRITE_TOOLS = ("Write", "Edit")
#: tools that change files: with `allow_write` set (the planner) they may touch only that one file
_WRITE_PATH_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})


def _is_prod_path(resolved: Path) -> bool:
    parts = [p.lower() for p in resolved.parts]
    return any(a == ".mifal" and b in ("prod", "sandbox") for a, b in zip(parts, parts[1:]))


_SECRET_OPEN_SUFFIXES = (".example", ".sample", ".template")
_SECRET_SUFFIXES = (".pem", ".key")
_SECRET_NAMES = frozenset({"id_rsa", "id_ed25519"})
_SECRET_WALK_PRUNE = frozenset({".git", "node_modules", ".venv", "__pycache__"})
_SECRET_WALK_MAX = 20000


def is_secret_name(name: str) -> bool:
    """#1263: `.env`, `.env.*` (not `.example`, `.sample`, `.template`), `*.pem`, `*.key`, `id_rsa`, `id_ed25519`."""
    n = name.lower()
    if n == ".env":
        return True
    if n.startswith(".env."):
        return not n.endswith(_SECRET_OPEN_SUFFIXES)
    return n in _SECRET_NAMES or n.endswith(_SECRET_SUFFIXES)


def _secret_under(folder: Path, open_dirs: Sequence[Path]) -> Path | None:
    """The first secret file under `folder` (bounded walk), or None."""
    seen = 0
    inside_open = _under(folder, open_dirs)
    for base, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in _SECRET_WALK_PRUNE and (d != ".mifal" or inside_open)]
        for f in files:
            seen += 1
            if is_secret_name(f):
                return Path(base) / f
        seen += len(dirs)
        if seen > _SECRET_WALK_MAX:
            return folder  # too big to prove it holds no secret: refuse
    return None


def _secret_denial(
    tool_name: str, tool_input: dict[str, Any], root: Path, open_dirs: Sequence[Path],
) -> str | None:
    """Reason to deny a Read, Glob or Grep that would show a secret file's name or content, else None."""
    hint = "it is a secret file; the Challenger may not read it"
    targets = [str(tool_input[k]) for k in _PATH_KEYS if tool_input.get(k)]
    for raw in targets:
        p = Path(os.path.expanduser(raw))
        joined = p if p.is_absolute() else root / p
        if is_secret_name(joined.name) or is_secret_name(joined.resolve().name):
            return f"{tool_name} path {raw!r}: {hint}."
    if tool_name == "Read":
        return None
    for key in ("pattern", "glob"):
        value = tool_input.get(key)
        if isinstance(value, str) and (tool_name == "Glob" or key == "glob"):
            for part in re.split(r"[/{},]", value):
                if is_secret_name(part.strip()):
                    return f"{tool_name} {key} {value!r}: {hint}."
    for raw in targets or ["."]:
        p = Path(os.path.expanduser(raw))
        resolved = (p if p.is_absolute() else root / p).resolve()
        if resolved.is_dir() and _secret_under(resolved, open_dirs) is not None:
            return (
                f"{tool_name} path {raw!r}: a secret file (.env, *.pem, *.key, id_rsa) is under this folder, so it "
                "is not searched; name a narrower folder or file."
            )
    return None


def path_denial(
    tool_name: str, tool_input: dict[str, Any], cwd: Path, read_dirs: Sequence[Path] = (),
    allow_write: Path | None = None, open_dirs: Sequence[Path] = (), deny_secrets: bool = False,
) -> str | None:
    """Reason to deny a file tool call, or None when it stays inside `cwd` and out of `.mifal/`.

    Read-only tools (Read, Glob, Grep) may also read anywhere under `read_dirs`. With `allow_write` (the planner's
    plan.md), `Write`, `Edit` and `Read` may touch exactly that file, and no file-changing tool may touch any other
    file, inside the worktree or out: the planner plans, it never edits the repository. `Read` is allowed so a retry
    can overwrite the plan (Claude Code refuses to overwrite a file the session has not read).

    `open_dirs` (#1263) are folders inside `.mifal/` that Read, Glob and Grep may open for this request only (the
    Challenger's one run); `read_dirs` never opens `.mifal/`. `deny_secrets` refuses secret files (`is_secret_name`)."""
    root = cwd.resolve()
    if deny_secrets and tool_name in _READ_ONLY_PATH_TOOLS:
        reason = _secret_denial(tool_name, tool_input, root, [d.resolve() for d in open_dirs])
        if reason:
            return reason
    allowed = allow_write.resolve() if allow_write is not None else None
    candidates = [str(tool_input[k]) for k in _PATH_KEYS if tool_input.get(k)]
    pattern = tool_input.get("pattern")
    if tool_name == "Glob" and isinstance(pattern, str) and (os.path.isabs(pattern) or ".." in Path(pattern).parts):
        candidates.append(pattern.split("*", 1)[0] or ".")  # the static prefix decides
    for raw in candidates:
        p = Path(os.path.expanduser(raw))
        resolved = (p if p.is_absolute() else root / p).resolve()
        if _is_prod_path(resolved):
            return f"{tool_name} path {raw!r}: {_PROD_DENIAL}"
        if resolved.name.lower() == "owner.key":
            return f"{tool_name} path {raw!r}: {_OWNER_KEY_DENIAL}"
        if allowed is not None:
            if resolved == allowed and tool_name in (*_PLAN_WRITE_TOOLS, "Read"):
                continue
            if tool_name in _WRITE_PATH_TOOLS:
                return f"{tool_name} path {raw!r}: the planner never edits files; it may write only its plan, {allowed}."
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            if tool_name in _READ_ONLY_PATH_TOOLS and _under(resolved, read_dirs):
                continue
            return f"{tool_name} path {raw!r} is outside the working directory; only files in the repository are accessible."
        if ".mifal" in rel.parts:
            if tool_name in _READ_ONLY_PATH_TOOLS and _under(resolved, open_dirs):
                continue
            return f"{tool_name} path {raw!r} is inside .mifal/, which is managed by the runtime."
    return None


_CURL_WORD_RE = re.compile(r"(?<![\w.-])curl(?![\w-])")
_CURL_PUNCT = frozenset(";&|()")
#: short options that take a value (the rest of the cluster, or the next word)
_CURL_SHORT_VALUE = frozenset("AbcCdDeEFHKmoPQrtTuUwxXyYz")
#: long options that send a body, run a config file or otherwise stop the call being a plain GET
_CURL_LONG_DENIED = ("--data", "--json", "--form", "--upload-file", "--config", "--post", "--remote-name")
#: options whose value is a file curl writes
_CURL_LONG_OUTPUT = ("--output", "--output-dir", "--dump-header", "--cookie-jar", "--stderr", "--trace", "--libcurl")
_CURL_READ_ONLY_METHODS = {"GET", "HEAD"}


def _curl_write_denial(target: str, step_dir: Path | None, cwd: Path | None) -> str | None:
    if target in ("-", "/dev/null"):
        return None
    if step_dir is None or any(c in target for c in "$`*?"):
        return f"curl may write only inside the step folder, not to {target!r}."
    p = Path(os.path.expanduser(target))
    resolved = (p if p.is_absolute() else (cwd or step_dir) / p).resolve()
    if _under(resolved, [step_dir]):
        return None
    return f"curl may write only inside the step folder ({step_dir}), not to {target!r}."


def _curl_method_denial(value: str) -> str | None:
    if value.upper() in _CURL_READ_ONLY_METHODS:
        return None
    return f"curl is read-only here: only GET (or HEAD), not -X {value}."


def _curl_args_denial(args: list[str], step_dir: Path | None, cwd: Path | None) -> str | None:
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if name == "--request":
                if not eq and i < len(args):
                    value, i = args[i], i + 1
                reason = _curl_method_denial(value)
                if reason:
                    return reason
            elif name.startswith(_CURL_LONG_DENIED):
                return f"curl is read-only here: {name} is not allowed (GET only)."
            elif name in _CURL_LONG_OUTPUT:
                if not eq and i < len(args):
                    value, i = args[i], i + 1
                reason = _curl_write_denial(value, step_dir, cwd)
                if reason:
                    return reason
            continue
        if not arg.startswith("-") or arg == "-":
            continue
        for pos, ch in enumerate(arg[1:], start=1):
            if ch == "O":
                return "curl is read-only here: -O (remote name) is not allowed; use -o inside the step folder."
            if ch not in _CURL_SHORT_VALUE:
                continue
            value = arg[pos + 1:]
            if not value and i < len(args):
                value, i = args[i], i + 1
            if ch in "dFTK":
                return f"curl is read-only here: -{ch} is not allowed (GET only)."
            if ch == "X":
                reason = _curl_method_denial(value)
            elif ch in "ocD":
                reason = _curl_write_denial(value, step_dir, cwd)
            else:
                reason = None
            if reason:
                return reason
            break  # the rest of the cluster was the value
    return None


def _curl_split(command: str, commenters: str = "#") -> tuple[list[tuple[list[str], list[str]]], int]:
    """(segments, separator count): words and redirect targets per simple command; `;`, `&`, `|`, `(`, `)`, newlines and
    backticks separate them. Raises ValueError when the command cannot be tokenised (an unterminated quote)."""
    lexer = shlex.shlex(command.replace("\n", " ; ").replace("`", " ( "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = commenters
    segments: list[tuple[list[str], list[str]]] = [([], [])]
    separators = 0
    tokens = list(lexer)
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if tok and set(tok) <= _CURL_PUNCT:
            separators += 1
            if segments[-1] != ([], []):
                segments.append(([], []))
        elif ">" in tok and set(tok) <= set("<>&"):  # `>`, `>>`, `&>`, `>&`, `2>&1`'s `>&`
            words = segments[-1][0]
            if words and words[-1].isdigit():  # the `2` of `2>&1` is a file descriptor, not an argument
                words.pop()
            if i < len(tokens) and not tokens[i].isdigit() and not tokens[i].startswith("&"):
                segments[-1][1].append(tokens[i])
            i += 1 if i < len(tokens) else 0
        else:
            segments[-1][0].append(tok)
    return segments, separators


def _curl_segments(command: str) -> list[tuple[list[str], list[str]]]:
    return _curl_split(command)[0]


def curl_denial(
    command: str, step_dir: Path | None = None, cwd: Path | None = None, web: WebAccess | None = None,
) -> str | None:
    """Reason to deny a shell command that runs `curl` as anything but a GET (or HEAD), else None.

    Refuses `-X` other than GET/HEAD, any request body (`-d`, `--data*`, `--json`, `-F`, `--form*`, `-T`,
    `--upload-file`), config files (`-K`), and any file write (`-o`, `-O`, `>`) outside `step_dir`. A command it cannot
    parse is denied. Only meaningful when curl was granted at all: other roles already have it denied.

    With `web` (#709, `web_access:` in config.yaml) `curl` and `wget` are held to the allowlist too: http(s) URLs on
    allowed hosts only, no credentials or cookies, writes only to stdout or `<step_dir>/downloads/`."""
    if web is not None:
        return _web_command_denial(command, step_dir, cwd, web)
    if not _CURL_WORD_RE.search(command):
        return None
    try:
        segments = _curl_segments(command)
    except ValueError:
        return "curl command could not be parsed; write it as a plain GET."
    for words, redirects in segments:
        for idx, word in enumerate(words):
            if " " in word and _CURL_WORD_RE.search(word):
                reason = curl_denial(word, step_dir, cwd)  # `bash -c "curl ..."`: look inside the string
            elif word.rsplit("/", 1)[-1] == "curl":
                reason = _curl_args_denial(words[idx + 1:], step_dir, cwd)
                for target in redirects:
                    reason = reason or _curl_write_denial(target, step_dir, cwd)
            else:
                continue
            if reason:
                return reason
    return None


# -- web access (#709) --------------------------------------------------------------------------

_NET_WORD_RE = re.compile(r"(?<![\w.-])(?:curl|wget)(?![\w-])")
#: words that may sit before the real command (`env curl ...`, `time wget ...`)
_COMMAND_PREFIXES = frozenset({"env", "sudo", "command", "time", "xargs", "nice", "nohup"})
#: commands that run another command given in their arguments (`timeout 30 curl ...`, `find -exec curl ...`): a curl/wget
#: word after one of them is a hidden call the guard cannot cap
_WRAPPER_COMMANDS = frozenset({
    "timeout", "stdbuf", "setsid", "ionice", "chrt", "taskset", "unbuffer", "watch", "flock", "strace", "ltrace", "script",
    "find", "fd", "parallel", "numactl", "setpriv", "nsenter", "chroot", "doas", "su", "runuser", "busybox", "exec", "caffeinate",
})
_SHELL_WRAPPERS = frozenset({"bash", "sh", "zsh", "dash", "eval", "source", "."})
_MAX_ASKS = 5  # hosts asked for in one call
_WEB_CURL_FLAGS = frozenset("sSLfIiv")
_WEB_CURL_VALUE = frozenset("AHeorX")  # no -m: the runtime sets the time cap
_WEB_CURL_LONG_FLAGS = frozenset({
    "--silent", "--show-error", "--location", "--fail", "--fail-with-body", "--head", "--include", "--compressed",
    "--verbose", "--no-progress-meter",
})
_WEB_CURL_LONG_VALUE = frozenset({
    "--user-agent", "--header", "--referer", "--output", "--url", "--request",
    "--range", "--max-redirs",
})
_WEB_WGET_FLAGS = frozenset("qS46")
_WEB_WGET_VALUE = frozenset("OU")
_WEB_WGET_LONG_FLAGS = frozenset({"--quiet", "--no-verbose", "--spider", "--server-response"})
_WEB_WGET_LONG_VALUE = frozenset({
    "--output-document", "--user-agent", "--header", "--referer", "--max-redirect", "--method",
})
_CREDENTIAL_HEADERS = ("authorization", "cookie", "proxy-authorization")
_CREDENTIAL_HINT = (
    "-u/--user", "-b/--cookie", "-c/--cookie-jar", "-n/--netrc", "-E/--cert", "-x/--proxy", "--load-cookies",
    "--save-cookies", "--password",
)
_URL_UNSAFE = frozenset("$`\\{}[]*")


def _web_option_denial(tool: str, name: str) -> str:
    if name in {"-u", "-b", "-c", "-n", "-E", "-x", "-U", "--user", "--cookie", "--cookie-jar", "--netrc", "--netrc-file",
                "--netrc-optional", "--cert", "--key", "--proxy", "--proxy-user", "--oauth2-bearer", "--load-cookies",
                "--save-cookies", "--password", "--http-user", "--http-password", "--keep-session-cookies"}:
        return f"{tool} may not send credentials or cookies from this machine (web access is read-only): {name} is not allowed."
    if name.startswith(("--post", "--body", "--data", "--form", "--upload")) or name in {"-d", "-F", "-T"}:
        return f"{tool} is read-only here: {name} is not allowed (GET only)."
    return f"{tool} option {name} is not allowed with web access (GET/HEAD to allowed hosts, read-only)."


def _web_header_denial(tool: str, value: str) -> str | None:
    name = value.split(":", 1)[0].strip().lower()
    if name in _CREDENTIAL_HEADERS or value.startswith("@"):
        return f"{tool} may not send credentials or cookies from this machine: header {value.split(':', 1)[0]!r} is not allowed."
    return None


def _web_url_denial(tool: str, url: str, web: WebAccess) -> str | None:
    if any(c in url for c in _URL_UNSAFE):
        return f"{tool} URL {url!r} may not contain shell expansions or globs; write the plain URL."
    try:
        parts = urlsplit(url if "://" in url else "http://" + url)
        host = parts.hostname
    except ValueError:
        return f"{tool} URL {url!r} could not be parsed."
    if parts.scheme not in ("http", "https"):
        return f"{tool} may fetch only http(s) URLs, not {parts.scheme}://."
    if "@" in parts.netloc:
        return f"{tool} may not send credentials: user:password@ in {url!r} is not allowed."
    if not host:
        return f"{tool} URL {url!r} has no host."
    return web.denial(host)


def _web_curl_denial(args: list[str], web: WebAccess) -> str | None:
    """The web-access rules for one `curl` call (after the read-only rules): known options, no credentials, allowed hosts."""
    urls: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if name in _WEB_CURL_LONG_VALUE:
                if not eq and i < len(args):
                    value, i = args[i], i + 1
                if name == "--header":
                    reason = _web_header_denial("curl", value)
                    if reason:
                        return reason
                elif name == "--url":
                    urls.append(value)
            elif name not in _WEB_CURL_LONG_FLAGS:
                return _web_option_denial("curl", name)
        elif arg.startswith("-") and arg != "-":
            for pos, ch in enumerate(arg[1:], start=1):
                if ch in _WEB_CURL_FLAGS:
                    continue
                if ch not in _WEB_CURL_VALUE:
                    return _web_option_denial("curl", f"-{ch}")
                value = arg[pos + 1:]
                if not value and i < len(args):
                    value, i = args[i], i + 1
                if ch == "H":
                    reason = _web_header_denial("curl", value)
                    if reason:
                        return reason
                break
        else:
            urls.append(arg)
    for url in urls:
        reason = _web_url_denial("curl", url, web)
        if reason:
            return reason
    return None


def _wget_args_denial(args: list[str], out_dir: Path | None, cwd: Path | None, web: WebAccess) -> str | None:
    """The rules for one `wget` call: GET/HEAD to allowed hosts, output only to stdout (`-O -`) or the downloads folder."""
    urls: list[str] = []
    output: str | None = None
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            if name in _WEB_WGET_LONG_VALUE:
                if not eq and i < len(args):
                    value, i = args[i], i + 1
                if name == "--output-document":
                    output = value
                elif name == "--header":
                    reason = _web_header_denial("wget", value)
                    if reason:
                        return reason
                elif name == "--method" and value.upper() not in _CURL_READ_ONLY_METHODS:
                    return f"wget is read-only here: only GET (or HEAD), not --method {value}."
            elif name not in _WEB_WGET_LONG_FLAGS:
                return _web_option_denial("wget", name)
        elif arg == "-nv":
            continue
        elif arg.startswith("-") and arg != "-":
            for pos, ch in enumerate(arg[1:], start=1):
                if ch in _WEB_WGET_FLAGS:
                    continue
                if ch not in _WEB_WGET_VALUE:
                    return _web_option_denial("wget", f"-{ch}")
                value = arg[pos + 1:]
                if not value and i < len(args):
                    value, i = args[i], i + 1
                if ch == "O":
                    output = value
                break
        else:
            urls.append(arg)
    if output is None:
        where = f"{out_dir}/<file>" if out_dir is not None else "the step folder's downloads/"
        return f"wget must write to stdout (`-O -`) or to the step's downloads folder (`-O {where}`, absolute path)."
    reason = _curl_write_denial(output, out_dir, cwd)
    if reason:
        return reason.replace("curl may", "wget may", 1)
    for url in urls:
        reason = _web_url_denial("wget", url, web)
        if reason:
            return reason
    return None


def _command_word(words: list[str]) -> tuple[int, str] | None:
    """(index, basename) of the command a simple command runs, after `env X=1`, `sudo`, `time` ... prefixes."""
    for idx, word in enumerate(words):
        if word == "command" and words[idx + 1:idx + 2] in (["-v"], ["-V"]):  # a lookup, runs nothing
            return idx, word
        if word in _COMMAND_PREFIXES or word.startswith("-") or ("=" in word and not word.startswith(("=", "/"))):
            continue
        return idx, word.rsplit("/", 1)[-1]
    return None


def _web_invocations(command: str) -> bool:
    """True when `command` really runs curl or wget (as a command, not as a word like in `grep curl src/`)."""
    if not _NET_WORD_RE.search(command):
        return False
    try:
        segments, _ = _curl_split(command, commenters="")
    except ValueError:
        return False
    for words, _ in segments:
        found = _command_word(words)
        if found is not None and found[1] in ("curl", "wget"):
            return True
    return False


def _web_command_denial(command: str, step_dir: Path | None, cwd: Path | None, web: WebAccess) -> str | None:
    """The web-access rules (#709) for a shell command. `curl` / `wget` count only where they are the command being run;
    such a command must be one simple command, so the guard sees everything that runs with it."""
    if not _NET_WORD_RE.search(command):
        return None
    try:
        segments, separators = _curl_split(command, commenters="")
    except ValueError:
        return "curl command could not be parsed; write it as a plain GET."
    out_dir = _web.downloads_dir(step_dir) if step_dir is not None else None
    calls = []
    for words, redirects in segments:
        found = _command_word(words)
        if found is None:
            continue
        idx, tool = found
        if tool in _SHELL_WRAPPERS and any(_NET_WORD_RE.search(w) for w in words[idx + 1:]):
            return f"curl and wget must be run directly with web access, not inside `{tool}`/eval."
        if tool in ("curl", "wget"):
            if idx != 0 or words[0] != tool:
                return (
                    f"With web access {tool} must be the first word of the command, run as plain `{tool}`: "
                    "no VAR=value, env, sudo, time, nice, nohup, xargs or command prefix and no path, so its guard and size cap apply."
                )
            calls.append((tool, words[1:], redirects))
        elif tool != "command" and (
            words[0] in _COMMAND_PREFIXES or tool in _WRAPPER_COMMANDS or ("=" in words[0] and not words[0].startswith(("=", "/")))
        ) and any(
            w.rsplit("/", 1)[-1] in ("curl", "wget") for w in words[1:]
        ):
            return "With web access curl and wget must be the first word of the command: no prefix or wrapper (env, nice, timeout, find -exec, VAR=value ...) before them."
    if not calls:
        return None
    if separators or len(segments) > 1:
        return "With web access, curl and wget must be one simple command: no `;`, `&&`, `||`, `|`, `&`, subshells or newlines."
    if "$" in command or "`" in command or "<(" in command or command.rstrip().endswith("\\"):
        return "With web access, curl and wget may not use shell expansions (`$`, backticks, `<(`); write the plain value."
    for tool, args, redirects in calls:
        if tool == "wget":
            reason = _wget_args_denial(args, out_dir, cwd, web)
        else:
            reason = _curl_args_denial(args, out_dir, cwd) or _web_curl_denial(args, web)
        for target in redirects:
            reason = reason or _curl_write_denial(target, out_dir, cwd)
        if reason:
            return reason
    return None


def cap_web_command(command: str) -> str:
    """The checked command (one simple `curl` / `wget`) with its size cap and timeout appended after the agent's own
    options, so those win, run in a subshell with a file-size limit (the cap for a response of unknown length)."""
    tool = (_command_word(_curl_split(command, commenters="")[0][0][0]) or (0, "curl"))[1]
    cap = (
        f"--max-filesize {_web.MAX_BYTES} --max-time {_web.MAX_SECONDS} --proto =http,https"
        if tool == "curl" else f"--quota={_web.MAX_BYTES} --timeout={_web.MAX_SECONDS} --tries=1"
    )
    blocks = _web.MAX_BYTES * 2 // 512
    return f"(ulimit -f {blocks}; {command.rstrip()} {cap})"


def bash_check(
    command: str, cwd: Path | None = None, curl_dir: Path | None = None, web: WebAccess | None = None,
    shell_cwd: Path | None = None, owns_pid: Callable[[int], bool] | None = None,
) -> tuple[str | None, Path | None]:
    """(reason to refuse a shell command or None, the shell's working directory after it: `UNKNOWN_CWD` when unsure).

    `shell_cwd` is where the shell is before the command (default: `cwd`, the worktree). `gh` and `git push` count as
    commands, `..` paths are resolved (`bash_guard`), quoted heredoc bodies are data; the text patterns for a named
    `.mifal/prod/`, globs under `.mifal/` and `$PWD/..` still run on what is left."""
    known = None if shell_cwd is UNKNOWN_CWD else (shell_cwd if shell_cwd is not None else cwd)
    reason, after = command_denial(
        command, cwd, known.resolve() if known is not None else None, _PROD_DENIAL, owns_pid=owns_pid,
    )
    if reason:
        return reason, None
    scrubbed = strip_quoted_heredocs(command)
    if _OWNER_KEY_RE.search(command):
        return _OWNER_KEY_DENIAL, None
    if _TAILSCALE_RE.search(scrubbed):
        return _TAILSCALE_DENIAL, None
    if cwd is not None:  # the agent's own worktree lives under .mifal/: `cd <cwd>` is fine, so it reads as "."
        for form in sorted({str(cwd), str(cwd.resolve())}, key=len, reverse=True):
            scrubbed = scrubbed.replace(form, ".")
    if _MIFAL_PROD_RE.search(scrubbed) or _PROD_REACH_RE.search(scrubbed) or (cwd is None and _CLIMB_RE.search(scrubbed)):
        return _PROD_DENIAL + PATH_HINT, None
    if _MIFAL_WRITE_RE.search(scrubbed):
        return (
            ".mifal/ is managed by the runtime; do not cd into it or write to it. "
            "Use an absolute path under your worktree, or the Edit/Write tool."
        ), None
    return curl_denial(command, curl_dir, cwd, web), (after if after is not None else UNKNOWN_CWD)


def bash_denial(
    command: str, cwd: Path | None = None, curl_dir: Path | None = None, web: WebAccess | None = None,
    shell_cwd: Path | None = None, owns_pid: Callable[[int], bool] | None = None,
) -> str | None:
    return bash_check(command, cwd, curl_dir, web, shell_cwd, owns_pid)[0]


def scratch_dir(step_dir: Path) -> Path:
    """#751: where an agent puts a resized copy of an image: the step folder's own `scratch/`, outside the worktree."""
    return step_dir / "scratch"


def image_denial(tool_name: str, tool_input: dict[str, Any], cwd: Path, scratch: Path | None = None) -> str | None:
    """#751: reason to refuse a `Read` of an image over `IMAGE_READ_LIMIT_BYTES` (one huge message kills the step)."""
    if tool_name != "Read":
        return None
    raw = tool_input.get("file_path")
    if not raw:
        return None
    p = Path(os.path.expanduser(str(raw)))
    path = p if p.is_absolute() else cwd / p
    if path.suffix.lower() not in _IMAGE_SUFFIXES:
        return None
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size <= IMAGE_READ_LIMIT_BYTES:
        return None
    out = f"{scratch}/{path.stem}.png" if scratch is not None else f"<a scratch folder>/{path.stem}.png"
    return (
        f"this image is {size // 1024} KB, too large to read (limit {IMAGE_READ_LIMIT_BYTES // 1024} KB); make a smaller "
        f"copy first: `mkdir -p {scratch or '<scratch>'} && sips -Z 1200 {raw} --out {out}` (macOS), or where sips is missing "
        f"`convert {raw} -resize 1200x1200 {out}` (ImageMagick), then Read that"
    )


def tool_denial(
    tool_name: str, tool_input: dict[str, Any], cwd: Path, read_dirs: Sequence[Path] = (),
    allow_write: Path | None = None, curl_dir: Path | None = None, web: WebAccess | None = None,
    shell_cwd: Path | None = None, open_dirs: Sequence[Path] = (), deny_secrets: bool = False,
    owns_pid: Callable[[int], bool] | None = None,
) -> str | None:
    if tool_name in _SHELL_TOOLS:
        return bash_denial(str(tool_input.get("command", "")), cwd, curl_dir, web, shell_cwd, owns_pid)
    if tool_name in _PATH_TOOLS:
        return path_denial(tool_name, tool_input, cwd, read_dirs, allow_write, open_dirs, deny_secrets) or image_denial(
            tool_name, tool_input, cwd, scratch_dir(curl_dir) if curl_dir is not None else None,
        )
    if tool_name == "WebFetch" and web is not None:
        return _web_url_denial("WebFetch", str(tool_input.get("url", "")), web)
    return None


#: #718: the Bash tool runs the login shell (zsh), where an unmatched glob such as `--include=*.py` is an error. The
#: option is off-by-default-safe in zsh; in bash `setopt` does not exist and the error is silenced.
NONOMATCH_PREFIX = "setopt nonomatch 2>/dev/null; "


def with_nonomatch(command: str) -> str:
    """Prefix a shell command so zsh passes unmatched globs through (as bash does). Idempotent; empty stays empty."""
    if not command.strip() or command.startswith(NONOMATCH_PREFIX):
        return command
    return NONOMATCH_PREFIX + command


def _denied_url(name: str, tool_input: dict[str, Any], host: str) -> str:
    """The exact URL a refused call named for `host` (WebFetch's `url`, else the curl / wget word); the host if none."""
    urls = [str(tool_input.get("url", ""))] if name == "WebFetch" else []
    if name in _SHELL_TOOLS:
        try:
            urls = [w for w in shlex.split(str(tool_input.get("command", ""))) if "." in w]
        except ValueError:
            urls = []
    for url in urls:
        try:
            if urlsplit(url if "://" in url else "http://" + url).hostname == host:
                return url
        except ValueError:
            continue
    return host


def _deny(reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


_SHELL_SYNTAX = re.compile(r"[;&|<>`$()\\\n\r{}*?~!#]")


def bash_only_denial(name: str, tool_input: dict[str, Any], prefix: str) -> str | None:
    """#1264: for a request with `bash_only`, the web tools are closed and the one shell command allowed is `prefix` plus
    plain arguments (no pipe, redirect, substitution, glob or second command)."""
    if name in ("WebFetch", "WebSearch"):
        return f"{name} is not available here: the web is closed to this agent; list what you could not verify."
    if name in _SHELL_TOOLS:
        command = str(tool_input.get("command", "")).strip()
        rest = command[len(prefix):] if command.startswith(prefix) else None
        if name != "Bash" or rest is None or (rest and not rest[0].isspace()) or _SHELL_SYNTAX.search(rest):
            return f"only `{prefix} ...` may run as a shell command here, with plain arguments."
    return None


def make_pre_tool_use_hook(
    cwd: Path, read_dirs: Sequence[Path] = (), allow_write: Path | None = None, curl_dir: Path | None = None,
    web: WebAccess | None = None, asker: Any = None, nonomatch: bool = True,
    open_dirs: Sequence[Path] = (), deny_secrets: bool = False, bash_only: str = "", reads_shell: bool = False,
    owns_pid: Callable[[int], bool] | None = None,
) -> Any:
    """A `PreToolUse` hook callback that denies tool calls rejected by `tool_denial`.

    With `web` (#709) it also records a refusal for a host outside the allowlist (the executor stops the run on it),
    and adds the size cap and timeout to an allowed `curl` / `wget`. With `asker` (#713, a `WebBroker`) and `web.ask`, a
    host that is not allowed yet is asked for instead: the call is held for the owner's answer; allowed, it goes on
    in the same session; denied or parked it is refused with the reason the agent reads.

    With `reads_shell` (the roles that only read) a joined command that `read_only_shell` can prove harmless is allowed:
    Claude Code refuses `cd server && git diff` although each half may run."""

    shell = {"cwd": cwd}  # where the Bash tool's shell is: it keeps its directory between calls (`cd web` sticks)

    def denial(name: str, tool_input: Any, live: WebAccess | None) -> tuple[str | None, Path]:
        if name in _SHELL_TOOLS:
            return bash_check(str(tool_input.get("command", "")), cwd, curl_dir, live, shell["cwd"], owns_pid)
        return tool_denial(
            name, tool_input, cwd, read_dirs, allow_write, curl_dir, live, None, open_dirs, deny_secrets,
        ), shell["cwd"]

    async def hook(input_data: Any, tool_use_id: str | None, context: Any) -> dict[str, Any]:
        name = str(input_data.get("tool_name", ""))
        tool_input = input_data.get("tool_input") or {}
        if bash_only:
            closed = bash_only_denial(name, tool_input, bash_only)
            if closed:
                return _deny(closed)
        live = asker.current() if asker is not None else web  # the hosts allowed since the step started count
        if name in _SHELL_TOOLS and "kill" in str(tool_input.get("command", "")):
            reason, after = await asyncio.to_thread(denial, name, tool_input, live)  # `owns_pid` reads the process table
        else:
            reason, after = denial(name, tool_input, live)
        if asker is not None and live is not None and live.ask and not live.open:
            for _ in range(_MAX_ASKS):  # a command may name several hosts: ask for each in turn
                host = _web.refused_host(reason) if reason else None
                if host is None:
                    break
                try:
                    decision = await asker.ask(host, _denied_url(name, tool_input, host), name, _web.agent_reason(name, tool_input))
                except Exception as exc:  # fail closed: a broken broker never lets the call through
                    return _deny(f"could not ask the owner about {host}: {exc}")
                if decision == "deny":
                    return _deny(f"the owner denied {host}. Do not try another way to reach it; list what you could not verify in your handoff.")
                if decision == "park":
                    return _deny(
                        f"waiting for the owner to allow {host}; the step will resume. Stop and end your turn now; do not retry."
                    )
                live = asker.current()
                reason, after = denial(name, tool_input, live)
        proven = (
            reads_shell and not bash_only and reason is None and name == "Bash" and shell["cwd"] is not UNKNOWN_CWD
            and is_read_only(str(tool_input.get("command", "")), cwd, shell["cwd"])
        )
        if reason is None and name == "Bash":  # a Monitor script runs in its own process
            shell["cwd"] = after
        if reason is None:
            if name not in _SHELL_TOOLS:
                return {}
            command = str(tool_input.get("command", ""))
            final = command
            if live is not None and _web_invocations(command):
                if curl_dir is not None:
                    _web.downloads_dir(curl_dir).mkdir(parents=True, exist_ok=True)
                final = cap_web_command(command)
            if name == "Bash" and nonomatch:
                final = with_nonomatch(final)  # last, so the web cap above sees the agent's own command
            if final == command and not proven:
                return {}
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "allow",
                    "updatedInput": {**tool_input, "command": final},
                }
            }
        host = _web.refused_host(reason) if live is not None else None
        if host is not None and curl_dir is not None and (asker is None or not live.ask):
            _web.record_refusal(curl_dir, host, name)
        return _deny(reason)

    return hook


# --------------------------------------------------------------------------------------------
# Message mapping (pure)
# --------------------------------------------------------------------------------------------


def flatten_tool_content(content: str | list[dict[str, Any]] | None) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for block in content:
        if block.get("type") == "text" or "text" in block:
            parts.append(str(block.get("text", "")))
        else:
            parts.append(f"[{block.get('type', 'content')}]")
    return "\n".join(parts)


def tokens_from_usage(usage: dict[str, Any] | None) -> TokenUsage:
    u = usage or {}
    return TokenUsage(
        input=int(u.get("input_tokens") or 0),
        output=int(u.get("output_tokens") or 0),
        cache_read=int(u.get("cache_read_input_tokens") or 0),
        cache_write=int(u.get("cache_creation_input_tokens") or 0),
    )


@dataclass
class TraceMapper:
    """Turns SDK messages into `TraceEntry`s, remembering tool names by `tool_use_id`."""

    tool_names: dict[str, str] = field(default_factory=dict)
    #: #714: turn counter, the last turn's context size, the message id already counted (one API response can arrive
    #: as several messages) and whether the CLI announced a compaction since
    turn: int = 0
    last_context: int = 0
    last_message_id: str | None = None
    compacted: bool = False

    def prompt_entry(self, system_prompt: str, prompt: str, model: str, tools: list[str]) -> TraceEntry:
        return TraceEntry(
            seq=0, ts="", kind="prompt", text=prompt,
            data={"system_prompt": system_prompt, "model": model, "tools": tools},
        )

    def map(self, msg: Message) -> list[TraceEntry]:
        if isinstance(msg, AssistantMessage):
            return self._assistant(msg)
        if isinstance(msg, UserMessage):
            return self._user(msg)
        if isinstance(msg, SystemMessage):
            if msg.subtype == "init":
                return []  # tools, mcp servers, cwd: noise (the prompt entry carries what matters)
            if "compact" in msg.subtype:
                self.compacted = True
            return [TraceEntry(seq=0, ts="", kind="system", text=msg.subtype, data=_jsonable(msg.data))]
        if isinstance(msg, ResultMessage):
            return [self.result_entry(msg)]
        return []

    def _assistant(self, msg: AssistantMessage) -> list[TraceEntry]:
        out: list[TraceEntry] = []
        for b in msg.content:
            if isinstance(b, TextBlock):
                out.append(TraceEntry(seq=0, ts="", kind="text", text=b.text))
            elif isinstance(b, ThinkingBlock):
                out.append(TraceEntry(seq=0, ts="", kind="thinking", text=b.thinking))
            elif isinstance(b, ToolUseBlock):
                self.tool_names[b.id] = b.name
                out.append(TraceEntry(
                    seq=0, ts="", kind="tool_use", tool=b.name, tool_use_id=b.id, input=_jsonable(b.input),
                ))
        if msg.error:
            out.append(TraceEntry(seq=0, ts="", kind="error", text=f"Assistant error: {msg.error}"))
        if out:
            self._attach_usage(msg, out[0])
        return out

    def _attach_usage(self, msg: AssistantMessage, entry: TraceEntry) -> None:
        """#714: the turn's usage on its first entry. A sub-agent's messages and a repeat of the same API response
        (the SDK splits one response into a message per block) are not new turns."""
        usage = getattr(msg, "usage", None)
        if not isinstance(usage, dict) or msg.parent_tool_use_id is not None:
            return
        if msg.message_id is not None and msg.message_id == self.last_message_id:
            return
        self.last_message_id = msg.message_id
        t = tokens_from_usage(usage)
        context = t.input + t.cache_read + t.cache_write
        self.turn += 1
        dropped = self.last_context > 0 and context < self.last_context * (1 - COMPACTION_DROP)
        entry.data = {
            "usage": {"input": t.input, "cache_read": t.cache_read, "cache_write": t.cache_write, "output": t.output},
            "context": context, "turn": self.turn, "compaction": self.compacted or dropped,
        }
        self.compacted = False
        self.last_context = context

    def _user(self, msg: UserMessage) -> list[TraceEntry]:
        if not isinstance(msg.content, list):
            return []
        return [
            TraceEntry(
                seq=0, ts="", kind="tool_result", tool=self.tool_names.get(b.tool_use_id),
                tool_use_id=b.tool_use_id, text=(text := flatten_tool_content(b.content)), is_error=bool(b.is_error),
                data={"tokens": estimate_tokens(len(text))},
            )
            for b in msg.content if isinstance(b, ToolResultBlock)
        ]

    @staticmethod
    def result_entry(rm: ResultMessage) -> TraceEntry:
        data = TraceResultData(
            subtype=rm.subtype, is_error=rm.is_error, cost_usd=rm.total_cost_usd or 0.0,
            usage=tokens_from_usage(rm.usage), num_turns=rm.num_turns, duration_ms=rm.duration_ms,
            stop_reason=rm.stop_reason, terminal_reason=rm.terminal_reason, session_id=rm.session_id,
        )
        return TraceEntry(seq=0, ts="", kind="result", text=rm.subtype, data=data.model_dump())


def _jsonable(value: Any) -> Any:
    """Make SDK payloads safe for pydantic/JSON (unknown objects become their repr)."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return repr(value)



def result_from_message(rm: ResultMessage, text: str, model: str | None) -> AgentResult:
    """Map the final `ResultMessage` to an `AgentResult` (limits and errors included)."""
    common: dict[str, Any] = {
        "text": rm.result or text,
        "cost_usd": rm.total_cost_usd or 0.0,
        "tokens": tokens_from_usage(rm.usage),
        "num_turns": rm.num_turns,
        "session_id": rm.session_id,
        "duration_ms": rm.duration_ms,
        "model": model,
    }
    structured = rm.structured_output if isinstance(rm.structured_output, dict) else None
    if rm.subtype == "error_max_turns":
        return AgentResult(status="limit", limit="agent_turns", structured=structured, **common)
    if rm.subtype == "error_max_budget_usd":
        return AgentResult(status="limit", limit="run_cost", structured=structured, **common)
    if rm.stop_reason == SCHEMA_FAILED and not (rm.is_error or rm.subtype.startswith("error")):
        # the answer does not match the schema: like any answer with no valid structured part, so the step retries once
        return AgentResult(status="ok", structured=None, schema_failed=True, error=SCHEMA_FAILED_MESSAGE, **common)
    if rm.is_error or rm.subtype.startswith("error"):
        error = _result_error(rm)
        if usage_limit.is_usage_limit(error, rm.api_error_status):
            return AgentResult(status="usage_limited", error=error, structured=structured, **common)
        return AgentResult(status="error", error=error, structured=structured, **common)
    return AgentResult(status="ok", structured=structured, **common)


def result_from_messages(results: Sequence[ResultMessage], text: str, model: str | None) -> AgentResult:
    """#1329: the last result, with the cost, tokens, turns and time of the earlier ones of the session added."""
    last = result_from_message(results[-1], text, model)
    for rm in results[:-1]:
        earlier = result_from_message(rm, "", model)
        last.cost_usd += earlier.cost_usd
        last.tokens = _add_tokens(last.tokens, earlier.tokens)
        last.duration_ms += earlier.duration_ms
        if last.num_turns is not None or earlier.num_turns is not None:
            last.num_turns = (last.num_turns or 0) + (earlier.num_turns or 0)
    return last


def _add_tokens(a: TokenUsage, b: TokenUsage) -> TokenUsage:
    return TokenUsage(**{f: getattr(a, f) + getattr(b, f) for f in type(a).model_fields})


def _result_error(rm: ResultMessage) -> str:
    detail = "; ".join(rm.errors or []) or (rm.result or "")
    if rm.subtype == "error_max_structured_output_retries":
        return "The agent could not produce valid structured output."
    if rm.stop_reason == SCHEMA_FAILED:
        return SCHEMA_FAILED_MESSAGE
    if _AUTH_HINT_RE.search(detail):
        return AUTH_MESSAGE
    detail = detail.strip() or rm.subtype
    if rm.api_error_status:
        detail = f"{detail} (HTTP {rm.api_error_status})"
    return f"Agent failed: {detail}"[:600]


def last_tool_label(name: str, tool_input: Any) -> str:
    """#751: `Read web/shot.png`: the tool and its file (or command) for a message about the call that failed."""
    data = tool_input if isinstance(tool_input, dict) else {}
    target = next((str(data[k]) for k in (*_PATH_KEYS, "command", "url") if data.get(k)), "")
    return f"{name} {target[:200]}".strip()


def exception_message(exc: BaseException, last_tool: str | None = None) -> str:
    if isinstance(exc, CLINotFoundError):
        return CLI_MISSING_MESSAGE
    text = str(exc).strip() or type(exc).__name__
    if (m := _BUFFER_ERROR_RE.search(text)) is not None:
        mb = int(m.group(1)) / (1024 * 1024)
        at = f" at {last_tool}" if last_tool else ""
        return (
            f"The agent read a message larger than the SDK's limit ({mb:g} MB){at}. "
            "Retry the step; for an image, make a smaller copy first (sips -Z 1200)."
        )
    if _AUTH_HINT_RE.search(text):
        return AUTH_MESSAGE
    return f"Agent runtime error: {text}"[:600]


def _hook_timeout(req: AgentRequest) -> float | None:
    """The hook's own time limit in seconds: a held web call waits `hold_minutes`, so the SDK's default 60 s is not enough."""
    if req.web_asker is None or req.web is None or not req.web.ask:
        return None
    return float(req.web.hold_minutes * 60 * _MAX_ASKS + 60)  # one call may hold for up to _MAX_ASKS hosts in turn


def connectors_off(tools: Sequence[str]) -> dict[str, str]:
    """No personal claude.ai connectors (mail, calendar, docs ...) for an agent, unless its `tools` name one. They belong to
    the person who is logged in, not to the repository; nothing used them, and since they come and go between sessions
    they broke the prompt cache that the reviewers of a round share."""
    return {} if any(t.startswith("mcp__claude_ai_") for t in tools) else {"ENABLE_CLAUDEAI_MCP_SERVERS": "false"}


def effective_effort(effort: str | None, model: str | None = None) -> str | None:
    """The effort a request sends: its own, else `medium`, so a new model version cannot change it unseen (#1349).
    Only Sonnet and Opus get the fallback: any other id (Haiku, Fable, custom) gets none unless one is set."""
    if effort is not None:
        return effort
    return DEFAULT_EFFORT if family_of(model) in ("sonnet", "opus") else None


#: #1390: an agent with a box can take a command of up to 10 minutes: the MCP tool call may wait that long (+ the host's grace)
_BOX_TOOL_TIMEOUT_MS = "700000"


def _box_hook(req: AgentRequest) -> Any:
    """A `PreToolUse` hook with no matcher: it sees every tool call and denies each name `lab_tools.allowed` rejects, counting it."""
    from .. import lab_tools

    async def hook(input_data: Any, tool_use_id: str | None, context: Any) -> dict[str, Any]:
        name = str(input_data.get("tool_name", ""))
        if lab_tools.allowed(name, req.output_schema, req.box):
            return {}
        req.box.log.refuse(name, tool_use_id)
        return _deny(f"{name} is not available: this agent works only in its box, with {', '.join(lab_tools.names(req.box))}")

    return hook


def _box_kwargs(req: AgentRequest) -> dict[str, Any]:
    """#1390: the arguments of `build_options`'s one `ClaudeAgentOptions` for an agent that has a box. The agent runs on the
    host, but every built-in tool is off (shell, files, web, sub-agents) and the only tools are the box's. Nothing of the repo
    is loaded: no settings, no plugins, no other MCP server."""
    from .. import lab_tools

    box = req.box
    if not getattr(box, "checked", False):
        raise ValueError("an agent gets a box only after the locked-box check passed")
    if req.closed_doors is not None:
        raise ValueError("a box agent has no closed doors: they are two ways to limit the tools, not one on top of the other")
    if req.web is not None or req.read_dirs or req.open_dirs or req.bash_only:
        raise ValueError("a box agent has no web, read_dirs, open_dirs or bash_only: its tools are the box's")
    return dict(
        system_prompt=req.system_prompt,  # plain text: Claude Code's own prompt describes the host's shell and files
        cwd=str(req.cwd),
        model=req.model,
        tools=[],  # no built-in tool definition reaches the model
        allowed_tools=lab_tools.names(box),
        disallowed_tools=list(lab_tools.BUILTIN_NAMES),
        mcp_servers={lab_tools.SERVER: lab_tools.server(box)},
        strict_mcp_config=True,  # no other MCP server, whatever the host's files say
        permission_mode="dontAsk",
        max_buffer_size=MAX_BUFFER_BYTES,
        max_turns=req.max_turns,
        max_budget_usd=req.max_budget_usd,
        setting_sources=[],
        plugins=[],
        env={
            **masked_markers(), "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "ENABLE_TOOL_SEARCH": "false",
            "MCP_TOOL_TIMEOUT": _BOX_TOOL_TIMEOUT_MS, **req.env, "MIFAL_AGENT": "1",
        },
        hooks={"PreToolUse": [HookMatcher(matcher=".*", hooks=[_box_hook(req)])]},
        output_format={"type": "json_schema", "schema": req.output_schema} if req.output_schema else None,
        resume=req.resume_session,
    )


#: #1387: closed doors turn the web tools off in the request itself, not only in the hook
_WEB_TOOLS = ("WebFetch", "WebSearch")


def build_options(req: AgentRequest) -> ClaudeAgentOptions:
    extra: dict[str, Any] = {"effort": effective_effort(req.effort, req.model)}
    if extra["effort"] is None:
        extra = {}
    # the one place `ClaudeAgentOptions` is built (the buffer size and the effort reach every session type): #1390 an agent with a
    # box gets its own arguments, every other agent the host's
    return ClaudeAgentOptions(**(_box_kwargs(req) if req.box is not None else _host_kwargs(req)), **extra)


def _host_kwargs(req: AgentRequest) -> dict[str, Any]:
    doors = req.closed_doors
    if doors is not None and Path(req.cwd).resolve() != Path(doors.copy).resolve():
        raise ValueError(f"closed doors need cwd to be the clean copy ({doors.copy}), not {req.cwd}")
    plan_path = req.step_dir / "plan.md" if req.role == "planner" else None
    web = None if doors is not None else req.web
    read_dirs = [*req.read_dirs, scratch_dir(req.step_dir), *([_web.downloads_dir(req.step_dir)] if web is not None else [])]
    denied = list(req.disallowed_tools if req.disallowed_tools is not None else DENIED_TOOLS)
    tools = list(req.tools)
    if doors is not None:  # #1387: the guard's hook alone, for every tool; no web, no plugins (no brain search)
        tools = [t for t in tools if t not in _WEB_TOOLS]
        denied = list(dict.fromkeys([*denied, *_WEB_TOOLS]))
        hook = HookMatcher(matcher=".*", hooks=[doors.make_hook()])
    else:
        hook = HookMatcher(matcher=_HOOK_MATCHER, hooks=[make_pre_tool_use_hook(req.cwd, read_dirs, plan_path, req.step_dir, web, req.web_asker, nonomatch="Bash" in req.tools, open_dirs=req.open_dirs, deny_secrets=req.deny_secrets, bash_only=req.bash_only, reads_shell="Bash" not in req.tools and set(READ_ONLY_TOOLS) <= set(req.tools), owns_pid=_owns_pid(req))], timeout=_hook_timeout(req))
    return dict(
        # Claude Code's own system prompt (tool use, editing and git conventions) + the agent's instructions
        system_prompt={"type": "preset", "preset": "claude_code", "append": req.system_prompt + _wall_note(req)},
        cwd=str(req.cwd),
        model=req.model,
        allowed_tools=tools,
        # only the role's built-in tool definitions reach the model (#924); permissions are unchanged
        tools=builtin_tools(tools),
        disallowed_tools=denied,
        permission_mode="dontAsk",
        max_buffer_size=MAX_BUFFER_BYTES,
        max_turns=req.max_turns,
        max_budget_usd=req.max_budget_usd,
        setting_sources=["project"],
        plugins=[] if doors is not None else _brain_plugins(),
        # MIFAL_AGENT: the mifal-brain hooks skip mifal's agents (the briefing is in the prompt already)
        env={**masked_markers(), **connectors_off(tools), **req.env, "MIFAL_AGENT": "1", **_wall_env(req)},
        hooks=_hooks(hook, req),
        output_format={"type": "json_schema", "schema": req.output_schema} if req.output_schema else None,
        resume=req.resume_session,
    )


def _wall_note(req: AgentRequest) -> str:
    """#1472: one paragraph for the prompt, so the agent does not try a blocked program again and again."""
    w = wall.current()
    return wall.PROMPT_NOTE if w is not None and w.mode == "on" and req.closed_doors is None else ""


def _wall_env(req: AgentRequest) -> dict[str, str]:
    """#1472: every shell command of this agent runs inside the step's wall (`CLAUDE_CODE_SHELL_PREFIX`). Set after
    `req.env`, so nothing of the request can replace it. Closed doors keep their own isolation. A repo's own
    `.claude/settings.json` that sets the prefix would replace ours: with the wall `on` the step stops, with `report` it warns."""
    w = wall.current()
    if w is None or req.closed_doors is not None:
        return {}
    clash = wall.settings_clash(Path(req.cwd))
    if clash:
        text = f"{', '.join(clash)} in the repo's .claude/settings.json would replace the wall around the agent's programs"
        if w.mode == "on":
            raise ValueError(f"error: {text}. next: remove it from that file, or set the wall to report or off")
        wall.log.warning("%s", text)
        return {}
    return w.shell_env()


def _owns_pid(req: AgentRequest) -> Callable[[int], bool]:
    """#1490: the guard's question "may this agent signal this pid?", answered from the step's mark in `req.env`. A request
    without the mark (a Lab or chat agent) owns no program: a `kill` of a number is refused."""
    run, step, root = (req.env.get(name) for name in (leftovers.RUN_VAR, leftovers.STEP_VAR, leftovers.ROOT_VAR))
    if not (run and step and root):
        return lambda pid: not leftovers._exists(pid)
    return leftovers.owns_pid_for(run, step, root)


def _hooks(pre: Any, req: AgentRequest) -> dict[str, Any]:
    """`PreToolUse` always; with a time watch (#1405) also `PostToolUse`, which tells the agent its new limit once."""
    hooks: dict[str, Any] = {"PreToolUse": [pre]}
    watch = req.time
    if watch is not None:
        async def tell_limit(_input: Any, _tool_use_id: Any, _ctx: Any) -> dict[str, Any]:
            note = watch.take_note()
            if not note:
                return {}
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": note}}

        hooks["PostToolUse"] = [HookMatcher(matcher=".*", hooks=[tell_limit])]
    return hooks


def _brain_plugins() -> list[Any]:
    """The `mifal-brain` plugin (docs/brain.md §5), loaded for every agent when it ships next to the server."""
    path = Path(__file__).resolve().parents[4] / "plugins" / "mifal-brain"
    return [{"type": "local", "path": str(path)}] if (path / ".claude-plugin" / "plugin.json").is_file() else []


# --------------------------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------------------------


#: #1329: a background command that runs tests is waited for even when the agent started it in the background itself
TEST_COMMAND_RE = re.compile(
    r"\b(pytest|vitest|playwright|npm (run )?test|npx (vitest|playwright|jest)|cargo test|go test|scripts/stability)\b"
)
#: the shell tool's answer when a foreground command passed its limit
MOVED_TO_BACKGROUND = "moved to the background"
UNFINISHED_TESTS_TEXT = f"The step {UNFINISHED_TESTS_SUMMARY}"


@dataclass
class _State:
    #: a rate-limit event with status "rejected": when the limit resets (the SDK's own reading of the header)
    reset_at: datetime | None = None
    last_text: str = ""
    #: #751: the last tool call (`Read web/shot.png`), for the message when the SDK cannot decode what came back
    last_tool: str | None = None
    model: str | None = None
    billing: Literal["api", "subscription"] | None = None
    #: #714: the init message's payload and every `commands_changed` payload, for the Context tab
    init: dict[str, Any] | None = None
    commands_changed: list[Any] = field(default_factory=list)
    #: #1329: tool calls by id (name, command), the ids of calls the shell tool moved to the background, and the
    #: background tasks still open (task id -> label) that the step waits for
    tool_calls: dict[str, tuple[str, str]] = field(default_factory=dict)
    moved: set[str] = field(default_factory=set)
    open_tasks: dict[str, tuple[str | None, str]] = field(default_factory=dict)
    #: every `ResultMessage` of the session, in order (the step's cost is their sum)
    results: list[ResultMessage] = field(default_factory=list)
    unfinished: list[str] = field(default_factory=list)
    #: #1390: the request's box, so a tool call that is not one of its tools is counted as refused
    box: Any = None
    output_schema: Any = None
    #: #1405: the step's time watch: it hears the session id at once and every trace entry
    watch: Any = None
    #: #1490: the exit code of the agent's process, read after an error result that nobody asked for
    exit_code: int | None = None

    def awaited(self) -> list[str]:
        """Labels of the open background tasks the step waits for: moved by the shell limit, or running tests. A Monitor
        and a command meant to keep running (a dev server) never hold the step."""
        out = []
        for task_id, (tool_use_id, label) in self.open_tasks.items():
            name, command = self.tool_calls.get(tool_use_id or "", ("", ""))
            if name == "Monitor":
                continue
            if (tool_use_id in self.moved) or TEST_COMMAND_RE.search(command or label):
                out.append((command or label)[:200])
        return out

    def session(self) -> dict[str, Any] | None:
        if self.init is None and not self.commands_changed:
            return None
        return {"init": _jsonable(self.init or {}), "commands_changed": _jsonable(self.commands_changed)}


def _count_refused(state: _State, block: Any) -> None:
    """#1390: the CLI can reject an unknown tool without calling the hook: every call of an agent with a box that is not one of
    the box's tools is counted here too (once per call id)."""
    from .. import lab_tools

    if not lab_tools.allowed(block.name, state.output_schema, state.box):
        state.box.log.refuse(block.name, block.id)


def billing_from_key_source(src: Any) -> Literal["api", "subscription"] | None:
    """Map the init message's `apiKeySource` to a billing mode.

    "none" means no API key is in use (claude.ai login, so a subscription). Note it is also what Bedrock/Vertex
    report; we cannot tell those apart and treat them as a subscription. Any other value names the key source
    (ANTHROPIC_API_KEY, apiKeyHelper, ...), so the run is billed to API credits.
    """
    if not isinstance(src, str) or not src.strip():
        return None
    return "subscription" if src.strip().lower() == "none" else "api"


#: #739: Claude Code puts its own 1-hour breakpoints on the system prompt and the tools, and the API rejects a 5-minute
#: breakpoint (the default `ephemeral`) after a 1-hour one. Ours must be 1 hour too (scripts/probe_cache_blocks.py).
CACHE_BREAKPOINT = {"type": "ephemeral", "ttl": "1h"}


#: the media type the API needs for a picture: the pictures of `docs/design` are WebP, the shots of a run PNG (#1303)
IMAGE_TYPES = {".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}


def image_media_type(path: Path) -> str:
    return IMAGE_TYPES.get(path.suffix.lower(), "image/png")


#: #1490: exit codes of a process that a signal ended, as a shell reports them (128 + n) or as `asyncio` does (-n)
_SIGNAL_EXITS = {129: 1, 130: 2, 137: 9, 143: 15, -2: 2, -9: 9, -15: 15}
_EXIT_CODE_RE = re.compile(r"exit code:? (-?\d+)")


def signal_of_exit_code(code: int | None) -> int | None:
    """The signal (1, 2, 9, 15) that an exit code stands for, else None. `-1` is the SDK's "unknown", not SIGHUP."""
    return _SIGNAL_EXITS.get(code) if code is not None else None


def killed_by(exc: BaseException) -> int | None:
    """The signal behind an SDK failure: the `exit_code` of a `ProcessError`, or the one in the text of a `CLIConnectionError`
    ("Cannot write to terminated process (exit code: 143)"), looking at the cause chain too."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        code = getattr(cur, "exit_code", None)
        if not isinstance(code, int):
            m = _EXIT_CODE_RE.search(str(cur))
            code = int(m.group(1)) if m else None
        if signal_of_exit_code(code) is not None:
            return signal_of_exit_code(code)
        cur = cur.__cause__ or cur.__context__
    return None


async def _exit_code_of(client: ClaudeSDKClient, wait_s: float = 2.0) -> int | None:
    """The exit code of the agent's CLI, when it ends within `wait_s` (the SDK keeps the process in a private field)."""
    process = getattr(getattr(client, "_transport", None), "_process", None)
    if process is None:
        return None
    try:
        return await asyncio.wait_for(asyncio.shield(process.wait()), timeout=wait_s)
    except (asyncio.TimeoutError, Exception):  # noqa: BLE001 - nothing to read: the result stands as it is
        return getattr(process, "returncode", None)


def move_instructions(options: ClaudeAgentOptions, step_dir: Path) -> Path | None:
    """#1490: take the agent's instructions off the command line. The SDK passes `system_prompt` as an argument of the CLI,
    where `pgrep -f` and `pkill -f` read it: a search for the words of a brief ("playwright test") then matches every agent
    whose brief holds them. The text goes to a private file in the step's folder and the CLI reads it (`--append-system-prompt-file`
    for the preset, `--system-prompt-file` for a box agent). Returns the file, which the caller removes; None for no text."""
    sp = options.system_prompt
    if isinstance(sp, dict) and sp.get("type") == "preset":
        text = sp.get("append") or ""
    elif isinstance(sp, str):
        text = sp
    else:
        return None
    if not text:
        if isinstance(sp, dict):
            options.system_prompt = {k: v for k, v in sp.items() if k != "append"}  # type: ignore[assignment]
        return None
    step_dir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="instructions-", suffix=".md", dir=step_dir)  # mode 0600
    path = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if isinstance(sp, dict):
        options.system_prompt = {k: v for k, v in sp.items() if k != "append"}  # type: ignore[assignment]
        options.extra_args = {**options.extra_args, "append-system-prompt-file": str(path)}
    else:
        options.system_prompt = {"type": "file", "path": str(path)}
    return path


def _prompt_input(req: AgentRequest) -> Any:
    """The prompt as text, or (#612) a streaming user message with the images attached as base64 blocks. An image that
    cannot be read is left out (its path is in the prompt text); with none left the prompt is plain text."""
    blocks: list[dict[str, Any]] = []
    shared = req.prompt[: req.prompt_shared] if 0 < req.prompt_shared < len(req.prompt) else ""
    for path in req.images:
        try:
            data = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError:
            continue
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": image_media_type(path), "data": data}})
    if not blocks and not shared:
        return req.prompt
    # #739: the part the reviewers of a round share is its own block with a cache breakpoint; the role part follows
    text: list[dict[str, Any]] = (
        [{"type": "text", "text": shared, "cache_control": CACHE_BREAKPOINT}, {"type": "text", "text": req.prompt[len(shared):]}]
        if shared else [{"type": "text", "text": req.prompt}]
    )

    async def stream() -> Any:
        yield {
            "type": "user", "parent_tool_use_id": None, "session_id": "default",
            "message": {"role": "user", "content": [*text, *blocks]},
        }

    return stream()


class SdkAgentRunner:
    """Runs one agent step through `ClaudeSDKClient`; never raises except `CancelledError`."""

    #: `AgentRequest.images` reach the model as image blocks (design_review.py checks the trace of a runner without this)
    supports_images = True

    async def run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        result = await self._run(req, on_trace)
        if req.closed_doors is not None:  # #1387: every result says how many calls the closed doors refused
            result.refused_calls = req.closed_doors.refused
        elif req.box is not None:  # #1390: and how many tool calls a box agent made that were not the box's
            result.refused_calls = len(req.box.log.refused)
        return result

    async def _run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        options = build_options(req)
        try:
            path = move_instructions(options, req.step_dir)
        except OSError as e:
            return AgentResult(status="error", error=f"Could not write the agent's instructions: {e}", model=req.model)
        try:
            return await self._session(req, on_trace, options)
        finally:
            if path is not None:
                path.unlink(missing_ok=True)

    async def _session(self, req: AgentRequest, on_trace: TraceSink, options: ClaudeAgentOptions) -> AgentResult:
        started = time.monotonic()
        mapper = TraceMapper()
        on_trace(mapper.prompt_entry(req.system_prompt, req.prompt, req.model, req.tools))
        client = ClaudeSDKClient(options)
        state = _State(box=req.box, output_schema=req.output_schema, watch=req.time)
        if req.time is not None:  # #1405: the watch hears what the agent does (the check reads it)
            inner = on_trace

            def on_trace(entry: TraceEntry) -> None:
                req.time.observe(entry)
                inner(entry)
        driver = asyncio.create_task(self._drive(client, req, mapper, on_trace, state))
        try:
            if req.time is not None:
                ended = await step_time.run_timed(driver, req.time)
                if ended.reason is not None:
                    return await self._on_timeout(client, driver, req, state, on_trace, started)
                return self._finish(driver.result(), state, req, on_trace, started)
            done, _ = await asyncio.wait({driver}, timeout=req.timeout_s)
            if not done:
                return await self._on_timeout(client, driver, req, state, on_trace, started)
            return self._finish(driver.result(), state, req, on_trace, started)
        except asyncio.CancelledError:
            await self._interrupt(client)
            driver.cancel()
            with contextlib.suppress(BaseException):
                await asyncio.shield(driver)
            raise
        except Exception as e:  # SDK or CLI failure
            return self._fail(exception_message(e, state.last_tool), on_trace, started, state, killed_by(e))

    async def _drive(
        self, client: ClaudeSDKClient, req: AgentRequest, mapper: TraceMapper, on_trace: TraceSink, state: _State
    ) -> ResultMessage | None:
        """Connect, query and stream in one task (the SDK's task groups must open and close in the same task)."""
        try:
            await client.connect()
            await client.query(_prompt_input(req))
            async for msg in client.receive_response():
                if self._see(msg, mapper, on_trace, state):
                    break
            # #1329: the result came while a command the agent started (moved by the shell limit, or running tests)
            # still runs: the session goes on, so the agent gets its outcome. The step's own time limit bounds this.
            if state.results and state.awaited():
                async for msg in client.receive_messages():
                    if self._see(msg, mapper, on_trace, state) and (msg.is_error or not state.awaited()):
                        break  # an error result (usage limit, max turns, abort) ends the step whatever still runs
            if state.results and state.results[-1].subtype == "error_during_execution":
                state.exit_code = await _exit_code_of(client)  # #1490: a signal ended the CLI, and nobody asked for it
            return state.results[-1] if state.results else None
        finally:
            with contextlib.suppress(BaseException):
                await asyncio.shield(client.disconnect())

    @staticmethod
    def _see(msg: Any, mapper: TraceMapper, on_trace: TraceSink, state: _State) -> bool:
        """Take one message of the session into `state` and the trace; True for a `ResultMessage`."""
        if isinstance(msg, SystemMessage) and msg.subtype == "commands_changed":
            state.commands_changed.append(msg.data)
        if isinstance(msg, SystemMessage) and msg.subtype == "init":
            state.init = dict(msg.data or {})
            if state.watch is not None:  # #1405: the session is saved at once: a pause continues it
                state.watch.set_session((msg.data or {}).get("session_id"))
            state.billing = billing_from_key_source((msg.data or {}).get("apiKeySource")) or state.billing
        if isinstance(msg, TaskStartedMessage):
            state.open_tasks[msg.task_id] = (msg.tool_use_id, msg.description or "")
        elif isinstance(msg, TaskNotificationMessage):
            state.open_tasks.pop(msg.task_id, None)
        elif isinstance(msg, TaskUpdatedMessage) and (msg.status or msg.patch.get("status")) in TERMINAL_TASK_STATUSES:
            state.open_tasks.pop(msg.task_id, None)
        if isinstance(msg, RateLimitEvent) and msg.rate_limit_info.status == "rejected":
            at = msg.rate_limit_info.resets_at
            state.reset_at = datetime.fromtimestamp(at, timezone.utc) if at else state.reset_at
        if isinstance(msg, UserMessage) and isinstance(msg.content, list):
            for b in msg.content:
                if isinstance(b, ToolResultBlock) and MOVED_TO_BACKGROUND in str(b.content):
                    state.moved.add(b.tool_use_id)
        if isinstance(msg, AssistantMessage):
            if msg.model and msg.model != SYNTHETIC_MODEL:  # #1308: Claude Code's own message, not a model
                state.model = msg.model
            texts = [b.text for b in msg.content if isinstance(b, TextBlock)]
            if texts:
                state.last_text = "\n".join(texts)
            for b in msg.content:
                if isinstance(b, ToolUseBlock):
                    if state.box is not None:
                        _count_refused(state, b)
                    state.last_tool = last_tool_label(b.name, b.input)
                    command = b.input.get("command") if isinstance(b.input, dict) else None
                    state.tool_calls[b.id] = (b.name, command if isinstance(command, str) else "")
        for entry in mapper.map(msg):
            on_trace(entry)
        if isinstance(msg, ResultMessage):
            state.results.append(msg)
            return True
        return False

    async def _on_timeout(
        self, client: ClaudeSDKClient, driver: asyncio.Task[ResultMessage | None], req: AgentRequest,
        state: _State, on_trace: TraceSink, started: float,
    ) -> AgentResult:
        await self._interrupt(client)
        done, _ = await asyncio.wait({driver}, timeout=_INTERRUPT_WAIT_S)  # the aborted turn reports its cost
        rm: ResultMessage | None = None
        if done:
            with contextlib.suppress(Exception):
                rm = driver.result()
        else:
            driver.cancel()
            with contextlib.suppress(BaseException):
                await driver
        limit_s = req.time.limit_s if req.time is not None else req.timeout_s
        msg = f"Agent step timed out after {limit_s}s"
        if state.awaited():
            msg += f"; {UNFINISHED_TESTS_SUMMARY}"
        on_trace(TraceEntry(seq=0, ts="", kind="limit", text=msg, data={"limit": "agent_timeout"}))
        results = list(state.results)
        if rm is not None and (not results or rm is not results[-1]):
            results.append(rm)
        base = result_from_messages(results, state.last_text, state.model) if results else AgentResult(
            status="ok", text=state.last_text, model=state.model,
        )
        self._note_unfinished(base, state, on_trace)
        base.status, base.limit, base.error, base.structured = "limit", "agent_timeout", msg, None
        base.billing = state.billing
        base.session = state.session()
        if req.time is not None:  # #1405: the session to continue, also when the stopped turn reported none
            base.session_id = base.session_id or req.time.session_id
        base.duration_ms = base.duration_ms or int((time.monotonic() - started) * 1000)
        return base

    def _finish(
        self, rm: ResultMessage | None, state: _State, req: AgentRequest, on_trace: TraceSink, started: float
    ) -> AgentResult:
        if rm is None:
            return self._fail("The Claude process ended without a result.", on_trace, started, state)
        result = result_from_messages(state.results or [rm], state.last_text, state.model)
        self._note_unfinished(result, state, on_trace)
        if result.status == "usage_limited":
            result.limit_until = state.reset_at or usage_limit.parse_reset(result.error, datetime.now(timezone.utc))
            on_trace(TraceEntry(seq=0, ts="", kind="error", text=result.error))
        elif result.status == "limit":
            what = "turn limit" if result.limit == "agent_turns" else "cost budget"
            on_trace(TraceEntry(seq=0, ts="", kind="limit", text=f"Agent hit its {what}", data={"limit": result.limit}))
            result.error = f"Agent hit its {what}"
        elif result.status == "error":
            on_trace(TraceEntry(seq=0, ts="", kind="error", text=result.error))
            result.killed_by = signal_of_exit_code(state.exit_code)
        result.duration_ms = result.duration_ms or int((time.monotonic() - started) * 1000)
        result.billing = state.billing
        result.session = state.session()
        return result

    @staticmethod
    def _note_unfinished(result: AgentResult, state: _State, on_trace: TraceSink) -> None:
        """#1329: the step ends while a command it waited for still runs: say so (trace note + the result)."""
        labels = state.awaited()
        if not labels:
            return
        result.unfinished_tests = labels
        on_trace(TraceEntry(
            seq=0, ts="", kind="system", text=UNFINISHED_TESTS_TEXT, data={"unfinished_tests": labels},
        ))

    def _fail(
        self, message: str, on_trace: TraceSink, started: float, state: _State, signalled: int | None = None,
    ) -> AgentResult:
        on_trace(TraceEntry(seq=0, ts="", kind="error", text=message))
        if usage_limit.is_usage_limit(message):  # the SDK or CLI raised the limit instead of returning a result
            return AgentResult(
                status="usage_limited", error=message, text=state.last_text, model=state.model,
                duration_ms=int((time.monotonic() - started) * 1000), billing=state.billing, session=state.session(),
                limit_until=state.reset_at or usage_limit.parse_reset(message, datetime.now(timezone.utc)),
            )
        return AgentResult(
            status="error", error=message, text=state.last_text, model=state.model,
            duration_ms=int((time.monotonic() - started) * 1000), billing=state.billing, session=state.session(),
            session_id=(state.init or {}).get("session_id"), killed_by=signalled,
        )

    @staticmethod
    async def _interrupt(client: ClaudeSDKClient) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.shield(client.interrupt()), timeout=_INTERRUPT_WAIT_S)


