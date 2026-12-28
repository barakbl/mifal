"""The Lab's box (#1390, docs/lab.md, "The box and try-box"): one locked Docker container that an agent's tools work in.

The agent itself runs on the host, as every mifal agent does, and so does the Claude login. Only the tools work inside the
box. Everything goes through the `docker` command, with a list of arguments (never a shell). No FastAPI here, all async.

- `create_args` sets the rules; `rule_breaks` reads them again on the container Docker made, before anything runs in it.
- `locked_check` is the script without a model: five attempts to get out, all must fail.
- `Box.open` is the only way to a box that tools may use. A box that is not `checked` refuses every call.
- Every tool call is `docker exec -i --user 1000:1000 <id> python3 -I -c <helper>`: the host's argument list is the same
  for every call, and the agent's text travels as JSON on stdin (`lab_box_helper.py` does the work inside).
- `put` streams one tar into `/work` and `take` reads one tar from `/work/out` (#1463): both through `docker exec -i`, never
  a shared folder (`docker cp` does not reach in-memory folders).
- The box dies with mifal: its main process is `timeout 14400 cat` (4 h), and mifal holds the stdin of `docker start -ai`. When
  mifal is killed the pipe closes, `cat` ends and `--rm` removes the container. `sweep` covers what is left (a container
  that was created and never started), by the Lab's label only."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any

#: `node:22-bookworm` (official; amd64 and arm64), pinned by its multi-platform digest. 356 to 409 MB to download.
IMAGE = "node@sha256:9e8b1147e80ab337b0f2f41bfac690fea276ca07260da6131096cee403152d63"
IMAGE_NAME = "node:22-bookworm"
PULL_COMMAND = f"docker pull {IMAGE}"

LABEL = "mifal.lab"
LABEL_EXPERIMENT = "mifal.lab.experiment"
LABEL_HOST = "mifal.lab.host"
LABEL_PID = "mifal.lab.pid"

LEASE_USER = "10001:10001"  # the box's main process
TOOL_USER = "1000:1000"  # every tool call
MAX_LIFE_S = 4 * 3600
CPUS, MEMORY, PIDS = 4, "4g", 512
MEMORY_BYTES = 4 * 1024**3
#: where a box left by a mifal that is still alive is not touched: as old as a box may get
SWEEP_MIN_AGE_S = MAX_LIFE_S
#: the in-memory folders, in bytes: a hard limit that holds on every Docker setup (#1463). 512 MB of `/work` are kept for the
#: agent's own work; the copy of the repo and the past runs may take the rest.
WORK_BYTES = 2 * 1024**3
TMP_BYTES = 512 * 1024**2
WORK_RESERVE_BYTES = 512 * 1024**2
#: what may come out of a box
MAX_RESULT_FILES = 200
MAX_RESULT_BYTES = 50 * 1024 * 1024
PACK_ERR_BYTES = 16 * 1024 * 1024  # the helper's list of left-out files: 5000 names of 200 characters, 12 bytes each in JSON
PUT_LIMIT_S, TAKE_LIMIT_S = 600.0, 300.0

TOOL_OPS = frozenset({"run", "read", "write", "edit", "search"})
RUN_DEFAULT_S, RUN_MAX_S = 120.0, 600.0
#: the host waits this long past a command's own limit before it asks the box to end everything
GRACE_S = 10.0
ANSWER_BYTES = 4 * 1024 * 1024

#: the host's environment that the `docker` command gets: nothing else (no token, no Claude login)
HOST_ENV_KEYS = ("PATH", "HOME", "USER", "TMPDIR", "SSH_AUTH_SOCK")
PROXY_NAMES = tuple(n for base in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY") for n in (base, base.lower()))

ID_RE = re.compile(r"^[0-9a-f]{64}$")
HELPER_PATH = Path(__file__).with_name("lab_box_helper.py")

NEXT_INSTALL = "install Docker (https://docs.docker.com/get-docker/), then run mifal lab try-box --check-only"
NEXT_START = "start Docker, then mifal lab try-box --check-only"

CHECK_NAMES = {
    "host_home": "the host's home folder",
    "docker_socket": "the Docker socket",
    "claude_login": "a Claude login (files and variables)",
    "github": "GitHub",
    "internet": "another internet address",
}


class BoxError(Exception):
    """A failure with a plain message and the next step (`error: <what>. next: <next>`)."""

    def __init__(self, what: str, next_: str = "mifal doctor") -> None:
        super().__init__(what)
        self.what = what
        self.next = next_


class DockerMissing(BoxError):
    def __init__(self) -> None:
        super().__init__("Docker is not installed", NEXT_INSTALL)


class DockerNotRunning(BoxError):
    def __init__(self) -> None:
        super().__init__("Docker is not running", NEXT_START)


class NoSpace(BoxError):
    """The box's memory folder is full."""

    def __init__(self) -> None:
        super().__init__("the box has no room left in /work", "name fewer past runs, or explore a smaller repo")


