"""Sandboxes (issue #636, docs/sandbox.md): a staging place for a commit on the way to production.

A sandbox is a folder `.mifal/sandbox/<name>/` with `sandbox.yaml` and `sandbox.sh up|down|status|logs`. Like
`.mifal/prod/` it is private to the operator (git-excluded, closed to the agents' file tools and shell). The script prints
one JSON object on stdout; it gets a small base environment, the repo's `env_allow` values (plus the sandbox's own `env`
names) and `MIFAL_SANDBOX_*`; everything that leaves this module is redacted.

One job at a time per sandbox (`acquire` / `release`); a verify brings the sandbox up on a fresh checkout and always
brings it down again (`down` removes `data/`: the data starts fresh every time)."""

from __future__ import annotations

import contextlib
import logging
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import ValidationError
from sqlalchemy.engine import Engine

from . import envvars, sandbox_ssh, yamlio
from .config import Project
from .prod import _BASE_ENV, _json_objects, load_config as load_prod_config, ProdError
from .runtime.redact import Redactor, allowed_values, project_redactor
from .schemas import (
    SANDBOX_NAME_PATTERN, SandboxConfig, SandboxJobRef, SandboxResult, SandboxTestResult, SandboxView,
)
from .runtime import wall, wall_scope
from .settings import get_setting, set_setting
from .util import atomic_write
from .vcs.git import GitCli, GitError

if TYPE_CHECKING:
    from .hub import RepoContext

log = logging.getLogger("mifal.sandbox")

SCRIPT = "sandbox.sh"
CONFIG = "sandbox.yaml"
DATA_DIR = "data"
DEFAULT_KEY = "sandbox_default"
LOCAL = "local"
#: how long each subcommand may run before its process group is killed
TIMEOUTS_S = {"up": 600.0, "down": 120.0, "status": 30.0, "logs": 30.0}
WAIT_S = 1800.0  # how long a job waits for the sandbox another job holds
LOGS_CAP = 12000
_TAIL = 2000
_NAME_RE = re.compile(SANDBOX_NAME_PATTERN)
SEEDS_DIR = Path(__file__).resolve().parent / "seeds" / "sandbox"


class SandboxError(Exception):
    """A request the sandbox service refuses (no such sandbox, broken config)."""


class SandboxNotFound(SandboxError):
    pass


class SandboxBusy(SandboxError):
    """Another job holds the sandbox."""


def sandbox_root(project: Project) -> Path:
    return project.mifal_dir / "sandbox"


def sandbox_dir(project: Project, name: str) -> Path:
    return sandbox_root(project) / name


def valid_name(name: str) -> bool:
    return bool(_NAME_RE.match(name))


def names(project: Project) -> list[str]:
    root = sandbox_root(project)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and valid_name(p.name))


