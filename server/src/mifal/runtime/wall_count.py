"""Linux half of the count (#1578): watch the tries of a program and everything it starts, and let every one of them pass.

`python -S wall_count.py --log FILE --ports 8765,8443 --closed P... --reopen P... --reopen-read P... -- cmd args` runs `cmd`
with a seccomp filter that hands `connect()`, the file opens and the changes of folders to a small watcher. The watcher
reads the call (the path or the address), decides with the same rule as the wall (`judge`: is it a try that `on` would
block?), writes one line `tried\\t<words>` to FILE and ALWAYS answers "continue". It only counts: bwrap and Landlock still do
the blocking, so a trick against the watcher can spoil the number but never the wall. `report` is the counter and the
command; `on` is the counter, bwrap, Landlock and the command: the same watcher, so the same tries give the same number.

Three processes: O (what the caller started; it returns the result of the command), S (the watcher: a child of O, in a
group of its own, with no standard streams; it is the subreaper, so it stays an ancestor of every program the command
starts, which Ubuntu's `ptrace_scope=1` needs to let it read their memory) and T (the command: a child of S, in O's group,
with the filter and the standard streams). S lives until no program uses the filter any more, also after O returned.
When the counter cannot start (old kernel, other processor, the kernel says no) the command runs without it and the
reason is written to `count-failed` next to the log: `wall.check()` and the run page say "cannot count here".

Standard library and ctypes only (it runs as `python -S`, and it starts for every command: no module that is slow to import); a pure rule (`judge`, `words`) that a test checks on every system.
"""

from __future__ import annotations

import _signal as signal  # the C modules: `socket`, `signal`, `argparse` and `shutil` cost about 70 ms of start, on every command
import _socket as socket
import array
import ctypes
import fcntl
import os
import select
import struct
import sys

# ---- the rule: what is one try (docs/security.md, "Counting on Linux") ---------------------------------------------------


def inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def judge(path: str, write: bool, closed: tuple[str, ...], reopen: tuple[str, ...] = (), reopen_read: tuple[str, ...] = (),
          exists=os.path.exists) -> bool:
    """Is a read or a write of the real path `path` a try that the wall blocks? The folders `reopen` are open again for both,
    `reopen_read` for reading. Reading what does not exist is no try (as on macOS); writing (creating, renaming, deleting) is."""
    if any(inside(path, r) for r in reopen):
        return False
    if not write and any(inside(path, r) for r in reopen_read):
        return False
    if not any(inside(path, c) for c in closed):
        return False
    return write or bool(exists(path))


def words(op: str, target: str, ports: tuple[int, ...]) -> str:
    """The words of a try in the log, the same as `wall.describe` (a test compares them)."""
    if op == "connect":
        return f"a connection to mifal's address (port {target})" if int(target) in ports else f"a connection to port {target}"
    return f"{'writing' if op == 'write' else 'reading'} {target}"


def sockaddr_port(raw: bytes) -> int | None:
    """The port of an IPv4 or IPv6 address as `connect()` gets it (a short address or another kind: None)."""
    if len(raw) < 4:
        return None
    family = struct.unpack_from("=H", raw, 0)[0]
    if family not in (socket.AF_INET, socket.AF_INET6):
        return None
    return struct.unpack_from("!H", raw, 2)[0]


def opens_for_write(flags: int) -> bool:
    return bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))


def follows(flags: int) -> bool:
    """Does an open with these flags follow a link in the last part? (`O_NOFOLLOW`, and `O_CREAT|O_EXCL`, do not.)"""
    return not (flags & os.O_NOFOLLOW or flags & (os.O_CREAT | os.O_EXCL) == (os.O_CREAT | os.O_EXCL))


#: a file for the watcher's notes about every call it looks at (a test sets it to see why a try was or was not counted)
DEBUG_ENV = "MIFAL_WALL_COUNT_DEBUG"


