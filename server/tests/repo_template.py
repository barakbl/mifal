"""A git repo built once per process (xdist worker) and copied for each test, instead of 7-10 `git` processes each.

`make_repo` / `make_git_repo` call `copy_repo`. The template lives in a scratch dir, is never handed to a test, and its
file hash is checked at the end of the session (`assert_untouched`, called from conftest). Anything unusual (the target
or its bare origin already exists) takes the slow path through `None`.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

_template: dict[str, Path] = {}
_files_at_build: dict[str, dict[str, str]] = {}
#: no background maintenance after a commit or fetch: it writes lock and pack files into the template on its own time
_QUIET = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *_QUIET, *args], cwd=cwd, check=True, capture_output=True, text=True)


def _build(origin: bool) -> Path:
    key = "origin" if origin else "plain"
    if key in _template:
        return _template[key]
    base = Path(tempfile.mkdtemp(prefix="mifal-test-template-")).resolve()
    proj = base / "proj"
    proj.mkdir()
    _git("init", "--template=", "-b", "main", cwd=proj)
    _git("config", "user.email", "t@example.com", cwd=proj)
    _git("config", "user.name", "Test", cwd=proj)
    (proj / "README.md").write_text("# demo\n")
    (proj / ".gitignore").write_text(".mifal/\n")
    _git("add", "-A", cwd=proj)
    _git("commit", "-m", "init", cwd=proj)
    if origin:
        _git("clone", "--template=", "--bare", str(proj), str(base / "origin.git"), cwd=base)
        _git("remote", "add", "origin", str(base / "origin.git"), cwd=proj)
        _git("fetch", "origin", cwd=proj)
        _git("branch", "--set-upstream-to=origin/main", "main", cwd=proj)
    _template[key] = base
    _files_at_build[key] = _files(base)
    return base


def _files(base: Path) -> dict[str, str]:
    """Every path under `base` with a hash of its content (empty for a folder)."""
    out: dict[str, str] = {}
    for p in sorted(base.rglob("*")):
        content = str(p.readlink()).encode() if p.is_symlink() else p.read_bytes() if p.is_file() else b""
        out[str(p.relative_to(base))] = hashlib.sha256(content).hexdigest()
    return out


def copy_repo(root: Path, bare: Path | None) -> bool:
    """Copy the template to `root` (and its bare origin to `bare`, when given) and point the two remotes at the copies.
    False when the slow path must be used instead (nothing was written then)."""
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        return False
    if bare is not None and bare.exists():
        return False
    base = _build(bare is not None)
    root.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(base / "proj", root, symlinks=True, dirs_exist_ok=True)
    if bare is not None:
        shutil.copytree(base / "origin.git", bare, symlinks=True)
        for cfg, old, new in ((root / ".git" / "config", base / "origin.git", bare),
                              (bare / "config", base / "proj", root)):
            cfg.write_text(cfg.read_text().replace(str(old), str(new)))
    return True


def cleanup() -> None:
    """Remove every template folder (their path is per process; nothing else uses them)."""
    for base in _template.values():
        shutil.rmtree(base, ignore_errors=True)
    _template.clear()
    _files_at_build.clear()


def assert_untouched() -> None:
    """No test wrote into a template: raises AssertionError naming the template and the files that changed."""
    for key, base in _template.items():
        before, now = _files_at_build[key], _files(base)
        changes = [f"{'added' if f not in before else 'removed' if f not in now else 'changed'} {f}"
                   for f in sorted(before.keys() | now.keys()) if before.get(f) != now.get(f)]
        assert not changes, f"the {key} test repo template was modified: {', '.join(changes[:20])}"
