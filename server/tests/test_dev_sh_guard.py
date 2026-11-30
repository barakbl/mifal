"""`scripts/dev.sh` refuses the real mifal home unless `--allow-real-home` is given (docs/service.md)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

DEV_SH = Path(__file__).resolve().parents[2] / "scripts" / "dev.sh"
REFUSAL = "real mifal home"


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name in ("uv", "npm"):  # stubs: a run that gets past the guard ends at once
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    (tmp_path / "real").mkdir(exist_ok=True)
    (tmp_path / "other").mkdir(exist_ok=True)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "MIFAL_REAL_HOME": str(tmp_path / "real"),
        "HOME": str(tmp_path),
    }
    return subprocess.run(
        ["bash", str(DEV_SH), *args], capture_output=True, text=True, env=env, timeout=60, stdin=subprocess.DEVNULL
    )


def test_refuses_the_real_home(tmp_path: Path) -> None:
    proc = _run(tmp_path, "--home", str(tmp_path / "real"))
    assert proc.returncode != 0
    assert REFUSAL in proc.stderr and "mifal service" in proc.stderr


def test_refuses_the_real_home_through_a_symlink(tmp_path: Path) -> None:
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "real").mkdir()
    proc = _run(tmp_path, "--home", str(tmp_path / "link"))
    assert proc.returncode != 0
    assert REFUSAL in proc.stderr


def test_allow_real_home_gets_past_the_guard(tmp_path: Path) -> None:
    proc = _run(tmp_path, "--home", str(tmp_path / "real"), "--allow-real-home")
    assert REFUSAL not in proc.stderr


def test_another_home_is_not_refused(tmp_path: Path) -> None:
    proc = _run(tmp_path, "--home", str(tmp_path / "other"))
    assert REFUSAL not in proc.stderr