def trace(text: str) -> None:
    path = os.environ.get(DEBUG_ENV)
    if path:
        try:
            with open(path, "a", encoding="utf-8", errors="replace") as f:
                f.write(text.replace("\n", " | ") + "\n")
        except OSError:
            pass  # a note that cannot be written is no reason to disturb the command


# ---- the filter ----------------------------------------------------------------------------------------------------------

AUDIT_ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
#: the system calls the filter hands to the watcher, by processor (the numbers of the kernel's tables)
SYSCALLS = {
    "x86_64": {"open": 2, "openat": 257, "openat2": 437, "creat": 85, "connect": 42, "mkdir": 83, "mkdirat": 258, "unlink": 87,
               "unlinkat": 263, "rmdir": 84, "rename": 82, "renameat": 264, "renameat2": 316},
    "aarch64": {"openat": 56, "openat2": 437, "connect": 203, "mkdirat": 34, "unlinkat": 35, "renameat": 38, "renameat2": 276},
}
SYS_SECCOMP = {"x86_64": 317, "aarch64": 277}
CONNECT_ONLY = ("connect",)
RET_ALLOW = 0x7FFF0000
RET_USER_NOTIF = 0x7FC00000
BPF_LD_W_ABS, BPF_JEQ_K, BPF_RET_K = 0x20, 0x15, 0x06
SECCOMP_SET_MODE_FILTER = 1
FILTER_NEW_LISTENER = 1 << 3
FILTER_WAIT_KILLABLE_RECV = 1 << 5  # kernel 5.19; without it a signal can interrupt a call that waits for the watcher
PR_SET_NO_NEW_PRIVS = 38
PR_SET_CHILD_SUBREAPER = 36
NOTIF_FLAG_CONTINUE = 1
AT_FDCWD = -100
# ioctl numbers: _IOWR('!', nr, size) for receive (struct seccomp_notif: 80 bytes) and send (seccomp_notif_resp: 24), _IOW for the id check
IOCTL_RECV = (3 << 30) | (80 << 16) | (0x21 << 8) | 0
IOCTL_SEND = (3 << 30) | (24 << 16) | (0x21 << 8) | 1
IOCTL_ID_VALID = (1 << 30) | (8 << 16) | (0x21 << 8) | 2


def machine() -> str:
    return os.uname().machine


#: the first kernel with what the watcher needs: `SECCOMP_USER_NOTIF_FLAG_CONTINUE` (5.5) and the hang-up of the listener when
#: no program uses the filter any more (5.9). On 5.0 to 5.8 every answer fails and the command would wait for ever.
MIN_KERNEL = (5, 9)


def kernel_version(release: str) -> tuple[int, int] | None:
    """(major, minor) of a kernel release such as `6.8.0-1020-azure` or `5.15.167.4-microsoft-standard-WSL2` (None: unreadable)."""
    parts = release.split(".")
    if len(parts) < 2 or not parts[0].isdigit():
        return None
    minor = ""
    for ch in parts[1]:
        if not ch.isdigit():
            break
        minor += ch
    return (int(parts[0]), int(minor)) if minor else None


def kernel_problem(release: str) -> str | None:
    """Why this kernel cannot count (None when it can)."""
    found = kernel_version(release)
    if found is None:
        return f"the kernel version {release!r} cannot be read"
    if found < MIN_KERNEL:
        return f"the kernel {release} is too old to count (it needs Linux {MIN_KERNEL[0]}.{MIN_KERNEL[1]} or newer)"
    return None


def build_filter(arch: str, calls: tuple[str, ...] | None = None) -> bytes:
    """The classic-BPF program: other architectures (32-bit programs) and other calls pass; the listed calls go to the watcher."""
    table = SYSCALLS[arch]
    numbers = [table[c] for c in (calls if calls is not None else tuple(table)) if c in table]
    ins = [(BPF_LD_W_ABS, 0, 0, 4), (BPF_JEQ_K, 1, 0, AUDIT_ARCH[arch]), (BPF_RET_K, 0, 0, RET_ALLOW), (BPF_LD_W_ABS, 0, 0, 0)]
    for i, nr in enumerate(numbers):
        ins.append((BPF_JEQ_K, len(numbers) - i, 0, nr))
    ins += [(BPF_RET_K, 0, 0, RET_ALLOW), (BPF_RET_K, 0, 0, RET_USER_NOTIF)]
    return b"".join(struct.pack("=HBBI", *i) for i in ins)


