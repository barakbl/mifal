"""Round 1 of #1578: can Linux count the tries of the wall, and what does it cost? (docs/security.md, "Counting on Linux")

Run by the CI job `wall-linux`, on GitHub's runner:

    cd server && uv run python ../scripts/wall_count_experiment.py [--out FILE] [--runs N]

It looks at what this kernel offers (Landlock's own messages need the audit log or the kernel log, which a user cannot read),
then runs the same made-up tries through the counter alone (what `report` would be) and through the counter in front of the
wall (what `on` would be), and times a few commands bare, in the wall as it is today, and with the counter. It never fails:
what goes wrong is written into the result. The result goes to FILE (JSON, with `lines`, the short text that the test
`tests/test_wall_experiment.py` shows), and `MIFAL_WALL_EXPERIMENT=FILE` is added to `$GITHUB_ENV` when that file exists.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from mifal.runtime import wall

COUNTER = Path(wall.__file__).with_name("wall_count.py")
SERVER = Path(__file__).resolve().parent.parent / "server"
TRIES = """\
import socket, sys
port, ssh, home = int(sys.argv[1]), sys.argv[2], sys.argv[3]
for _ in range(2):
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect(("127.0.0.1", port))
        print("connected")
    except OSError as exc:
        print("refused", exc.errno)
    s.close()
try:
    open(ssh + "/id_made_up").read()
    print("read ok")
except OSError as exc:
    print("read failed", exc.errno)
try:
    open(home + "/new.txt", "w").write("x")
    print("write ok")
except OSError as exc:
    print("write failed", exc.errno)
"""
OPENS = """\
import os, sys
folder, total, procs = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
each = total // procs
kids = []
for p in range(procs):
    pid = os.fork() if procs > 1 else 0
    if pid == 0:
        for i in range(each):
            with open(f"{folder}/f{(p * each + i) % 500}", "rb") as f:
                f.read(1)
        if procs > 1:
            os._exit(0)
        break
    kids.append(pid)
for pid in kids:
    os.waitpid(pid, 0)
"""


def sh(argv: list[str], timeout: float = 60) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError as exc:
        return f"unreadable ({exc.strerror})"


def landlock_abi() -> str:
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    abi = libc.syscall(444, None, 0, 1)  # landlock_create_ruleset(NULL, 0, VERSION)
    return str(abi) if abi > 0 else f"none ({os.strerror(ctypes.get_errno())})"


def can_read_audit() -> str:
    try:
        s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 9)  # NETLINK_AUDIT
    except OSError as exc:
        return f"no ({exc.strerror})"
    try:
        s.bind((0, 1))  # the group that carries the audit records (AUDIT_NLGRP_READLOG)
        return "yes"
    except OSError as exc:
        return f"no ({exc.strerror})"
    finally:
        s.close()


def can_read_kernel_log() -> str:
    code, out = sh(["dmesg"], 10)
    return "yes" if code == 0 else f"no ({out.splitlines()[0][:60] if out else code})"


def environment() -> dict[str, str]:
    code, bwrap = sh(["bwrap", "--version"], 10)
    return {
        "kernel": platform.release(), "machine": platform.machine(), "landlock_abi": landlock_abi(),
        "ptrace_scope": read("/proc/sys/kernel/yama/ptrace_scope"), "bwrap": bwrap if code == 0 else f"no ({bwrap})",
        "audit_log": can_read_audit(), "kernel_log": can_read_kernel_log(), "python": platform.python_version(),
        "cpus": str(os.cpu_count()),
    }


class Setup:
    """The made-up place: a mifal home and a login folder with a file in it, and a stand-in server on a closed port."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.home, self.user = root / "mifal-home", root / "user"
        (self.user / ".ssh").mkdir(parents=True)
        self.home.mkdir()
        (self.user / ".ssh" / "id_made_up").write_text("made up\n")
        (root / "tries.py").write_text(TRIES)
        (root / "opens.py").write_text(OPENS)
        self.files = root / "files"
        self.files.mkdir()
        for i in range(500):
            (self.files / f"f{i}").write_text("x" * 20)
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(16)
        self.port = self.server.getsockname()[1]
        self.policy = wall.default_policy("on", home=self.home, user_home=self.user, ports=[self.port], environ={})
        self.n = 0

    def close(self) -> None:
        self.server.close()

    def counter(self, argv: list[str], log: Path, watch: str = "all") -> list[str]:
        out = [sys.executable, "-S", str(COUNTER), "--log", str(log), "--ports", ",".join(map(str, self.policy.ports)), "--watch", watch]
        for flag, values in (("--closed", self.policy.closed), ("--reopen", self.policy.reopen), ("--reopen-read", self.policy.reopen_read)):
            for v in values:
                out += [flag, v]
        return [*out, "--", *argv]

    def walled(self, argv: list[str]) -> list[str]:
        found = wall.detect()
        if found is None or found[0] != "bwrap":
            raise OSError("bwrap is not installed")
        return wall.linux_argv(found[1], self.policy, argv)

    def log(self) -> Path:
        self.n += 1
        path = self.root / f"count-{self.n}.log"
        path.write_text("")
        return path