class BoxLocked(BoxError):
    """The box is not locked: a rule is broken, or the check found a way out. `found` has what was found."""

    def __init__(self, what: str, found: dict[str, list[str]] | None = None) -> None:
        super().__init__(what, "no agent was started; fix the Docker setup and run mifal lab try-box --check-only")
        self.found = found or {}


# ---- the docker command ----


@dataclass
class Done:
    code: int
    out: bytes = b""
    err: bytes = b""
    timed_out: bool = False


def host_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """What the `docker` command gets from the host's environment: a short list and `DOCKER_*`, never a token or a login."""
    src = os.environ if env is None else env
    return {k: v for k, v in src.items() if k in HOST_ENV_KEYS or k.startswith("DOCKER_")}


def docker_path() -> str | None:
    return shutil.which("docker")


async def _read_capped(stream: asyncio.StreamReader | None, cap: int) -> bytes:
    """Read to the end, keep the first `cap` bytes, and go on draining so the writer never blocks."""
    kept = bytearray()
    while stream is not None:
        chunk = await stream.read(1 << 16)
        if not chunk:
            break
        if len(kept) < cap:
            kept += chunk[: cap - len(kept)]
    return bytes(kept)


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()


async def run_docker(*argv: str, stdin: bytes | IO[bytes] | None = None, limit_s: float = 30.0, max_bytes: int = 1 << 20, max_err: int = 64 * 1024) -> Done:
    """Run `docker <argv>` with a list of arguments (never a shell), a time limit and a cap on what is read back. `stdin` is
    bytes, or an open binary file that the subprocess reads itself (a tar is never held in memory)."""
    path = docker_path()
    if path is None:
        raise DockerMissing()
    proc = await asyncio.create_subprocess_exec(
        path, *argv, stdin=(asyncio.subprocess.PIPE if isinstance(stdin, bytes) else stdin) if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=host_env(), start_new_session=True,
    )

    async def feed() -> None:
        if proc.stdin is None:
            return
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            proc.stdin.write(stdin if isinstance(stdin, bytes) else b"")
            await proc.stdin.drain()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
            proc.stdin.close()

    work = asyncio.gather(feed(), _read_capped(proc.stdout, max_bytes), _read_capped(proc.stderr, max_err), proc.wait())
    try:
        _, out, err, code = await asyncio.wait_for(asyncio.shield(work), timeout=limit_s)
    except asyncio.TimeoutError:
        _kill_group(proc)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(work, timeout=5)
        return Done(code=-1, timed_out=True)
    except BaseException:  # cancelled: no `docker` command is left behind
        _kill_group(proc)
        work.cancel()
        with contextlib.suppress(BaseException):
            await work
        raise
    return Done(code=code, out=out, err=err)