def install(arch: str, calls: tuple[str, ...] | None) -> int:
    """Install the filter in this process (it keeps it, and so does everything it starts) and return the listener. Raises OSError."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(NO_NEW_PRIVS) failed")
    program = build_filter(arch, calls)
    buf = ctypes.create_string_buffer(program, len(program))
    prog = struct.pack("@HP", len(program) // 8, ctypes.addressof(buf))
    holder = ctypes.create_string_buffer(prog, len(prog))
    fd = -1
    for flags in (FILTER_NEW_LISTENER | FILTER_WAIT_KILLABLE_RECV, FILTER_NEW_LISTENER):
        fd = libc.syscall(SYS_SECCOMP[arch], SECCOMP_SET_MODE_FILTER, flags, holder)
        if fd >= 0 or ctypes.get_errno() != 22:  # EINVAL: this kernel does not know the flag
            break
    if fd < 0:
        err = ctypes.get_errno()
        raise OSError(err, f"seccomp(SET_MODE_FILTER, NEW_LISTENER) failed: {os.strerror(err)}")
    return fd


# ---- reading what a program tried ----------------------------------------------------------------------------------------


def read_cstr(read, addr: int, limit: int = 4096) -> str | None:
    """The string at `addr` in the memory of a program (`read(addr, size)` reads it), or None when it cannot be read."""
    out = b""
    while len(out) < limit:
        chunk = read(addr + len(out), min(limit - len(out), 4096 - ((addr + len(out)) % 4096)))
        if not chunk:
            return None
        end = chunk.find(b"\0")
        if end >= 0:
            return (out + chunk[:end]).decode("utf-8", "surrogateescape")
        out += chunk
    return None


def signed32(value: int) -> int:
    return struct.unpack("=i", struct.pack("=I", value & 0xFFFFFFFF))[0]


def real_path(path: str, follow: bool = True) -> tuple[str, bool]:
    """(the real path, whether it exists): the kernel follows every link when it opens the path (`O_PATH` reads nothing and
    starts nothing). A path that does not exist is resolved up to its last part (a new file in a closed folder is a try).
    `follow=False` is for calls that act on the last part itself (`unlink`, `rmdir`, `rename`, `mkdir`, an open with
    `O_NOFOLLOW`): only the folder is resolved, so removing a link that points into a closed folder is no try there."""
    if not follow:
        folder, name = os.path.split(path.rstrip("/") or "/")
        if not name:
            return real_path(path)
        resolved = os.path.join(real_path(folder or ".")[0], name)
        return resolved, os.path.lexists(resolved)
    try:
        fd = os.open(path, os.O_PATH)
    except OSError:
        return os.path.realpath(path), False
    try:
        return os.readlink(f"/proc/self/fd/{fd}"), True
    except OSError:
        return os.path.realpath(path), True
    finally:
        os.close(fd)


class Watch:
    """What the watcher knows: the rule, the processor and the memory files of the programs it has looked at."""

    MAX_MEMORY_FILES = 64

    def __init__(self, arch: str, ports: tuple[int, ...], closed: tuple[str, ...], reopen: tuple[str, ...],
                 reopen_read: tuple[str, ...]) -> None:
        self.arch, self.ports, self.closed, self.reopen, self.reopen_read = arch, ports, closed, reopen, reopen_read
        self.names = {nr: name for name, nr in SYSCALLS[arch].items()}
        self.mems: dict[int, int] = {}

    def memory(self, pid: int):
        """`read(addr, size)` for the memory of `pid`. The file of a program is kept for its next call; when a read gives nothing
        (the program ended, or became another one with exec) it is opened again once."""
        def read(addr: int, size: int) -> bytes:
            for fresh in (False, True):
                fd = None if fresh else self.mems.get(pid)
                if fd is None:
                    if len(self.mems) >= self.MAX_MEMORY_FILES:
                        self.forget()
                    self.drop(pid)
                    fd = self.mems[pid] = os.open(f"/proc/{pid}/mem", os.O_RDONLY)
                try:
                    data = os.pread(fd, size, addr)
                except (OSError, OverflowError):
                    data = b""
                if data or fresh:
                    return data
            return b""
        return read

    def drop(self, pid: int) -> None:
        fd = self.mems.pop(pid, None)
        if fd is not None:
            os.close(fd)

    def forget(self) -> None:
        for pid in list(self.mems):
            self.drop(pid)

    def resolve(self, pid: int, read, dirfd: int | None, ptr: int, follow: bool = True) -> tuple[str, bool] | None:
        """(the real path, whether it exists) of the string at `ptr` seen from the program (relative to its folder or to the
        folder of `dirfd`). `follow=False`: a link in the last part stays itself (see `real_path`)."""
        path = read_cstr(read, ptr)
        if not path:
            return None
        if not path.startswith("/"):
            try:
                base = os.readlink(f"/proc/{pid}/cwd" if dirfd in (None, AT_FDCWD) else f"/proc/{pid}/fd/{dirfd}")
            except OSError:
                return None
            path = os.path.join(base, path)
        return real_path(path, follow)

    def one(self, pid: int, nr: int, a: tuple[int, ...]) -> str | None:
        """The words of the try the call is, or None when it is none (or cannot be read: it is never counted then)."""
        name = self.names.get(nr)
        if name is None:
            return None
        read = self.memory(pid)
        if name == "connect":
            return self.connection(pid, a, read)
        write, flags = True, 0
        if name in ("open", "creat"):
            flags = os.O_WRONLY if name == "creat" else a[1] & 0xFFFFFFFF
            found = self.resolve(pid, read, None, a[0], follows(flags))
        elif name == "openat":
            flags = a[2] & 0xFFFFFFFF
            found = self.resolve(pid, read, signed32(a[0]), a[1], follows(flags))
        elif name == "openat2":
            head = read(a[2], 8)  # struct open_how: the flags come first
            if len(head) < 8:
                return None
            flags = struct.unpack("=Q", head)[0] & 0xFFFFFFFF
            found = self.resolve(pid, read, signed32(a[0]), a[1], follows(flags))
        elif name in ("mkdir", "unlink", "rmdir"):
            found = self.resolve(pid, read, None, a[0], False)
        elif name in ("mkdirat", "unlinkat"):
            found = self.resolve(pid, read, signed32(a[0]), a[1], False)
        elif name == "rename":
            found = self.first_closed([self.resolve(pid, read, None, a[0], False), self.resolve(pid, read, None, a[1], False)])
        else:  # renameat, renameat2: both ends
            found = self.first_closed([self.resolve(pid, read, signed32(a[0]), a[1], False),
                                       self.resolve(pid, read, signed32(a[2]), a[3], False)])
        if found is None or flags & os.O_PATH:
            if found is None:
                trace(f"pid {pid} {name}: no path could be read")
            return None
        if name in ("open", "creat", "openat", "openat2"):
            write = opens_for_write(flags)
        path, existed = found
        trace(f"pid {pid} {name} {path!r} existed={existed} write={write} closed={any(inside(path, c) for c in self.closed)}")
        if (name in ("mkdir", "mkdirat") and existed) or (name in ("unlink", "unlinkat", "rmdir") and not existed):
            return None  # `mkdir -p` on a folder that is there, or a delete of nothing: the kernel only says EEXIST / ENOENT
        if not judge(path, write, self.closed, self.reopen, self.reopen_read, exists=lambda _p: existed):
            return None
        return words("write" if write else "read", path, self.ports)

    def first_closed(self, found: list[tuple[str, bool] | None]) -> tuple[str, bool] | None:
        """Of the two ends of a rename, the one in a closed folder (else the first)."""
        ends = [f for f in found if f is not None]
        for f in ends:
            if judge(f[0], True, self.closed, self.reopen, self.reopen_read):
                return f
        return ends[0] if ends else None

    def connection(self, pid: int, a: tuple[int, ...], read) -> str | None:
        port = sockaddr_port(read(a[1], min(a[2] & 0xFFFFFFFF, 28)))
        if port is None or port not in self.ports or not is_tcp(pid, signed32(a[0])):
            return None
        return words("connect", str(port), self.ports)


def is_tcp(pid: int, fd: int) -> bool:
    """Is `fd` of the program a stream socket? (Landlock closes TCP only: a datagram `connect` is no try.) True when unknown."""
    try:
        pidfd = os.pidfd_open(pid)
    except OSError:
        return True
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        mine = libc.syscall(438, pidfd, fd, 0)  # pidfd_getfd: the same number on every architecture
        if mine < 0:
            return True
        try:
            sock = socket.socket(fileno=mine)
        except OSError:
            os.close(mine)
            return True
        try:
            return sock.type == socket.SOCK_STREAM
        finally:
            sock.close()
    finally:
        os.close(pidfd)


def from_launcher(pid: int) -> bool:
    """bwrap sets up its mounts in the program it will become: what it touches then is the wall's own work, no try."""
    try:
        with open(f"/proc/{pid}/comm", "rb") as f:
            return f.read().strip() == b"bwrap"
    except OSError:
        return False


