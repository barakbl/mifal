"""Design studio: serving demos under a strict CSP, the vendored kit, the studio state and jobs over HTTP."""

from __future__ import annotations

import os
from importlib import resources

import pytest
from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run

from mifal.api.design_routes import DEMO_CSP, KIT_FILES
from mifal.config import Project
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.design_state import demo_file, ensure_design_dirs
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import save_record
from mifal.schemas import StepReview

UP = "%2e%2e"  # an encoded `..`


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project: Project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def _parked(project: Project, engine, ticket: str = "5") -> None:
    waiting = step(2, "n_studio", "Design studio", "studio", "waiting", review=StepReview(kind="studio"))
    write_run(project, engine, ticket, 1, status="waiting", steps=[step(1, "n_start", "Start", "start"), waiting])
    design = RuntimePaths(project).design_dir(ticket, 1)
    ensure_design_dirs(design)
    v1 = design / "options" / "a" / "v1"
    v1.mkdir(parents=True)
    (v1 / "index.html").write_text('<!doctype html><script src="app.js"></script><p>hi</p>', encoding="utf-8")
    (v1 / "app.js").write_text("fetch('/api/repos').catch(() => {});", encoding="utf-8")
    (v1 / "notes.txt").write_text("not allowed", encoding="utf-8")
    (v1 / "sub").mkdir()
    (v1 / "sub" / "x.css").write_text("p{color:red}", encoding="utf-8")


@pytest.fixture
def parked(api, project: Project):
    _parked(project, ctx_of(api).engine)
    return api


DEMO = f"{R}/issues/5/design/demo/a/v1"


def test_demo_is_served_with_the_strict_csp(parked):
    r = parked.get(f"{DEMO}/index.html")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    assert csp == DEMO_CSP
    directives = {d.split()[0]: d.split()[1:] for d in csp.split("; ")}
    assert directives["default-src"] == ["'none'"]
    assert "connect-src" not in directives  # so default-src 'none' blocks fetch / XHR / WebSocket
    assert directives["script-src"] == ["'self'"]
    assert directives["form-action"] == ["'none'"]
    assert directives["base-uri"] == ["'none'"]
    assert directives["sandbox"] == ["allow-scripts", "allow-forms"]  # still an opaque origin in its own tab
    assert "allow-same-origin" not in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"


def test_every_demo_file_type_has_the_csp(parked):
    for rel, kind in (("app.js", "javascript"), ("sub/x.css", "text/css")):
        r = parked.get(f"{DEMO}/{rel}")
        assert r.status_code == 200 and kind in r.headers["content-type"]
        assert r.headers["content-security-policy"] == DEMO_CSP


@pytest.mark.parametrize("rel", [
    "notes.txt", "missing.html", f"{UP}/v1/index.html", "..%2fv1%2findex.html", "sub/../index.html.bak",
    f"{UP}%2f{UP}%2fpins.json", "index.html/", ".",
])
def test_unknown_types_and_traversal_are_404(parked, rel):
    assert parked.get(f"{DEMO}/{rel}").status_code == 404


def test_traversal_to_other_design_files_is_404(parked, project: Project):
    (RuntimePaths(project).design_dir("5", 1) / "secret.json").write_text("{}", encoding="utf-8")
    for rel in ("../../../secret.json", f"{UP}%2f{UP}%2f{UP}%2fsecret.json", f"{UP}/{UP}/{UP}/secret.json"):
        assert parked.get(f"{DEMO}/{rel}").status_code == 404
    assert parked.get(f"{R}/issues/5/design/demo/{UP}/a/v1/index.html").status_code == 404
    assert parked.get(f"{R}/issues/5/design/demo/a/v9/index.html").status_code == 404
    assert parked.get(f"{R}/issues/5/design/demo/A/v1/index.html").status_code == 404


def test_a_symlink_in_a_demo_is_never_followed(parked, project: Project, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": 1}', encoding="utf-8")
    v1 = RuntimePaths(project).design_dir("5", 1) / "options" / "a" / "v1"
    os.symlink(outside, v1 / "link.json")
    os.symlink(tmp_path, v1 / "dirlink")
    assert parked.get(f"{DEMO}/link.json").status_code == 404
    assert parked.get(f"{DEMO}/dirlink/outside.json").status_code == 404
    assert demo_file(RuntimePaths(project).design_dir("5", 1), "a", "v1", "link.json") is None


def test_demo_of_an_issue_without_a_design_run_is_404(api):
    assert api.get(f"{R}/issues/77/design/demo/a/v1/index.html").status_code == 404
    assert api.get(f"{R}/issues/77/design").status_code == 404


def test_the_kit_is_served_from_one_path(api):
    assert KIT_FILES == ("kit.js", "icons.js", "pin.js")
    for name in KIT_FILES:
        r = api.get(f"/api/design-kit/{name}")
        assert r.status_code == 200 and "javascript" in r.headers["content-type"] and r.text.strip()
        assert r.headers["content-security-policy"] == DEMO_CSP
    assert "window.kit" in api.get("/api/design-kit/kit.js").text
    assert api.get("/api/design-kit/other.js").status_code == 404
    assert api.get("/api/design-kit/README.md").status_code == 404
    assert api.get(f"/api/design-kit/{UP}%2fapp.py").status_code == 404


def test_the_kit_has_no_network_access_in_its_code():
    for name in KIT_FILES:
        text = (resources.files("mifal") / "seeds" / "design-kit" / name).read_text(encoding="utf-8")
        text = text.replace("http://www.w3.org/2000/svg", "")
        for bad in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "import(", "http://", "https://"):
            assert bad not in text, (name, bad)


