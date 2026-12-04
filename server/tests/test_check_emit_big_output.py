"""A check with megabytes of output must still print its JSON result (no "Argument list too long")."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from mifal import explorer
from mifal.runtime.checks_runner import parse_check_output

SEED = Path(__file__).parent.parent / "src" / "mifal" / "seeds" / "checks" / "run-tests.sh"


def _generated(tmp_path: Path) -> tuple[Path, str]:
    p = tmp_path / "gen-test.sh"
    p.write_text(explorer.check_script("test", "true", "repo"))
    return p, "MIFAL_TEST_CMD"


@pytest.fixture(params=["seed", "generated"])
def script_env(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Path, str]:
    if request.param == "seed":
        return SEED, "MIFAL_TEST_CMD"
    return _generated(tmp_path)


def _run(script: Path, env_name: str, cmd: str, tmp_path: Path) -> subprocess.CompletedProcess[bytes]:
    cwd = tmp_path / "wt"
    cwd.mkdir(exist_ok=True)
    env = {**os.environ, env_name: cmd}
    env.pop("MIFAL_JUNIT_FILE", None)
    return subprocess.run(["bash", str(script)], cwd=cwd, env=env, capture_output=True, timeout=120)


def test_five_megabytes_of_failing_output(script_env: tuple[Path, str], tmp_path: Path) -> None:
    script, env_name = script_env
    cmd = "python3 -c \"[print('line %d ' % i + 'y' * 90) for i in range(50000)]; print('THE END')\"; exit 1"
    proc = _run(script, env_name, cmd, tmp_path)
    assert b"Argument list too long" not in proc.stderr
    res = parse_check_output(proc.stdout.decode())
    assert res is not None and res.status == "fail"
    assert res.summary == "Tests failed (exit code 1)"
    assert res.details["output_tail"].rstrip().endswith("THE END")


def test_multibyte_character_at_the_cut(script_env: tuple[Path, str], tmp_path: Path) -> None:
    script, env_name = script_env
    # 2-byte characters; with an odd offset the 20000-byte cut lands inside one
    cmd = "python3 -c \"import sys; sys.stdout.write('a' + 'é' * 30001)\"; exit 1"
    proc = _run(script, env_name, cmd, tmp_path)
    data = json.loads(proc.stdout.decode())
    assert data["status"] == "fail"
    assert data["details"]["output_tail"].endswith("é")

