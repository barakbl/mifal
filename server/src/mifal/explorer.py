"""Explorer: the brief for the read-only explorer agent and `materialize` (docs/phase2.md §9).

`materialize` turns an `ExplorerOutput` into files under `.mifal/`: `context/repo.md`, JSON-emitting
check scripts, tailored agent copies and a new *inactive* workflow. It never activates anything.
"""

from __future__ import annotations

import json
import re
import shlex
import stat
import subprocess
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from sqlalchemy import Engine
from sqlmodel import Session

from .agents import parse_frontmatter
from .checks import scan_checks
from .config import Project
from .runtime.paths import slugify
from .schemas import (
    ExploreResult,
    ExplorerOutput,
    WorkflowGraph,
    WorkflowMeta,
)
from .templates import load_template
from .util import atomic_write, iso
from .workflows import WorkflowStore

if TYPE_CHECKING:  # pragma: no cover
    from .runtime.brief import Brief

EXPLORER_AGENT = "agent-explorer.md"

_FRONTMATTER_SPLIT = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_SKIP_DIRS = {".git", "node_modules", ".venv", ".mifal", "__pycache__", ".pytest_cache", "dist",
              "build", ".next", "target", ".idea", ".vscode", ".mypy_cache", ".ruff_cache"}
_TREE_MAX_ENTRIES = 160
_README_BYTES = 3 * 1024

# check kinds in factory order; build is written but not wired into the draft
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
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                           timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def repo_name(project: Project) -> str:
    """Repository name from the git origin URL, else the project folder name."""
    url = _git(project.root, "remote", "get-url", "origin")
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


def explorer_brief(project: Project) -> "Brief":
    """System prompt = explorer agent body; prompt = cheap repo facts + task + output contract."""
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
    prompt = (
        "# Explore this repository\n\n"
        "## Facts gathered so far\n\n"
        f"{facts}\n\n"
        "## Your task\n\n"
        "Inspect the repository (read-only) and verify and extend the facts above. Find out how it is built, "
        "run, tested and linted, and what its conventions are. Do not modify files.\n\n"
        "## Output contract\n\n"
        "Return `ExplorerOutput` as structured output:\n\n"
        "- `summary_md`: the `repo.md` every agent will read: structure, stack, how to run and test, "
        "conventions, gotchas. Under about 6 KB.\n"
        "- `stack`: short tags.\n"
        "- `commands`: any of `test`, `lint`, `typecheck`, `build`, each `{command, confidence}`; "
        "only commands you have evidence for (scripts, Makefile targets, CI, tool config). Runnable from the "
        "repository root, non-interactive.\n"
        "- `conventions_md`: extra conventions (may be empty).\n"
        "- `role_notes`: short notes for `planner`, `coder`, `reviewer`.\n"
        "- `reviewers`: subset of `code`, `ui`, `ux`, `security`; skip `ui` and `ux` when there is no user "
        "interface.\n"
    )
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
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import json, sys
status, summary, command, output = sys.argv[1:5]
print(json.dumps({{
    "status": status,
    "summary": summary,
    "details": {{"command": command, "output_tail": output[-4000:]}},
}}))
PY
}}

default_cmd={default_cmd}
cmd="${{{env}:-$default_cmd}}"

output="$(bash -c "$cmd" 2>&1)"
code=$?

if [ "$code" -eq 0 ]; then
  emit "pass" {pass_summary} "$cmd" "$output"
elif [ "$code" -eq 127 ]; then
  emit "fail" "Command not found (is the tool installed?)" "$cmd" "$output"
else
  emit "fail" "{fail_summary} (exit code $code)" "$cmd" "$output"
