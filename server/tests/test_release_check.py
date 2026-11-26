"""seeds/checks/release.sh, run against a stub CLI on PATH (no network)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import mifal

SCRIPT = Path(mifal.__file__).parent / "seeds" / "checks" / "release.sh"

FAKE_CLI = """#!/usr/bin/env bash
case "$1 $2" in
  "issue view") printf '%s\\n' "$FAKE_ISSUE"; exit 0 ;;
  "release view") [ -n "${FAKE_EXISTS:-}" ] && exit 0 || exit 1 ;;
  "release create")
    while [ $# -gt 0 ]; do [ "$1" = "--notes-file" ] && cp "$2" "$FAKE_NOTES"; shift; done
    [ -n "${FAKE_CREATE_FAIL:-}" ] && { echo "HTTP 403: forbidden"; exit 1; }
    echo "https://example.test/releases/tag/x"; exit 0 ;;
esac
"""

CHANGELOG = "# Changelog\n\n## [v1.4.0] - 2026-01-02\n\n### Added\n- Thing\n\n## [v1.3.0] - 2025-12-01\n\n### Fixed\n- Old\n"


def run_release(tmp_path: Path, *, changelog: str | None = CHANGELOG, issue: str = "Release v1.4.0", **env: str) -> dict:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    cli = bindir / "gh"
    cli.write_text(FAKE_CLI)
    cli.chmod(0o755)
    wt = tmp_path / "wt"
    wt.mkdir()
    if changelog is not None:
        (wt / "CHANGELOG.md").write_text(changelog)
    full = {
        **os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "MIFAL_WORKTREE": str(wt), "MIFAL_TICKET": "99",
        "FAKE_NOTES": str(tmp_path / "notes.txt"), "FAKE_ISSUE": issue, **env,
    }
    out = subprocess.run(["bash", str(SCRIPT)], env=full, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_creates_release_with_notes_without_heading(tmp_path):
    result = run_release(tmp_path)
    assert result["status"] == "pass" and "v1.4.0" in result["summary"] and "releases/tag" in result["summary"]
    notes = (tmp_path / "notes.txt").read_text()
    assert "- Thing" in notes and "## [" not in notes and "Old" not in notes


def test_existing_release_passes_without_creating(tmp_path):
    result = run_release(tmp_path, FAKE_EXISTS="1")
    assert result["status"] == "pass" and "already exists" in result["summary"]
    assert not (tmp_path / "notes.txt").exists()


def test_fails_when_issue_names_no_tag(tmp_path):
    result = run_release(tmp_path, issue="Please ship it")
    assert result["status"] == "fail" and "no release tag" in result["summary"]


def test_fails_when_top_entry_is_another_tag(tmp_path):
    result = run_release(tmp_path, issue="Release v2.0.0")
    assert result["status"] == "fail" and "v1.4.0" in result["summary"] and "v2.0.0" in result["summary"]
    assert not (tmp_path / "notes.txt").exists()


def test_fails_without_changelog(tmp_path):
    result = run_release(tmp_path, changelog=None)
    assert result["status"] == "fail" and "does not exist" in result["summary"]


def test_fails_without_entry_heading(tmp_path):
    result = run_release(tmp_path, changelog="# Changelog\n\nnothing\n")
    assert result["status"] == "fail" and "No '## [" in result["summary"]


def test_create_error_is_environment_with_message(tmp_path):
    result = run_release(tmp_path, FAKE_CREATE_FAIL="1")
    assert result["status"] == "fail" and result["category"] == "environment" and "403" in result["summary"]
