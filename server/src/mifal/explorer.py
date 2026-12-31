"""Explorer: the brief for the read-only explorer agent and `materialize` (docs/phase2.md §9).

`materialize` turns an `ExplorerOutput` into files under `.mifal/`: `context/repo.md`, JSON-emitting
check scripts, tailored agent copies and a new *inactive* workflow. It never activates anything.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shlex
import stat
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from mifal import yamlio
from sqlalchemy import Engine
from sqlmodel import Session

from . import parts as parts_mod
from . import profile as profile_mod
from .agents import parse_frontmatter
from .check_parts import is_generated as parts_check_is_generated
from .check_parts import parts_check_script
from .checks import scan_checks
from .config import Project
from .runtime import test_outcome, wall
from .runtime.checks_runner import wait_exited
from .runtime.check_slots import UNSLOTTED_KINDS
from .runtime.childenv import child_environ
from .runtime.paths import EXPLORE_TICKET, RuntimePaths, slugify
from .schemas import (
    DetectedCommand,
    ExploreResult,
    ExplorerOutput,
    PartCommand,
    PartResult,
    RepoProfile,
    RunRef,
    VerifiedCommand,
    WorkflowGraph,
    WorkflowMeta,
)
from .templates import load_template
from .util import atomic_write, iso
from .workflows import WorkflowStore
from .vcs import git_safe

if TYPE_CHECKING:  # pragma: no cover
    from .brain import Vault
    from .runtime.brief import Brief
    from .runtime.ports import Git, Ports
    from .runtime.redact import Redactor

log = logging.getLogger("mifal.explorer")

ExploreMode = Literal["full", "verify"]

EXPLORER_AGENT = "agent-explorer.md"

_FRONTMATTER_SPLIT = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_SKIP_DIRS = {".git", "node_modules", ".venv", ".mifal", "__pycache__", ".pytest_cache", "dist",
              "build", ".next", "target", ".idea", ".vscode", ".mypy_cache", ".ruff_cache"}
_TREE_MAX_ENTRIES = 160
_README_BYTES = 3 * 1024

# check kinds in workflow order; build is written but not wired into the draft
_CHAIN_KINDS = ("test", "lint", "typecheck")
_ENV_VAR = {"test": "MIFAL_TEST_CMD", "lint": "MIFAL_LINT_CMD", "typecheck": "MIFAL_TYPECHECK_CMD",
            "build": "MIFAL_BUILD_CMD"}
_KIND_TITLE = {"test": "Run tests", "lint": "Lint", "typecheck": "Typecheck", "build": "Build"}
_PASS_SUMMARY = {"test": "Tests passed", "lint": "Lint clean", "typecheck": "Types check",
                 "build": "Build succeeded"}
_FAIL_SUMMARY = {"test": "Tests failed", "lint": "Lint errors", "typecheck": "Type errors",
                 "build": "Build failed"}

# reviewer key -> (base agent file, node name, node id)
_REVIEWERS: dict[str, tuple[str, str, str]] = {
    "code": ("agent-reviewer.md", "Code review", "n_rev_code"),
    "ui": ("agent-ui.md", "UI review", "n_rev_ui"),
    "ux": ("agent-ux.md", "UX review", "n_rev_ux"),
    "security": ("agent-security.md", "Security review", "n_rev_sec"),
}
#: reviewers that run only when these paths change (the others always run)
_REVIEWER_PATHS: dict[str, list[str]] = {"ui": ["web/**"], "ux": ["web/**"]}
_COL = 448  # horizontal spacing of the default layout


# --------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------


def _seed_text(subdir: str, name: str) -> str | None:
    try:
        return (resources.files("mifal") / "seeds" / subdir / name).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    m = _FRONTMATTER_SPLIT.match(text)
    if not m:
        return {}, text
    return parse_frontmatter(text), text[m.end():]


def _agent_text(project: Project, file: str) -> str:
    """The user's agent file, else the packaged seed, else a minimal stand-in."""
    path = project.agents_dir / file
    if path.is_file():
        return path.read_text(encoding="utf-8", errors="replace")
    return _seed_text("agents", file) or f"You are the {file} agent."


def _read(path: Path, limit: int | None = None) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit) if limit else fh.read()
    except OSError:
        return ""


def _git(root: Path, *args: str) -> str:
    try:
        r = git_safe.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                           timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


_ORIGINS: dict[Path, tuple[tuple[int, int], str]] = {}  # checkout -> (stamp of its git config, origin URL)


def _origin_url(root: Path) -> str:
    """Asked once until the repository's git config changes: several calls per run need the name."""
    try:
        st = (root / ".git" / "config").stat()
    except OSError:  # a linked worktree, or no repo
        return _git(root, "remote", "get-url", "origin")
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _ORIGINS.get(root)
    if hit is None or hit[0] != stamp:
        hit = _ORIGINS[root] = (stamp, _git(root, "remote", "get-url", "origin"))
    return hit[1]


def repo_name(project: Project) -> str:
    """Repository name from the git origin URL, else the project folder name."""
    url = _origin_url(project.root)
    if url:
        tail = re.split(r"[/:]", url.rstrip("/"))[-1]
        tail = tail.removesuffix(".git")
        if tail:
            return tail
    return project.root.name


def repo_slug(project: Project) -> str:
    return slugify(repo_name(project), max_len=40).strip("-") or "repo"


# --------------------------------------------------------------------------------------------
# brief
# --------------------------------------------------------------------------------------------


def _tree(root: Path) -> str:
    lines: list[str] = []

    def walk(d: Path, depth: int) -> None:
        try:
            entries = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for p in entries:
            if len(lines) >= _TREE_MAX_ENTRIES:
                return
            if p.name in _SKIP_DIRS or p.is_symlink():
                continue
            lines.append("  " * depth + p.name + ("/" if p.is_dir() else ""))
            if p.is_dir() and depth < 1:
                walk(p, depth + 1)

    walk(root, 0)
    if len(lines) >= _TREE_MAX_ENTRIES:
        lines.append("… (truncated)")
    return "\n".join(lines)


def _package_json_facts(root: Path) -> str:
    path = root / "package.json"
    if not path.is_file():
        return ""
    try:
        data = json.loads(_read(path))
    except ValueError:
        return "package.json present but not valid JSON"
    if not isinstance(data, dict):
        return ""
    out = [f"name: {data.get('name', '?')}"]
    if data.get("packageManager"):
        out.append(f"packageManager: {data['packageManager']}")
    if data.get("workspaces"):
        out.append(f"workspaces: {json.dumps(data['workspaces'])[:200]}")
    scripts = data.get("scripts")
    if isinstance(scripts, dict) and scripts:
        out.append("scripts:")
        for k, v in list(scripts.items())[:30]:
            out.append(f"  {k}: {str(v)[:160]}")
    deps = sorted({*(data.get("dependencies") or {}), *(data.get("devDependencies") or {})})
    if deps:
        out.append("dependencies: " + ", ".join(deps[:40]) + (" …" if len(deps) > 40 else ""))
    lock = [f for f in ("pnpm-lock.yaml", "yarn.lock", "package-lock.json", "bun.lockb")
            if (root / f).exists()]
    if lock:
        out.append("lockfile: " + ", ".join(lock))
    return "\n".join(out)


