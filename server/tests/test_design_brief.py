"""The Design brief of a design run: Markdown with fixed sections, saved in the run, posted as one marked comment."""

from __future__ import annotations

import json
import shutil

import pytest
from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run
from test_design_serve import _parked

from mifal.config import Project
from mifal.design_brief import SECTIONS, comment_body, missing_sections, parse_brief, render_brief
from mifal.runtime.design_state import BRIEF_CHANGES_JSON, BRIEF_MD, BRIEF_META_JSON
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.status_comment import is_mifal_comment
from mifal.schemas import DesignBrief, DesignScreen, StepReview

BRIEF = DesignBrief(
    summary="A board of items.", goals=["Find items fast"], users=["Members"],
    screens=[DesignScreen(name="Main", purpose="Shows items.", states=["Empty", "Loading"])],
    data_shown=["Name"], constraints=["Phone first"], out_of_scope=["Admin"], open_questions=["Share?"],
    has_ui=True, has_ui_reason="People look at it.",
)
URL = f"{R}/issues/5/design/brief"


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project: Project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def _hub(stub: list[StubRuntime]):
    """The fake GitHub of the stub runtime, with the design issue on it."""
    return stub[0].ports.github


@pytest.fixture
def parked(api, project: Project, stub):
    _parked(project, ctx_of(api).engine)
    # a brief is first approved on a run without demos
    shutil.rmtree(RuntimePaths(project).design_dir("5", 1) / "options" / "a")
    _hub(stub).add_issue("Design it", number=5)
    return api


def _design(project: Project):
    return RuntimePaths(project).design_dir("5", 1)


def test_render_parse_round_trip():
    md = render_brief(BRIEF)
    assert md.startswith("# Design brief")
    assert missing_sections(md) == []
    found, has_ui = parse_brief(md)
    assert [h for h in found if h in SECTIONS] == list(SECTIONS)
    assert has_ui is True
    assert "### Main" in md and "- Empty" in md
    assert parse_brief(render_brief(BRIEF.model_copy(update={"has_ui": False})))[1] is False


def test_missing_sections_are_reported():
    assert missing_sections("# Design brief\n\n## Summary\n\nx\n") == [s for s in SECTIONS if s != "Summary"]


def test_comment_is_marked_so_it_is_never_an_answer():
    body = comment_body("5", 1, render_brief(BRIEF))
    assert body.startswith("<!-- mifal:design-brief 5/1 -->") and is_mifal_comment(body)
    assert body.count("# Design brief") == 1  # the file's title is replaced by the comment's own


def test_nothing_saved_yet(parked):
    got = parked.get(URL).json()
    assert got["markdown"] == "" and got["comment_url"] is None and got["has_demos"] is False
    assert parked.get(f"{R}/issues/5/design").json()["has_brief"] is False


def test_put_writes_the_files_and_posts_one_comment(parked, project, stub):
    res = parked.put(URL, json={"markdown": render_brief(BRIEF), "has_ui": False})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["has_ui"] is False and body["markdown"].startswith("# Design brief")
    design = _design(project)
    assert (design / BRIEF_MD).read_text().startswith("# Design brief")
    assert json.loads((design / BRIEF_META_JSON).read_text())["has_ui"] is False
    comments = _hub(stub).comment_bodies(5)
    assert len(comments) == 1 and comments[0].startswith("<!-- mifal:design-brief 5/1 -->")
    assert parked.get(f"{R}/issues/5/design").json()["has_brief"] is True
    assert parked.get(URL).json()["has_ui"] is False


def test_a_second_put_updates_the_same_comment(parked, stub):
    parked.put(URL, json={"markdown": render_brief(BRIEF)})
    edited = render_brief(BRIEF.model_copy(update={"summary": "Edited summary."}))
    assert parked.put(URL, json={"markdown": edited}).status_code == 200
    comments = _hub(stub).comment_bodies(5)
    assert len(comments) == 1 and "Edited summary." in comments[0]


def test_an_update_after_the_comment_was_deleted_creates_a_new_one(parked, stub):
    parked.put(URL, json={"markdown": render_brief(BRIEF)})
    hub = _hub(stub)
    with hub._mutate() as s:  # the person deleted the comment on GitHub
        s.issues[0].comments.clear()
    assert parked.put(URL, json={"markdown": render_brief(BRIEF)}).status_code == 200
    assert len(hub.comment_bodies(5)) == 1


def test_invalid_markdown_is_422(parked, project):
    res = parked.put(URL, json={"markdown": "# Design brief\n\n## Summary\n\nonly this"})
    assert res.status_code == 422 and res.json()["reason"] == "brief_invalid"
    assert not (_design(project) / BRIEF_MD).exists()


def test_a_closed_run_is_409(api, project):
    closed = step(2, "n_studio", "Design studio", "studio", "succeeded", review=StepReview(kind="studio"))
    write_run(project, ctx_of(api).engine, "5", 1, status="succeeded", steps=[step(1, "n_start", "Start", "start"), closed])
    res = api.put(URL, json={"markdown": render_brief(BRIEF)})
    assert res.status_code == 409 and res.json()["reason"] == "studio_closed"


def test_an_edit_after_demos_exist_is_a_change_request(api, project, stub):
    _parked(project, ctx_of(api).engine)  # has a demo option "a"
    _hub(stub).add_issue("Design it", number=5)
    first = api.put(URL, json={"markdown": render_brief(BRIEF)})
    assert first.status_code == 200 and first.json()["has_demos"] is True
    assert not (_design(project) / BRIEF_CHANGES_JSON).exists()  # the first approval is not a change
    edited = render_brief(BRIEF.model_copy(update={"summary": "Changed."}))
    api.put(URL, json={"markdown": edited})
    changes = json.loads((_design(project) / BRIEF_CHANGES_JSON).read_text())
    assert len(changes) == 1 and "Changed." in changes[0]["markdown"]


def test_secrets_are_redacted_in_the_saved_file(parked, project):
    secret = "ghp_" + "a" * 36
    md = render_brief(BRIEF.model_copy(update={"summary": f"Token {secret} here"}))
    assert parked.put(URL, json={"markdown": md}).status_code == 200
    assert secret not in (_design(project) / BRIEF_MD).read_text()
