"""The AI tools of an idea (#1145): Grill me, Review, Chat, Ask. Nothing runs by itself; every call reports its cost."""

from __future__ import annotations

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session, select

from mifal.config import load_project
from mifal.db import IdeaLinkRow, IssueRow
from mifal.runtime.ports import AgentResult


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


class Spy:
    """Wraps the fake agent: counts the calls and can fail the next one."""

    def __init__(self, inner) -> None:
        self.inner, self.seen, self.fail = inner, [], False

    async def run(self, req, on_trace):
        self.seen.append(req)
        if self.fail:
            return AgentResult(status="error", error="boom", cost_usd=0.02)
        return await self.inner.run(req, on_trace)


@pytest.fixture
def spy(client) -> Spy:
    ports = ctx_of(client).runtime.ports
    ports.agents = Spy(ports.agents)
    return ports.agents


def add(c, text="Offline mode") -> int:
    r = c.post(f"{R}/ideas", json={"text": text})
    assert r.status_code == 201, r.text
    return r.json()["idea"]["id"]


def url(n: int, tail: str = "") -> str:
    return f"{R}/ideas/{n}{tail}"


def idea(c, n: int) -> dict:
    return c.get(url(n)).json()


def test_nothing_runs_without_a_click(client, spy):
    n = add(client)
    client.get(url(n))
    client.patch(url(n), json={"maturity": "shaping"})
    client.post(url(n, "/notes"), json={"text": "a note"})
    client.get(url(n, "/chat"))
    client.get(url(n, "/review"))
    client.get(f"{R}/ideas/ai/estimates")
    assert spy.seen == []
    assert idea(client, n)["total_cost_usd"] == 0


def test_estimates_are_listed_for_every_click(client):
    est = client.get(f"{R}/ideas/ai/estimates").json()
    assert est["grill_quick"] < est["grill_normal"] < est["grill_deep"]
    assert est["review"] > 0 and est["chat"] > 0 and est["ask"] > 0


def test_grill_depth_sets_the_rounds(client, spy):
    n = add(client)
    quick = client.post(url(n, "/grill/questions"), json={"depth": "quick"}).json()
    assert len(quick["questions"]) == 5 and quick["done"] and quick["cost_usd"] > 0
    first = client.post(url(n, "/grill/questions"), json={"depth": "normal"}).json()
    assert first["round"] == 1 and not first["done"]
    rounds = [{"questions": first["questions"], "answers": []}]
    second = client.post(url(n, "/grill/questions"), json={"depth": "normal", "rounds": rounds}).json()
    assert second["round"] == 2 and second["done"] and second["reason"] == "cap"
    deep = client.post(url(n, "/grill/questions"), json={"depth": "deep", "rounds": rounds}).json()
    assert deep["round"] == 2 and deep["reason"] != "cap"  # deep is not capped at two rounds


def test_grill_finish_writes_a_brief_version_and_adds_the_cost(client, spy):
    n = add(client)
    q = client.post(url(n, "/grill/questions"), json={"depth": "quick"}).json()
    answers = [{"question": q["questions"][0]["text"], "answer": "Keep it simple", "pick": "recommended"}]
    res = client.post(url(n, "/grill/finish"), json={"depth": "quick", "answers": answers, "base_version": 0})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["brief_version"] == 1 and body["changes"] and body["cost_usd"] > 0
    got = idea(client, n)
    assert got["brief"].startswith("## Problem") and got["brief_versions"] == 1
    versions = client.get(url(n, "/brief/versions")).json()["versions"]
    assert versions[-1]["by"] == "grill"
    assert got["total_cost_usd"] >= 0.02 and set(got["cost_by_kind"]) == {"grill"}


def test_grill_finish_refuses_a_brief_that_changed(client, spy):
    n = add(client)
    client.put(url(n, "/brief"), json={"text": "## Problem\nMine"})
    res = client.post(url(n, "/grill/finish"), json={"answers": [], "base_version": 0})
    assert res.status_code == 409 and "next:" in res.json()["detail"]
    assert idea(client, n)["brief"] == "## Problem\nMine"


