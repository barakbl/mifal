"""#663: what a running studio job shows: its phase, its steps (tool and file names only), when it last did something."""

from __future__ import annotations

import json
import os

import pytest
from api_helpers import R, StubRuntime, app_client, ctx_of, stub_factory
from test_design_build import built, design_of, parked
from test_design_run import run, studio_of
from test_design_serve import _parked

from mifal import design_build as db
from mifal import design_jobtrace as jt
from mifal.config import Project
from mifal.runtime.design_state import job_dir
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import AddPinRequest, ApplyRequest, StartStudioJobRequest, StudioJob

SECRET_PROMPT = "SECRET-PROMPT-TEXT"
SECRET_OUTPUT = "SECRET-TOOL-OUTPUT"


def record_phases(studio) -> list[str]:
    seen: list[str] = []
    original = studio.set_phase

    def spy(number, seq, job_id, phase):
        seen.append(phase)
        original(number, seq, job_id, phase)

    studio.set_phase = spy  # type: ignore[method-assign]
    return seen


def assert_phases(seen: list[str]) -> None:
    """Working first, done last; the self-check's screenshots and second pass in between (they need a browser)."""
    order = ["working", "screenshots", "selfcheck", "done"]
    assert seen[0] == "working" and seen[-1] == "done" and seen == sorted(seen, key=order.index)


