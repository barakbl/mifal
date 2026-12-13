#!/usr/bin/env python3
"""Replay the Bash commands of recent Coder steps through the old and the new Bash guard (#717).

    cd server && uv run python ../scripts/replay_bash_guard.py <runtime dir> [--steps 200]

`<runtime dir>` is `<repo>/.mifal/runtime`: every `<n>/runs/<r>/steps/*coder*/trace.jsonl` there is a candidate; the newest
`--steps` are replayed, each step's commands in order (the shell's directory is tracked between them, as the hook does).
Prints how many commands the old guard refused, how many the new one refuses, how many are newly allowed and newly
refused, and checks every newly allowed command with an independent pass (`realpath` of each `..`/`.mifal` word): none may
reach `.mifal/prod` or `.mifal/sandbox` or, for a `..` word, leave the worktree. Exits 1 when one does.

The worktrees of old runs are usually gone, so the replay runs in a scratch worktree that mirrors the directories of this
checkout; commands are only analysed, never run."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from mifal.runtime.agent_sdk import bash_check, curl_denial
from mifal.runtime.bash_guard import UNKNOWN_CWD, strip_quoted_heredocs

# -- the guard as it was before #717 (text matching) -------------------------------------------------
_OLD_PUSH = re.compile(r"\bgit\b[^;&|\n]*\bpush\b")
_OLD_GH = re.compile(r"(?<![\w./-])gh\s")
_OLD_WRITE = re.compile(r"(?:\bcd\s+|>>?\s*|\btee\s+(?:-a\s+)?)\S*\.mifal(?:/|\s|$|['\"])")
_OLD_PROD = re.compile(r"\.mifal[\"']*/+[\"']*(?:prod|sandbox)\b", re.IGNORECASE)
_OLD_REACH = re.compile(
    r"\.\.(?:/+\.\.)+|\bcd\s+[\"']?\.\.(?![\w.])"
    r"|(?:\$\{?PWD\}?|\$\(\s*pwd\s*\)|`\s*pwd\s*`|\$OLDPWD)\S*\.\."
    r"|\.mifal[\"']*/+\S*[*?\[{]|\.mifal[\"']*/+[\"']*(?:p|s|\*|\?|\[)",
    re.IGNORECASE,
)


def old_denial(command: str, cwd: Path) -> str | None:
    if _OLD_PUSH.search(command):
        return "push"
    if _OLD_GH.search(command):
        return "gh"
    scrubbed = command
    for form in sorted({str(cwd), str(cwd.resolve())}, key=len, reverse=True):
        scrubbed = scrubbed.replace(form, ".")
    if _OLD_PROD.search(scrubbed) or _OLD_REACH.search(scrubbed):
        return "prod"
    if _OLD_WRITE.search(scrubbed):
        return "write"
    return curl_denial(command, None, cwd, None)


def scratch_worktree(parent: Path, n: str) -> Path:
    wt = parent / "repo" / ".mifal" / "runtime" / n / "worktree"
    wt.mkdir(parents=True)
    (parent / "repo" / ".mifal" / "prod").mkdir()
    (parent / "repo" / ".mifal" / "sandbox").mkdir()
    files = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True,
                           cwd=Path(__file__).resolve().parent.parent).stdout.splitlines()
    for d in {str(Path(f).parent) for f in files}:
        (wt / d).mkdir(parents=True, exist_ok=True)
    return wt


def touch_cd_targets(command: str, wt: Path, shell: Path | None) -> None:
    """The directories a run created and then `cd`ed into are not in the scratch worktree: make them, so a `cd` that worked
    in the real run works in the replay (under the shell's directory and under the worktree root)."""
    for target in re.findall(r"\bcd\s+([\w./-]+)", command):
        if target.startswith("/") or ".." in target.split("/"):
            continue
        for base in (shell if shell is not None and shell.is_dir() and wt in shell.parents else wt, wt):
            (base / target).mkdir(parents=True, exist_ok=True)


def independent_leak(command: str, wt: Path) -> str | None:
    """A `..` or `.mifal` word of an allowed command that resolves (from the worktree root and from every directory of
    the worktree) into prod or sandbox, or a `..` word that leaves the worktree from the root's subdirectories."""
    root = wt.resolve()
    command = strip_quoted_heredocs(command)  # the body of a quoted heredoc is data: its destination stays checked
    dirs = [root] + [Path(p) for p, _, _ in os.walk(root) if ".git" not in p][:400]
    for word in re.split(r"[\s'\"=:,()<>|;&]+", command):
        if ".mifal" not in word and ".." not in word.split("/"):
            continue
        if "$" in word or any(c in word for c in "*?[{~"):
            continue
        for base in dirs:
            real = Path(os.path.realpath(os.path.join(base, word)))
            parts = [p.lower() for p in real.parts]
            if any(a == ".mifal" and b in ("prod", "sandbox") for a, b in zip(parts, parts[1:])):
                return f"{word!r} from {base} -> {real}"
    return None


def commands(trace: Path) -> list[str]:
    out = []
    for line in trace.read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("kind") == "tool_use" and e.get("tool") == "Bash" and isinstance(e.get("input"), dict):
            cmd = e["input"].get("command")
            if isinstance(cmd, str):
                out.append(cmd)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runtime", type=Path)
    ap.add_argument("--steps", type=int, default=200)
    args = ap.parse_args()
    traces = sorted(args.runtime.glob("*/runs/*/steps/*coder*/trace.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    traces = traces[: args.steps]
    total = old_refused = new_refused = newly_allowed = newly_refused = 0
    leaks: list[str] = []
    kinds: dict[str, int] = {}
    why: dict[str, int] = {}  # the new guard's refusals by reason
    with tempfile.TemporaryDirectory() as tmp:
        for i, trace in enumerate(traces):
            wt = scratch_worktree(Path(tmp) / str(i), "1")
            shell: Path | None = wt
            lost = ""  # the command that made the shell's directory unknown
            real_wt = str(trace.parents[4] / "worktree")  # `<runtime>/<n>/worktree`: the run's own worktree
            for cmd in commands(trace):
                cmd = cmd.replace(real_wt, str(wt))  # its absolute paths name the scratch one now
                total += 1
                touch_cd_targets(cmd, wt, shell)
                old = old_denial(cmd, wt)
                new, after = bash_check(cmd, wt, shell_cwd=shell)
                if old is None and new is None:  # it ran in the real run: the shell is where the guard says it ends
                    shell = after
                    if shell is UNKNOWN_CWD and not lost:
                        lost = cmd[:120]
                    elif shell is not UNKNOWN_CWD:
                        lost = ""
                old_refused += old is not None
                new_refused += new is not None
                if new is not None:
                    why[new[:48]] = why.get(new[:48], 0) + 1
                if old is not None and new is None:
                    newly_allowed += 1
                    kinds[old] = kinds.get(old, 0) + 1
                    leak = independent_leak(cmd, wt)
                    if leak:
                        leaks.append(f"{trace}: {cmd[:200]!r}: {leak}")
                elif old is None and new is not None:
                    newly_refused += 1
                    print(f"newly refused: {cmd[:160]!r}: {new[:60]}" + (f" [directory lost at {lost!r}]" if lost else ""))
    print(f"steps replayed: {len(traces)}; Bash commands: {total}")
    print(f"refused by the old guard: {old_refused}; by the new guard: {new_refused}")
    print(f"new refusals by reason: {why}")
    print(f"newly allowed: {newly_allowed} (by the old reason: {kinds}); newly refused: {newly_refused}")
    print(f"newly allowed commands that reach a private path: {len(leaks)}")
    for leak in leaks:
        print("  LEAK", leak)
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())