def _pyproject_facts(root: Path) -> str:
    path = root / "pyproject.toml"
    if not path.is_file():
        return ""
    try:
        import tomllib

        data = tomllib.loads(_read(path))
    except Exception:  # noqa: BLE001 - facts are best effort
        return "pyproject.toml present but could not be parsed"
    out: list[str] = []
    proj = data.get("project") or {}
    if proj:
        out.append(f"project: {proj.get('name', '?')} {proj.get('version', '')}".strip())
        if proj.get("requires-python"):
            out.append(f"requires-python: {proj['requires-python']}")
        deps = [re.split(r"[<>=!~\[; ]", str(d), maxsplit=1)[0] for d in proj.get("dependencies", [])]
        if deps:
            out.append("dependencies: " + ", ".join(deps[:30]))
        if proj.get("scripts"):
            out.append("scripts: " + ", ".join(proj["scripts"]))
    tools = sorted((data.get("tool") or {}).keys())
    if tools:
        out.append("tools: " + ", ".join(tools))
    if data.get("build-system", {}).get("build-backend"):
        out.append(f"build-backend: {data['build-system']['build-backend']}")
    return "\n".join(out)


def _makefile_facts(root: Path) -> str:
    path = root / "Makefile"
    if not path.is_file():
        return ""
    targets: list[str] = []
    for line in _read(path, 64 * 1024).splitlines():
        m = re.match(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*)\s*:(?!=)", line)
        if m and m.group(1) not in targets and not m.group(1).startswith("."):
            targets.append(m.group(1))
    return "targets: " + ", ".join(targets[:40]) if targets else "Makefile present, no targets found"


def _ci_facts(root: Path) -> str:
    wf = root / ".github" / "workflows"
    out: list[str] = []
    if wf.is_dir():
        for p in sorted([*wf.glob("*.yml"), *wf.glob("*.yaml")])[:10]:
            text = _read(p, 32 * 1024)
            m = re.search(r"^name:\s*(.+)$", text, re.MULTILINE)
            out.append(f"{p.name}: {m.group(1).strip() if m else '(unnamed)'}")
            runs = re.findall(r"^\s*-?\s*run:\s*(.+)$", text, re.MULTILINE)
            for r in runs[:8]:
                out.append(f"    run: {r.strip()[:140]}")
    for other in (".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml"):
        if (root / other).is_file():
            out.append(f"{other} present")
    return "\n".join(out)


def _other_manifests(root: Path) -> str:
    names = ["go.mod", "Cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile",
             "composer.json", "requirements.txt", "setup.py", "setup.cfg", "tox.ini", "pytest.ini",
             "ruff.toml", "tsconfig.json", "eslint.config.js", ".eslintrc.json", "Dockerfile",
             "docker-compose.yml", "CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md", ".pre-commit-config.yaml"]
    return ", ".join(n for n in names if (root / n).exists())


def _previous_profile_text(previous: RepoProfile) -> str:
    lines = [f"status: {previous.status}"]
    if previous.base_sha:
        lines.append(f"verified at: {previous.base_branch or '?'} @ {previous.base_sha[:7]}")
    rows = ([previous.install] if previous.install else []) + [previous.commands[k] for k in profile_mod.KINDS
                                                               if k in previous.commands]
    for c in rows:
        extra = f" ({c.note})" if c.note else ""
        lines.append(f"- {c.kind}: `{c.command}` -> {c.status}" + (f", exit {c.exit_code}" if c.exit_code is not None
                                                                  else "") + extra)
        if c.status in ("fail", "error") and c.output_tail.strip():
            lines.append("  last output:\n  " + c.output_tail.strip()[-600:].replace("\n", "\n  "))
    if previous.env:
        lines.append("env names: " + ", ".join(e.name for e in previous.env))
    return "\n".join(lines)


_RUN_AND_VERIFY = (
    "## Run and verify\n\n"
    "You work in a throwaway checkout of the base branch (your working directory). Do not only read: actually "
    "run things.\n\n"
    "1. Run the install command first, then every command you will report (`test`, `lint`, `typecheck`, "
    "`build`), exactly as you will write it in the output.\n"
    "2. Iterate until each command works, or you can show it is broken on the base branch. A failing command "
    "is still a finding: report it with a `note` saying why it fails.\n"
    "3. Commands must run from the repository root, non-interactively, without watch mode.\n"
    "4. Prefer the exact commands CI runs (`.github/workflows`).\n"
    "5. Never run anything that talks to live services, deploys, or touches production data. Heed the "
    "warnings in the README and CLAUDE.md. Use the repo's test config or a harmless env value instead.\n"
    "6. Long commands: use Monitor or TaskOutput rather than sleeping. Report the rough duration in `note`.\n"
    "7. Report the names (never the values) of environment variables the commands need, in `env`.\n"
)


SAMPLE_NOTE = "verified on a sample; CI runs the full suite"

_RUN_AND_VERIFY_SAMPLE = (
    "## Run and verify\n\n"
    "You work in a throwaway checkout of the base branch (your working directory). Do not only read: actually "
    "run things. GitHub CI runs the full test suite on every pull request, so here you only show that each "
    "command still starts and works.\n\n"
    "1. Run the install command first, then `lint`, `typecheck` and `build` in full, exactly as you will write "
    "them in the output. Verify `test` on a sample only: the same command and flags with 2 or 3 test files per "
    "part (one server file, one web file), for example `cd server && ... pytest -q -n 2 tests/test_a.py "
    "tests/test_b.py`. Never run the whole test suite.{sample}\n"
    "2. Report the full test command in the output, not the sample one, and put \"" + SAMPLE_NOTE + "\" in its "
    "`note`.\n"
    "3. Iterate until each command works, or you can show it is broken on the base branch. A failing command "
    "is still a finding: report it with a `note` saying why it fails.\n"
    "4. Commands must run from the repository root, non-interactively, without watch mode.\n"
    "5. Prefer the exact commands CI runs (`.github/workflows`).\n"
    "6. Never run anything that talks to live services, deploys, or touches production data. Heed the "
    "warnings in the README and CLAUDE.md. Use the repo's test config or a harmless env value instead.\n"
    "7. Long commands: use Monitor or TaskOutput rather than sleeping. Report the rough duration in `note`.\n"
    "8. Report the names (never the values) of environment variables the commands need, in `env`.\n"
)


def _run_and_verify(ci_full: bool, sample: list[str] | None) -> str:
    if not ci_full:
        return _RUN_AND_VERIFY
    named = (" A good sample: " + ", ".join(f"`{t}`" for t in sample) + ".") if sample else ""
    return _RUN_AND_VERIFY_SAMPLE.replace("{sample}", named)


