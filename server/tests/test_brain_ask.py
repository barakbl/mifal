"""Ask about this note: `GET/POST /brain/notes/{id}/ask` and `POST …/ask/propose` (docs/brain.md, Ask about this note)."""

from __future__ import annotations

import json

import pytest
from api_helpers import R, ctx_of
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)
from test_brain_map import _seed

from mifal import brain
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.roles import READ_ONLY_TOOLS


@pytest.fixture
def seen(live: TestClient, monkeypatch: pytest.MonkeyPatch) -> list:  # noqa: F811
    """The agent requests of the test (the fake agent still answers)."""
    runner = ctx_of(live).runtime.ports.agents
    reqs: list = []
    real = runner.run

    async def run(req, sink):  # noqa: ANN001, ANN202
        reqs.append(req)
        return await real(req, sink)

    monkeypatch.setattr(runner, "run", run)
    return reqs


def _ask(live: TestClient, nid: str, q: str):  # noqa: ANN202, F811
    return live.post(f"{R}/brain/notes/{nid}/ask", json={"question": q})


def test_an_empty_chat_then_a_turn_with_its_cost(live: TestClient, seen: list) -> None:  # noqa: F811
    nid = f"repos/{_seed(live)}/gotchas/a"
    assert live.get(f"{R}/brain/notes/{nid}/ask").json() == {"note_id": nid, "messages": [], "total_cost_usd": 0.0}
    r = _ask(live, nid, "Is this still true?")
    assert r.status_code == 200
    chat = r.json()
    assert [m["role"] for m in chat["messages"]] == ["user", "assistant"]
    assert chat["messages"][0]["content"] == "Is this still true?"
    answer = chat["messages"][1]
    assert answer["cost_usd"] > 0 and answer["proposal"] is None
    assert chat["total_cost_usd"] == pytest.approx(answer["cost_usd"])
    assert live.get(f"{R}/brain/notes/{nid}/ask").json() == chat  # kept
    assert len(seen) == 1


