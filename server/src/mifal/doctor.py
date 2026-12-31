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
import re
import shlex
import shutil
import socket
import subprocess
import sys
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
from .vcs import git_safe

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


DOCS_URL = "https://mifal.app/agents/troubleshooting.md"


def _check(
    id: str, label: str, status: Status, detail: str, fix: str | None = None, needs_person: bool = False
) -> DoctorCheck:
    return DoctorCheck(
        id=id, label=label, status=status, detail=detail, fix=fix,
        fix_needs_person=bool(fix) and needs_person, docs=f"{DOCS_URL}#{id}",
    )


def _platform() -> str:
    """"macos" or "linux" (anything else counts as linux)."""
    return "macos" if sys.platform == "darwin" else "linux"


def _installer() -> str | None:
    """The package manager to build install commands with: brew (macOS, or Linuxbrew) or apt-get, else None."""
    if shutil.which("brew"):
        return "brew"
    if _platform() == "linux" and shutil.which("apt-get"):
        return "apt"
    return None


def _install_fix(brew: str, apt: str | None = None) -> tuple[str | None, bool, str]:
    """(fix, needs_person, why_none): the install command for this OS. apt needs sudo, so it needs a person."""
    how = _installer()
    if how == "brew":
        return f"brew install {brew}", False, ""
    if how == "apt":
        return f"sudo apt-get install -y {apt or brew}", True, ""
    return None, False, f" No package manager found (brew or apt-get): install {brew} by hand."


def _missing(id: str, label: str, detail: str, brew: str, apt: str | None = None) -> DoctorCheck:
    fix, person, why = _install_fix(brew, apt)
    return _check(id, label, "error", detail + why, fix, person)


