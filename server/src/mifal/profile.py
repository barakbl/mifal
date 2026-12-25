"""Repo profile: how a repo installs and runs its checks, verified on the base commit (docs/repo-knowledge.md §1, §3).

"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import shlex
import stat
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlmodel import Session, select

from .checks import scan_checks
from .config import Project
from .db import Check
from .runtime.paths import slugify
from .schemas import (
    CheckKind, CheckSource, CoverageNotice, PartCommand, PendingCheckUpdate, RepoProfile, RuntimeLimits, VerifiedCommand,
    WorkflowGraph,
)
from .util import atomic_write, utc_now_iso

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Callable

    from sqlalchemy import Engine

    from .runtime.ports import Git
    from .workflows import WorkflowStore

PROFILE_FILE = "profile.json"  # under .mifal/context/
MIGRATION_MARKER = "phase6"  # .mifal/.migrations/phase6
GENERIC_CHECKS: dict[str, str] = {"test": "run-tests.sh", "lint": "lint.sh"}
DEFAULT_SETUP_GLOBS: tuple[str, ...] = (
    "uv.lock", "poetry.lock", "requirements*.txt", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb",
    "Cargo.lock", "go.sum", "Gemfile.lock", "pyproject.toml", "**/pyproject.toml", "package.json", "Cargo.toml",
    "go.mod", "Makefile", "Dockerfile", ".github/workflows/*", ".tool-versions", ".python-version", ".nvmrc",
)
#: sha256 of every previously shipped seed `run-tests.sh` / `lint.sh` (migration replaces unmodified copies)
OLD_SEED_HASHES: dict[str, set[str]] = {
    # the seeds shipped through phase 5 (before runner detection and the `environment` category)
    "run-tests.sh": {"feb81637c867e2645380012895de1f28b48c10ccba7427a88baa56721a47b471",
                      "bc88d93deacdfc4c3aaff4af0b9e0f2d86843b46723ed4a5f3232a6101ecae86"},
    "lint.sh": {"baecc26c7f311e351360018aaa847af5dcca726829b72d9d4af40acc75d51a40"},
}
KINDS: tuple[str, ...] = ("test", "lint", "typecheck", "build")
REBIND_NOTE = "Checks follow the repo profile"
MANAGER_MARKER = "manager"  # .mifal/.migrations/manager (#413): the board manager is switched on once, for mifal itself
MANAGER_REPO = "barakbl/mifal"
CI_NODE_MARKER = "ci-node"  # .mifal/.migrations/ci-node (#393): the GitHub CI step was added once; a removed one stays removed
CI_NODE_NOTE = "Added the GitHub CI step"
CONTRACT_NODE_MARKER = "contract-node"  # .mifal/.migrations/contract-node (#624): the Contract tests step was added once
CONTRACT_NODE_NOTE = "Added the Contract tests step"
NET_NODES_MARKER = "net-nodes"  # .mifal/.migrations/net-nodes (#693): the Net first and Safety net check steps were added once
NET_NODES_NOTE = "Added the Net first and Safety net check steps"

CHECK_PARTS_MARKER = "check-parts"  # .mifal/.migrations/check-parts (#797): lint and typecheck scripts cover every part once
UPDATES_DIR = "check-updates"  # under .mifal/context/: the new text of a check script the owner edited

log = logging.getLogger("mifal.profile")


@dataclass(frozen=True)
class ResolvedCheck:
    check: Check | None  # None: no script for this kind (the step is skipped)
    source: CheckSource | None
    kind: CheckKind | None = None


def profile_path(project: Project) -> Path:
    return project.mifal_dir / "context" / PROFILE_FILE


def load_profile(project: Project) -> RepoProfile | None:
    """The repo's profile, fresh from disk; None when missing or invalid."""
    try:
        return RepoProfile.model_validate_json(profile_path(project).read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationError):
        return None


def _allowed_values(project: Project) -> list[str]:
    try:
        from .envvars import allowed_env

        from .runtime.redact import allowed_values

        return allowed_values(allowed_env(project))
    except Exception:  # noqa: BLE001 - redaction must never stop a save
        return []


