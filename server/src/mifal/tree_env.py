"""The python environment of a tree whose app is shown or checked (docs/phone-audit.md, "Which code is shown", #1485).

`uv run mifal serve` in a worktree must load the `mifal` of that worktree, not the editable install of the running
service. The environment made here is a throwaway venv in the caller's scratch folder: one `.pth` file puts the tree's
`server/src` first and then a folder of packages. A folder listed in a `.pth` does not process its own `.pth` files, so
the editable install of the main checkout never loads. The packages are the service's own when the tree's
`server/uv.lock` equals the running one; otherwise `uv sync --frozen --no-install-project` builds them in the scratch
folder (time limit `SYNC_TIMEOUT_S`). `uv` is never pointed at the environment of the service: it is never changed."""

from __future__ import annotations

import shutil
import subprocess
import sysconfig
import venv
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .runtime import wall
from .vcs import git_safe

SYNC_TIMEOUT_S = 180.0
PROBE_TIMEOUT_S = 60.0
#: the variables this module sets, and the ones that would point a tree's python at another one
SET_KEYS = ("UV_PROJECT_ENVIRONMENT", "UV_NO_SYNC", "UV_FROZEN", "PYTHONDONTWRITEBYTECODE")
DROP_KEYS = ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")

Run = Callable[..., "subprocess.CompletedProcess[str]"]


def _walled_run(cmd: "list[str]", **kwargs) -> "subprocess.CompletedProcess[str]":
    """`subprocess.run` inside the wall of the current step (#1472): `uv sync` can run build hooks and `uv run python`
    imports the tree's own code, so neither may start outside it. No wall in scope: as it is."""
    return subprocess.run(wall.wrapped(cmd), **kwargs)


#: how `uv` is run (tests replace it)
RUN: Run = _walled_run


class TreeEnvError(Exception):
    """The tree's own environment could not be made, or it loads the wrong code. `str(exc)` is the reason for the reader."""


@dataclass
class TreeEnv:
    env: dict[str, str]
    #: the folder of the `mifal` package the tree's app must load; None for a tree that is not mifal's own server
    code_dir: Path | None = None
    #: HEAD of the tree ("" when it is not a git checkout)
    commit: str = ""


def tree_has_server(tree: Path) -> bool:
    return (tree / "server" / "src" / "mifal").is_dir()


def running_code_dir() -> Path:
    import mifal

    return Path(mifal.__file__).resolve().parent


def running_lock() -> Path | None:
    """The `server/uv.lock` of the checkout the running service imports `mifal` from; None when there is none."""
    lock = running_code_dir().parents[1] / "uv.lock"
    return lock if lock.is_file() else None


def same_lock(tree: Path) -> bool:
    mine, theirs = running_lock(), tree / "server" / "uv.lock"
    try:
        return mine is not None and theirs.is_file() and mine.read_bytes() == theirs.read_bytes()
    except OSError:
        return False


def head_commit(tree: Path) -> str:
    try:
        out = git_safe.run(["git", "rev-parse", "HEAD"], cwd=tree, capture_output=True, text=True, timeout=30, check=True)
        return out.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def _site_packages(venv_dir: Path) -> Path:
    found = sorted(venv_dir.glob("lib/python*/site-packages"))
    if not found:
        raise TreeEnvError(f"the environment at {venv_dir} has no site-packages")
    return found[0]


