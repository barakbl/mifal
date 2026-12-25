"""The PDF of one experiment (#1446): the route, its errors, the lock and the guard. Chromium is never started here (conftest swaps
`lab_pdf.MAKER` for a tiny PDF); test_lab_pdf_browser.py runs the real chain."""

from __future__ import annotations

import asyncio
import threading

import pytest
import yaml
from api_helpers import R, ctx_of
from lab_helpers import install

from mifal import design_shots, features, lab, lab_pdf
from mifal.api import sse
from mifal.home import Home, home_dir

L = f"{R}/lab/experiments"


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


def make(client) -> int:
    r = client.post(L, json=yaml.safe_load(lab.TEMPLATE))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def refused(monkeypatch, exc: lab_pdf.PdfError) -> list[int]:
    calls: list[int] = []

    async def maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        calls.append(experiment_id)
        raise exc

    monkeypatch.setattr(lab_pdf, "MAKER", maker)
    return calls


def test_the_answer_is_a_pdf_download_that_is_not_kept(client, on):
    n = make(client)
    r = client.get(f"{L}/{n}/pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == f'attachment; filename="experiment-{n}.pdf"'
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert r.content.startswith(b"%PDF")


def test_the_maker_gets_this_server_the_repo_and_the_number(client, on, monkeypatch):
    n = make(client)
    seen: list[tuple] = []

    async def maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        seen.append((base, repo, experiment_id, limit_s))
        return b"%PDF-1.4"

    monkeypatch.setattr(lab_pdf, "MAKER", maker)
    monkeypatch.delenv("MIFAL_BIND_HOST", raising=False)
    client.get(f"{L}/{n}/pdf", headers={"Host": "evil.example"})
    assert seen == [("http://testserver:80", "test", n, lab_pdf.PDF_LIMIT_S)]


def test_with_the_toggle_off_it_is_a_404_feature_off_and_no_browser_starts(client, monkeypatch):
    calls = refused(monkeypatch, lab_pdf.PdfError(500, "x", "x"))
    r = client.get(f"{L}/1/pdf")
    assert r.status_code == 404 and r.json()["reason"] == "feature_off"
    assert r.json()["detail"] == "error: the Lab is off. next: turn on mifal-1384-lab on the Toggles page"
    assert calls == []


def test_no_such_experiment_is_a_404_and_no_browser_starts(client, on, monkeypatch):
    calls = refused(monkeypatch, lab_pdf.PdfError(500, "x", "x"))
    r = client.get(f"{L}/999999/pdf")
    assert r.status_code == 404 and r.json()["reason"] == "lab_refused"
    assert r.json()["detail"] == "error: no experiment 999999. next: mifal lab list"
    assert calls == []


def test_an_experiment_of_another_repo_is_a_404_and_no_browser_starts(client, on, monkeypatch):
    n = make(client)
    from mifal.db import LabExperimentRow
    from sqlmodel import Session

    engine = ctx_of(client).engine
    with Session(engine) as s:
        row = s.get(LabExperimentRow, n)
        row.repo = "other"
        s.add(row)
        s.commit()
    calls = refused(monkeypatch, lab_pdf.PdfError(500, "x", "x"))
    r = client.get(f"{L}/{n}/pdf")
    assert r.status_code == 404 and r.json()["reason"] == "lab_refused"
    assert calls == []


@pytest.mark.parametrize("status,detail,reason", [
    (503, "error: Chromium is not installed. next: " + design_shots.INSTALL_HINT, "chromium_missing"),
    (502, "error: the page of experiment 1 could not be printed. next: open the experiment, then try again", "pdf_failed"),
    (504, "error: the PDF was not ready after 60 seconds. next: try again", "pdf_timeout"),
])
def test_a_failure_of_the_maker_is_the_answer_with_its_reason(client, on, monkeypatch, status, detail, reason):
    n = make(client)
    refused(monkeypatch, lab_pdf.PdfError(status, detail, reason))
    r = client.get(f"{L}/{n}/pdf")
    assert r.status_code == status and r.json() == {"detail": detail, "reason": reason}


def test_chromium_missing_names_the_install_command():
    err = lab_pdf.chromium_missing()
    assert err.status == 503 and err.reason == "chromium_missing"
    assert err.detail == "error: Chromium is not installed. next: install the browser with `python -m playwright install chromium`"


def test_without_a_built_web_ui_it_says_so(client, on):
    n = make(client)
    client.app.state.web_dist = None
    r = client.get(f"{L}/{n}/pdf")
    assert r.status_code == 503 and r.json() == {"detail": "error: the web UI is not built. next: scripts/build.sh", "reason": "no_ui"}


def test_a_pdf_that_takes_too_long_is_a_504(client, on, monkeypatch):
    n = make(client)
    never = asyncio.Event  # a maker that waits for ever; the limit is the only way out

    async def maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        await never().wait()
        return b""

    monkeypatch.setattr(lab_pdf, "MAKER", maker)
    monkeypatch.setattr(lab_pdf, "PDF_LIMIT_S", 0.05)
    r = client.get(f"{L}/{n}/pdf")
    assert r.status_code == 504 and r.json()["reason"] == "pdf_timeout"
    assert r.json()["detail"] == "error: the PDF was not ready after 0.05 seconds. next: try again"


def test_a_second_pdf_waits_for_the_first_and_then_runs(client, on, monkeypatch):
    n = make(client)
    log: list[str] = []
    first_in = threading.Event()
    let_go = threading.Event()

    async def maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        log.append("start")
        if not first_in.is_set():
            first_in.set()
            await asyncio.get_running_loop().run_in_executor(None, let_go.wait)
        log.append("end")
        return b"%PDF-1.4"

    monkeypatch.setattr(lab_pdf, "MAKER", maker)
    results: list[int] = []

    def get() -> None:
        results.append(client.get(f"{L}/{n}/pdf").status_code)

    t1 = threading.Thread(target=get, name="mifal-test-pdf-1")
    t1.start()
    assert first_in.wait(10)
    t2 = threading.Thread(target=get, name="mifal-test-pdf-2")
    t2.start()
    # the second request cannot have started its work while the first holds the lock: it is released only when the first ends
    assert log == ["start"]
    let_go.set()
    t1.join(10)
    t2.join(10)
    assert results == [200, 200] and log == ["start", "end", "start", "end"]


def test_a_second_pdf_that_waits_too_long_is_a_409(client, on, monkeypatch):
    n = make(client)
    first_in = threading.Event()
    let_go = threading.Event()

    async def maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        first_in.set()
        await asyncio.get_running_loop().run_in_executor(None, let_go.wait)
        return b"%PDF-1.4"

    monkeypatch.setattr(lab_pdf, "MAKER", maker)
    monkeypatch.setattr(lab_pdf, "QUEUE_LIMIT_S", 0.05)
    first: list[int] = []
    t1 = threading.Thread(target=lambda: first.append(client.get(f"{L}/{n}/pdf").status_code), name="mifal-test-pdf-1")
    t1.start()
    assert first_in.wait(10)
    r = client.get(f"{L}/{n}/pdf")
    assert r.status_code == 409 and r.json()["reason"] == "pdf_busy"
    assert r.json()["detail"] == "error: another PDF is still being made. next: try again in a minute"
    let_go.set()
    t1.join(10)
    assert first == [200]


def test_a_stopping_server_ends_the_wait(client, on, monkeypatch):
    n = make(client)
    started = threading.Event()

    async def maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
        started.set()
        await asyncio.Event().wait()
        return b""

    monkeypatch.setattr(lab_pdf, "MAKER", maker)
    monkeypatch.setattr(lab_pdf, "STOP_TICK_S", 0.01)
    result: list = []
    t = threading.Thread(target=lambda: result.append(client.get(f"{L}/{n}/pdf")), name="mifal-test-pdf-1")
    t.start()
    assert started.wait(10)
    client.portal.call(client.app.state.stopping.set)
    t.join(10)
    r = result[0]
    assert r.status_code == 503 and r.json()["reason"] == "server_stopping"
    assert r.json()["detail"] == "error: mifal is stopping. next: try again when it is back"


def test_the_process_signal_ends_the_wait_too(monkeypatch):
    monkeypatch.setattr(sse, "server_exiting", lambda: True)

    class App:
        class state:
            stopping = asyncio.Event()

    asyncio.run(asyncio.wait_for(lab_pdf._stopping(App), 5))


def test_nothing_is_written_under_the_home_or_the_repo(client, on, project):
    n = make(client)

    def files() -> set[str]:
        roots = [home_dir(), project.root]
        return {f"{p}:{p.stat().st_mtime_ns}:{p.stat().st_size}" for root in roots for p in root.rglob("*") if p.is_file() and ".git/" not in str(p) and not p.name.endswith(("-wal", "-shm", ".sqlite", ".db"))}

    before = files()
    assert client.get(f"{L}/{n}/pdf").status_code == 200
    assert files() == before


# -- the address and the guard ------------------------------------------------------------------------------


def test_the_address_is_the_sockets_port_and_the_bind_host_never_the_host_header():
    scope = {"server": ("10.1.2.3", 8765), "headers": [(b"host", b"evil.example:1")]}
    assert lab_pdf.own_address(scope, None) == "http://10.1.2.3:8765"
    assert lab_pdf.own_address(scope, "127.0.0.1") == "http://127.0.0.1:8765"
    assert lab_pdf.own_address(scope, "0.0.0.0") == "http://127.0.0.1:8765"
    assert lab_pdf.own_address(scope, "::") == "http://[::1]:8765"
    assert lab_pdf.own_address({"server": ("::1", 9)}, None) == "http://[::1]:9"


def test_a_socket_without_a_port_has_no_address():
    with pytest.raises(lab_pdf.PdfError) as err:
        lab_pdf.own_address({"server": ("/tmp/x.sock", None)}, None)
    assert err.value.status == 502 and err.value.reason == "pdf_failed"


@pytest.mark.parametrize("url,method,ok", [
    ("http://127.0.0.1:8765/assets/app.js", "GET", True),
    ("http://127.0.0.1:8765/api/repos/r/lab/experiments/1", "HEAD", True),
    ("http://127.0.0.1:8765/api/repos/r/last", "POST", False),
    ("http://127.0.0.1:8765/api/repos/r/lab/experiments/1/stop", "POST", False),
    ("http://127.0.0.1:8765/api/x", "PUT", False),
    ("http://127.0.0.1:9999/api/x", "GET", False),
    ("http://evil.example/x", "GET", False),
    ("https://127.0.0.1:8765/x", "GET", False),
    ("http://127.0.0.1.evil.example:8765/x", "GET", False),
    ("data:image/png;base64,AAAA", "GET", True),
])
def test_the_guard_lets_through_only_reads_of_this_server(url, method, ok):
    assert lab_pdf.allowed(url, method, "http://127.0.0.1:8765") is ok


def test_the_page_address_quotes_the_repo():
    assert lab_pdf.page_path("o r/x", 7) == "/r/o%20r%2Fx/lab/7?print=1"