def _check_git(project: Project) -> list[DoctorCheck]:
    version = git_version()
    if version is None:
        return [_missing("git", "Git", "git is not installed or not on PATH.", "git")]
    try:
        inside = git_safe.run(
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
        return _missing("git", "Git", "git is not installed or not on PATH.", "git")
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
        return [_check("tailscale", "Tailscale", "warn", f"Serving on the tailnet is on, but {exc}.", "mifal tailscale status", True)]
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
        needs_person=True,  # OWNER/NAME is a choice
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
        gh = _missing("gh", "GitHub CLI", "The GitHub CLI (gh) is not installed.", "gh")
        return [
            gh,
            _check("gh_auth", "GitHub login", "error", "Needs the GitHub CLI (gh).", "gh auth login", True),
            _check("github_transport", "GitHub transport", "error", "Needs the GitHub CLI (gh)." + _install_fix("gh")[2], gh.fix, gh.fix_needs_person),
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
        _check("gh_auth", "GitHub login", "ok" if ok else "error", detail, None if ok else "gh auth login", True),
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
    fix = "claude auth login"
    if cli is None:
        return _check("claude_auth", label, "warn", "Cannot check: no Claude CLI found.", fix, True)
    try:
        proc = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, timeout=_SUBPROCESS_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return _check("claude_auth", label, "warn", "Could not determine the Claude login status.", fix, True)
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        return _check("claude_auth", label, "warn", "Could not determine the Claude login status.", fix, True)
    if isinstance(info, dict) and info.get("loggedIn") is True:
        method = info.get("authMethod") or "unknown method"
        return _check("claude_auth", label, "ok", f"Logged in to Claude ({method}).")
    if isinstance(info, dict) and info.get("loggedIn") is False:
        return _check("claude_auth", label, "error", "Not logged in to Claude (or set ANTHROPIC_API_KEY).", fix, True)
    return _check("claude_auth", label, "warn", "Could not determine the Claude login status.", fix, True)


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
        return _check("workflow", label, "error", "No workflow is active, so no issue will run. Open Workflows and activate one "
                      "(or create one from the default template).")
    store = WorkflowStore(project)
    for wid in active:
        try:
            version = store.active(wid)
            if version is None:
                return _check("workflow", label, "error", f"The workflow {wid!r} has no active version. Activate a version of it.")
            issues = validate_for_activation(project, engine, version.graph)
        except WorkflowNotFound:
            return _check("workflow", label, "error", f"The active workflow {wid!r} no longer exists. Activate another workflow.")
        except WorkflowInvalid as exc:
            return _check("workflow", label, "error", f"{exc} Fix or recreate the workflow files.")
        errors = [i for i in issues if i.severity == "error"]
        if errors:
            s = "" if len(errors) == 1 else "s"
            return _check("workflow", label, "error", f"{wid!r} has {len(errors)} error{s}: {errors[0].message}. "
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
        return _check("disk", "Disk", "warn",
                      detail + " Worktrees of finished runs are removed after `worktree_keep_days` (Repo settings).")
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
        f"tickets test locally and in CI ({default.reason}). "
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
        f"merge tests run locally and in CI ({default.reason}). "
        "Set Repo settings → Merge → Tests after a rebase to 'In GitHub CI only', or remove the override.",
    )]


def run_machine() -> DoctorReport:
    """Machine-level checks only (git, gh, gh auth, Claude SDK, Claude login): `GET /api/doctor`."""
    sdk, cli = _check_sdk()
    checks = [_check_git_installed(), *_check_gh(), sdk, _check_claude_auth(cli), _check_agent_shell(), *_check_tailscale()]
    return DoctorReport(checks=checks, ok=all(c.status != "error" for c in checks))


# -- machine checks for `mifal doctor` (agent-friendly: stable ids, a fix per failure) ------------------


def _which_fix(id: str, label: str, binary: str, brew: str, apt: str | None = None) -> DoctorCheck:
    path = shutil.which(binary)
    if path is None:
        return _missing(id, label, f"{binary} is not installed or not on PATH.", brew, apt)
    return _check(id, label, "ok", f"{binary} at {path}")


def _tool_version(binary: str) -> str | None:
    try:
        proc = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=_SUBPROCESS_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def _check_uv() -> DoctorCheck:
    if shutil.which("uv") is not None:
        return _check("uv", "uv", "ok", f"{_tool_version('uv') or 'uv'}")
    how = _installer()
    if how == "brew":
        return _check("uv", "uv", "error", "uv is not installed or not on PATH.", "brew install uv")
    return _check("uv", "uv", "error", "uv is not installed or not on PATH.", "curl -LsSf https://astral.sh/uv/install.sh | sh")


def _check_node() -> DoctorCheck:
    if shutil.which("node") is None:
        return _missing("node", "Node.js", "node is not installed or not on PATH (20 or newer is needed).", "node@20", "nodejs")
    version = _tool_version("node") or ""
    digits = version.lstrip("v").split(".")[0]
    if not digits.isdigit():
        fix, person, why = _install_fix("node@20", "nodejs")
        return _check("node", "Node.js", "error",
                      f"Could not read the node version ({version or 'no output'}); reinstall node 20 or newer.{why}",
                      fix, person)
    if int(digits) < 20:
        fix, person, why = _install_fix("node@20", "nodejs")
        return _check("node", "Node.js", "error", f"node {version} is too old (20 or newer is needed).{why}", fix, person)
    return _check("node", "Node.js", "ok", f"node {version}")


def _check_claude_on_path() -> DoctorCheck:
    if _fake_agent():
        return _check("claude", "Claude Code CLI", "ok", "ok (fake)")
    path = shutil.which("claude")
    if path is None:
        return _check("claude", "Claude Code CLI", "error", "claude is not on PATH.", "npm install -g @anthropic-ai/claude-code")
    return _check("claude", "Claude Code CLI", "ok", f"claude at {path}")


def _check_path() -> DoctorCheck:
    local_bin = Path.home() / ".local" / "bin"
    entries = [Path(p).expanduser() for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if any(e == local_bin for e in entries):
        return _check("path", "PATH", "ok", f"{local_bin} is on PATH.")
    rc = ".zshrc" if Path(os.environ.get("SHELL", "")).name == "zsh" else ".bashrc"
    try:
        configured = ".local/bin" in (Path.home() / rc).read_text()
    except OSError:
        configured = False
    if configured:
        return _check(
            "path", "PATH", "error",
            f"{local_bin} is already set up in ~/{rc}, but this shell does not have it: open a new shell.",
            "exec $SHELL -l",
        )
    return _check(
        "path", "PATH", "error", f"{local_bin} is not on PATH (mifal and uv tools install there).",
        f"grep -qs '.local/bin' ~/{rc} || echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> ~/{rc}",
    )


def _check_mifal_home(root: Path) -> DoctorCheck:
    if not root.is_dir():
        return _check("mifal_home", "mifal home", "error", f"{root} does not exist.", f"mkdir -p {shlex.quote(str(root))}")
    if not os.access(root, os.W_OK | os.X_OK):
        return _check("mifal_home", "mifal home", "error", f"{root} is not writable.", f"chmod u+rwx {shlex.quote(str(root))}")
    return _check("mifal_home", "mifal home", "ok", f"{root} exists and is writable.")


def _check_owner_key(root: Path) -> DoctorCheck:
    """The owner key (docs/security.md): gates need it. Turned off, missing or open to other users is a warning."""
    from . import owner_key

    label = "Owner key"
    if owner_key.key_off():
        return _check("owner_key", label, "warn", f"{owner_key.OFF_ENV}=off: every program on this computer can pass a gate.",
                      f"unset {owner_key.OFF_ENV} and restart mifal serve", True)
    path = root / owner_key.KEY_FILE
    if not path.is_file():
        return _check("owner_key", label, "warn", f"{path} does not exist yet; mifal serve makes it at its next start.", "mifal serve")
    if not owner_key.mode_is_private(path):
        return _check("owner_key", label, "warn", f"{path} can be read by other users.", f"chmod 600 {shlex.quote(str(path))}")
    return _check("owner_key", label, "ok", f"{path} exists and only you can read it.")


def _listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def _probe_health(host: str, port: int) -> dict | None:
    from .service import http_get_json

    return http_get_json(f"http://{host}:{port}/api/health")


def _server_target(root: Path) -> tuple[str, int]:
    from .home import Home, load_global_settings

    try:
        s = load_global_settings(Home(root))
        host, port = s.host, int(s.port)
    except Exception:  # an unreadable home is reported by mifal_home
        from .config import DEFAULT_PORT

        host, port = "127.0.0.1", DEFAULT_PORT
    return ("127.0.0.1" if host in ("0.0.0.0", "::", "") else host), port


def _check_server(root: Path) -> DoctorCheck:
    host, port = _server_target(root)
    url = f"http://{'[%s]' % host if ':' in host else host}:{port}"
    if _probe_health(host, port) is not None:
        return _check("server", "mifal server", "ok", f"mifal serve answers at {url}")
    return _check("server", "mifal server", "error", f"mifal serve is not reachable at {url}.",
                  "nohup mifal serve >/dev/null 2>&1 &")


def _check_port(root: Path) -> DoctorCheck:
    host, port = _server_target(root)
    if not _listening(host, port):
        return _check("port", "Port", "ok", f"Port {port} is free.")
    if _probe_health(host, port) is not None:
        return _check("port", "Port", "ok", f"Port {port} is used by mifal.")
    return _check(
        "port", "Port", "error", f"Port {port} is used by another program.",
        f"lsof -i :{port}  # then stop that program, or run: mifal serve --port <a free port>", True,
    )


def _check_fact_check_isolation() -> DoctorCheck:
    """#1265: can a fact check script run isolated (no network, no home folder, writes only in its copy)? Without it no
    script runs: its result is `error` with the install step."""
    from . import fact_check_sandbox

    st = fact_check_sandbox.check()
    label = "Fact check isolation"
    if st.ok:
        return _check("fact_check_isolation", label, "ok", st.detail)
    return _check("fact_check_isolation", label, "warn", f"{st.detail}. Fact checks do not run until this is fixed.", st.fix, True)


def _check_wall() -> DoctorCheck:
    """#1472: does the wall around the programs of agents work on this computer? Without it a repo whose wall is `on` fails its
    steps (with the reason); `report` and `off` run as before. On Linux the counter of #1578 counts what `on` blocks and `report` would block; where it
    cannot (an old kernel) the check stays `ok`, says why there is no number, and everything works as it did after #1472."""
    from .runtime import wall

    st = wall.check()
    label = "Wall around agents' programs"
    if st.ok:
        return _check("wall", label, "ok", st.detail)
    return _check("wall", label, "warn", f"{st.detail}. A repo whose wall is `on` fails its steps until this is fixed.", st.fix, True)


def _check_docker() -> DoctorCheck:
    """#1390: information only. Only the Lab's box (`mifal lab try-box`) needs Docker; the rest of mifal never does, so this
    row is `ok` whatever it finds."""
    from . import lab_box

    label = "Docker (only for the Lab's box)"
    path = lab_box.docker_path()
    if path is None:
        return _check("docker", label, "ok", f"Docker is not installed. Only the Lab's box needs it. To try the box: {lab_box.NEXT_INSTALL}.")
    try:
        proc = subprocess.run(
            [path, "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True, timeout=5, check=False,
            env=lab_box.host_env(), stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return _check("docker", label, "ok", f"Docker is installed but did not answer. Only the Lab's box needs it. To try the box: {lab_box.NEXT_START}.")
    if proc.returncode != 0 or not proc.stdout.strip():
        return _check("docker", label, "ok", f"Docker is installed but not running. Only the Lab's box needs it. To try the box: {lab_box.NEXT_START}.")
    return _check("docker", label, "ok", f"Docker {proc.stdout.strip()} is running (used only by the Lab's box).")


def _claude_settings_brain_dir() -> str | None:
    """`env.MIFAL_BRAIN_DIR` of Claude Code's settings.json (read only), None when absent or unreadable."""
    from .claude_memory import claude_dir

    try:
        data = json.loads((claude_dir() / "settings.json").read_text(encoding="utf-8"))
        value = data.get("env", {}).get("MIFAL_BRAIN_DIR")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value else None


def registered_roots(root: Path) -> list[Path]:
    """The checkouts in the registry of the home `root` (empty when the registry cannot be read)."""
    from sqlmodel import Session, select

    from .db import RepoRow
    from .home import Home, home_engine

    try:
        with Session(home_engine(Home(root))) as s:
            return [Path(r.path) for r in s.exec(select(RepoRow)).all()]
    except Exception:  # noqa: BLE001 - an unreadable home is reported by mifal_home
        return []


def check_one_vault(live: Path, repo_roots: list[Path]) -> DoctorCheck:
    """Issue #715: one brain vault. Fails when a second vault (`<repo>/.mifal/brain`) holds notes the live one lacks, or
    when $MIFAL_BRAIN_DIR (this process, or Claude Code's settings.json) names another folder than the live vault."""
    from . import brain, brain_import

    label = "one brain vault"
    problems: list[str] = []
    fixes: list[str] = []
    same = lambda a, b: Path(a).expanduser().resolve() == Path(b).expanduser().resolve()  # noqa: E731
    for root in dict.fromkeys(repo_roots):
        old = root / ".mifal" / "brain"
        if not old.is_dir() or same(old, live) or (old / brain_import.MOVED).exists():
            continue
        missing = brain_import.missing_notes(live, old)
        if missing:
            problems.append(f"a second brain vault at {old} has {len(missing)} note(s) the live vault {live} lacks")
            fixes.append(f"mifal brain import-vault {shlex.quote(str(old))}  # then approve the notes on the Knowledge page and run it again")
    for where, value in (("the environment", os.environ.get(brain.ENV_DIR)), ("~/.claude/settings.json", _claude_settings_brain_dir())):
        if value and not same(value, live):
            problems.append(f"MIFAL_BRAIN_DIR in {where} is {value}, not the live vault {live}")
            fixes.append(f"remove the MIFAL_BRAIN_DIR line from {where}")
    if problems:
        return _check("brain_vault", label, "error", "; ".join(problems) + ".", "; ".join(fixes))
    return _check("brain_vault", label, "ok", f"One brain vault: {live}.")


_SERVER_COMMAND = re.compile(r"mifal(?:\s+|/)(?:serve|ui)\b|fake_toggle_service\.py|uvicorn.*mifal\.app")
_HOME_IN_TEXT = re.compile(r"(?:MIFAL_HOME=|--home[ =])(\S+)")
_TEST_NAMES = ("mifal-", "demo-", "hero-")


def _in_temp_with_test_name(path: str) -> bool:
    """A path directly under the temp folder (or /tmp) whose first folder is named like a test run's scratch."""
    import tempfile

    for base in {tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir()), "/tmp", "/private/tmp"}:
        prefix = base.rstrip("/") + "/"
        if path.startswith(prefix) and path[len(prefix):].startswith(_TEST_NAMES):
            return True
    return False


def _run_says_over(project_root: Path, run: str, step: str) -> bool | None:
    """True when the run folder is gone (a real ticket) or says that the run or the step has ended; None when it cannot say."""
    from .config import load_project
    from .runtime import leftovers
    from .runtime.paths import RuntimePaths
    from .runtime.states import is_executing, is_in_flight

    from .merge_stage import MERGE_CODER_STEP, MERGE_TESTS_STEP

    if step in (MERGE_TESTS_STEP, MERGE_CODER_STEP):
        return None  # a merge stage runs after its run has finished: only its owner can say that it is over
    parsed = leftovers.split_run(run)
    if parsed is None or not parsed[0].isdigit():
        return None  # work of the service that has no run of its own (a design check, a fact check)
    paths = RuntimePaths(load_project(project_root))
    try:
        data = json.loads(paths.run_json(parsed[0], parsed[1]).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if not is_executing(data.get("status")):
        return True
    for st in data.get("steps") or []:
        if isinstance(st, dict) and st.get("id") == step:
            return not is_in_flight(st.get("status"))
    return None


def _check_leftover_programs(home: Path) -> DoctorCheck:
    """Programs that mifal started for a step, an audit or a check and that nobody owns any more (#1482), and old test
    servers without the mark. The first are stopped by `mifal serve` within an hour; the others are only listed."""
    from .runtime import leftovers

    label = "Leftover programs"
    try:
        procs = leftovers.scan()
        table = leftovers.read_table()
    except Exception as exc:  # noqa: BLE001 - a check never breaks the report
        return _check("leftover_programs", label, "ok", f"Could not look at the programs ({type(exc).__name__}).")
    hid = leftovers.path_id(home)
    repos = {leftovers.path_id(r): r for r in registered_roots(home)}
    marked: list = []
    owner_alive = leftovers.owners_alive(procs)
    for p in procs:
        mark = leftovers.parse_mark(p.mark)
        if not p.run or (mark is not None and mark.home != hid):
            continue  # a job only, or another home
        if mark is not None and not owner_alive(mark.owner_pid, mark.owner_start):
            marked.append(p)
            continue
        root = repos.get(mark.root) if mark is not None else next((r for rid, r in repos.items() if str(r) == p.root), None)
        if root is not None and _run_says_over(root, p.run, p.step) is True:
            marked.append(p)
    seen = {p.pid for p in procs}
    me = {os.getpid(), *leftovers.lineage(os.getpid(), table)}
    look_alike: list = []
    maybe = [r for r in table.values() if r.pid not in seen and r.pid not in me and _SERVER_COMMAND.search(r.command)]
    texts = leftovers.read_env_text([r.pid for r in maybe]) if maybe else {}
    for r in maybe:
        found = _HOME_IN_TEXT.search(texts.get(r.pid, r.command))
        if found and _in_temp_with_test_name(found.group(1)):
            look_alike.append(leftovers.Proc(r.pid, r.ppid, "", "", "", r.cpu, r.elapsed_s, r.command, r.started, r.rss_kb))
    everything = marked + look_alike
    if not everything:
        return _check("leftover_programs", label, "ok", "No program that a step, an audit or a check started is left running.")
    oldest = max(p.elapsed_s for p in everything)
    memory = sum(p.rss_kb for p in everything)
    names = ", ".join(f"`{leftovers.short(p.command, 60)}` (pid {p.pid})" for p in everything[:3])
    detail = (
        f"{len(everything)} program{'s' if len(everything) != 1 else ''} left running, the oldest {leftovers.age_text(oldest)} old, "
        f"{leftovers.memory_text(memory)} of memory: {names}{' and more' if len(everything) > 3 else ''}."
    )
    if look_alike:
        detail += f" {len(look_alike)} look like a mifal test server without mifal's mark: they are only listed."
    if not look_alike:
        return _check("leftover_programs", label, "warn", detail, "mifal serve stops them within an hour, or at its next start")
    pids = " ".join(str(p.pid) for p in look_alike)
    fix = f"kill {pids}" + ("; mifal serve stops the marked ones within an hour" if marked else "")
    return _check("leftover_programs", label, "warn", detail, fix, True)


def run_local(root: Path) -> DoctorReport:
    """The checks `mifal doctor` runs (ticket order): the tools, PATH, home, server and port, then the rest of the
    machine checks. Not used by `GET /api/doctor`: the server must not probe itself from a request handler."""
    from . import brain_resolve

    gh = _check_gh()
    sdk, cli = _check_sdk()
    checks = [
        _check_git_installed(), gh[0], gh[1],
        _check_uv(), _check_node(), _which_fix("npm", "npm", "npm", "node@20", "npm"), _check_claude_on_path(),
        _check_path(), _check_mifal_home(root), _check_owner_key(root), _check_server(root), _check_port(root),
        *gh[2:], sdk, _check_claude_auth(cli), _check_agent_shell(), *_check_tailscale(),
        _check_docker(), _check_fact_check_isolation(), _check_wall(), _check_leftover_programs(root),
        check_one_vault(brain_resolve.resolve(root).path, registered_roots(root)),
    ]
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
            _check_fact_check_isolation(),
            _check_wall(),
        ]
    finally:
        if own_engine:
            db.dispose()
    return DoctorReport(checks=checks, ok=all(c.status != "error" for c in checks))