# ---- the watcher ---------------------------------------------------------------------------------------------------------


def answer(listener: int, notif_id: int) -> None:
    try:
        fcntl.ioctl(listener, IOCTL_SEND, struct.pack("=QqiI", notif_id, 0, 0, NOTIF_FLAG_CONTINUE))
    except OSError:
        pass  # the program is gone (ENOENT): nothing waits for the answer


def serve_one(listener: int, watch: Watch, out: int) -> None:
    buf = bytearray(80)
    try:
        fcntl.ioctl(listener, IOCTL_RECV, buf, True)
    except OSError:
        return  # ENOENT: the program died before we could read it; ENOTCONN: nobody uses the filter any more
    notif_id, pid = struct.unpack_from("=QI", buf, 0)
    nr, _arch, _ip = struct.unpack_from("=iIQ", buf, 16)
    args = struct.unpack_from("=6Q", buf, 32)
    line = None
    try:
        line = watch.one(pid, nr, args)
        if line is not None:
            try:
                fcntl.ioctl(listener, IOCTL_ID_VALID, struct.pack("=Q", notif_id))
            except OSError:
                line = None  # the program is gone and its number may belong to another one now
            if line is not None and from_launcher(pid):
                trace(f"pid {pid} {line!r} is bwrap's own work")
                line = None
    except Exception as exc:  # noqa: BLE001 - a call the watcher cannot read is not counted, and it is never refused
        line = None
        trace(f"pid {pid} nr {nr} could not be read: {type(exc).__name__}: {exc}")
    trace(f"pid {pid} answered {line!r}")
    if line is not None:
        try:
            os.write(out, f"tried\t{line}\n".encode("utf-8", "surrogateescape"))
        except OSError:
            pass  # the log is gone; the program must not suffer for it
    answer(listener, notif_id)  # after the line is written: when the command ends, its lines are all in the file


