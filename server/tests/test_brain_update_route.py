"""`POST /brain/update` ("Run librarian") spends no agent run when there is nothing to do, and says why."""

from __future__ import annotations

from api_helpers import R
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)


def test_run_librarian_with_nothing_to_do_returns_the_reason(live: TestClient) -> None:  # noqa: F811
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
    assert set(stats) == {"proposed", "dropped", "candidates", "expired", "notes"}
