"""Surprise me (#1147): two model calls per round, evidence that exists, what is skipped, Idea / Idea + run / Not this."""

from __future__ import annotations

import json

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session, select

from mifal import ideas, surprise, ticket_questions
from mifal.config import load_project
from mifal.db import IdeaRow, IssueRow, RunRow
from mifal.runtime.ports import AgentResult

S = f"{R}/surprise"


class Scripted:
    """The two Surprise me roles answer from a fixed payload; every call is recorded."""

    def __init__(self) -> None:
        self.calls: list = []
        self.cards: list[dict] = []
        self.verdicts: dict[str, dict] | None = None
        self.fail: str | None = None

    async def run(self, req, _on_trace):
        self.calls.append(req)
        if self.fail == req.role:
            return AgentResult(status="error", error="boom")
        if req.role == "surprise-proposer":
            return AgentResult(status="ok", structured={"cards": self.cards}, cost_usd=0.3)
        ids = [ln.split(":")[0].removeprefix("### Card ") for ln in req.prompt.splitlines() if ln.startswith("### Card ")]
        verdicts = self.verdicts if self.verdicts is not None else {
            i: {"id": i, "risk": "low", "risk_reason": "Read-only.", "good": ["Small"], "bad": ["Slips"], "ugly": ["Two sources"]} for i in ids
        }
        return AgentResult(status="ok", structured={"verdicts": list(verdicts.values())}, cost_usd=0.1)


def card(title: str, size: str = "small", **kw) -> dict:
    return {
        "title": title, "size": size, "problem": f"{title}: shoppers cannot tell.", "shape": "Read the date the feed sends. Show it on the card.",
        "board": kw.pop("board", "nowhere"), "evidence": kw.pop("evidence", [{"kind": "ticket", "ref": "88", "label": ""}]),
    }


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    (root / "README.md").write_text("hello\n")
    with app_client(load_project(root), web_dist) as c:
        with Session(ctx_of(c).engine) as s:
            s.add(IssueRow(number=88, title="Sold out items vanish", state="open"))
            s.commit()
        yield c


@pytest.fixture
def agents(client):
    a = Scripted()
    ctx_of(client).runtime.ports.agents = a  # type: ignore[misc]
    return a


def board(client) -> str:
    return ctx_of(client).runtime.active_workflows()[0].id


def three(agents, client) -> None:
    b = board(client)
    agents.cards = [
        card("Show a back in stock date", "small", board=b),
        card("Email me when it is back", "medium", board=b, evidence=[{"kind": "file", "ref": "README.md", "label": "readme"}]),
        card("Waitlist with auto reorder", "bold", board=b),
    ]


def suggest(client, **body):
    return client.post(f"{S}/suggest", json=body)


def test_nothing_runs_until_the_click(client, agents):
    three(agents, client)
    assert agents.calls == []
    assert client.get(f"{S}/estimate").json()["cost_usd"] == surprise.DEFAULT_ROUND_COST_USD
    assert agents.calls == []


def test_a_round_is_two_calls_and_the_critic_writes_the_risk(client, agents):
    three(agents, client)
    r = suggest(client, focus="something for onboarding")
    assert r.status_code == 200, r.text
    got = r.json()
    assert [c.role for c in agents.calls] == ["surprise-proposer", "surprise-critic"]
    assert "something for onboarding" in agents.calls[0].prompt
    assert [c["size"] for c in got["cards"]] == ["small", "medium", "bold"]
    assert [c["id"] for c in got["cards"]] == ["r1-1", "r1-2", "r1-3"]
    assert got["cards"][0]["risk"] == "low" and got["cards"][0]["ugly"] == ["Two sources"]
    assert got["cards"][0]["evidence"] == [{"kind": "ticket", "ref": "88", "label": "#88 Sold out items vanish"}]
    assert got["cost_usd"] == pytest.approx(0.4) and got["empty"] is False
    # the proposer's schema has no risk and no good/bad/ugly: only the critic writes them
    assert "risk" not in agents.calls[0].output_schema["properties"]["cards"]["items"]["properties"]
    assert "good" not in agents.calls[0].output_schema["properties"]["cards"]["items"]["properties"]
    assert client.get(f"{S}/estimate").json()["cost_usd"] == pytest.approx(0.4)


def test_invented_evidence_is_dropped_and_a_card_without_any_is_dropped(client, agents):
    b = board(client)
    agents.cards = [
        card("Has real and fake", board=b, evidence=[
            {"kind": "ticket", "ref": "999", "label": "ghost"}, {"kind": "file", "ref": "../etc/passwd"}, {"kind": "file", "ref": "/etc/passwd"},
            {"kind": "run", "ref": "88/9"}, {"kind": "note", "ref": "repos/x/y/nope"}, {"kind": "file", "ref": "README.md"},
        ]),
        card("All invented", "medium", board=b, evidence=[{"kind": "ticket", "ref": "999"}, {"kind": "file", "ref": "nope.py"}]),
    ]
    got = suggest(client).json()
    assert [c["title"] for c in got["cards"]] == ["Has real and fake"]
    assert [e["kind"] for e in got["cards"][0]["evidence"]] == ["file"]


