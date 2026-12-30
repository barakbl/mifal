"""The Bash guard's analysis of a shell command (#717): resolve paths, read commands, skip data.

`agent_sdk.bash_denial` used to match the command *text* (`..`, `gh `, `git ... push`), which refused harmless commands
(`cd ../web`, a heredoc that mentions `git push`, `git stash push`). This module tokenises the command instead:

* quoted heredoc bodies (`<<'EOF'`) are data and are dropped before anything is scanned;
* `gh` and `git push` are refused only as the command word of a segment, also inside `bash -c "..."`;
* a `..` path is resolved against the shell's working directory (tracked across calls by the hook) and refused only when
  it leaves the worktree or reaches `.mifal/prod` / `.mifal/sandbox` (symlinks followed); one that cannot be resolved
  (variables, globs, an unknown working directory) is refused.

Pure functions; the tokeniser helpers live in `agent_sdk` and are imported lazily (it imports this module)."""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Callable
from pathlib import Path

from . import stop_guard

#: appended to a refusal so one refusal is enough for the agent to recover
PATH_HINT = (
    " A relative path that climbs out of the worktree, or one that cannot be resolved, is refused: "
    "use an absolute path under your worktree, or the Edit/Write tool."
)
LEAVES_WORKTREE = "This path leaves your worktree."
UNRESOLVABLE = "This path cannot be resolved."
PUSH_DENIAL = "git push is not allowed; the runtime pushes the branch."
GH_DENIAL = "The gh CLI is not allowed; the runtime talks to GitHub."

_HEREDOC_RE = re.compile(r"<<(-?)\s*(['\"])([A-Za-z_][\w.-]*)\2")
_PIECE_SPLIT_RE = re.compile(r"[\s'\"=:,()<>|;&]+")
_UNRESOLVABLE_RE = re.compile(r"[$`*?\[\]{}~]")
#: shell keywords that open a command (`then gh pr list`): skipped to find the command word
_CONTROL_WORDS = frozenset(
    {"if", "then", "do", "else", "elif", "while", "until", "!", "{", "}", "time", "exec", "builtin", "coproc"}
)
#: commands that run another command given as an argument: `gh` / `git push` anywhere after them is refused
_RUNNERS = frozenset(
    {"timeout", "nice", "nohup", "env", "sudo", "doas", "command", "xargs", "find", "exec", "builtin", "watch", "ionice",
     "stdbuf", "setsid", "time", "chroot", "ssh"}
)
_CURL_PUNCT = frozenset(";&|()")
_GIT_VALUE_OPTIONS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env"}
)
_MAX_DEPTH = 3
#: passed as `shell_cwd` when the shell's directory is unknown (after a `cd` the guard could not follow)
UNKNOWN_CWD = Path("/unknown-shell-cwd")


def _agent_sdk():
    from . import agent_sdk  # lazy: agent_sdk imports this module

    return agent_sdk


def _runs_shell(text: str) -> bool:
    """True when any command of `text` runs a shell (`bash`, `sh -s`, `eval`, `xargs`, `ssh`): a heredoc fed to it is code."""
    sdk = _agent_sdk()
    try:
        segments, _ = sdk._curl_split(text, commenters="")
    except ValueError:
        return True
    for words, _ in segments:
        found = sdk._command_word(_without_control(words))
        if found is not None and (found[1] in sdk._SHELL_WRAPPERS or found[1] in ("ssh", "xargs")):
            return True
    return False


def _scan_line(line: str, quote: str | None) -> tuple[list[re.Match[str]], str | None]:
    """The `<<'TAG'` markers of `line` that sit outside quotes and comments, and the quote still open at its end."""
    markers: list[re.Match[str]] = []
    i = 0
    while i < len(line):
        c = line[i]
        if quote == "'":
            if c == "'":
                quote = None
        elif c == "\\":
            i += 1
        elif quote == '"':
            if c == '"':
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1] in " \t;&|()"):
            break
        elif c == "<" and line[i - 1:i] != "<":
            m = _HEREDOC_RE.match(line, i)
            if m:
                markers.append(m)
                i = m.end()
                continue
        i += 1
    return markers, quote


