"""The Bash guard's rule for stopping programs (#1490): an agent may stop only what it started.

`pkill -f "playwright test"` compares the whole command line of every process of the user, so it once stopped four
other agents. The guard refuses every way to signal a program the agent cannot trace to itself:

* always refused: `pkill`, `killall`, `skill`, `fuser -k`, `fkill`, `kill-port`, also after a runner (`xargs`, `timeout`,
  `find -exec`, `npx`), in the text of `python -c` / `node -e`, and as the value of a variable used as a command;
* `kill` is allowed for a job (`%1`), `$!`, `$(jobs -p)` (read as `%1` first), `jobs -p | xargs kill`, a variable the same command sets from `$!`,
  and a number of a program of the agent's own step (`owns_pid`; None: not checked). `kill -l` and `kill -0` stop nothing;
* everything else is refused: no target, `-1`, `0`, a negative number (a group), `$(pgrep ...)`, `$(lsof ...)`, backticks, a
  loop variable, a name.

Pure functions: `owns_pid` is the caller's question (`leftovers.owns_pid_for`)."""

from __future__ import annotations

import re
from collections.abc import Callable

#: the first sentence is the refusal's stable part (the executor and the tests look for it)
STOP_DENIAL = "An agent may stop only what it started."
STOP_HINT = (
    ' List your programs with "mifal agent stop", then stop one with "mifal agent stop NAME"; '
    "or kill a job of your own shell (`kill %1`, `kill $!`)."
)

_ALWAYS = frozenset({"pkill", "killall", "killall5", "skill", "fkill", "kill-port", "fkill-cli", "taskkill"})
_KILLERS = _ALWAYS | {"kill"}
#: commands that start another command from their arguments (`xargs kill`, `npx kill-port`)
_STARTERS = frozenset({
    "xargs", "timeout", "nice", "nohup", "find", "watch", "ionice", "stdbuf", "setsid", "chroot", "ssh", "parallel", "exec",
    "npx", "pnpx", "bunx", "uvx", "pipx", "npm", "pnpm", "yarn", "bun", "doas", "su", "flock", "script", "unbuffer", "caffeinate",
})
INTERPRETER_RE = re.compile(r"^(python[\d.]*|node|nodejs|perl|ruby|php|deno|bun)$")
_CODE_RE = re.compile(r"(?<![\w-])(pkill|killall|kill-port|fkill)(?![\w-])")
_SIGNAL_RE = re.compile(r"^-(?:\d+|[A-Za-z][A-Za-z0-9]*)$")
_BG_VAR_RE = re.compile(r"^([A-Za-z_]\w*)=(?:\$!|\$\{!\})$")
#: `$(jobs -p)` and `` `jobs -p` `` are the pids of the shell's own jobs: they are read as the job `%1` before the command is cut
_JOBS_SUBST = re.compile(r"\$\(\s*jobs\s+-p\s*\)|`\s*jobs\s+-p\s*`")
_BACKTICKS = re.compile(r"`([^`]*)`")
_VAR_RE = re.compile(r"^\$\{?([A-Za-z_]\w*)\}?$")


