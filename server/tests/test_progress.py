"""#303: live progress of a test step: sanitising, redaction, the event stream, the API and the slot queue."""

from __future__ import annotations

import asyncio
import json

import pytest
from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run

from mifal.runtime import progress
from mifal.runtime.bus import EventBus
from mifal.runtime.check_slots import check_slot
from mifal.runtime.redact import Redactor
from mifal.runtime import targeted_tests

SECRET = "sk-live-0123456789abcdef"


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def test_events_are_throttled_deduplicated_and_only_sent_to_watchers(tmp_path, monkeypatch) -> None:
    bus = EventBus()
    t = progress.Tracker(bus, "7", 1, "02-run-tests")
    t.on_progress({"phase": "p", "total": 10, "done": 1, "failed": 0, "current": "a", "failures": []})
    assert not bus._subs  # nobody watches: nothing is queued anywhere
    q = bus.subscribe()
    t2 = progress.Tracker(bus, "7", 1, "02-run-tests")
    t2.on_progress({"total": 10, "done": 1, "failed": 0})
    t2.on_progress({"total": 10, "done": 2, "failed": 0})  # within 2 s of the last event: held back
    assert q.qsize() == 1
    first = q.get_nowait()
    assert first["type"] == "progress" and first["progress"]["done"] == 1 and first["step"] == "02-run-tests"
    clock = iter([100.0, 103.0, 103.0, 104.0])
    monkeypatch.setattr(progress.time, "monotonic", lambda: next(clock))
    t3 = progress.Tracker(bus, "8", 1, "s")
    t3.on_progress({"total": 5, "done": 1, "failed": 0})
    t3.on_progress({"total": 5, "done": 1, "failed": 0})  # nothing changed: no event
    assert q.qsize() == 1
    q.get_nowait()
    assert q.qsize() == 0


def test_a_secret_in_a_test_name_is_redacted_in_the_tracker_the_event_and_the_api(api, project) -> None:
    redactor = Redactor(env={"API_KEY": SECRET})
    assert SECRET not in redactor.text(f"x {SECRET}")
    bus = EventBus()
    q = bus.subscribe()
    rec = write_run(project, ctx_of(api).engine, "7", 1, status="running",
                    steps=[step(1, "n_tests", "Run tests", "check", "running", check_kind="test")])
    step_id = rec.steps[0].id
    t = progress.begin(project.root, "7", 1, step_id, bus, redactor)
    try:
        t.on_progress({"phase": "tests", "total": 3, "done": 1, "failed": 1, "current": f"test_{SECRET}",
                       "failures": [f"tests/test_a.py::test_{SECRET}"]})
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        assert events and SECRET not in str(events)
        body = api.get(f"{R}/runs/7/1").json()
        assert SECRET not in str(body["step_progress"])
        got = body["step_progress"][step_id]
        assert (got["total"], got["done"], got["failed"], got["state"]) == (3, 1, 1, "running")
        assert got["has_counts"] is True
    finally:
        progress.finish(project.root, "7", 1, step_id)
    assert api.get(f"{R}/runs/7/1").json()["step_progress"] == {}  # a finished step shows nothing


def test_the_board_card_carries_the_progress_of_its_running_test_step(api, project) -> None:
    rec = write_run(project, ctx_of(api).engine, "7", 1, status="running", active=["01-run-tests"],
                    steps=[step(1, "n_tests", "Run tests", "check", "running", check_kind="test")])
    t = progress.begin(project.root, "7", 1, rec.steps[0].id, None)
    try:
        t.on_progress({"total": 4, "done": 2, "failed": 0})
        assert progress.for_run(project.root, rec)[rec.steps[0].id]["done"] == 2
    finally:
        progress.finish(project.root, "7", 1, rec.steps[0].id)


