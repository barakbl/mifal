"""#1303: a long design ticket reaches the agents with its Layout, requirements and decisions; what is left out is named."""

from __future__ import annotations

from mifal.runtime.brief import _ISSUE_BODY_CAP, cap_ticket


def long_ticket(links: int = 150) -> str:
    rows = "\n".join(
        f"- Screen {i} · state {i}: [desktop](docs/design/1-x/screenshots/desktop-light/screen-{i}--state-{i}.webp) · "
        f"[phone](docs/design/1-x/screenshots/phone-light/screen-{i}--state-{i}.webp)" for i in range(links)
    )
    return (
        "## Goal\n\nBuild it.\n\n## Acceptance criteria\n\n- [ ] It works [R1]\n\n"
        f"## Screens and states\n\n{rows}\n\n"
        "## Layout\n\n### Ideas\n\n- Surface: page\n- Desktop: five columns\n\n"
        "## Requirements\n\n- R1 Drag notes\n\n## Out of scope\n\n" + "- filler line to make it long\n" * 150
        + "\n## Decisions\n\n- d1 sticky notes\n"
    )


def test_a_body_that_fits_is_returned_as_it_is():
    assert cap_ticket("## Goal\n\nSmall.\n", _ISSUE_BODY_CAP) == "## Goal\n\nSmall."


def test_a_14_kb_ticket_keeps_its_layout_requirements_and_decisions_and_names_what_it_lost():
    body = long_ticket()
    assert len(body.encode()) > 14 * 1024 - 2000 and len(body.encode()) > _ISSUE_BODY_CAP
    out = cap_ticket(body, _ISSUE_BODY_CAP)
    for kept in ("## Layout", "- Desktop: five columns", "## Requirements", "R1 Drag notes", "## Decisions", "d1 sticky notes", "## Acceptance criteria"):
        assert kept in out
    assert len(out.encode()) <= _ISSUE_BODY_CAP + 400
    assert "Left out to fit the limit" in out and "picture links" in out


def test_when_the_kept_sections_alone_are_too_long_the_cut_is_announced():
    out = cap_ticket("## Layout\n\n" + "x" * 5000, 1024)
    assert "split the ticket" in out


def test_finish_warns_about_a_ticket_over_what_the_agents_read_and_the_limits_agree():
    from types import SimpleNamespace

    from mifal.design_finish import TICKET_READ_LIMIT, oversize_problems

    assert TICKET_READ_LIMIT == _ISSUE_BODY_CAP
    big = SimpleNamespace(key="t1", body=long_ticket())
    small = SimpleNamespace(key="t2", body="## Goal\n\nx\n")
    got = oversize_problems([big, small])
    assert len(got) == 1 and got[0].startswith("t1:") and "split it" in got[0]
