"""Where `mifal lab pdf` writes the file, how it is written, and `--open` (#1456, docs/lab.md "Export to PDF")."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .cli_help import EXIT_FAILED, EXIT_NOT_FOUND, EXIT_REFUSED, EXIT_USAGE
from .cli_safe import fail
from .util import atomic_write

AGENT_ENV = "MIFAL_AGENT"
#: how long `--open` waits for the viewer's command (a viewer that stays running counts as opened)
OPEN_WAIT_S = 5


@dataclass(frozen=True)
class Target:
    path: Path
    #: the folder was chosen with --dir or the setting (a failure to write there says so)
    folder_given: bool = False
    #: mifal's own default folder: it gets a .gitignore
    default_folder: bool = False
    #: --output: the folder must exist, mifal creates nothing
    output: bool = False


def repo_folder(h, repo_id: str) -> Path:
    """The folder of the registered repo, or exit 4 with `--dir` as the next step (a server at another --url has its own folders)."""
    from .hub import Hub

    path = next((r.path for r in Hub(h, mode="headless", start_runtime=False).summaries().repos if r.id == repo_id), None)
    if path is None or not Path(path).is_dir():
        fail(f"the folder of repo {repo_id} is not on this machine", "pass --dir FOLDER (or --output FILE)", EXIT_NOT_FOUND, code="repo_folder_missing")
    return Path(path)


def _first_existing(p: Path) -> Path:
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def _expand(text: str) -> Path:
    try:
        return Path(text).expanduser()
    except RuntimeError as e:  # an unknown ~user
        fail(f"cannot read the path {text}: {e}", "give a path that exists", EXIT_USAGE, code="usage")


def plan(number: int, output: Path | None, dir_: Path | None, force: bool, repo: Path | None, setting: str) -> Target:
    """Which file is written, checked before the server is asked: `--output`, `--dir`, the setting, the default."""
    name = f"experiment-{number}.pdf"
    from_setting = False
    if output is not None:
        target = _expand(str(output)).absolute()
        t = Target(target, output=True)
    elif dir_ is not None:
        t = Target(_expand(str(dir_)).absolute() / name, folder_given=True)
    else:
        assert repo is not None
        if setting:
            from_setting = True
            folder = _expand(setting)
            chosen = (folder if folder.is_absolute() else repo / folder).absolute()
            # the setting names mifal's own folder (the field's placeholder): it gets the same .gitignore
            own = os.path.normpath(chosen) == os.path.normpath(repo.absolute() / ".mifal" / "experiments")
            t = Target(chosen / name, folder_given=True, default_folder=own)
        else:
            t = Target(repo.absolute() / ".mifal" / "experiments" / name, default_folder=True)
    target = t.path
    try:
        if target.is_dir():
            fail(f"{target} is a folder", "pass --output FILE", EXIT_USAGE, code="usage")
        if t.output:
            if not target.parent.is_dir():
                fail(f"the folder {target.parent} does not exist", "create it or choose another --output", EXIT_USAGE, code="usage")
        else:
            near = _first_existing(target.parent)
            if not near.is_dir():
                nxt = "fix lab.pdf_dir on the Settings page, or pass --dir FOLDER" if from_setting else "choose another --dir"
                fail(f"{near} is a file, not a folder", nxt, EXIT_USAGE, code="usage")
        if target.exists() and not force:
            fail(f"{target} exists", "add --force or choose --output", EXIT_REFUSED, code="file_exists")
    except OSError as e:
        fail(f"cannot look at {target}: {e.strerror or e}", "choose another --dir", EXIT_FAILED, code="write_failed")
    return t


def write(t: Target, data: bytes, force: bool) -> None:
    """Create the folder (and, for the default one, its `.gitignore`), then write the PDF."""
    nxt = "choose another folder with --dir" if not t.output else "choose another --output"
    if not t.output:
        try:
            t.path.parent.mkdir(parents=True, exist_ok=True)
            ignore = t.path.parent / ".gitignore"
            if t.default_folder and not ignore.exists():
                atomic_write(ignore, "*\n")
        except OSError as e:
            fail(f"cannot write in {t.path.parent}: {e.strerror or e}", nxt, EXIT_FAILED, code="write_failed")
    write_pdf(t.path, data, force, nxt)


def write_pdf(target: Path, data: bytes, force: bool, nxt: str = "choose another --output") -> None:
    """Write beside the target, then move into place, so no half PDF is ever left. Without --force the last step does not replace a file
    that appeared meanwhile."""
    try:
        fd, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    except OSError as e:
        fail(f"cannot write in {target.parent}: {e.strerror or e}", nxt, EXIT_FAILED, code="write_failed")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if force:
            os.replace(tmp, target)
        else:
            try:
                os.link(tmp, target)  # fails when the file exists, however late
            except FileExistsError:
                fail(f"{target} exists", "add --force or choose --output", EXIT_REFUSED, code="file_exists")
            except OSError:  # a file system without hard links: the check above is all there is
                if target.exists():
                    fail(f"{target} exists", "add --force or choose --output", EXIT_REFUSED, code="file_exists")
                os.replace(tmp, target)
    except OSError as e:
        fail(f"cannot write {target}: {e.strerror or e}", nxt, EXIT_FAILED, code="write_failed")
    finally:
        tmp.unlink(missing_ok=True)


def viewer_command() -> list[str] | None:
    """The command that opens a file in the computer's own viewer, or None when there is none (tests replace this)."""
    if sys.platform == "darwin":
        return ["open"]
    if sys.platform.startswith("win"):
        return None
    if shutil.which("xdg-open") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return ["xdg-open"]
    return None


def open_file(path: Path) -> str | None:
    """Open the file in the viewer. Returns a warning, or None when it was opened."""
    if os.environ.get(AGENT_ENV) == "1":
        return "--open does nothing inside a mifal agent"
    cmd = viewer_command()
    if not cmd:
        return f"no viewer to open the PDF with; open {path} yourself"
    try:
        proc = subprocess.Popen([*cmd, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        return f"could not start the viewer ({cmd[0]}): {e.strerror or e}; open {path} yourself"
    try:
        code = proc.wait(timeout=OPEN_WAIT_S)
    except subprocess.TimeoutExpired:
        return None  # it stays running: opened
    if code != 0:
        return f"the viewer ({cmd[0]}) failed with exit code {code}; open {path} yourself"
    return None
