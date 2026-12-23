"""Auto approval over HTTP: the judge's sentence on a pending note, the dropped list and **Let it in anyway**."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from fastapi.testclient import TestClient
from mifal import brain, brain_judged
from test_api_integration import live  # noqa: F401  (fixture)


@pytest.fixture
def auto(live: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, brain.Vault, str]:  # noqa: F811
    from mifal.api import brain_routes

    real = brain_routes.load_settings
    monkeypatch.setattr(brain_routes, "load_settings", lambda project: real(project).model_copy(update={"brain_approval": "auto"}))
    vault = brain.Vault(brain.brain_dir(None)).ensure()
    return live, vault, brain_routes.repo_name(ctx_of(live)) or "acme/widgets"


def _text(repo: str, title: str) -> str:
    return brain.make_note({"type": "convention", "kind": "convention", "repos": [repo], "sources": []}, f"# {title}\n\nbody")


def test_the_view_shows_the_judges_sentence_only_for_the_text_it_read(auto) -> None:  # type: ignore[no-untyped-def]
    live, vault, repo = auto  # noqa: F811
    vault.ensure_pending()
    rel = f"repos/{repo}/conventions/a.md"
    (vault.worktree / rel).parent.mkdir(parents=True, exist_ok=True)
    (vault.worktree / rel).write_text(_text(repo, "A note"))
    vault.commit_pending("seed")
    note = vault.pending(repo).notes[0]
    brain_judged.add(vault, [brain_judged.row(
        rel, "A note", "convention", "ask", "", "A decision that is not an answer of yours.", "code", 0.0,
        brain_judged.note_sha(note.path, note.change, note.body_md), "added", repo,
    )])
    view = live.get(f"{R}/brain").json()
    assert view["approval"] == "auto" and view["dropped"] == []
    assert view["pending"]["notes"][0]["judge"] == {"reason": "A decision that is not an answer of yours."}
    (vault.worktree / rel).write_text(_text(repo, "A note, rewritten"))
    vault.commit_pending("edit")
    assert live.get(f"{R}/brain").json()["pending"]["notes"][0]["judge"] is None


def _dropped(vault: brain.Vault, repo: str, title: str = "Ghost") -> str:
    rel = f"repos/{repo}/conventions/ghost.md"
    entry = brain_judged.row(
        rel, title, "convention", "drop", "wrong", "Its evidence does not check out.", "code", 0.0, "abc", "added", repo,
        files={rel: _text(repo, title)}, base={rel: ""}, sources=[], refusal_id="",
    )
    brain_judged.add(vault, [entry])
    return str(entry["id"])


def test_let_it_in_anyway_merges_the_note_and_the_list_empties(auto) -> None:  # type: ignore[no-untyped-def]
    live, vault, repo = auto  # noqa: F811
    rid = _dropped(vault, repo)
    view = live.get(f"{R}/brain").json()
    (d,) = view["dropped"]
    assert d["id"] == rid and d["code"] == "wrong" and d["change"] == "added" and d["title"] == "Ghost"
    res = live.post(f"{R}/brain/dropped/let-in", json={"id": rid})
    assert res.status_code == 200, res.text
    assert res.json()["dropped"] == []
    assert (vault.path / f"repos/{repo}/conventions/ghost.md").is_file()
    assert [a["title"] for a in res.json()["auto_merged"]] == ["Ghost"]
    assert live.post(f"{R}/brain/dropped/let-in", json={"id": rid}).status_code == 404


def test_let_it_in_anyway_is_409_after_an_edit_and_refused_for_an_agent(auto) -> None:  # type: ignore[no-untyped-def]
    live, vault, repo = auto  # noqa: F811
    rid = _dropped(vault, repo)
    vault.write_main(f"repos/{repo}/conventions/ghost.md", "by hand\n", "hand")
    res = live.post(f"{R}/brain/dropped/let-in", json={"id": rid})
    assert res.status_code == 409 and "note_changed" in res.text
    agent = live.post(f"{R}/brain/dropped/let-in", json={"id": rid}, headers={"x-mifal-agent": "1"})
    assert agent.status_code == 403


def test_the_dropped_list_is_empty_in_the_other_modes(live: TestClient) -> None:  # noqa: F811
    vault = brain.Vault(brain.brain_dir(None)).ensure()
    from mifal.api import brain_routes

    _dropped(vault, brain_routes.repo_name(ctx_of(live)) or "acme/widgets")
    assert live.get(f"{R}/brain").json()["dropped"] == []