def sample_tests(root: Path, command: str, per_part: int = 2) -> list[str]:
    """A few small test files (repo-relative) per part of the test `command`, to show it starts and works without
    running the suite. The smallest files, so the sample is quick and the same on every call. [] when the command cannot
    be narrowed or no part has a test file."""
    from .runtime import targeted_tests as tt

    try:
        segments = tt._segments(command)
        files = tt._walk(root)
    except Exception:  # noqa: BLE001 - no sample means the full command runs, as before
        return []
    out: list[str] = []
    for cwd, cmd in segments:
        kind = tt._runner(cmd)
        if kind is None:
            continue
        prefix = f"{cwd}/" if cwd else ""
        exts = (".py",) if kind == "pytest" else tt._JS_EXTS
        mine = [f for f in files if f.startswith(prefix) and f.endswith(exts) and tt.is_test_file(f)
                and not tt.is_opt_in(root, f)]  # #1498: an opt-in test would run nothing
        sized: list[tuple[int, str]] = []
        for f in mine:
            try:
                sized.append(((root / f).stat().st_size, f))
            except OSError:
                continue
        out += [f for _, f in sorted(sized)[:per_part]]
    return out


def explorer_brief(
    project: Project, mode: ExploreMode = "full", previous: RepoProfile | None = None, *, ci_full: bool = False,
    sample: list[str] | None = None,
) -> "Brief":
    """System prompt = explorer agent body; prompt = cheap repo facts + task + output contract.

    `mode="verify"` re-checks the commands of `previous` (the existing profile) instead of exploring from scratch.
    `ci_full` (re-verify of a repo whose CI runs the full suite on pull requests): `test` is verified on a sample."""
    from .runtime.brief import Brief

    _, body = _split_frontmatter(_agent_text(project, EXPLORER_AGENT))
    root = project.root
    sections: list[tuple[str, str]] = [
        ("Repository", f"name: {repo_name(project)}\npath: {root}"),
        ("Top-level tree (2 levels)", "```\n" + _tree(root) + "\n```"),
        ("Notable files present", _other_manifests(root)),
        ("package.json", _package_json_facts(root)),
        ("pyproject.toml", _pyproject_facts(root)),
        ("Makefile", _makefile_facts(root)),
        ("CI workflows", _ci_facts(root)),
    ]
    readme = next((p for p in sorted(root.glob("README*")) if p.is_file()), None)
    if readme:
        text = _read(readme, _README_BYTES)
        sections.append((f"{readme.name} (first 3 KB)", text))
    facts = "\n\n".join(f"### {t}\n\n{b}" for t, b in sections if b.strip())
    has_claude_md = (root / "CLAUDE.md").is_file()
    if mode == "verify":
        prev = _previous_profile_text(previous) if previous else "(no previous profile)"
        task = (
            "## Your task: re-verify\n\n"
            "The setup files of this repository changed on the base branch, or someone asked to re-verify. "
            "The profile below describes how the repository was run before. Re-run the install and each of "
            "these commands in your working directory. Fix the ones that no longer work, add commands that "
            "now exist and drop commands that are gone. Do not rewrite `summary_md` beyond one short "
            "sentence on what changed.\n\n"
            f"### Previous profile\n\n{prev}\n\n" + _run_and_verify(ci_full and mode == "verify", sample)
        )
    else:
        task = (
            "## Your task\n\n"
            "Inspect the repository and verify and extend the facts above. Find out how it is built, "
            "run, tested and linted, and what its conventions are. Do not modify tracked files.\n\n"
            + _RUN_AND_VERIFY
        )
    contract = (
        "## Output contract\n\n"
        "Return `ExplorerOutput` as structured output:\n\n"
        "- `summary_md`: the `repo.md` every agent will read: structure, stack, how to run and test, "
        "conventions, gotchas. Under about 6 KB.\n"
        "- `stack`: short tags.\n"
        "- `install`: `{command, confidence, note}` for the dependency install, or omit when none is needed.\n"
        "- `commands`: any of `test`, `lint`, `typecheck`, `build`, each `{command, confidence, note}`; "
        "only commands you ran or have evidence for (scripts, Makefile targets, CI, tool config). Runnable from "
        "the repository root, non-interactive. Report what the repo itself configures (scripts, Makefile targets, CI, "
        "tool config), for each part of a repo with several (`cd web && npm run lint`); never invent a linter or "
        "type checker for a part that has none: mifal adds its own baseline per part.\n"
        "- `env`: environment variable names the repo needs, each `{name, purpose, required_for, secret}`. "
        "Names only, never values.\n"
        "- `setup_files`: extra repo-relative paths or globs whose change means install or the commands must be "
        "re-verified (lockfiles and manifests are already covered).\n"
        "- `conventions_md`: extra conventions (may be empty).\n"
        "- `role_notes`: short notes for `planner`, `coder`, `reviewer`.\n"
        "- `reviewers`: subset of `code`, `ui`, `ux`, `security`; skip `ui` and `ux` when there is no user "
        "interface.\n"
        + (
            "- `claude_md`: leave empty, the repository already has a CLAUDE.md.\n"
            if has_claude_md else
            "- `claude_md`: a public-safe CLAUDE.md draft for this repo (commands, layout, conventions, "
            "gotchas; no secrets, hosts or personal details).\n"
        )
        + "- `learnings`: other reusable facts (deploy notes, local gotchas); each `{title, body_md, destination, "
        "section}`, destination `memory` for anything private, `claude_md` otherwise.\n"
    )
    prompt = f"# Explore this repository\n\n## Facts gathered so far\n\n{facts}\n\n{task}\n{contract}"
    return Brief(system_prompt=body.strip(), prompt=prompt)


# --------------------------------------------------------------------------------------------
# materialize
# --------------------------------------------------------------------------------------------