fi
exit 0
"""


def _check_script(kind: str, command: str, repo: str) -> str:
    return _CHECK_TEMPLATE.format(
        kind=kind,
        repo=repo.replace("\n", " "),
        env=_ENV_VAR[kind],
        default_cmd=shlex.quote(command.strip()),
        pass_summary=shlex.quote(_PASS_SUMMARY[kind]),
        fail_summary=_FAIL_SUMMARY[kind],
    )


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
    front = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True, width=1000).rstrip()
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
    check_ids: dict[str, int | None],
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
    for kind, path in chain:
        col += 1
        nid = f"n_{kind}"
        nodes.append({"id": nid, "type": "check", "name": _KIND_TITLE[kind], "position": {"x": x(), "y": 0},
                      "check_id": check_ids.get(path)})
        edge(prev, nid, prev_outcome)
        edge(nid, "n_code", "fail", "mifal:fixing", 3)
        prev, prev_outcome = nid, "pass"

    col += 1
    n = len(reviewers)
    for i, key in enumerate(reviewers):
        _, name, nid = _REVIEWERS[key]
        y = 16 + (i - (n - 1) / 2) * 192
        nodes.append({"id": nid, "type": "agent", "name": name, "position": {"x": x(), "y": y},
                      "agent": agent_files[key], "model": None})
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


def _repo_md(out: ExplorerOutput) -> str:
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
    return "\n\n".join(parts) + "\n"


def materialize(project: Project, out: ExplorerOutput, engine: Engine, step_dir: Path) -> ExploreResult:
    """Write everything described in docs/phase2.md §9. The suggested flow becomes a new INACTIVE workflow
    (`explored`, deduped) with the tailored graph as v1; nothing is ever activated."""
    store = WorkflowStore(project)
    repo = repo_name(project)
    slug = _pick_file_slug(project, repo_slug(project))
    wf_id = _pick_slug(store, "explored")
    written: list[Path] = []

    # 1. context/repo.md (explicit explore: overwrite)
    repo_md = project.mifal_dir / "context" / "repo.md"
    atomic_write(repo_md, _repo_md(out))
    written.append(repo_md)

    # 2. check scripts
    check_paths: dict[str, str] = {}
    for kind in ("test", "lint", "typecheck", "build"):
        cmd = out.commands.get(kind)  # type: ignore[call-overload]
        if not cmd or not cmd.command.strip():
            continue
        rel = f"{slug}-{kind}.sh"
        _write_exec(project.checks_dir / rel, _check_script(kind, cmd.command, repo))
        check_paths[kind] = rel
        written.append(project.checks_dir / rel)
    with Session(engine) as session:
        rows = scan_checks(project, session)
        check_ids: dict[str, int | None] = {c.path: c.id for c in rows}

    # 3. tailored agents
    notes = out.role_notes
    reviewers = [r for r in _REVIEWERS if r in out.reviewers] or ["code"]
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

    # 4. workflow: inactive, the tailored graph is v1
    template = load_template("dev", {p: i for p, i in check_ids.items() if i is not None})
    assert template is not None
    chain = [(k, check_paths[k]) for k in _CHAIN_KINDS if k in check_paths]
    tailored = _tailored_graph(template, slug, check_ids, chain, reviewers, agent_files)
    meta = WorkflowMeta(
        id=wf_id, name=f"Explored ({repo})"[:80], description="Suggested by the explorer", type="dev",
        created_at=iso(datetime.now(timezone.utc)),
    )
    store.create(meta, tailored, note="Suggested by the explorer")
    written.append(store.dir(wf_id) / "workflow.yaml")
    written.append(store.dir(wf_id) / "versions" / "v1.yaml")

    files = [_rel(project, p) for p in written]
    _write_summary(step_dir, out, repo, wf_id, files, chain, reviewers)
    return ExploreResult(workflow_id=wf_id, files=files)


def _write_summary(step_dir: Path, out: ExplorerOutput, repo: str, slug: str, files: list[str],
                   chain: list[tuple[str, str]], reviewers: list[str]) -> None:
    lines = [f"# Explored {repo}", "", f"Created the workflow **{slug}** (not activated).", ""]
    if out.stack:
        lines += [f"**Stack:** {', '.join(out.stack)}", ""]
    if out.commands:
        lines += ["## Detected commands", ""]
        for kind in ("test", "lint", "typecheck", "build"):
            c = out.commands.get(kind)  # type: ignore[call-overload]
            if c:
                lines.append(f"- **{kind}**: `{c.command}` ({c.confidence} confidence)")
        lines.append("")
    flow = ["Planner", "Coder", *(_KIND_TITLE[k] for k, _ in chain), f"{len(reviewers)} review(s)", "Done"]
    lines += [
        "## Workflow",
        "",
        " → ".join(flow),
        "",
        "## Files written",
        "",
        *(f"- `{f}`" for f in files),
        "",
    ]
    atomic_write(step_dir / "output.md", "\n".join(lines))