def _own_packages(tree: Path, scratch: Path, env: dict[str, str], run: Run, timeout_s: float) -> Path:
    """`uv sync` of the tree's lock into a folder of the scratch: the packages, not the project."""
    target = scratch / "tree-packages"
    sync_env = {**env, "UV_PROJECT_ENVIRONMENT": str(target)}
    for key in ("UV_NO_SYNC", "UV_FROZEN"):
        sync_env.pop(key, None)
    uv = shutil.which("uv", path=env.get("PATH")) or "uv"
    cmd = [uv, "sync", "--frozen", "--no-install-project"]
    try:
        done = run(cmd, cwd=tree / "server", env=sync_env, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise TreeEnvError(f"the tree's own packages took longer than {int(timeout_s)} s (`uv sync`)") from None
    except OSError as exc:
        raise TreeEnvError(f"the tree's own packages could not be made: {exc}") from None
    if done.returncode != 0:
        tail = " ".join(((done.stderr or "") + (done.stdout or "")).split())[-300:]
        raise TreeEnvError(f"the tree's own packages could not be made (`uv sync` exit {done.returncode}): {tail}")
    return _site_packages(target)


def tree_env(
    tree: Path, scratch: Path, env: dict[str, str], *, run: Run | None = None, sync_timeout_s: float = SYNC_TIMEOUT_S,
) -> TreeEnv:
    """`env` for running the app of `tree` (a checkout root) so that it imports the tree's own `mifal`. Raises
    `TreeEnvError` with the reason when the packages cannot be made in time or the probe finds other code.
    A tree without `server/src/mifal` (another repo) gets none of the variables: it never uses mifal's environment."""
    run = run or RUN
    out = {k: v for k, v in env.items() if k not in DROP_KEYS and k not in SET_KEYS}
    tree = tree.resolve()
    if not tree_has_server(tree):
        return TreeEnv(out)
    src = tree / "server" / "src"
    packages = Path(sysconfig.get_paths()["purelib"]) if same_lock(tree) else _own_packages(tree, scratch, out, run, sync_timeout_s)
    overlay = scratch / "tree-env"
    shutil.rmtree(overlay, ignore_errors=True)
    try:
        venv.EnvBuilder(with_pip=False, symlinks=True).create(overlay)
        (_site_packages(overlay) / "mifal-tree.pth").write_text(f"{src}\n{packages}\n", encoding="utf-8")
        script = overlay / "bin" / "mifal"
        script.write_text(f"#!{overlay / 'bin' / 'python'}\nfrom mifal.cli import app\n\nif __name__ == '__main__':\n    app()\n", encoding="utf-8")
        script.chmod(0o755)
    except OSError as exc:
        raise TreeEnvError(f"the environment of the tree could not be made: {exc}") from None
    out.update({
        "UV_PROJECT_ENVIRONMENT": str(overlay), "UV_NO_SYNC": "1", "UV_FROZEN": "1", "PYTHONDONTWRITEBYTECODE": "1",
    })
    result = TreeEnv(out, code_dir=src / "mifal", commit=head_commit(tree))
    probe(tree, result, run)
    return result


def probe(tree: Path, result: TreeEnv, run: Run | None = None) -> None:
    """Ask the environment where `import mifal` comes from; `TreeEnvError` when that is not the tree's `server/src`."""
    run = run or RUN
    uv = shutil.which("uv", path=result.env.get("PATH")) or "uv"
    cmd = [uv, "run", "python", "-c", "import mifal; print(mifal.__file__)"]
    try:
        done = run(cmd, cwd=tree / "server", env=result.env, capture_output=True, text=True, timeout=PROBE_TIMEOUT_S)
    except (subprocess.SubprocessError, OSError) as exc:
        raise TreeEnvError(f"the code of the tree could not be checked: {type(exc).__name__}") from None
    lines = (done.stdout or "").strip().splitlines()
    found = Path(lines[-1]).resolve().parent if done.returncode == 0 and lines else None
    if found != result.code_dir:
        raise TreeEnvError(
            f"the app would run other server code than the tree's: expected {result.code_dir}, found {found or 'nothing'}"
        )


def apply_expect(env: dict[str, str], result: TreeEnv) -> None:
    """Tell the Playwright side which code the started app must report on `/api/health`."""
    if result.code_dir is not None:
        env["PHONE_AUDIT_EXPECT_CODE"] = str(result.code_dir)
        if result.commit:
            env["PHONE_AUDIT_EXPECT_COMMIT"] = result.commit
