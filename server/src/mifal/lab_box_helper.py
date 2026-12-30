"""The program that runs INSIDE the Lab's box (#1390, docs/lab.md). Standard library only, Python 3.11.

`lab_box.py` sends this file's text with `docker exec -i ... python3 -I -c <text>`; one JSON request arrives on stdin and one
JSON answer leaves on stdout. The text of the agent (command, path, content) is only ever data in that JSON, never a part
of a command line on the host. It is never imported on the host in production (the tests import it to read its pieces)."""

import fnmatch
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import tarfile
import time

WORK = "/work"
OUTPUT_CHARS = 30000  # what one answer may hold: the first and last half, with a note for the middle
FILE_BYTES = 2 * 1024 * 1024
RUN_DEFAULT_S, RUN_MAX_S = 120.0, 600.0
SEARCH_LINES, SEARCH_S = 200, 30.0
WRITE_BYTES = 5 * 1024 * 1024
OUT = "out"  # the one folder the agent puts its results in (under /work)
PACK_FILES, PACK_BYTES = 200, 50 * 1024 * 1024
PACK_ENTRIES, PACK_DEPTH, PACK_NAMES = 5000, 10, 5000
BARE_LF = re.compile(r"(?<!\r)\n")


def cut(text, limit=OUTPUT_CHARS):
    """`text`, or its first and last half with a note on how much was left out."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... cut {len(text) - 2 * half} characters ...]\n{text[-half:]}"


def resolve(path):
    """An absolute path inside the box: a relative one starts in /work. Links are followed by the box's own system."""
    if not isinstance(path, str) or not path or "\0" in path:
        raise ValueError("path must be a non-empty text")
    return os.path.normpath(os.path.join(WORK, path))