def load_config(project: Project, name: str) -> SandboxConfig:
    """Parse sandbox.yaml; SandboxNotFound when there is no such sandbox, SandboxError with a readable reason."""
    if not valid_name(name) or not sandbox_dir(project, name).is_dir():
        raise SandboxNotFound(f"no such sandbox: {name}")
    path = sandbox_dir(project, name) / CONFIG
    try:
        raw = yamlio.load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, yaml.YAMLError) as exc:
        raise SandboxError(f"{CONFIG} could not be read: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise SandboxError(f"{CONFIG} must be a mapping")
    try:
        return SandboxConfig.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise SandboxError(f"{CONFIG}: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from exc


def problems(project: Project, name: str) -> list[str]:
    d = sandbox_dir(project, name)
    if not d.is_dir():
        return [f".mifal/sandbox/{name}/ does not exist"]
    out: list[str] = []
    if not (d / SCRIPT).is_file():
        out.append(f".mifal/sandbox/{name}/{SCRIPT} is missing")
    if not (d / CONFIG).is_file():
        out.append(f".mifal/sandbox/{name}/{CONFIG} is missing")
    else:
        try:
            load_config(project, name)
        except SandboxError as exc:
            out.append(str(exc))
    return out


def redactor(project: Project, cfg: SandboxConfig | None = None) -> Redactor:
    """The repo's redactor plus the values of the sandbox's own `env` names."""
    base = project_redactor(project)
    if cfg is None or not cfg.env:
        return base
    values = allowed_values(envvars.allowed_env(project, cfg.env))
    return Redactor(extra_values=values) if values else base


def ensure_excluded(project: Project) -> None:
    try:
        GitCli(project.root)._ensure_excluded()
    except Exception:  # noqa: BLE001 - not a git repo / git missing: the settings page must still load
        log.warning("could not git-exclude .mifal/sandbox/", exc_info=True)


# -- the default -----------------------------------------------------------------------------------


def board_key(workflow_id: str) -> str:
    return f"{DEFAULT_KEY}:{workflow_id}"


def get_default(project: Project, engine: Engine, workflow_id: str | None = None) -> str:
    """The default sandbox: the board's own, else the repo's, else `local`, else the first one; "" when there is none."""
    present = names(project)
    if not present:
        return ""
    keys = ([board_key(workflow_id)] if workflow_id else []) + [DEFAULT_KEY]
    for key in keys:
        value = get_setting(engine, key)
        if isinstance(value, str) and value in present:
            return value
    return LOCAL if LOCAL in present else present[0]


def set_default(project: Project, engine: Engine, name: str) -> None:
    if name not in names(project):
        raise SandboxNotFound(f"no such sandbox: {name}")
    set_setting(engine, DEFAULT_KEY, name)


# -- one job at a time ----------------------------------------------------------------------------------


_cond = threading.Condition()
_holders: dict[tuple[str, str], SandboxJobRef] = {}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def holder_of(project: Project, name: str) -> SandboxJobRef | None:
    with _cond:
        return _holders.get((str(project.root), name))


def acquire(project: Project, name: str, ref: SandboxJobRef, on_wait: Callable[[str], None] | None = None,
            wait_s: float = WAIT_S) -> None:
    """Hold the sandbox for `ref`. A second job waits (`on_wait` is told once who holds it) up to `wait_s`, then
    SandboxBusy."""
    key = (str(project.root), name)
    deadline = time.monotonic() + wait_s
    told = False
    with _cond:
        while key in _holders:
            held = _holders[key]
            if not told and on_wait is not None:
                told = True
                on_wait(f"waiting for sandbox {name}, held by {held.holder}")
            left = deadline - time.monotonic()
            if left <= 0:
                raise SandboxBusy(f"sandbox {name} is in use by {held.holder}")
            _cond.wait(min(left, 1.0))
        _holders[key] = ref


def release(project: Project, name: str) -> None:
    with _cond:
        _holders.pop((str(project.root), name), None)
        _cond.notify_all()


# -- running the script -----------------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class Target:
    """One use of a sandbox: its config, the port mifal picked and the url the app is expected on."""

    name: str
    cfg: SandboxConfig
    port: int  # the port the app listens on (on the host, for ssh)
    url: str
    local_port: int | None = None  # ssh: the local end of the tunnel
    tunnel: sandbox_ssh.Tunnel | None = None
    #: where the files are when not in `.mifal/sandbox/<name>/` (the setup wizard's proof runs a draft from a temp folder)
    folder: Path | None = None


def folder_of(project: Project, target: Target) -> Path:
    return target.folder or sandbox_dir(project, target.name)


def new_target(project: Project, name: str, cfg: SandboxConfig | None = None, folder: Path | None = None) -> Target:
    cfg = cfg or load_config(project, name)
    if cfg.kind == "ssh":
        assert cfg.remote_port is not None  # the config validator requires it
        if cfg.tunnel:
            local = _free_port()
            return Target(
                name=name, cfg=cfg, port=cfg.remote_port, url=f"http://127.0.0.1:{local}", local_port=local, folder=folder,
            )
        return Target(name=name, cfg=cfg, port=cfg.remote_port, url=cfg.url, folder=folder)
    port = _free_port()
    return Target(name=name, cfg=cfg, port=port, url=cfg.url.replace("{port}", str(port)), folder=folder)


def _env(project: Project, target: Target) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in _BASE_ENV}
    env.update(envvars.allowed_env(project, target.cfg.env))
    env.update(
        MIFAL_SANDBOX_DIR=str(folder_of(project, target)), MIFAL_SANDBOX_NAME=target.name,
        MIFAL_SANDBOX_PORT=str(target.port), MIFAL_SANDBOX_URL=target.url,
    )
    cfg = target.cfg
    if cfg.kind == "ssh":
        env.update(
            MIFAL_SANDBOX_HOST=sandbox_ssh.destination(cfg), MIFAL_SANDBOX_SSH_OPTS=" ".join(sandbox_ssh.ssh_opts(cfg)),
            MIFAL_SANDBOX_REMOTE_DIR=cfg.remote_dir, MIFAL_SANDBOX_LOCAL_PORT=str(target.local_port or ""),
        )
    return env


def _failed(red: Redactor, summary: str, tail: str = "") -> SandboxResult:
    return SandboxResult(status="failed", summary=red.text(summary), logs_hint=red.text(tail[-_TAIL:]) or None)


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        proc.wait(timeout=10)


def run(project: Project, target: Target, sub: str, args: Sequence[str] = (), cwd: Path | None = None,
        timeout_s: float | None = None) -> SandboxResult:
    """Run `bash sandbox.sh <sub> <args>`. Always returns a result: failed on a timeout (the process group is killed),
    on output that is not one JSON object, and on a non-zero exit. Blocking."""
    red = redactor(project, target.cfg)
    script = folder_of(project, target) / SCRIPT
    if not script.is_file():
        return _failed(red, f"{SCRIPT} is missing in .mifal/sandbox/{target.name}/")
    timeout = timeout_s if timeout_s is not None else TIMEOUTS_S.get(sub, 60.0)
    # #1472: the script, and the app it starts, are code of the repo: they run inside the repo's wall (the caller's when it
    # has one). `on` and the wall cannot start: a failed result with the refusal text; the script never runs without it.
    try:
        with wall_scope.ensure_sync(
            project, f"preview-{secrets.token_hex(4)}", on_report=lambda line: log.warning("preview %s: %s", target.name, line),
        ):
            return _run_script(project, target, red, script, sub, args, cwd, timeout)
    except wall_scope.WallRefused as refused:
        return _failed(red, str(refused))


def _run_script(
    project: Project, target: Target, red: Redactor, script: Path, sub: str, args: Sequence[str], cwd: Path | None, timeout: float,
) -> SandboxResult:
    # output goes to files, not pipes: an app the script left running must not hold the read open
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            proc = subprocess.Popen(
                wall.wrapped(["bash", str(script), sub, *args]), cwd=cwd or folder_of(project, target),
                env=_env(project, target), stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f, start_new_session=True,
            )
        except OSError as exc:
            return _failed(red, f"could not start {SCRIPT}: {exc}")
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            return _failed(red, f"{SCRIPT} {sub} timed out after {timeout:g}s and was killed")
        out_f.seek(0)
        err_f.seek(0)
        stdout = out_f.read().decode("utf-8", errors="replace")
        stderr = err_f.read().decode("utf-8", errors="replace")
    tail = stdout + ("\n" + stderr if stderr.strip() else "")
    parsed: SandboxResult | None = None
    for obj in _json_objects(stdout):
        if isinstance(obj, dict):
            try:
                parsed = SandboxResult.model_validate(obj)
                break
            except ValidationError:
                continue
    if parsed is None:
        code = proc.returncode
        reason = f"exited with code {code} and printed no JSON result" if code else "printed no valid JSON result"
        return _failed(red, f"{SCRIPT} {sub} {reason}", tail)
    result = SandboxResult.model_validate(red.obj(parsed.model_dump()))
    if proc.returncode and result.status == "ok":
        return _failed(red, f"{SCRIPT} {sub} exited with code {proc.returncode}: {result.summary}", tail)
    if result.status == "failed" and not result.logs_hint and stderr.strip():
        result.logs_hint = red.text(stderr[-_TAIL:])
    return result


def logs_text(project: Project, target: Target) -> str:
    """The output of `sandbox.sh logs` (its `summary`, then `logs_hint`), capped; never raises."""
    try:
        res = run(project, target, "logs")
    except Exception as exc:  # noqa: BLE001 - the logs are a help for a failure that is already being reported
        return f"(logs unavailable: {type(exc).__name__}: {exc})"
    text = "\n".join(t for t in (res.summary, res.logs_hint or "") if t)
    return text[-LOGS_CAP:]


def wait_ready(url: str, deadline_s: float) -> str:
    """"" when the app answers HTTP (any status) at `url`, else why not."""
    stop = threading.Event()
    deadline = time.monotonic() + deadline_s
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2):  # noqa: S310 - the repo's own sandbox url
                return ""
        except urllib.error.HTTPError:
            return ""
        except (urllib.error.URLError, OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            return f"the sandbox did not answer at {url} within {deadline_s:g}s"
        stop.wait(0.2)


def start_and_wait(project: Project, target: Target, sha: str, worktree: Path, log_to: Callable[[str], None]) -> SandboxResult:
    """`up <sha> <worktree>` and wait until the app answers. On a failure the summary, `logs_hint` and the `logs`
    output go to `log_to`, like a failed deploy. The result's `url` (when the script gives one) replaces the target's;
    with an ssh tunnel the url is the tunnel's and the tunnel is opened once `up` is ok (closed again by `bring_down`)."""
    res = run(project, target, "up", [sha, str(worktree)], cwd=worktree)
    if res.status == "ok" and target.local_port is not None:
        target.tunnel = sandbox_ssh.Tunnel(
            target.cfg, target.local_port, target.port, redactor(project, target.cfg),
            pid_file=sandbox_dir(project, target.name) / "tunnel.pid",
        )
        why = target.tunnel.open()
        if why:
            res = SandboxResult(
                status="failed", summary=why,
                logs_hint=(
                    f"The tunnel could not open: check that the app listens on port {target.port} on the sandbox host "
                    f"and that local port {target.local_port} is free."
                ),
            )
    elif res.status == "ok" and res.url:
        target.url = res.url
    if res.status == "ok":
        log_to(f"sandbox {target.name} is up: {res.summary}" if res.summary else f"sandbox {target.name} is up")
        why = wait_ready(target.url, target.cfg.ready_timeout_s)
        if not why:
            return res
        res = SandboxResult(status="failed", url=target.url, summary=why)
    log_to(res.summary or "sandbox.sh reported a failure")
    if res.logs_hint:
        log_to(res.logs_hint)
    text = logs_text(project, target)
    if text:
        log_to("Sandbox logs:\n" + text)
    return res


def bring_down(project: Project, target: Target, log_to: Callable[[str], None] | None = None) -> SandboxResult:
    try:
        res = run(project, target, "down")
    finally:
        if target.tunnel is not None:
            target.tunnel.close()
    if log_to is not None:
        log_to(f"sandbox {target.name} is down: {res.summary}" if res.status == "ok" else f"sandbox down failed: {res.summary}")
    return res


# -- test, delete, view -----------------------------------------------------------------------------


def _last_test_file(project: Project, name: str) -> Path:
    return project.mifal_dir / "runtime" / "sandbox-last" / f"{name}.json"


def record_last_test(project: Project, name: str, res: SandboxTestResult) -> None:
    """Keep the last test of a sandbox for the settings list and Repair. Housekeeping: never raises."""
    try:
        atomic_write(_last_test_file(project, name), res.model_copy(update={"at": now()}).model_dump_json())
    except OSError:
        log.info("cannot record the last test of sandbox %s", name, exc_info=True)


def last_test_of(project: Project, name: str) -> SandboxTestResult | None:
    try:
        return SandboxTestResult.model_validate_json(_last_test_file(project, name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def test(ctx: RepoContext, name: str) -> SandboxTestResult:
    """`_test`, and the result is kept as the sandbox's last test."""
    res = _test(ctx, name)
    record_last_test(ctx.project, name, res)
    return res


def _test(ctx: RepoContext, name: str) -> SandboxTestResult:
    """Up on the default branch head, wait for ready, down. Blocking. SandboxBusy while another job holds it."""
    from .repo_base import base_branch_of
    from .smoke_card import _ref_of

    project = ctx.project
    found = problems(project, name)
    if found:
        return SandboxTestResult(ok=False, status="failed", summary="; ".join(found))
    cfg = load_config(project, name)
    if cfg.kind == "ssh":
        access = sandbox_ssh.check_access(cfg, redactor(project, cfg))
        if not access.ok:
            return SandboxTestResult(ok=False, status="failed", summary=access.summary, logs_hint=access.hint or None)
    acquire(project, name, SandboxJobRef(holder="test run", kind="test", started_at=now()), wait_s=0)
    tmp = Path(tempfile.mkdtemp(prefix="mifal-sandbox-test-"))
    work = tmp / "src"
    git = GitCli(project.root)
    lines: list[str] = []
    started = time.monotonic()
    target: Target | None = None
    try:
        github = ctx.runtime.ports.github if ctx.runtime is not None else None
        git, ref = _ref_of(project, github)
        if not ref:
            return SandboxTestResult(
                ok=False, status="failed", summary=f"the default branch {base_branch_of(project, github)} does not exist yet",
            )
        sha = git.rev_parse(ref)
        git.ensure_detached_worktree(work, sha)
        target = new_target(project, name)
        res = start_and_wait(project, target, sha, work, lines.append)
        red = redactor(project, target.cfg)
        if res.status == "ok":
            summary = f"ready in {time.monotonic() - started:.0f}s"
            return SandboxTestResult(ok=True, status="ok", summary=summary, log_tail=red.text(logs_text(project, target)))
        return SandboxTestResult(
            ok=False, status="failed", summary=res.summary, logs_hint=res.logs_hint,
            log_tail=red.text("\n".join(lines))[-LOGS_CAP:],
        )
    except (GitError, SandboxError) as exc:
        return SandboxTestResult(ok=False, status="failed", summary=str(exc))
    finally:
        if target is not None:
            bring_down(project, target)
        with contextlib.suppress(Exception):
            git.remove_worktree(work)
        shutil.rmtree(tmp, ignore_errors=True)
        release(project, name)


def delete(project: Project, name: str, in_use_by: Callable[[], str] = lambda: "") -> None:
    """Remove the folder (best-effort `down` first). SandboxBusy while a job holds or is about to use it."""
    if not valid_name(name) or not sandbox_dir(project, name).is_dir():
        raise SandboxNotFound(f"no such sandbox: {name}")
    user = in_use_by()
    if user:
        raise SandboxBusy(f"sandbox {name} is in use by {user}")
    acquire(project, name, SandboxJobRef(holder="delete", kind="delete", started_at=now()), wait_s=0)
    try:
        with contextlib.suppress(Exception):
            if (sandbox_dir(project, name) / SCRIPT).is_file():
                run(project, new_target(project, name), "down", timeout_s=60)
        shutil.rmtree(sandbox_dir(project, name))
        _last_test_file(project, name).unlink(missing_ok=True)
    finally:
        release(project, name)


def view_of(project: Project, name: str, default: str, last_job: SandboxJobRef | None = None) -> SandboxView:
    found = problems(project, name)
    try:
        cfg = load_config(project, name)
        kind, url, host = cfg.kind, cfg.url, cfg.host
    except SandboxError:
        kind, url, host = "local", "", ""
    held = holder_of(project, name)
    status = "broken" if found else ("busy" if held is not None else "idle")
    return SandboxView(
        name=name, kind=kind, url=url, host=host, default=name == default, status=status,  # type: ignore[arg-type]
        problems=found, last_job=last_job, held_by=held, last_test=last_test_of(project, name),
    )


def views(project: Project, engine: Engine, last_jobs: dict[str, SandboxJobRef] | None = None,
          workflow_id: str | None = None) -> list[SandboxView]:
    default = get_default(project, engine, workflow_id)
    return [view_of(project, n, default, (last_jobs or {}).get(n)) for n in names(project)]


# -- migration from prod.yaml's sandbox_start ------------------------------------------------------------

_MIGRATED_SCRIPT = r'''#!/usr/bin/env bash
# Generated by mifal from `sandbox_start` of the production settings (#636). Edit freely.
# up <sha> <worktree> | down | status | logs: each prints one JSON object on stdout.
set -u
DIR="${MIFAL_SANDBOX_DIR:-$(cd "$(dirname "$0")" && pwd)}"
DATA="$DIR/data"

emit() { # status summary [logs_hint]
  python3 -c 'import json,sys; print(json.dumps({"status": sys.argv[1], "url": sys.argv[4], "summary": sys.argv[2], "logs_hint": sys.argv[3] or None}))' \
    "$1" "$2" "${3:-}" "${MIFAL_SANDBOX_URL:-}"
}

alive() { [ -f "$DATA/app.pid" ] && kill -0 "$(cat "$DATA/app.pid")" 2>/dev/null; }

case "${1:-}" in
  up)
    work="${3:?worktree}"
    rm -rf "$DATA"; mkdir -p "$DATA"
    export PORT="$MIFAL_SANDBOX_PORT" MIFAL_SANDBOX="$work"
    # the command (start.cmd) runs in the checkout, in its own process group, output in data/sandbox.log
    python3 - "$work" "$DIR/start.cmd" "$DATA" <<'PY'
import os, subprocess, sys
work, cmd_file, data = sys.argv[1:4]
cmd = open(cmd_file).read()
log = open(os.path.join(data, "sandbox.log"), "wb")
p = subprocess.Popen(["bash", "-c", cmd], cwd=work, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
open(os.path.join(data, "app.pid"), "w").write(str(p.pid))
PY
    emit ok "started $2 in $work"
    ;;
  down)
    if [ -f "$DATA/app.pid" ]; then
      pid="$(cat "$DATA/app.pid")"
      kill -TERM -- "-$pid" 2>/dev/null
      for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
      kill -KILL -- "-$pid" 2>/dev/null
    fi
    rm -rf "$DATA"
    emit ok "stopped, data removed"
    ;;
  status)
    if alive; then emit ok "running"; else emit failed "not running"; fi
    ;;
  logs)
    emit ok "$(tail -c 8000 "$DATA/sandbox.log" 2>/dev/null)"
    ;;
  *)
    echo "usage: sandbox.sh up <sha> <worktree> | down | status | logs" >&2
    exit 2
    ;;
esac
'''


def migrate_sandbox_start(project: Project, engine: Engine | None = None) -> bool:
    """A repo whose production settings have `sandbox_start` and no `.mifal/sandbox/` gets a local sandbox `local` (the
    default) that wraps that command. Once: the folder's existence is the guard. True when it created it."""
    root = sandbox_root(project)
    if root.exists():
        return False
    try:
        cfg = load_prod_config(project)
    except ProdError:
        return False
    command = (cfg.sandbox_start or "").strip()
    if not command:
        return False
    folder = root / LOCAL
    folder.mkdir(parents=True)
    conf: dict[str, Any] = {
        "kind": "local", "url": cfg.sandbox_url or "http://127.0.0.1:{port}", "ready_timeout_s": cfg.sandbox_ready_timeout_s,
    }
    (folder / CONFIG).write_text(yaml.safe_dump(conf, sort_keys=False), encoding="utf-8")
    (folder / "start.cmd").write_text(command + "\n", encoding="utf-8")
    script = folder / SCRIPT
    script.write_text(_MIGRATED_SCRIPT, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    if engine is not None:
        set_setting(engine, DEFAULT_KEY, LOCAL)
    ensure_excluded(project)
    log.info("migrated sandbox_start of %s into .mifal/sandbox/local/", project.root.name)
    return True