def test_the_studio_state(parked):
    state = parked.get(f"{R}/issues/5/design").json()
    assert state["stage"] == "Design studio" and state["status"] == "waiting"
    assert state["budget_usd"] == 10.0 and state["spent_usd"] == 0 and state["paused"] is False
    assert state["options"] == [{"id": "a", "versions": ["v1"]}]


def test_jobs_over_http_stop_at_the_budget_and_resume_when_raised(parked, stub, project: Project):
    stub[0].ports.agents = FakeAgentRunner()
    body = {"kind": "sketch", "prompt": "Sketch a header", "max_budget_usd": 1}
    r = parked.post(f"{R}/issues/5/design/jobs", json=body)
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "succeeded" and job["cost_usd"] > 0 and job["model"]
    assert job["prompt_file"] and job["output_file"]
    spent = parked.get(f"{R}/issues/5/design").json()["spent_usd"]
    assert spent == job["cost_usd"]
    # the budget can only go up
    assert parked.post(f"{R}/issues/5/design/budget", json={"budget_usd": 5}).status_code == 409
    # use the budget up: the next job is refused and the studio is paused
    record = stub[0].index.load("5", 1)
    record.studio_budget_usd = spent
    save_record(RuntimePaths(project), record)
    paused = parked.post(f"{R}/issues/5/design/jobs", json=body)
    assert paused.status_code == 402 and paused.json()["reason"] == "budget_exhausted" and paused.json()["paused"] is True
    assert parked.get(f"{R}/issues/5/design").json()["paused"] is True
    raised = parked.post(f"{R}/issues/5/design/budget", json={"budget_usd": spent + 5})
    assert raised.status_code == 200 and raised.json()["paused"] is False
    assert parked.post(f"{R}/issues/5/design/jobs", json=body).status_code == 200


def test_every_served_page_gets_the_pin_script_and_nothing_else_does(parked):
    page = parked.get(f"{DEMO}/index.html")
    assert page.text.count('<script src="/api/design-kit/pin.js"></script>') == 1
    assert page.headers["content-security-policy"] == DEMO_CSP  # the policy is not loosened for it
    assert 'pin.js' not in parked.get(f"{DEMO}/app.js").text
    served = parked.get("/api/design-kit/pin.js").text
    assert "mifal-pin" in served
    assert '"theme"' in served and "inspect" in served and "mousemove" in served  # the focus view's inspector and theme switch


def test_the_pin_script_is_a_message_channel_only():
    text = (resources.files("mifal") / "seeds" / "design-kit" / "pin.js").read_text(encoding="utf-8")
    for bad in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "import(", "localStorage", "eval(", "document.cookie"):
        assert bad not in text, bad
    assert "e.source !== parent" in text  # it only listens to the page that frames it


def test_the_pin_script_styles_a_marker_by_its_status():
    text = (resources.files("mifal") / "seeds" / "design-kit" / "pin.js").read_text(encoding="utf-8")
    assert "p.status" in text and "isDone(p)" in text and "COLOR_DONE" in text
    for status in ("resolved", "applied", "lost"):
        assert f"{status}: true" in text  # these are drawn dimmed


def test_the_sandbox_and_csp_of_the_demo_are_what_they_were_before_the_focus_view():
    """The focus view frames the demo exactly as the studio page does: scripts only, no origin token, no network."""
    assert DEMO_CSP == (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
        "form-action 'none'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-scripts allow-forms"
    )
    assert DEMO_CSP.endswith("sandbox allow-scripts allow-forms") and "form-action 'none'" in DEMO_CSP
    for token in ("allow-same-origin", "allow-top-navigation", "allow-popups", "allow-modals"):
        assert token not in DEMO_CSP


def test_a_linked_sheet_is_themed_on_request_and_nothing_else_changes(parked, project: Project):
    css = RuntimePaths(project).design_dir("5", 1) / "options" / "a" / "v1" / "style.css"
    css.write_text("body{background:#fff}@media (prefers-color-scheme: dark){body{background:#111}}", encoding="utf-8")
    plain = parked.get(f"{DEMO}/style.css")
    assert plain.status_code == 200
    dark = parked.get(f"{DEMO}/style.css?mifal-theme=dark")
    assert dark.status_code == 200 and "prefers-color-scheme" not in dark.text
    assert "(min-width: 0px)" in dark.text and "(min-width: 100000px)" not in dark.text  # the dark rule applies, nothing else was dark
    assert dark.headers["content-security-policy"] == DEMO_CSP  # the policy is not loosened for it
    assert parked.get(f"{DEMO}/style.css?mifal-theme=sepia").text == plain.text  # an unknown theme is ignored
    assert parked.get(f"{DEMO}/app.js?mifal-theme=dark").text == parked.get(f"{DEMO}/app.js").text  # only stylesheets