def test_the_slot_queue_counts_the_checks_ahead(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("mifal.runtime.check_slots.POLL_S", 0.02)
    log: dict[str, list] = {"a": [], "b": [], "c": []}

    async def go() -> None:
        async def hold(name: str, delay: float) -> None:
            async with check_slot(tmp_path, 1, on_queue=log[name].append):
                await asyncio.sleep(delay)

        await asyncio.gather(hold("a", 0.2), _later(hold("b", 0.1), 0.05), _later(hold("c", 0.1), 0.1))

    async def _later(coro, delay):
        await asyncio.sleep(delay)
        await coro

    asyncio.run(go())
    assert log["a"] == []  # a slot was free: no queue
    assert log["b"][0] == 0 and log["b"][-1] is None
    assert log["c"][0] == 1 and 0 in log["c"] and log["c"][-1] is None


def test_a_raising_queue_callback_does_not_break_the_check(tmp_path) -> None:
    async def go() -> str:
        async def hold() -> None:
            async with check_slot(tmp_path, 1):
                await asyncio.sleep(0.1)

        task = asyncio.create_task(hold())
        await asyncio.sleep(0.02)

        def bad(_: int | None) -> None:
            raise RuntimeError("x")

        async with check_slot(tmp_path, 1, on_queue=bad):
            pass
        await task
        return "ok"

    assert asyncio.run(go()) == "ok"


def test_vitest_and_jest_commands_get_the_reporter_only_when_asked() -> None:
    plain = targeted_tests.build_commands("cd web && npx vitest run", ["web/src/a.test.ts"])
    assert all("--reporter" not in c.command for c in plain)
    with_progress = targeted_tests.build_commands("cd web && npx vitest run", ["web/src/a.test.ts"], progress=True)
    assert "--reporter=default --reporter=" in with_progress[0].command
    assert "mifal-vitest-reporter.mjs" in with_progress[0].command
    jest = targeted_tests.build_commands("npx jest", ["a.test.js"], progress=True)
    assert "--reporters=default" in jest[0].command
    own = targeted_tests.build_commands("npx vitest run --reporter=dot", ["a.test.js"], progress=True)
    assert own[0].command.count("--reporter") == 1
    py = targeted_tests.build_commands("pytest", ["tests/test_a.py"], progress=True)
    assert py[0].command == 'pytest tests/test_a.py -m "not perf"'


def test_for_run_needs_only_a_live_tracker_of_a_running_step(api, project) -> None:
    """#833: the saved record of a running test step has no check_kind yet; the live tracker is enough."""
    rec = write_run(project, ctx_of(api).engine, "7", 1, status="running", active=["01-run-tests"],
                    steps=[step(1, "n_tests", "Run tests", "check", "running"),
                           step(2, "n_done", "Done", "check", "succeeded")])
    running, finished = rec.steps[0].id, rec.steps[1].id
    assert rec.steps[0].check_kind is None
    t = progress.begin(project.root, "7", 1, running, None)
    t2 = progress.begin(project.root, "7", 1, finished, None)
    try:
        t.on_progress({"total": 4, "done": 2, "failed": 0})
        t2.on_progress({"total": 4, "done": 4, "failed": 0})
        assert set(progress.for_run(project.root, rec)) == {running}  # a finished step shows nothing
    finally:
        progress.finish(project.root, "7", 1, running)
        progress.finish(project.root, "7", 1, finished)
    assert progress.for_run(project.root, rec) == {}  # no tracker, nothing


def _web_pkg(tmp_path, script):
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    if script is not None:
        (web / "package.json").write_text(json.dumps({"scripts": {"test": script}}))
    return tmp_path


def _npm(tmp_path, base="cd web && npm test", tests=("web/a.test.ts",), root=True):
    cmds = targeted_tests.build_commands(base, list(tests), progress=True, root=tmp_path if root else None)
    return cmds[0].command


def test_npm_test_gets_the_reporter_after_the_separator_when_the_script_runs_vitest_or_jest(tmp_path) -> None:
    from mifal.runtime.progress import JEST_REPORTER, VITEST_REPORTER

    _web_pkg(tmp_path, "vitest run")
    assert _npm(tmp_path) == f"npm test -- a.test.ts --reporter=default --reporter={VITEST_REPORTER}"
    _web_pkg(tmp_path, "jest --ci")
    assert _npm(tmp_path) == f"npm test -- a.test.ts --reporters=default --reporters={JEST_REPORTER}"
    _web_pkg(tmp_path, "cross-env X=1 vitest run")
    assert "--reporter=default --reporter=" in _npm(tmp_path)
    _web_pkg(tmp_path, "tsc -b && vitest run")
    assert "--reporter=default" in _npm(tmp_path)
    for base in ("cd web && pnpm test", "cd web && yarn test", "cd web && npm run test", "cd web && bun run test"):
        assert "--reporter=default" in _npm(tmp_path, base)


def test_npm_test_is_left_alone_when_the_script_is_not_a_plain_runner(tmp_path) -> None:
    for script in ("vitest run --reporter=dot", "./scripts/test.sh", "turbo run test", "nx test", "vitest run && tsc"):
        _web_pkg(tmp_path, script)
        assert "--reporter" not in _npm(tmp_path), script
    _web_pkg(tmp_path, None)
    assert "--reporter" not in _npm(tmp_path)  # no package.json
    (tmp_path / "web" / "package.json").write_text("{not json")
    assert "--reporter" not in _npm(tmp_path)
    _web_pkg(tmp_path, "vitest run")
    assert _npm(tmp_path, root=False) == "npm test -- a.test.ts"  # no root: text only, as before


def test_script_reporter_args_for_the_full_suite(tmp_path) -> None:
    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest run"}}')
    assert targeted_tests.script_reporter_args(tmp_path).startswith("--reporter=default --reporter=")
    (tmp_path / "package.json").write_text('{"scripts": {"test": "make test"}}')
    assert targeted_tests.script_reporter_args(tmp_path) is None