def test_each_note_has_its_own_chat(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    a, c = f"repos/{name}/gotchas/a", f"repos/{name}/conventions/c"
    _ask(live, a, "About a")
    assert live.get(f"{R}/brain/notes/{c}/ask").json()["messages"] == []
    _ask(live, c, "About c")
    assert [m["content"] for m in live.get(f"{R}/brain/notes/{a}/ask").json()["messages"]][:1] == ["About a"]
    assert len(live.get(f"{R}/brain/notes/{c}/ask").json()["messages"]) == 2


def test_the_agent_is_read_only_and_has_the_note_sources_usage_and_code(live: TestClient, seen: list) -> None:  # noqa: F811
    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    d = RuntimePaths(ctx_of(live).project).root / "12" / "runs" / "1" / "steps" / "03-coder"
    d.mkdir(parents=True)
    (d / "brain.json").write_text(json.dumps({"opened": [nid]}))
    vault = brain.Vault(brain.brain_dir(None))
    vault.ensure_pending()
    p = vault.worktree / f"{nid}.md"
    meta, body = brain.split_frontmatter(p.read_text())
    p.write_text(brain.make_note({**meta, "sources": ["run-212"], "paths": ["server/pyproject.toml"]}, body))
    vault.commit_pending("paths")
    from mifal.schemas import BrainApproveRequest

    vault.approve(BrainApproveRequest(accepted=[n.id for n in vault.pending().notes]))
    assert _ask(live, nid, "What does it cite?").status_code == 200
    req = seen[0]
    assert req.tools[: len(READ_ONLY_TOOLS)] == READ_ONLY_TOOLS
    assert not {"Write", "Edit", "Bash", "NotebookEdit"} & set(req.tools)
    assert req.ticket == "brain-ask" and req.cwd == ctx_of(live).project.root
    for needle in ("# Gotcha A", "run-212", "server/pyproject.toml", "ticket #12 run 1 step 03-coder", "What does it cite?"):
        assert needle in req.prompt


def test_a_failed_turn_is_502_and_keeps_nothing(live: TestClient) -> None:  # noqa: F811
    nid = f"repos/{_seed(live)}/gotchas/a"
    r = _ask(live, nid, "Break [fake:fail]")
    assert r.status_code == 502 and r.json()["reason"] == "ask_failed"
    assert live.get(f"{R}/brain/notes/{nid}/ask").json()["messages"] == []
    assert _ask(live, nid, "Again").status_code == 200


def test_unknown_escaping_and_empty_questions(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    for bad in (f"repos/{name}/gotchas/nope", "repos/other/repo/gotchas/z", f"repos/{name}/../../x"):
        assert live.get(f"{R}/brain/notes/{bad}/ask").status_code == 404
        assert _ask(live, bad, "hi").status_code == 404
        assert live.post(f"{R}/brain/notes/{bad}/ask/propose", json={"index": 1}).status_code == 404
    nid = f"repos/{name}/gotchas/a"
    assert _ask(live, nid, "").status_code == 422
    assert _ask(live, nid, "x" * 2001).status_code == 422


def test_propose_fix_goes_to_the_pending_diff_only(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    vault = brain.Vault(brain.brain_dir(None))
    main_before = vault.read_note(f"{nid}.md")
    chat = _ask(live, nid, "Is it right? [fake:fix]").json()
    assert chat["messages"][1]["proposal"]["body_md"].startswith("# Updated note")
    r = live.post(f"{R}/brain/notes/{nid}/ask/propose", json={"index": 1})
    assert r.status_code == 202 and r.json()["messages"][1]["proposed"] is True
    assert vault.read_note(f"{nid}.md") == main_before  # main is untouched
    pending = vault.pending(name)
    assert [(n.id, n.change) for n in pending.notes] == [(nid, "modified")]
    text = (vault.worktree / f"{nid}.md").read_text()
    assert "Run `uv sync --locked`" in text and text.startswith("---\n") and "type: gotcha" in text
    assert live.get(f"{R}/brain/notes/{nid}/ask").json()["messages"][1]["proposed"] is True
    again = live.post(f"{R}/brain/notes/{nid}/ask/propose", json={"index": 1})
    assert again.status_code == 409 and again.json()["reason"] == "already_proposed"


def test_a_second_proposal_does_not_replace_a_waiting_change(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    vault = brain.Vault(brain.brain_dir(None))
    _ask(live, nid, "Is it right? [fake:fix]")
    assert live.post(f"{R}/brain/notes/{nid}/ask/propose", json={"index": 1}).status_code == 202
    waiting = (vault.worktree / f"{nid}.md").read_text()
    _ask(live, nid, "Again? [fake:fix]")
    r = live.post(f"{R}/brain/notes/{nid}/ask/propose", json={"index": 3})
    assert r.status_code == 409 and r.json()["reason"] == "proposal_refused"
    assert "already has a change that waits for you" in r.json()["detail"]
    assert (vault.worktree / f"{nid}.md").read_text() == waiting
    assert live.get(f"{R}/brain/notes/{nid}/ask").json()["messages"][3]["proposed"] is not True


def test_propose_needs_a_proposal(live: TestClient) -> None:  # noqa: F811
    nid = f"repos/{_seed(live)}/gotchas/a"
    _ask(live, nid, "plain")
    for index in (0, 1, 7):
        r = live.post(f"{R}/brain/notes/{nid}/ask/propose", json={"index": index})
        assert r.status_code == 409 and r.json()["reason"] == "nothing_proposed"
    assert brain.Vault(brain.brain_dir(None)).pending().notes == []


def test_a_secret_in_the_answer_is_masked(live: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    nid = f"repos/{_seed(live)}/gotchas/a"
    runner = ctx_of(live).runtime.ports.agents
    real = runner.run

    async def run(req, sink):  # noqa: ANN001, ANN202
        res = await real(req, sink)
        res.structured = {"reply": "The key is ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"}
        return res

    monkeypatch.setattr(runner, "run", run)
    reply = _ask(live, nid, "leak?").json()["messages"][1]["content"]
    assert "ghp_a1B2" not in reply
