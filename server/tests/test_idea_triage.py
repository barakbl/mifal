"""Move to Triage (#1146): the issue text, open questions, images, one or several tickets and a GitHub failure."""

from __future__ import annotations

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session

from mifal import idea_triage, ticket_questions
from mifal.config import load_project
from mifal.db import IdeaRow
from mifal.runtime.ports import GitHubError
from mifal.schemas import IdeaTriageQuestion, IdeaTriageTicket

BRIEF = (
    "## Problem\nCarts vanish on login.\n\n## Scope\nCart items only.\n\n"
    "## Open questions\n- Which wins when quantities differ?\n- How long is a guest cart kept?\n- Merge by timestamp?\n- Show a banner?\n"
)
PNG = b"\x89PNG\r\n\x1a\nfake"


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def gh(client):
    return ctx_of(client).runtime.ports.github


def ready_idea(client, brief: str = BRIEF, image: bool = False) -> int:
    n = client.post(f"{R}/ideas", json={"text": "Saved carts survive login"}).json()["idea"]["id"]
    client.put(f"{R}/ideas/{n}/brief", json={"text": brief})
    client.patch(f"{R}/ideas/{n}", json={"maturity": "ready"})
    if image:
        r = client.post(f"{R}/ideas/{n}/files", params={"name": "cart.png"}, content=PNG, headers={"content-type": "image/png"})
        assert r.status_code == 201, r.text
    return n


def one(body: str = "Goal\n", title: str = "Saved carts") -> dict:
    return {"title": title, "body": body, "tags": ["feature"], "blocked_by": []}


def q(text: str, choice: str = "ask", **kw) -> dict:
    return {"text": text, "choice": choice, **kw}


def test_preview_sends_nothing_and_stores_nothing(client):
    n = ready_idea(client, image=True)
    before = list(gh(client)._state.calls)
    r = client.post(f"{R}/ideas/{n}/triage/preview")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["one"]["title"] == "Saved carts survive login"
    assert "Open questions" not in got["one"]["body"] and "Carts vanish" in got["one"]["body"]
    assert [x["text"] for x in got["questions"]][0] == "Which wins when quantities differ?"
    assert {x["choice"] for x in got["questions"]} == {"ask"}
    assert [i["name"] for i in got["images"]] == ["cart.png"]
    assert gh(client)._state.calls == before and gh(client)._state.files == {}
    assert client.get(f"{R}/ideas/{n}").json()["maturity"] == "ready"


def test_the_body_carries_each_choice_and_never_settles_a_question(client):
    n = ready_idea(client)
    qs = [
        q("Which wins when quantities differ?", "answer", answer="The newer cart"),
        q("How long is a guest cart kept?", "coder", constraint="at most 30 days"),
        q("Merge by timestamp?", "ask"),
        q("Show a banner?", "drop"),
    ]
    r = client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one("## Problem\nCarts vanish.\n")], "questions": qs, "idea_url": "http://x.test/r/test/ideas/1"})
    assert r.status_code == 200, r.text
    num = r.json()["tickets"][0]["number"]
    body = next(i for i in gh(client)._state.issues if i.number == num).body
    assert "## Open questions\n- Which wins when quantities differ?\n- How long is a guest cart kept?\n- Merge by timestamp?\n" in body
    assert "- Which wins when quantities differ? → The newer cart" in body
    assert "- How long is a guest cart kept? → Coder decides: at most 30 days" in body
    assert "Show a banner" not in body
    assert body.rstrip().endswith("Idea #%d in mifal: http://x.test/r/test/ideas/1" % n)
    parsed = {t.text: t for t in ticket_questions.parse(body)}
    assert parsed["Merge by timestamp?"].state == "open"
    assert parsed["Which wins when quantities differ?"].state == "answered"
    assert parsed["How long is a guest cart kept?"].state == "coder_decides"
    assert parsed["How long is a guest cart kept?"].constraint == "at most 30 days"


def test_one_ticket_makes_the_idea_in_work(client):
    n = ready_idea(client)
    r = client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one()]})
    assert r.status_code == 200, r.text
    num = r.json()["tickets"][0]["number"]
    idea = client.get(f"{R}/ideas/{n}").json()
    assert idea["maturity"] == "in_work" and idea["ticket_number"] == num and idea["ticket_numbers"] == [num]
    assert client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one()]}).status_code == 409
    assert client.post(f"{R}/ideas/{n}/triage/preview").status_code == 409