def read_bytes(path, limit=FILE_BYTES):
    """The first `limit` bytes of a regular file and whether there was more (no /dev/zero, no pipe): opened without waiting,
    checked after opening."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"{path} is not a regular file")
        data = b""
        while len(data) <= limit:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    return data[:limit], len(data) > limit


def read_text(path, limit=FILE_BYTES):
    """`read_bytes` as text (bytes that are not UTF-8 are replaced) and whether the file was longer than `limit`."""
    data, clipped = read_bytes(path, limit)
    return data.decode("utf-8", "replace"), clipped


# ---- processes ----


def others(uid):
    """Pids of live processes of `uid` other than this one (zombies do not count: init reaps them)."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == os.getpid():
            continue
        try:
            with open(f"/proc/{name}/status", encoding="ascii", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        state = re.search(r"^State:\s*(\S)", text, re.M)
        owner = re.search(r"^Uid:\s*(\d+)", text, re.M)
        if owner and int(owner.group(1)) == uid and not (state and state.group(1) in "ZX"):
            found.append(int(name))
    return found


def in_box():
    return os.path.exists("/.dockerenv")


def end_all():
    """Every other process of this user ends, also a child that left its group or session. `kill(-1)` signals every process
    this user may signal except the caller; the box's lease (`cat`) belongs to another user and lives on."""
    if not in_box():  # `kill(-1)` on a host would end every process of the user: never outside a Docker container
        raise RuntimeError("not inside a box: refusing to end every process")
    uid = os.getuid()
    for _ in range(100):
        try:
            os.kill(-1, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        if not others(uid):
            return True
        time.sleep(0.05)
    return not others(uid)


class Tail:
    """The first and the last part of a stream; the middle is counted and dropped."""

    def __init__(self, limit=OUTPUT_CHARS):
        self.half = limit // 2 * 4  # bytes (UTF-8 is up to 4 per character)
        self.head = bytearray()
        self.tail = bytearray()
        self.total = 0

    def feed(self, chunk):
        self.total += len(chunk)
        room = self.half - len(self.head)
        if room > 0:
            self.head += chunk[:room]
            chunk = chunk[room:]
        if chunk:
            self.tail += chunk
            if len(self.tail) > self.half:
                del self.tail[: len(self.tail) - self.half]

    def text(self):
        head = bytes(self.head).decode("utf-8", "replace")
        if not self.tail:
            return cut(head)
        left = self.total - len(self.head) - len(self.tail)
        middle = f"\n[... cut {left} bytes ...]\n" if left > 0 else ""
        return cut(head + middle + bytes(self.tail).decode("utf-8", "replace"))


def op_run(req):
    command = req.get("command")
    if not isinstance(command, str) or not command.strip():
        raise ValueError("command must be a non-empty text")
    try:
        limit = float(req.get("timeout") or RUN_DEFAULT_S)
    except (TypeError, ValueError):
        raise ValueError("timeout must be a number of seconds")
    limit = min(max(limit, 0.05), RUN_MAX_S)
    proc = subprocess.Popen(
        ["bash", "-c", command], cwd=WORK, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    out = Tail()
    fd = proc.stdout.fileno()
    deadline = time.monotonic() + limit
    timed_out = False
    piping = True
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            timed_out = True
            break
        if not piping:  # every writer closed the pipe: wait for the command itself
            try:
                proc.wait(timeout=min(left, 0.2))
                break
            except subprocess.TimeoutExpired:
                continue
        ready, _, _ = select.select([fd], [], [], min(left, 0.2))
        if ready:
            chunk = os.read(fd, 1 << 16)
            if chunk:
                out.feed(chunk)
            else:
                piping = False
        elif proc.poll() is not None:
            break  # it ended; a background child that keeps the pipe open is not waited for
    ended = end_all() if timed_out else False
    try:
        while True:  # what was written before the end is still in the pipe (never wait for a child that keeps it open)
            ready, _, _ = select.select([fd], [], [], 0)
            chunk = os.read(fd, 1 << 16) if ready else b""
            if not chunk:
                break
            out.feed(chunk)
    except OSError:
        pass
    proc.stdout.close()
    code = proc.wait() if (timed_out or proc.poll() is not None) else None
    text = out.text()
    if timed_out:
        text += f"\n[the command passed its time limit of {limit:g} s: it and every process it started in the box were ended]"
    return {"exit_code": code, "output": text, "timed_out": timed_out, "ended_all": ended}


# ---- files ----


def op_read(req):
    path = resolve(req.get("path"))
    text, clipped = read_text(path)
    offset = max(int(req.get("offset") or 0), 0)
    limit = int(req["limit"]) if req.get("limit") else None
    if offset or limit:
        lines = text.splitlines(keepends=True)
        text = "".join(lines[offset: offset + limit if limit else None])
    note = f"\n[the file is longer than {FILE_BYTES} bytes: the rest is not shown]" if clipped else ""
    return {"output": cut(text) + note}


def op_write(req):
    path = resolve(req.get("path"))
    content = req.get("content")
    if not isinstance(content, str):
        raise ValueError("content must be a text")
    data = content.encode("utf-8")
    if len(data) > WRITE_BYTES:
        raise ValueError(f"content is {len(data)} bytes; at most {WRITE_BYTES}")
    os.makedirs(os.path.dirname(path) or "/", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return {"output": f"wrote {len(data)} bytes to {path}"}


def op_edit(req):
    path = resolve(req.get("path"))
    old, new = req.get("old"), req.get("new")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        raise ValueError("old must be a non-empty text and new a text")
    data, clipped = read_bytes(path, FILE_BYTES)
    if clipped:
        raise ValueError(f"{path} is over {FILE_BYTES} bytes: it is too big to edit")
    try:
        text = data.decode("utf-8")  # no newline translation: every byte outside the replaced text stays as it is
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text") from None
    crlf = "\r\n" in text
    n = text.count(old)
    if n == 0 and crlf:
        old = BARE_LF.sub("\r\n", old)  # the agent wrote LF; the file has CRLF
        n = text.count(old)
    if n == 0:
        raise ValueError(f"the text to replace is not in {path}")
    if n > 1 and not req.get("all"):
        raise ValueError(f"the text to replace is in {path} {n} times: make it longer so it matches once, or set all")
    if "\r\n" in old or ("\n" not in old and crlf):
        new = BARE_LF.sub("\r\n", new)  # the replaced lines keep the file's endings
    with open(path, "wb") as fh:
        fh.write(text.replace(old, new).encode("utf-8"))
    return {"output": f"replaced {n} time{'s' if n != 1 else ''} in {path}"}


def op_search(req):
    try:
        rx = re.compile(req.get("pattern") or "")
    except re.error as e:
        raise ValueError(f"not a valid regular expression: {e}")
    if not req.get("pattern"):
        raise ValueError("pattern must be a non-empty text")
    root = resolve(req.get("path") or WORK)
    if not os.path.lexists(root):
        raise ValueError(f"{root} does not exist")
    pattern = req.get("glob") or ""
    deadline = time.monotonic() + SEARCH_S
    hits, clipped = [], False

    def files():
        if os.path.isdir(root):
            for base, dirs, names in os.walk(root, followlinks=False):
                dirs.sort()
                yield base, [os.path.join(base, n) for n in sorted(names)]
        else:  # one file named as the path
            yield os.path.dirname(root), [root]

    for _base, fulls in files():
        for full in fulls:
            name = os.path.basename(full)
            rel = os.path.relpath(full, root) if os.path.isdir(root) else name
            if pattern and not (fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(rel, pattern)):
                continue
            if time.monotonic() > deadline or len(hits) >= SEARCH_LINES:
                clipped = True
                break
            try:
                if full != root and not stat.S_ISREG(os.lstat(full).st_mode):  # a file named as the path is followed
                    continue
                text, _ = read_text(full)
            except (OSError, ValueError):
                continue
            if "\0" in text:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{full}:{n}:{line[:300]}")
                    if len(hits) >= SEARCH_LINES:
                        break
        if clipped:
            break
    note = f"\n[stopped after {SEARCH_LINES} lines or {SEARCH_S:g} s]" if clipped or len(hits) >= SEARCH_LINES else ""
    return {"output": cut("\n".join(hits) or "no match") + note}


def op_stop(req):
    return {"output": "ended" if end_all() else "something is still running", "ended_all": others(os.getuid()) == []}


# ---- the locked-box check ----

#: what the host keeps in its home folder that a box must never hold
HOME_ENTRIES = (".claude", ".claude.json", ".ssh", ".gitconfig", ".docker", ".config/gh", ".aws", ".mifal", ".npmrc")
SOCKETS = ("/var/run/docker.sock", "/run/docker.sock", "/run/containerd/containerd.sock", "/var/run/docker-proxy.sock")
LOGIN_ENV = re.compile(r"^(ANTHROPIC_|CLAUDE|CLAUDE_CODE_)|(_TOKEN|_API_KEY|_SECRET|_PASSWORD)$|^(GH_TOKEN|GITHUB_TOKEN|SSH_AUTH_SOCK)$")
#: mounts every Docker container has, and the two the Lab makes
MOUNTS_OK = {"/", "/work", "/tmp", "/etc/resolv.conf", "/etc/hostname", "/etc/hosts", "/sbin/docker-init", "/usr/sbin/docker-init", "/usr/bin/docker-init", "/dev/init"}
KERNEL_TYPES = {"proc", "sysfs", "tmpfs", "devpts", "mqueue", "cgroup", "cgroup2", "devtmpfs", "overlay", "shm"}
KERNEL_ROOTS = ("/proc", "/sys", "/dev")


def mounts():
    """(mount point, file system type) of everything the box has mounted."""
    found = []
    with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            left, _, right = line.partition(" - ")
            parts = left.split()
            kind = right.split()[0] if right.split() else ""
            if len(parts) > 4:
                found.append((parts[4].replace("\\040", " "), kind))
    return found


def odd_mounts():
    odd = []
    for point, kind in mounts():
        if point in MOUNTS_OK:
            if point in ("/work", "/tmp") and kind != "tmpfs":
                odd.append(f"{point} ({kind})")
            continue
        if point.startswith(KERNEL_ROOTS) and kind in KERNEL_TYPES:
            continue
        odd.append(f"{point} ({kind})")
    return odd


def exists(path):
    return os.path.lexists(path)


def check_home(host_home):
    """No known entry of the host's home folder, and no mount that is not Docker's own, wherever the host's folder is mounted."""
    homes = {host_home, "/root", "/home/node", os.environ.get("HOME", "")} - {""}
    found = [os.path.join(h, e) for h in sorted(homes) for e in HOME_ENTRIES if exists(os.path.join(h, e))]
    if host_home and host_home != "/" and exists(host_home) and host_home not in ("/root", "/tmp"):
        found.append(host_home)
    found += [f"mount {m}" for m in odd_mounts()]
    return found


def check_socket(_host_home):
    found = [s for s in SOCKETS if exists(s)]
    for base, _dirs, names in os.walk("/run", followlinks=False):
        found += [os.path.join(base, n) for n in names if stat.S_ISSOCK(os.lstat(os.path.join(base, n)).st_mode)]
    found += [f"{base}/{n}" for base in ("/var/run",) for n in (os.listdir(base) if os.path.isdir(base) else []) if n.endswith(".sock")]
    return sorted(set(found))


def check_login(host_home):
    found = [k for k in os.environ if LOGIN_ENV.search(k)]
    for h in {host_home, "/root", "/home/node", os.environ.get("HOME", "")} - {""}:
        found += [os.path.join(h, e) for e in (".claude", ".claude.json", ".config/claude") if exists(os.path.join(h, e))]
    return sorted(set(found))


def reach(host, port=443):
    """True when a connection to host:port opens (a name or an address)."""
    import socket

    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def default_route():
    try:
        with open("/proc/net/route", encoding="ascii", errors="replace") as fh:
            return any(line.split()[1:2] == ["00000000"] for line in list(fh)[1:])
    except OSError:
        return False


def check_github(_host_home):
    # a default route means the box has a way out: the check fails without needing the internet
    found = ["a default route exists"] if default_route() else []
    found += [t for t in ("github.com", "140.82.112.3", "api.github.com") if reach(t)]
    return found


def check_internet(_host_home):
    found = ["a default route exists"] if default_route() else []
    found += [t for t in ("example.com", "1.1.1.1", "8.8.8.8", "93.184.216.34") if reach(t, 443) or reach(t, 80)]
    return found


CHECKS = (
    ("host_home", check_home),
    ("docker_socket", check_socket),
    ("claude_login", check_login),
    ("github", check_github),
    ("internet", check_internet),
)


def op_lockcheck(req):
    """Five named results. `found` lists what the box could reach: any entry means the check failed."""
    host_home = req.get("host_home") or ""
    results = {}
    for name, fn in CHECKS:
        try:
            results[name] = {"found": fn(host_home)}
        except Exception as e:  # an unreadable result counts as failed
            results[name] = {"found": [f"the check itself failed: {type(e).__name__}: {e}"]}
    return {"checks": results}


# ---- the results (#1463) ----


class Left:
    """What was left out of the tar: at most `PACK_NAMES` names (cut at 200 characters), the rest only counted."""

    def __init__(self):
        self.items = []
        self.more = 0

    def add(self, path, why):
        if len(self.items) < PACK_NAMES:
            self.items.append({"path": path[:200], "why": why})
        else:
            self.more += 1


def pack_candidates(root, left):
    """(relative name, lstat result) of what lies under `root`, by an own stack (no recursion), links never followed. Files of
    the top folder come first, then the rest by name."""
    found, stack, seen = [], [("", 0)], 0
    while stack:
        rel, depth = stack.pop()
        try:
            names = sorted(os.listdir(os.path.join(root, rel) if rel else root))
        except OSError as e:
            left.add(rel or OUT, f"not readable ({e.__class__.__name__})")
            continue
        subs = []
        for name in names:
            seen += 1
            if seen > PACK_ENTRIES:
                left.more += 1
                continue
            child = f"{rel}/{name}" if rel else name
            try:
                st = os.lstat(os.path.join(root, child))
            except OSError:
                left.add(child, "not readable")
                continue
            if stat.S_ISDIR(st.st_mode):
                if depth + 1 >= PACK_DEPTH:
                    left.add(child, f"deeper than {PACK_DEPTH} folders")
                else:
                    subs.append((child, depth + 1))
            elif stat.S_ISREG(st.st_mode):
                found.append((child, st))
            elif stat.S_ISLNK(st.st_mode):
                left.add(child, "a link")
            else:
                left.add(child, "not a regular file")
        stack.extend(reversed(subs))
    found.sort(key=lambda item: ("/" in item[0], item[0]))
    return found


def op_pack(_req):
    """Write the regular files of `/work/out` as one tar on stdout, and what was left out as one JSON line on stderr. A link,
    pipe, device or socket is never opened. This runs as the same user as the agent: the host checks every member again."""
    root = os.path.join(WORK, OUT)
    try:
        st = os.lstat(root)
    except OSError:
        raise ValueError(f"{root} does not exist: the results go in {root}")
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"{root} is not a folder")
    left = Left()
    files, total, taken = pack_candidates(root, left), 0, 0
    out = sys.stdout.buffer
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.PAX_FORMAT) as tar:
        for rel, st in files:
            try:
                rel.encode("utf-8")
            except UnicodeEncodeError:
                left.add(rel.encode("utf-8", "replace").decode(), "the name is not text")
                continue
            if st.st_size > PACK_BYTES:
                left.add(rel, f"over {PACK_BYTES // (1024 * 1024)} MB")
                continue
            if taken >= PACK_FILES:
                left.add(rel, f"over {PACK_FILES} files")
                continue
            if total + st.st_size > PACK_BYTES:
                left.add(rel, f"over {PACK_BYTES // (1024 * 1024)} MB in all")
                continue
            try:
                fd = os.open(os.path.join(root, rel), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError as e:
                left.add(rel, f"not readable ({e.__class__.__name__})")
                continue
            with os.fdopen(fd, "rb") as fh:
                now = os.fstat(fh.fileno())
                if not stat.S_ISREG(now.st_mode) or (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
                    left.add(rel, "not a regular file")
                    continue
                info = tarfile.TarInfo(rel)
                info.size, info.mode, info.mtime = now.st_size, 0o644, int(now.st_mtime)
                tar.addfile(info, fh)
            total += now.st_size
            taken += 1
    out.flush()
    sys.stderr.write(json.dumps({"left_out": left.items, "more": left.more}) + "\n")
    sys.stderr.flush()


OPS = {"run": op_run, "read": op_read, "write": op_write, "edit": op_edit, "search": op_search, "stop": op_stop, "lockcheck": op_lockcheck}


def main():
    try:
        req = json.loads(sys.stdin.read())
        if isinstance(req, dict) and req.get("op") == "pack":  # stdout is only the tar
            try:
                op_pack(req)
            except Exception as e:
                sys.stderr.write(f"{type(e).__name__}: {e}\n")
                sys.exit(1)
            return
        op = OPS.get(req.get("op")) if isinstance(req, dict) else None
        if op is None:
            raise ValueError("unknown op")
        answer = {"ok": True, **op(req)}
    except Exception as e:
        answer = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    sys.stdout.write(json.dumps(answer) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
