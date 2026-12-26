"""`mifal issue …` against the real FastAPI app (stub runtime, real run files) served by uvicorn on a free port."""

from __future__ import annotations

import gc
import json
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from api_helpers import StubRuntime, step, stub_factory, write_run
from cli_helpers import add_repo, make_git_repo, runner
from conftest import wf_body  # noqa: F401

from mifal import issue_client as ic
from mifal.app import create_app
from mifal.cli import app
from mifal.config import load_project
from mifal.db import make_engine
from mifal.home import dispose_home_engines
from mifal.runtime.engine import MoveRefused, NotWaiting
from mifal.schemas import StepReview


@pytest.fixture
def served(tmp_path: Path, monkeypatch, web_dist):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.delenv("MIFAL_BIND_HOST", raising=False)
    root = make_git_repo(tmp_path / "proj")
    add_repo(root, "proj")
    monkeypatch.chdir(root)
    holder: list[StubRuntime] = []
    server_app = create_app(web_dist=web_dist, runtime_factory=stub_factory(holder), start_runtime=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert port not in (4995, 8765, 5173)
    server = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 20
        while not (server.started and holder) and time.time() < deadline:
            time.sleep(0.05)
        assert server.started and holder
        project = load_project(root)
        yield f"http://127.0.0.1:{port}", project, holder[0]
    finally:
        server.should_exit = True
        # the app may wait 10 s for worker threads (shutdown.LIMIT_S); uvicorn waits for open connections with no limit
        thread.join(30)
        dispose_home_engines()
        assert not thread.is_alive(), "the server did not stop: a client connection (an event stream) is probably still open"


def test_status_answer_and_not_waiting_against_real_app(served):
    url, project, rt = served
    review = StepReview(kind="questions", questions=["Which db?", "Keep API?"], instructions="Answer please")
    write_run(
        project, make_engine(project.db_path), "12", 1, status="waiting", workflow_id="default",
        steps=[step(1, "n_plan", "Planner"), step(2, "n_ask", "Ask", ntype="review", status="waiting", review=review)],
    )
    # the run record needs `waiting_step`; the status falls back to the waiting step with a review
    res = runner.invoke(app, ["issue", "status", "12", "--url", url])
    assert res.exit_code == 0, res.output
    assert "run #12/1: waiting" in res.output and "  review: questions" in res.output
    assert "  1. Which db?" in res.output and "  2. Keep API?" in res.output

    seen = []

    async def answer(number, body):
        seen.append((number, body.answers, body.note))
        return rt._summary(str(number))

    rt.answer_review = answer
    res = runner.invoke(app, ["issue", "answer", "12", "--answer", "pg", "--answer", "", "--note", "n", "--url", url])
    assert res.exit_code == 0, res.output
    assert seen == [(12, ["pg", ""], "n")]

    async def not_waiting(number, body):
        raise NotWaiting(number)

    rt.answer_review = not_waiting
    res = runner.invoke(app, ["issue", "answer", "12", "--answer", "x", "--url", url])
    assert res.exit_code == 5, res.output

    res = runner.invoke(app, ["issue", "cancel", "12", "--yes", "--url", url])
    assert res.exit_code == 0 and ("cancel", 12) in rt.calls
    res = runner.invoke(app, ["issue", "retry", "12", "--mode", "scratch", "--url", url])
    assert res.exit_code == 0 and ("retry", (12, "scratch")) in rt.calls

    refusal = "error: resuming replays the used-up review rounds and fails the same way. next: send it back for one more round (mifal issue send-back 12), or retry from scratch"
    rt.errors["retry"] = MoveRefused("retries_exhausted", refusal)
    res = runner.invoke(app, ["issue", "retry", "12", "--url", url])
    assert res.exit_code == 5 and res.output.strip() == refusal, res.output
    del rt.errors["retry"]

    res = runner.invoke(app, ["issue", "send-back", "12", "--note", "fix the join", "--dry-run", "--url", url])
    assert res.exit_code == 0 and "send-back" in res.output and not any(c[0] == "send_back" for c in rt.calls)
    res = runner.invoke(app, ["issue", "send-back", "12", "--note", "  ", "--url", url])
    assert res.exit_code == 2 and "next:" in res.output
    res = runner.invoke(app, ["issue", "send-back", "12", "--note", "fix the join", "--model", "opus", "--url", url])
    assert res.exit_code == 0 and "Sent back." in res.output
    assert ("send_back", (12, "fix the join", "opus", None)) in rt.calls
    res = runner.invoke(app, ["issue", "send-back", "12", "--note", "x", "--json", "--url", url])
    assert res.exit_code == 0 and json.loads(res.output)["ok"] is True


def test_watch_ends_on_final_run_against_real_app(served):
    url, project, _ = served
    write_run(project, make_engine(project.db_path), "12", 1, status="succeeded", workflow_id="default", steps=[step(1, "n_plan", "Planner")])
    res = runner.invoke(app, ["issue", "watch", "12", "--url", url])
    assert res.exit_code == 0 and res.output.splitlines() == ["run #12/1 succeeded"]
    assert ic.Client(url, "proj").latest_run(12)["record"]["status"] == "succeeded"


def test_watch_closes_the_event_stream_it_opened_against_real_app(served, monkeypatch):
    url, project, _ = served
    write_run(project, make_engine(project.db_path), "12", 1, status="succeeded", workflow_id="default", steps=[step(1, "n_plan", "Planner")])
    kept: list = []
    real = ic.Client.events

    def keep(self):
        stream = real(self)
        kept.append(stream)  # a reference like the one a pinned frame holds: only close() can end the connection
        return stream

    monkeypatch.setattr(ic.Client, "events", keep)
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        res = runner.invoke(app, ["issue", "watch", "12", "--url", url])
        assert res.exit_code == 0, res.output
        assert len(kept) == 1
        # the connection is shut: reading the response again fails or returns nothing
        assert kept[0]._resp.fp is None or kept[0]._resp.closed
    finally:
        if was_enabled:
            gc.enable()
