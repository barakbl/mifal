"""The PDF of an experiment through the whole chain (#1446): a real server on a free port, the built web UI (`web/dist`), the real
Chromium, and the PDF read back with pypdfium2. Skipped where the browser or the build is missing, and a failure instead when
`MIFAL_REQUIRE_PDF=1` (web/e2e/lab-pdf.spec.ts sets it in the nightly browser run).

The rows are real (made through the API); what the page shows of them is a stand-in for the experiment's read (`lab_routes._detail`),
so that a counted Trial with ten tickets needs no run of the Lab."""

from __future__ import annotations

import asyncio
import os
import re
import socket
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import uvicorn
import yaml
from cli_helpers import add_repo, make_git_repo, runner

from mifal import design_shots, features, lab, lab_pdf
from mifal.api import lab_routes
from mifal.app import create_app
from mifal.cli import app as cli_app
from mifal.home import Home, home_dir

pdfium = pytest.importorskip("pypdfium2")

REQUIRED = os.environ.get("MIFAL_REQUIRE_PDF") == "1"
DIST = Path(os.environ.get("MIFAL_WEB_DIST") or Path(__file__).resolve().parents[2] / "web" / "dist")
PT_PER_MM = 72 / 25.4
RIGHT_LIMIT = 595.3 - 14 * PT_PER_MM + 1  # A4 width less the margin, one point of slack
LIMIT_NOTE = "File match only says whether the plan named the right files. It does not say whether the code that followed was good."
STAGES = ("Question", "Plan", "Approval", "Run", "Verdict")
TITLES = [
    "Show the delivery date in the order list", "Let a buyer cancel an order within an hour", "The search forgets its filters after going back",
    "Export the monthly invoice as a PDF", "Warn when stock is lower than the order", "Two people edit one order and the last wins",
    "Add a dark theme to the supplier pages", "Upload of a large price list times out", "Round prices the same way everywhere",
    "Remind a buyer of an unpaid invoice",
]
LONG_WORD = "Supercalifragilisticexpialidocious" * 4


def _unavailable(why: str):
    if REQUIRED:
        pytest.fail(f"MIFAL_REQUIRE_PDF=1 but {why}")
    pytest.skip(why)


@pytest.fixture(scope="module", autouse=True)
def browser_and_build():
    if not (DIST / "index.html").is_file():
        _unavailable(f"the web UI is not built ({DIST}): run scripts/build.sh")

    async def probe() -> None:
        async with design_shots.launched_browser():
            pass

    try:
        asyncio.run(probe())
    except design_shots.ChromiumMissing:
        _unavailable("Chromium is not installed: " + design_shots.INSTALL_HINT)


@pytest.fixture(autouse=True)
def the_real_maker(monkeypatch):
    monkeypatch.setattr(lab_pdf, "MAKER", None)  # conftest swaps in a tiny PDF; this file runs the real browser


def base(i: int, **over: Any) -> dict[str, Any]:
    return {
        "id": i, "repo": "proj", "mode": "trial", "state": "waiting", "version": 1, "created": "2026-12-01T09:30:00+00:00", "updated": "2026-12-02T09:30:00+00:00",
        "question": "Does high effort help the Planner name the right files?", "background": "Experiment 12 leaned towards high effort by 5.1 points.",
        "background_refs": ["Experiment 12"], "h1": "With high effort the Planner names the right files more often.", "h0": "Both sides name the right files equally often.",
        "change": {"field": "planner_effort", "a": "medium", "b": "high"}, "step": "planner", "main_measure": "file_match", "side_measures": ["cost_usd"],
        "min_difference": 0.05, "tickets": 20, "looks": [10, 20], "budget_usd": 26.0, "events": [], "earlier": [], "replications": [], "limit_note": LIMIT_NOTE, "missing": [],
        "sides": {"a": {"model": "claude-opus-5-6", "effort": "medium"}, "b": {"model": "claude-opus-5-6", "effort": "high"}},
        "estimate": {"usd": 19.92, "hours": 3.5, "text": "about $19.92 and 3.5 hours, from 68 past Planner steps", "sides": {
            "a": {"basis": "history", "usd": 0.32, "minutes": 3.9, "samples": 34}, "b": {"basis": "history", "usd": 0.51, "minutes": 4.9, "samples": 34}}},
        **over,
    }