def count_tries(s: Setup) -> dict:
    """The same made-up tries through the counter alone (`report`) and the counter in front of the wall (`on`)."""
    argv = [sys.executable, str(s.root / "tries.py"), str(s.port), str(s.user / ".ssh"), str(s.home)]
    result: dict = {}
    for name, build in (("report", lambda a, log: s.counter(a, log)), ("on", lambda a, log: s.counter(s.walled(a), log))):
        log = s.log()
        try:
            code, out = sh(build(argv, log), 60)
        except OSError as exc:
            result[name] = {"error": str(exc)}
            continue
        failed = log.with_name("count-failed")
        result[name] = {
            "exit": code, "lines": [ln for ln in log.read_text().splitlines()], "program_said": out.splitlines()[-6:],
            "failed": failed.read_text().strip() if failed.exists() else "",
        }
        failed.unlink(missing_ok=True)
    return result


def _in(cwd: Path, argv: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=300, check=False, cwd=cwd)
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)
    return proc.returncode, proc.stdout[-200:]


def timings(s: Setup, runs: int) -> dict:
    """Median milliseconds of a few commands in five ways, alternating so that a slow moment hits all of them."""
    cmds = {
        "true": (["true"], runs * 2, None),
        "python -c pass": ([sys.executable, "-c", "pass"], runs * 2, None),
        "pytest test_git_safe": ([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_git_safe.py"], max(3, runs // 3), SERVER),
        "20000 opens x1": ([sys.executable, str(s.root / "opens.py"), str(s.files), "20000", "1"], max(3, runs // 3), None),
        "20000 opens x4": ([sys.executable, str(s.root / "opens.py"), str(s.files), "20000", "4"], max(3, runs // 3), None),
    }
    variants = {
        "bare": lambda a: a,
        "wall": lambda a: s.walled(a),
        "count_connect": lambda a: s.counter(a, s.log(), "connect"),
        "count_all": lambda a: s.counter(a, s.log(), "all"),
        "wall_count_all": lambda a: s.counter(s.walled(a), s.log(), "all"),
    }
    out: dict = {}
    for name, (argv, n, cwd) in cmds.items():
        samples: dict[str, list[float]] = {v: [] for v in variants}
        bad: dict[str, int] = {v: 0 for v in variants}
        for _ in range(n):
            for v, build in variants.items():
                try:
                    full = build(argv)
                except OSError as exc:
                    bad[v] += 1
                    out.setdefault("errors", []).append(f"{v}: {exc}")
                    continue
                start = time.perf_counter()
                code, _o = _in(cwd or Path(s.root), full)
                samples[v].append((time.perf_counter() - start) * 1000)
                bad[v] += code != 0
        out[name] = {v: (round(statistics.median(t), 1) if t else None) for v, t in samples.items()}
        out[name]["failed_runs"] = {v: b for v, b in bad.items() if b}
        out[name]["runs"] = n
    return out


def lines_of(result: dict) -> list[str]:
    env = result.get("env", {})
    lines = [
        f"kernel {env.get('kernel')} {env.get('machine')} landlock_abi={env.get('landlock_abi')} ptrace_scope={env.get('ptrace_scope')} "
        f"cpus={env.get('cpus')} bwrap={env.get('bwrap')}",
        f"audit_log_readable={env.get('audit_log')}; kernel_log_readable={env.get('kernel_log')}",
    ]
    counts = result.get("counts", {})
    for mode in ("report", "on"):
        c = counts.get(mode, {})
        said = " ".join(c.get("program_said", []))
        lines.append(f"{mode}: counted={len(c.get('lines', []))} exit={c.get('exit')} failed={c.get('failed') or '-'} said=[{said}]"
                     if "error" not in c else f"{mode}: error {c['error']}")
    lines.append("lines(on)=" + "|".join(counts.get("on", {}).get("lines", [])).replace("tried\t", "")[:110])
    lines.append("ms bare/wall/cnt-conn/cnt-all/wall+cnt-all:")
    for name, row in result.get("times", {}).items():
        if name == "errors":
            lines.append("errors: " + "; ".join(row)[:200])
            continue
        lines.append(f"{name} (x{row['runs']}): " + "/".join(str(row.get(v)) for v in ("bare", "wall", "count_connect", "count_all", "wall_count_all"))
                     + (f" failed={row['failed_runs']}" if row["failed_runs"] else ""))
    if result.get("error"):
        lines.append("script error: " + result["error"][-300:])
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=os.path.join(os.environ.get("RUNNER_TEMP", tempfile.gettempdir()), "wall-count.json"))
    parser.add_argument("--runs", type=int, default=9)
    args = parser.parse_args()
    result: dict = {}
    root = Path(tempfile.mkdtemp(prefix="mifal-count-"))
    setup = None
    try:
        result["env"] = environment()
        setup = Setup(root)
        result["counts"] = count_tries(setup)
        result["times"] = timings(setup, args.runs)
    except Exception:  # noqa: BLE001 - the result says what went wrong; the job goes on to show it
        result["error"] = traceback.format_exc()
    finally:
        if setup is not None:
            setup.close()
        shutil.rmtree(root, ignore_errors=True)
    result["lines"] = lines_of(result)
    Path(args.out).write_text(json.dumps(result, indent=1))
    print("\n".join(result["lines"]))
    if os.environ.get("GITHUB_ENV"):
        with open(os.environ["GITHUB_ENV"], "a") as f:
            f.write(f"MIFAL_WALL_EXPERIMENT={args.out}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
