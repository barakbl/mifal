"""A pytest plugin that gives every test the same random numbers in every run (docs/flaky-tests.md, "Seeds").

Before a test starts, `random` (the module's functions), `secrets.randbelow` and `secrets.choice` are seeded from
sha256("<seed>:<test id>"); `MIFAL_TEST_SEED` is the seed (default 0). Afterwards the functions and the `random` state
are put back. Tokens, keys and uuids (`secrets.token_*`, `os.urandom`, `uuid`) stay random. A test that calls
`random.seed(...)` or makes its own `random.Random(n)` keeps its own numbers, because ours are set before it starts.

`--mifal-seeds A-B` runs every selected test once per seed of the range, in one process: the copies are named
`t[mifalseed7]` or `t[param-mifalseed7]`, and a copy draws what `MIFAL_TEST_SEED=7 pytest t` draws.

Standard library and pytest only: the server suite, the nightly hunt and the proof of a fix load it with `-p mifal_seed`."""

from __future__ import annotations

import hashlib
import os
import random
import re
import secrets

import pytest

ENV = "MIFAL_TEST_SEED"
MARK = "mifalseed"
_COPY = re.compile(rf"-?{MARK}(\d+)\]$")

_KEY = pytest.StashKey[tuple[str, int]]()  # (the id the numbers come from, the seed)


def env_seed() -> int:
    raw = os.environ.get(ENV, "").strip()
    if not raw:
        return 0
    try:
        return int(raw)
    except ValueError:
        raise pytest.UsageError(f"{ENV}={raw!r} is not a whole number") from None


def number_for(seed: int, key: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{seed}:{key}".encode()).digest()[:8], "big")


def parse_range(value: str) -> list[int]:
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", value.strip())
    if not m:
        raise pytest.UsageError(f"--mifal-seeds {value!r}: expected A-B (or one number)")
    lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
    if hi < lo:
        raise pytest.UsageError(f"--mifal-seeds {value!r}: the end is before the start")
    return list(range(lo, hi + 1))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--mifal-seeds", default=None, metavar="A-B",
                     help="run every selected test once per seed A..B (the copies are named t[mifalseed7])")


def pytest_configure(config: pytest.Config) -> None:
    env_seed()  # a bad value stops here
    if config.getoption("--mifal-seeds", None):
        parse_range(config.getoption("--mifal-seeds"))
    # pytest-randomly (when on) would reseed `random` inside every test with its own number: ours wins
    if hasattr(config.option, "randomly_reset_seed"):
        config.option.randomly_reset_seed = False


def _key_of(item: pytest.Item) -> tuple[str, int]:
    return item.stash.get(_KEY, (item.nodeid, env_seed()))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem):
    key, seed = _key_of(item)
    number = number_for(seed, key)
    state = random.getstate()
    old = secrets.randbelow, secrets.choice
    rng = random.Random(number)
    random.seed(number)
    secrets.randbelow = lambda n: rng.randrange(n)  # type: ignore[assignment]
    secrets.choice = lambda seq: rng.choice(seq)  # type: ignore[assignment]
    try:
        return (yield)
    finally:
        secrets.randbelow, secrets.choice = old
        random.setstate(state)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call):
    report = yield
    if report.failed:
        key, seed = _key_of(item)
        report.sections.append((
            "MIFAL_TEST_SEED", f"MIFAL_TEST_SEED={seed}\nreplay: {ENV}={seed} pytest '{key}'"))
    return report


def seed_of_nodeid(nodeid: str) -> int | None:
    """The seed in the name of a copy made by `--mifal-seeds`, else None."""
    m = _COPY.search(nodeid)
    return int(m.group(1)) if m else None


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    value = config.getoption("--mifal-seeds", None)
    if not value:
        return
    seeds = parse_range(value)
    out: list[pytest.Item] = []
    for item in items:
        if not isinstance(item, pytest.Function):
            out.append(item)
            continue
        for seed in seeds:
            name = item.name
            suffix = f"{MARK}{seed}"
            new = f"{name[:-1]}-{suffix}]" if name.endswith("]") else f"{name}[{suffix}]"
            copy = pytest.Function.from_parent(
                item.parent, name=new, callspec=getattr(item, "callspec", None), callobj=item.obj,
                fixtureinfo=item._fixtureinfo, keywords={k: True for k in item.keywords},
                originalname=item.originalname)
            if hasattr(item, "id"):  # pytest 9 builds the id from the originalname and the callspec, not from `name`
                params = f"{name[len(item.originalname) + 1:-1]}-{suffix}" if name.endswith("]") else suffix
                copy._id = item.parent.id.child(item.originalname).with_params(params)
            copy.stash[_KEY] = (item.nodeid, seed)
            out.append(copy)
    items[:] = out
