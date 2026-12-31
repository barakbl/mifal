from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Opt-in RAM disk (docs/ci.md, "Test speed"): MIFAL_TEST_TMP names an existing folder (scripts/ramdisk.sh makes one);
# every temp dir below and every `tmp_path` of the run lands in it. Unset (CI, Linux) changes nothing.
_RAM_TMP = os.environ.get("MIFAL_TEST_TMP")
if _RAM_TMP:
    if not os.path.isdir(_RAM_TMP):
        raise SystemExit(f"MIFAL_TEST_TMP={_RAM_TMP} is not a folder (macOS: scripts/ramdisk.sh create)")
    os.environ["TMPDIR"] = _RAM_TMP
    tempfile.tempdir = None  # forget a cached default so mkdtemp reads TMPDIR

#: scratch dirs made at import (one set per process, xdist workers included); removed when the session ends
_SCRATCH: list[str] = []


def _scratch(prefix: str) -> str:
    path = tempfile.mkdtemp(prefix=prefix)
    _SCRATCH.append(path)
    return path


# No `hooks/*.sample` and no templates in any repo a test (or product code under test) creates: an empty template dir
# for every `git init` / `git clone`, inherited by every child process. Saves ~15 files per repo.
os.environ["GIT_TEMPLATE_DIR"] = _scratch("mifal-test-gittpl-")

# Hard guard: before anything from mifal is imported, MIFAL_HOME must point at a scratch dir, so no test (or broken
# import) can ever reach the real ~/.mifal. Always, also when the shell has these set (a mifal agent's shell points at the
# real brain), and one per xdist worker. The autouse fixture below still gives every test its own home.
os.environ["MIFAL_HOME"] = _scratch("mifal-test-home-")
# Same for the Claude config dir (memory notes, docs/repo-knowledge.md §9): even a test that undoes the fixture's
# patch, or code that runs at import, never reaches the real ~/.claude.
os.environ["MIFAL_CLAUDE_DIR"] = _scratch("mifal-test-claude-")

# Typer forces a colour terminal under GITHUB_ACTIONS/FORCE_COLOR: help text then carries ANSI codes and the CLI
# tests can't match plain option names. Read once, when typer.rich_utils is imported, so set it before mifal is.
os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"

os.environ["MIFAL_BRAIN_DIR"] = _scratch("mifal-test-brain-")
# No owner key in the tests that are not about it (docs/security.md); the owner-key tests turn it on with `owner_key_on`.
os.environ["MIFAL_OWNER_KEY"] = "off"

import sys

# the seeding plugin lives in the package (the nightly hunt and the proof of a fix load it too): bare name, so `-p mifal_seed` does not register it twice
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "mifal" / "runtime" / "seed_plugin"))

import pytest
import repo_template
from api_helpers import app_client
from sqlalchemy import event
from sqlalchemy.engine import Engine

from mifal import home as home_mod
from mifal.config import Project, load_project
from mifal.initialize import seed_repo
from shard import parse_shard, shard_of


#: the retried-attempt text and the leak check (tests/flakeguard.py; docs/flaky-tests.md)
pytest_plugins = ["flakeguard", "mifal_seed"]


def _remove_scratch() -> None:
    for path in _SCRATCH:
        shutil.rmtree(path, ignore_errors=True)
    _SCRATCH.clear()


atexit.register(_remove_scratch)  # a worker that dies without a session end
atexit.register(repo_template.cleanup)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--shard", default=None, metavar="I/N",
                     help="run only the test files of shard I of N (stable hash of the file name; CI splits the suite)")


@event.listens_for(Engine, "connect")
def _sqlite_no_sync(dbapi_connection, _record) -> None:
    """Test-only: SQLite engines made in tests skip the disk syncs (a test DB never has to survive a power cut)."""
    import sqlite3

    if isinstance(dbapi_connection, sqlite3.Connection):
        dbapi_connection.execute("PRAGMA synchronous=OFF")


def pytest_sessionstart(session: pytest.Session) -> None:
    """Test-only: `os.fsync` is a no-op for the whole session (atomic writes keep their temp-file + rename)."""
    os.fsync = lambda fd: None  # type: ignore[assignment]
    if session.config.getoption("cov_source", None):
        _import_every_module()