def reap(command: int) -> int | None:
    """Collect every child that ended; the wait status of `command` when it is among them."""
    found = None
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return found
        if pid == 0:
            return found
        if pid == command:
            found = status


def status_line(status: int) -> bytes:
    if os.WIFSIGNALED(status):
        return f"sig {os.WTERMSIG(status)}\n".encode()
    return f"exit {os.WEXITSTATUS(status)}\n".encode()


def watcher(cfg: Config, cmd: list[str], ctl: socket.socket, group: int) -> None:
    """S. Never returns."""
    try:
        os.setpgid(0, 0)
        ctypes.CDLL(None).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
        mine, theirs = socket.socketpair()
        command = os.fork()
        if command == 0:
            ctl.close()
            mine.close()
            starter(cfg, cmd, theirs, group)
        theirs.close()
        devnull = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(devnull, fd)
        os.close(devnull)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT, signal.SIGPIPE):
            signal.signal(sig, signal.SIG_IGN)
        wake_r, wake_w = os.pipe()
        os.set_blocking(wake_r, False)
        os.set_blocking(wake_w, False)
        signal.signal(signal.SIGCHLD, lambda *_: None)
        signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
        ctl.sendall(f"pid {command}\n".encode())
        listener, watch, out = serve_setup(cfg, mine)
        poll = select.epoll()
        poll.register(wake_r, select.EPOLLIN)
        poll.register(ctl.fileno(), select.EPOLLIN)
        if listener is not None:
            poll.register(listener, select.EPOLLIN)
        gone = False  # the command ended and O has its result
        watching_ctl = True
        while True:
            ended = reap(command)  # first: the command may have ended before the signal handler was there
            if ended is not None and not gone:
                gone = True
                try:
                    ctl.sendall(status_line(ended))
                except OSError:
                    pass
                if listener is None:
                    os._exit(0)  # nothing is counted: nothing to wait for
            for fd, events in poll.poll():
                if fd == listener and events & select.EPOLLIN:
                    serve_one(listener, watch, out)
                elif fd == listener:  # EPOLLHUP: no program uses the filter any more; the command has ended too
                    if not gone:  # the system lets go of the filter a moment before the command can be collected
                        ctl.sendall(status_line(os.waitpid(command, 0)[1]))
                    os._exit(0)
                elif fd == wake_r:
                    try:
                        os.read(wake_r, 4096)
                    except BlockingIOError:
                        pass
                elif fd == ctl.fileno() and watching_ctl:
                    if not ctl.recv(4096):  # O is gone
                        watching_ctl = False
                        poll.unregister(ctl.fileno())
                        if not gone:  # it died before it had the result: the command goes with it
                            try:
                                os.kill(command, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
    except BaseException as exc:  # noqa: BLE001 - last resort: say why to O, which reports it
        try:
            ctl.sendall(f"fail {exc}\n".encode())
        except OSError:
            pass
    os._exit(1)


def serve_setup(cfg: Config, mine: socket.socket) -> tuple[int | None, Watch | None, int]:
    """Wait for T to hand over the listener (or the reason it could not). The log file is opened here, for appending."""
    out = os.open(cfg.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        data, fds = recv_fd(mine)
    except OSError as exc:
        data, fds = f"F{exc}".encode(), []
    if not fds:
        failed(cfg, data[1:].decode("utf-8", "replace") or "the counter did not start")
        return None, None, out
    ports = tuple(int(p) for p in cfg.ports.split(",") if p)
    return fds[0], Watch(machine(), ports, tuple(cfg.closed), tuple(cfg.reopen), tuple(cfg.reopen_read)), out


def recv_fd(sock: socket.socket) -> tuple[bytes, list[int]]:
    """What T sent (a word) and the descriptors that came with it."""
    data, ancillary, _flags, _addr = sock.recvmsg(4096, socket.CMSG_SPACE(array.array("i").itemsize))
    fds: list[int] = []
    for level, kind, payload in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            got = array.array("i")
            got.frombytes(payload[: len(payload) - (len(payload) % got.itemsize)])
            fds += list(got)
    return data, fds


def failed(cfg: Config, why: str) -> None:
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(cfg.log)), "count-failed"), "w") as f:
            f.write(why.strip() + "\n")
    except OSError:
        pass


