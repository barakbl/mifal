"""`POST /brain/update` ("Run librarian") spends no agent run when there is nothing to do, and says why."""

from __future__ import annotations

from api_helpers import R
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)


def test_run_librarian_with_nothing_to_do_returns_the_reason(live: TestClient) -> None:  # noqa: F811
    from mifal.api import brain_routes

    # the repo-start brain migration used to create the vault; the librarian's index needs it to exist
    brain_routes.brain.Vault(brain_routes.brain.brain_dir(None)).ensure()
    res = live.post(f"{R}/brain/update")
    assert res.status_code == 202
    body = res.json()
    assert body["started"] is False and body["reason"].startswith("Nothing new")


def test_the_brain_view_has_learning_stats_only_with_the_toggle_on(live: TestClient, monkeypatch) -> None:  # noqa: F811
    from mifal.api import brain_routes
    from mifal.runtime import learning_gate

    vault = brain_routes.brain.Vault(brain_routes.brain.brain_dir(None))
    vault.ensure()
    learning_gate.log_event(vault, "proposed", None, "a fact")
    off = live.get(f"{R}/brain")
    assert off.status_code == 200 and off.json()["learning_stats"] is None
    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)
    on = live.get(f"{R}/brain")
    assert on.status_code == 200
    stats = on.json()["learning_stats"]
    assert set(stats) == {"proposed", "dropped", "candidates", "expired", "notes", "dropped_by_reason", "expiring_this_week", "by_kind", "restated"}


def test_the_note_list_carries_the_usage_counters(live: TestClient) -> None:  # noqa: F811
    from api_helpers import ctx_of
    from mifal import brain, brain_index
    from mifal.runtime import brain_usage

    vault = brain.Vault(brain.brain_dir(None)).ensure()
    for name in ("used", "unused"):
        (vault.path / "topics").mkdir(exist_ok=True)
        (vault.path / "topics" / f"{name}.md").write_text(
            brain.make_note({"type": "topic", "repos": ["acme/widgets"], "sources": []}, f"# {name}\n\nA {name} note.")
        )
    vault._commit_all("seed notes")
    brain_index.rebuild(vault)
    brain_usage.apply(ctx_of(live).engine, {"shown": ["topics/used", "topics/unused"], "opened": ["topics/used"], "cited": []})
    notes = {n["id"]: n for n in live.get(f"{R}/brain/notes").json()}
    assert (notes["topics/used"]["shown"], notes["topics/used"]["opened"]) == (1, 1)
    assert notes["topics/used"]["last_used"] is not None
    assert (notes["topics/unused"]["shown"], notes["topics/unused"]["opened"], notes["topics/unused"]["last_used"]) == (1, 0, None)
    assert {n["id"]: n["opened"] for n in live.get(f"{R}/brain").json()["notes"]}["topics/used"] == 1


def test_retired_notes_are_listed_and_restored_and_queued_notes_are_marked(live: TestClient) -> None:  # noqa: F811
    from api_helpers import ctx_of
    from mifal import brain, brain_index
    from mifal.db import BrainRecheck
    from sqlmodel import Session

    repo = "acme/widgets"
    vault = brain.Vault(brain.brain_dir(None)).ensure()
    live_note = f"repos/{repo}/gotchas/live.md"
    gone = f"repos/{repo}/retired/gone.md"
    for rel, meta in ((live_note, {}), (gone, {"retired": "2026-12-01", "retired_from": f"repos/{repo}/gotchas/gone.md", "retired_reason": "Old."})):
        (vault.path / rel).parent.mkdir(parents=True, exist_ok=True)
        (vault.path / rel).write_text(brain.make_note({"type": "gotcha", "repos": [repo], "sources": [], **meta}, f"# {rel[-8:]}\n\nbody"))
    vault._commit_all("seed notes")
    brain_index.rebuild(vault)
    with Session(ctx_of(live).engine) as s:
        s.add(BrainRecheck(note_id=live_note[:-3], reason="paths"))
        s.commit()
    notes = {n["id"]: n for n in live.get(f"{R}/brain/notes").json()}
    assert notes[live_note[:-3]]["recheck_pending"] is True and gone[:-3] not in notes
    [retired] = live.get(f"{R}/brain/retired").json()
    assert retired["id"] == gone[:-3] and retired["reason"] == "Old." and retired["retired"] == "2026-12-01"
    assert live.post(f"{R}/brain/restore", json={"id": live_note[:-3]}).status_code == 404  # not retired
    assert live.post(f"{R}/brain/restore", json={"id": "repos/other/repo/retired/x"}).status_code == 404
    assert live.post(f"{R}/brain/restore", json={"id": gone[:-3]}).json() == []
    assert f"repos/{repo}/gotchas/gone" in {n["id"] for n in live.get(f"{R}/brain/notes").json()}
    assert live.get(f"{R}/brain/retired").json() == []
