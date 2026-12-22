"""The doctor check "one brain vault" (#715) and the Knowledge page's `vault_problem`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from brain_vault_helpers import REPO, make_vault, merge_pending, note
from fastapi.testclient import TestClient
from test_api_integration import live as live_client  # noqa: F401  (fixture)

from mifal import brain_import, doctor
from mifal.claude_memory import claude_dir

A = f"repos/{REPO}/gotchas/a.md"


@pytest.fixture
def vaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    """(live vault, a repo checkout, the second vault under it); $MIFAL_BRAIN_DIR names the live one."""
    root = tmp_path / "checkout"
    old = make_vault(root / ".mifal" / "brain", {A: note("Alpha")}).path
    live = make_vault(tmp_path / "live", {}).path
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(live))
    return live, root, old


def test_a_second_vault_with_notes_fails_naming_both_paths(vaults: tuple[Path, Path, Path]) -> None:
    live, root, old = vaults
    check = doctor.check_one_vault(live, [root])
    assert check.status == "error" and check.id == "brain_vault" and check.label == "one brain vault"
    assert str(old) in check.detail and str(live) in check.detail
    assert f"mifal brain import-vault {old}" in (check.fix or "")


def test_it_passes_after_import_and_approval(vaults: tuple[Path, Path, Path]) -> None:
    live, root, old = vaults
    brain_import.import_vault(live, old)
    assert doctor.check_one_vault(live, [root]).status == "error"  # pending is not merged yet
    assert merge_pending(brain_vault(live))
    assert doctor.check_one_vault(live, [root]).status == "ok"


def brain_vault(path: Path):
    from mifal.brain import Vault

    return Vault(path)


def test_a_vault_with_moved_md_or_no_missing_notes_passes(vaults: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    live, root, old = vaults
    (old / brain_import.MOVED).write_text("moved", encoding="utf-8")
    assert doctor.check_one_vault(live, [root]).status == "ok"
    assert doctor.check_one_vault(live, [root / "nowhere"]).status == "ok"
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(old))
    assert doctor.check_one_vault(old, [root]).status == "ok"  # the live vault itself is not "a second vault"


def test_a_stale_env_in_the_environment_or_claude_settings_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    live = make_vault(tmp_path / "live", {}).path
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(live))
    assert doctor.check_one_vault(live, []).status == "ok"
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "old"))
    env_check = doctor.check_one_vault(live, [])
    assert env_check.status == "error" and "the environment" in env_check.detail and "remove the MIFAL_BRAIN_DIR line" in (env_check.fix or "")
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(live))
    claude_dir().mkdir(parents=True, exist_ok=True)
    (claude_dir() / "settings.json").write_text(json.dumps({"env": {"MIFAL_BRAIN_DIR": str(tmp_path / "old")}}), encoding="utf-8")
    check = doctor.check_one_vault(live, [])
    assert check.status == "error" and "settings.json" in check.detail and str(tmp_path / "old") in check.detail


def test_the_check_is_in_the_local_doctor(vaults: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    live, root, old = vaults
    monkeypatch.setattr(doctor, "registered_roots", lambda home: [root])
    checks = {c.id: c for c in doctor.run_local(Path(root.parent / "home")).checks}
    assert checks["brain_vault"].status == "error"


def test_the_knowledge_view_carries_the_problem(live_client: TestClient, vaults: tuple[Path, Path, Path]) -> None:  # noqa: F811
    from mifal import brain

    ctx = ctx_of(live_client)
    old = make_vault(ctx.project.root / ".mifal" / "brain", {A: note("Alpha")}).path
    brain.Vault(brain.brain_dir(None)).ensure()
    view = live_client.get(f"{R}/brain").json()
    assert str(old) in view["vault_problem"] and "mifal brain import-vault" in view["vault_problem"]
    (old / brain_import.MOVED).write_text("moved", encoding="utf-8")
    assert live_client.get(f"{R}/brain").json()["vault_problem"] is None


def test_health_names_the_service_vault(live_client: TestClient) -> None:  # noqa: F811
    from mifal import brain

    assert live_client.get("/api/health").json()["brain_dir"] == str(brain.brain_dir(None))
