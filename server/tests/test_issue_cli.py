"""`mifal issue …`: formatting, watch, answer/close/cancel/retry, repo detection (a scripted local HTTP server)."""

from __future__ import annotations

import copy
import io
import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cli_helpers import add_repo, make_git_repo, runner

from mifal import issue_client as ic
from mifal.cli import app
from mifal.home import dispose_home_engines

DROP = object()


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    h = tmp_path / "home"
    monkeypatch.setenv("MIFAL_HOME", str(h))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    yield h
    dispose_home_engines()


def review(kind="questions", questions=("Which db?", "Keep API?"), **kw) -> dict:
    return {"kind": kind, "questions": list(questions), **kw}


def step(id, name, status, **kw) -> dict:
    return {"id": id, "node_name": name, "status": status, **kw}


def run(status="running", seq=1, steps=None, **kw) -> dict:
    rec = {"ticket": "12", "seq": seq, "status": status, "steps": steps or [], "issue": {"number": 12, "title": "Add x", "url": "u"}}
    rec.update(kw)
    return {"record": rec}


# -- formatting -------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["queued", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted"])
def test_format_status_every_run_status(status):
    lines = ic.format_status(run(status, steps=[step("01-plan", "Planner", "succeeded", summary="planned")]))
    assert lines[0] == f"run #12/1: {status} - Add x"
    assert "  01-plan (Planner): succeeded - planned" in lines


@pytest.mark.parametrize("kind", ["questions", "verify", "approval", "environment"])
def test_format_status_every_review_kind(kind):
    rv = review(kind, instructions="Please look", source_step="02-code", env_needed=["TOKEN"], diagnosis_md="no token")
    lines = ic.format_status(run("waiting", waiting_step="03-ask", steps=[step("03-ask", "Ask", "waiting", review=rv)]))
    assert "waiting at 03-ask (Ask)" in lines
    assert f"  review: {kind}" in lines
    assert "  instructions: Please look" in lines
    assert "  1. Which db?" in lines and "  2. Keep API?" in lines
    assert ("  env needed: TOKEN" in lines) == (kind == "environment")


QUESTION = {
    "id": "q1", "where_we_are": "The Lab gets a new test.", "what": "A side can run out of turns. Today that is an error.",
    "why_matters": "Without those tickets a bad limit looks good.", "question": "What should count when a side runs out of turns?",
    "options": [
        {"id": "count", "label": "Count it as a result", "you_get": "an honest test.", "catch": "one unlucky run counts."},
        {"id": "leave", "label": "Leave the ticket out", "you_get": "only finished plans.", "catch": "a low limit looks better."},
    ],
    "recommended": "count", "recommended_why": "it is what the test should find.", "reversible": True, "change_note": "only new tests.",
}


def test_format_status_prints_a_full_question_in_order_and_an_old_one_as_a_line():
    old = {"id": "q2", "question": "Keep API?", "options": [{"id": "y", "label": "Yes", "description": "As is."}], "recommended": "y"}
    rv = review(questions=[QUESTION["question"], "Keep API?"], question_items=[QUESTION, old])
    lines = ic.format_status(run("waiting", waiting_step="03-ask", steps=[step("03-ask", "Ask", "waiting", review=rv)]))
    at = [lines.index(x) for x in (
        "  1. Where we are: The Lab gets a new test.",
        "     What: A side can run out of turns. Today that is an error.",
        "     Why it matters: Without those tickets a bad limit looks good.",
        "     What should count when a side runs out of turns?",
        "     - Count it as a result",
        "       You get: an honest test.",
        "       The catch: one unlucky run counts.",
        "     Easy to change later: only new tests.",
        "     mifal would pick: Count it as a result, because it is what the test should find.",
    )]
    assert at == sorted(at)
    assert lines[-1] == "  2. Keep API?"  # an old question is one line, as before


def test_a_question_without_the_new_fields_prints_as_before():
    rv = review(question_items=[{"id": "q1", "question": "Which db?", "options": []}, {"id": "q2", "question": "Keep API?", "options": []}])
    lines = ic.format_status(run("waiting", waiting_step="03-ask", steps=[step("03-ask", "Ask", "waiting", review=rv)]))
    assert lines[-2:] == ["  1. Which db?", "  2. Keep API?"]


def test_format_status_failed_with_pr_and_error():
    lines = ic.format_status(run(
        "failed", pr={"number": 5, "url": "https://x/pr/5"}, error={"reason": "step_error", "message": "boom"},
        steps=[step("02-code", "Coder", "failed", error={"reason": "step_error", "message": "boom"})],
    ))
    assert "PR: https://x/pr/5" in lines and "error: step_error: boom" in lines
    assert "  02-code (Coder): failed - step_error: boom" in lines


