"""Colour rules and the pure formatters of `mifal board / triage / merged` (docs/cli.md)."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

from mifal import cli_style as cs


class Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_color_follows_no_color_force_color_and_tty():
    assert cs.use_color(Tty(), {}) is True
    assert cs.use_color(io.StringIO(), {}) is False  # not a terminal
    assert cs.use_color(Tty(), {"NO_COLOR": "1"}) is False
    assert cs.use_color(Tty(), {"NO_COLOR": ""}) is True  # an empty NO_COLOR does not count
    assert cs.use_color(Tty(), {"TERM": "dumb"}) is False
    assert cs.use_color(io.StringIO(), {"FORCE_COLOR": "1"}) is True
    assert cs.use_color(io.StringIO(), {"FORCE_COLOR": "1", "NO_COLOR": "1"}) is False


def test_style_wraps_only_when_color_is_on():
    assert cs.style("x", "red", bold=True, color=True) == "\033[31;1mx\033[0m"
    assert cs.style("x", "red", bold=True, color=False) == "x"


def test_ago_and_duration():
    now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
    assert cs.ago((now - timedelta(hours=3)).isoformat(), now) == "3h ago"
    assert cs.ago((now - timedelta(days=2)).isoformat().replace("+00:00", "Z"), now) == "2d ago"
    assert cs.ago(None) == "-" and cs.ago("junk") == "-"
    assert cs.duration(45_000) == "45s" and cs.duration(125_000) == "2m" and cs.duration(3_900_000) == "1h05m"


BOARD = {
    "columns": [{"id": "ready", "kind": "ready", "title": "Ready"}, {"id": "done", "kind": "done", "title": "Done"}],
    "cards": [
        {"number": 3, "title": "Fix it", "column": "ready", "run": {"status": "running"}},
        {"number": 4, "title": "Shipped", "column": "done"},
    ],
}


def test_format_board_plain_and_filtered():
    lines = cs.format_board(BOARD, color=False)
    assert lines == ["Ready (1)", "  #3 Fix it  [running]", "Done (1)", "  #4 Shipped"]
    assert cs.format_board(BOARD, color=False, column="done") == ["Done (1)", "  #4 Shipped"]
    assert cs.format_board(BOARD, color=False, column="nope") == ["No column matches 'nope'."]
    assert "\033[" in "".join(cs.format_board(BOARD, color=True))
    assert "\033[" not in "".join(cs.format_board(BOARD, color=False))


def test_format_triage_and_merged_and_workflows():
    listing = {
        "items": [
            {"number": 7, "title": "Crash", "arrived_at": "2020-01-01T00:00:00+00:00", "suggestion": {"board": "default", "confidence": 0.9}},
            {"number": 8, "title": "Other", "arrived_at": "2020-01-01T00:00:00+00:00", "suggestion": None},
        ],
        "recent": [{"number": 5, "title": "Old", "board": "default", "priority": "high", "triaged_at": "2020-01-01T00:00:00+00:00", "undo_available": True}],
    }
    out = cs.format_triage(listing, color=False)
    assert "-> default (90%)" in out[0] and "no suggestion" in out[1]
    recent = cs.format_triage(listing, color=False, recent=True)
    assert "default / high" in recent[0] and recent[0].endswith("undo")
    assert cs.format_triage({}, color=False) == ["Nothing to triage."]
    merged = cs.format_merged({"tickets": [{"number": 9, "title": "T", "pr": 12, "merged_at": None, "total_ms": 61_000, "repo": "o-r"}]}, color=False)
    assert "#9 T  PR #12  -  1m  o-r" == merged[0]
    assert cs.format_merged({}, color=False) == ["No merged tickets yet."]
    wf = cs.format_workflows([{"meta": {"id": "default", "name": "Default", "active_version": 2}, "counts": {"ready": 3, "backlog": 0}}], color=False)
    assert wf == ["default  v2  Default  (ready 3)"]


def test_control_characters_are_stripped_from_server_text():
    from mifal.cli_style import one_line

    assert one_line("a\x1b]52;c;x\x07 b\x9bc") == "a]52;c;x bc"


def test_triage_lines_name_the_repo_when_asked():
    from mifal.cli_style import format_triage

    listing = {"items": [{"number": 1, "title": "t", "repo": "o/r", "suggestion": None}]}
    assert "o/r" in format_triage(listing, color=False, show_repo=True)[0]
    assert "o/r" not in format_triage(listing, color=False)[0]


def test_format_board_shows_why_a_card_waits_for_review():
    board = {
        "columns": [{"id": "r", "kind": "review", "title": "Review"}],
        "cards": [{"number": 5, "title": "Wait", "column": "r", "merge_state": "needs_review", "merge_detail": "PR #9 was replaced by run 2: review before merging"}],
    }
    assert cs.format_board(board, color=False) == ["Review (1)", "  #5 Wait", "      PR #9 was replaced by run 2: review before merging"]
