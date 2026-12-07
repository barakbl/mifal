#!/usr/bin/env python3
"""Run the board manager's eval cases (server/tests/manager_evals/*.json) with the REAL models and print what they decide.

This COSTS MONEY (one Sonnet call per case, an Opus call when Sonnet is unsure) and needs Claude credentials. CI never
runs it: CI runs the same fixtures with a fake agent (server/tests/test_manager_evals.py).

    scripts/manager_evals.py            # all four cases
    scripts/manager_evals.py 455 468    # only these tickets

Each case prints the expected cause and action, then the model's decision; it exits non-zero when a model recommends an
action the fixture forbids ("must_not")."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "server"


def main(argv: list[str]) -> int:
    env = {k: v for k, v in os.environ.items() if k != "MIFAL_BIND_HOST"}
    env["MIFAL_EVAL_REAL"] = "1"
    cmd = ["uv", "run", "pytest", "-s", "-q", "-p", "no:randomly", "tests/test_manager_evals.py::test_real_models_decide"]
    if argv:
        cmd = [*cmd[:-1], "-k", " or ".join(argv), cmd[-1]]
    return subprocess.run(cmd, cwd=SERVER, env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