def test_a_failed_call_is_a_502_with_next_and_costs_once(client, spy):
    n = add(client)
    spy.fail = True
    res = client.post(url(n, "/review"))
    assert res.status_code == 502
    detail = res.json()["detail"]
    assert detail.startswith("error:") and "next:" in detail
    assert idea(client, n)["total_cost_usd"] == pytest.approx(0.02)
    spy.fail = False
    assert client.post(url(n, "/review")).status_code == 200


def seed_tickets(client) -> None:
    with Session(ctx_of(client).engine) as s:
        s.add(IssueRow(number=7, title="Offline sync", state="open"))
        s.commit()


def test_review_drops_unknown_targets_and_apply_adds_only_the_checked(client, spy):
    seed_tickets(client)
    other = add(client, "Offline cache")
    n = add(client)
    client.put(url(n, "/brief"), json={"text": "## Problem\nOne\n\n## Risks\nOld risk"})
    res = client.post(url(n, "/review"))
    assert res.status_code == 200, res.text
    r = res.json()
    assert r["value"]["level"] == "high" and r["cost_usd"] > 0
    targets = [(f["target"]["kind"], f["target"]["ref"]) for f in r["findings"] if f["target"]]
    assert ("ticket", "7") in targets and ("idea", str(other)) in targets and ("ticket", "99999") not in targets
    assert client.get(url(n, "/review")).json()["findings"] == r["findings"]
    gap = next(f for f in r["findings"] if f["kind"] == "missing")
    applied = client.post(url(n, "/review/apply"), json={"finding_ids": [gap["id"]]}).json()
    assert applied["applied_version"] == 2 and applied["applied_ids"] == [gap["id"]]
    brief = idea(client, n)["brief"]
    assert gap["title"] in brief and "Old risk" in brief
    assert r["findings"][0]["title"] not in brief
    versions = client.get(url(n, "/brief/versions")).json()["versions"]
    assert versions[-1]["by"] == "review"


def test_applying_the_same_findings_twice_changes_nothing_and_a_new_one_adds_only_itself(client, spy):
    seed_tickets(client)
    add(client, "Offline cache")
    n = add(client)
    client.put(url(n, "/brief"), json={"text": "## Problem\nOne\n\n## Risks\nOld risk"})
    findings = client.post(url(n, "/review")).json()["findings"]
    one, two = [f for f in findings if f["kind"] in ("missing", "overlap", "code")][:2]
    first = client.post(url(n, "/review/apply"), json={"finding_ids": [one["id"]]}).json()
    brief, versions = idea(client, n)["brief"], client.get(url(n, "/brief/versions")).json()["versions"]
    again = client.post(url(n, "/review/apply"), json={"finding_ids": [one["id"]]})
    assert again.status_code == 200
    assert again.json() == first and again.json()["applied_ids"] == [one["id"]]
    assert idea(client, n)["brief"] == brief
    assert client.get(url(n, "/brief/versions")).json()["versions"] == versions
    more = client.post(url(n, "/review/apply"), json={"finding_ids": [one["id"], two["id"]]}).json()
    assert more["applied_ids"] == [one["id"], two["id"]]
    after = idea(client, n)["brief"]
    assert after.count(one["title"]) == brief.count(one["title"]) and two["title"] in after
    assert len(client.get(url(n, "/brief/versions")).json()["versions"]) == len(versions) + 1


def test_review_apply_refuses_an_unknown_finding(client, spy):
    n = add(client)
    client.post(url(n, "/review"))
    assert client.post(url(n, "/review/apply"), json={"finding_ids": ["nope"]}).status_code == 422
    assert client.post(url(n, "/review/apply"), json={"finding_ids": []}).status_code == 422