def strip_quoted_heredocs(command: str) -> str:
    """`command` with the bodies of quoted heredocs (`<<'EOF'`, `<<-"EOF"`) removed, and their `<<'EOF'` markers: the body
    is data for `cat`, `tee`, `python3 -`, never expanded. The command line itself (the destination of the write) stays.
    An unquoted heredoc expands, so it stays whole; so does one with no terminator line, one whose marker sits inside a
    quoted string or a comment (it is no heredoc), and one fed to a shell (`bash <<'EOF'`, `cat <<'EOF' | sh`): code."""
    lines = command.split("\n")
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        matches, quote_after = _scan_line(line, quote)
        if not matches or quote_after is not None or _runs_shell(line[: matches[0].start()]) or _runs_shell(
            _HEREDOC_RE.sub("", line[matches[0].start():])
        ):
            out.append(line)
            quote = quote_after
            i += 1
            continue
        j = i + 1
        for m in matches:
            tag = m.group(3)
            while j < len(lines) and (lines[j].lstrip("\t") if m.group(1) else lines[j]) != tag:
                j += 1
            if j >= len(lines):
                break
            j += 1
        else:
            out.append(_HEREDOC_RE.sub("", line))
            i = j
            continue
        out.append(line)  # unterminated: keep the text and scan it
        i += 1
    return "\n".join(out)


def _without_control(words: list[str]) -> list[str]:
    """`words` without the leading shell keywords (`then`, `do`, `{`, `!` ...)."""
    k = 0
    while k < len(words) and words[k] in _CONTROL_WORDS:
        k += 1
    return words[k:]