def test_an_unknown_board_falls_back_to_the_first_active_one(client, agents):
    agents.cards = [card("One", board="made-up")]
    assert suggest(client).json()["cards"][0]["board"] == board(client)


def test_open_tickets_ideas_and_closed_ideas_are_skipped(client, agents):
    b = board(client)
    client.post(f"{R}/ideas", json={"text": "Email me when it is back in stock"})
    closed = client.post(f"{R}/ideas", json={"text": "Waitlist with auto reorder"}).json()["idea"]["id"]
    client.post(f"{R}/ideas/{closed}/close", json={"reason": "no"})
    agents.cards = [
        card("Sold out items vanish", board=b),  # an open ticket
        card("Email me when it is back in stock", "medium", board=b),  # an idea
        card("Waitlist with auto reorder", "bold", board=b),  # turned down
        card("Brand new thing to build", board=b),
    ]
    got = suggest(client).json()
    assert [c["title"] for c in got["cards"]] == ["Brand new thing to build"]


def test_nothing_new_is_an_empty_round_and_asks_no_critic(client, agents):
    agents.cards = [card("Sold out items vanish", board=board(client))]
    got = suggest(client).json()
    assert got["empty"] is True and got["cards"] == [] and got["note"]
    assert [c.role for c in agents.calls] == ["surprise-proposer"]


def test_3_more_never_repeats_the_cards_just_shown(client, agents):
    three(agents, client)
    first = suggest(client).json()
    agents.cards = [*agents.cards[:2], card("Another way in", "bold", board=board(client))]
    more = suggest(client, more=True).json()
    assert [c["title"] for c in more["cards"]] == ["Another way in"]
    assert more["round"] == first["round"] + 1 and more["cards"][0]["id"] == "r2-1"


def test_a_failing_model_is_502_and_stores_nothing(client, agents):
    three(agents, client)
    agents.fail = "surprise-critic"
    r = suggest(client)
    assert r.status_code == 502 and r.json()["detail"].startswith("error:") and "next:" in r.json()["detail"]
    assert not surprise.rounds_path(ctx_of(client).project).exists()
    assert client.post(f"{S}/cards/r1-1/take", json={}).status_code == 404


def test_a_card_without_a_verdict_is_dropped(client, agents):
    three(agents, client)
    agents.verdicts = {"r1-1": {"id": "r1-1", "risk": "high", "risk_reason": "Wide.", "good": ["a"], "bad": ["b"], "ugly": ["c"]}}
    got = suggest(client).json()
    assert [c["id"] for c in got["cards"]] == ["r1-1"] and got["cards"][0]["risk"] == "high"


def test_idea_keeps_a_spark_with_the_card_as_its_brief(client, agents):
    three(agents, client)
    suggest(client)
    r = client.post(f"{S}/cards/r1-1/take", json={})
    assert r.status_code == 200, r.text
    got = r.json()
    idea = got["idea"]
    assert got["state"] == "saved" and got["ticket"] is None
    assert idea["maturity"] == "spark" and idea["source_kind"] == "surprise" and idea["title"] == "Show a back in stock date"
    assert "## Problem" in idea["brief"] and "Risk low" in idea["brief"] and "#88" in idea["brief"]
    assert idea["total_cost_usd"] > 0
    assert client.post(f"{S}/cards/r1-1/take", json={}).status_code == 409
    assert client.post(f"{S}/cards/r1-1/reject", json={}).status_code == 409


def _post_failing(client, path: str, body: dict) -> None:
    """The request ends in an error (a 500 answer or the raised server error), never a 2xx."""
    try:
        r = client.post(path, json=body)
    except RuntimeError:
        return
    assert r.status_code >= 500


def _idea_count(client) -> int:
    with Session(ctx_of(client).engine) as s:
        return len(s.exec(select(IdeaRow)).all())


@pytest.mark.parametrize("step", ["save_brief", "close_idea"])
def test_a_failure_halfway_then_a_second_take_leaves_one_idea(client, agents, monkeypatch, step):
    three(agents, client)
    suggest(client)

    def boom(*a, **k):
        raise RuntimeError("db down")

    real = getattr(ideas, step)
    monkeypatch.setattr(ideas, step, boom)
    path, body = ("take", {}) if step == "save_brief" else ("reject", {"reason": "no"})
    _post_failing(client, f"{S}/cards/r1-1/{path}", body)
    assert _idea_count(client) == 1
    monkeypatch.setattr(ideas, step, real)
    assert client.post(f"{S}/cards/r1-1/take", json={}).status_code == 409
    assert client.post(f"{S}/cards/r1-1/reject", json={}).status_code == 409
    assert _idea_count(client) == 1