def test_linking_an_overlap_uses_the_existing_link_route(client, spy):
    other = add(client, "Offline cache")
    n = add(client)
    f = next(f for f in client.post(url(n, "/review")).json()["findings"] if f["target"] and f["target"]["kind"] == "idea")
    link = client.post(url(n, "/links"), json={"kind": "idea", "target": f["target"]["ref"]})
    assert link.status_code == 201
    with Session(ctx_of(client).engine) as s:
        assert [ln.target for ln in s.exec(select(IdeaLinkRow)).all()] == [str(other)]


def test_a_chat_edit_stays_a_proposal_until_accepted(client, spy):
    n = add(client)
    client.put(url(n, "/brief"), json={"text": "## Problem\nOld problem"})
    state = client.post(url(n, "/chat"), json={"text": "What is the smallest version?"}).json()
    assert [m["role"] for m in state["messages"]] == ["user", "assistant"] and state["messages"][1]["cost_usd"] > 0
    assert state["messages"][1]["proposal"] is None
    state = client.post(url(n, "/chat"), json={"text": "Please rewrite the problem"}).json()
    prop = state["messages"][-1]["proposal"]
    assert prop["state"] == "pending" and prop["before"] == "Old problem"
    assert idea(client, n)["brief"] == "## Problem\nOld problem" and idea(client, n)["brief_versions"] == 1
    assert all(t not in ("Read", "Write", "Edit") or t == "Read" for t in spy.seen[-1].tools)
    done = client.post(url(n, f"/chat/proposals/{prop['id']}/accept")).json()
    assert done["messages"][-1]["proposal"]["state"] == "accepted" and done["messages"][-1]["proposal"]["version"] == 2
    assert idea(client, n)["brief"].startswith("## Problem\nOwners lose track")
    assert client.post(url(n, f"/chat/proposals/{prop['id']}/accept")).status_code == 409


def test_reject_leaves_the_brief_and_accept_refuses_a_changed_section(client, spy):
    n = add(client)
    client.put(url(n, "/brief"), json={"text": "## Problem\nOld"})
    first = client.post(url(n, "/chat"), json={"text": "propose something"}).json()["messages"][-1]["proposal"]
    rejected = client.post(url(n, f"/chat/proposals/{first['id']}/reject")).json()
    assert rejected["messages"][-1]["proposal"]["state"] == "rejected" and idea(client, n)["brief"] == "## Problem\nOld"
    second = client.post(url(n, "/chat"), json={"text": "propose again"}).json()["messages"][-1]["proposal"]
    client.put(url(n, "/brief"), json={"text": "## Problem\nChanged by hand"})
    res = client.post(url(n, f"/chat/proposals/{second['id']}/accept"))
    assert res.status_code == 409 and "next:" in res.json()["detail"]
    assert idea(client, n)["brief"] == "## Problem\nChanged by hand"


def test_a_failed_chat_turn_stores_no_message(client, spy):
    n = add(client)
    spy.fail = True
    assert client.post(url(n, "/chat"), json={"text": "hello"}).status_code == 502
    assert client.get(url(n, "/chat")).json()["messages"] == []
    spy.fail = False
    assert len(client.post(url(n, "/chat"), json={"text": "hello"}).json()["messages"]) == 2
    assert client.delete(url(n, "/chat")).status_code == 204
    assert client.get(url(n, "/chat")).json()["messages"] == []


def test_ask_answers_with_links_to_real_ideas_only(client, spy):
    a, b = add(client, "Offline mode"), add(client, "Dark mode")
    res = client.post(f"{R}/ideas/ask", json={"question": "Which ideas are about modes?"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert {i["id"] for i in body["ideas"]} == {a, b} and body["cost_usd"] > 0
    assert "# Ideas" in spy.seen[-1].prompt and "Dark mode" in spy.seen[-1].prompt
    spy.fail = True
    assert client.post(f"{R}/ideas/ask", json={"question": "again"}).status_code == 502


def test_deleting_an_idea_removes_its_chat_and_review(client, spy):
    n = add(client)
    client.post(url(n, "/chat"), json={"text": "hi"})
    client.post(url(n, "/review"))
    assert client.delete(url(n)).status_code == 204
    assert client.get(url(n, "/chat")).status_code == 404
