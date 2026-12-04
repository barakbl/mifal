"""Merging duplicate findings at a failed join (#252): same file, lines within 3, similar summary, different reviewers."""

from __future__ import annotations

from mifal.runtime import finding_merge as fm
from mifal.schemas import Finding, FindingCheck


def _it(reviewer: str, summary: str, severity: str = "blocking", file: str | None = "a.py", line: int | None = 3,
        ordinal: int = 0) -> fm.Item:
    return fm.Item(reviewer, f"01-{reviewer.lower()}", ordinal, Finding(severity=severity, summary=summary, file=file, line=line))


def test_same_problem_at_the_same_place_is_one_finding_with_both_names():
    out = fm.merge([
        _it("Code review", "The parser drops the last line of input"),
        _it("Security review", "Parser drops the last input line"),
    ])
    assert len(out) == 1
    assert out[0].finding.reviewers == ["Code review", "Security review"]
    assert out[0].members == [("01-code review", 0), ("01-security review", 0)]


def test_highest_severity_wins_and_its_text_is_kept():
    out = fm.merge([
        _it("Code review", "The parser drops the last line", severity="should_fix"),
        _it("Security review", "The parser drops the last line of input", severity="blocking", line=5),
    ])
    assert len(out) == 1 and out[0].finding.severity == "blocking"
    assert out[0].finding.summary == "The parser drops the last line of input"
    assert out[0].members[0] == ("01-security review", 0)


def test_different_problems_at_the_same_place_stay_apart():
    out = fm.merge([
        _it("Code review", "The parser drops the last line of input"),
        _it("Security review", "SQL built from user text allows injection"),
    ])
    assert len(out) == 2


def test_lines_more_than_three_apart_stay_apart():
    a, b = "The parser drops the last line of input", "The parser drops the last line of input"
    assert len(fm.merge([_it("A", a, line=3), _it("B", b, line=6)])) == 1
    assert len(fm.merge([_it("A", a, line=3), _it("B", b, line=7)])) == 2
    assert len(fm.merge([_it("A", a, line=3), _it("B", b, line=None)])) == 2


def test_other_files_stay_apart_and_paths_are_normalised():
    s = "The parser drops the last line of input"
    assert len(fm.merge([_it("A", s, file="a.py"), _it("B", s, file="b.py")])) == 2
    assert len(fm.merge([_it("A", s, file="./a.py"), _it("B", s, file="a.py")])) == 1


def test_one_reviewer_never_merges_with_itself():
    s = "The parser drops the last line of input"
    assert len(fm.merge([_it("A", s, ordinal=0), _it("A", s, ordinal=1)])) == 2


def test_findings_without_a_file_need_a_closer_summary():
    out = fm.merge([
        _it("A", "The change has no tests at all", file=None, line=None),
        _it("B", "The change has no tests at all.", file=None, line=None),
        _it("C", "The change has no test coverage for errors", file=None, line=None),
    ])
    assert [g.finding.reviewers for g in out] == [["A", "B"], ["C"]]


def test_blocking_comes_first_and_the_file_round_trips(tmp_path):
    out = fm.merge([_it("A", "Rename the helper", severity="should_fix"), _it("B", "Totally different crash", severity="blocking", file="z.py")])
    assert [g.finding.severity for g in out] == ["blocking", "should_fix"]
    out[0].finding.check = FindingCheck(status="not_confirmed", reason="guarded", looked_at=["z.py"])
    fm.save(tmp_path, out)
    back = fm.load(tmp_path)
    assert back is not None and back[0].finding.check.reason == "guarded"
    assert [fm.is_active(g) for g in back] == [False, True]
    assert fm.load(tmp_path / "missing") is None
