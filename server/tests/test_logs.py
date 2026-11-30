"""Structured per-repo server logs: formatter, routing, rotation, reader and the API."""

from __future__ import annotations

import json
import logging

import pytest
from api_helpers import R, app_client, stub_factory

from mifal import logs


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "loghome"
    yield h
    logs.teardown()


def _lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_formatter_schema_and_exc():
    fmt = logs.JsonFormatter()
    rec = logging.LogRecord("mifal.x", logging.INFO, __file__, 1, "hi %s", ("there",), None)
    rec.repo = "tvil"
    e = json.loads(fmt.format(rec))
    assert set(e) == {"id", "ts", "level", "logger", "message", "repo"}
    assert len(e["id"]) == 12
    assert (e["level"], e["logger"], e["message"], e["repo"]) == ("INFO", "mifal.x", "hi there", "tvil")
    assert e["ts"].endswith("+00:00")
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        rec = logging.LogRecord("mifal.x", logging.ERROR, __file__, 1, "bad", (), sys.exc_info())
    e = json.loads(fmt.format(rec))
    assert e["repo"] is None and "ValueError: boom" in e["exc"]


def test_routing_by_repo(home):
    logs.setup(home)
    log = logging.getLogger("mifal.test_routing")
    log.info("no repo")
    with logs.repo_context("tvil"):
        log.info("for tvil")
    assert [e["message"] for e in _lines(home / "logs" / "server.log")] == ["no repo"]
    entry = _lines(home / "logs" / "tvil.log")[0]
    assert entry["message"] == "for tvil" and entry["repo"] == "tvil"


def test_access_lines_route_by_url(home, request):
    logs.setup(home)
    access = logging.getLogger("uvicorn.access")
    old_level = access.level
    # uvicorn sets INFO when it serves. setLevel (not a plain attribute set) also clears the logger's isEnabledFor
    # cache, which earlier tests that start uvicorn can leave holding "INFO disabled"
    access.setLevel(logging.INFO)
    request.addfinalizer(lambda: access.setLevel(old_level))
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/repos/tvil/logs?level=INFO", "1.1", 404)
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/repos", "1.1", 500)
    access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/repos/..%2Fevil/x", "1.1", 404)
    tvil = _lines(home / "logs" / "tvil.log")
    assert len(tvil) == 1 and "/api/repos/tvil/logs" in tvil[0]["message"] and tvil[0]["repo"] == "tvil"
    server = _lines(home / "logs" / "server.log")
    assert len(server) == 2 and all(e["repo"] is None for e in server)  # list endpoint + invalid id
    assert sorted(f.name for f in (home / "logs").iterdir()) == ["server.log", "tvil.log"]


def test_explicit_repo_extra_wins(home):
    logs.setup(home)
    with logs.repo_context("tvil"):
        logging.getLogger("mifal.hub").info("repo %s: x", "web", extra={"repo": "web"})
    assert _lines(home / "logs" / "web.log")[0]["message"] == "repo web: x"
    assert not (home / "logs" / "tvil.log").exists()


def test_run_events_reach_the_repo_log(home, project):
    from mifal.runtime.paths import RuntimePaths
    from mifal.runtime.runindex import append_event

    logs.setup(home)
    paths = RuntimePaths(project)
    with logs.repo_context("tvil"):
        append_event(paths, "7", 2, "step.finished", "Coder finished")
        append_event(paths, "7", 2, "limit.hit", "Agent hit its turn limit")
    entries = _lines(home / "logs" / "tvil.log")
    assert [(e["logger"], e["level"], e["message"]) for e in entries] == [
        ("mifal.run", "INFO", "#7 run 2: step.finished: Coder finished"),
        ("mifal.run", "WARNING", "#7 run 2: limit.hit: Agent hit its turn limit"),
    ]
    assert len(paths.events("7", 2).read_text().splitlines()) == 2  # events.jsonl unchanged


def test_setup_is_idempotent(home):
    logs.setup(home)
    logs.setup(home)
    logging.getLogger("mifal.once").info("x")
    assert len(_lines(home / "logs" / "server.log")) == 1


def test_hostile_repo_id_stays_in_logs_dir(home):
    logs.setup(home)
    with logs.repo_context("../../evil"):
        logging.getLogger("mifal.h").info("nope")
    assert not (home.parent / "evil.log").exists() and not (home / "evil.log").exists()
    e = _lines(home / "logs" / "server.log")[0]
    assert e["repo"] is None


def test_rotation(home):
    logs.setup(home, max_bytes=300, backups=2)
    with logs.repo_context("mifal"):
        for i in range(30):
            logging.getLogger("mifal.r").info("line %d %s", i, "x" * 40)
    assert (home / "logs" / "mifal.log.1").exists()
    assert not (home / "logs" / "mifal.log.3").exists()


