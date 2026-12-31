"""mifal's own git calls start no program that a program inside the wall could have planted (#1472, docs/security.md,
"Git hooks and settings").

A program of an agent runs in the wall but may write in the worktree and in the repository's `.git` (hooks, `config`).
The next git call of mifal runs outside the wall, and git starts programs by itself: hooks, `core.fsmonitor`,
`core.sshCommand`, credential helpers, clean/smudge filters, merge and diff drivers, `uploadpack`. `harden` puts
command-line settings (`-c`, which win over every file) before the subcommand:

- hooks are off for every call (`core.hooksPath` is an empty folder), `core.fsmonitor=false`, `protocol.ext.allow=never`;
- a program setting of the repository's own config (`local` and `worktree` scope, includes followed) is replaced by the
  user's own value (`global` and `system` scope, e.g. `git lfs install` writes its filter there) or by a harmless one;
- `diff`, `show` and `log` get `--no-ext-diff` (an empty `diff.external` cannot be set).

A new worktree is made in two steps (`add_worktree`, #1601): `git worktree add --no-checkout`, then a hardened `git reset
--hard` run inside the new worktree. A conditional include (`includeIf.onbranch:`, `includeIf.gitdir:`) can match only there,
and `worktree add` would start a second git process in it to write the files, where `harden` has not seen the setting.

The list of the repository's settings is read with one `git config --list` per call and never kept, so a write by a
program (also into an included file that did not exist before) shows up on the next call."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

#: always set, whatever the config says
STATIC = (
    ("core.hooksPath", os.devnull), ("core.fsmonitor", "false"), ("protocol.ext.allow", "never"),
    # git never goes into a nested repo or a submodule: its own settings (a filter) would apply there (#1601)
    ("submodule.recurse", "false"), ("diff.ignoreSubmodules", "dirty"), ("diff.submodule", "short"),
    ("status.submoduleSummary", "false"),
)
#: the settings that start a program (lower-case section and name; the subsection keeps its case)
_PROGRAM = re.compile(
    r"^(?:core\.(?:sshcommand|askpass|gitproxy|alternaterefscommand|editor|pager|fsmonitor|hookspath)"
    r"|credential\.(?:.+\.)?helper|diff\..+\.(?:command|textconv)|merge\..+\.driver"
    r"|filter\..+\.(?:clean|smudge|process)|gpg\.(?:.+\.)?program|gpg\.ssh\.defaultkeycommand"
    r"|remote\..+\.(?:vcs|proxy)|sequence\.editor|difftool\..+\.cmd|mergetool\..+\.cmd"
    r"|uploadpack\.packobjectshook|trailer\..+\.cmd|web\.browser|browser\..+\.cmd|man\..+\.cmd)$",
    re.IGNORECASE,
)
#: a harmless value for a key of the repository's config that the user's own config does not set ("" for the rest)
_NEUTRAL = {
    "core.sshcommand": "ssh", "core.alternaterefscommand": "true", "core.fsmonitor": "false",
    "core.hookspath": os.devnull,
}
_MULTI = re.compile(r"^credential\.(?:.+\.)?helper$", re.IGNORECASE)
_NO_EXT = frozenset({"diff", "show", "log"})
#: `status` and `diff` look into a nested repo for edits; `--ignore-submodules` wins over `submodule.<name>.ignore`
_NO_SUBMODULE_DIRT = frozenset({"status", "diff"})
_NO_RECURSE = frozenset({"fetch", "pull", "push"})
_SUBMODULE_IGNORE = re.compile(r"^submodule\..+\.ignore$", re.IGNORECASE)
_OPTIONS_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix"})
TIMEOUT_S = 30

#: `remote.<name>.uploadpack` and `receivepack` are read first-one-wins, so a `-c` cannot replace the repository's value
#: when the user's own config has none: the option of the subcommand does (it wins over every config)
_REMOTE_PROGRAMS = (("uploadpack", "--upload-pack", ("fetch", "pull", "ls-remote")), ("receivepack", "--receive-pack", ("push",)))


class HardenError(OSError):
    """The settings of the repository could not be read: git is not started without them being known."""


def _read(cwd: Path, git: str, env: dict[str, str] | None) -> list[tuple[str, str, str, str]]:
    """(scope, origin file, key, value) of every setting."""
    try:
        done = subprocess.run(
            [git, "config", "--list", "--show-scope", "--show-origin", "-z"], cwd=cwd, capture_output=True,
            timeout=TIMEOUT_S, env=env, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HardenError(f"git's settings could not be read: {type(exc).__name__}") from None
    if done.returncode != 0:
        raise HardenError(f"git's settings could not be read (exit {done.returncode})")
    rows: list[tuple[str, str, str, str]] = []
    # with -z every entry is `scope NUL origin NUL key NL value NUL`
    parts = done.stdout.decode("utf-8", "replace").split("\0")
    i = 0
    while i + 2 < len(parts):
        scope, origin = parts[i], parts[i + 1]
        key, _, value = parts[i + 2].partition("\n")
        i += 3
        rows.append((scope, origin, key, value))
    return rows


def _overrides(rows: list[tuple[str, str, str, str]]) -> list[str]:
    repo_keys: dict[str, str] = {}
    for scope, _origin, key, _value in rows:
        if scope in ("local", "worktree") and _PROGRAM.match(key):
            if "=" in key:
                # `-c key=value` cannot carry a key with `=` in it: refuse instead of leaving the program setting in place
                raise HardenError("a program setting of the repository has a name that cannot be overridden")
            repo_keys.setdefault(key.lower(), key)
    user: dict[str, list[str]] = {}
    for scope, _origin, key, value in rows:
        if scope in ("system", "global", "unknown") and key.lower() in repo_keys:
            user.setdefault(key.lower(), []).append(value)
    out: list[str] = []
    for scope, _origin, key, _value in rows:
        if scope in ("local", "worktree") and _SUBMODULE_IGNORE.match(key) and "=" not in key:
            out += ["-c", f"{key}=dirty"]
    for low, key in sorted(repo_keys.items()):
        if low in ("core.hookspath", "core.fsmonitor"):
            continue  # in STATIC
        values = user.get(low)
        if values is None:
            neutral = "cat" if low.endswith(".textconv") else _NEUTRAL.get(low, "")
            values = [neutral]
        elif _MULTI.match(key):
            values = ["", *values]  # the empty entry resets what the repository's own file listed
        else:
            values = values[-1:]
        for v in values:
            out += ["-c", f"{key}={v}"]
    return out


_MAX_NESTING = 4


def _gitlink_overrides(base: Path, git: str, env: dict[str, str] | None, depth: int = 1) -> list[str]:
    """`git add` of a changed gitlink starts `git status` in the nested repo, and no option stops it. That child inherits the
    `-c` settings, which win over the nested repo's files: so the program settings of every nested repo are replaced too (#1601)."""
    try:
        done = subprocess.run(
            [git, "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "ls-files", "-s", "-z"], cwd=base,
            capture_output=True, timeout=TIMEOUT_S, env=env, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HardenError(f"git's index could not be read: {type(exc).__name__}") from None
    if done.returncode != 0:
        raise HardenError(f"git's index could not be read (exit {done.returncode})")
    out: list[str] = []
    for entry in done.stdout.decode("utf-8", "replace").split("\0"):
        meta, _, name = entry.partition("\t")
        if meta.startswith("160000 ") and (base / name / ".git").exists():
            if depth >= _MAX_NESTING:
                raise HardenError("repositories are nested too deep to read their settings")
            out += _overrides(_read(base / name, git, env))
            out += _gitlink_overrides(base / name, git, env, depth + 1)
    return out


def _effective_urls(rows, url, rewrites) -> list[str]:
    """Every remote URL, and each one as every `insteadOf` / `pushInsteadOf` rule could rewrite it."""
    out: list[str] = []
    for _s, _o, key, value in rows:
        if url.match(key):
            out.append(value)
            out += [base + value[len(prefix):] for base, prefix in rewrites if prefix and value.startswith(prefix)]
    # a rule can rewrite a URL that is not set in the config (the default remote of a clone): its target counts too
    out += [base for base, _prefix in rewrites]
    return out


def _is_local(value: str) -> bool:
    """A folder on this computer: anything that is neither `scheme://` (other than `file`) nor scp-style `host:path`."""
    if value.startswith("file:"):
        return True
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", value):
        return False
    return not re.match(r"^[^/]+:", value) or value.startswith(("/", ".", "~"))


def _remote_options(rows: list[tuple[str, str, str, str]]) -> dict[str, str]:
    """subcommand -> option (`--upload-pack=...`) when the repository's own config names a program for a remote."""
    out: dict[str, str] = {}
    url = re.compile(r"^remote\..+\.(?:url|pushurl)$", re.IGNORECASE)
    rewrites = [
        (m.group(1), value) for _s, _o, key, value in rows
        if (m := re.match(r"^url\.(.+)\.(?:push)?insteadof$", key, re.IGNORECASE))
    ]
    # a remote that is a folder on this computer: its own repository's hooks would run, and `-c` does not reach it
    local_remote = any(_is_local(url_value) for url_value in _effective_urls(rows, url, rewrites))
    for name, option, subs in _REMOTE_PROGRAMS:
        pat = re.compile(rf"^remote\..+\.{name}$", re.IGNORECASE)
        planted = any(scope in ("local", "worktree") and pat.match(key) for scope, _o, key, _v in rows)
        if not (planted or local_remote):
            continue
        user = [v for scope, _o, key, v in rows if scope in ("system", "global", "unknown") and pat.match(key)]
        program = "git-" + name.replace("pack", "-pack")
        if local_remote:
            program = f"git -c core.hooksPath={os.devnull} -c core.fsmonitor=false -c core.alternateRefsCommand=true " + program[4:]
        elif user:
            program = user[0]
        for sub in subs:
            out[sub] = f"{option}={program}"
    return out


def _load(cwd: Path, git: str, env: dict[str, str] | None) -> tuple[list[str], dict[str, str]]:
    rows = _read(Path(cwd), git, env)
    args = [x for k, v in STATIC for x in ("-c", f"{k}={v}")] + _overrides(rows)
    return args, _remote_options(rows)


def settings(cwd: Path, git: str = "git", env: dict[str, str] | None = None) -> list[str]:
    """The `-c k=v` arguments for a git call in `cwd`. Raises `HardenError` when the settings cannot be read."""
    return _load(cwd, git, env)[0]


def _subcommand(args: list[str]) -> int | None:
    """Index of the subcommand in `args` (the part after `git`), or None."""
    i = 0
    while i < len(args):
        a = args[i]
        if a in _OPTIONS_WITH_VALUE:
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        return i
    return None


def _base_of(args: list[str], cwd: Path | None) -> Path:
    """Where git will work: `-C dir` (relative to `cwd`), else `cwd`."""
    base = Path(cwd) if cwd is not None else Path.cwd()
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-C" and i + 1 < len(args):
            base = base / args[i + 1]
        i += 2 if args[i] in _OPTIONS_WITH_VALUE else 1
    return base


def harden(argv: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> list[str]:
    """`argv` (`["git", ...]`, or `[git_path, ...]`) with the settings in front of the subcommand: no hooks and no program
    of the repository's own config. Raises `HardenError` when the settings cannot be read."""
    exe, rest = argv[0], list(argv[1:])
    idx = _subcommand(rest)
    if idx is None:
        return [exe, *rest]
    extra, options = _load(_base_of(rest, cwd), exe, env)
    sub = rest[idx]
    tail = rest[idx + 1:]
    if sub == "add":
        extra = extra + _gitlink_overrides(_base_of(rest, cwd), exe, env)
    if sub in options:
        tail = [options[sub], *tail]
    if sub in _NO_EXT and "--no-ext-diff" not in tail:
        tail = ["--no-ext-diff", *tail]
    if sub in _NO_SUBMODULE_DIRT and not any(a.startswith("--ignore-submodules") for a in tail):
        tail = ["--ignore-submodules=dirty", *tail]
    if sub in _NO_RECURSE and "--no-recurse-submodules" not in tail:
        tail = ["--no-recurse-submodules", *tail]
    return [exe, *rest[:idx], *extra, sub, *tail]


def run(argv: list[str], **kwargs) -> "subprocess.CompletedProcess":
    """`subprocess.run` of a git command with `harden` applied (`cwd` and `env` as the call gives them)."""
    cwd = kwargs.get("cwd")
    return subprocess.run(harden(argv, Path(cwd) if cwd is not None else None, kwargs.get("env")), **kwargs)


def popen(argv: list[str], **kwargs) -> "subprocess.Popen":
    """`subprocess.Popen` of a git command with `harden` applied."""
    cwd = kwargs.get("cwd")
    return subprocess.Popen(harden(argv, Path(cwd) if cwd is not None else None, kwargs.get("env")), **kwargs)


def _undo_worktree(repo: Path, path: Path) -> None:
    """Remove a worktree that was added but not filled; never raises (the first error is the one to report)."""
    try:
        gone = run(["git", "worktree", "remove", "--force", str(path)], cwd=repo, capture_output=True, text=True, timeout=TIMEOUT_S * 4)
        if gone.returncode == 0:
            return
    except (OSError, subprocess.SubprocessError):
        pass
    shutil.rmtree(path, ignore_errors=True)
    try:
        run(["git", "worktree", "prune"], cwd=repo, capture_output=True, text=True, timeout=TIMEOUT_S * 4)
    except (OSError, subprocess.SubprocessError):
        pass


_UNFINISHED = "mifal-unfinished"


def _gitdir(path: Path) -> Path | None:
    """The private git folder of a linked worktree (read from its `.git` file, no git process), else None."""
    try:
        text = (Path(path) / ".git").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("gitdir:"):
        return None
    folder = Path(text[len("gitdir:"):].strip())
    return folder if folder.is_absolute() else Path(path) / folder


def drop_unfinished(path: Path) -> bool:
    """A worktree whose second step never ended (mifal stopped between the two) has no files and no index: remove the folder
    (the caller prunes; a branch stays) and return True. A finished or missing worktree is not touched."""
    gitdir = _gitdir(path)
    if gitdir is None or not (gitdir / _UNFINISHED).exists():
        return False
    shutil.rmtree(path, ignore_errors=True)
    return True


def add_worktree(run_git: Callable, repo: Path, path: Path, commit: str | None = None, options: Sequence[str] = ()):
    """`git worktree add [options] path [commit]` without a program of a setting that applies only in the new worktree.

    `run_git(cwd, *args)` is the caller's own runner (it hardens, counts and maps errors as the caller does). The worktree is
    added with `--no-checkout`, then `git reset --hard` runs in it, so `harden` reads the settings there. When that second
    step fails the half-made worktree is removed and the failure is raised (or returned, for a runner that returns it).
    Returns what the `add` returned when it failed, else the result of the `reset`."""
    added = run_git(repo, "worktree", "add", "--no-checkout", *options, str(path), *([commit] if commit else []))
    if getattr(added, "returncode", 0) != 0:
        return added
    gitdir = _gitdir(Path(path))
    if gitdir is not None:
        (gitdir / _UNFINISHED).write_text("the second step of a new worktree has not ended\n", encoding="utf-8")
    try:
        done = run_git(path, "reset", "--hard", "--no-recurse-submodules")
    except BaseException:
        _undo_worktree(Path(repo), Path(path))
        raise
    if getattr(done, "returncode", 0) != 0:
        _undo_worktree(Path(repo), Path(path))
    elif gitdir is not None:
        (gitdir / _UNFINISHED).unlink(missing_ok=True)
    return done