def test_a_build_goes_starting_working_done(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        seen = record_phases(studio)
        b = db.DesignBuilder(studio)
        job = b.build(n, "a")
        assert job.phase == "starting" and job.phase_at
        await db.drain()
        assert_phases(seen)
        assert h.record(n).studio_jobs[0].phase == "done"
        await h.rt.stop()

    run(main())


def test_an_apply_says_how_many_changes_it_carries(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Wider"))
        seen = record_phases(studio)
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        assert job.applying == 1 and b.state(n, "a").building.applying == 1
        await db.drain()
        assert_phases(seen)
        assert h.record(n).studio_jobs[-1].applying == 1
        await h.rt.stop()

    run(main())


def test_a_failed_build_ends_in_the_failed_phase(tmp_path):
    from test_design_build import BRIEF

    async def main():
        h, studio, n = await parked(tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:bad-demo]\n")
        b = db.DesignBuilder(studio)
        b.build(n, "a")
        await db.drain()
        assert h.record(n).studio_jobs[0].phase == "failed" and b.state(n, "a").failed.phase == "failed"
        await h.rt.stop()

    run(main())


def test_the_self_check_pass_is_its_own_phase_and_keeps_the_job_open(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        job, jdir = studio.begin_job(n, kind="build", prompt="p", system_prompt="", model=None, max_budget_usd=1.0, option="a", version="v1")
        db._ACTIVE.add((str(n), 1, job.id))
        try:
            done, _ = await studio.execute_job(
                n, 1, job, jdir, role="coder", agent_file=None, cwd=tmp_path, tools=[], system_prompt="", prompt="p",
                max_turns=2, timeout_s=30, effort=None,
            )
            assert done.status == "succeeded" and h.record(n).studio_jobs[0].phase == "working"
            assert b._running(h.record(n), "a") is not None  # the agent is done, the job is not
            await studio.execute_job(
                n, 1, job, jdir, role="coder", agent_file=None, cwd=tmp_path, tools=[], system_prompt="", prompt="p",
                max_turns=2, timeout_s=30, effort=None, again=True,
            )
            assert h.record(n).studio_jobs[0].phase == "selfcheck"
            studio.set_phase(n, 1, job.id, "done")
            assert b._running(h.record(n), "a") is None
        finally:
            db._ACTIVE.discard((str(n), 1, job.id))
        await h.rt.stop()

    run(main())


def test_a_restart_in_the_self_check_fails_the_job(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        job, jdir = studio.begin_job(n, kind="build", prompt="p", system_prompt="", model=None, max_budget_usd=1.0, option="a", version="v1")
        await studio.execute_job(
            n, 1, job, jdir, role="coder", agent_file=None, cwd=tmp_path, tools=[], system_prompt="", prompt="p",
            max_turns=2, timeout_s=30, effort=None,
        )
        studio.set_phase(n, 1, job.id, "selfcheck")  # the process died here: the job is in no _ACTIVE
        state = b.state(n, "a")
        assert state.building is None and state.failed is not None and state.failed.phase == "failed"
        await h.rt.stop()

    run(main())


def test_a_plain_job_ends_done(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        done = await studio.start_job(n, StartStudioJobRequest(kind="research", prompt="look"))
        assert done.phase == "done"
        await h.rt.stop()

    run(main())


# -- the trace endpoint ---------------------------------------------------------------------------------------

def line(seq: int, kind: str, ts: str = "2026-01-01T00:00:00+00:00", **kw) -> str:
    return json.dumps({"seq": seq, "ts": ts, "kind": kind, **kw})


def write_trace(path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main_trace(n_edits: int) -> list[str]:
    out = [line(0, "prompt", text=SECRET_PROMPT, data={"system_prompt": SECRET_PROMPT})]
    for i in range(n_edits):
        out.append(line(len(out), "text", text=f"thinking {SECRET_PROMPT}"))
        out.append(line(len(out), "tool_use", tool="Edit", tool_use_id=f"t{i}", input={"file_path": "/work/stage/app.js", "new_string": SECRET_PROMPT}))
        out.append(line(len(out), "tool_result", tool="Edit", tool_use_id=f"t{i}", text=SECRET_OUTPUT))
    out.append(line(len(out), "tool_use", tool="Read", input={"file_path": "/work/stage/styles.css"}))
    out.append(line(len(out), "tool_use", tool="Bash", input={"command": f"echo {SECRET_PROMPT}"}))
    return out


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project: Project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def with_job(api, project: Project, **kw) -> StudioJob:
    _parked(project, ctx_of(api).engine)
    paths = RuntimePaths(project)
    index = RunIndex(project, ctx_of(api).engine)
    record = index.load("5", 1)
    job = StudioJob(id="j1", kind="build", started_at="2026-01-01T00:00:00+00:00", option="a", version="v1", **kw)
    record.studio_jobs.append(job)
    save_record(paths, record)
    index.upsert(record)
    return job


def test_the_trace_endpoint_summarises_tools_and_files_only(api, project):
    with_job(api, project, status="running", phase="working")
    jdir = job_dir(RuntimePaths(project).design_dir("5", 1), "j1")
    write_trace(jdir / "trace.jsonl", main_trace(3))
    r = api.get(f"{R}/issues/5/design/jobs/j1/trace")
    assert r.status_code == 200, r.text
    page = r.json()
    assert [s["label"] for s in page["steps"]] == ["Editing app.js"] * 3 + ["Reading styles.css", "Running a check"]
    assert page["counts"] == {"edits": 3, "reads": 1, "commands": 1, "other": 0}
    assert page["latest"]["label"] == "Running a check" and page["done"] is False
    assert SECRET_PROMPT not in r.text and SECRET_OUTPUT not in r.text and "/work/stage" not in r.text


def test_the_trace_endpoint_pages_and_appends_the_self_check(api, project):
    with_job(api, project, status="succeeded", phase="done")
    jdir = job_dir(RuntimePaths(project).design_dir("5", 1), "j1")
    write_trace(jdir / "trace.jsonl", main_trace(2))  # 2 edits + a read + a command = 4 steps
    write_trace(jdir / "selfcheck" / "trace.jsonl", [line(0, "tool_use", tool="Edit", input={"file_path": "index.html"})])
    first = api.get(f"{R}/issues/5/design/jobs/j1/trace?offset=0&limit=3").json()
    assert len(first["steps"]) == 3 and first["next_offset"] == 3 and first["done"] is False
    rest = api.get(f"{R}/issues/5/design/jobs/j1/trace?offset=3&limit=3").json()
    assert [s["selfcheck"] for s in rest["steps"]] == [False, True]
    assert rest["next_offset"] == 5 and rest["done"] is True
    assert rest["counts"]["edits"] == 3 and rest["latest"]["selfcheck"] is True


def test_the_trace_endpoint_can_give_the_last_steps(api, project):
    with_job(api, project, status="running", phase="working")
    write_trace(job_dir(RuntimePaths(project).design_dir("5", 1), "j1") / "trace.jsonl", main_trace(3))
    page = api.get(f"{R}/issues/5/design/jobs/j1/trace?tail=2").json()
    assert [s["label"] for s in page["steps"]] == ["Reading styles.css", "Running a check"]
    assert page["next_offset"] == 5 and page["counts"]["edits"] == 3  # the totals cover the whole trace


def test_the_trace_endpoint_knows_its_jobs(api, project):
    with_job(api, project)
    assert api.get(f"{R}/issues/5/design/jobs/j9/trace").status_code == 404
    assert api.get(f"{R}/issues/5/design/jobs/..%2Fx/trace").status_code in (404, 422)
    empty = api.get(f"{R}/issues/5/design/jobs/j1/trace").json()  # no trace yet
    assert empty["steps"] == [] and empty["latest"] is None


def test_last_activity_follows_the_trace_file(api, project):
    with_job(api, project, status="running", phase="working")
    jdir = job_dir(RuntimePaths(project).design_dir("5", 1), "j1")

    def job():
        return api.get(f"{R}/issues/5/design").json()["jobs"][0]

    assert job()["last_activity_at"] is None  # nothing yet
    trace = jdir / "trace.jsonl"
    write_trace(trace, main_trace(1))
    os.utime(trace, (1_000_000, 1_000_000))
    first = job()["last_activity_at"]
    os.utime(trace, (2_000_000, 2_000_000))
    second = job()["last_activity_at"]
    assert first.startswith("1970-01-12") and second.startswith("1970-01-24")
    sc = jdir / "selfcheck" / "trace.jsonl"  # the self-check's trace counts too
    write_trace(sc, main_trace(0))
    os.utime(sc, (5_000_000, 5_000_000))
    assert job()["last_activity_at"].startswith("1970-02-27")


def test_a_usual_duration_needs_history():
    def done(i: int, ms: int, kind: str = "build") -> StudioJob:
        return StudioJob(id=f"j{i}", kind=kind, status="succeeded", started_at="t", duration_ms=ms, phase="done")

    assert jt.typical_s([done(1, 300_000)], "build") is None
    assert jt.typical_s([done(1, 300_000), done(2, 480_000, "apply")], "build") is None
    assert jt.typical_s([done(1, 300_000), done(2, 480_000), done(3, 360_000)], "build") == [330, 420]
