"""Files into the Lab's box and results out of it (#1463, docs/lab.md, "Files in and out").

**In** (`open_box`): a clean copy of the repo at a chosen commit (`lab_copy`: no remote, nothing newer than the commit) and
copies of the past runs the experiment names, with secrets removed by the redaction mifal already uses. Everything is written
as one tar in the Lab's marked temporary folder, measured against the box's room first, streamed into the box through
`docker exec -i ... tar -x` (`Box.put`), and the temporary folder is removed before the agent starts. Layout in the box:
`/work/repo`, `/work/runs/<ticket>/<run>/...` and an empty `/work/out` for the results.

**Out** (`collect`): the helper in the box writes the regular files of `/work/out` as one tar. The host treats that tar as
hostile (the helper runs as the agent's own user): it never extracts it. `read_results` checks every member again (type, name,
size, count, text, secrets) and `store` writes the good ones itself, with new files, into a staging folder that is renamed once
to `.mifal/runtime/_lab/<experiment>/results/`. Nothing collected is ever run or applied by mifal.

No FastAPI here, no model, no command: #1464's agent is the first caller."""

from __future__ import annotations

import contextlib
import errno
import io
import json
import logging
import os
import re
import shutil
import stat
import tarfile
import tempfile
import threading
import unicodedata
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import lab_box, lab_copy
from .config import Project
from .lab_box import BoxError
from .runtime.agent_sdk import is_secret_name
from .runtime.paths import LAB_DIR, RuntimePaths
from .runtime.redact import Redactor, project_redactor
from .service import pid_alive
from .util import atomic_write

log = logging.getLogger(__name__)

BLOCK = 4096  # a file or a folder in memory takes whole pages
OWNER = 1000  # the box's tool user
RUN_FILE_BYTES = 20 * 1024 * 1024  # a past run's file over this is left out
NAME_CHARS, NAME_PARTS = 200, 10
LEFT_OUT_NAMES = 5000  # what is listed by name (the helper walks at most as many entries); the rest is only counted
INCOMING = re.compile(r"^\.incoming-(\d+)-")
RESULTS = "results"
NEXT_FEWER = "name fewer past runs, or explore a smaller repo"


@dataclass(frozen=True)
class RunRef:
    ticket: int
    run: int


@dataclass
class LeftOut:
    """Files that were not taken, each with the reason; at most `LEFT_OUT_NAMES` by name, the rest counted."""

    items: list[dict[str, str]] = field(default_factory=list)
    more: int = 0

    def add(self, path: str, why: str) -> None:
        if len(self.items) < LEFT_OUT_NAMES:
            self.items.append({"path": shown(path), "why": why})
        else:
            self.more += 1


@dataclass
class Filled:
    """A box that holds the files; `inputs` is what `inputs.json` says."""

    box: lab_box.Box
    commit: str
    left_out: list[dict[str, str]]
    more: int
    inputs: dict[str, Any]


@dataclass
class Results:
    """What `read_results` took from a tar: the redacted files and what was left out (and why)."""

    files: list[tuple[str, bytes]] = field(default_factory=list)
    left_out: LeftOut = field(default_factory=LeftOut)
    broken: str = ""  # the tar ended early or was not readable: the files before that point were kept


@dataclass
class Collected:
    folder: Path
    files: list[str]
    left_out: list[dict[str, str]]
    more: int
    broken: str


def shown(name: str) -> str:
    """A name for a list: one line, printable, cut."""
    clean = "".join(c if c.isprintable() else "?" for c in name.encode("utf-8", "replace").decode("utf-8", "replace"))
    return clean[:NAME_CHARS]