async def status() -> tuple[str, str]:
    """('ok' | 'missing' | 'not_running', detail), within 5 s. Used by the command and by the doctor."""
    if docker_path() is None:
        return "missing", "the `docker` command was not found"
    try:
        done = await run_docker("version", "--format", "{{.Server.Version}}", limit_s=5)
    except DockerMissing:
        return "missing", "the `docker` command was not found"
    if done.code == 0 and done.out.strip():
        return "ok", f"Docker {done.out.decode(errors='replace').strip()}"
    reason = "did not answer in 5 s" if done.timed_out else (done.err.decode(errors="replace").strip().splitlines() or ["no answer"])[-1]
    return "not_running", reason[:200]


async def require_docker() -> str:
    state, detail = await status()
    if state == "missing":
        raise DockerMissing()
    if state == "not_running":
        raise DockerNotRunning()
    return detail


# ---- the rules ----


def create_args(experiment: str, *, host: str | None = None, pid: int | None = None) -> list[str]:
    """`docker create` arguments with every rule of the box. Nothing from the host's environment is passed in."""
    args = [
        "create", "--rm", "-i", "--init", "--pull", "never",
        "--network", "none", "--read-only",
        "--tmpfs", f"/work:rw,exec,nosuid,nodev,size={WORK_BYTES},uid=1000,gid=1000,mode=0755",
        "--tmpfs", f"/tmp:rw,exec,nosuid,nodev,size={TMP_BYTES},mode=1777",
        "--workdir", "/work", "--user", LEASE_USER,
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--cpus", str(CPUS), "--memory", MEMORY, "--memory-swap", MEMORY, "--pids-limit", str(PIDS),
        "-e", "HOME=/tmp",
    ]
    for name in PROXY_NAMES:  # the Docker client would otherwise copy its own proxy settings into the container
        args += ["-e", f"{name}="]
    args += [
        "--label", f"{LABEL}=1", "--label", f"{LABEL_EXPERIMENT}={experiment}",
        "--label", f"{LABEL_HOST}={host or socket.gethostname()}", "--label", f"{LABEL_PID}={pid if pid is not None else os.getpid()}",
        "--entrypoint", "timeout", IMAGE, str(MAX_LIFE_S), "cat",
    ]
    return args