def which(name: str) -> str:
    """The program `name` as `execvp` would find it (the first file of PATH that can run), else `name`."""
    if "/" not in name:
        for folder in os.environ.get("PATH", os.defpath).split(os.pathsep):
            found = os.path.join(folder or ".", name)
            if os.path.isfile(found) and os.access(found, os.X_OK):
                return found
    return name


def starter(cfg: Config, cmd: list[str], theirs: socket.socket, group: int) -> None:
    """T. Install the filter, hand the listener to S, and become the command. Never returns."""
    try:
        os.setpgid(0, group)
    except OSError:
        pass
    exe = which(cmd[0])
    try:
        if machine() not in SYSCALLS:
            raise OSError(0, f"this processor ({machine()}) is not supported")
        problem = kernel_problem(os.uname().release)
        if problem is not None:
            raise OSError(0, problem)
        calls = CONNECT_ONLY if cfg.watch == "connect" else None
        listener = install(machine(), calls)
        # from here every call in the list waits for S: only calls that are not in it, until the listener is sent
        # not `socket.send_fds`: it imports a module when called, which opens a file and waits for S, which waits for this
        theirs.sendmsg([b"L"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [listener]))])
        os.close(listener)
    except Exception as exc:  # noqa: BLE001 - whatever goes wrong here, the command still runs, uncounted
        theirs.send(f"F{getattr(exc, 'strerror', None) or exc}".encode())
    theirs.close()
    for sig in (signal.SIGPIPE, signal.SIGXFSZ):  # Python starts with these ignored and exec keeps that: the command must see its own
        signal.signal(sig, signal.SIG_DFL)
    try:
        os.execv(exe, cmd)
    except OSError as exc:
        print(f"error: could not start {cmd[0]}: {exc}", file=sys.stderr)
        os._exit(127)