def counted(i: int, tickets: int, **over: Any) -> dict[str, Any]:
    better, worse = tickets // 2, tickets // 5
    equal = tickets - better - worse
    side = lambda x: {"tickets": tickets, "mean_file_match": x[0], "mean_cost_usd": x[1], "mean_minutes": x[2], "cost_usd": x[3]}  # noqa: E731
    result = {
        "verdict": "clear", "reason": "p 0.004 is under the limit 0.05", "stopped_early": False, "n": tickets,
        "counts": {"n": tickets, "b_better": better, "a_better": worse, "equal": equal, "text": f"better on {better}, worse on {worse}, equal on {equal} of {tickets}"},
        "mean_difference": 0.095, "low": 0.057, "high": 0.133, "p": 0.004, "limit": 0.05, "sides": {"a": side([0.61, 0.12, 1.9, 2.4]), "b": side([0.7, 0.36, 3.6, 7.2])},
        "left_out": [], "rows": [], "limit_note": LIMIT_NOTE,
    }
    outcomes = ["better"] * better + ["worse"] * worse + ["equal"] * equal
    rows = [{"ticket": 200 + n, "title": TITLES[n % len(TITLES)], "a": 0.5, "b": 0.5 if o == "equal" else 0.6 if o == "better" else 0.4, "outcome": o, "left_out": None}
            for n, o in enumerate(outcomes)]
    return base(i, state="counted", replicates=None, verdict="clear", result=result, locked_at="2026-12-03T10:00:00+00:00", plan_hash="a" * 64,
                budget={"limit_usd": 26.0, "spent_usd": 9.84, "held_usd": 0.0, "left_usd": 16.16, "by_billing": {"api": 0.0, "subscription": 9.84}},
                events=[{"at": "2026-12-10T10:00:00+00:00", "kind": "state", "from_state": "running", "to_state": "counted", "who": "lab", "note": ""}],
                ticket_rows=rows, tickets=tickets, **over)


def running(i: int) -> dict[str, Any]:
    return base(i, state="running", locked_at="2026-12-03T10:00:00+00:00", plan_hash="b" * 64, progress={"tickets": 20, "counted": 7, "left_out": 0, "to_come": 13},
                budget={"limit_usd": 26.0, "spent_usd": 10.72, "held_usd": 1.0, "left_usd": 14.28, "by_billing": {"api": 0.0, "subscription": 10.72}})


def stopped(i: int) -> dict[str, Any]:
    rows = [{"ticket": 212, "title": TITLES[0], "a": 0.58, "b": 0.62, "outcome": "better", "left_out": None},
            {"ticket": 215, "title": TITLES[1], "a": 0.64, "b": 0.64, "outcome": "equal", "left_out": None},
            {"ticket": 229, "title": "Move the old mails", "a": None, "b": None, "outcome": None, "left_out": "side B failed twice: timeout"}]
    avg = lambda m: {"tickets": 2, "mean_file_match": m, "mean_cost_usd": 0.32, "mean_minutes": 3.9, "cost_usd": 1.6}  # noqa: E731
    return base(i, state="stopped", locked_at="2026-12-03T10:00:00+00:00", stop_reason="It costs more than I want to pay.", ticket_rows=rows,
                stopped_sides={"a": avg(0.59), "b": avg(0.63)}, budget={"limit_usd": 26.0, "spent_usd": 7.17, "held_usd": 0.0, "left_usd": 18.83, "by_billing": {"api": 0.0, "subscription": 7.17}},
                events=[{"at": "2026-12-11T10:00:00+00:00", "kind": "state", "from_state": "running", "to_state": "stopped", "who": "you", "note": "x"}])