def _redact_obj(obj: Any, values: list[str]) -> Any:
    from .runtime.redact import default_redactor

    def one(s: str) -> str:
        for v in values:
            s = s.replace(v, "«redacted»")
        return default_redactor().text(s)

    if isinstance(obj, str):
        return one(obj)
    if isinstance(obj, dict):
        return {k: _redact_obj(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact_obj(v, values) for v in obj]
    return obj


def redact_text(project: Project, text: str) -> str:
    """`text` with secret shapes and the values of the repo's allowed env vars redacted."""
    out: str = _redact_obj(text, _allowed_values(project))
    return out


def save_profile(project: Project, profile: RepoProfile) -> None:
    """Atomic write of profile.json (allowed env values redacted)."""
    data = _redact_obj(profile.model_dump(mode="json"), _allowed_values(project))
    atomic_write(profile_path(project), json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def fingerprint(entries: list[tuple[str, str]]) -> str:
    """sha256 hex over sorted (path, blob sha) pairs; "" for no entries is NOT used: empty input hashes too."""
    h = hashlib.sha256()
    for path, sha in sorted(entries):
        h.update(f"{path}\0{sha}\n".encode())
    return h.hexdigest()


def setup_globs(profile: RepoProfile | None) -> list[str]:
    """DEFAULT_SETUP_GLOBS ∪ profile.setup_files, de-duplicated, order kept."""
    out: list[str] = []
    for g in (*DEFAULT_SETUP_GLOBS, *(profile.setup_files if profile else ())):
        if g and g not in out:
            out.append(g)
    return out


def setup_fingerprint(git: Git, ref: str, globs: list[str]) -> str:
    """`fingerprint(git.ls_tree(ref, globs))`. Raises GitError for an unknown ref."""
    return fingerprint(git.ls_tree(ref, globs))


#: lockfiles: a change of their versions never changes how the repo installs, tests or builds
LOCKFILE_NAMES: frozenset[str] = frozenset({
    "uv.lock", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb", "Cargo.lock", "go.sum",
    "Gemfile.lock",
})
CI_ONLY_NOTE = "Setup changed (CI flags only): no re-verify needed"


def is_ci_or_lock_file(path: str) -> bool:
    return path.startswith(".github/workflows/") or path.rsplit("/", 1)[-1] in LOCKFILE_NAMES


def setup_change_is_ci_only(git: Git, old_ref: str | None, new_ref: str, globs: list[str]) -> bool:
    """True when the setup files that differ between `old_ref` and `new_ref` are all CI workflow files or lockfiles
    (and at least one differs): the profile's commands do not change with them (#404). False for anything unknown."""
    if not old_ref:
        return False
    try:
        old = dict(git.ls_tree(old_ref, globs))
        new = dict(git.ls_tree(new_ref, globs))
    except Exception:  # noqa: BLE001 - unknown refs: re-verify
        return False
    changed = [p for p in {*old, *new} if old.get(p) != new.get(p)]
    return bool(changed) and all(is_ci_or_lock_file(p) for p in changed)


def script_hash(path: Path) -> str:
    """sha256 hex of a check script's bytes ("" when unreadable)."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _clamp(v: float, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, v)))


def bash_timeouts(profile: RepoProfile | None, limits: RuntimeLimits) -> tuple[int, int]:
    """(BASH_DEFAULT_TIMEOUT_MS, BASH_MAX_TIMEOUT_MS), §1."""
    durations = [
        c.duration_ms for c in ([profile.install] if profile and profile.install else [])
        + (list(profile.commands.values()) if profile else []) if c.duration_ms
    ]
    default_ms = _clamp(1.5 * max(durations) + 60_000, 120_000, 1_200_000) if durations else 300_000
    return default_ms, _clamp(limits.agent_timeout_s * 1000, 600_000, 3_600_000)


#: #1329: a foreground command of a role that runs tests gets at least this long before the shell tool moves it
TEST_ROLE_BASH_MS = 600_000
TEST_ROLES = ("coder", "repairer")


def role_bash_default(default_ms: int, max_ms: int, role: str | None) -> int:
    """BASH_DEFAULT_TIMEOUT_MS for a role: the Coder and Repair get at least `TEST_ROLE_BASH_MS`, never above the max."""
    if role in TEST_ROLES:
        return min(max(default_ms, TEST_ROLE_BASH_MS), max_ms)
    return default_ms


def infer_kind(path: str) -> CheckKind | None:
    """The check kind a script path stands for (`run-tests.sh` → test, `*-lint.sh` → lint, …), else None."""
    name = Path(path).name
    for kind, generic in GENERIC_CHECKS.items():
        if name == generic:
            return kind  # type: ignore[return-value]
    m = re.search(r"(?:^|-)(test|lint|typecheck|build)\.sh$", name)
    return m.group(1) if m else None  # type: ignore[return-value]


def resolve_check(project: Project, session: Session, kind: CheckKind) -> ResolvedCheck:
    """profile.commands[kind].check_path → its Check row (scan_checks first); else the generic seed for test/lint
    when present on disk; else ResolvedCheck(None, None, kind)."""
    rows = {c.path: c for c in scan_checks(project, session)}
    prof = load_profile(project)
    cmd = prof.commands.get(kind) if prof else None
    if cmd and cmd.check_path:
        row = rows.get(cmd.check_path)
        if row is not None and not row.missing:
            return ResolvedCheck(row, "profile", kind)
    generic = GENERIC_CHECKS.get(kind)
    row = rows.get(generic) if generic else None
    if row is not None and not row.missing:
        return ResolvedCheck(row, "generic", kind)
    return ResolvedCheck(None, None, kind)


def _minimal_profile() -> RepoProfile:
    return RepoProfile(status="unverified")


def _history_copy(project: Project, rel: str) -> Path | None:
    """Copy `.mifal/checks/<rel>` to `.mifal/checks/.history/<rel>.<n>`; None when the file does not exist."""
    src = project.checks_dir / rel
    if not src.is_file():
        return None
    hist = project.checks_dir / ".history"
    dest_dir = (hist / rel).parent
    dest_dir.mkdir(parents=True, exist_ok=True)
    n = 1
    while (hist / f"{rel}.{n}").exists():
        n += 1
    dest = hist / f"{rel}.{n}"
    dest.write_bytes(src.read_bytes())
    return dest


def write_check_script(project: Project, rel: str, text: str) -> None:
    """Write an executable check script, keeping the previous content as `.history/<rel>.<n>`."""
    path = project.checks_dir / rel
    if path.is_file() and path.read_text(encoding="utf-8", errors="replace") != text:
        _history_copy(project, rel)
    atomic_write(path, text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def apply_check_fix(
    project: Project, session: Session, kind: CheckKind | None, check_path: str | None, command: str,
    source: CheckSource | None, repo: str,
) -> tuple[str, str]:
    """Write the repaired check command (§6). Returns (check path written, unified diff old → new script).

    profile/pinned script: overwrite in place (old copy in .mifal/checks/.history/<path>.<n>);
    generic (or None): write `<slug>-<kind>.sh` and set profile.commands[kind] (status unverified) — creates a
    minimal `unverified` profile when none exists. Never edits the generic seed itself."""
    from .explorer import check_script

    command = command.strip()
    kind = kind or (infer_kind(check_path) if check_path else None) or "test"
    generic_names = set(GENERIC_CHECKS.values())
    in_place = source in ("profile", "pinned") and bool(check_path) and check_path not in generic_names
    old_text = ""
    if check_path and (project.checks_dir / check_path).is_file():
        old_text = (project.checks_dir / check_path).read_text(encoding="utf-8", errors="replace")
    if in_place:
        assert check_path is not None
        rel = check_path
    else:
        slug = slugify(repo, 40).strip("-") or "repo"
        rel, n = f"{slug}-{kind}.sh", 2
        while (project.checks_dir / rel).exists():
            rel = f"{slug}-{kind}-{n}.sh"
            n += 1
    new_text = check_script(kind, command, repo)
    write_check_script(project, rel, new_text)
    diff = "".join(difflib.unified_diff(
        old_text.splitlines(keepends=True), new_text.splitlines(keepends=True),
        fromfile=f"a/{check_path}" if old_text else "/dev/null", tofile=f"b/{rel}",
    ))
    prof = load_profile(project) or _minimal_profile()
    prev = prof.commands.get(kind)
    prof.commands[kind] = VerifiedCommand(
        kind=kind, command=command, status="unverified", check_path=rel,
        confidence=prev.confidence if prev else "medium", note="Repaired by mifal; not verified yet",
    )
    save_profile(project, prof)
    scan_checks(project, session)
    return rel, diff


def set_install(project: Project, command: str) -> None:
    """Set/replace profile.install (status unverified), creating a minimal unverified profile when none exists."""
    prof = load_profile(project) or _minimal_profile()
    prev = prof.install
    prof.install = VerifiedCommand(
        kind="install", command=command.strip(), status="unverified",
        confidence=prev.confidence if prev else "medium", note="Repaired by mifal; not verified yet",
    )
    save_profile(project, prof)


# --------------------------------------------------------------------------------------------
# migration
# --------------------------------------------------------------------------------------------

_DEFAULT_CMD_RE = re.compile(r"^default_cmd=(.*)$", re.MULTILINE)
_EXPLORER_SCRIPT_RE = re.compile(r"^(?P<slug>.+)-(?P<kind>test|lint|typecheck|build)\.sh$")


def _seed_text(name: str) -> str | None:
    try:
        return (resources.files("mifal") / "seeds" / "checks" / name).read_text(encoding="utf-8")
    except OSError:
        return None


def _parse_default_cmd(text: str) -> str | None:
    m = _DEFAULT_CMD_RE.search(text)
    if not m:
        return None
    try:
        parts = shlex.split(m.group(1))
    except ValueError:
        return None
    return parts[0] if parts and parts[0].strip() else None


def _refresh_seeds(project: Project) -> list[str]:
    notes: list[str] = []
    for name in GENERIC_CHECKS.values():
        path = project.checks_dir / name
        new = _seed_text(name)
        if new is None or not path.is_file():
            continue
        h = script_hash(path)
        if h in OLD_SEED_HASHES.get(name, set()) and h != hashlib.sha256(new.encode()).hexdigest():
            atomic_write(path, new)
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            notes.append(f"Updated checks/{name} (detects uv, poetry, pnpm, yarn and npm)")
    return notes


def _bootstrap_profile(project: Project) -> list[str]:
    if load_profile(project) is not None or not project.checks_dir.is_dir():
        return []
    best: dict[str, tuple[float, str, str]] = {}  # kind -> (mtime, path, command)
    for p in project.checks_dir.glob("*.sh"):
        m = _EXPLORER_SCRIPT_RE.match(p.name)
        if not m or p.name in GENERIC_CHECKS.values():
            continue
        try:
            command = _parse_default_cmd(p.read_text(encoding="utf-8", errors="replace"))
            mtime = p.stat().st_mtime
        except OSError:
            continue
        kind = m.group("kind")
        if command and (kind not in best or mtime > best[kind][0]):
            best[kind] = (mtime, p.name, command)
    if not best:
        return []
    prof = _minimal_profile()
    for kind, (_, rel, command) in best.items():
        prof.commands[kind] = VerifiedCommand(  # type: ignore[index]
            kind=kind, command=command, status="unverified", check_path=rel,  # type: ignore[arg-type]
            note="From an earlier explore; not verified",
        )
    save_profile(project, prof)
    return ["Created an unverified repo profile from " + ", ".join(sorted(v[1] for v in best.values()))]


def _rebind(graph: WorkflowGraph, path_by_id: dict[int, str]) -> tuple[WorkflowGraph, list[str]]:
    data = graph.model_copy(deep=True)
    changed: list[str] = []
    for node in data.nodes:
        if node.type != "check" or node.check_kind is not None or node.check_id is None:  # type: ignore[union-attr]
            continue
        path = path_by_id.get(node.check_id)  # type: ignore[union-attr]
        kind = infer_kind(path) if path else None
        if kind is None:
            continue
        node.check_kind = kind  # type: ignore[union-attr]
        node.check_id = None  # type: ignore[union-attr]
        changed.append(f'"{node.name}" → {kind}')
    return data, changed


def _rebind_workflows(project: Project, store: WorkflowStore, engine: Engine) -> list[str]:
    with Session(engine) as session:
        scan_checks(project, session)
        path_by_id = {c.id: c.path for c in session.exec(select(Check)).all() if c.id is not None}
    notes: list[str] = []
    for wf_id in store.ids():
        try:
            meta = store.meta(wf_id)
            base = store.active(wf_id) if meta.active_version else None
            base = base or store.latest(wf_id)
            if base is None:
                continue
            graph, changed = _rebind(base.graph, path_by_id)
            if not changed:
                continue
            draft = store.draft(wf_id)
            new = store.publish(wf_id, graph, note=REBIND_NOTE)  # publishing clears the editor draft: keep it
            if draft is not None:
                store.put_draft(wf_id, draft[0])
            was_active = meta.active_version == base.version
            if was_active:
                store.set_active(wf_id, new.version)
            notes.append(
                f"{meta.name}: v{new.version} {'(active) ' if was_active else ''}checks follow the repo profile "
                f"({'; '.join(changed)})"
            )
        except Exception as exc:  # noqa: BLE001 - one broken workflow must not block the others
            log.warning("phase6 migration: could not rebind %s: %s", wf_id, exc)
    return notes


def migrate_phase6(project: Project, store: WorkflowStore, engine: Engine) -> list[str]:
    """Idempotent (marker): refresh unmodified generic seeds, bootstrap an unverified profile from explorer scripts,
    rebind pinned check nodes to `check_kind` as new workflow versions (§3). Returns human change lines."""
    marker = project.mifal_dir / ".migrations" / MIGRATION_MARKER
    if marker.exists():
        return []
    notes = [*_refresh_seeds(project), *_bootstrap_profile(project), *_rebind_workflows(project, store, engine)]
    marker.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(marker.parent / ".gitignore", "*\n")
    atomic_write(marker, utc_now_iso() + "\n")
    return notes


def has_pr_ci(root: Path) -> bool:
    """The repo has a GitHub workflow file that runs on `pull_request` (one place for the rule: the `ci` step of the dev
    workflow, the seeded default workflow and `RunExecutor._ci_covers_tests` all ask it)."""
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return False
    for f in sorted((*wf_dir.glob("*.yml"), *wf_dir.glob("*.yaml"))):
        try:
            if "pull_request" in f.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


#: Commands that mean a workflow runs the repo's tests (a lint-only workflow has none of them).
TEST_RUNNER_RE = re.compile(
    r"pytest|unittest|\bnpm\s+(?:run\s+)?test|\byarn\s+(?:run\s+)?test|\bpnpm\s+(?:run\s+)?test|vitest|\bjest\b"
    r"|go\s+test|cargo\s+(?:nextest|test)|make\s+test|mvn\s+(?:\S+\s+)*test|gradlew?\s+(?:\S+\s+)*test|\brspec\b"
    r"|phpunit|playwright\s+test|\btox\b|\bnox\b|\bbundle\s+exec\s+rake\s+test|dotnet\s+test",
    re.IGNORECASE,
)


def has_test_ci(root: Path) -> bool:
    """A `pull_request` workflow file that also runs a known test runner (`has_pr_ci` alone is true for a lint-only
    workflow). The `tests_in` default and the refusal of a manual `tests_in: ci` ask it."""
    wf_dir = root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return False
    for f in sorted((*wf_dir.glob("*.yml"), *wf_dir.glob("*.yaml"))):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "pull_request" in text and TEST_RUNNER_RE.search(text):
            return True
    return False


def migrate_ci_node(project: Project, store: WorkflowStore) -> list[str]:
    """A repo with CI on pull requests gets the "GitHub CI" step in its dev workflows as a new version (#393). Only a
    graph with the dev template's shape changes (`templates.add_ci_node`); drafts and old versions stay as they are. Runs
    until a workflow was changed, then never again (a person who removes the step keeps it removed)."""
    marker = project.mifal_dir / ".migrations" / CI_NODE_MARKER
    if marker.exists() or not has_pr_ci(project.root):
        return []
    from .templates import add_ci_node

    notes: list[str] = []
    for wf_id in store.ids():
        try:
            meta = store.meta(wf_id)
            base = store.active(wf_id) if meta.active_version else None
            base = base or store.latest(wf_id)
            if base is None:
                continue
            graph = add_ci_node(base.graph)
            if graph is None:
                continue
            draft = store.draft(wf_id)
            new = store.publish(wf_id, graph, note=CI_NODE_NOTE)  # publishing clears the editor draft: keep it
            if draft is not None:
                store.put_draft(wf_id, draft[0])
            was_active = meta.active_version == base.version
            if was_active:
                store.set_active(wf_id, new.version)
            notes.append(f"{meta.name}: v{new.version} {'(active) ' if was_active else ''}waits for GitHub CI before Done")
        except Exception as exc:  # noqa: BLE001 - one broken workflow must not block the others
            log.warning("ci node migration: could not change %s: %s", wf_id, exc)
    if notes:
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(marker.parent / ".gitignore", "*\n")
        atomic_write(marker, utc_now_iso() + "\n")
    return notes


SPEC_NODE_NOTE = "Added the Spec review step (#940)"


def workflows_without_spec_review(store: WorkflowStore, ids: list[str]) -> list[str]:
    """The workflows among `ids` whose active version (else the latest) has no node running `agent-spec.md` (#940)."""
    from .runtime.spec_review import has_spec_review

    out: list[str] = []
    for wf_id in ids:
        try:
            base = store.active(wf_id) or store.latest(wf_id)
        except Exception as exc:  # noqa: BLE001 - one broken workflow must not hide the others
            log.warning("spec review check: could not read %s: %s", wf_id, exc)
            continue
        if base is not None and not has_spec_review(base.graph):
            out.append(wf_id)
    return out


def add_spec_review(project: Project, store: WorkflowStore, wf_id: str) -> tuple[int, bool]:
    """Add the Spec review step to the workflow as a new version (active when the base was; the editor draft is kept).
    `(version, changed)`; `changed` is False when the step is there already. `ValueError` for a graph that has not the
    dev template's shape (`templates.add_spec_node`). The agent file is written when the repo has none."""
    from .initialize import write_missing_seed_agents
    from .templates import add_spec_node

    meta = store.meta(wf_id)
    base = store.active(wf_id) if meta.active_version else None
    base = base or store.latest(wf_id)
    if base is None:
        raise ValueError(f"workflow {wf_id} has no version")
    graph = add_spec_node(base.graph)
    if graph is None:
        from .runtime.spec_review import has_spec_review

        if has_spec_review(base.graph):
            return base.version, False
        raise ValueError("this workflow is not shaped like the dev template (no Run tests step wired to an All reviews join)")
    write_missing_seed_agents(project)
    draft = store.draft(wf_id)
    new = store.publish(wf_id, graph, note=SPEC_NODE_NOTE)  # publishing clears the editor draft: keep it
    if draft is not None:
        store.put_draft(wf_id, draft[0])
    if meta.active_version == base.version:
        store.set_active(wf_id, new.version)
    return new.version, True


def migrate_contract_node(project: Project, store: WorkflowStore) -> list[str]:
    """Dev workflows get the "Contract tests" step after Run tests as a new version (#624), as `migrate_ci_node` does for
    CI: only a graph with the dev template's shape changes (`templates.add_contract_node`); drafts and old versions stay.
    Runs until a workflow was changed, then never again (a person who removes the step keeps it removed)."""
    marker = project.mifal_dir / ".migrations" / CONTRACT_NODE_MARKER
    if marker.exists():
        return []
    from .templates import add_contract_node

    notes: list[str] = []
    for wf_id in store.ids():
        try:
            meta = store.meta(wf_id)
            base = store.active(wf_id) if meta.active_version else None
            base = base or store.latest(wf_id)
            if base is None:
                continue
            graph = add_contract_node(base.graph)
            if graph is None:
                continue
            draft = store.draft(wf_id)
            new = store.publish(wf_id, graph, note=CONTRACT_NODE_NOTE)  # publishing clears the editor draft: keep it
            if draft is not None:
                store.put_draft(wf_id, draft[0])
            was_active = meta.active_version == base.version
            if was_active:
                store.set_active(wf_id, new.version)
            notes.append(f"{meta.name}: v{new.version} {'(active) ' if was_active else ''}checks the API contract before the reviewers")
        except Exception as exc:  # noqa: BLE001 - one broken workflow must not block the others
            log.warning("contract node migration: could not change %s: %s", wf_id, exc)
    if notes:
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(marker.parent / ".gitignore", "*\n")
        atomic_write(marker, utc_now_iso() + "\n")
    return notes


def add_net_nodes_to_workflows(project: Project, store: WorkflowStore, errors: list[str] | None = None) -> list[str]:
    """Publish the "Net first" and "Safety net check" steps into every dev-shaped workflow that lacks them (a new version;
    the editor draft stays; the version is re-activated only if its base was active). Returns one note per changed
    workflow. No marker: `migrate_net_nodes` guards the one-time run, the final report's action calls this directly.
    A workflow that fails is logged and skipped; with `errors` given, its id and message are appended there too."""
    from .templates import add_net_nodes

    notes: list[str] = []
    for wf_id in store.ids():
        try:
            meta = store.meta(wf_id)
            base = store.active(wf_id) if meta.active_version else None
            base = base or store.latest(wf_id)
            if base is None:
                continue
            graph = add_net_nodes(base.graph)
            if graph is None:
                continue
            draft = store.draft(wf_id)
            new = store.publish(wf_id, graph, note=NET_NODES_NOTE)  # publishing clears the editor draft: keep it
            if draft is not None:
                store.put_draft(wf_id, draft[0])
            was_active = meta.active_version == base.version
            if was_active:
                store.set_active(wf_id, new.version)
            notes.append(f"{meta.name}: v{new.version} {'(active) ' if was_active else ''}checks the safety net")
        except Exception as exc:  # noqa: BLE001 - one broken workflow must not block the others
            log.warning("net nodes migration: could not change %s: %s", wf_id, exc)
            if errors is not None:
                errors.append(f"{wf_id}: {exc}")
    return notes


def migrate_net_nodes(project: Project, store: WorkflowStore) -> list[str]:
    """Dev workflows get the "Net first" and "Safety net check" steps as a new version (#693), as `migrate_contract_node`
    does: only a graph with the dev template's shape changes (`templates.add_net_nodes`); drafts and old versions stay.
    Runs until a workflow was changed, then never again (a person who removes the steps keeps them removed). The steps
    skip themselves in a repo with no safety net, so the change is harmless there."""
    marker = project.mifal_dir / ".migrations" / NET_NODES_MARKER
    if marker.exists():
        return []
    notes = add_net_nodes_to_workflows(project, store)
    if notes:
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(marker.parent / ".gitignore", "*\n")
        atomic_write(marker, utc_now_iso() + "\n")
    return notes


def migrate_manager(project: Project) -> list[str]:
    """The board manager is off for every repo except mifal itself (`barakbl/mifal`), where this sets
    `runtime.manager.enabled: true` (#413). Runs once per repo (the marker is written either way), so a person who turns
    it off keeps it off; an explicit `enabled` (on or off) is never overwritten."""
    marker = project.mifal_dir / ".migrations" / MANAGER_MARKER
    if marker.exists():
        return []
    from .settings import load_repo_settings, save_repo_settings
    from .vcs.git import GitCli

    notes: list[str] = []
    settings = load_repo_settings(project)
    slug = settings.repo or GitCli(project.root).origin_repo()
    if slug and slug.lower() == MANAGER_REPO and settings.manager.enabled is None:
        manager = settings.manager.model_copy(update={"enabled": True})
        save_repo_settings(project, settings.model_copy(update={"manager": manager}))
        notes.append("the board manager is on (docs/manager.md)")
    marker.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(marker.parent / ".gitignore", "*\n")
    atomic_write(marker, utc_now_iso() + "\n")
    return notes


# --------------------------------------------------------------------------------------------
# per-part checks (#797): regenerated scripts, owner edits kept as pending updates
# --------------------------------------------------------------------------------------------


def _update_file(project: Project, rel: str) -> Path:
    return project.mifal_dir / "context" / UPDATES_DIR / rel.replace("/", "__")


def queue_check_update(project: Project, prof: RepoProfile, kind: str, rel: str, old_text: str, new_text: str) -> None:
    """Keep the owner's edited script `rel` as it is; park the new generated text and its diff on `prof` (the caller
    saves the profile). Replaces an earlier pending update of the same script."""
    f = _update_file(project, rel)
    atomic_write(f, new_text)
    diff = "".join(difflib.unified_diff(
        old_text.splitlines(keepends=True), new_text.splitlines(keepends=True), fromfile=f"a/{rel}", tofile=f"b/{rel}",
    ))
    entry = PendingCheckUpdate(id=rel, path=rel, kind=kind, new_text_path=f.relative_to(project.root).as_posix(), diff=diff)
    prof.pending_check_updates = [e for e in prof.pending_check_updates if e.path != rel] + [entry]


def drop_check_update(project: Project, prof: RepoProfile, rel: str) -> None:
    prof.pending_check_updates = [e for e in prof.pending_check_updates if e.path != rel]
    _update_file(project, rel).unlink(missing_ok=True)


def accept_check_update(project: Project, session: Session, update_id: str) -> bool:
    """Write the parked text over the owner's script (the old one stays in `.history/`). False when there is no such update."""
    prof = load_profile(project)
    entry = next((e for e in prof.pending_check_updates if e.id == update_id), None) if prof else None
    if prof is None or entry is None:
        return False
    try:
        text = _update_file(project, entry.path).read_text(encoding="utf-8")
    except OSError:  # the parked file is gone: forget the entry so it does not stay stuck
        drop_check_update(project, prof, entry.path)
        save_profile(project, prof)
        return False
    write_check_script(project, entry.path, text)
    drop_check_update(project, prof, entry.path)
    save_profile(project, prof)
    scan_checks(project, session)
    return True


def dismiss_check_update(project: Project, update_id: str) -> bool:
    """Forget a pending update; the owner's script stays as it is."""
    prof = load_profile(project)
    entry = next((e for e in prof.pending_check_updates if e.id == update_id), None) if prof else None
    if prof is None or entry is None:
        return False
    drop_check_update(project, prof, entry.path)
    save_profile(project, prof)
    return True


def set_coverage_notice(prof: RepoProfile, notes: list[str]) -> None:
    """The one Inbox notice about parts with no linter or tests. The same notes again keep the owner's dismissal; changed
    notes make a new notice."""
    if not notes:
        prof.coverage_notice = None
        return
    nid = "coverage-" + hashlib.sha1("\n".join(notes).encode()).hexdigest()[:10]  # noqa: S324 - an id, not a secret
    if prof.coverage_notice is not None and prof.coverage_notice.id == nid:
        return
    prof.coverage_notice = CoverageNotice(id=nid, notes=notes)


def dismiss_coverage_notice(project: Project) -> bool:
    prof = load_profile(project)
    if prof is None or prof.coverage_notice is None:
        return False
    prof.coverage_notice = prof.coverage_notice.model_copy(update={"dismissed": True})
    save_profile(project, prof)
    return True


def migrate_check_parts(project: Project) -> list[str]:
    """Once (marker `check-parts`): the lint and typecheck scripts of the profile are regenerated with the per-part
    coverage. A script the explorer wrote and nobody edited is replaced (old copy in `.history/`); an edited one is kept
    and the new text waits as a pending update (an Inbox item). No agent run: the parts come from the files on disk."""
    marker = project.mifal_dir / ".migrations" / CHECK_PARTS_MARKER
    if marker.exists():
        return []
    notes: list[str] = []
    prof = load_profile(project)
    if prof is not None:
        try:
            notes = _regenerate_parts(project, prof)
        except Exception:  # noqa: BLE001 - a failed migration must not stop the runtime; it is tried again at the next start
            log.exception("check parts migration failed")
            return []
    marker.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(marker.parent / ".gitignore", "*\n")
    atomic_write(marker, utc_now_iso() + "\n")
    return notes


def _without_folders(command: str, gone: set[str]) -> str:
    """`command` without the segments that run in a folder that is gone (a command with none left is "")."""
    from . import parts as parts_mod

    segs = parts_mod.split_command(command)
    if not any(cwd in gone for cwd, _ in segs):
        return command
    return " && ".join(seg if cwd == "." else f"(cd {shlex.quote(cwd)} && {seg})" for cwd, seg in segs if cwd not in gone)


#: the script offered for an edited check no part has any more: it must still print a result, or the check runner fails the step
_NO_PART_SCRIPT = (
    "#!/usr/bin/env bash\n# no part has this check any more\n"
    "echo '{\"status\":\"pass\",\"summary\":\"skipped: no part has this check\",\"details\":{\"skipped\":true}}'\n"
)


def _join_rows(rows: "list[PartCommand]") -> str:
    """One command line for the rows, each run in its own folder (`(cd go && go vet ./...) && uvx ruff check server`)."""
    from . import parts as parts_mod

    return " && ".join(r.command if (d := parts_mod.run_dir(r)) == "." else f"(cd {shlex.quote(d)} && {r.command})" for r in rows)


def _regenerate_parts(project: Project, prof: RepoProfile, rows: "list[PartCommand] | None" = None) -> list[str]:
    """The lint and typecheck scripts for `rows` (default: the parts of the checkout, planned from the profile's commands).
    A script the explorer wrote is replaced, an edited one is kept and the new text offered. A part that is gone leaves
    the scripts and the command strings; a kind with no part left loses its script (the old text stays in `.history/`)."""
    from . import parts as parts_mod
    from .explorer import check_script, is_generated_script, repo_name
    from .schemas import DetectedCommand

    commands = {
        k: DetectedCommand(command=c.command, confidence=c.confidence)
        for k, c in prof.commands.items() if c.command.strip()
    }
    if rows is None:
        rows = parts_mod.plan_coverage(project.root, commands)
    gone = {r.part for r in prof.parts if r.part != "."} - {r.part for r in rows}
    repo = repo_name(project)
    notes: list[str] = []
    for kind in ("lint", "typecheck"):
        cmd = prof.commands.get(kind)
        mine = parts_mod.rows_for_kind(rows, kind)
        if cmd is None and mine and parts_mod.needs_parts_script(rows, kind) and prof.parts:
            cmd = _new_kind_command(project, prof, kind, mine, repo)  # a part brought a kind the repo had no script for
            notes.append(f"{cmd.check_path}: a new {kind} check for the parts of the repo")
        if cmd is None or not cmd.check_path or cmd.check_path in GENERIC_CHECKS.values():
            continue
        path = project.checks_dir / cmd.check_path
        if not path.is_file():
            continue
        old = path.read_text(encoding="utf-8", errors="replace")
        if not mine and any(r.kind == kind and r.source != "none" for r in prof.parts):
            _history_copy(project, cmd.check_path)  # no part has this check any more: the script and the command go
            if is_generated_script(kind, old, repo):
                path.unlink(missing_ok=True)
                drop_check_update(project, prof, cmd.check_path)
                del prof.commands[kind]
                notes.append(f"{cmd.check_path}: no part has a {kind} check any more, removed")
            else:
                queue_check_update(project, prof, kind, cmd.check_path, old, _NO_PART_SCRIPT)
                notes.append(f"{cmd.check_path}: edited by hand, kept; no part has this check any more")
            continue
        command = _without_folders(cmd.command, gone)
        if not command.strip():  # every segment ran in a folder that is gone: the parts that are left name the command
            command = _join_rows(mine)
        if command != cmd.command:
            prof.commands[kind] = cmd.model_copy(update={"command": command})
        if not parts_mod.needs_parts_script(rows, kind) and command == cmd.command and not gone:
            continue
        new = check_script(kind, command, repo, rows)
        if old == new:
            continue
        if is_generated_script(kind, old, repo):
            write_check_script(project, cmd.check_path, new)
            drop_check_update(project, prof, cmd.check_path)
            notes.append(f"{cmd.check_path}: the {kind} check covers every part of the repo")
        else:
            queue_check_update(project, prof, kind, cmd.check_path, old, new)
            notes.append(f"{cmd.check_path}: edited by hand, kept; the per-part version waits to be accepted")
    prof.parts = rows
    set_coverage_notice(prof, parts_mod.coverage_notes(rows))
    save_profile(project, prof)
    return notes


def _new_kind_command(project: Project, prof: RepoProfile, kind: str, mine: "list[PartCommand]", repo: str) -> VerifiedCommand:
    """A per-part script for a kind the profile had none for; the profile entry points at it (unverified)."""
    from .explorer import check_script

    slug = slugify(repo, 40).strip("-") or "repo"
    rel, n = f"{slug}-{kind}.sh", 2
    while (project.checks_dir / rel).exists():
        rel = f"{slug}-{kind}-{n}.sh"
        n += 1
    command = _join_rows(mine)
    write_check_script(project, rel, check_script(kind, command, repo, mine))
    cmd = VerifiedCommand(kind=kind, command=command, status="unverified", check_path=rel, confidence="medium",
                          note="Per part: " + ", ".join(r.part for r in mine))  # type: ignore[arg-type]
    prof.commands[kind] = cmd  # type: ignore[index]
    return cmd


def sync_parts(
    project: Project, tree: Path, *, branch: str = "", sha: str = "", branch_alive: "Callable[[str], bool] | None" = None,
) -> "tuple[list[PartCommand], list[str]] | None":
    """Compare the parts of `tree` with `profile.parts` (files only: no command, no model) and bring the profile and its lint
    and typecheck scripts up to date (#1488). Returns (the rows now, notes), or None when there is no profile to update.

    `branch` set (a run delivered it): only parts that are new are added, marked as that branch's. Without it (the base moved)
    the tree is the authority: parts that are gone are dropped, and the rows of a part still pending are kept while its branch
    exists (`branch_alive`). `sha` (the base commit of the tree) is remembered as `parts_sha`."""
    from . import part_checks
    from . import parts as parts_mod

    prof = load_profile(project)
    if prof is None or not prof.parts:  # never explored (or before parts existed): the explore plans them
        return None
    commands = {k: c for k, c in prof.commands.items() if c.command.strip()}
    from .schemas import DetectedCommand

    det = {k: DetectedCommand(command=c.command, confidence=c.confidence) for k, c in commands.items()}
    rows = part_checks.refresh_rows(prof.parts, tree, det, branch=branch, keep_removed=bool(branch))
    if not branch:
        here = {(p.dir, p.language) for p in parts_mod.detect_parts(tree)}
        alive = branch_alive or (lambda _b: False)
        keys = {(r.part, r.language) for r in rows}
        rows = [r.model_copy(update={"pending_branch": ""}) if r.pending_branch and (r.part, r.language) in here else r for r in rows]
        rows += [r for r in prof.parts if r.pending_branch and (r.part, r.language) not in keys and alive(r.pending_branch)]
    if part_checks.same_rows(rows, prof.parts):
        if sha and not branch and prof.parts_sha != sha:
            save_profile(project, prof.model_copy(update={"parts_sha": sha}))
        return rows, []
    notes = _regenerate_parts(project, prof, rows)
    if sha and not branch:
        prof = load_profile(project) or prof
        save_profile(project, prof.model_copy(update={"parts_sha": sha}))
    return rows, notes


def record_trial(project: Project, part: str, language: str, command: str | None, note: str) -> None:
    """The result of trying a part's usual test command once: with a `command` the test row becomes mifal's own (`extra`), else
    it stays without tests and its note says why."""
    prof = load_profile(project)
    if prof is None:
        return
    rows: list[PartCommand] = []
    for r in prof.parts:
        if r.kind == "test" and r.part == part and r.language == language:
            r = r.model_copy(update={"command": command or "", "source": "repo" if command else "none", "extra": bool(command),
                                     "confidence": "medium", "note": note})
        rows.append(r)
    prof.parts = rows
    from . import parts as parts_mod
    set_coverage_notice(prof, parts_mod.coverage_notes(rows))
    save_profile(project, prof)