def test_not_this_saves_a_closed_idea_with_its_reason(client, agents):
    three(agents, client)
    suggest(client)
    r = client.post(f"{S}/cards/r1-3/reject", json={"reason": "we already tried this"})
    assert r.status_code == 200, r.text
    idea = r.json()["idea"]
    assert idea["maturity"] == "closed" and idea["closed_reason"] == "we already tried this" and idea["source_kind"] == "surprise"
    assert [i["id"] for i in client.get(f"{R}/ideas", params={"q": "waitlist", "include_closed": True}).json()["ideas"]] == [idea["id"]]
    again = suggest(client).json()  # a new round never proposes it again
    assert "Waitlist with auto reorder" not in [c["title"] for c in again["cards"]]


def test_an_unknown_card_is_404(client, agents):
    assert client.post(f"{S}/cards/r1-1/take", json={}).status_code == 404
    assert client.post(f"{S}/cards/r1-1/reject", json={}).status_code == 404


def gh(client):
    return ctx_of(client).runtime.ports.github


def test_idea_and_run_makes_the_ticket_on_the_board_and_starts_it(client, agents):
    three(agents, client)
    suggest(client)
    r = client.post(f"{S}/cards/r1-2/take", json={"run": True})
    assert r.status_code == 200, r.text
    got = r.json()
    num = got["ticket"]["number"]
    assert got["ticket"]["board"] == board(client) and got["state"] in ("running", "queued")
    assert got["idea"]["maturity"] == "in_work" and got["idea"]["ticket_number"] == num
    issue = next(i for i in gh(client)._state.issues if i.number == num)
    assert "## Acceptance criteria" in issue.body and "## Problem" in issue.body and f"Idea #{got['idea']['id']} in mifal" in issue.body
    with Session(ctx_of(client).engine) as s:
        row = s.get(IssueRow, num)
        assert row is not None and row.workflow_id == board(client)  # claimed for the board, not left in Triage


def test_idea_and_run_carries_open_questions_without_settling_them(client, agents):
    three(agents, client)
    suggest(client)
    # the idea is made by a first take (no run); its brief then gains an open question; take again with the idea id
    first = client.post(f"{S}/cards/r1-1/take", json={}).json()["idea"]
    brief = first["brief"] + "\n## Open questions\n- Which warehouse wins?\n"
    client.put(f"{R}/ideas/{first['id']}/brief", json={"text": brief})
    r = client.post(f"{S}/cards/r1-1/take", json={"run": True, "idea_id": first["id"]})
    assert r.status_code == 200, r.text
    body = next(i for i in gh(client)._state.issues if i.number == r.json()["ticket"]["number"]).body
    parsed = {t.text: t for t in ticket_questions.parse(body)}
    assert parsed["Which warehouse wins?"].state == "open"
    assert "Which warehouse wins?" in body.split("## Open questions")[1]


def test_queued_when_the_board_is_at_its_run_limit(client, agents, monkeypatch):
    three(agents, client)
    suggest(client)
    rt = ctx_of(client).runtime
    monkeypatch.setattr(rt.slots, "free", lambda: 0)
    monkeypatch.setattr(rt.index, "latest_for_issue", lambda n: None)
    got = client.post(f"{S}/cards/r1-1/take", json={"run": True}).json()
    assert got["state"] == "queued"


def test_a_github_failure_keeps_the_spark_and_try_again_works(client, agents, monkeypatch):
    three(agents, client)
    suggest(client)
    real = gh(client).create_issue
    from mifal.runtime.ports import GitHubError

    def boom(*_a, **_k):
        raise GitHubError("rate limited")

    monkeypatch.setattr(gh(client), "create_issue", boom)
    r = client.post(f"{S}/cards/r1-1/take", json={"run": True})
    assert r.status_code == 502 and r.json()["reason"] == "github_failed" and "next:" in r.json()["detail"]
    n = r.json()["idea_id"]
    assert client.get(f"{R}/ideas/{n}").json()["maturity"] == "spark"
    assert client.post(f"{S}/cards/r1-1/take", json={"run": True}).status_code == 409  # a double click without the idea id
    monkeypatch.setattr(gh(client), "create_issue", real)
    again = client.post(f"{S}/cards/r1-1/take", json={"run": True, "idea_id": n})
    assert again.status_code == 200, again.text
    assert again.json()["idea"]["id"] == n and again.json()["idea"]["maturity"] == "in_work"
    assert client.post(f"{S}/cards/r1-1/take", json={"run": True, "idea_id": n}).status_code == 409