def run(cfg: Config, cmd: list[str]) -> int:
    """O: start S, tell T's signals from here, and return the result of the command."""
    ctl, theirs = socket.socketpair()
    group = os.getpgrp()
    if os.fork() == 0:
        ctl.close()
        watcher(cfg, cmd, theirs, group)
    theirs.close()
    command = 0

    def forward(sig: int, _frame) -> None:
        if command:
            try:
                os.kill(command, sig)
            except ProcessLookupError:
                pass

    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        signal.signal(sig, forward)
    pending = b""
    while True:
        data = ctl.recv(4096)
        if not data:
            print("error: the counter's watcher ended without a result", file=sys.stderr)
            return 125
        pending += data
        while b"\n" in pending:
            line, _, pending = pending.partition(b"\n")
            kind, _, value = line.decode("utf-8", "replace").partition(" ")
            if kind == "pid":
                command = int(value)
            elif kind == "exit":
                return int(value)
            elif kind == "sig":
                try:
                    signal.signal(int(value), signal.SIG_DFL)  # not for SIGKILL: no handler can be set for it (EINVAL)
                except (OSError, ValueError):
                    pass
                os.kill(os.getpid(), int(value))
                return 128 + int(value)
            elif kind == "fail":
                print(f"error: the counter failed: {value}", file=sys.stderr)
                return 125


class Config:
    """What the command line says."""

    log = ""
    ports = ""
    watch = "all"

    def __init__(self) -> None:
        self.closed: list[str] = []
        self.reopen: list[str] = []
        self.reopen_read: list[str] = []


USAGE = "usage: wall_count.py --log FILE --ports P,P [--closed P]... [--reopen P]... [--reopen-read P]... [--watch all|connect] -- cmd [args]"


def parse(argv: list[str]) -> tuple[Config, list[str]]:
    if "--" not in argv:
        raise SystemExit(USAGE)
    split = argv.index("--")
    cfg, cmd, head = Config(), argv[split + 1:], argv[:split]
    if not cmd or len(head) % 2:
        raise SystemExit(USAGE)
    for flag, value in zip(head[0::2], head[1::2]):
        if flag in ("--log", "--ports"):
            setattr(cfg, flag[2:], value)
        elif flag == "--watch" and value in ("all", "connect"):
            cfg.watch = value
        elif flag in ("--closed", "--reopen", "--reopen-read"):
            getattr(cfg, flag[2:].replace("-", "_")).append(value)
        else:
            raise SystemExit(f"wall_count.py: unknown option {flag}\n{USAGE}")
    if not cfg.log:
        raise SystemExit(USAGE)
    return cfg, cmd


def main(argv: list[str]) -> int:
    cfg, cmd = parse(argv[1:])
    return run(cfg, cmd)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