def test_diff_lines():
    a = run("running", steps=[step("01-p", "Planner", "running")])
    b = run("running", steps=[step("01-p", "Planner", "succeeded"), step("02-c", "Coder", "running")])
    assert ic.diff_lines(a, b) == ["step 01-p (Planner) passed", "step 02-c (Coder) started"]
    assert ic.diff_lines(b, b) == []
    c = run("failed", steps=[step("01-p", "Planner", "succeeded"), step("02-c", "Coder", "failed")], error={"reason": "step_error", "message": "x"})
    assert ic.diff_lines(b, c) == ["step 02-c (Coder) failed", "run #12/1 failed: step_error: x"]
    d = run("succeeded", steps=b["record"]["steps"], pr={"number": 1, "url": "https://x/1"})
    assert ic.diff_lines(b, d) == ["PR opened: https://x/1", "run #12/1 succeeded", "PR: https://x/1"]


def test_parse_sse_skips_comments_and_bad_frames():
    raw = [b": connected\n", b"\n", b'data: {"type":"run"}\n', b"\n", b"data: nope\n", b"\n", b'data: {"type":"step"}\n', b"\n"]
    assert [e["type"] for e in ic.parse_sse(iter(raw))] == ["run", "step"]


# -- scripted server --------------------------------------------------------------------------------