def _import_every_module() -> None:
    """The test map (docs/ci.md) records coverage per test. A module imported for the first time inside a test (hub.py
    imports `chat` lazily) would put its import-time lines in that test's list, and the first test of each process or
    shard would differ. Importing every module before the first test keeps those lines out of every list."""
    import importlib
    import pkgutil

    import mifal

    for mod in pkgutil.walk_packages(mifal.__path__, "mifal."):
        try:
            importlib.import_module(mod.name)
        except Exception:  # a module that cannot be imported here is imported by the test that needs it
            pass


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """No test may have written into the git repo templates (tests/repo_template.py)."""
    try:
        repo_template.assert_untouched()
    except AssertionError:
        atexit.unregister(repo_template.cleanup)  # keep the modified template for debugging
        raise
    repo_template.cleanup()
    _remove_scratch()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    value = config.getoption("--shard")
    if value is None:
        return
    try:
        index, total = parse_shard(value)
    except ValueError as exc:
        raise pytest.UsageError(str(exc)) from exc
    keep = [i for i in items if shard_of(i.nodeid.split("::")[0], total) == index]
    dropped = [i for i in items if i not in set(keep)]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = keep


@pytest.fixture
def suite_patch():
    """The suite's own patches (its own home, brain, no process scan...). Not the test's `monkeypatch`: a test that calls
    `monkeypatch.undo()` halfway would take these away too, and go on with a home that every xdist worker shares."""
    with pytest.MonkeyPatch.context() as mp:
        yield mp


@pytest.fixture
def monkeypatch(suite_patch: pytest.MonkeyPatch):
    """pytest's own, made after `suite_patch` so that it is undone first."""
    with pytest.MonkeyPatch.context() as mp:
        yield mp


@pytest.fixture(autouse=True)
def stop_wall_watcher():
    """A test that starts a real wall (a deploy under `report`) leaves the denial-log watcher thread: stop it (#1472)."""
    yield
    from mifal.runtime import wall_watch

    wall_watch.watcher.stop()


@pytest.fixture(autouse=True)
def no_ui_process_markers(suite_patch: pytest.MonkeyPatch) -> None:
    """Tests started from inside `mifal serve` (a check or an agent on this repo) must not inherit its process markers:
    with them the test apps start the self-updater and the Host check. Tests that need one set it themselves."""
    from mifal.runtime.childenv import PROCESS_MARKERS

    for name in PROCESS_MARKERS:
        suite_patch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def fresh_process_caches() -> None:
    """Process-wide memo tables (#780) key on ids that fake GitHubs reuse from test to test: start each test empty."""
    from mifal import base_health, base_red, design_profile, design_schemas, doctor, lab, merge_tests_default, toggles

    base_health._RUN_EVENTS.clear()
    base_red._CONFIRMED_OPEN.clear()
    doctor._SIZES.clear()
    toggles._SPECS.clear()
    design_profile._FACTS.clear()
    design_schemas._DEFS.clear()
    merge_tests_default._MEMO.clear()
    lab.RUNNERS.clear()  # #1388: a Runtime registers the real runner; no test inherits another test's


@pytest.fixture(autouse=True)
def no_real_browser_for_lab_pdf(suite_patch: pytest.MonkeyPatch) -> None:
    """The PDF of an experiment (#1446) opens the page in Chromium. No test starts it by accident: this stand-in answers a tiny PDF.
    `test_lab_pdf_browser.py` sets `lab_pdf.MAKER` back to None and runs the real chain."""
    from mifal import lab_pdf

    async def tiny(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        return b"%PDF-1.4\n%fake\n"

    suite_patch.setattr(lab_pdf, "MAKER", tiny)


_OWN_START: dict[int, int] = {}


def _start_times(pids: list[int]) -> dict[int, int]:
    from mifal.runtime import leftovers

    me = os.getpid()
    if me not in _OWN_START:
        _OWN_START.update(leftovers._read_starts([me]))
    running = [p for p in pids if p != me and _running(p)]
    return {**(leftovers._read_starts(running) if running else {}), **_OWN_START}  # the suite's own pid is always in the answer


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError):
        return True
    return True


