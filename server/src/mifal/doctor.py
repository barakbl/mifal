"""Health check ("doctor"): is this machine ready to run workflows? (docs/phase2.md §10, §13)

Never makes paid calls. Every subprocess has a timeout. Under `MIFAL_FAKE=1` (or the finer-grained
`MIFAL_FAKE_GITHUB` / `MIFAL_FAKE_AGENT`) the faked parts report "ok (fake)".
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import pwd
import shutil
import subprocess
import time
from pathlib import Path
from typing import Literal, Protocol

from sqlalchemy import Engine

from .config import Project
from .db import create_tables, make_engine
from .github.gh import gh_auth_login, gh_version
from .github.transport import TRANSPORT_ENV
from .graph import validate_for_activation
from .schemas import DoctorCheck, DoctorReport
from . import merge_tests_default
from .settings import load_repo_settings, load_settings
from .vcs.git import GitCli, git_version
from .workflows import WorkflowInvalid, WorkflowNotFound, WorkflowStore

Status = Literal["ok", "warn", "error"]

#: env vars that mean Claude can authenticate without a stored login
_CLAUDE_ENV_AUTH = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_AUTH_TOKEN")
_CLAUDE_ENV_PROVIDERS = ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")
_CLI_FALLBACKS = (
    "~/.npm-global/bin/claude", "/usr/local/bin/claude", "~/.local/bin/claude",
    "~/node_modules/.bin/claude", "~/.yarn/bin/claude", "~/.claude/local/claude",
)
_SUBPROCESS_TIMEOUT_S = 15


class DoctorRuntime(Protocol):
    """What the doctor reads from the engine (None = engine disabled)."""

    def active_workflows(self) -> list: ...


def _fake_github() -> bool:
    return bool(os.environ.get("MIFAL_FAKE") or os.environ.get("MIFAL_FAKE_GITHUB"))


def _fake_agent() -> bool:
    return bool(os.environ.get("MIFAL_FAKE") or os.environ.get("MIFAL_FAKE_AGENT"))


def _check(id: str, label: str, status: Status, detail: str, fix: str | None = None) -> DoctorCheck:
    return DoctorCheck(id=id, label=label, status=status, detail=detail, fix=fix)


def _check_git(project: Project) -> list[DoctorCheck]:
    version = git_version()
    if version is None:
        return [_check("git", "Git", "error", "git is not installed or not on PATH.", "brew install git")]
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"], cwd=project.root, capture_output=True, text=True,
            timeout=_SUBPROCESS_TIMEOUT_S,
        ).stdout.strip() == "true"
    except (OSError, subprocess.TimeoutExpired):
        inside = False
    if not inside:
        return [_check("git", "Git", "error", f"git {version} is installed, but {project.root} is not a git repository.", "git init")]
    return [_check("git", "Git", "ok", f"git {version}; project is a git repository.")]


def _check_git_installed() -> DoctorCheck:
    version = git_version()
    if version is None:
        return _check("git", "Git", "error", "git is not installed or not on PATH.", "brew install git")
    return _check("git", "Git", "ok", f"git {version}")


def _check_tailscale() -> list[DoctorCheck]:
    """Only when the `tailscale_serve` setting is on: can `tailscale serve` work, and where is mifal reachable."""
    from . import tailscale
    from .home import load_global_settings, open_home

    try:
        if not load_global_settings(open_home()).tailscale_serve:
            return []
    except Exception:  # an unreadable home is reported by the other checks
        return []
    try:
        node = tailscale.Tailscale().status()
    except tailscale.TailscaleError as exc:
        return [_check("tailscale", "Tailscale", "warn", f"Serving on the tailnet is on, but {exc}.", "mifal tailscale status")]
    return [_check("tailscale", "Tailscale", "ok", f"mifal is on the tailnet at {tailscale.url_for(node)}")]


def _check_repo(project: Project) -> DoctorCheck:
    configured = load_settings(project).repo
    if configured:
        return _check("repo", "GitHub repository", "ok", f"{configured} (from settings).")
    origin = GitCli(project.root).origin_repo() if shutil.which("git") else None
    if origin:
        return _check("repo", "GitHub repository", "ok", f"{origin} (from the origin remote).")
    if _fake_github():
        return _check("repo", "GitHub repository", "ok", "ok (fake)")
    return _check(
        "repo", "GitHub repository", "error",
        "No GitHub remote named origin and no repository set in settings.",
        "git remote add origin git@github.com:OWNER/NAME.git",
    )


def _check_gh() -> list[DoctorCheck]:
    if _fake_github():
        return [
            _check("gh", "GitHub CLI", "ok", "ok (fake)"),
            _check("gh_auth", "GitHub login", "ok", "ok (fake)"),
            _check("github_transport", "GitHub transport", "ok", "ok (fake)"),
        ]
    version = gh_version()
    if version is None:
        return [
            _check("gh", "GitHub CLI", "error", "The GitHub CLI (gh) is not installed.", "brew install gh"),
            _check("gh_auth", "GitHub login", "error", "Needs the GitHub CLI (gh).", "brew install gh && gh auth login"),
            _check("github_transport", "GitHub transport", "error", "Needs the GitHub CLI (gh).", "brew install gh"),
        ]
    ok, _login, detail = gh_auth_login()
    transport_status = "ok"
    if os.environ.get(TRANSPORT_ENV, "").strip().lower() == "gh":
        transport = f"gh CLI (one process per call; {TRANSPORT_ENV}=gh)"
    elif ok:
        transport = "http (persistent connection, ETag; inferred from the login, not read from the running adapter)"
    else:
        transport = "gh CLI (fallback: no token)"
        transport_status = "warn"
    return [
        _check("gh", "GitHub CLI", "ok", f"gh {version}"),
        _check("gh_auth", "GitHub login", "ok" if ok else "error", detail, None if ok else "gh auth login"),
        _check("github_transport", "GitHub transport", transport_status, transport),
    ]


def find_claude_cli() -> str | None:
    """Where the Claude Agent SDK will find its CLI: the bundled binary first, then PATH and common locations."""
    spec = importlib.util.find_spec("claude_agent_sdk")
    if spec is None or not spec.origin:
        return None
    bundled = Path(spec.origin).parent / "_bundled" / ("claude.exe" if os.name == "nt" else "claude")
    if bundled.is_file():
        return str(bundled)
    found = shutil.which("claude")
    if found:
        return found
    for candidate in _CLI_FALLBACKS:
        p = Path(candidate).expanduser()
        if p.is_file():
            return str(p)
    return None


def _check_sdk() -> tuple[DoctorCheck, str | None]:
    if _fake_agent():
        return _check("sdk", "Claude Agent SDK", "ok", "ok (fake)"), None
    if importlib.util.find_spec("claude_agent_sdk") is None:
        return _check("sdk", "Claude Agent SDK", "error", "claude_agent_sdk is not importable.", "pip install claude-agent-sdk"), None
    try:
        version = importlib.metadata.version("claude-agent-sdk")
    except importlib.metadata.PackageNotFoundError:
        version = "unknown version"
    cli = find_claude_cli()
    if cli is None:
        return (
            _check("sdk", "Claude Agent SDK", "error", f"claude-agent-sdk {version} is installed, but no Claude CLI was found.",
                   "npm install -g @anthropic-ai/claude-code"),
            None,
        )
    return _check("sdk", "Claude Agent SDK", "ok", f"claude-agent-sdk {version}; Claude CLI at {cli}."), cli


def _check_claude_auth(cli: str | None) -> DoctorCheck:
    label = "Claude login"
    if _fake_agent():
        return _check("claude_auth", label, "ok", "ok (fake)")
    for var in _CLAUDE_ENV_AUTH:
        if os.environ.get(var):
            return _check("claude_auth", label, "ok", f"Using {var} from the environment.")
    for var in _CLAUDE_ENV_PROVIDERS:
        if os.environ.get(var):
            return _check("claude_auth", label, "ok", f"Using a cloud provider ({var}).")
    fix = "claude auth login (or set ANTHROPIC_API_KEY)"
    if cli is None:
        return _check("claude_auth", label, "warn", "Cannot check: no Claude CLI found.", fix)
    try:
        proc = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, timeout=_SUBPROCESS_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return _check("claude_auth", label, "warn", "Could not determine the Claude login status.", fix)
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        return _check("claude_auth", label, "warn", "Could not determine the Claude login status.", fix)
    if isinstance(info, dict) and info.get("loggedIn") is True:
        method = info.get("authMethod") or "unknown method"
        return _check("claude_auth", label, "ok", f"Logged in to Claude ({method}).")
    if isinstance(info, dict) and info.get("loggedIn") is False:
        return _check("claude_auth", label, "error", "Not logged in to Claude.", fix)
    return _check("claude_auth", label, "warn", "Could not determine the Claude login status.", fix)


def _check_agent_shell() -> DoctorCheck:
    """#718: which shell agent Bash commands run under (the hook sets `nonomatch` for zsh)."""
    raw = os.environ.get("SHELL") or ""
    if not raw:
        try:
            raw = pwd.getpwuid(os.getuid()).pw_shell or ""
        except (KeyError, OSError):
            raw = ""
    shell = Path(raw).name
    if not shell:
        return _check("agent_shell", "Agent shell", "warn",
                      "unknown (the login shell is used); SHELL is not set for the server.")
    if shell == "zsh":
        detail = "Agent commands run under zsh; the Bash hook sets `nonomatch`, so an unmatched glob passes through."
    else:
        detail = f"Agent commands run under {shell}; the Bash hook still sets `nonomatch` (a no-op outside zsh)."
    return _check("agent_shell", "Agent shell", "ok", detail)