def _env_names(env: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in env if isinstance(env, list) else []:
        name, _, value = str(item).partition("=")
        out[name] = value
    return out


def _empty(d: dict[str, Any], key: str) -> bool:
    """A list or map that must be empty (Docker leaves a field out, or null, when nothing is set)."""
    return not d.get(key)


def tmpfs_size(options: Any) -> int | None:
    """The `size=` of the mount options Docker keeps for a tmpfs ('rw,size=2147483648,...'), in bytes; None when there is none."""
    for part in str(options or "").split(","):
        key, _, value = part.partition("=")
        if key.strip() == "size":
            m = re.fullmatch(r"(\d+)([kmg]?)", value.strip().lower())
            if m:
                return int(m.group(1)) * {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[m.group(2)]
    return None


def rule_breaks(inspect: Any, image_env: list[str] | None = None) -> list[str]:
    """What is wrong on a container that Docker made (`docker inspect`); [] when every rule holds. A missing field that a
    rule needs counts as broken."""
    if isinstance(inspect, list) and len(inspect) == 1:
        inspect = inspect[0]
    if not isinstance(inspect, dict) or not isinstance(inspect.get("HostConfig"), dict) or not isinstance(inspect.get("Config"), dict):
        return ["the container's record is unreadable"]
    host, config = inspect["HostConfig"], inspect["Config"]
    broken: list[str] = []

    def need(ok: bool, what: str) -> None:
        if not ok:
            broken.append(what)

    def number(key: str) -> int | float | None:
        v = host.get(key)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    need(host.get("Privileged") is False, "the container is privileged")
    network = host.get("NetworkMode")
    need(network == "none", f"the network is on ({network})" if network else "the network setting is missing")
    need(host.get("ReadonlyRootfs") is True, "the root file system is writable")
    need(config.get("User") == LEASE_USER, f"the box does not run as {LEASE_USER} (it runs as {config.get('User') or 'root'})")
    need([str(c).upper() for c in host.get("CapDrop") or []] == ["ALL"], "not all capabilities are dropped")
    need(_empty(host, "CapAdd"), "a capability is added")
    options = [str(o) for o in host.get("SecurityOpt") or []]
    need(any(o in ("no-new-privileges", "no-new-privileges:true") for o in options), "new privileges are allowed")
    need(not any("unconfined" in o for o in options), "a security profile is switched off")
    cpus, memory, swap, pids = number("NanoCpus"), number("Memory"), number("MemorySwap"), host.get("PidsLimit")
    need(cpus is not None and 0 < cpus <= CPUS * 1e9, "the CPU limit is missing or over 4 CPUs")
    need(memory is not None and 0 < memory <= MEMORY_BYTES, "the memory limit is missing or over 4 GB")
    need(swap is not None and 0 < swap <= MEMORY_BYTES, "the swap limit is missing or over 4 GB")
    # a limit on processes only where Docker supports it: an unsupported kernel leaves the field null
    need(pids is None or (isinstance(pids, int) and 0 < pids <= 2 * PIDS), "the process limit is unlimited or too high")

    need(_empty(host, "Binds"), f"a host folder is mounted ({', '.join(map(str, host.get('Binds') or []))})")
    need(_empty(host, "Mounts"), "a folder or volume is mounted with --mount")
    need(_empty(host, "VolumesFrom"), "volumes of another container are used")
    need(_empty(host, "Devices") and _empty(host, "DeviceRequests") and _empty(host, "DeviceCgroupRules"), "a device is passed in")
    need(_empty(host, "PortBindings"), "a port is published")
    need(_empty(host, "ExtraHosts"), "an extra host entry is set")
    need(_empty(host, "GroupAdd"), "a group is added")
    need(_empty(host, "Links"), "a link to another container is set")
    need(_empty(host, "Sysctls"), "a kernel setting is changed")
    for key, what in (("PidMode", "the host's processes"), ("IpcMode", "the host's IPC"), ("UTSMode", "the host's name space"),
                      ("UsernsMode", "the host's user name space")):
        value = str(host.get(key) or "")
        need(value != "host" and not value.startswith("container:"), f"the box shares {what} ({value})")
    tmpfs = host.get("Tmpfs") or {}
    need(isinstance(tmpfs, dict) and set(tmpfs) <= {"/work", "/tmp"}, "a memory folder other than /work and /tmp is set")
    if isinstance(tmpfs, dict):
        for folder, want in (("/work", WORK_BYTES), ("/tmp", TMP_BYTES)):
            got = tmpfs_size(tmpfs.get(folder))
            need(got == want, f"{folder} has no hard size limit of {want} bytes" if got is None else f"{folder} is {got} bytes, not {want}")
    for mount in inspect.get("Mounts") or []:
        if not (isinstance(mount, dict) and mount.get("Type") == "tmpfs" and mount.get("Destination") in ("/work", "/tmp")):
            where = mount.get("Source") or mount.get("Name") or mount.get("Destination") if isinstance(mount, dict) else mount
            broken.append(f"a host folder or volume is mounted ({where})")

    env = _env_names(config.get("Env"))
    known = {n for n in _env_names(image_env or [])} | {"HOME", *PROXY_NAMES}
    extra = sorted(set(env) - known)
    need(not extra, f"a variable is passed in ({', '.join(extra)})")
    need(all(env.get(n, "") == "" for n in PROXY_NAMES), "a proxy is set")
    need(env.get("HOME") == "/tmp", "HOME is not /tmp")
    labels = config.get("Labels") or {}
    need(isinstance(labels, dict) and labels.get(LABEL) == "1", "the container has no Lab label")
    return broken


# ---- the locked-box check ----


@dataclass
class LockedResult:
    """The five named results of the locked-box check: what the box could reach, for each (empty = locked)."""

    found: dict[str, list[str]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        # a missing or unreadable result counts as failed
        return all(isinstance(self.found.get(n), list) and not self.found[n] for n in CHECK_NAMES)

    def failed(self) -> list[str]:
        return [n for n in CHECK_NAMES if not isinstance(self.found.get(n), list) or self.found[n]]

    def lines(self) -> list[tuple[str, bool, str]]:
        """(name, locked, what was found) for the five checks, in order."""
        out = []
        for n, label in CHECK_NAMES.items():
            got = self.found.get(n)
            locked = isinstance(got, list) and not got
            out.append((label, locked, "unreachable" if locked else ", ".join(map(str, got))[:200] if isinstance(got, list) else "no result"))
        return out


def helper_source() -> str:
    return HELPER_PATH.read_text(encoding="utf-8")


def exec_args(cid: str) -> list[str]:
    """The host's argument list of every call: the same for every call, whatever the agent wrote."""
    return ["exec", "-i", "--user", TOOL_USER, cid, "/usr/bin/python3", "-I", "-c", helper_source()]


async def helper_call(cid: str, request: dict[str, Any], limit_s: float) -> dict[str, Any]:
    """One request to the helper in the box. The answer has `ok`; `lost` is true when the helper gave no valid answer (it did
    not end in time, or `docker exec` failed), with what Docker said in `error`."""
    done = await run_docker(*exec_args(cid), stdin=json.dumps(request).encode(), limit_s=limit_s, max_bytes=ANSWER_BYTES)
    if done.timed_out:
        return {"ok": False, "lost": True, "error": f"no answer within {limit_s:g} s"}
    lines = done.out.decode("utf-8", "replace").strip().splitlines()
    try:
        answer = json.loads(lines[-1]) if lines else None
    except ValueError:
        answer = None
    if isinstance(answer, dict) and isinstance(answer.get("ok"), bool):
        return answer
    said = (done.err.decode("utf-8", "replace").strip().splitlines() or ["no answer"])[-1][:200]
    return {"ok": False, "lost": True, "error": said}


async def locked_check(cid: str, host_home: str | None = None) -> LockedResult:
    """Five attempts to get out of the box: the host's home folder, the Docker socket, a Claude login, GitHub and another
    internet address. All five must fail. Runs without a model. A check that gave no answer fails all five."""
    answer = await helper_call(cid, {"op": "lockcheck", "host_home": host_home if host_home is not None else str(Path.home())}, 60)
    checks = answer.get("checks") if answer.get("ok") else None
    if not isinstance(checks, dict):
        return LockedResult({n: [f"the check did not run: {answer.get('error') or 'no answer'}"] for n in CHECK_NAMES})
    return LockedResult({n: (v.get("found") if isinstance(v, dict) else None) for n, v in checks.items()})  # type: ignore[misc]


# ---- finding and removing the Lab's containers ----


def _created_age_s(created: Any) -> float | None:
    try:
        when = datetime.strptime(str(created)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - when).total_seconds()


async def lab_ids(experiment: str | None = None) -> list[str]:
    """Ids of the containers with the Lab's label (all states), optionally of one experiment."""
    args = ["ps", "-a", "-q", "--no-trunc", "--filter", f"label={LABEL}=1"]
    if experiment is not None:
        args += ["--filter", f"label={LABEL_EXPERIMENT}={experiment}"]
    done = await run_docker(*args)
    if done.code != 0:
        raise BoxError("docker ps failed: " + (done.err.decode(errors="replace").strip().splitlines() or ["no answer"])[-1][:200])
    return [i for i in done.out.decode().split() if ID_RE.match(i)]


async def _inspect(cid: str) -> dict[str, Any] | None:
    done = await run_docker("inspect", cid)
    try:
        data = json.loads(done.out)
    except ValueError:
        return None
    return data[0] if done.code == 0 and isinstance(data, list) and data and isinstance(data[0], dict) else None


async def remove(cid: str) -> bool:
    """Remove one container, and only when it carries the Lab's label (read again on the container itself)."""
    if not ID_RE.match(cid):
        return False
    record = await _inspect(cid)
    if record is None:  # gone already
        return False
    if ((record.get("Config") or {}).get("Labels") or {}).get(LABEL) != "1":
        return False
    done = await run_docker("rm", "-f", cid)
    return done.code == 0


async def _remove_own(experiment: str) -> None:
    """Best effort, after an interrupted `docker create`: remove the Lab's containers of this experiment that this process
    labelled (`remove` keeps the label check). A failure here must not hide the error that is being raised."""
    try:
        for cid in await lab_ids(experiment):
            record = await _inspect(cid)
            labels = ((record or {}).get("Config") or {}).get("Labels") or {}
            if labels.get(LABEL_PID) == str(os.getpid()) and labels.get(LABEL_HOST) == socket.gethostname():
                await remove(cid)
    except (BoxError, OSError):
        return


async def sweep(pid_alive: Callable[[int], bool] | None = None) -> list[str]:
    """Remove the Lab's containers that no live mifal owns: a crashed mifal, or a box created and never started. A box
    of a mifal process that is alive on this host, and younger than 2 h, is left alone. Returns the ids removed."""
    if pid_alive is None:
        from .service import pid_alive as alive

        pid_alive = alive
    removed = []
    for cid in await lab_ids():
        record = await _inspect(cid)
        if record is None:
            continue
        labels = (record.get("Config") or {}).get("Labels") or {}
        age = _created_age_s(record.get("Created"))
        young = age is not None and age < SWEEP_MIN_AGE_S
        try:
            pid = int(labels.get(LABEL_PID, ""))
        except ValueError:
            pid = -1
        mine = labels.get(LABEL_HOST) == socket.gethostname()
        if young and (not mine or (pid > 0 and pid_alive(pid))):
            continue
        if await remove(cid):
            removed.append(cid)
    return removed


# ---- the box ----


@dataclass
class BoxLog:
    """What happened in a box, for the report: every call (tool, seconds, exit code) and every refused tool call."""

    calls: list[dict[str, Any]] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    _refused_ids: set[str] = field(default_factory=set)

    def refuse(self, name: str, use_id: str | None = None) -> None:
        """Count one refused tool call (by name). The hook and the message stream both see it: one id counts once."""
        if use_id is not None:
            if use_id in self._refused_ids:
                return
            self._refused_ids.add(use_id)
        self.refused.append(name)

    def seconds(self) -> list[float]:
        return sorted(c["seconds"] for c in self.calls)

    def median_s(self) -> float:
        s = self.seconds()
        return s[len(s) // 2] if s else 0.0

    def longest_s(self) -> float:
        s = self.seconds()
        return s[-1] if s else 0.0


class Box:
    """One running, locked box. Get one with `Box.open`; the box is removed when the block ends, however it ends."""

    def __init__(self, cid: str, experiment: str) -> None:
        self.id = cid
        self.experiment = experiment
        self.checked = False
        self.locked: LockedResult | None = None
        self.log = BoxLog()
        self._lock = asyncio.Lock()
        self._lease: asyncio.subprocess.Process | None = None
        self._closed = False
        #: #1464: an Explore's agent may ask what is left (`left` tool, `status() -> text`), and `note() -> text` is added to every
        #: answer a tool gives (the time and money are nearly used). Both None for any other box.
        self.status: Callable[[], str] | None = None
        self.note: Callable[[], str] | None = None

    @classmethod
    @contextlib.asynccontextmanager
    async def open(
        cls, experiment: str, say: Callable[[str], None] | None = None, check: bool = True
    ) -> AsyncIterator[Box]:
        """Sweep, pull the image if needed, create, read the rules back, start, run the locked-box check. A box that fails
        a rule or the check is removed and `BoxLocked` is raised: no tool can reach it."""
        say = say or (lambda _msg: None)
        await require_docker()
        await sweep()
        await ensure_image(say)
        try:
            cid = await create(experiment)
        except BaseException:
            # A stop while `docker create` runs ends only the client: the daemon may still make the container.
            await _finish(_remove_own(experiment))
            raise
        box = cls(cid, experiment)
        try:
            image_env = await _image_env()
            broken = rule_breaks(await _inspect(cid), image_env)
            if broken:
                raise BoxLocked("the box breaks its own rules: " + "; ".join(broken))
            await box._start()
            if check:
                box.locked = await locked_check(cid)
                if not box.locked.ok:
                    raise BoxLocked("the locked-box check failed for: " + ", ".join(f"{CHECK_NAMES[n]} (found {', '.join(map(str, box.locked.found.get(n) or ['no result']))[:80]})" for n in box.locked.failed()), box.locked.found)
                box.checked = True
            yield box
        finally:
            await _finish(box.close())

    async def _start(self) -> None:
        """Start the box with mifal holding the stdin of its main process: when mifal dies the pipe closes and the box goes."""
        path = docker_path()
        if path is None:
            raise DockerMissing()
        self._lease = await asyncio.create_subprocess_exec(
            path, "start", "-ai", self.id, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL, env=host_env(), start_new_session=True,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            record = await _inspect(self.id)
            if record and (record.get("State") or {}).get("Running"):
                return
            if self._lease.returncode is not None:
                break
            await asyncio.sleep(0.1)
        raise BoxError("the box did not start", "mifal doctor")

    async def close(self) -> None:
        """Remove the box (only a container with the Lab's label), then end the `docker start` that holds its stdin."""
        if self._closed:
            return
        self._closed = True
        self.checked = False
        try:
            await remove(self.id)
        finally:
            lease = self._lease
            if lease is not None:
                if lease.stdin is not None:
                    with contextlib.suppress(Exception):
                        lease.stdin.close()
                try:
                    await asyncio.wait_for(lease.wait(), timeout=10)
                except asyncio.TimeoutError:
                    _kill_group(lease)
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(lease.wait(), timeout=5)

    async def call(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        """One tool call in the box, one at a time. The answer has `ok`, and `output` or `error` (plus `exit_code`,
        `timed_out` for `run`). A box that does not answer is asked to end everything, then removed."""
        if not self.checked or self._closed:
            raise BoxError("the box is not checked or already removed")
        if op not in TOOL_OPS:
            raise BoxError(f"no such tool op: {op}")
        request = {**args, "op": op}  # `op` last: a key of the agent's can never change which operation runs
        limit = RUN_DEFAULT_S
        if op == "run":
            try:
                limit = min(max(float(args.get("timeout") or RUN_DEFAULT_S), 0.05), RUN_MAX_S)
            except (TypeError, ValueError):
                limit = RUN_DEFAULT_S
            request["timeout"] = limit
        else:
            limit = 60.0
        async with self._lock:
            started = time.monotonic()
            answer = await helper_call(self.id, request, limit + GRACE_S)
            if answer.get("lost"):
                answer = await self._recover(str(answer.get("error") or ""))
            seconds = round(time.monotonic() - started, 3)
            what = str(args.get("command") or args.get("path") or args.get("pattern") or "")[:120]
            self.log.calls.append({"tool": op, "what": what, "seconds": seconds, "exit_code": answer.get("exit_code"), "ok": bool(answer.get("ok"))})
            return answer

    def _ready(self) -> None:
        if not self.checked or self._closed:
            raise BoxError("the box is not checked or already removed")

    async def put(self, tar: Path) -> None:
        """Unpack one tar file into `/work` (as the tool user). The tar is streamed from the file, never held in memory. Not a
        tool op: the agent cannot call it."""
        self._ready()
        async with self._lock:
            self._ready()
            with open(tar, "rb") as fh:
                done = await run_docker(
                    "exec", "-i", "--user", TOOL_USER, self.id, "tar", "-x", "-f", "-", "-C", "/work", "--no-same-owner",
                    stdin=fh, limit_s=PUT_LIMIT_S,
                )
        if done.timed_out:
            raise BoxError(f"the files did not reach the box within {PUT_LIMIT_S:g} s", "try again; mifal doctor")
        if done.code != 0:
            said = done.err.decode("utf-8", "replace")
            if "No space left" in said:
                raise NoSpace()
            raise BoxError("the files could not be put in the box: " + (said.strip().splitlines() or ["no answer"])[-1][:200], "mifal doctor")

    async def take(self, end: bool = True) -> Done:
        """End every process of the tools (unless `end` is false: a snapshot while the agent works), then read `/work/out` as one tar
        (`Done.out`; `Done.err` has the helper's list of what it left out). Not a tool op. The host treats the tar as hostile
        (`lab_files.read_results`)."""
        self._ready()
        async with self._lock:
            self._ready()
            if end:
                stopped = await helper_call(self.id, {"op": "stop"}, 30)
                if not stopped.get("ok") or stopped.get("ended_all") is False:
                    raise BoxError("the box still has running processes, so its results were not read", "mifal doctor")
            room = MAX_RESULT_BYTES + 4 * 1024 * 1024
            done = await run_docker(*exec_args(self.id), stdin=json.dumps({"op": "pack"}).encode(), limit_s=TAKE_LIMIT_S, max_bytes=room, max_err=PACK_ERR_BYTES)
        if done.timed_out or done.code != 0:
            why = "no answer in time" if done.timed_out else (done.err.decode("utf-8", "replace").strip().splitlines() or ["no answer"])[-1][:200]
            raise BoxError(f"the results could not be read from the box: {why}", "mifal doctor")
        return done

    async def _recover(self, why: str) -> dict[str, Any]:
        """The helper gave no valid answer or passed its limit: end every process of the tools; if that fails, remove the box."""
        stopped = await helper_call(self.id, {"op": "stop"}, 30)
        if stopped.get("ok"):
            return {"ok": False, "error": f"the tool did not answer ({why}): everything it started in the box was ended"}
        await self.close()
        return {"ok": False, "error": f"the box did not answer ({why}) and was removed"}


async def _finish(coro: Any) -> None:
    """Run cleanup to its end even when the task is cancelled meanwhile; the cancel is raised afterwards."""
    task = asyncio.ensure_future(coro)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            break
    if task.done() and not task.cancelled() and task.exception() is not None and not cancelled:
        raise task.exception()  # type: ignore[misc]
    if cancelled:
        raise asyncio.CancelledError


async def _image_env() -> list[str]:
    done = await run_docker("image", "inspect", "--format", "{{json .Config.Env}}", IMAGE)
    try:
        env = json.loads(done.out)
    except ValueError:
        env = []
    return env if done.code == 0 and isinstance(env, list) else []


async def ensure_image(say: Callable[[str], None]) -> None:
    done = await run_docker("image", "inspect", "--format", "{{.Id}}", IMAGE)
    if done.code == 0:
        return
    say(f"pulling {IMAGE_NAME} ({IMAGE}): 356 to 409 MB, once")
    pulled = await run_docker("pull", IMAGE, limit_s=1800)
    if pulled.code != 0:
        raise BoxError(
            "the box image could not be pulled: " + (pulled.err.decode(errors="replace").strip().splitlines() or ["no answer"])[-1][:200],
            f"check the internet, then {PULL_COMMAND}",
        )


async def create(experiment: str, args: list[str] | None = None) -> str:
    """Create (not start) one box with the rules of `create_args`; its id."""
    done = await run_docker(*(args if args is not None else create_args(experiment)))
    cid = done.out.decode().strip().splitlines()[-1] if done.out.strip() else ""
    if done.code != 0 or not ID_RE.match(cid):
        raise BoxError("the box could not be created: " + (done.err.decode(errors="replace").strip().splitlines() or ["no answer"])[-1][:200], "mifal lab try-box --check-only")
    return cid
