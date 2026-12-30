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


def stop_hint() -> str:
    """What to do instead, with the same command prefix as `brief.stop_rule()`: the installed `mifal` can be older than this
    server and lack `agent stop` (#1570)."""
    from .roles import agent_stop_command  # local: roles imports a lot

    command = agent_stop_command()
    return (
        f' List your programs with "{command}", then stop one with "{command} NAME"; '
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
        return STOP_DENIAL + stop_hint()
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


#: words that only put something in front of the command (`sudo pkill x`, `env X=1 find ...`)
_PREFIXES = frozenset({"env", "sudo", "doas", "command", "time", "nice", "nohup", "builtin", "exec", "setsid", "stdbuf", "ionice"})
_RUNNERS = frozenset({"xargs", "timeout", "find"})
_EXEC_FLAGS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})


class _Options:
    """The options of a runner: short ones that take a value (`-n 1`, `-n1`), that may have one attached (`-i{}`), that
    take none, and the long ones."""

    def __init__(self, value: str, attached: str, flag: str, long_value: tuple[str, ...], long_flag: tuple[str, ...]) -> None:
        self.value, self.attached, self.flag = value, attached, flag
        self.long_value, self.long_flag = frozenset(long_value), frozenset(long_flag)


_XARGS = _Options(
    "nILPsEdaJRS", "iel", "0rtpxov",
    ("--max-args", "--max-lines", "--max-procs", "--max-chars", "--delimiter", "--arg-file", "--process-slot-var"),
    ("--null", "--no-run-if-empty", "--verbose", "--interactive", "--open-tty", "--exit", "--show-limits", "--replace", "--eof",
     "--help", "--version"),
)
_TIMEOUT = _Options("ks", "", "vp", ("--kill-after", "--signal"), ("--foreground", "--preserve-status", "--verbose", "--help", "--version"))


def _after_options(words: list[str], j: int, spec: _Options) -> list[int]:
    """The indexes where the first word after the options that start at `j` may be. One index when every option is known;
    after an option it does not know, both: it takes no value, or it takes the next word (doubt means refused)."""
    found: list[int] = []

    def walk(j: int) -> None:
        if j >= len(words):
            found.append(len(words))
            return
        w = words[j]
        if w == "--":
            found.append(j + 1)
        elif not w.startswith("-") or w == "-":
            found.append(j)
        elif w.startswith("--"):
            name, eq, _ = w.partition("=")
            if name in spec.long_value:
                walk(j + 1 if eq else j + 2)
            elif name in spec.long_flag or eq:
                walk(j + 1)
            else:
                walk(j + 1)
                walk(j + 2)
        else:
            for k, c in enumerate(w[1:], 1):
                if c in spec.value:
                    walk(j + 1 if k + 1 < len(w) else j + 2)
                    return
                if c in spec.attached:
                    walk(j + 1)
                    return
                if c not in spec.flag:
                    walk(j + 1)
                    walk(j + 2)
                    return
            walk(j + 1)

    walk(j)
    return sorted(set(found))


def _runner_at(words: list[str]) -> int | None:
    """The index of the `xargs`, `timeout` or `find` this command is, after `sudo`, `env X=1`, `time` ... in front of it."""
    for i, w in enumerate(words):
        if _base(w) in _RUNNERS:
            return i
        if _base(w) in _PREFIXES or w.startswith("-") or ("=" in w and not w.startswith(("=", "/"))):
            continue
        return None
    return None


def _launched(words: list[str], i: int) -> list[list[str]]:
    """What the runner at `words[i]` starts, as the words from the started command on (the first one is the command). Only
    that word is a command: `xargs grep -n kill` starts `grep`, and `kill` is its argument."""
    runner = _base(words[i])
    if runner == "find":
        return [words[k + 1:] for k, w in enumerate(words[i + 1:], i + 1) if w in _EXEC_FLAGS and k + 1 < len(words)]
    if runner == "xargs":
        return [words[j:] for j in _after_options(words, i + 1, _XARGS) if j < len(words)]
    return [words[j + 1:] for j in _after_options(words, i + 1, _TIMEOUT) if j + 1 < len(words)]  # the duration comes first


def _started_denial(tail: list[str], via_jobs: bool) -> bool:
    """True when the command that starts at `tail[0]` stops programs: it is one itself, or a runner that starts one. A
    prefix (`sudo`, `env`) or another starter (`nice`, `npx`): every word counts. `via_jobs`: `jobs -p | xargs kill`."""
    if not tail:
        return False
    first = _base(tail[0])
    if first in _ALWAYS or (first == "kill" and not via_jobs):
        return True
    if first in _RUNNERS:
        return any(_started_denial(t, via_jobs=False) for t in _launched(tail, 0))
    if first in _PREFIXES or first in _STARTERS or ("=" in tail[0] and not tail[0].startswith(("=", "/"))):
        return any(_base(w) in _KILLERS for w in tail)
    return False


def segment_denial(
    words: list[str], tool: str | None, args: list[str], bg: set[str],
    owns_pid: Callable[[int], bool] | None, previous: list[str],
) -> str | None:
    """The reason to refuse one simple command, or None. `words` are the command's words after control keywords, `tool`
    the command word and `args` what follows it; `previous` is the words of the segment before it (`jobs -p | xargs kill`)."""
    refusal = STOP_DENIAL + stop_hint()
    first = _base(words[0]) if words else ""
    runner = _runner_at(words)
    if runner is not None:  # `xargs`, `timeout`, `find -exec`: only the word that is really started counts (#1570)
        for tail in _launched(words, runner):
            if _started_denial(tail, via_jobs=_base(words[runner]) == "xargs" and _is_jobs_list(previous)):
                return refusal
        if _base(words[runner]) == "xargs" and tool == "kill" and _is_jobs_list(previous):
            return None  # fed by `jobs -p`: the pids are the shell's own jobs
    elif tool in _STARTERS or first in _STARTERS:  # `npx kill-port 3000`, `nohup kill 1`: every word counts
        for w in words:
            if _base(w) in _KILLERS:
                return refusal
    if tool is not None:
        if tool in _ALWAYS:
            return f"{STOP_DENIAL} `{tool}` can reach programs of other agents and of the owner.{stop_hint()}"
        if tool == "fuser" and any(a.startswith("-") and not a.startswith("--") and "k" in a[1:] for a in args):
            return f"{STOP_DENIAL} `fuser -k` can reach programs of other agents and of the owner.{stop_hint()}"
        if tool == "kill":
            why = kill_denial(args, bg, owns_pid)
            return None if why is None else f"{STOP_DENIAL} `kill`: {why}.{stop_hint()}"
        if INTERPRETER_RE.match(tool) and code_denial(args):
            return f"{STOP_DENIAL} The code names a program that stops others.{stop_hint()}"
    for w in words:  # `k=pkill; $k x`: a variable that holds the program
        if "=" in w and not w.startswith(("=", "-")):
            name, _, value = w.partition("=")
            if name.isidentifier() and _base(value) in _KILLERS and len(value) <= 12:
                return refusal
    return None