def _check_workflows(project: Project, engine: Engine, active: list[str]) -> DoctorCheck:
    """Every active workflow's active version must pass the activation rules (agent and check files can vanish)."""
    label = "Active workflows"
    if not active:
        return _check("workflow", label, "error", "No workflow is active, so no issue will run.",
                      "Open Workflows and activate one (or create one from the default template).")
    store = WorkflowStore(project)
    for wid in active:
        try:
            version = store.active(wid)
            if version is None:
                return _check("workflow", label, "error", f"The workflow {wid!r} has no active version.",
                              "Activate a version of it.")
            issues = validate_for_activation(project, engine, version.graph)
        except WorkflowNotFound:
            return _check("workflow", label, "error", f"The active workflow {wid!r} no longer exists.",
                          "Activate another workflow.")
        except WorkflowInvalid as exc:
            return _check("workflow", label, "error", str(exc), "Fix or recreate the workflow files.")
        errors = [i for i in issues if i.severity == "error"]
        if errors:
            s = "" if len(errors) == 1 else "s"
            return _check("workflow", label, "error", f"{wid!r} has {len(errors)} error{s}: {errors[0].message}",
                          "Open the workflow in the editor, fix the errors and publish a new version.")
    names = ", ".join(repr(w) for w in active)
    return _check("workflow", label, "ok", f"{names} {'is' if len(active) == 1 else 'are'} valid.")


