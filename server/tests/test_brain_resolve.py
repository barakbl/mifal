"""One brain vault (#715): the CLI and the mifal-brain hooks follow the vault of the running service."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from brain_vault_helpers import REPO, fake_mifal, make_vault, note, with_path
from cli_helpers import runner

from mifal import brain, brain_resolve, doctor
from mifal.cli import app

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "mifal-brain" / "scripts"


def serve(monkeypatch: pytest.MonkeyPatch, path: Path | None) -> None:
    monkeypatch.setattr(brain_resolve, "service_vault", lambda root: path)


def test_the_service_vault_wins_over_a_stale_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "old"))
    serve(monkeypatch, tmp_path / "live")
    r = brain_resolve.resolve(tmp_path / "home")
    assert (r.path, r.source, r.stale_env) == (tmp_path / "live", "service", str(tmp_path / "old"))
    assert "differs from the service's vault" in (brain_resolve.stale_note(r) or "")


def test_an_env_equal_to_the_service_vault_is_not_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "live"))
    serve(monkeypatch, tmp_path / "live")
    r = brain_resolve.resolve(tmp_path / "home")
    assert r.stale_env is None and brain_resolve.stale_note(r) is None


def test_without_a_service_the_env_then_the_default_decide(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, None)
    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "env"))
    assert brain_resolve.resolve(tmp_path / "home") == brain_resolve.Resolved(tmp_path / "env", "env")
    monkeypatch.delenv(brain.ENV_DIR)
    assert brain_resolve.resolve(tmp_path / "home") == brain_resolve.Resolved(tmp_path / "home" / "brain", "default")


def test_service_vault_reads_the_health_probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: {"ok": True, "brain_dir": str(tmp_path / "v")})
    assert brain_resolve.probe_service_vault(tmp_path / "home") == tmp_path / "v"
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: {"ok": True})  # an older service
    assert brain_resolve.probe_service_vault(tmp_path / "home") is None
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: None)
    assert brain_resolve.probe_service_vault(tmp_path / "home") is None


def test_brain_path_prints_the_service_vault_and_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "old"))
    serve(monkeypatch, tmp_path / "live")
    out = runner.invoke(app, ["brain", "path", "--home", str(tmp_path / "home")])
    assert out.exit_code == 0, out.output
    assert out.stdout.strip() == str(tmp_path / "live")
    assert "note: MIFAL_BRAIN_DIR=" in out.stderr and "next:" in out.stderr
    doc = json.loads(runner.invoke(app, ["brain", "path", "--json", "--home", str(tmp_path / "home")]).stdout)
    assert (doc["path"], doc["source"], doc["stale_env"]) == (str(tmp_path / "live"), "service", str(tmp_path / "old"))


def test_brain_search_uses_the_service_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_vault(tmp_path / "live", {f"repos/{REPO}/gotchas/a.md": note("Zebra crossing")})
    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "old"))
    serve(monkeypatch, tmp_path / "live")
    out = runner.invoke(app, ["brain", "search", "zebra", "--json", "--home", str(tmp_path / "home")])
    assert out.exit_code == 0, out.output
    assert [r["title"] for r in json.loads(out.stdout)["results"]] == ["Zebra crossing"]


# -- the plugin hooks ------------------------------------------------------------------------------------


def _hook(script: str, env: dict[str, str], cwd: Path, event: dict) -> str:
    return subprocess.run([sys.executable, str(PLUGIN / script)], input=json.dumps(event), env=env, capture_output=True,
                          text=True, check=True, cwd=cwd).stdout


def test_session_start_prints_the_service_vault_with_a_stale_env(tmp_path: Path) -> None:
    live, old = tmp_path / "live", tmp_path / "old"
    for vault, text in ((live, "Live hub."), (old, "Old hub.")):
        (vault / "repos" / REPO).mkdir(parents=True)
        (vault / "repos" / REPO / "_hub.md").write_text(f"# Hub\n\n{text}\n", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{REPO}.git"], cwd=work, check=True)
    env = {k: v for k, v in os.environ.items() if k != "MIFAL_AGENT"} | {"MIFAL_BRAIN_DIR": str(old)}
    env |= with_path(fake_mifal(tmp_path / "bin", live, stale_env=str(old)))
    out = _hook("session_start.py", env, work, {"cwd": str(work)})
    assert "Live hub." in out and "Old hub." not in out
    assert "is not the service's vault" in out and str(live) in out
    _hook("session_end.py", env, work, {"cwd": str(work), "session_id": "s1", "transcript_path": str(tmp_path / "t.jsonl")})
    assert (live / "raw" / "sessions").is_dir() and not (old / "raw").exists()


def test_the_hooks_fall_back_to_the_env_without_the_mifal_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(PLUGIN))
    import brainlib

    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "env"))
    assert brainlib.resolve_brain() == (tmp_path / "env", None)
