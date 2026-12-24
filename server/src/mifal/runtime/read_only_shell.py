"""Is this shell command read-only? For the roles that only read (planner, reviewer, researcher).

Those roles may run `git diff`, `ls` and the commands Claude Code itself knows to be harmless, but Claude Code refuses
many joined commands: `cd server && git diff` was refused 152 of 182 times in a week, and every refusal costs a turn.
`is_read_only` answers True only for a command it can read completely: known programs, known options, paths inside the
worktree, joined with `&&`, `||`, `;` and `|`. Anything else (a variable, a substitution, a redirect to a file, an option
it does not know) is not refused here, it is left to Claude Code's own rules as before. The refusals of `bash_guard` come
first and are not touched."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

#: harmless redirects, at the start of a word
_REDIRECT = re.compile(r"(?:[12]?>\s*/dev/null|&>\s*/dev/null|2>&1)(?=$|[\s;|&])")
_NUMBERS = r"[\d,+-]*"
_SED_PRINT = re.compile(r"(?:\d+|\$)(?:,(?:\+?\d+|\$))?p(?:\s*;\s*(?:\d+|\$)(?:,(?:\+?\d+|\$))?p)*")

#: program -> (single-letter options, long options). An option that is not here makes the command unknown: also the ones
#: that follow links on their way down (`grep -R`, `find -L`), which could leave the worktree
_GREP_LONG = frozenset((
    "--include --exclude --exclude-dir --include-dir --color --colour --line-number --recursive --files-with-matches "
    "--files-without-match --ignore-case --word-regexp --fixed-strings --extended-regexp --perl-regexp --count "
    "--only-matching --no-messages --with-filename --no-filename --max-count --context --after-context --before-context "
    "--invert-match --text --regexp"
).split())
_RG_LONG = _GREP_LONG | frozenset((
    "--type --type-not --glob --iglob --hidden --no-ignore --files --heading --no-heading --smart-case --multiline --sort "
    "--max-depth --max-columns --no-line-number --stats"
).split())
_OPTIONS: dict[str, tuple[str, frozenset[str]]] = {
    "grep": ("abcehHiIlLnoqrsvwxEFGPABCm", _GREP_LONG),
    "egrep": ("abcehHiIlLnoqrsvwxABCm", _GREP_LONG),
    "fgrep": ("abcehHiIlLnoqrsvwxABCm", _GREP_LONG),
    "rg": ("acehHiIlnNoqsSvwxFPUuABCmtTgd", _RG_LONG),
    "ls": ("aAbBcCdeFfgGhHiklLmnopqrRsStTuUwWxX1", frozenset({"--color", "--all", "--recursive"})),
    "cat": ("nbsvetAET", frozenset()),
    "head": ("ncqv", frozenset({"--lines", "--bytes"})),
    "tail": ("ncqv", frozenset({"--lines", "--bytes"})),
    "wc": ("lwcmL", frozenset({"--lines", "--words", "--bytes", "--chars"})),
    "nl": ("ba", frozenset()),
    "sort": ("nrukthVfbgds", frozenset({"--reverse", "--unique", "--numeric-sort"})),
    "uniq": ("cdui", frozenset({"--count"})),
    "cut": ("dfcbs", frozenset({"--delimiter", "--fields"})),
    "tr": ("dsc", frozenset()),
    "column": ("ts", frozenset()),
    "du": ("shadkmc", frozenset({"--max-depth"})),
    "diff": ("uqNbwBiyU", frozenset({"--unified", "--brief"})),
    "shasum": ("a", frozenset()),
}
#: these read no file: whatever they print was in the command
_TALK = frozenset({"echo", "printf", "pwd", "true", "basename", "dirname"})
_FIND = frozenset((
    "-name -iname -path -ipath -type -maxdepth -mindepth -not -o -a -or -and -print -print0 -size -newer -mtime -mmin "
    "-empty -prune -regex -iregex -E"
).split())
_GIT = frozenset((
    "log diff show status blame grep ls-files ls-tree rev-parse rev-list merge-base cat-file shortlog describe diff-tree "
    "show-ref for-each-ref name-rev"
).split())
#: git options that write a file, run a program or leave the repository; git accepts any unique abbreviation of them
_GIT_NEVER = (
    "--output", "--ext-diff", "--textconv", "--filters", "--no-index", "--open-files-in-pager", "--contents", "--exec-path",
)


@dataclass(frozen=True)
class _Word:
    text: str
    glob: bool = False  # holds an unquoted `*`, `?` or `[`


def _read(command: str) -> tuple[list[list[_Word]], list[str]] | None:
    """The simple commands and what joins them (one more than the joints), or None when anything in it is not plain."""
    segments: list[list[_Word]] = [[]]
    joints: list[str] = []
    text: list[str] = []
    started = glob = False
    i, n = 0, len(command)

    def close() -> None:
        nonlocal started, glob
        if started:
            segments[-1].append(_Word("".join(text), glob))
        text.clear()
        started = glob = False

    while i < n:
        c = command[i]
        if c == "'":
            end = command.find("'", i + 1)
            if end < 0:
                return None
            text.append(command[i + 1:end])
            started, i = True, end + 1
        elif c == '"':
            i += 1
            while i < n and command[i] != '"':
                if command[i] in "$`":
                    return None
                if command[i] == "\\" and i + 1 < n and command[i + 1] in '"\\$`':
                    i += 1
                text.append(command[i])
                i += 1
            if i >= n:
                return None
            started, i = True, i + 1
        elif c == "\\":
            if i + 1 >= n:
                return None
            if command[i + 1] != "\n":
                text.append(command[i + 1])
                started = True
            i += 2
        elif not started and (m := _REDIRECT.match(command, i)):
            i = m.end()
        elif c in " \t":
            close()
            i += 1
        elif c in ";\n|&":
            joint = command[i:i + 2] if command[i:i + 2] in ("&&", "||") else c
            if joint == "&":
                return None
            close()
            i += len(joint)
            if not segments[-1]:
                if joint != "\n":  # `;;`, `| |`, a leading `&&`
                    return None
                continue
            joints.append(";" if joint == "\n" else joint)
            segments.append([])
        elif c in "$`(){}<>!" or ord(c) < 32 or (not started and c in "~=#"):
            return None
        else:
            glob = glob or c in "*?["
            text.append(c)
            started = True
            i += 1
    close()
    if not segments[-1]:
        if not joints or joints[-1] != ";":  # nothing at all, or a command that ends in `&&` or `|`
            return None
        segments.pop()
        joints.pop()
    return segments, joints


def _inside(text: str, glob: bool, dirs: set[Path], root: Path) -> bool:
    """The path stays in the worktree from every directory the shell may be in, and names nothing private."""
    from .agent_sdk import is_secret_name  # lazy: agent_sdk imports this module

    if glob:
        head = re.split(r"[*?\[]", text, maxsplit=1)[0]
        if ".." in Path(text[len(head):]).parts:
            return False
        # bash before 5.2 lets `.*` stand for `..`: a dotted glob part that can match it climbs out
        if any(p.startswith(".") and re.search(r"[*?\[]", p) and fnmatch.fnmatchcase("..", p) for p in text.split("/")):
            return False
        text = head.rpartition("/")[0] or ("/" if head.startswith("/") else ".")
    for d in dirs:
        resolved = (d / text).resolve()
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            return False
        if ".mifal" in rel.parts or is_secret_name(resolved.name):
            return False
    return True


def _args_inside(words: list[_Word], dirs: set[Path], root: Path) -> bool:
    for w in words:
        text = w.text
        if text.startswith("-") and text != "-":
            text = text.partition("=")[2] if "=" in text else text[2:]
            if "/" not in text and ".." not in text:
                continue
        if text and not _inside(text, w.glob, dirs, root):
            return False
    return True


def _known_options(tool: str, words: list[_Word]) -> bool:
    letters, longs = _OPTIONS[tool]
    for w in words:
        t = w.text
        if t == "--":
            return True
        if t.startswith("--"):
            if t.partition("=")[0] not in longs:
                return False
        elif t.startswith("-") and len(t) > 1:
            if tool == "cut" and re.fullmatch(r"-d.", t):
                continue
            if tool == "sort" and re.fullmatch(r"-(?:t.|k[\d.,nrbhVfg]+)", t):
                continue
            if not re.fullmatch(f"-[{letters}]*{_NUMBERS}", t):
                return False
    return True


def _reads(tool: str, words: list[_Word], dirs: set[Path], root: Path) -> bool:
    if tool in _TALK:  # the shell expands a glob here, so what it lists must be inside too
        return all(_inside(w.text, True, dirs, root) for w in words if w.glob)
    texts = [w.text for w in words]
    ended = "--" in texts  # everything after it is a name, also when it looks like an option
    if ended and any(t.startswith("-") for t in texts[texts.index("--") + 1:]):
        return False
    if tool == "git":
        if words and words[0].text == "--no-pager":
            words = words[1:]
        if not words or words[0].text not in _GIT:
            return False
        for w in words[1:]:
            name = w.text.partition("=")[0]
            if name == "--":
                break
            if name.startswith("-O") or (name.startswith("--") and any(
                bad.startswith(name) or name.startswith(bad) for bad in _GIT_NEVER
            )):
                return False
        return _args_inside(words[1:], dirs, root)
    if tool == "sed":
        options = [w.text for w in words if w.text.startswith("-")]
        rest = [w for w in words if not w.text.startswith("-")]
        return (
            "-n" in options and set(options) <= {"-n", "-E", "-r"} and bool(rest)
            and _SED_PRINT.fullmatch(rest[0].text.strip()) is not None and _args_inside(rest[1:], dirs, root)
        )
    if tool == "find":
        return all(w.text in _FIND for w in words if w.text.startswith("-")) and _args_inside(words, dirs, root)
    if tool not in _OPTIONS or not _known_options(tool, words):
        return False
    if tool == "uniq" and sum(not w.text.startswith("-") for w in words) > 1:
        return False  # the second file is where uniq writes
    if tool in ("grep", "egrep", "fgrep", "rg"):
        given = ended or any(w.text.startswith(("--regexp", "--files")) or re.match(r"-[A-Za-z]*e", w.text) for w in words)
        if not given:  # the first word that is not an option is the pattern (or the value of an option), not a file
            at = next((k for k, w in enumerate(words) if not w.text.startswith("-")), None)
            words = [w for k, w in enumerate(words) if k != at]
    return _args_inside(words, dirs, root)


def _cd(words: list[_Word], dirs: set[Path], root: Path) -> set[Path] | None:
    """Where `cd <folder>` goes, or None. A folder that git would take for a repository of its own is not entered: its
    config could name a program to run."""
    if len(words) != 1 or words[0].glob or words[0].text.startswith("-") or not _inside(words[0].text, False, dirs, root):
        return None
    to = {(d / words[0].text).resolve() for d in dirs}
    for d in to:
        if not d.is_dir() or (d != root and ((d / ".git").exists() or (d / "HEAD").exists())):
            return None
    return to


def is_read_only(command: str, worktree: Path, shell_cwd: Path | None = None) -> bool:
    """True when every part of `command` only reads, and only inside `worktree`. `shell_cwd` is where the shell is now."""
    root = worktree.resolve()
    start = (shell_cwd or worktree).resolve()
    if not start.is_dir() or not (start == root or root in start.parents):
        return False
    parsed = _read(command.strip())
    if parsed is None:
        return False
    segments, joints = parsed
    dirs = {start}  # every directory the shell may be in: a `cd` after `&&` may not have run
    for k, words in enumerate(segments):
        if words[0].glob:
            return False
        tool, args = words[0].text, words[1:]
        before, after = joints[k - 1] if k else ";", joints[k] if k < len(joints) else ";"
        if tool == "cd":
            to = _cd(args, dirs, root)
            if to is None or before not in (";", "&&") or after not in (";", "&&"):
                return False
            dirs = to if before == ";" else dirs | to
        elif not _reads(tool, args, dirs, root):
            return False
    return True