_CHECK_TEMPLATE = """\
#!/usr/bin/env bash
# mifal check ({kind}): generated by the explorer for {repo}.
# Prints a JSON result on stdout: {{"status": "pass"|"fail", "summary": "...", "details": {{...}}}}
# Environment: {env} overrides the command below.

set -u

emit() {{
  # the output can be megabytes: never pass it as an argument (python3 would fail with "Argument list too long").
  # Cap it to its last 20000 bytes and hand it over in a file.
  local tmp; tmp="$(mktemp)"
  printf '%s' "$4" | tail -c 20000 > "$tmp"
  python3 - "$1" "$2" "$3" "$tmp" "${{5:-}}" <<'PY'
import json, sys
status, summary, command, path, category = sys.argv[1:6]
with open(path, "rb") as f:
    output = f.read().decode("utf-8", "replace")
result = {{
    "status": status,
    "summary": summary,
    "details": {{"command": command, "output_tail": output[-4000:]}},
}}
if category:
    result["category"] = category
print(json.dumps(result))
PY
  rm -f "$tmp"
}}

default_cmd={default_cmd}
cmd="${{{env}:-$default_cmd}}"

# mifal asks for a JUnit report (MIFAL_JUNIT_FILE) so it can tell which tests fail; pytest writes one through its env.
if [ -n "${{MIFAL_JUNIT_FILE:-}}" ] && printf '%s' "$cmd" | grep -q pytest; then
  export PYTEST_ADDOPTS="${{PYTEST_ADDOPTS:-}} --junitxml=\"$MIFAL_JUNIT_FILE\""
fi

output="$(bash -c "$cmd" 2>&1)"
code=$?

if [ "$code" -eq 0 ]; then
  emit "pass" {pass_summary} "$cmd" "$output"
elif [ "$code" -eq 127 ]; then
  emit "fail" "Command not found (is the tool installed?)" "$cmd" "$output" "environment"
else
  emit "fail" "{fail_summary} (exit code $code)" "$cmd" "$output"
fi
exit 0
"""


def check_script(kind: str, command: str, repo: str, parts: "list[PartCommand] | None" = None) -> str:
    """The JSON-emitting check script for `command` (exit code 127 sets `"category": "environment"`).

    With `parts` (`parts.plan_coverage`) a lint or typecheck script runs one command per part of the repo, in its folder
    (#797); without parts, or for a repo with one part that has a command of its own, it is the plain script."""
    if parts and parts_mod.needs_parts_script(parts, kind):
        return parts_check_script(
            kind, repo, parts_mod.rows_for_kind(parts, kind), env=_ENV_VAR[kind], pass_summary=_PASS_SUMMARY[kind],
            fail_summary=_FAIL_SUMMARY[kind], shlex_quote=shlex.quote,
        )
    return _CHECK_TEMPLATE.format(
        kind=kind,
        repo=repo.replace("\n", " "),
        env=_ENV_VAR[kind],
        default_cmd=shlex.quote(command.strip()),
        pass_summary=shlex.quote(_PASS_SUMMARY[kind]),
        fail_summary=_FAIL_SUMMARY[kind],
    )


_GENERATED_FOR_RE = re.compile(r"^# mifal check \(\w+(?:, per part)?\): generated by the explorer for (.*)\.$", re.MULTILINE)


def is_generated_script(kind: str, text: str, repo: str) -> bool:
    """`text` is a check script exactly as the explorer wrote it, in any version (a per-part script by its checksum, a plain
    one by regenerating it from its own default command). A script a person edited is not."""
    if parts_check_is_generated(text):
        return True
    cmd = profile_mod._parse_default_cmd(text)  # noqa: SLF001
    if not cmd:
        return False
    m = _GENERATED_FOR_RE.search(text)
    return text == check_script(kind, cmd, m.group(1) if m else repo)


def with_part_commands(out: ExplorerOutput, rows: "list[PartCommand]") -> ExplorerOutput:
    """`out` with a lint and a typecheck command (the parts' commands joined) for a kind the agent did not report but the
    parts cover, so that kind gets its check script and profile entry."""
    extra: dict[str, DetectedCommand] = {}
    for kind in ("lint", "typecheck"):
        if kind in out.commands or not parts_mod.needs_parts_script(rows, kind):  # type: ignore[comparison-overlap]
            continue
        mine = parts_mod.rows_for_kind(rows, kind)
        extra[kind] = DetectedCommand(
            command=" && ".join(r.command for r in mine), confidence=min((r.confidence for r in mine), key=("low", "medium", "high").index),
            note="Per part: " + ", ".join(r.part for r in mine),
        )
    return out.model_copy(update={"commands": {**out.commands, **extra}}) if extra else out


PARTS_OVERRIDE_ENV = "MIFAL_PARTS_OVERRIDE"  # the env var of the extra parts scripts (#1488); it is never set


def parts_script(kind: str, repo: str, rows: "list[PartCommand]") -> str:
    """The per-part script for exactly these rows of `kind`, also for one part (#1488: a step runs the parts its repo-wide
    check does not reach, and a part that is new in the ticket's tree). The runner skips a part whose folder is gone."""
    return parts_check_script(
        kind, repo, parts_mod.rows_for_kind(rows, kind), env=PARTS_OVERRIDE_ENV, pass_summary=_PASS_SUMMARY[kind],
        fail_summary=_FAIL_SUMMARY[kind], shlex_quote=shlex.quote,
    )


def carry_extra(rows: "list[PartCommand]", previous: "list[PartCommand]", root: Path | None = None,
                commands: "Mapping[str, Any] | None" = None) -> "list[PartCommand]":
    """`rows` (planned from the files) with the test rows mifal proved before, for a part and a command that did not change.
    With `root` and the repo-wide `commands` a row that is only the part's own manifest script (`npm test`) also gives way to
    the proved row, when no repo-wide command names the part and the proved row has that same command."""
    proved = {(r.part, r.language): r for r in previous if r.kind == "test" and r.extra and r.source == "repo"}
    own: dict[tuple[str, str], str] = {}
    if root is not None and proved:
        parts = parts_mod.detect_parts(root)
        named = parts_mod._assign(list(parts), commands or {})  # noqa: SLF001 - the same answer plan_coverage gets
        for p in parts:
            cmd = None if p.loose else parts_mod._manifest_command(p, root, "test")  # noqa: SLF001
            if cmd and (p.dir, p.language, "test") not in named:
                own[(p.dir, p.language)] = cmd
    out: list[PartCommand] = []
    for r in rows:
        old = proved.get((r.part, r.language))
        if old is not None and r.kind == "test" and (
                r.source == "none" or (r.source == "repo" and own.get((r.part, r.language)) == r.command == old.command)):
            out.append(old)
        else:
            out.append(r)
    return out


_check_script = check_script  # earlier name


def _tailored_agent(project: Project, base_file: str, slug: str, repo: str, notes: str | None) -> tuple[str, str]:
    """(new file name, text): base agent with a retitled frontmatter name and a notes section."""
    text = _agent_text(project, base_file)
    fm, body = _split_frontmatter(text)
    base_name = str(fm.get("name") or base_file.removeprefix("agent-").removesuffix(".md").title())
    base_name = re.sub(r"\s*\(.*\)$", "", base_name)
    fm = {**fm, "name": f"{base_name} ({repo})"}
    body = body.rstrip()
    body = re.sub(r"\n## Repository notes\n.*\Z", "", body, flags=re.DOTALL).rstrip()
    if notes and notes.strip():
        body += f"\n\n## Repository notes\n\n{notes.strip()}"
    front = yamlio.dump(fm, sort_keys=False, allow_unicode=True, width=1000).rstrip()
    stem = base_file.removesuffix(".md")
    return f"{stem}-{slug}.md", f"---\n{front}\n---\n\n{body.lstrip()}\n"