def test_reader_filters_limit_and_corrupt(home):
    logs.setup(home)
    log = logging.getLogger("mifal.rd")
    with logs.repo_context("r1"):
        log.info("alpha")
        log.warning("beta needle")
        log.error("gamma")
    path = home / "logs" / "r1.log"
    with path.open("a") as f:
        f.write("not json\n")
    entries, trunc = logs.read_logs(home, "r1")
    assert [e["message"] for e in entries] == ["gamma", "beta needle", "alpha"] and not trunc
    assert [e["message"] for e in logs.read_logs(home, "r1", level="warning")[0]] == ["gamma", "beta needle"]
    assert [e["message"] for e in logs.read_logs(home, "r1", q="NEEDLE")[0]] == ["beta needle"]
    entries, trunc = logs.read_logs(home, "r1", limit=2)
    assert len(entries) == 2 and trunc
    assert logs.read_logs(home, "../x") == ([], False)
    assert logs.read_logs(home, "missing") == ([], False)


def test_reader_spans_rotated_files(home):
    logs.setup(home, max_bytes=300, backups=3)
    with logs.repo_context("r2"):
        for i in range(20):
            logging.getLogger("mifal.rs").info("n%02d %s", i, "y" * 40)
    entries, _ = logs.read_logs(home, "r2", limit=1000)
    assert [e["message"][:3] for e in entries][:2] == ["n19", "n18"]
    assert len(entries) > len(_lines(home / "logs" / "r2.log"))


def test_api(project, web_dist):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        logging.getLogger("mifal.api_test").info("global line")
        with logs.repo_context("test"):
            logging.getLogger("mifal.api_test").warning("repo line")
        body = c.get(f"{R}/logs").json()
        assert body["truncated"] is False
        assert body["entries"][0]["message"] == "repo line" and body["entries"][0]["repo"] == "test"
        assert [e["message"] for e in c.get(f"{R}/logs?level=ERROR").json()["entries"]] == []
        assert [e["message"] for e in c.get(f"{R}/logs?q=repo").json()["entries"]] == ["repo line"]
        assert c.get(f"{R}/logs?level=bogus").status_code == 422
        assert c.get("/api/repos/nope/logs").status_code == 404
        assert any(e["message"] == "global line" for e in c.get("/api/logs").json()["entries"])


def test_api_entry_lookup_by_id(project, web_dist):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        with logs.repo_context("test"):
            logging.getLogger("mifal.api_test").warning("findable line")
        line = c.get(f"{R}/logs?q=findable").json()["entries"][0]
        assert len(line["id"]) == 12
        assert [e["id"] for e in c.get(f"{R}/logs?id={line['id']}").json()["entries"]] == [line["id"]]
        found = c.get(f"{R}/entries/log:{line['id']}")
        assert found.status_code == 200 and found.json()["entry"]["message"] == "findable line"
        assert c.get(f"{R}/entries/tr:000000000000").status_code == 404
        assert c.get(f"{R}/entries/junk").status_code == 400
        assert c.get(f"{R}/logs?id=nothex").status_code == 422


def _access(home, request, method, path, status, duration_s=None):
    logs.setup(home)
    access = logging.getLogger("uvicorn.access")
    old_level = access.level
    access.setLevel(logging.INFO)
    request.addfinalizer(lambda: access.setLevel(old_level))
    token = logs.request_duration_s.set(duration_s)
    try:
        access.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", method, path, "1.1", status)
    finally:
        logs.request_duration_s.reset(token)
    f = home / "logs" / "server.log"
    return _lines(f) if f.exists() else []


@pytest.mark.parametrize("method,path,status,duration,kept", [
    ("GET", "/api/repos", 200, 0.05, False),
    ("GET", "/api/repos", 304, None, False),
    ("GET", "/api/repos", 302, 0.2, False),
    ("GET", "/api/repos", 200, 1.5, True),  # slow
    ("GET", "/api/events", 200, 3600.0, False),  # the SSE stream is long-lived by design
    ("GET", "/api/repos", 404, 0.01, True),
    ("GET", "/api/repos", 500, 0.01, True),
    ("POST", "/api/issues", 200, 0.01, True),
    ("PUT", "/api/x", 200, 0.01, True),
    ("PATCH", "/api/x", 200, 0.01, True),
    ("DELETE", "/api/x", 204, 0.01, True),
])
def test_access_filter_rules(home, request, method, path, status, duration, kept):
    lines = _access(home, request, method, path, status, duration)
    assert bool(lines) is kept


def test_kept_access_lines_carry_their_duration(home, request):
    (entry,) = _access(home, request, "POST", "/api/x", 200, 0.0123)
    assert entry["message"].endswith("(12 ms)")