def _segment_flow(text: str, count: int) -> list[bool] | None:
    """Per segment of `_curl_split(text)`: True when a `cd` there may not change the shell's own directory (a subshell, a
    pipe, a background job, or only run when the previous command failed). None when the segments cannot be aligned."""
    try:
        lexer = shlex.shlex(text.replace("\n", " ; ").replace("`", " ( "), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        return None
    prev: list[str] = [""]
    nxt: list[str] = [""]
    depth: list[int] = [0]
    level = 0
    filled = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if tok and set(tok) <= _CURL_PUNCT:
            level += tok.count("(")
            level = max(0, level - tok.count(")"))
            if filled:
                nxt[-1] = tok
                prev.append(tok)
                nxt.append("")
                depth.append(level)
                filled = False
            else:
                prev[-1] = tok
                depth[-1] = level
        elif ">" in tok and set(tok) <= set("<>&"):
            filled = True
            i += 1 if i < len(tokens) else 0
        else:
            filled = True
    if len(prev) != count:
        return None
    return [depth[k] > 0 or prev[k] in ("|", "||", "&", "(") or nxt[k] in ("|", "||", "&") for k in range(count)]


def _git_subcommand(args: list[str]) -> str | None:
    i = 0
    while i < len(args):
        a = args[i]
        if a in _GIT_VALUE_OPTIONS:
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            return a
    return None


def _pieces(word: str) -> list[str]:
    """The path-like parts of a word (`--dir=../x`, `"a ../b"`), split on quotes, `=`, `:`, spaces and the like."""
    if len(word) > 4096 or "\0" in word:
        return []
    return [p for p in _PIECE_SPLIT_RE.split(word) if p]


def _has_dotdot(piece: str) -> bool:
    return ".." in piece.split("/")


def _resolve(base: Path, piece: str) -> Path | None:
    try:
        return Path(os.path.realpath(os.path.join(base, os.path.expanduser(piece) if piece.startswith("~") else piece)))
    except (OSError, ValueError):
        return None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def command_denial(
    command: str, cwd: Path | None, shell_cwd: Path | None, private: str, _depth: int = 0,
    owns_pid: Callable[[int], bool] | None = None, _bg: frozenset[str] = frozenset(),
) -> tuple[str | None, Path | None]:
    """(reason to refuse `command` or None, where the shell is afterwards or None when that is unknown).

    `cwd` is the worktree (None: no path resolution, the caller keeps its text patterns), `shell_cwd` the tracked working
    directory of the shell before the command (None: unknown, so no relative `..` can be trusted), `private` the refusal
    for a path into `.mifal/prod` or `.mifal/sandbox`. Command words (`gh`, `git push`) and paths are looked at after
    tokenising; the text patterns for `.mifal/p...`, globs and `$PWD/..` stay with the caller.

    `owns_pid` (#1490) says whether a pid belongs to the agent's own step; without it a `kill` of a plain number is not checked,
    but a program that stops others (`pkill`, `killall`, `kill $(pgrep ...)`) is refused all the same (`stop_guard`)."""
    sdk = _agent_sdk()
    text = stop_guard.own_jobs(strip_quoted_heredocs(command) if _depth == 0 else command)
    try:
        segments, _ = sdk._curl_split(text, commenters="")
    except ValueError:  # an unterminated quote: read it as text, as before
        if sdk._GIT_PUSH_RE.search(text):
            return PUSH_DENIAL, None
        if sdk._GH_RE.search(text):
            return GH_DENIAL, None
        return stop_guard.text_denial(text), None
    root = cwd.resolve() if cwd is not None else None
    sim: Path | None = shell_cwd if root is not None else None
    flow = _segment_flow(text, len(segments))
    bg = set(_bg) | stop_guard.background_vars(segments)  # `_bg`: names the outer command set from `$!` (`trap 'kill $PID'`)
    uncertain = False  # a cd ran that may not have changed the shell's own directory
    changed = False  # a cd, pushd or popd ran: the shell's directory after the command is the simulated one
    seen: list[Path | None] = [sim]  # every directory the command may run in (for subshells and `||`)

    for n, (all_words, redirects) in enumerate(segments):
        words = _without_control(all_words)
        found = sdk._command_word(words)
        tool, idx = (found[1], found[0]) if found is not None else (None, 0)
        args = words[idx + 1:] if found is not None else []

        if tool == "gh":
            return GH_DENIAL, None
        if tool == "git" and _git_subcommand(args) == "push":
            return PUSH_DENIAL, None
        if tool in _RUNNERS or (words and words[0].rsplit("/", 1)[-1] in _RUNNERS):
            # `timeout 5 gh ...`, `find . -exec gh {} \\;`: the command is an argument, so look at every word
            for k, w in enumerate(words):
                base = w.rsplit("/", 1)[-1]
                if base == "gh":
                    return GH_DENIAL, None
                if base == "git" and _git_subcommand(words[k + 1:]) == "push":
                    return PUSH_DENIAL, None
        stopping = stop_guard.segment_denial(words, tool, args, bg, owns_pid, segments[n - 1][0] if n else [])
        if stopping:
            return stopping, None
        inner: list[str] = []  # texts that run as code: `sh -c '...'`, `eval '...'`, `trap '...' EXIT`
        quoted: list[str] = []  # `$(...)` and backticks in a word: only the rule for stopping programs is applied to them
        if tool in sdk._SHELL_WRAPPERS or tool == "trap":
            inner += [arg for arg in args if not arg.startswith("-")]
        if tool in _RUNNERS or (words and words[0].rsplit("/", 1)[-1] in _RUNNERS):
            # `timeout 5 bash -c '...'`, `setsid sh -c '...'`, `find . -exec sh -c '...' \;`: a shell or an interpreter further on
            for k, w in enumerate(words):
                base = w.rsplit("/", 1)[-1]
                if base in sdk._SHELL_WRAPPERS and base != ".":  # a `.` after a runner is a path (`find . -name x`), not `source`
                    inner += [arg for arg in words[k + 1:] if not arg.startswith("-")]
                    break
                if stop_guard.INTERPRETER_RE.match(base) and stop_guard.code_denial(words[k + 1:]):
                    return f"{stop_guard.STOP_DENIAL} The code names a program that stops others.{stop_guard.stop_hint()}", None
        if n == 0:  # `echo "$(pkill x)"`, "`killall node`": inside quotes it is one word for the tokeniser
            quoted += stop_guard.substitutions(text)
        for arg in [*inner, *quoted] if _depth < _MAX_DEPTH else []:
            reason, _ = command_denial(arg, cwd, sim, private, _depth + 1, owns_pid, frozenset(bg))
            if reason and (arg in inner or reason.startswith(stop_guard.STOP_DENIAL)):
                return reason, None

        if root is None:
            continue

        # paths: every `..` must resolve inside the worktree, every path must stay out of prod and sandbox
        bases = [b for b in seen if b is not None] if uncertain else ([sim] if sim is not None else [])
        for raw in [*all_words, *redirects]:
            for piece in _pieces(raw):
                dotdot = _has_dotdot(piece)
                if _UNRESOLVABLE_RE.search(piece):
                    if dotdot:
                        return UNRESOLVABLE + PATH_HINT, None
                    continue
                if dotdot and not bases:
                    return UNRESOLVABLE + PATH_HINT, None
                for base in bases or [root]:
                    resolved = _resolve(base, piece)
                    if resolved is None:
                        continue
                    if sdk._is_prod_path(resolved):
                        return private + PATH_HINT, None
                    if dotdot and _inside(base, root) and not _inside(resolved, root):
                        return LEAVES_WORKTREE + PATH_HINT, None

        if tool in ("cd", "pushd", "popd"):
            target = next((a for a in args if not a.startswith("-") or a == "-"), None)
            changed = True
            new: Path | None = None
            if tool == "cd" and target is not None and target != "-" and not _UNRESOLVABLE_RE.search(target):
                base = sim if sim is not None else (root if os.path.isabs(target) else None)
                if base is not None:
                    new = _resolve(base, target)
                    if new is not None and not new.is_dir():
                        new = None  # a cd that fails leaves the shell where it was: unknown for us
            sim = new
            seen.append(sim)
            if flow is None or flow[n]:
                uncertain = True

    if not changed:
        return None, shell_cwd
    if uncertain or sim is None or root is None or not _inside(sim, root):
        return None, None  # a cd the guard cannot follow, or one that leaves the worktree: the next call starts unsure
    return None, sim
