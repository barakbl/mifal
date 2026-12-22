"""#1303 (B): Planner, Coder and Spec review of a design ticket get the pictures of the ticket's own screens, in the
order Decided > picture > Layout text; a Spec review that saw no picture of a screen is asked again, then `cant_verify`."""

from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image
from test_runner_brief import make_ctx, spec_node

from mifal.runtime import spec_review
from mifal.runtime.brief import PICTURE_ORDER, build_brief, design_images
from mifal.runtime.ports import GhIssueDetail
from mifal.schemas import Finding, SpecRow, VerdictOutput

REF = "7-settings"


def make_design(worktree: Path, states: list[tuple[str, str]], fmt: str = "webp") -> None:
    """A design folder with a light desktop and a light 360 picture per state (tiny images), and its index.json."""
    shots = []
    for screen, state in states:
        for vp in ("desktop", "360"):
            slug = re.sub(r"[^a-z0-9]+", "-", f"{screen}--{state}".lower())
            folder = worktree / "docs" / "design" / REF / "screenshots" / f"{vp}-light"
            folder.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (40, 60 if vp == "desktop" else 90), (200, 30, 30)).save(folder / f"{slug}.{fmt}")
            shots.append({"screen": screen, "state": state, "viewport": vp, "theme": "light", "file": f"{slug}.{fmt}"})
    (worktree / "docs" / "design" / REF / "screenshots" / "index.json").write_text(json.dumps({"shots": shots}))


def ticket(states: list[tuple[str, str]], fmt: str = "webp") -> str:
    lines = []
    for screen, state in states:
        slug = re.sub(r"[^a-z0-9]+", "-", f"{screen}--{state}".lower())
        lines.append(
            f"- {screen} · {state}: [desktop](docs/design/{REF}/screenshots/desktop-light/{slug}.{fmt}) · "
            f"[360](docs/design/{REF}/screenshots/360-light/{slug}.{fmt})"
        )
    return f"<!-- mifal:design {REF} -->\n## Goal\n\nBuild it.\n\n## Screens and states\n\n" + "\n".join(lines) + "\n"


def ctx_for(project, tmp_path, states, role="planner", fmt="webp", **kw):
    wt = tmp_path / "wt"
    make_design(wt, states, fmt)
    return make_ctx(
        project, tmp_path, role=role, issue=GhIssueDetail(number=7, title="Build", body=ticket(states, fmt), comments=[]),
        worktree=wt, **kw,
    )


def test_planner_and_coder_get_the_pictures_attached_in_the_order_of_the_ticket(project, tmp_path):
    states = [("Ideas page", "a few ideas"), ("Idea detail", "Spark")]
    for role in ("planner", "coder"):
        ctx = ctx_for(project, tmp_path / role, states, role=role)
        brief = build_brief(ctx)
        assert [p.name for p in brief.images] == [
            "ideas-page-a-few-ideas.webp", "ideas-page-a-few-ideas.webp", "idea-detail-spark.webp", "idea-detail-spark.webp",
        ]
        assert [p.parent.name for p in brief.images][:2] == ["desktop-light", "360-light"]
        assert PICTURE_ORDER in brief.prompt and "Attached (4 pictures" in brief.prompt


def test_a_ticket_over_the_picture_limit_names_each_state_it_did_not_attach(project, tmp_path):
    states = [(f"Screen {i}", "default") for i in range(8)]  # 16 pictures, 12 fit
    ctx = ctx_for(project, tmp_path, states, role="coder")
    images, left = design_images(ctx)
    assert len(images) == 12 and left == ["Screen 6 · default", "Screen 7 · default"]
    assert "Screen 6 · default; Screen 7 · default" in build_brief(ctx).prompt


def test_other_tickets_and_other_roles_get_no_pictures_and_no_rule(project, tmp_path):
    plain = make_ctx(project, tmp_path / "plain", role="coder", issue=GhIssueDetail(number=7, title="x", body="Plain.", comments=[]))
    brief = build_brief(plain)
    assert brief.images == [] and PICTURE_ORDER not in brief.prompt
    reviewer = ctx_for(project, tmp_path / "rev", [("A", "b")], role="reviewer")
    assert design_images(reviewer) == ([], [])


def test_the_media_type_follows_the_file_for_png_and_webp():
    from mifal.runtime.agent_sdk import image_media_type

    assert image_media_type(Path("a.webp")) == "image/webp" and image_media_type(Path("b.PNG")) == "image/png"


