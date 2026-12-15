"""#953: which Playwright specs a design ticket's Run tests runs for its screenshot requirements, where, and the script
that runs them (against a stub `npx`: no real browser)."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

from mifal.runtime import spec_shots
from mifal.runtime.checks_runner import parse_check_output


def touch(root: Path, rel: str, text: str = "") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_specs_are_the_existing_files_the_plan_names_and_changed_specs_that_write_shots(tmp_path: Path) -> None:
    touch(tmp_path, "web/e2e/inbox.spec.ts")
    touch(tmp_path, "web/e2e/other.spec.ts", "no shots here")
    touch(tmp_path, "web/e2e/shell.spec.ts", "process.env.MIFAL_SPEC_SHOTS_DIR")
    touch(tmp_path, "web/src/x.test.ts", "process.env.MIFAL_SPEC_SHOTS_DIR")
    plan = "## Tests\n\n- R1: `web/e2e/inbox.spec.ts` (inbox empty)\n- R2: web/e2e/missing.spec.ts\n- R3: web/e2e/inbox.spec.ts again\n"
    changed = ["web/e2e/shell.spec.ts", "web/e2e/other.spec.ts", "web/src/x.test.ts", "web/e2e/inbox.spec.ts"]
    assert spec_shots.screenshot_specs(tmp_path, plan, changed) == ["web/e2e/inbox.spec.ts", "web/e2e/shell.spec.ts"]
    assert spec_shots.screenshot_specs(tmp_path, "- nothing", ["web/e2e/other.spec.ts"]) == []


def test_the_command_runs_in_the_folder_of_the_playwright_config_with_paths_relative_to_it(tmp_path: Path) -> None:
    touch(tmp_path, "web/playwright.config.ts")
    touch(tmp_path, "web/e2e/a.spec.ts")
    touch(tmp_path, "web/e2e/b.spec.ts")
    cwd, rel = spec_shots.plan(tmp_path, ["web/e2e/a.spec.ts", "web/e2e/b.spec.ts"])
    assert cwd == tmp_path.resolve() / "web" and rel == ["e2e/a.spec.ts", "e2e/b.spec.ts"]
    cwd, rel = spec_shots.plan(tmp_path / "web", ["e2e/a.spec.ts"])  # no config above: the worktree itself
    assert rel == ["e2e/a.spec.ts"] and cwd == (tmp_path / "web").resolve()


def test_a_design_ticket_is_the_one_with_the_marker() -> None:
    assert spec_shots.is_design_ticket("<!-- mifal:design 7-settings -->\nBuild")
    assert not spec_shots.is_design_ticket("## Goal") and not spec_shots.is_design_ticket(None)


def test_the_status_is_written_and_read_back(tmp_path: Path) -> None:
    assert spec_shots.read_status(tmp_path, "spec-shots") is None
    spec_shots.write_status(tmp_path, "spec-shots", "not_run", "no_chromium", ["a"])
    assert spec_shots.read_status(tmp_path, "spec-shots") == {"state": "not_run", "reason": "no_chromium", "specs": ["a"]}
    (tmp_path / "spec-shots" / spec_shots.STATUS_FILE).write_text("{not json")
    assert spec_shots.read_status(tmp_path, "spec-shots") is None
    assert "npx playwright install chromium" in spec_shots.reason_text("no_chromium")


def run_script(tmp_path: Path, npx_body: str | None, code: int = 0) -> dict:
    """The script with a stub `npx` first on PATH (None: no `npx` at all); the JSON it emits."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "grep", "mktemp", "rm", "cat", "printf"):  # a PATH with the tools the script needs, but no npx
        found = subprocess.run(["bash", "-c", f"command -v {tool}"], capture_output=True, text=True).stdout.strip()
        if found and not (bin_dir / tool).exists():
            (bin_dir / tool).symlink_to(found)
    if npx_body is not None:
        npx = bin_dir / "npx"
        npx.write_text(f"#!/bin/bash\n{npx_body}\nexit {code}\n")
        npx.chmod(npx.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / spec_shots.SCRIPT_NAME
    script.write_text(spec_shots.SCRIPT)
    script.chmod(0o755)
    env = {"PATH": str(bin_dir), "MIFAL_SPEC_SHOTS_SPECS": "e2e/a.spec.ts"}
    out = subprocess.run([str(script)], capture_output=True, text=True, env=env, cwd=tmp_path, timeout=60, check=True).stdout
    parsed = parse_check_output(out)
    assert parsed is not None, out
    return {"status": parsed.status, "reason": parsed.details.get("reason"), "category": parsed.category}


def test_the_script_passes_when_playwright_passes(tmp_path: Path) -> None:
    assert run_script(tmp_path, 'echo "1 passed"') == {"status": "pass", "reason": "", "category": None}


def test_the_script_fails_but_is_not_a_missing_runner_when_a_spec_fails(tmp_path: Path) -> None:
    assert run_script(tmp_path, 'echo "1 failed"', code=1) == {"status": "fail", "reason": "", "category": None}


def test_the_script_says_chromium_is_missing(tmp_path: Path) -> None:
    body = "echo \"browserType.launch: Executable doesn't exist at /x/chromium\"; echo 'Please run: npx playwright install'"
    assert run_script(tmp_path, body, code=1) == {"status": "fail", "reason": "no_chromium", "category": "environment"}


def test_the_script_says_there_is_no_runner(tmp_path: Path) -> None:
    assert run_script(tmp_path, None)["reason"] == "no_runner"


def test_the_script_says_playwright_is_not_installed(tmp_path: Path) -> None:
    assert run_script(tmp_path, 'echo "npm error could not determine executable to run"', code=1)["reason"] == "no_runner"