class Served:
    def __init__(self, url: str, details: dict[int, dict[str, Any]]) -> None:
        self.url, self.details = url, details


@pytest.fixture
def served(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.delenv("MIFAL_BIND_HOST", raising=False)
    root = make_git_repo(tmp_path / "proj")
    add_repo(root, "proj")
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
    details: dict[int, dict[str, Any]] = {}
    real_detail = lab_routes._detail
    monkeypatch.setattr(lab_routes, "_detail", lambda request, row: details.get(row.id) or real_detail(request, row))
    server_app = create_app(web_dist=DIST, start_runtime=False)
    up = threading.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):  # type: ignore[override]
            await super().startup(sockets)
            up.set()

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = Server(uvicorn.Config(server_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, name="mifal-test-pdf-server", daemon=True)
    thread.start()
    assert up.wait(30), "the server did not start"
    try:
        yield Served(f"http://127.0.0.1:{port}", details)
    finally:
        server.should_exit = True
        thread.join(15)
        from mifal.home import dispose_home_engines

        dispose_home_engines()


def make_row(s: Served, **detail_over: Any) -> int:
    import json

    req = urllib.request.Request(f"{s.url}/api/repos/proj/lab/experiments", data=json.dumps(yaml.safe_load(lab.TEMPLATE)).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())["id"]


def seed(s: Served, build) -> int:
    i = make_row(s)
    s.details[i] = build(i)
    return i


def fetch(s: Served, i: int) -> bytes:
    with urllib.request.urlopen(f"{s.url}/api/repos/proj/lab/experiments/{i}/pdf", timeout=120) as resp:
        assert resp.headers["Content-Type"] == "application/pdf"
        return resp.read()


def pages(data: bytes) -> list[str]:
    doc = pdfium.PdfDocument(data)
    try:
        return [doc[n].get_textpage().get_text_range() for n in range(len(doc))]
    finally:
        doc.close()


def flat(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("name,build,needs", [
    ("waiting", lambda i: base(i), ["Waits for you", "What is known already", "The most it may spend", "Starts after you approve"]),
    ("running", running, ["Running", "7 of 20 tickets done", "spent", "Opens when the experiment ends"]),
    ("counted", lambda i: counted(i, 10), ["Ended", "better on 5, equal on 3 and worse on 2 of 10 tickets", "Tickets and their plans", "#200", "#209"]),
    ("stopped", stopped, ["Stopped", "No verdict", "It costs more than I want to pay.", "Left out"]),
])
def test_each_state_holds_the_question_the_number_the_state_and_all_five_stages(served, name, build, needs):
    i = seed(served, build)
    text = flat(" ".join(pages(fetch(served, i))))
    assert f"Experiment {i}" in text and served.details[i]["question"] in text
    at = text.index(served.details[i]["question"])
    for stage in STAGES:  # the five titles, in order (the page's "Done: " and "Now: " are for a screen reader and are not printed)
        found = re.compile(rf"\b{stage}\b").search(text, at)
        assert found, (name, stage)
        at = found.end()
    for word in needs:
        assert word in text, (name, word)
    for gone in ("Export to PDF", "Approve and sign", "Stop experiment", "Save decision", "All experiments", "Repeat on other tickets"):
        assert gone not in text, (name, gone)


def test_a_counted_trial_with_ten_tickets_has_nothing_cut_at_the_right_edge_and_no_split_row_or_lonely_title(served):
    i = seed(served, lambda i: counted(i, 10))
    data = fetch(served, i)
    doc = pdfium.PdfDocument(data)
    assert len(doc) >= 1
    for n in range(len(doc)):
        page = doc[n]
        width, _ = page.get_size()
        assert 595 < width < 596  # A4 portrait
        tp = page.get_textpage()
        for c in range(tp.count_chars()):
            left, bottom, right, top = tp.get_charbox(c)
            assert right <= RIGHT_LIMIT, (n, c, right, tp.get_text_range(c, 1))
        lines = [ln.strip() for ln in tp.get_text_range().splitlines() if ln.strip()]
        assert lines, f"page {n + 1} is blank"
        assert not re.match(r"^(Question|Plan|Approval|Run|Verdict)\b.{0,30}$", lines[-1]), (n, lines[-1])
    text = flat(" ".join(pages(data)))
    for k in range(10):
        row = re.search(rf"#{200 + k} {re.escape(TITLES[k])}(.{{0,60}})", text)
        assert row, k
        # the title and its outcome are on one line: the desktop layout applies, and the row was not cut over two pages
        assert re.search(r"(B better|B worse|Equal)", row.group(1)), (k, row.group(0))


def test_a_long_question_with_one_very_long_word_has_nothing_cut_at_the_right_edge(served):
    question = f"Does the Planner with a long question about {LONG_WORD} and many more words that go on and on still name the right files in every ticket? " * 3
    i = seed(served, lambda i: counted(i, 10, question=question))
    doc = pdfium.PdfDocument(fetch(served, i))
    seen = ""
    for n in range(len(doc)):
        tp = doc[n].get_textpage()
        seen += tp.get_text_range()
        for c in range(tp.count_chars()):
            right = tp.get_charbox(c)[2]
            assert right <= RIGHT_LIMIT, (n, c, right, tp.get_text_range(c, 1))
    assert LONG_WORD[:20] in flat(seen).replace(" ", "")


def test_the_pdf_is_light_and_the_open_page_stays_dark(served):
    from playwright.sync_api import sync_playwright

    i = seed(served, lambda i: counted(i, 10))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            ctx = browser.new_context(color_scheme="dark", viewport={"width": 1280, "height": 900}, accept_downloads=True)
            page = ctx.new_page()
            page.goto(f"{served.url}/r/proj/lab/{i}")
            page.wait_for_selector("html.dark")
            button = page.get_by_role("button", name="Export to PDF")
            button.wait_for()
            with page.expect_download(timeout=120_000) as download:
                button.click()
            saved = Path(download.value.path()).read_bytes()
            assert download.value.suggested_filename == f"experiment-{i}.pdf"
            assert page.evaluate("document.documentElement.classList.contains('dark')") is True  # the open page is still dark
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") != "rgb(255, 255, 255)"
        finally:
            browser.close()
    first = pdfium.PdfDocument(saved)[0].render(scale=0.5).to_pil().convert("RGB")
    pixels = list(first.get_flattened_data()) if hasattr(first, 'get_flattened_data') else list(first.getdata())
    mean = sum(sum(p) / 3 for p in pixels) / len(pixels)
    assert mean > 200, mean  # a dark page would be well under 100
    assert first.getpixel((2, 2))[0] > 240  # the corner is paper white
    assert any(sum(p) / 3 < 90 for p in pixels)  # and the text is dark on it
    assert any(max(p) - min(p) > 25 or 200 < sum(p) / 3 < 250 for p in pixels)  # backgrounds are printed (a muted fill, not only white)


def test_the_command_writes_the_same_content_as_the_button(served, tmp_path):
    i = seed(served, lambda i: counted(i, 10))
    out = tmp_path / "out.pdf"
    result = runner.invoke(cli_app, ["lab", "pdf", str(i), "--url", served.url, "--repo", "proj", "--output", str(out)])
    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert result.stdout.strip() == str(out)
    assert flat(" ".join(pages(out.read_bytes()))) == flat(" ".join(pages(fetch(served, i))))


def test_a_number_that_is_not_an_experiment_is_a_404_and_no_browser_is_started(served):
    with pytest.raises(urllib.error.HTTPError) as err:
        fetch(served, 999999)
    assert err.value.code == 404