class FakeServer:
    """GET runs/events + POST review calls. Event items are `(mutation, event)`; the mutation runs as it is sent."""

    def __init__(self) -> None:
        self.runs: dict[int, dict] = {}
        self.events: queue.Queue = queue.Queue()
        self.posts: list[tuple[str, dict]] = []
        self.post_response: tuple[int, dict] = (200, {"ticket": "12", "seq": 1, "status": "running"})
        self.stream_connects = 0
        self.state_read = threading.Event()  # set when a client reads the run list; a stream sends nothing before
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/api/events":
                    fake.stream_connects += 1
                    fake.state_read.clear()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(b": connected\n\n")
                    self.wfile.flush()
                    fake.state_read.wait(5)
                    while True:
                        item = fake.events.get()
                        if item is DROP:
                            return
                        mutate, event = item
                        if mutate:
                            mutate()
                        lockstep = event.get("type") in ("run", "step") and event.get("repo") == "r"
                        if lockstep:
                            fake.state_read.clear()
                        self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                        self.wfile.flush()
                        if lockstep:  # send the next event only after the client re-read the run (no coalescing)
                            fake.state_read.wait(5)
                elif "/runs?ticket=12" in self.path:
                    self._json(200, [{"ticket": "12", "seq": s} for s in fake.runs])
                elif "/runs/12/" in self.path:
                    seq = int(self.path.split("/runs/12/")[1].split("/")[0].split("?")[0])
                    if "/trace" in self.path:
                        self._json(200, {"entries": [{"kind": "tool_use", "tool": "Bash", "input": {"command": "ls"}}], "next_offset": 3, "done": False})
                    else:
                        self._json(200, copy.deepcopy(fake.runs[seq]))
                        fake.state_read.set()
                else:
                    self._json(404, {"detail": "nope"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                fake.posts.append((self.path, body))
                code, payload = fake.post_response
                self._json(code, payload)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def put(self, mutate=None, **event):
        self.events.put((mutate, {"type": "run", "repo": "r", "ticket": "12", "seq": 1, **event}))

    def close(self):
        self.events.put(DROP)
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    s = FakeServer()
    yield s
    s.close()


def do_watch(server, **kw) -> tuple[int, list[str]]:
    out = io.StringIO()
    code = ic.watch(ic.Client(server.url, "r"), 12, out, sleep=lambda s: None, **kw)
    return code, out.getvalue().splitlines()


def set_run(server, seq, rec):
    server.runs[seq] = rec


def test_watch_full_run_in_order_without_noise(server):
    server.runs[1] = run("running", steps=[step("01-plan", "Planner", "running")])
    put = lambda r: (lambda: server.runs.__setitem__(1, r))  # noqa: E731
    waiting = run("waiting", waiting_step="02-ask", steps=[step("01-plan", "Planner", "succeeded"), step("02-ask", "Ask", "waiting", review=review())])
    answered = run("running", steps=[step("01-plan", "Planner", "succeeded"), step("02-ask", "Ask", "succeeded"), step("03-code", "Coder", "running")])
    done = run("succeeded", pr={"number": 7, "url": "https://x/pr/7"}, steps=[step("01-plan", "Planner", "succeeded"), step("02-ask", "Ask", "succeeded"), step("03-code", "Coder", "succeeded")])
    server.events.put((None, {"type": "board", "repo": "r", "workflow": "default"}))
    server.events.put((None, {"type": "trace", "repo": "r", "ticket": "12", "seq": 1, "step": "01-plan", "offset": 1}))
    server.events.put((None, {"type": "run", "repo": "other", "ticket": "12", "seq": 1}))
    server.put(put(waiting))
    server.put(put(answered))
    server.put(put(done))
    code, lines = do_watch(server)
    assert code == 0
    assert lines == [
        "state: run #12/1 running · at 01-plan (Planner) · 0/1 steps done",
        "step 01-plan (Planner) passed",
        "run #12/1 waiting at 02-ask (Ask) (review: questions)",
        "  1. Which db?",
        "  2. Keep API?",
        "step 02-ask (Ask) passed",
        "step 03-code (Coder) started",
        "step 03-code (Coder) passed",
        "PR opened: https://x/pr/7",
        "run #12/1 succeeded",
        "PR: https://x/pr/7",
    ]


class TrackedStream(ic.EventStream):
    """An event stream that says whether it was closed."""

    def __init__(self, resp) -> None:
        super().__init__(resp)
        self.closed = False

    def close(self) -> None:
        self.closed = True
        super().close()


def test_watch_closes_its_streams_on_a_final_run_and_before_a_reconnect():
    streams: list[TrackedStream] = []
    finished = {"record": {"ticket": "12", "seq": 1, "status": "succeeded", "steps": [], "issue": {"number": 12, "title": "t", "url": "u"}}}

    class Stub:
        repo = "r"

        def events(self):
            stream = TrackedStream(io.BytesIO())  # ends at once: the watcher must reconnect
            streams.append(stream)
            return stream

        def latest_run(self, number):
            if len(streams) < 2:
                return {"record": {**finished["record"], "status": "running"}}
            return finished

    closed_when_waiting: list[bool] = []
    out = io.StringIO()
    code = ic.watch(Stub(), 12, out, sleep=lambda s: closed_when_waiting.append(streams[-1].closed))
    assert code == 0
    assert len(streams) == 2
    assert closed_when_waiting == [True]  # the old stream was closed before the wait
    assert all(s.closed for s in streams)  # held by this test, so only an explicit close can have done it


def test_watch_failed_exits_1(server):
    server.runs[1] = run("running", steps=[step("01-c", "Coder", "running")])
    failed = run("failed", error={"reason": "step_error", "message": "boom"}, steps=[step("01-c", "Coder", "failed", error={"reason": "step_error", "message": "boom"})])
    server.put(lambda: server.runs.__setitem__(1, failed))
    code, lines = do_watch(server)
    assert code == 1 and lines[-1] == "run #12/1 failed: step_error: boom"


def test_watch_cancelled_exits_1(server):
    server.runs[1] = run("cancelled")
    code, lines = do_watch(server)
    assert code == 1 and lines == ["run #12/1 cancelled"]


def test_watch_already_waiting_prints_questions_at_once(server):
    server.runs[1] = run("waiting", waiting_step="02-ask", steps=[step("02-ask", "Ask", "waiting", review=review("verify", ["ok?"], instructions="Check it"))])
    server.put(lambda: server.runs.__setitem__(1, run("succeeded")))
    code, lines = do_watch(server)
    assert lines[:5] == [
        "state: run #12/1 waiting · 0/1 steps done",
        "run #12/1 waiting at 02-ask (Ask) (review: verify)",
        "  instructions: Check it",
        "  1. ok?",
        "run #12/1 succeeded",
    ]
    assert code == 0


def test_watch_follows_retry_to_new_seq(server):
    server.runs[1] = run("running", steps=[step("01-c", "Coder", "running")])
    server.put(lambda: server.runs.__setitem__(1, run("interrupted", steps=[step("01-c", "Coder", "interrupted")])))

    def retry():
        server.runs[2] = run("running", seq=2, steps=[step("01-c", "Coder", "running")])

    server.put(retry, seq=2)
    server.put(lambda: server.runs.__setitem__(2, run("succeeded", seq=2, steps=[step("01-c", "Coder", "succeeded")])), seq=2)
    code, lines = do_watch(server)
    assert code == 0
    assert "step 01-c (Coder) interrupted" in lines
    assert "new run: run #12/2 (a retry)" in lines
    assert lines[-1] == "run #12/2 succeeded"


def test_watch_reconnects_after_stream_drop(server):
    server.runs[1] = run("running", steps=[step("01-c", "Coder", "running")])
    server.events.put(DROP)
    server.put(lambda: server.runs.__setitem__(1, run("succeeded", steps=[step("01-c", "Coder", "succeeded")])))
    code, lines = do_watch(server)
    assert code == 0 and server.stream_connects == 2
    unreachable = [i for i, x in enumerate(lines) if "unreachable" in x]
    assert len(unreachable) == 1 and "mifal serve" in lines[unreachable[0]]
    assert lines[unreachable[0] + 1].startswith("reconnected: run #12/1 running")


def test_watch_server_down_prints_once_and_backs_off():
    s = FakeServer()
    s.runs[1] = run("succeeded")
    port_url = s.url
    s.close()  # nothing listens now
    sleeps: list[float] = []
    out = io.StringIO()
    n = {"calls": 0}

    def sleep(seconds):
        sleeps.append(seconds)
        n["calls"] += 1
        if n["calls"] == 3:
            raise _Stop

    class _Stop(Exception):
        pass

    with pytest.raises(_Stop):
        ic.watch(ic.Client(port_url, "r"), 12, out, sleep=sleep)
    lines = out.getvalue().splitlines()
    assert len(lines) == 1 and "unreachable" in lines[0]
    assert sleeps == [1.0, 2.0, 5.0]


def test_watch_trace_is_throttled(server):
    server.runs[1] = run("running", steps=[step("01-c", "Coder", "running")])
    clock = iter([10.0, 10.5, 12.5])
    for off in (1, 2, 3):
        server.events.put((None, {"type": "trace", "repo": "r", "ticket": "12", "seq": 1, "step": "01-c", "offset": off}))
    server.put(lambda: server.runs.__setitem__(1, run("succeeded")))
    code, lines = do_watch(server, trace=True, clock=lambda: next(clock))
    assert [x for x in lines if x.startswith("tool:")] == ["tool: Bash ls", "tool: Bash ls"]
    assert code == 0


# -- commands -----------------------------------------------------------------------------------------


@pytest.fixture
def repo_root(tmp_path, monkeypatch):
    root = make_git_repo(tmp_path / "proj")
    add_repo(root, "proj")
    monkeypatch.chdir(root)
    return root


def invoke(server, *args):
    return runner.invoke(app, ["issue", *args, "--url", server.url])


def test_answer_sends_answers_in_order_with_note(server, repo_root):
    server.post_response = (200, {"ticket": "12", "seq": 1, "status": "running"})
    res = invoke(server, "answer", "12", "--answer", "postgres", "--answer", "", "--answer", "yes", "--note", "thanks")
    assert res.exit_code == 0, res.output
    assert server.posts == [("/api/repos/proj/issues/12/review/answer", {"answers": ["postgres", "", "yes"], "note": "thanks"})]
    assert "run #12/1: running" in res.output


def test_answer_not_waiting_exits_5(server, repo_root):
    server.post_response = (409, {"detail": "issue 12 is not waiting", "reason": "not_waiting"})
    res = invoke(server, "answer", "12", "--answer", "x")
    assert res.exit_code == 5 and "not waiting" in res.output


def test_close_cancel_retry_post(server, repo_root):
    assert invoke(server, "close", "12", "--note", "dup", "--yes").exit_code == 0
    assert invoke(server, "cancel", "12", "--yes").exit_code == 0
    assert invoke(server, "retry", "12", "--mode", "scratch").exit_code == 0
    assert invoke(server, "retry", "12").exit_code == 0
    assert invoke(server, "retry", "12", "--mode", "bogus").exit_code == 2
    assert [p for p in server.posts] == [
        ("/api/repos/proj/issues/12/review/close", {"note": "dup"}),
        ("/api/repos/proj/issues/12/cancel", {}),
        ("/api/repos/proj/issues/12/retry", {"mode": "scratch"}),
        ("/api/repos/proj/issues/12/retry", {"mode": "resume"}),
    ]


@pytest.mark.parametrize("cmd", [["answer", "12", "--answer", "x"], ["close", "12"], ["cancel", "12"], ["retry", "12"]])
def test_agents_are_refused_without_calling_the_server(server, repo_root, monkeypatch, cmd):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    res = invoke(server, *cmd)
    assert res.exit_code == 5
    assert server.posts == []


def test_status_works_for_agents_and_prints_json(server, repo_root, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    server.runs[1] = run("waiting", waiting_step="02-ask", steps=[step("02-ask", "Ask", "waiting", review=review())])
    res = invoke(server, "status", "12")
    assert res.exit_code == 0 and "  1. Which db?" in res.output
    res = invoke(server, "status", "12", "--json")
    assert json.loads(res.output)["record"]["status"] == "waiting"
    shaped = review(question_items=[QUESTION])
    server.runs[1] = run("waiting", waiting_step="02-ask", steps=[step("02-ask", "Ask", "waiting", review=shaped)])
    item = json.loads(invoke(server, "status", "12", "--json").output)["record"]["steps"][0]["review"]["question_items"][0]
    assert item["where_we_are"] and item["options"][0]["you_get"] and item["recommended_why"]  # --json carries every part


def test_status_no_run(server, repo_root):
    res = invoke(server, "status", "12")
    assert res.exit_code == 4 and "no run" in res.output


def test_unreachable_suggests_mifal_ui(repo_root):
    res = runner.invoke(app, ["issue", "status", "12", "--url", "http://127.0.0.1:1"])
    assert res.exit_code == 3 and "mifal serve" in res.output


# -- repo detection -----------------------------------------------------------------------------------


def test_resolve_repo(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "src").mkdir(parents=True)
    b.mkdir()
    repos = [("a", str(a)), ("b", str(b))]
    assert ic.resolve_repo(repos, a / "src") == "a"
    assert ic.resolve_repo(repos, b) == "b"
    assert ic.resolve_repo(repos, a, explicit="b") == "b"
    with pytest.raises(ic.NoRepoMatched, match="no registered repo contains") as info:
        ic.resolve_repo(repos, tmp_path)
    assert info.value.next == f"mifal repo add {tmp_path.resolve()}"
    with pytest.raises(ic.RepoSelectionError, match="several repos"):
        ic.resolve_repo([*repos, ("a2", str(a))], a)


def test_cli_repo_detection_and_errors(server, tmp_path, monkeypatch):
    one, two = make_git_repo(tmp_path / "one"), make_git_repo(tmp_path / "two")
    add_repo(one, "one")
    add_repo(two, "two")
    monkeypatch.chdir(one)
    invoke(server, "cancel", "12", "--yes")
    invoke(server, "cancel", "12", "--yes", "--repo", "two")
    assert [p for p, _ in server.posts] == ["/api/repos/one/issues/12/cancel", "/api/repos/two/issues/12/cancel"]
    monkeypatch.chdir(tmp_path)
    res = invoke(server, "cancel", "12", "--yes")
    assert res.exit_code == 4 and "no registered repo" in res.output and "next: mifal repo add" in res.output


# -- plugin -------------------------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[2]


def test_plugin_manifest_and_marketplace():
    manifest = json.loads((ROOT / "plugins/mifal/.claude-plugin/plugin.json").read_text())
    assert manifest["name"] == "mifal" and manifest["version"] == "0.1.0" and manifest["description"]
    skill = (ROOT / "plugins/mifal/skills/run/SKILL.md").read_text()
    assert skill.startswith("---\n") and "name: run" in skill and "mifal issue watch" in skill
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    assert {p["name"]: p["source"] for p in market["plugins"]} == {"mifal-brain": "./plugins/mifal-brain", "mifal": "./plugins/mifal"}


def test_agents_only_load_mifal_brain():
    from mifal.runtime.agent_sdk import _brain_plugins

    plugins = _brain_plugins()
    assert [Path(p["path"]).name for p in plugins] == ["mifal-brain"]


def test_watch_404_exits_4_and_other_client_errors_exit_1():
    class Stub:
        repo = "r"

        def __init__(self, status):
            self.status = status

        def events(self):
            raise ic.ApiError(self.status, "no such issue")

    for status, expected in ((404, 4), (403, 1)):
        out = io.StringIO()
        assert ic.watch(Stub(status), 12, out) == expected
        assert "error: no such issue" in out.getvalue()


def test_every_issue_command_has_a_row_in_cli_runs_doc() -> None:
    import typer.main

    doc = (Path(__file__).resolve().parents[2] / "docs" / "cli-runs.md").read_text()
    rows = [line for line in doc.splitlines() if line.startswith("| `mifal issue ")]
    group = typer.main.get_command(app).commands["issue"]  # type: ignore[attr-defined]
    tracked = {"--yes", "--dry-run", "--note", "--mode", "--model", "--effort", "--reason", "--trace", "--step"}
    problems: list[str] = []
    for name, cmd in group.commands.items():
        row = next((r for r in rows if r.startswith(f"| `mifal issue {name} ")), None)
        if row is None:
            problems.append(f"docs/cli-runs.md has no table row for `mifal issue {name}`")
            continue
        flags = {o for p in cmd.params for o in getattr(p, "opts", []) if o in tracked}
        problems += [f"row of `mifal issue {name}` misses {f}" for f in sorted(flags) if f not in row]
    assert not problems, "\n".join(problems)