def test_several_tickets_get_links_and_an_umbrella(client):
    n = ready_idea(client)
    tickets = [one("A", "Part A"), {**one("B", "Part B"), "blocked_by": [0]}]
    r = client.post(f"{R}/ideas/{n}/triage", json={"mode": "several", "tickets": tickets})
    assert r.status_code == 200, r.text
    got = r.json()
    nums = [t["number"] for t in got["tickets"]]
    assert len(nums) == 2 and got["umbrella"] is not None
    idea = client.get(f"{R}/ideas/{n}").json()
    assert idea["maturity"] == "in_work" and idea["ticket_numbers"] == nums
    assert gh(client)._state.blocked_by[nums[1]] == [nums[0]]


def test_images_are_uploaded_and_embedded(client):
    n = ready_idea(client, image=True)
    r = client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one()]})
    assert r.status_code == 200, r.text
    body = next(i for i in gh(client)._state.issues if i.number == r.json()["tickets"][0]["number"]).body
    keys = list(gh(client)._state.files)
    assert len(keys) == 1 and keys[0].startswith(f"{idea_triage.ASSETS_BRANCH}:ideas/{n}/")
    assert "![cart.png](https://github.com/" in body and "?raw=true" in body


def test_a_github_failure_changes_nothing_and_a_retry_works(client):
    n = ready_idea(client)
    gh(client).fail_next("create_issue", GitHubError("rate limited"))
    body = {"mode": "one", "tickets": [one()], "questions": [q("Merge by timestamp?")]}
    r = client.post(f"{R}/ideas/{n}/triage", json=body)
    assert r.status_code == 502 and "GitHub failed" in r.json()["detail"] and "next:" in r.json()["detail"]
    assert client.get(f"{R}/ideas/{n}").json()["maturity"] == "ready"
    assert gh(client)._state.issues == []
    assert client.post(f"{R}/ideas/{n}/triage", json=body).status_code == 200
    assert client.get(f"{R}/ideas/{n}").json()["maturity"] == "in_work"


def test_an_image_upload_failure_creates_no_issue(client):
    n = ready_idea(client, image=True)
    gh(client).fail_next("put_file", GitHubError("branch is protected"))
    r = client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one()]})
    assert r.status_code == 502 and "branch is protected" in r.json()["detail"]
    assert gh(client)._state.issues == [] and client.get(f"{R}/ideas/{n}").json()["maturity"] == "ready"


def test_bad_requests_are_refused_without_a_call(client):
    n = ready_idea(client)
    calls = list(gh(client)._state.calls)
    no_answer = client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one()], "questions": [q("Why?", "answer")]})
    assert no_answer.status_code == 422 and "next:" in no_answer.json()["detail"]
    assert client.post(f"{R}/ideas/{n}/triage", json={"mode": "several", "tickets": [one()]}).status_code == 422
    assert client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": [one(title="   ")]}).status_code == 422
    assert client.post(f"{R}/ideas/{n}/triage", json={"mode": "one", "tickets": []}).status_code == 422
    assert gh(client)._state.calls == calls and gh(client)._state.issues == []


def test_render_body_drops_a_copied_questions_section():
    t = IdeaTriageTicket(title="T", body="## Goal\nX\n\n## Open questions\n- Old?\n\n## Answers\n- Old? → Yes\n")
    out = idea_triage.render_body(t, [IdeaTriageQuestion(text="New?", choice="ask")], [], 3, "")
    assert "Old?" not in out and "- New?" in out and "kept on the owner's machine" in out


def test_parse_split_needs_two_tickets_and_drops_forward_links():
    raw = {"tickets": [{"title": "A", "body": "a", "blocked_by": [2]}, {"title": "B", "body": "b", "blocked_by": [1]}]}
    got = idea_triage.parse_split(raw, ["x"])
    assert [t.blocked_by for t in got] == [[], [0]]
    assert idea_triage.parse_split({"tickets": [{"title": "A"}]}, []) == []
    assert idea_triage.parse_split(None, []) == []


def test_a_split_that_cannot_run_falls_back_to_one_ticket(client):
    n = ready_idea(client)
    r = client.post(f"{R}/ideas/{n}/triage/preview", params={"split": "true"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["one"]["title"] and (got["several"] == [] and got["split_error"] or len(got["several"]) >= 2)


def test_two_calls_at_once_create_the_issues_once(client):
    from concurrent.futures import ThreadPoolExecutor

    n = ready_idea(client)
    body = {"mode": "one", "tickets": [one()]}
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(f.result().status_code for f in [pool.submit(client.post, f"{R}/ideas/{n}/triage", json=body) for _ in range(2)])
    assert codes == [200, 409]
    assert len(gh(client)._state.issues) == 1