def _base(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def background_vars(segments: list[tuple[list[str], list[str]]]) -> set[str]:
    """Names the command sets from `$!` (`pid=$!`): the pid of a program the shell started in the background."""
    found: set[str] = set()
    for words, _ in segments:
        for w in words:
            m = _BG_VAR_RE.match(w)
            if m:
                found.add(m.group(1))
    return found


def own_jobs(text: str) -> str:
    """`text` with every `$(jobs -p)` / `` `jobs -p` `` replaced by the job `%1`: the tokeniser cuts at `(`, so whatever stood
    after the `)` would otherwise be read as part of the substitution. Other backtick pairs become `$(...)`, so that
    `kill 4242 `pgrep x`` keeps the substitution as a target."""
    return _BACKTICKS.sub(r"$(\1)", _JOBS_SUBST.sub("%1", text))


def substitutions(word: str) -> list[str]:
    """The command texts inside `$(...)` and backticks of one word (`"$(pkill x)"` is one token for the tokeniser)."""
    found: list[str] = []
    i = 0
    while True:
        i = word.find("$(", i)
        if i < 0:
            break
        depth = 1
        j = i + 2
        while j < len(word) and depth:
            depth += {"(": 1, ")": -1}.get(word[j], 0)
            j += 1
        found.append(word[i + 2:j - 1 if depth == 0 else j])
        i += 2  # a nested `$(` is found again on its own, as a body of its own
    parts = word.split("`")
    found += [parts[k] for k in range(1, len(parts), 2) if k + 1 < len(parts)]
    return [f for f in found if f.strip()]


def text_denial(text: str) -> str | None:
    """For a command that cannot be tokenised (an unterminated quote): a plain text match, as for `gh`."""
    if _CODE_RE.search(text) or re.search(r"(?<![\w-])kill\s+(-\w+\s+)*(-1|0|\$\(|`)", text):
        return STOP_DENIAL + STOP_HINT
    return None


def _is_jobs_list(words: list[str]) -> bool:
    return len(words) == 2 and _base(words[0]) == "jobs" and words[1] == "-p"


def _target_denial(targets: list[str], bg: set[str], owns_pid: Callable[[int], bool] | None) -> str | None:
    """None when every target is the agent's own; else the reason."""
    if not targets:
        return "no target it can trace"
    for t in targets:
        if t.startswith("%") or t in ("$!", "${!}"):
            continue
        if t.endswith("$") or t == "`" or "$(" in t or "`" in t:
            return "its target comes from a search"
        m = _VAR_RE.match(t)
        if m:
            if m.group(1) in bg:
                continue
            return f"`{t}` is not the pid of a program this command started"
        if t.isdigit():
            n = int(t)
            if n <= 1:
                return f"pid {n} is every program"
            if owns_pid is not None and not owns_pid(n):
                return f"pid {n} was not started by this step"
            continue
        if t.startswith("-") or t == "0":
            return f"`{t}` is a whole group of programs"
        return f"`{t}` is not a pid it can trace"
    return None


def code_denial(args: list[str]) -> bool:
    """True when the arguments of an interpreter (`python -c`, `node -e`) hold code that names a program that stops others."""
    return any(
        a in ("-c", "-e", "-E", "--eval", "-p", "-r") and _CODE_RE.search(" ".join(args[k + 1:])) for k, a in enumerate(args)
    )


def kill_denial(args: list[str], bg: set[str], owns_pid: Callable[[int], bool] | None) -> str | None:
    """The reason to refuse `kill ARGS` or None."""
    signal: str | None = None
    targets: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            targets += args[i + 1:]
            break
        if a in ("-l", "-L", "-t", "-v", "--list", "--table") or (a.startswith("-l") and signal is None):
            return None  # lists signal names
        if a in ("-s", "-n", "-q", "--signal"):
            signal = args[i + 1] if i + 1 < len(args) else ""
            i += 2
            continue
        if signal is None and _SIGNAL_RE.match(a):
            signal = a[1:]
        elif a.startswith("--signal="):
            signal = a.split("=", 1)[1]
        else:
            targets.append(a)
        i += 1
    if signal in ("0", "EXIT"):
        return None  # signal 0 only asks whether the program exists
    why = _target_denial(targets, bg, owns_pid)
    return None if why is None else why


def segment_denial(
    words: list[str], tool: str | None, args: list[str], bg: set[str],
    owns_pid: Callable[[int], bool] | None, previous: list[str],
) -> str | None:
    """The reason to refuse one simple command, or None. `words` are the command's words after control keywords, `tool`
    the command word and `args` what follows it; `previous` is the words of the segment before it (`jobs -p | xargs kill`)."""
    refusal = STOP_DENIAL + STOP_HINT
    first = _base(words[0]) if words else ""
    if tool in _STARTERS or first in _STARTERS:  # `xargs kill`, `timeout 5 kill 1`, `npx kill-port 3000`
        for w in words:
            b = _base(w)
            if b in _ALWAYS or (b == "kill" and not (first == "xargs" and _is_jobs_list(previous))):
                return refusal
        if first == "xargs" and tool == "kill":  # fed by `jobs -p`: the pids are the shell's own jobs
            return None
    if tool is not None:
        if tool in _ALWAYS:
            return f"{STOP_DENIAL} `{tool}` can reach programs of other agents and of the owner.{STOP_HINT}"
        if tool == "fuser" and any(a.startswith("-") and not a.startswith("--") and "k" in a[1:] for a in args):
            return f"{STOP_DENIAL} `fuser -k` can reach programs of other agents and of the owner.{STOP_HINT}"
        if tool == "kill":
            why = kill_denial(args, bg, owns_pid)
            return None if why is None else f"{STOP_DENIAL} `kill`: {why}.{STOP_HINT}"
        if INTERPRETER_RE.match(tool) and code_denial(args):
            return f"{STOP_DENIAL} The code names a program that stops others.{STOP_HINT}"
    for w in words:  # `k=pkill; $k x`: a variable that holds the program
        if "=" in w and not w.startswith(("=", "-")):
            name, _, value = w.partition("=")
            if name.isidentifier() and _base(value) in _KILLERS and len(value) <= 12:
                return refusal
    return None