@pytest.fixture(autouse=True)
def no_real_process_scan(suite_patch: pytest.MonkeyPatch) -> None:
    """The step and runtime cleanup (#487) looks at the machine's processes; a test never does. Tests of the scan itself
    call `leftovers.read_processes`, and the engine tests that need a table set `leftovers.list_processes`."""
    from mifal.runtime import leftovers

    suite_patch.setattr(leftovers, "list_processes", lambda: [])
    # #1482: the process table, the start times and the open files are not read either; a fake pid never matches a real
    # process, and no test cleans the developer's real temp folder. Start times are real, but the suite process's own is read
    # once (every mark names it), and a pid that is not running is not asked for.
    suite_patch.setattr(leftovers, "read_table", lambda: {})
    suite_patch.setattr(leftovers, "read_starts", _start_times)
    suite_patch.setattr(leftovers, "read_env_text", lambda pids: {})
    from mifal.runtime import temp_folders

    suite_patch.setattr(temp_folders, "read_open", lambda: None)  # cannot read: nothing is removed
    suite_patch.setattr(temp_folders, "temp_dir", lambda: Path("/nonexistent/stubbed-temp"))  # a sweep finds nothing


@pytest.fixture(autouse=True)
def no_real_browser_for_design_shots(suite_patch: pytest.MonkeyPatch) -> None:
    """The designer's self-check and the approvals' screenshot diff (#612) take screenshots inside a build or an Apply:
    a test never starts Chromium for that. This shooter writes the same tiny PNG for every shot; a test that needs other
    pictures (or Chromium missing, or a failure) sets `design_shots.SHOOTER` itself."""
    from mifal import design_shots

    async def tiny(design, option, version, items, out):  # noqa: ANN001
        made = []
        for item, viewport, theme in design_shots.matrix(items):
            folder = out / f"{viewport}-{theme}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / item.file).write_bytes(design_shots.TINY_PNG)
            made.append({
                "screen": item.screen, "state": item.state, "viewport": viewport, "theme": theme, "file": item.file,
                "reached": True,
            })
        return made

    suite_patch.setattr(design_shots, "SHOOTER", tiny)


@pytest.fixture(autouse=True)
def no_real_browser_for_design_facts(suite_patch: pytest.MonkeyPatch) -> None:
    """Finish reads the facts of a demo in a browser (#1303): a test never starts Chromium for that. Without a browser
    there are no facts and the Layout is not compared; a test that needs facts saves `layout` facts itself or sets
    `design_facts.EXTRACTOR`."""
    from mifal import design_facts
    from mifal.design_shots import ChromiumMissing

    async def missing(*_args):  # noqa: ANN002
        raise ChromiumMissing("no browser in the tests")

    suite_patch.setattr(design_facts, "EXTRACTOR", missing)


@pytest.fixture(autouse=True)
def reset_telegram_rate_limit() -> None:
    """`_BLOCKED_UNTIL` is module-level: a 429 provoked by one test would otherwise block the next test that uses the
    same bot token (order-dependent failure under xdist)."""
    from mifal.chat import telegram

    telegram._BLOCKED_UNTIL.clear()


#: what mifal sets for the check it runs; the suite itself runs inside such a check, and the checks that tests start must
#: not see the outer one's values (an outer `MIFAL_TEST_CMD` would replace the command of every fake run)
CHECK_ENV = ("MIFAL_TEST_CMD", "MIFAL_LINT_CMD", "MIFAL_TYPECHECK_CMD", "MIFAL_BUILD_CMD", "MIFAL_JUNIT_FILE",
             "MIFAL_CHANGED_FILES", "MIFAL_BASE_SHA", "PYTEST_ADDOPTS")


@pytest.fixture(autouse=True)
def no_outer_check_env(suite_patch: pytest.MonkeyPatch) -> None:
    for name in CHECK_ENV:
        suite_patch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def mifal_home(tmp_path: Path, suite_patch: pytest.MonkeyPatch):
    """Every test gets its own MIFAL_HOME; the real ~/.mifal is never touched."""
    home = tmp_path / "mifal-home"
    suite_patch.setenv("MIFAL_HOME", str(home))
    yield home
    home_mod.dispose_home_engines()