def test_board_cost_is_the_median_of_the_boards_succeeded_runs(client, agents):
    b = board(client)
    with Session(ctx_of(client).engine) as s:
        for i, cost in enumerate([2.0, 4.0, 6.0, 9.0], 1):
            s.add(RunRow(ticket=str(200 + i), seq=1, kind="issue", status="succeeded", issue_number=200 + i, workflow_id=b, duration_ms=10, cost_usd=cost, created_at="2026-01-01"))
        s.add(RunRow(ticket="300", seq=1, kind="issue", status="succeeded", issue_number=300, workflow_id="other", duration_ms=10, cost_usd=99.0, created_at="2026-01-01"))
        s.commit()
    est = client.get(f"{S}/estimate").json()
    assert {x["id"]: x["median_cost_usd"] for x in est["boards"]}[b] == 5.0
    three(agents, client)
    assert suggest(client).json()["cards"][0]["board_cost_usd"] == 5.0


def test_a_second_round_at_once_is_409(client, agents):
    import asyncio

    from mifal.api import surprise_routes

    three(agents, client)
    lock = asyncio.Lock()
    surprise_routes._round_locks[str(ctx_of(client).project.root)] = lock
    client.portal.call(lock.acquire)
    try:
        assert suggest(client).status_code == 409
    finally:
        lock.release()
        surprise_routes._round_locks.clear()


def test_the_rounds_file_keeps_the_last_ten(client, agents):
    project = ctx_of(client).project
    for n in range(12):
        surprise.store_round(project, "", [], 0.1)
    rounds = json.loads(surprise.rounds_path(project).read_text())["rounds"]
    assert [r["round"] for r in rounds] == list(range(3, 13))


@pytest.mark.parametrize("a,b,same", [
    ("Show a back in stock date", "Show back in stock date", True),
    ("Email me when it is back", "Waitlist with auto reorder", False),
])
def test_same_feature(a, b, same):
    assert surprise.same_feature(a, b) is same


# -- the CLI ------------------------------------------------------------------------------------------


def _cli(monkeypatch, replies: dict):
    """`mifal idea …` against a fake client: `replies[(method, path)]` is a body or an ApiError to raise."""
    from cli_helpers import runner

    from mifal import cli, issue_client as ic

    class Fake:
        base = "http://x"

        def _url(self, path):
            return f"http://x/api/repos/r{path}"

        def get(self, path):
            return self.post(path)

        def post(self, path, body=None):
            r = replies[path]
            if isinstance(r, Exception):
                raise r
            return r

    monkeypatch.setattr(cli, "_issue_client", lambda *a, **k: Fake())
    return runner, cli.app, ic


def test_cli_take_refusals_are_one_error_line_with_exit_5_and_404_is_exit_4(monkeypatch):
    from mifal import issue_client as ic

    runner, app, _ = _cli(monkeypatch, {
        "/surprise/cards/r1-1/take": ic.ApiError(409, "error: card r1-1 was already used (idea #7). next: mifal idea show 7", "already_taken"),
        "/surprise/cards/r9-9/take": ic.ApiError(404, "error: no card r9-9. next: click Surprise me for a new round", "not_found"),
    })
    used = runner.invoke(app, ["idea", "take", "r1-1", "--json"])
    assert used.exit_code == 5, used.output
    assert json.loads(used.stdout)["error"]["code"] == "already_taken" and json.loads(used.stdout)["error"]["next"] == "mifal idea show 7"
    assert runner.invoke(app, ["idea", "take", "r9-9"]).exit_code == 4


def test_cli_dry_run_and_text_output(monkeypatch):
    runner, app, _ = _cli(monkeypatch, {
        "/surprise/estimate": {"cost_usd": 0.5, "boards": []},
        "/surprise/suggest": {"round": 0, "cost_usd": 0.2, "empty": True, "note": "Nothing new to suggest.", "cards": []},
        "/surprise/cards/r1-1/take": {"idea": {"id": 7, "title": "T", "maturity": "in_work"}, "ticket": {"number": 123, "url": "", "board": "dev"}, "state": "queued", "warning": ""},
    })
    dry = runner.invoke(app, ["idea", "suggest", "--dry-run"])
    assert dry.exit_code == 0 and "$0.50" in dry.output and "nothing is called" in dry.output
    assert "Nothing new" in runner.invoke(app, ["idea", "suggest"]).output
    ran = runner.invoke(app, ["idea", "take", "r1-1", "--run"])
    assert ran.exit_code == 0 and "In work -> #123 on dev (queued)" in ran.output
    assert "POST" in runner.invoke(app, ["idea", "take", "r1-1", "--run", "--dry-run"]).output