#: path -> (when measured, bytes); a walk of the runtime tree (gigabytes of node_modules) is repeated at most this often
_SIZE_TTL_S = 60.0
_SIZES: dict[str, tuple[float, int]] = {}
_clock = time.monotonic


def _dir_size(path: Path) -> int:
    """Bytes of the regular files under `path` (symlinks are not followed), remembered for `_SIZE_TTL_S`."""
    key = str(path)
    hit = _SIZES.get(key)
    now = _clock()
    if hit is not None and now - hit[0] < _SIZE_TTL_S:
        return hit[1]
    size = _walk_size(path)
    _SIZES[key] = (_clock(), size)
    return size


def _walk_size(path: Path) -> int:
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _human_size(n: int) -> str:
    if n < 1000:
        return f"{n} B"
    size = float(n)
    for unit in ("KB", "MB", "GB"):
        size /= 1000
        if size < 1000 or unit == "GB":
            return f"{size:.1f} {unit}"
    return f"{size:.1f} GB"


_DISK_WARN_BYTES = 10 * 1000**3


def _check_disk(project: Project, runtime: DoctorRuntime | None) -> DoctorCheck:
    size = _dir_size(project.root / ".mifal" / "runtime")
    count = None
    counter = getattr(runtime, "idle_worktree_count", None)
    if callable(counter):
        try:
            count = counter()
        except Exception as exc:  # a broken count must not fail the whole health check
            return _check("disk", "Disk", "warn",
                          f"`.mifal/runtime` is {_human_size(size)}; counting idle worktrees failed: {exc}")
    detail = f"`.mifal/runtime` is {_human_size(size)}"
    if count is None:
        detail += "."
    else:
        detail += f"; the cleanup would remove {count} worktree{'' if count == 1 else 's'}."
    if size >= _DISK_WARN_BYTES:
        return _check("disk", "Disk", "warn", detail,
                      "Worktrees of finished runs are removed after `worktree_keep_days` (Repo settings).")
    return _check("disk", "Disk", "ok", detail)