def human(n: int) -> str:
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{max(1, -(-n // 1024**2))} MB"


def rounded(n: int) -> int:
    return -(-n // BLOCK) * BLOCK


def room() -> int:
    """What the copy of the repo and the past runs may take: `/work` without the reserve for the agent's own work."""
    return lab_box.WORK_BYTES - lab_box.WORK_RESERVE_BYTES


def too_big(need: int) -> BoxError:
    return BoxError(
        f"the copy of the repo and the past runs needs {human(need)}, and the box has room for {human(room())}",
        f"{NEXT_FEWER}; a repo that needs more than {human(room())} alone cannot be explored in the box",
    )


# ---- the folder of one experiment ----


def lab_folder(paths: RuntimePaths, experiment: int) -> Path:
    """`.mifal/runtime/_lab/<experiment>/`, made if needed. Neither it nor `_lab` may be a link: nothing is written through one."""
    top = paths.root / LAB_DIR
    folder = paths.lab_dir(experiment)
    for path in (top, folder):
        if path.is_symlink():
            raise BoxError(f"{path} is a link", "remove the link; the Lab writes its files only in real folders")
        path.mkdir(exist_ok=True, parents=True)
    root = paths.root.resolve()
    if root not in folder.resolve().parents:
        raise BoxError(f"{folder} is outside {root}", "remove the link; the Lab writes its files only in real folders")
    return folder


# ---- in ----


def _tree(root: Path, left: LeftOut | None = None, prefix: str = "") -> list[tuple[str, Path, os.stat_result]]:
    """Every entry under `root` (own stack, parents before children, sorted), links not followed: (relative name, path, lstat)."""
    found: list[tuple[str, Path, os.stat_result]] = []
    stack = [""]
    while stack:
        rel = stack.pop()
        base = root / rel if rel else root
        try:
            names = sorted(os.listdir(base))
        except OSError as exc:
            if left is not None:
                left.add(f"{prefix}{rel}", f"not readable ({exc.__class__.__name__})")
            continue
        subs = []
        for name in names:
            child = f"{rel}/{name}" if rel else name
            try:
                st = os.lstat(root / child)
            except OSError:
                if left is not None:
                    left.add(f"{prefix}{child}", "not readable")
                continue
            found.append((child, root / child, st))
            if stat.S_ISDIR(st.st_mode):
                subs.append(child)
        stack.extend(reversed(subs))
    return found


def _run_files(run_dir: Path, prefix: str, left: LeftOut) -> list[tuple[str, Path, int]]:
    """The files of a past run that may go in: regular, not a secret file, not over `RUN_FILE_BYTES`. The rest is listed."""
    out = []
    for rel, path, st in _tree(run_dir, left, prefix):
        if stat.S_ISDIR(st.st_mode):
            continue
        if stat.S_ISLNK(st.st_mode):
            left.add(f"{prefix}{rel}", "a link")
        elif not stat.S_ISREG(st.st_mode):
            left.add(f"{prefix}{rel}", "not a regular file")
        elif any(is_secret_name(part) for part in rel.split("/")):
            left.add(f"{prefix}{rel}", "a secret file")
        elif st.st_size > RUN_FILE_BYTES:
            left.add(f"{prefix}{rel}", f"over {RUN_FILE_BYTES // (1024 * 1024)} MB")
        else:
            out.append((rel, path, st.st_size))
    return out


def _measure(repo: Path) -> int:
    return sum(BLOCK if not stat.S_ISREG(st.st_mode) else rounded(st.st_size) for _r, _p, st in _tree(repo)) + BLOCK


def _info(name: str, kind: bytes, mode: int, size: int = 0, mtime: float = 0) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type, info.mode, info.size, info.mtime = kind, mode, size, int(mtime)
    info.uid = info.gid = OWNER
    return info


def _add_file(tar: tarfile.TarFile, name: str, path: Path, st: os.stat_result) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        now = os.fstat(fh.fileno())
        if not stat.S_ISREG(now.st_mode):
            return
        tar.addfile(_info(name, tarfile.REGTYPE, (now.st_mode & 0o777) | 0o600, now.st_size, now.st_mtime), fh)


def _text_of(data: bytes) -> str | None:
    """The text of a file, or None when it is not text (a NUL byte, or not UTF-8)."""
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def build_tar(
    tar_path: Path, repo: Path, runs: Sequence[tuple[RunRef, Path]], redactor: Redactor, left: LeftOut,
) -> dict[str, Any]:
    """Write `tar_path`: `repo/`, `runs/<ticket>/<run>/` (redacted text only) and an empty `out/`. Runs in a thread. A run file
    that is not text is left out and listed. Returns what went in."""
    stats: dict[str, Any] = {"runs": [], "repo_files": 0}
    with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as tar:
        tar.addfile(_info("repo", tarfile.DIRTYPE, 0o755))
        for rel, path, st in _tree(repo):
            name = f"repo/{rel}"
            if stat.S_ISDIR(st.st_mode):
                tar.addfile(_info(name, tarfile.DIRTYPE, (st.st_mode & 0o777) | 0o700))
            elif stat.S_ISLNK(st.st_mode):
                info = _info(name, tarfile.SYMTYPE, 0o777)
                info.linkname = os.readlink(path)
                tar.addfile(info)
            elif stat.S_ISREG(st.st_mode):
                _add_file(tar, name, path, st)
                stats["repo_files"] += 1
        made: set[str] = set()
        for ref, run_dir in runs:
            prefix = f"runs/{ref.ticket}/{ref.run}"
            taken = 0
            for rel in ("runs", f"runs/{ref.ticket}", prefix):
                if rel not in made:
                    made.add(rel)
                    tar.addfile(_info(rel, tarfile.DIRTYPE, 0o755))
            for rel, path, _size in _run_files(run_dir, f"{prefix}/", left):
                for parent in _parents(f"{prefix}/{rel}"):
                    if parent not in made:
                        made.add(parent)
                        tar.addfile(_info(parent, tarfile.DIRTYPE, 0o755))
                data = _read_small(path)
                text = _text_of(data) if data is not None else None
                if text is None:
                    left.add(f"{prefix}/{rel}", "not text" if data is not None else "not readable")
                    continue
                body = redactor.text(text).encode("utf-8")
                info = _info(f"{prefix}/{rel}", tarfile.REGTYPE, 0o644, len(body), os.lstat(path).st_mtime)
                tar.addfile(info, io.BytesIO(body))
                taken += 1
            stats["runs"].append({"ticket": ref.ticket, "run": ref.run, "files": taken})
        tar.addfile(_info("out", tarfile.DIRTYPE, 0o755))
    return stats


def _parents(name: str) -> list[str]:
    parts = name.split("/")[:-1]
    return ["/".join(parts[: i + 1]) for i in range(len(parts))]


def _read_small(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            return None
        return fh.read(RUN_FILE_BYTES + 1)[:RUN_FILE_BYTES]


def _commit_of(root: Path, commit: str) -> str:
    if not commit or len(commit) > 200 or re.search(r"[\s\0]", commit):
        raise BoxError(f"{shown(commit) or 'an empty text'} is not a commit", "name a commit of the repo, such as a hash")
    try:
        full = lab_copy.git(root, "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}").stdout.strip()
    except lab_copy.CopyError:
        raise BoxError(f"the commit {shown(commit)} is not in the repo", "name a commit that exists in the repo (git log)") from None
    return full


def _runs_found(paths: RuntimePaths, runs: Sequence[RunRef]) -> list[tuple[RunRef, Path]]:
    found: list[tuple[RunRef, Path]] = []
    seen: set[RunRef] = set()
    root = paths.root.resolve()
    for ref in runs:
        if ref in seen:
            continue
        seen.add(ref)
        folder = paths.run_dir(str(ref.ticket), ref.run)
        if ref.ticket < 1 or ref.run < 1 or folder.is_symlink() or not folder.is_dir() or root not in folder.resolve().parents:
            raise BoxError(f"run {ref.run} of ticket {ref.ticket} is not there", "name a run that exists (mifal run list)")
        found.append((ref, folder))
    return found


def _host_error(exc: OSError) -> BoxError:
    if exc.errno == errno.ENOSPC:
        return BoxError("the disk of this computer is full, so the copy could not be made", "free some disk space")
    return BoxError(f"the files could not be copied: {exc.strerror or exc}", "mifal doctor")


@contextlib.asynccontextmanager
async def open_box(
    project: Project, experiment: int, commit: str, runs: Sequence[RunRef] = (), say: Callable[[str], None] | None = None,
    *, base: Path | None = None,
) -> AsyncIterator[Filled]:
    """A checked box that holds `/work/repo` (the repo at `commit`, nothing newer), the named past runs under `/work/runs` and an
    empty `/work/out`. The box (and nothing of the copy on the host) is removed when the block ends, however it ends. Raises
    `BoxError` (what and next) for Docker missing or not running, an unknown commit or run, and a copy that does not fit."""
    say = say or (lambda _msg: None)
    await lab_box.require_docker()
    paths = RuntimePaths(project)
    await lab_copy.in_thread(lab_copy.clean_up, base)
    await lab_copy.in_thread(clean_incoming, paths.root)
    full = await lab_copy.in_thread(_commit_of, project.root, commit)
    found = _runs_found(paths, runs)
    redactor = project_redactor(project)
    left = LeftOut()
    async with contextlib.AsyncExitStack() as stack:
        try:
            async with lab_copy.clean_copy(project.root, lab_copy.At(start_commit=str(full)), base=base) as copy:
                say("measuring the copy")
                estimate = await lab_copy.in_thread(_estimate, copy.repo, found)
                if estimate > room():
                    raise too_big(int(estimate))  # nothing is made in Docker for a copy that cannot fit
                tar_path = copy.root / "in.tar"
                say("writing the copy")
                stats = await lab_copy.in_thread(build_tar, tar_path, copy.repo, found, redactor, left)
                box = await stack.enter_async_context(lab_box.Box.open(str(experiment), say))
                say("putting the files in the box")
                try:
                    await box.put(tar_path)
                except lab_box.NoSpace:
                    raise BoxError(
                        f"the copy of the repo and the past runs did not fit: it was estimated at {human(int(estimate))}, "
                        f"and the box has room for {human(room())}", NEXT_FEWER,
                    ) from None
        except lab_copy.CopyError as exc:
            raise BoxError(f"the copy of the repo could not be made: {exc}", "mifal doctor") from None
        except OSError as exc:
            raise _host_error(exc) from None
        inputs = {
            "commit": str(full), "runs": stats["runs"], "repo_files": stats["repo_files"], "left_out": left.items,
            "more": left.more, "at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            folder = await lab_copy.in_thread(lab_folder, paths, experiment)
            await lab_copy.in_thread(atomic_write, folder / "inputs.json", json.dumps(inputs, indent=2) + "\n")
        except OSError as exc:
            raise _host_error(exc) from None
        yield Filled(box=box, commit=str(full), left_out=left.items, more=left.more, inputs=inputs)


@contextlib.asynccontextmanager
async def repo_tar(project: Project, commit: str, say: Callable[[str], None] | None = None, *, base: Path | None = None) -> AsyncIterator[tuple[Path, str]]:
    """#1465: the repo at `commit` (nothing newer, no remote) as one tar of the layout of `open_box` (`repo/` and an empty `out/`), in the
    Lab's marked temporary folder, for as long as the block lasts. Yields `(the tar, the full commit)`. A bring-your-own test puts the
    same tar into every box it opens, so both sides start from the same files. Raises `BoxError` like `open_box`."""
    say = say or (lambda _msg: None)
    paths = RuntimePaths(project)
    await lab_copy.in_thread(lab_copy.clean_up, base)
    await lab_copy.in_thread(clean_incoming, paths.root)
    full = await lab_copy.in_thread(_commit_of, project.root, commit)
    redactor = project_redactor(project)
    try:
        async with lab_copy.clean_copy(project.root, lab_copy.At(start_commit=str(full)), base=base) as copy:
            say("measuring the copy")
            estimate = await lab_copy.in_thread(_estimate, copy.repo, [])
            if estimate > room():
                raise too_big(int(estimate))
            tar_path = copy.root / "in.tar"
            say("writing the copy")
            await lab_copy.in_thread(build_tar, tar_path, copy.repo, [], redactor, LeftOut())
            yield tar_path, str(full)
    except lab_copy.CopyError as exc:
        raise BoxError(f"the copy of the repo could not be made: {exc}", "mifal doctor") from None
    except OSError as exc:
        raise _host_error(exc) from None


def build_out_tar(tar_path: Path, files: Sequence[tuple[str, bytes]], script: tuple[str, str] | None = None) -> None:
    """#1465: a tar that puts `files` (name, body) under `out/` in the box, and `script` (name, text) as an executable file in `/work`.
    Runs in a thread. The names come from `read_results`, so they are plain and relative."""
    with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as tar:
        made: set[str] = set()
        if script is not None:
            body = script[1].encode("utf-8")
            tar.addfile(_info(script[0], tarfile.REGTYPE, 0o755, len(body)), io.BytesIO(body))
        for name, body in files:
            for parent in _parents(f"out/{name}"):
                if parent not in made:
                    made.add(parent)
                    tar.addfile(_info(parent, tarfile.DIRTYPE, 0o755))
            tar.addfile(_info(f"out/{name}", tarfile.REGTYPE, 0o644, len(body)), io.BytesIO(body))


def _estimate(repo: Path, runs: Sequence[tuple[RunRef, Path]]) -> int:
    total = _measure(repo) + BLOCK
    for ref, folder in runs:
        files = _run_files(folder, f"runs/{ref.ticket}/{ref.run}/", LeftOut())
        total += BLOCK * 3 + sum(rounded(size) for _r, _p, size in files)
    return total


# ---- out ----


def bad_name(name: str, redactor: Redactor) -> str | None:
    """Why a name from the box may not be stored, or None. Relative, plain, short, not a secret file, no secret in it."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return "the name is not text"
    if not name:
        return "the name is empty"
    if len(name) > NAME_CHARS:
        return f"the name is longer than {NAME_CHARS} characters"
    if "\\" in name or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in name):
        return "the name has an unusual character"
    if name.startswith("/"):
        return "the name is not relative"
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "the name leaves the folder"
    if len(parts) > NAME_PARTS:
        return f"deeper than {NAME_PARTS} folders"
    if any(is_secret_name(p) for p in parts):
        return "a secret file"
    if redactor.text(name) != name:
        return "a secret in the name"
    return None


def read_results(
    data: bytes, redactor: Redactor, *, max_files: int | None = None, max_bytes: int | None = None,
) -> Results:
    """The files of one tar from the box, checked member by member. The tar is hostile: nothing is extracted. Only regular files
    that are not sparse; names plain and unique; text only, redacted; at most `max_files` files and `max_bytes` bytes (the larger
    of the raw and the redacted size). A file that does not fit is left out and listed; smaller ones after it are still taken.
    A tar that is cut off or broken keeps the good files before the break."""
    max_files = lab_box.MAX_RESULT_FILES if max_files is None else max_files
    max_bytes = lab_box.MAX_RESULT_BYTES if max_bytes is None else max_bytes
    out = Results()
    if not data:
        out.broken = "nothing came out of the box"
        return out
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:")  # no compression: a gzip stream is not accepted
    except (tarfile.TarError, EOFError, OSError, ValueError) as exc:
        out.broken = f"the results are not a readable tar ({exc.__class__.__name__})"
        return out
    keys_file: set[str] = set()
    keys_dir: set[str] = set()
    used = 0
    with tf:
        while True:
            try:
                member = tf.next()
            except (tarfile.TarError, EOFError, OSError, ValueError, UnicodeError) as exc:
                out.broken = f"the results are cut off or broken ({exc.__class__.__name__}); the files before are kept"
                break
            if member is None:
                break
            name = member.name
            if member.isdir():
                continue
            why = bad_name(name, redactor)
            if why is None and member.type in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                why = "a link"
            elif why is None and (member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.issparse()):
                why = "not a regular file"
            if why is not None:
                out.left_out.add(redactor.text(name), why)
                continue
            size = member.size
            if member.offset_data + size > len(data):
                out.broken = "the results are cut off; the files before are kept"
                out.left_out.add(redactor.text(name), "cut off")
                break
            key = unicodedata.normalize("NFC", name).casefold()
            keys = ["/".join(key.split("/")[: i + 1]) for i in range(len(key.split("/")))]
            if key in keys_file or key in keys_dir or any(k in keys_file for k in keys[:-1]):
                out.left_out.add(redactor.text(name), "the name clashes with another one")
                continue
            if size > max_bytes:
                out.left_out.add(name, f"over {max_bytes // (1024 * 1024)} MB")
                continue
            if len(out.files) >= max_files:
                out.left_out.add(name, f"over {max_files} files")
                continue
            if used + size > max_bytes:
                out.left_out.add(name, f"over {max_bytes // (1024 * 1024)} MB in all")
                continue
            fh = tf.extractfile(member)
            raw = fh.read(size) if fh is not None else b""
            text = _text_of(raw)
            if text is None:
                out.left_out.add(name, "not text")
                continue
            body = redactor.text(text).encode("utf-8")
            if used + max(len(raw), len(body)) > max_bytes:
                out.left_out.add(name, f"over {max_bytes // (1024 * 1024)} MB in all")
                continue
            used += max(len(raw), len(body))
            keys_file.add(key)
            keys_dir.update(keys[:-1])
            out.files.append((name, body))
    return out


_live_incoming: set[Path] = set()
_live_lock = threading.Lock()


def _remove(path: Path) -> None:
    def fix(func: Callable[[str], object], target: str, _exc: object) -> None:
        os.chmod(target, 0o700)
        func(target)

    shutil.rmtree(path, onerror=fix)  # type: ignore[arg-type]


def _write_new(path: Path, data: bytes) -> None:
    """A new file only (`O_EXCL`, never through a link), readable by this user alone."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def store(paths: RuntimePaths, experiment: int, results: Results, extra: dict[str, Any] | None = None) -> Path:
    """Write the files of `results` in a staging folder in the experiment's folder, then rename it to `results/` (a second
    collection replaces the first). The staging folder is removed on every failure; when the new folder did not arrive, the earlier
    `results/` is put back first. Returns the `results/` folder."""
    lab = lab_folder(paths, experiment)
    staging = Path(tempfile.mkdtemp(prefix=f".incoming-{os.getpid()}-", dir=lab))
    old = staging.with_name(staging.name + "-old")
    with _live_lock:
        _live_incoming.update({staging, old})
    try:
        files = staging / "files"
        files.mkdir(mode=0o700)
        for name, data in results.files:
            where = files
            *folders, last = name.split("/")
            for part in folders:
                where = where / part
                with contextlib.suppress(FileExistsError):
                    where.mkdir(mode=0o700)
            _write_new(where / last, data)
        manifest = {
            "files": [{"path": n, "bytes": len(d)} for n, d in results.files], "left_out": results.left_out.items,
            "more": results.left_out.more, "broken": results.broken, **(extra or {}),
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        _write_new(staging / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
        target = lab / RESULTS
        if os.path.lexists(target):
            if target.is_symlink() or not target.is_dir():
                target.unlink()
            else:
                os.rename(target, old)
        os.rename(staging, target)
        return target
    finally:
        target = lab / RESULTS
        restored = True
        if os.path.lexists(old) and not os.path.lexists(target):
            try:
                os.rename(old, target)  # the new folder did not arrive: the earlier results come back
            except OSError as exc:
                restored = False
                log.warning("could not put the earlier results back from %s: %s", old, exc)
        for path in (staging, old):
            if path == old and not restored:
                continue  # kept: the next clean-up tries again
            if os.path.lexists(path):
                if path.is_symlink():
                    path.unlink()
                else:
                    _remove(path)
        with _live_lock:
            _live_incoming.difference_update({staging, old})


def _newest(paths: list[Path]) -> Path | None:
    best: tuple[float, Path] | None = None
    for path in paths:
        try:
            when = path.stat().st_mtime
        except OSError:
            continue
        if best is None or when > best[0]:
            best = (when, path)
    return best[1] if best else None


def clean_incoming(runtime_root: Path) -> list[Path]:
    """Remove the staging folders a crash left in `_lab/<n>/` (`.incoming-<pid>-...`): real folders whose process is gone, or
    is this one and holds none. A folder of another live process stays. A `...-old` folder is the earlier `results/` that `store`
    moved away: when `results/` is missing (a stop between the two moves) the newest one is moved back, not removed."""
    removed: list[Path] = []
    try:
        experiments = sorted(os.listdir(runtime_root / LAB_DIR))
    except OSError:
        return removed
    for exp in experiments:
        folder = runtime_root / LAB_DIR / exp
        if not exp.isdigit() or folder.is_symlink() or not folder.is_dir():
            continue
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        stale: list[Path] = []
        for name in names:
            m = INCOMING.match(name)
            path = folder / name
            if m is None or path.is_symlink() or not path.is_dir():
                continue
            pid = int(m.group(1))
            with _live_lock:
                mine = path in _live_incoming
            if mine or (pid != os.getpid() and pid_alive(pid)):
                continue
            stale.append(path)
        earlier = _newest([p for p in stale if p.name.endswith("-old")])
        if earlier is not None and not os.path.lexists(folder / RESULTS):
            try:
                os.rename(earlier, folder / RESULTS)
                stale.remove(earlier)
            except OSError as exc:
                log.warning("could not put the earlier results back from %s: %s", earlier, exc)
                stale.remove(earlier)  # kept for the next clean-up
        for path in stale:
            try:
                _remove(path)
            except OSError as exc:
                log.warning("could not remove the Lab's staging folder %s: %s", path, exc)
                continue
            removed.append(path)
    return removed


def _helper_list(err: bytes, redactor: Redactor) -> tuple[list[dict[str, str]], int]:
    """What the helper in the box says it left out. Untrusted: kept only as short redacted text."""
    lines = err.decode("utf-8", "replace").strip().splitlines()
    try:
        said = json.loads(lines[-1]) if lines else None
    except ValueError:
        said = None
    if not isinstance(said, dict):
        if lines:
            return [{"path": "(the box's list)", "why": "the list of files the box left out could not be read"}], 0
        return [], 0
    items = []
    for item in (said.get("left_out") if isinstance(said.get("left_out"), list) else [])[:LEFT_OUT_NAMES]:
        if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("why"), str):
            items.append({"path": shown(redactor.text(item["path"])), "why": shown(redactor.text(item["why"]))})
    more = said.get("more")
    return items, more if isinstance(more, int) and not isinstance(more, bool) and more >= 0 else 0


async def collect(project: Project, experiment: int, box: lab_box.Box, *, end: bool = True) -> Collected:
    """End everything the agent started in the box (unless `end` is false: a snapshot while it works), read `/work/out`, check and
    redact it, and store it under `.mifal/runtime/_lab/<experiment>/results/`. A file that is not taken is listed with the reason,
    never silently dropped."""
    paths = RuntimePaths(project)
    redactor = project_redactor(project)
    done = await box.take() if end else await box.take(False)
    results = await lab_copy.in_thread(read_results, done.out, redactor)
    assert isinstance(results, Results)
    listed, more = _helper_list(done.err, redactor)
    for item in listed:
        results.left_out.add(item["path"], item["why"])
    results.left_out.more += more
    try:
        folder = await lab_copy.in_thread(store, paths, experiment, results)
    except OSError as exc:
        raise _host_error(exc) from None
    assert isinstance(folder, Path)
    return Collected(
        folder=folder, files=[n for n, _d in results.files], left_out=results.left_out.items, more=results.left_out.more,
        broken=results.broken,
    )


def stored_files(project: Project, experiment: int) -> dict[str, str]:
    """The files `collect` stored last, by name (the names are the ones under `/work/out`). Nothing stored: an empty dict. A file
    that cannot be read is left out; nothing is read through a link."""
    root = RuntimePaths(project).lab_dir(experiment) / RESULTS / "files"
    out: dict[str, str] = {}
    if root.is_symlink() or not root.is_dir():
        return out
    for rel, path, st in _tree(root):
        if not stat.S_ISREG(st.st_mode) or path.is_symlink():
            continue
        data = _read_small(path)
        text = _text_of(data) if data is not None else None
        if text is not None:
            out[rel] = text
    return out


def restore_tar(project: Project, experiment: int, tar_path: Path) -> int:
    """Write the stored results as a tar that puts them back under `/work/out` (`Box.put`), for an Explore that goes on after a
    usage limit or a restart. Returns how many files went in; 0 and no file written when nothing was stored. Runs in a thread."""
    files = stored_files(project, experiment)
    if not files:
        return 0
    with tarfile.open(tar_path, "w", format=tarfile.PAX_FORMAT) as tar:
        made: set[str] = {"out"}
        tar.addfile(_info("out", tarfile.DIRTYPE, 0o755))
        for rel, text in sorted(files.items()):
            for parent in _parents(f"out/{rel}"):
                if parent not in made:
                    made.add(parent)
                    tar.addfile(_info(parent, tarfile.DIRTYPE, 0o755))
            body = text.encode("utf-8")
            tar.addfile(_info(f"out/{rel}", tarfile.REGTYPE, 0o644, len(body)), io.BytesIO(body))
    return len(files)
