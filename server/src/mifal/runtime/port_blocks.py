"""#1348: every step that can start an app gets a block of 10 free local ports and a temp folder of its own.

A block is `MIFAL_PORT_BASE` .. `MIFAL_PORT_BASE + 9` and the folder is `MIFAL_TEST_TMP`; a repo's Playwright config reads
them (docs/port-blocks.md), so `npx playwright test` of two runs never meets on one port or wipes the other's folder.

Machine-wide, like the check slots (`check_slots.py`): block `i` is a lock file `<home>/locks/port-blocks/<i>.lock` held
with `flock`. Holding the descriptor is holding the block, so two steps of any repo that share a home never get the
same one, and the OS frees the lock when mifal stops or dies. The folder `<home>/tmp/port-block-<i>/` is made when the
block is taken and removed when it is given back; `sweep` removes the ones a dead process left behind.

No free block is not an error: `lease` returns an empty lease (no variables) and the caller says so in an event."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import fcntl
import logging
import os
import shutil
import socket
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

BASE_ENV = "MIFAL_PORT_BASE"
TMP_ENV = "MIFAL_TEST_TMP"
#: ports per block, the first port of block 0 and the number of blocks (21000..30999: below the ephemeral ports
#: of Linux, macOS and Windows, and none of the usual dev ports)
BLOCK_SIZE = 10
FIRST_PORT = 21000
BLOCKS = 1000
LOCKS = "port-blocks"
TMP = "tmp"
_FOLDER = "port-block-"


@dataclass
class Lease:
    """A held block. `env` is what the step gets (empty when no block was free). `release()` gives it back, once."""

    env: dict[str, str] = field(default_factory=dict)
    index: int | None = None
    folder: Path | None = None
    _fd: int | None = None

    @property
    def held(self) -> bool:
        return self._fd is not None

    @property
    def base(self) -> int | None:
        return None if self.index is None else block_base(self.index)

    def release(self) -> None:
        """Remove the folder, then free the block. Safe to call twice; never raises."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(fd)

    def __enter__(self) -> Lease:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


def block_base(index: int) -> int:
    return FIRST_PORT + index * BLOCK_SIZE


def _locks_dir(home: Path) -> Path:
    return home / "locks" / LOCKS


def _tmp_dir(home: Path) -> Path:
    return home / TMP


def _folder(home: Path, index: int) -> Path:
    return _tmp_dir(home) / f"{_FOLDER}{index}"


def _service_ports() -> set[int]:
    """The ports of the running service (`mifal serve`, `MIFAL_PORT`): a block never contains one."""
    from ..design_spec_run import service_ports  # late: it imports the phone audit and the runtime

    return service_ports()


def port_busy(port: int) -> bool:
    """Whether something listens on, or holds, `port` on this machine (a bind on the IPv4 and the IPv6 loopback fails).
    A family this machine does not have does not count."""
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            continue  # no such family here
        try:
            sock.bind((host, port))
        except OSError as exc:
            if family == socket.AF_INET or exc.errno == errno.EADDRINUSE:
                return True
        finally:
            sock.close()
    return False


def _block_busy(index: int, avoid: set[int]) -> bool:
    ports = range(block_base(index), block_base(index) + BLOCK_SIZE)
    return any(p in avoid or port_busy(p) for p in ports)


def _try_lock(home: Path, index: int) -> int | None:
    directory = _locks_dir(home)
    directory.mkdir(parents=True, exist_ok=True)
    fd = os.open(directory / f"{index}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:  # BlockingIOError: another step holds it
        os.close(fd)
        return None
    return fd


def lease(home: Path | None, label: str = "", *, blocks: int = BLOCKS) -> Lease:
    """The first free block (lowest first), with its fresh temp folder. An empty lease when none is free, when there is
    no home (ad-hoc tools, unit tests) or when the folder cannot be made: the step starts without the variables.
    `label` only shows in the log."""
    if home is None:
        return Lease()
    try:
        avoid = _service_ports()
    except Exception:  # noqa: BLE001 - the service port is a precaution; a block is still better than none
        log.exception("port blocks: the service ports are unknown")
        avoid = {8765}
    for index in range(blocks):
        fd = _try_lock(home, index)
        if fd is None:
            continue
        if _block_busy(index, avoid):  # a block with a port in use, or the service's own: skipped
            os.close(fd)
            continue
        folder = _folder(home, index)
        try:
            shutil.rmtree(folder, ignore_errors=True)  # what a step of an earlier mifal left in it
            folder.mkdir(parents=True)
        except OSError as exc:
            log.warning("port blocks: no temp folder %s for %s: %s", folder, label or "a step", exc)
            os.close(fd)
            return Lease()
        return Lease(env={BASE_ENV: str(block_base(index)), TMP_ENV: str(folder)}, index=index, folder=folder, _fd=fd)
    return Lease()


async def alease(home: Path | None, label: str = "") -> Lease:
    """`lease` in a thread. When the caller is cancelled while the thread runs, the block is given back when it ends."""
    task = asyncio.ensure_future(asyncio.to_thread(lease, home, label))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        def give_back(done: asyncio.Future[Lease]) -> None:
            if not done.cancelled() and done.exception() is None:
                done.result().release()

        task.add_done_callback(give_back)
        raise


async def arelease(held: Lease) -> None:
    """`Lease.release` in a thread that a cancel cannot stop (the folder can be big)."""
    if not held.held:
        return
    await asyncio.shield(asyncio.to_thread(held.release))


@contextlib.asynccontextmanager
async def held(home: Path | None, label: str = "") -> AsyncIterator[Lease]:
    """A block for the body (the merge stage's tests, the integration checks): given back on success, failure and cancel.
    Without a free block the body runs with an empty lease and a warning in the log."""
    block = await alease(home, label)
    try:
        if home is not None and not block.held:
            log.warning("port blocks: none free for %s; it starts without %s and %s", label or "a step", BASE_ENV, TMP_ENV)
        yield block
    finally:
        await arelease(block)


def folders(home: Path | None) -> Iterator[tuple[int, Path]]:
    """(index, folder) of every `port-block-<i>` folder under the home's temp."""
    if home is None or not _tmp_dir(home).is_dir():
        return
    for entry in sorted(_tmp_dir(home).iterdir()):
        suffix = entry.name.removeprefix(_FOLDER)
        if entry.name.startswith(_FOLDER) and suffix.isdigit() and entry.is_dir() and not entry.is_symlink():
            yield int(suffix), entry


def sweep(home: Path | None) -> list[Path]:
    """Remove the temp folders of blocks nobody holds (left by a mifal that stopped or died). Never raises."""
    gone: list[Path] = []
    try:
        for index, folder in list(folders(home)):
            assert home is not None
            fd = _try_lock(home, index)
            if fd is None:
                continue  # a live step holds it
            try:
                shutil.rmtree(folder, ignore_errors=True)
                if not folder.exists():
                    gone.append(folder)
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
    except Exception:  # noqa: BLE001 - housekeeping never breaks the engine
        log.exception("port blocks: sweep failed")
    return gone