def _check_tests_in(project: Project, engine: Engine) -> list[DoctorCheck]:
    """Warn when the repo has CI but sets `tests_in: local`: every ticket then tests on this Mac and again in CI (#838)."""
    if load_repo_settings(project).tests_in != "local":
        return []
    default = merge_tests_default.compute(project, engine)
    if default.value != "ci":
        return []
    return [_check(
        "tests_in", "Tests run in", "warn",
        f"tickets test locally and in CI ({default.reason}).",
        "Set Repo settings → Tests run in to 'GitHub CI', or remove the override.",
    )]


def _check_merge_tests(project: Project, engine: Engine) -> list[DoctorCheck]:
    """Warn when the repo has CI but sets `merge_tests: local`: the merge line then tests after a rebase and CI runs the
    full suite again on the same commit. Silent otherwise (the effective value is shown in Repo settings)."""
    if load_repo_settings(project).merge_tests != "local":
        return []
    default = merge_tests_default.compute(project, engine)
    if default.value != "ci":
        return []
    return [_check(
        "merge_tests", "Tests after a rebase", "warn",
        f"merge tests run locally and in CI ({default.reason}).",
        "Set Repo settings → Merge → Tests after a rebase to 'In GitHub CI only', or remove the override.",
    )]


def run_machine() -> DoctorReport:
    """Machine-level checks only (git, gh, gh auth, Claude SDK, Claude login): `GET /api/doctor`."""
    sdk, cli = _check_sdk()
    checks = [_check_git_installed(), *_check_gh(), sdk, _check_claude_auth(cli), _check_agent_shell(), *_check_tailscale()]
    return DoctorReport(checks=checks, ok=all(c.status != "error" for c in checks))


def run(project: Project, runtime: DoctorRuntime | None, engine: Engine | None = None) -> DoctorReport:
    """Run every check. Active workflows are read from the workflow files (`runtime` is kept for the caller's sake)."""
    own_engine = engine is None
    db = engine or make_engine(project.db_path)
    if own_engine:
        create_tables(db)
    try:
        sdk, cli = _check_sdk()
        checks = [
            *_check_git(project),
            _check_repo(project),
            *_check_gh(),
            sdk,
            _check_claude_auth(cli),
            _check_agent_shell(),
            _check_workflows(project, db, [m.id for m in WorkflowStore(project).list() if m.active_version is not None]),
            _check_disk(project, runtime),
            *_check_merge_tests(project, db),
            *_check_tests_in(project, db),
        ]
    finally:
        if own_engine:
            db.dispose()
    return DoctorReport(checks=checks, ok=all(c.status != "error" for c in checks))