@pytest.fixture(autouse=True)
def claude_dir(tmp_path: Path, suite_patch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own Claude config dir; the real ~/.claude is never written (docs/repo-knowledge.md §9)."""
    d = tmp_path / "claude-config"
    suite_patch.setenv("MIFAL_CLAUDE_DIR", str(d))
    return d


@pytest.fixture(autouse=True)
def brain_dir(tmp_path: Path, suite_patch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own brain vault; the real one is never written (docs/brain.md; brain.py refuses otherwise)."""
    d = tmp_path / "brain-vault"
    suite_patch.setenv("MIFAL_BRAIN_DIR", str(d))
    return d


@pytest.fixture(autouse=True)
def no_live_service(suite_patch: pytest.MonkeyPatch) -> None:
    """The brain resolver asks the service on the home's port: a test never talks to the developer's real service (#715)."""
    from mifal import brain_resolve

    suite_patch.setattr(brain_resolve, "service_vault", lambda root: None)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    project = load_project(tmp_path / "proj")
    seed_repo(project)
    return load_project(tmp_path / "proj")


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html>SPA</html>")
    (d / "assets" / "app.js").write_text("console.log(1)")
    return d


@pytest.fixture
def client(project: Project, web_dist: Path):
    """The API with the tmp project registered as repo `test` (`api_helpers.R`)."""
    with app_client(project, web_dist) as c:
        yield c


def minimal_graph() -> dict:
    """A small valid-schema graph (Start -> Agent -> Check -> End) as the API's JSON."""
    return {
        "schema_version": 2,
        "nodes": [
            {"id": "n1", "type": "start", "name": "Start", "position": {"x": 0, "y": 0},
             "trigger_label": "mifal:ready", "feedback_target": None},
            {"id": "n2", "type": "agent", "name": "A", "position": {"x": 260, "y": 0},
             "agent": None, "model": None},
            {"id": "n3", "type": "check", "name": "C", "position": {"x": 520, "y": 0},
             "check_id": None},
            {"id": "n4", "type": "end", "name": "End", "position": {"x": 780, "y": 0},
             "final_label": None},
        ],
        "edges": [
            {"id": "e1", "source": "n1", "target": "n2", "outcome": "done",
             "label": None, "max_retries": None},
            {"id": "e2", "source": "n3", "target": "n2", "outcome": "fail",
             "label": "mifal:fixing", "max_retries": 3},
        ],
    }


def wf_body(wid: str = "w", source: str = "empty", **extra) -> dict:
    """A `POST /workflows` body."""
    return {"id": wid, "name": wid.upper(), "description": f"The {wid} workflow", "type": "dev", "source": source, **extra}


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """#836: pytest-rerunfailures runs every attempt inside pytest-timeout's one timer, so a retry that hangs gets no
    timeout of its own. Re-arm the timer at the start of each retry (attempt 2 and later)."""
    if getattr(item, "execution_count", 1) <= 1:
        return
    try:
        from pytest_timeout import _get_item_settings
    except ImportError:  # pytest-timeout is not installed: nothing to arm
        return
    settings = _get_item_settings(item)
    if settings.timeout is None or settings.timeout <= 0 or settings.func_only:
        return
    hooks = item.config.pluginmanager.hook
    hooks.pytest_timeout_cancel_timer(item=item)
    hooks.pytest_timeout_set_timer(item=item, settings=settings)


@pytest.fixture
def real_auto_review() -> None:
    """Ask for this fixture to keep the design studio's automatic review after an Apply (tests/test_design_settings.py)."""


@pytest.fixture(autouse=True)
def _no_auto_review(request: pytest.FixtureRequest, suite_patch: pytest.MonkeyPatch) -> None:
    """The review after an Apply starts reviewers by itself: the other design tests count jobs and versions, so it is off
    unless the test asks for `real_auto_review`."""
    if "real_auto_review" in request.fixturenames:
        return
    from mifal import design_auto_review as aur

    suite_patch.setattr(aur, "start_if_on", lambda *_a, **_k: None)
