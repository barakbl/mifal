"""#1215: the merged ticket that caused a bug: free candidates from git, the paid guess behind the Challenger budget,
the owner's answer and the automatic ones. A fixed `now`, a real git fixture with fixed commit dates, no sleeps."""

from __future__ import annotations

import asyncio
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal import base_red, challenge_budget as cb, features, regression, triage
from mifal import challenges as ch
from mifal.db import CausedByEventRow, ChallengeSpendRow, IssueRow, RegressionRow, TriageRow
from mifal.home import Home, home_dir
from mifal.runtime.ports import AgentRequest, AgentResult

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
BUG = 900
CAP = 25.0

APP = "".join(f"line {i}\n" for i in range(1, 21))


def _git(root: Path, *args: str, when: datetime | None = None) -> None:
    env = {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T",
           "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(root)}
    if when is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when.isoformat()
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


def _commit(root: Path, files: dict[str, str], message: str, when: datetime) -> str:
    for name, text in files.items():
        (root / name).write_text(text)
    _git(root, "add", "-A")
    _git(root, "commit", "-m", message, when=when)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


class Counting:
    """Wraps an agent runner: counts the calls, can fail on request."""

    def __init__(self, inner, fail: bool = False, bad: bool = False) -> None:
        self.inner, self.fail, self.bad, self.requests = inner, fail, bad, []

    async def run(self, req: AgentRequest, sink) -> AgentResult:
        self.requests.append(req)
        if self.fail:
            raise RuntimeError("agent down")
        res = await self.inner.run(req, sink)
        res.cost_usd = 0.02
        if self.bad:
            res.structured = {"ticket": 999, "why": "not a candidate"}
        return res


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")


def _bug(h: Harness, body: str, number: int = BUG, **kw) -> None:
    with Session(h.engine) as s:
        s.merge(IssueRow(number=number, title="It crashes", body=body, labels_json='["bug"]', **kw))
        s.commit()


def _merged_pr(h: Harness, ticket: int) -> int:
    pr = h.gh.create_pr(f"mifal/issue-{ticket}", "main", f"ticket {ticket}", "")
    h.gh.merge_pr(pr.number)
    return pr.number


def _fixture(tmp_path) -> tuple[Harness, int]:
    """Ticket 3 (PR n) wrote app.py in the last week; the bug names app.py:11."""
    h = Harness(tmp_path)
    pr = _merged_pr(h, 3)
    _commit(h.root, {"app.py": APP}, f"mifal(#3): add the app (#{pr})", NOW - timedelta(days=4))
    _git(h.root, "push", "origin", "main")
    return h, pr


def _row(h: Harness, number: int = BUG) -> IssueRow:
    with Session(h.engine) as s:
        return s.get(IssueRow, number)  # type: ignore[return-value]


def _events(h: Harness) -> list[CausedByEventRow]:
    with Session(h.engine) as s:
        return list(s.exec(select(CausedByEventRow).order_by(CausedByEventRow.id)).all())


def test_mentions_read_lines_ranges_and_stack_frames():
    text = 'Crash in src/app.py:11 and lib/x.ts:4-6\n  File "/srv/y.py", line 9, in f\n  at web/z.tsx:12:3 plus README.md'
    got = regression.mentions(text)
    assert ("src/app.py", 11, 11) in got and ("lib/x.ts", 4, 6) in got
    assert ("/srv/y.py", 9, 9) in got and ("web/z.tsx", 12, 12) in got and ("README.md", None, None) in got


def test_the_bug_names_lines_a_merged_ticket_changed_and_the_fake_guess_names_it(tmp_path, on):
    h, pr = _fixture(tmp_path)
    _bug(h, "It fails at app.py:11 when started.")
    cands = regression.candidates(h.engine, h.ports, BUG, NOW)
    assert [c["ticket"] for c in cands] == [3]
    assert cands[0]["pr"] == pr and cands[0]["files"] == ["app.py"] and "app.py:11" in cands[0]["reason"]
    agents = h.ports.agents = Counting(h.agents)
    out = asyncio.run(regression.guess(h.rt, BUG, NOW))
    assert out["guess"]["ticket"] == 3 and len(agents.requests) == 1
    req = agents.requests[0]
    assert req.max_budget_usd == 0.05 and req.model == regression.MODEL and req.tools == []
    data = regression.stored(h.engine, BUG)
    assert data["guess"]["ticket"] == 3 and data["guess"]["why"].startswith("Fake") and data["blocked"] is None
    assert _row(h).caused_by is None  # the owner still has to confirm
    with Session(h.engine) as s:
        spend = s.exec(select(ChallengeSpendRow)).all()
    assert [(r.kind, r.status, r.amount) for r in spend] == [("guess", "booked", 0.02)]
    assert [e.kind for e in _events(h)] == ["guessed"]


def test_old_commits_and_the_bug_itself_are_not_candidates(tmp_path, on):
    h = Harness(tmp_path)
    pr = _merged_pr(h, 3)
    _commit(h.root, {"old.py": APP}, f"mifal(#3): old (#{pr})", NOW - timedelta(days=40))
    self_pr = _merged_pr(h, BUG)
    _commit(h.root, {"new.py": APP}, f"mifal(#{BUG}): self (#{self_pr})", NOW - timedelta(days=1))
    _bug(h, "old.py:3 and new.py:3 and nothing.py:1")
    assert regression.candidates(h.engine, h.ports, BUG, NOW) == []
    assert [c["ticket"] for c in regression.candidates(h.engine, h.ports, BUG, NOW - timedelta(days=39))] == [3]


def test_a_file_with_no_line_lists_the_commits_that_touched_it(tmp_path, on):
    h, _ = _fixture(tmp_path)
    pr2 = _merged_pr(h, 4)
    _commit(h.root, {"app.py": APP + "more\n"}, f"mifal(#4): extend (#{pr2})", NOW - timedelta(days=2))
    _bug(h, "Something in app.py is wrong")
    assert [c["ticket"] for c in regression.candidates(h.engine, h.ports, BUG, NOW)] == [4, 3]  # newest first


def test_a_candidate_says_when_its_commit_landed(tmp_path, on):
    """#1312 D25: the Triage card shows the PR and its merge date."""
    h, _ = _fixture(tmp_path)
    pr2 = _merged_pr(h, 4)
    at = NOW - timedelta(days=2)
    _commit(h.root, {"app.py": APP + "more\n"}, f"mifal(#4): extend (#{pr2})", at)
    _bug(h, "Something in app.py is wrong")
    first = regression.candidates(h.engine, h.ports, BUG, NOW)[0]
    assert first["ticket"] == 4 and datetime.fromisoformat(first["merged_at"]) == at.replace(microsecond=0)


def test_at_the_cap_no_agent_is_called_and_the_candidates_are_stored(tmp_path, on):
    h, _ = _fixture(tmp_path)
    _bug(h, "app.py:11")
    cb.reserve(h.engine, "other", CAP, CAP, NOW, home=Home(home_dir()))
    agents = h.ports.agents = Counting(h.agents)
    out = asyncio.run(regression.guess(h.rt, BUG, NOW))
    assert agents.requests == [] and out["guess"] is None and [c["ticket"] for c in out["candidates"]] == [3]
    data = regression.stored(h.engine, BUG)
    assert data["guess"] is None and [c["ticket"] for c in data["candidates"]] == [3]
    assert data["blocked"].startswith("error: the Challenger's weekly cap is used up")


def test_a_failed_agent_call_releases_the_hold_and_keeps_the_candidates(tmp_path, on):
    h, _ = _fixture(tmp_path)
    _bug(h, "app.py:11")
    h.ports.agents = Counting(h.agents, fail=True)
    out = asyncio.run(regression.guess(h.rt, BUG, NOW))
    assert out["guess"] is None and [c["ticket"] for c in out["candidates"]] == [3]
    with Session(h.engine) as s:
        assert [r.status for r in s.exec(select(ChallengeSpendRow)).all()] == ["released"]
    assert cb.spent(h.engine, NOW) == 0


def test_an_answer_that_is_not_a_candidate_is_dropped():
    cands = [{"ticket": 3}]
    assert regression.parse_guess({"ticket": 3, "why": " ok  fine "}, cands) == {"ticket": 3, "why": "ok fine"}
    assert regression.parse_guess({"ticket": 99, "why": "x"}, cands) is None
    assert regression.parse_guess({"ticket": True, "why": "x"}, [{"ticket": 1}]) is None
    assert regression.parse_guess("nope", cands) is None


def test_with_the_toggle_off_nothing_runs(tmp_path):
    h, _ = _fixture(tmp_path)
    _bug(h, "app.py:11")
    agents = h.ports.agents = Counting(h.agents)
    assert asyncio.run(regression.guess(h.rt, BUG, NOW)) is None
    assert agents.requests == [] and regression.stored(h.engine, BUG) is None and _events(h) == []
    assert regression.set_auto(h.engine, BUG, 3, "x", NOW) is False and _row(h).caused_by is None
    assert asyncio.run(regression.scan_reverts(h.rt, "main", NOW)) == 0


def test_the_owner_confirms_changes_and_says_not_a_regression(tmp_path, on):
    h, _ = _fixture(tmp_path)
    _bug(h, "app.py:11")
    with Session(h.engine) as s:
        s.merge(IssueRow(number=7, title="Seven", state="closed"))
        s.merge(IssueRow(number=8, title="Eight", state="open"))
        s.commit()
    with pytest.raises(ch.ChallengeError) as no_guess:
        regression.confirm(h.engine, BUG, NOW, "owner")
    assert no_guess.value.status == 409 and "next:" in no_guess.value.message
    h.ports.agents = Counting(h.agents)
    asyncio.run(regression.guess(h.rt, BUG, NOW))
    assert regression.confirm(h.engine, BUG, NOW, "owner") == {"number": BUG, "caused_by": 3, "source": "owner"}
    assert (_row(h).caused_by, _row(h).caused_by_source) == (3, "owner")
    for bad in (8, BUG, 0, 55):  # open, itself, nothing, unknown
        with pytest.raises(ch.ChallengeError) as err:
            regression.change(h.engine, BUG, bad, NOW, "owner")
        assert err.value.status == 422
    regression.change(h.engine, BUG, 7, NOW, "owner")
    assert (_row(h).caused_by, _row(h).caused_by_source) == (7, "owner")
    regression.not_regression(h.engine, BUG, NOW, "owner")
    assert (_row(h).caused_by, _row(h).caused_by_source) == (0, "owner")
    assert [(e.kind, e.caused_by, e.source) for e in _events(h)] == [
        ("guessed", 3, None), ("confirmed", 3, "owner"), ("changed", 7, "owner"), ("not_regression", 0, "owner")]


def test_an_automatic_answer_never_replaces_the_owner_but_the_owner_replaces_it(tmp_path, on):
    h, _ = _fixture(tmp_path)
    _bug(h, "x")
    home = Home(home_dir())
    assert regression.set_auto(h.engine, BUG, 3, "why", NOW, home=home) is True
    assert regression.set_auto(h.engine, BUG, 3, "why", NOW, home=home) is False  # nothing new: no second event
    with Session(h.engine) as s:
        s.merge(IssueRow(number=7, title="Seven", state="closed"))
        s.commit()
    regression.change(h.engine, BUG, 7, NOW, "owner")
    assert regression.set_auto(h.engine, BUG, 3, "why", NOW, home=home) is False
    assert (_row(h).caused_by, _row(h).caused_by_source) == (7, "owner")
    assert [e.kind for e in _events(h)] == ["auto", "changed"]


def test_a_revert_commit_stores_the_cause_with_source_auto(tmp_path, on):
    h, pr = _fixture(tmp_path)
    fix_pr = _merged_pr(h, 8)  # ticket 8's PR reverts PR `pr` of ticket 3
    _commit(h.root, {"app.py": APP.replace("line 11", "line eleven")}, f'Revert "mifal(#3): add the app (#{pr})" (#{fix_pr})',
            NOW - timedelta(days=1))
    _git(h.root, "push", "origin", "main")
    _bug(h, "it broke", number=8, state="closed")
    assert asyncio.run(regression.scan_reverts(h.rt, "main", NOW)) == 1
    row = _row(h, 8)
    assert (row.caused_by, row.caused_by_source) == (3, "auto")
    ev = _events(h)
    assert [(e.issue, e.kind, e.who, e.caused_by, e.source) for e in ev] == [(8, "auto", "rule", 3, "auto")]
    assert asyncio.run(regression.scan_reverts(h.rt, "main", NOW)) == 0  # idempotent


def test_a_red_main_is_traced_to_the_ticket_of_the_pr_that_made_it(tmp_path, on):
    h = Harness(tmp_path)
    pr = _merged_pr(h, 3)
    sha = h.gh.get_pr(pr).merge_commit_sha
    _bug(h, "main is red", number=BUG)
    assert asyncio.run(base_red._trace_cause(h.engine, h.gh, h.rt, BUG, sha)) is None
    assert (_row(h).caused_by, _row(h).caused_by_source) == (3, "auto")
    assert asyncio.run(regression.auto_from_red(h.engine, h.gh, BUG, "0" * 40, NOW, home=Home(home_dir()))) is False


def _triage_harness(tmp_path) -> Harness:
    h = Harness(tmp_path)
    h.add_workflow("docs", trigger="mifal:docs-ready")
    return h


def _triage(tmp_path, labels: list[str]) -> list[int]:
    seen: list[int] = []

    async def main():
        h = _triage_harness(tmp_path)
        h.rt.triage_clock = lambda: NOW

        async def fake_guess(rt, number, now=None):
            seen.append(number)

        regression_guess, regression.guess = regression.guess, fake_guess
        try:
            await h.rt.start()
            try:
                await h.rt.sync_now()
                n = h.gh.add_issue("Docs are wrong", body="", labels=()).number
                await h.run_to_idle()
                await triage.triage_one(h.rt, n, "docs", "normal", labels)
                await h.run_to_idle()
            finally:
                await h.rt.stop()
        finally:
            regression.guess = regression_guess

    asyncio.run(main())
    return seen


def test_triage_with_a_bug_label_spawns_the_guess_and_other_labels_do_not(tmp_path, on):
    assert len(_triage(tmp_path / "a", ["Bug"])) == 1
    assert _triage(tmp_path / "b", ["area: web"]) == []


def test_a_second_guess_for_the_same_bug_calls_no_agent_and_adds_no_ledger_row(tmp_path, on):
    h, _ = _fixture(tmp_path)
    _bug(h, "app.py:11")
    agents = h.ports.agents = Counting(h.agents)
    first = asyncio.run(regression.guess(h.rt, BUG, NOW))
    second = asyncio.run(regression.guess(h.rt, BUG, NOW))
    assert first["guess"]["ticket"] == 3 and second["guess"] == regression.stored(h.engine, BUG)["guess"]
    assert len(agents.requests) == 1
    with Session(h.engine) as s:
        assert len(s.exec(select(ChallengeSpendRow)).all()) == 1


def test_a_booked_guess_that_was_not_stored_is_not_asked_again_for_free(tmp_path, on):
    h, _ = _fixture(tmp_path)
    _bug(h, "app.py:11")
    agents = h.ports.agents = Counting(h.agents, bad=True)
    first = asyncio.run(regression.guess(h.rt, BUG, NOW))
    second = asyncio.run(regression.guess(h.rt, BUG, NOW))
    assert first["guess"] is None and second["guess"] is None
    assert len(agents.requests) == 1
    with Session(h.engine) as s:
        assert [r.status for r in s.exec(select(ChallengeSpendRow)).all()] == ["booked"]


def test_mentions_are_bounded_in_text_and_count():
    many = " ".join(f"f{i}.py" for i in range(500))
    assert len(regression.mentions(many)) == regression.MAX_MENTIONS
    assert regression.mentions("x" * 100_000) == []
    assert regression.mentions("a" * regression.MAX_TEXT + " late.py") == []
