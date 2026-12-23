"""`POST /brain/remember` and `brain_remember`: an owner's decision as one raw entry that wakes the librarian."""

from __future__ import annotations

from api_helpers import R
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import brain, brain_remember
from mifal.runtime.redact import Redactor


def _vault() -> brain.Vault:
    return brain.Vault(brain.brain_dir(None)).ensure()


def _feedback(vault: brain.Vault) -> list[tuple[dict, str]]:
    folder = vault.path / "raw" / "feedback"
    return [brain.split_frontmatter(f.read_text()) for f in sorted(folder.glob("*.md"))] if folder.is_dir() else []


def test_it_writes_one_entry_in_the_shape_of_a_decision_and_wakes_the_librarian(live: TestClient) -> None:  # noqa: F811
    vault = _vault()
    res = live.post(f"{R}/brain/remember", json={"text": "The Ideas page looks different on purpose", "why": "owner's choice", "paths": ["web/src/features/ideas/"]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "written" and body["woke"] is True
    ((meta, text),) = _feedback(vault)
    assert (meta["kind"], meta["kind_note"], meta["trigger"], meta["qualified"]) == ("feedback", "decision", "answer", True)
    assert meta["paths"] == ["web/src/features/ideas/"] and meta["source"] == "owner, command line"
    assert "Why: owner's choice" in text and "web/src/features/ideas/" in text
    # a raw entry is not a note: nothing is pending (or in any brief) until the librarian writes it and it is approved
    assert live.get(f"{R}/brain").json()["pending"]["notes"] == []


def test_the_same_text_twice_writes_once(live: TestClient) -> None:  # noqa: F811
    vault = _vault()
    first = live.post(f"{R}/brain/remember", json={"text": "Keep   it"}).json()
    again = live.post(f"{R}/brain/remember", json={"text": "keep it"}).json()
    assert first["status"] == "written" and again["status"] == "duplicate" and again["raw_id"] == first["raw_id"]
    assert again["woke"] is False
    assert len(_feedback(vault)) == 1


def test_bad_input_and_agents_are_refused(live: TestClient) -> None:  # noqa: F811
    assert live.post(f"{R}/brain/remember", json={"text": "  "}).status_code == 422
    assert live.post(f"{R}/brain/remember", json={"text": "x", "kind": "nope"}).status_code == 422
    assert live.post(f"{R}/brain/remember", json={"text": "x", "paths": ["../etc"]}).status_code == 422
    res = live.post(f"{R}/brain/remember", json={"text": "x"}, headers={"X-Mifal-Agent": "1"})
    assert res.status_code == 403 and res.json()["reason"] == "agent_refused"
    assert live.post("/api/repos/nope/brain/remember", json={"text": "x"}).status_code == 404


def test_a_secret_value_is_redacted(tmp_path) -> None:
    vault = brain.Vault(tmp_path / "vault").ensure()
    res = brain_remember.remember(
        vault, "acme/widgets", "Use token hunter2-secret for staging", why="hunter2-secret", kind="gotcha", redactor=Redactor(extra_values=["hunter2-secret"]),
    )
    assert res.status == "written" and res.title.startswith("Gotcha:")
    ((meta, text),) = _feedback(vault)
    assert "hunter2-secret" not in text and "hunter2-secret" not in str(meta) and meta["kind_note"] == "gotcha"


def test_dry_run_writes_nothing(tmp_path) -> None:
    vault = brain.Vault(tmp_path / "vault").ensure()
    res = brain_remember.remember(vault, "acme/widgets", "a thing", dry_run=True)
    assert res.status == "dry_run" and _feedback(vault) == []


def test_a_secret_in_source_and_paths_is_redacted(tmp_path) -> None:
    vault = brain.Vault(tmp_path / "vault").ensure()
    brain_remember.remember(
        vault, "acme/widgets", "a thing", source="said with hunter2-secret", paths=["src/hunter2-secret/"], redactor=Redactor(extra_values=["hunter2-secret"]),
    )
    ((meta, text),) = _feedback(vault)
    assert "hunter2-secret" not in text and "hunter2-secret" not in str(meta)