def _pick_file_slug(project: Project, base: str) -> str:
    """Suffix for the agent/check files of one explore run (`-widgets`, `-widgets-2`, …): never overwrites."""
    slug, n = base, 2
    while (project.agents_dir / f"agent-planner-{slug}.md").exists() or (
        project.checks_dir / f"{slug}-test.sh"
    ).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


def _pick_slug(store: WorkflowStore, base: str) -> str:
    slug, n = base, 2
    while store.exists(slug) or store.dir(slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


def _tailored_graph(
    template: WorkflowGraph,
    slug: str,
    chain: list[tuple[str, str]],
    reviewers: list[str],
    agent_files: dict[str, str],
) -> WorkflowGraph:
    """Lay out Start → Planner → Coder → checks… → reviewers (parallel) → Join → End."""
    start = next(n for n in template.nodes if n.type == "start")
    end = next(n for n in template.nodes if n.type == "end")
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    col = 0

    def x() -> int:
        return col * _COL

    def edge(src: str, dst: str, outcome: str, label: str | None = None, retries: int | None = None) -> None:
        edges.append({"id": f"e_{src[2:]}_{dst[2:]}" + ("" if outcome in ("done", "pass") else f"_{outcome}"),
                      "source": src, "target": dst, "outcome": outcome, "label": label,
                      "max_retries": retries})

    nodes.append({**start.model_dump(mode="json"), "position": {"x": x(), "y": 16},
                  "feedback_target": "n_code"})
    col += 1
    nodes.append({"id": "n_plan", "type": "agent", "name": "Planner", "position": {"x": x(), "y": 16},
                  "agent": agent_files["planner"], "model": None})
    col += 1
    nodes.append({"id": "n_code", "type": "agent", "name": "Coder", "position": {"x": x(), "y": 16},
                  "agent": agent_files["coder"], "model": None})
    edge("n_start", "n_plan", "done")
    edge("n_plan", "n_code", "done", "mifal:coding")

    prev, prev_outcome = "n_code", "done"
    for kind, _path in chain:
        col += 1
        nid = f"n_{kind}"
        nodes.append({"id": nid, "type": "check", "name": _KIND_TITLE[kind], "position": {"x": x(), "y": 0},
                      "check_kind": kind})
        edge(prev, nid, prev_outcome)
        edge(nid, "n_code", "fail", "mifal:fixing", 3)
        prev, prev_outcome = nid, "pass"

    col += 1
    n = len(reviewers)
    for i, key in enumerate(reviewers):
        _, name, nid = _REVIEWERS[key]
        y = 16 + (i - (n - 1) / 2) * 192
        nodes.append({"id": nid, "type": "agent", "name": name, "position": {"x": x(), "y": y},
                      "agent": agent_files[key], "model": None,
                      **({"paths": _REVIEWER_PATHS[key]} if key in _REVIEWER_PATHS else {})})
        edge(prev, nid, prev_outcome, "mifal:reviewing" if i == 0 else None)
        edge(nid, "n_join", "done")
    col += 1
    nodes.append({"id": "n_join", "type": "join", "name": "All reviews", "position": {"x": x(), "y": 0}})
    col += 1
    nodes.append({**end.model_dump(mode="json"), "position": {"x": x(), "y": 32}})
    edge("n_join", "n_end", "pass")
    edge("n_join", "n_code", "fail", "mifal:changes-requested", 3)

    return WorkflowGraph.model_validate({"schema_version": 1, "nodes": nodes, "edges": edges})


def _rel(project: Project, path: Path) -> str:
    return path.relative_to(project.root).as_posix()


def _write_exec(path: Path, text: str) -> None:
    atomic_write(path, text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _repo_md(out: ExplorerOutput, coverage: list[PartCommand] | None = None) -> str:
    parts = [out.summary_md.strip()]
    if out.conventions_md.strip():
        parts.append("## Conventions\n\n" + out.conventions_md.strip())
    if out.commands:
        rows = ["| Task | Command | Confidence |", "|---|---|---|"]
        for kind in ("test", "lint", "typecheck", "build"):
            c = out.commands.get(kind)  # type: ignore[call-overload]
            if c:
                rows.append(f"| {kind} | `{c.command}` | {c.confidence} |")
        parts.append("## Commands (detected)\n\n" + "\n".join(rows))
    if coverage:
        parts.append(
            "## Check coverage (per part)\n\n" + parts_mod.coverage_table_md(coverage)
            + "\n\n`repo`: the repo's own command. `baseline`: a zero-config command in the check script. `none`: not checked."
        )
    return "\n\n".join(parts) + "\n"


# --------------------------------------------------------------------------------------------
# verify (docs/repo-knowledge.md §2)
# --------------------------------------------------------------------------------------------

_OUTPUT_TAIL = 4 * 1024
_INSTALL_LOG_CAP = 256 * 1024
_EXIT_CODE_RE = re.compile(r"exit code (\d+)")
_COMMAND_KINDS = profile_mod.KINDS


def _step_run(step_dir: Path) -> RunRef | None:
    """The explore run a step folder belongs to (`.../explore/runs/<seq>/steps/<step>`)."""
    seq = step_dir.parent.parent.name
    if not seq.isdigit():
        return None
    return RunRef(ticket=EXPLORE_TICKET, seq=int(seq))


def _tail(text: str, limit: int = _OUTPUT_TAIL) -> str:
    return text[-limit:]


def plan_check_paths(project: Project, kinds: list[str], mode: ExploreMode, slug: str | None = None) -> dict[str, str]:
    """Where each kind's check script goes (relative to `.mifal/checks/`).

    verify mode: the path the existing profile already uses (overwritten in place, with history); a kind the profile
    does not know yet, and every kind in full mode, gets a fresh `<slug>-<kind>.sh` that never overwrites."""
    prev = profile_mod.load_profile(project) if mode == "verify" else None
    slug = slug or repo_slug(project)
    out: dict[str, str] = {}
    for kind in kinds:
        existing = prev.commands.get(kind) if prev else None  # type: ignore[call-overload]
        if existing and existing.check_path and existing.check_path not in profile_mod.GENERIC_CHECKS.values():
            out[kind] = existing.check_path
            continue
        base, n = slug, 2
        while (project.checks_dir / f"{base}-{kind}.sh").exists():
            base = f"{slug}-{n}"
            n += 1
        out[kind] = f"{base}-{kind}.sh"
    return out


async def run_install(
    command: str, cwd: Path, env: dict[str, str], timeout_s: int, *, keep_running: bool = True,
) -> tuple[int | None, str, str | None]:
    """(exit code, combined output, error). Own session with a `MIFAL_JOB`; at a timeout or a cancel everything of the job
    is ended (SIGTERM, up to 10 s, SIGKILL: #1482). A normal end ends it too unless `keep_running`: an install that is
    a worktree setup may start what later checks need (a database), so the default leaves it. Inside the wall of the
    step or umbrella pass that calls it (#1472: lifecycle scripts of `npm ci` are code of the repo); as it is with none."""
    from .runtime import proc_group

    w = wall.current()
    blocked_before = await asyncio.to_thread(w.blocked) if w is not None else 0
    full, job = proc_group.job_env(child_environ(env))
    try:
        proc = await asyncio.create_subprocess_exec(
            *wall.wrapped(["bash", "-c", command]), cwd=str(cwd), env=full, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
        )
    except OSError as e:
        return None, "", f"could not start install: {e}"
    assert proc.stdout is not None
    buf = bytearray()

    async def drain() -> None:
        assert proc.stdout is not None
        while chunk := await proc.stdout.read(65536):
            buf.extend(chunk)
            if len(buf) > _INSTALL_LOG_CAP:
                del buf[: len(buf) - _INSTALL_LOG_CAP]

    async def kill() -> None:
        await proc_group.end_async(proc, job)
        await wait_exited(proc)

    reader = asyncio.create_task(drain())
    error: str | None = None
    try:
        try:
            await asyncio.wait_for(wait_exited(proc), timeout=timeout_s)
        except asyncio.TimeoutError:
            error = f"timeout after {timeout_s}s"
            await kill()
        try:
            await asyncio.wait_for(asyncio.shield(reader), timeout=5)
        except asyncio.TimeoutError:  # a leftover child still holds the pipe
            await kill()
        if not keep_running and error is None:
            await proc_group.end_async(proc, job)
    except asyncio.CancelledError:
        await asyncio.shield(kill())
        raise
    finally:
        if not reader.done():
            reader.cancel()
    text = buf.decode("utf-8", errors="replace")
    if proc.returncode != 0 or error:
        line = await wall.note_after(w, blocked_before, True)  # "blocked on purpose" (or the generic line) after a failure
        if line:
            text = f"{text.rstrip()}\n{line}\n"
    return proc.returncode, text, error


@dataclass
class SlotConfig:
    """The machine-wide check slots of the verify step (the same ones the Run tests step takes)."""

    directory: Path | None
    limit: int
    on_wait: Callable[[str], None] | None = None
    on_acquired: Callable[[float], None] | None = None
    #: `on_queue(ahead)` while a command waits for a slot (the live queue of the run page); `None` once it holds one
    on_queue: Callable[[int | None], None] | None = None


async def verify(
    project: Project, out: ExplorerOutput, worktree: Path, ports: "Ports", env: dict[str, str], step_dir: Path,
    timeout_s: int, *, mode: ExploreMode = "full", test_sample: list[str] | None = None,
    quarantined: list[str] | None = None, slots: "SlotConfig | None" = None,
    done: dict[str, VerifiedCommand] | None = None, on_result: Callable[[list[VerifiedCommand]], None] | None = None,
) -> list[VerifiedCommand]:
    """Run the install command, then every detected command through the *exact* check script `materialize` will
    write (rendered into `step_dir/scripts/`). Returns one `VerifiedCommand` per command (install first); also
    written to `step_dir/verify.json`. Pass `mode="verify"` so check paths match what a verify-mode materialize writes.

    A failed install skips the commands (`status="skipped"`). Never raises for command failures.

    `test_sample` (CI runs the full suite): the `test` check runs with `MIFAL_TEST_CMD` narrowed to these files, and its
    note says so; the reported command stays the full one. `slots`: the machine-wide check slots, taken by every
    command but lint and typecheck. `done`: results of an interrupted earlier attempt (kind -> result) that are kept
    instead of run again; `on_result(results)` is called after each command so the caller can save the progress."""
    from .runtime.ports import CheckRequest
    from .runtime import targeted_tests as tt

    from .runtime.redact import Redactor, allowed_values

    env_redactor = Redactor(extra_values=allowed_values({k: v for k, v in env.items() if not k.startswith("MIFAL_")}))  # #1482: mifal's own marks are not secrets

    def redact(text: str) -> str:
        return profile_mod.redact_text(project, env_redactor.text(text))

    results: list[VerifiedCommand] = []
    install_ok = True
    done = done or {}

    def progress() -> None:
        if on_result is not None:
            on_result(list(results))

    if out.install and out.install.command.strip() and (d := done.get("install")) is not None:
        results.append(d)
        install_ok = d.status == "pass"
    elif out.install and out.install.command.strip():
        started = time.monotonic()
        code, output, error = await run_install(out.install.command.strip(), worktree, env, timeout_s)
        output = redact(output)
        atomic_write(step_dir / "install.log", output)
        install_ok = code == 0 and error is None
        results.append(VerifiedCommand(
            kind="install", command=out.install.command.strip(), exit_code=code,
            status="pass" if install_ok else ("error" if code is None or error else "fail"),
            duration_ms=int((time.monotonic() - started) * 1000), output_tail=_tail(output.strip()),
            confidence=out.install.confidence, note=out.install.note or (error or ""),
        ))
        progress()

    repo = repo_name(project)
    coverage = parts_mod.plan_coverage(worktree, out.commands)
    out = with_part_commands(out, coverage)
    kinds = [k for k in _COMMAND_KINDS if (c := out.commands.get(k)) and c.command.strip()]  # type: ignore[call-overload]
    paths = plan_check_paths(project, kinds, mode, _pick_file_slug(project, repo_slug(project)) if mode == "full" else None)
    scripts = step_dir / "scripts"
    for kind in kinds:
        det = out.commands[kind]  # type: ignore[index]
        command = det.command.strip()
        rel = paths[kind]
        base = VerifiedCommand(kind=kind, command=command, check_path=rel, confidence=det.confidence, note=det.note)  # type: ignore[arg-type]
        if not install_ok:
            results.append(base.model_copy(update={"status": "skipped", "note": det.note or "Skipped: install failed"}))
            continue
        if (d := done.get(kind)) is not None and d.status in ("pass", "fail") and d.command == command:
            results.append(d.model_copy(update={"check_path": rel}))  # finished before the restart
            progress()
            continue
        check_env = dict(env)
        if kind == "test" and test_sample:
            narrowed = tt.build_commands(command, test_sample, quarantined or [], root=worktree)
            if narrowed:
                check_env["MIFAL_TEST_CMD"] = tt.join_commands(narrowed)
                note = det.note.replace(SAMPLE_NOTE, "").strip(" ;·.")
                sampled = f"verified on {len(test_sample)} test files; CI runs the full suite"
                base = base.model_copy(update={"note": f"{note} · {sampled}" if note else sampled})
        script = scripts / Path(rel).name
        atomic_write(script, check_script(kind, command, repo, coverage))
        if parts_mod.needs_parts_script(coverage, kind):
            check_env["MIFAL_COVERAGE_PROBE"] = "1"  # count what the baseline finds on this commit, never fail on it
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        check_dir = step_dir / "checks" / kind
        check_dir.mkdir(parents=True, exist_ok=True)
        request = CheckRequest(
            script=script, cwd=worktree, step_dir=check_dir, timeout_s=timeout_s, env=check_env)
        if slots is not None:
            request.slots_dir, request.max_parallel = slots.directory, slots.limit
            request.use_slot = kind not in UNSLOTTED_KINDS
            request.on_wait = (lambda k=kind: slots.on_wait(k)) if slots.on_wait else None
            request.on_acquired = slots.on_acquired
            request.on_queue = slots.on_queue
        res = await ports.checks.run(request)
        if kind == "test" and "MIFAL_TEST_CMD" in check_env and test_outcome.check_ran_nothing(res):
            # #1498: the sample ran no test (pytest's exit code 5): run the full command once, and drop "verified on N files"
            check_env.pop("MIFAL_TEST_CMD")
            base = base.model_copy(update={"note": base.note.split(" · verified on ")[0] if " · verified on " in base.note
                                           else ("" if base.note.startswith("verified on ") else base.note)})
            res = await ports.checks.run(request)
        m = _EXIT_CODE_RE.search(res.summary)
        exit_code = int(m.group(1)) if m else (127 if res.category == "environment" else res.exit_code)
        if res.status == "pass":
            exit_code, status = 0, "pass"
        else:
            status = "error" if res.error else "fail"
        output = redact(str(res.details.get("output_tail") or res.error or res.summary))
        results.append(base.model_copy(update={
            "status": status, "exit_code": exit_code, "duration_ms": res.duration_ms or None,
            "output_tail": _tail(output.strip()), "parts_result": _parts_result(res.details.get("parts")),
        }))
        progress()

    atomic_write(step_dir / "verify.json", json.dumps([r.model_dump(mode="json") for r in results], indent=2) + "\n")
    return results


def _parts_result(raw: object) -> list[PartResult]:
    out: list[PartResult] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            out.append(PartResult.model_validate({k: v for k, v in item.items() if k in PartResult.model_fields}))
        except (ValueError, AttributeError):
            continue
    return out


def profile_status(results: list[VerifiedCommand]) -> str:
    """`verified` / `partial` / `failed` from verify results (§1)."""
    install = next((r for r in results if r.kind == "install"), None)
    cmds = [r for r in results if r.kind != "install"]
    if install is not None and install.status != "pass":
        return "failed"
    passed = [r for r in cmds if r.status == "pass"]
    if not passed:
        return "failed"
    return "verified" if len(passed) == len(cmds) else "partial"


# --------------------------------------------------------------------------------------------
# materialize
# --------------------------------------------------------------------------------------------


def _build_profile(
    project: Project, out: ExplorerOutput, paths: dict[str, str], verified: list[VerifiedCommand] | None,
    step_dir: Path, base_branch: str | None, base_sha: str | None, git: "Git | None",
    coverage: list[PartCommand] | None = None, previous: RepoProfile | None = None,
) -> RepoProfile:
    by_kind = {v.kind: v for v in (verified or [])}
    commands: dict[Any, VerifiedCommand] = {}
    for kind, rel in paths.items():
        det = out.commands[kind]  # type: ignore[index]
        v = by_kind.get(kind)
        commands[kind] = (v or VerifiedCommand(
            kind=kind, command=det.command.strip(), confidence=det.confidence, note=det.note,  # type: ignore[arg-type]
        )).model_copy(update={"check_path": rel})
    install = by_kind.get("install")
    if install is None and out.install and out.install.command.strip():
        install = VerifiedCommand(kind="install", command=out.install.command.strip(),
                                  confidence=out.install.confidence, note=out.install.note)
    status = profile_status(verified) if verified is not None else "unverified"
    # the verified list is authoritative for statuses; commands it did not cover stay unverified
    prof = RepoProfile(
        status=status,  # type: ignore[arg-type]
        verified_at=iso(datetime.now(timezone.utc)) if verified is not None else None,
        base_branch=base_branch, base_sha=base_sha, install=install, commands=commands, env=list(out.env),
    )
    prof.setup_files = profile_mod.setup_globs(RepoProfile(status="unverified", setup_files=list(out.setup_files)))
    ref = base_sha or (f"origin/{base_branch}" if base_branch else None)
    if git is not None and ref:
        try:
            prof.setup_fingerprint = profile_mod.setup_fingerprint(git, ref, prof.setup_files)
        except Exception as exc:  # noqa: BLE001 - an unknown ref leaves the fingerprint unknown
            log.warning("could not fingerprint setup files at %s: %s", ref, exc)
    run = _step_run(step_dir)
    if run is not None:
        prof.explore_run = run
    prof.parts = list(coverage or [])
    if previous is not None:  # what the owner has not answered yet, and what they dismissed, stays
        prof.pending_check_updates = list(previous.pending_check_updates)
        prof.coverage_notice = previous.coverage_notice
    profile_mod.set_coverage_notice(prof, parts_mod.coverage_notes(prof.parts))
    return prof


CLAUDE_MD_PROPOSAL_TITLE = "CLAUDE.md proposal"
_CLAUDE_MD_PROPOSAL_INTRO = (
    "Proposed CLAUDE.md (turn its parts into notes; set team: true for the parts that belong in CLAUDE.md)"
)
_MAX_LEARNINGS = 10
_CLAUDE_MD_MAX = 24000


def _knowledge(
    out: ExplorerOutput, step_dir: Path, vault: Vault | None, repo: str | None, redactor: Redactor | None,
) -> list[str]:
    """Raw brain entries (redacted) for the CLAUDE.md draft and the learnings; the ids written. With no vault or repo
    the output is logged and dropped: [] (the caller wakes the librarian)."""
    if not (out.claude_md.strip() or out.learnings):
        return []
    if vault is None or not repo:
        log.info("dropping the explorer knowledge: no brain for this repo")
        return []
    ids: list[str] = []
    try:
        run = _step_run(step_dir)
        origin = f"explorer run {run.seq}" if run is not None else "explorer run"
        if out.claude_md.strip():
            body = f"{_CLAUDE_MD_PROPOSAL_INTRO}\n\n{out.claude_md.strip()[:_CLAUDE_MD_MAX]}\n\nSource: {origin}"
            ids.append(vault.write_raw("inbox", CLAUDE_MD_PROPOSAL_TITLE, body, repo=repo, redactor=redactor, extra={"origin": "repo"}).id)
        for d in list(out.learnings)[:_MAX_LEARNINGS]:
            if not d.title.strip() or not d.body_md.strip():
                continue
            where = f"destination: {d.destination}" + (f", section: {d.section}" if d.section else "")
            body = f"{d.body_md.strip()}\n\n({where})\n\nSource: {origin}"
            ids.append(vault.write_raw("inbox", d.title.strip()[:120], body, repo=repo, redactor=redactor, extra={"origin": "repo"}).id)
    except Exception as exc:  # noqa: BLE001 - knowledge must never fail an explore
        log.warning("could not write the explorer knowledge: %s", exc)
    return ids


def materialize(
    project: Project, out: ExplorerOutput, engine: Engine, step_dir: Path, *, mode: ExploreMode = "full",
    verified: list[VerifiedCommand] | None = None, base_branch: str | None = None, base_sha: str | None = None,
    git: "Git | None" = None, brain: tuple[Vault, str, Redactor] | None = None,
) -> ExploreResult:
    """Write everything described in docs/repo-knowledge.md §2 (and docs/phase2.md §9).

    Always: `context/profile.json` (fingerprinted when `git` and a base are given), the check scripts and the
    raw brain entries (`brain` = vault, repo, redactor; None drops them). In verify mode the profile's scripts are overwritten in place (old copies in
    `.mifal/checks/.history/`) and nothing else is written. In full mode also `context/repo.md`, tailored agents
    and a new INACTIVE workflow `explored` (deduped) with check nodes by `check_kind`; nothing is ever activated."""
    store = WorkflowStore(project)
    repo = repo_name(project)
    slug = _pick_file_slug(project, repo_slug(project))
    written: list[Path] = []
    previous = profile_mod.load_profile(project)
    coverage = parts_mod.plan_coverage(project.root, out.commands)
    if previous is not None:
        coverage = carry_extra(coverage, previous.parts, project.root, out.commands)  # a test command mifal proved stays until the part changes (#1488)
    out = with_part_commands(out, coverage)

    # 1. context/repo.md (full explore only; explicit explore: overwrite)
    if mode == "full":
        repo_md = project.mifal_dir / "context" / "repo.md"
        atomic_write(repo_md, _repo_md(out, coverage))
        written.append(repo_md)

    # 2. check scripts (+ history in place)
    kinds = [k for k in _COMMAND_KINDS if (c := out.commands.get(k)) and c.command.strip()]  # type: ignore[call-overload]
    paths = plan_check_paths(project, kinds, mode, slug if mode == "full" else None)
    kept: list[tuple[str, str, str, str]] = []  # (kind, path, old text, new text): scripts the owner edited
    for kind in kinds:
        text = check_script(kind, out.commands[kind].command, repo, coverage)  # type: ignore[index]
        target = project.checks_dir / paths[kind]
        if parts_mod.needs_parts_script(coverage, kind) and target.is_file():
            old = target.read_text(encoding="utf-8", errors="replace")
            if old != text and not is_generated_script(kind, old, repo):
                kept.append((kind, paths[kind], old, text))  # an edited script is kept; the new text is offered
                continue
        profile_mod.write_check_script(project, paths[kind], text)
        written.append(target)
    with Session(engine) as session:
        scan_checks(project, session)

    # 3. profile
    prof = _build_profile(project, out, paths, verified, step_dir, base_branch, base_sha, git, coverage, previous)
    for kind, rel, old, text in kept:
        profile_mod.queue_check_update(project, prof, kind, rel, old, text)
    for rel in [p for k, p in paths.items() if not any(x[1] == p for x in kept)]:
        profile_mod.drop_check_update(project, prof, rel)
    profile_mod.save_profile(project, prof)
    written.append(profile_mod.profile_path(project))

    # 4. knowledge items
    vault, brain_repo, redactor = brain if brain is not None else (None, None, None)
    knowledge_items = _knowledge(out, step_dir, vault, brain_repo, redactor)

    wf_id: str | None = None
    chain = [(k, paths[k]) for k in _CHAIN_KINDS if k in paths]
    reviewers = [r for r in _REVIEWERS if r in out.reviewers] or ["code"]
    if mode == "full":
        # 5. tailored agents
        notes = out.role_notes
        agent_files: dict[str, str] = {}
        plan: list[tuple[str, str, str | None]] = [
            ("planner", "agent-planner.md", notes.get("planner")),
            ("coder", "agent-coder.md", notes.get("coder")),
            *((r, _REVIEWERS[r][0], notes.get("reviewer")) for r in reviewers),
        ]
        for key, base, note in plan:
            fname, text = _tailored_agent(project, base, slug, repo, note)
            path = project.agents_dir / fname
            atomic_write(path, text)
            agent_files[key] = fname
            written.append(path)

        # 6. workflow: inactive, the tailored graph is v1
        wf_id = _pick_slug(store, "explored")
        template = load_template("dev", {})
        assert template is not None
        tailored = _tailored_graph(template, slug, chain, reviewers, agent_files)
        meta = WorkflowMeta(
            id=wf_id, name=f"Explored ({repo})"[:80], description="Suggested by the explorer", type="dev",
            created_at=iso(datetime.now(timezone.utc)),
        )
        store.create(meta, tailored, note="Suggested by the explorer")
        written.append(store.dir(wf_id) / "workflow.yaml")
        written.append(store.dir(wf_id) / "versions" / "v1.yaml")

    # 7. the explore worktree is no longer needed
    if git is not None:
        with contextlib.suppress(Exception):
            git.remove_worktree(RuntimePaths(project).worktree(EXPLORE_TICKET))

    files = [_rel(project, p) for p in written]
    _write_summary(step_dir, out, repo, wf_id, files, chain, reviewers, prof, mode)
    return ExploreResult(workflow_id=wf_id, files=files, profile_status=prof.status, knowledge_items=knowledge_items)


def _write_summary(step_dir: Path, out: ExplorerOutput, repo: str, wf_id: str | None, files: list[str],
                   chain: list[tuple[str, str]], reviewers: list[str], prof: RepoProfile, mode: ExploreMode) -> None:
    lines = [f"# {'Verified' if mode == 'verify' else 'Explored'} {repo}", ""]
    if wf_id:
        lines += [f"Created the workflow **{wf_id}** (not activated).", ""]
    lines += [f"**Profile:** {prof.status}", ""]
    if out.stack:
        lines += [f"**Stack:** {', '.join(out.stack)}", ""]
    rows = ([prof.install] if prof.install else []) + [prof.commands[k] for k in _COMMAND_KINDS if k in prof.commands]
    if rows:
        lines += ["## Commands", ""]
        for c in rows:
            lines.append(f"- **{c.kind}**: `{c.command}` ({c.status}, {c.confidence} confidence)")
        lines.append("")
    if prof.parts:
        lines += ["## Check coverage", "", parts_mod.coverage_table_md(prof.parts), ""]
        if prof.coverage_notice and not prof.coverage_notice.dismissed:
            lines += [f"- {n}" for n in prof.coverage_notice.notes] + [""]
    if wf_id:
        flow = ["Planner", "Coder", *(_KIND_TITLE[k] for k, _ in chain), f"{len(reviewers)} review(s)", "Done"]
        lines += ["## Workflow", "", " → ".join(flow), ""]
    lines += ["## Files written", "", *(f"- `{f}`" for f in files), ""]
    atomic_write(step_dir / "output.md", "\n".join(lines))
