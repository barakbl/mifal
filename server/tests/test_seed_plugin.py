"""The seeding plugin (src/mifal/runtime/seed_plugin/mifal_seed.py): same numbers in every run, a seed per copy, the seed
in a failure. The fake test files live in tmp_path and run in a child pytest."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1] / "src" / "mifal" / "runtime" / "seed_plugin"

DRAWS = '''
import random, secrets, uuid
import pytest

def test_plain():
    print("DRAW plain", random.random(), secrets.randbelow(10**9), secrets.choice(range(10**9)))

@pytest.mark.parametrize("p", ["a", "b"])
def test_param(p):
    print("DRAW param-" + p, random.random(), secrets.randbelow(10**9))

class TestK:
    def test_m(self):
        print("DRAW klass", random.random())

def test_tokens():
    print("TOKEN", secrets.token_hex(8), uuid.uuid4())

def test_own_seed():
    random.seed(5)
    print("OWN", random.random())

def test_boom():
    assert secrets.randbelow(10) < 0
'''


def child(tmp_path: Path, *args: str, seed: str | None = None, source: str = DRAWS) -> subprocess.CompletedProcess:
    (tmp_path / "test_fake.py").write_text(source, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("MIFAL_TEST_SEED", "PYTEST_ADDOPTS")}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(PLUGIN_DIR), env.get("PYTHONPATH", "")]))
    if seed is not None:
        env["MIFAL_TEST_SEED"] = seed
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "mifal_seed", "-p", "no:cacheprovider", "-s", "-q",
                           "-p", "no:randomly", "-p", "no:xdist", *args, "test_fake.py"],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=100)


def lines(proc: subprocess.CompletedProcess, tag: str) -> list[str]:
    return [ln for ln in proc.stdout.splitlines() if re.search(rf"{tag}\b", ln) and ln.startswith(tag)]


def draws(proc: subprocess.CompletedProcess) -> dict[str, str]:
    out = {}
    for ln in proc.stdout.splitlines():
        m = re.search(r"(DRAW \S+|OWN) (.*)$", ln)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def test_two_runs_draw_the_same_numbers(tmp_path):
    a, b = draws(child(tmp_path)), draws(child(tmp_path))
    assert a and a == b


def test_another_seed_draws_other_numbers(tmp_path):
    assert draws(child(tmp_path, seed="1"))["DRAW plain"] != draws(child(tmp_path, seed="2"))["DRAW plain"]


def test_tokens_and_uuids_stay_random(tmp_path):
    one = re.search(r"TOKEN (.*)", child(tmp_path).stdout).group(1)
    two = re.search(r"TOKEN (.*)", child(tmp_path).stdout).group(1)
    assert one != two


def test_a_test_that_seeds_itself_keeps_its_numbers(tmp_path):
    import random
    random.seed(5)
    want = str(random.random())
    assert draws(child(tmp_path, seed="3"))["OWN"] == want == draws(child(tmp_path, seed="9"))["OWN"]


def test_random_order_does_not_change_the_numbers(tmp_path):
    base = draws(child(tmp_path))
    shuffled = draws(child(tmp_path, "-p", "randomly", "--randomly-seed=77"))
    assert shuffled["DRAW plain"] == base["DRAW plain"] and shuffled["DRAW param-a"] == base["DRAW param-a"]


def test_a_failed_test_prints_the_seed(tmp_path):
    proc = child(tmp_path, "-k", "boom", seed="41")
    assert "MIFAL_TEST_SEED=41" in proc.stdout and "replay" in proc.stdout


def test_a_range_makes_a_copy_per_seed_and_a_copy_draws_what_the_env_seed_draws(tmp_path):
    proc = child(tmp_path, "--mifal-seeds", "3-4", "-k", "plain or param or klass or TestK", "--collect-only")
    assert proc.returncode == 0, proc.stdout
    for name in ("test_plain[mifalseed3]", "test_plain[mifalseed4]", "test_param[a-mifalseed3]",
                 "test_param[b-mifalseed4]", "TestK::test_m[mifalseed4]"):
        assert name in proc.stdout
    single = draws(child(tmp_path, "-k", "plain", seed="4"))["DRAW plain"]
    ranged = [ln for ln in child(tmp_path, "--mifal-seeds", "4-4", "-k", "plain").stdout.splitlines() if "DRAW plain" in ln]
    assert ranged and ranged[0].endswith(single)


def test_a_bad_seed_is_refused(tmp_path):
    proc = child(tmp_path, seed="abc")
    assert proc.returncode != 0 and "MIFAL_TEST_SEED" in proc.stdout + proc.stderr
    assert child(tmp_path, "--mifal-seeds", "9-3").returncode != 0
