"""The brain routes for approval modes: the view fields, refusals on approve and the remove route."""

from __future__ import annotations

from api_helpers import R
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)


def _seed(live: TestClient) -> tuple[object, str, str]:  # noqa: F811
    from mifal import brain
    from mifal.api import brain_routes

    vault = brain.Vault(brain.brain_dir(None)).ensure()
    repo = live.get(f"{R}/brain").json()  # the view works before anything is pending
    assert repo["pending"]["notes"] == []
    from api_helpers import ctx_of

    name = brain_routes.repo_name(ctx_of(live)) or "acme/widgets"
    vault.ensure_pending()
    rel = f"repos/{name}/gotchas/a.md"
    p = vault.worktree / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brain.make_note({"type": "gotcha", "kind": "decision", "repos": [name], "sources": []}, "# A note\n\nbody"))
    vault.commit_pending("seed")
    return vault, name, rel[:-3]


def test_the_view_has_the_approval_and_the_list(live: TestClient) -> None:  # noqa: F811
    view = live.get(f"{R}/brain").json()
    assert view["approval"] == "everything" and view["auto_merged"] == []


def test_approve_saves_the_picked_reason(live: TestClient) -> None:  # noqa: F811
    vault, name, nid = _seed(live)
    res = live.post(f"{R}/brain/approve", json={"accepted": [], "refusals": {nid: {"code": "trivial", "text": "obvious"}}})
    assert res.status_code == 200 and res.json()["pending"]["notes"] == []
    (fb,) = [e for e in vault.list_raw() if e.kind == "feedback"]  # type: ignore[attr-defined]
    assert "trivial: obvious" in fb.body_md and fb.repo == name
    bad = live.post(f"{R}/brain/approve", json={"accepted": [], "refusals": {nid: {"code": "nope"}}})
    assert bad.status_code == 422


def test_remove_of_an_unknown_note_is_404(live: TestClient) -> None:  # noqa: F811
    res = live.post(f"{R}/brain/auto-merged/remove", json={"id": "repos/a/b/gotchas/x", "refusal": {"code": "wrong"}})
    assert res.status_code == 404