def test_the_spec_reviews_brief_has_all_18_own_states_and_attaches_side_by_side_pictures(project, tmp_path):
    states = [("Idea detail", f"state {i}") for i in range(18)]
    ctx = ctx_for(project, tmp_path, states, role="reviewer", node=spec_node())
    brief = build_brief(ctx)
    rows = [ln for ln in brief.prompt.splitlines() if ln.startswith("- Idea detail")]
    assert len(rows) >= 18 * 2  # light 360 and desktop of every state, design side
    assert not re.search(r"rows left out", brief.prompt)
    assert PICTURE_ORDER in brief.prompt
    assert len(brief.images) == spec_review.MAX_PAIR_IMAGES and all(p.suffix == ".png" and p.is_file() for p in brief.images)
    with Image.open(brief.images[0]) as im:
        assert (im.width, im.height) == (40, 60)  # the design picture alone: nothing is built in this test
    assert "Not attached" in brief.prompt and "state 17" in brief.prompt.split("Not attached")[1]


def test_without_a_design_the_spec_review_brief_is_what_it_was(project, tmp_path):
    ctx = make_ctx(project, tmp_path, role="reviewer", node=spec_node(),
                   issue=GhIssueDetail(number=7, title="x", body="Plain.", comments=[]))
    brief = build_brief(ctx)
    assert brief.images == [] and "Side by side" not in brief.prompt


# ---- the seen-check ---------------------------------------------------------------------------------------------------

BODY = (
    f"<!-- mifal:design {REF} -->\n## Screens and states\n\n"
    "- Ideas page: [desktop](docs/design/x/screenshots/desktop-light/a.webp)\n"
    "- Idea detail: [desktop](docs/design/x/screenshots/desktop-light/b.webp)\n\n"
    "## Layout\n\n### Ideas page\n\n- Surface: page\n- Desktop: five columns\n\n"
    "<!-- mifal:requirements -->\n- [R1] Ideas page: a few ideas (verify: screenshot)\n"
    "- [R2] Idea detail: Spark (verify: screenshot)\n<!-- /mifal:requirements -->\n"
)


def met(rid: str) -> SpecRow:
    return SpecRow(requirement=rid, verdict="met", evidence=["a.py:1"], why="done")


def approve(*rows: SpecRow, findings=None) -> VerdictOutput:
    return VerdictOutput(verdict="approve", summary="Checked.", spec=list(rows), findings=findings or [])


PICS = [
    {"screen": "Ideas page", "state": "", "paths": ["/p/a.webp", "/p/pair-a.png"], "pair": None},
    {"screen": "Idea detail", "state": "", "paths": ["/p/b.webp"], "pair": None},
]


def test_a_screen_is_seen_when_a_picture_of_it_was_attached_or_read():
    assert spec_review.unseen_screens(PICS, {"/p/pair-a.png"}) == ["Idea detail"]
    assert spec_review.unseen_screens(PICS, {"/p/a.webp", "/p/b.webp"}) == []
    assert spec_review.unseen_screens(PICS, set()) == ["Ideas page", "Idea detail"]


def test_the_rows_of_an_unseen_screen_are_cant_verify_and_the_review_does_not_approve():
    v = approve(met("R1"), met("R2"), met("S1"))
    marked = spec_review.mark_unseen(v, BODY, ["Idea detail"])
    assert [r.verdict for r in marked.spec] == ["met", "cant_verify", "met"]
    out = spec_review.enforce(marked, BODY, [{"requirements": ["R1", "R2"]}], "", None)
    assert any(f.severity == "should_fix" and f.summary.startswith("[R2]") for f in out.findings)
    from mifal.runtime.executor import _effective_verdict

    assert _effective_verdict(out) == "request_changes"
    assert spec_review.mark_unseen(v, BODY, []) is v  # all seen: nothing changes


def test_an_unanswered_surface_row_is_reported_like_an_unanswered_requirement():
    v = approve(met("R1"), met("R2"))
    assert spec_review.missing_ids(v, BODY) == ["S1"]
    out = spec_review.enforce(v, BODY, [{"requirements": ["R1", "R2"]}], "", None)
    s1 = [r for r in out.spec if r.requirement == "S1"]
    assert s1 and s1[0].verdict == "missing"
    assert any(f.severity == "blocking" and f.summary.startswith("[S1]") for f in out.findings)
    again = approve(met("S1"))
    assert [r.requirement for r in spec_review.merge_rows(v, again, ["S1"], BODY).spec] == ["R1", "R2", "S1"]


def test_side_by_side_joins_design_and_built_at_one_height(tmp_path):
    a, b = tmp_path / "a.webp", tmp_path / "b.png"
    Image.new("RGB", (40, 60)).save(a)
    Image.new("RGB", (100, 120)).save(b)
    out = spec_review.side_by_side(a, b, tmp_path / "pairs" / "x.png")
    assert out is not None
    with Image.open(out) as im:
        assert im.height == 120 and im.width == 80 + 12 + 100
    assert spec_review.side_by_side(None, tmp_path / "missing.png", tmp_path / "y.png") is None
