"""The per-part check script (#797), run with bash against stub `uvx` / `npm` / `npx` on PATH: never the real tools."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from mifal import parts
from mifal.explorer import check_script, is_generated_script
from mifal.schemas import DetectedCommand
from test_parts import WEB_CMDS, make_repo

RUFF_FINDING = "server/app.py:3:1: F821 Undefined name `missing`\n"
OLD_FINDING = "server/old.py:9:1: F401 `os` imported but unused\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = make_repo(tmp_path / "repo")
    (root / "server" / "old.py").write_text("import os\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {
        "uvx": 'for a in "$@"; do last="$a"; done\n'
        'if [ "${STUB_UVX_CODE:-0}" = 2 ] || [ "${STUB_UVX_CODE:-0}" = 127 ]; then exit "$STUB_UVX_CODE"; fi\n'
        'grep "^$last/" "$STUB_UVX_OUT" && exit "${STUB_UVX_CODE:-0}"\nexit 0\n',
        "npm": 'echo "npm $*"\nexit "${STUB_NPM_CODE:-0}"\n',
        "npx": 'echo "npx $*"\nexit "${STUB_NPX_CODE:-0}"\n',
        "shellcheck": "exit 0\n",  # never the real one: CI has it installed and it would flag the fixture script
    }.items():
        f = bin_dir / name
        f.write_text("#!/bin/sh\n" + body)
        f.chmod(0o755)
    return root


def script_for(tmp_path: Path, repo: Path, kind: str = "lint") -> Path:
    rows = parts.plan_coverage(repo, WEB_CMDS)
    path = tmp_path / f"{kind}.sh"
    path.write_text(check_script(kind, WEB_CMDS[kind].command, "mifal", rows))
    return path


def run(tmp_path: Path, repo: Path, *, changed: list[str] | None, uvx_out: str = "", uvx_code: int = 0, probe: bool = False,
        extra: dict[str, str] | None = None, kind: str = "lint") -> dict:
    env = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "STUB_UVX_OUT": str(tmp_path / "uvx.out"),
           "STUB_UVX_CODE": str(uvx_code), **(extra or {})}
    (tmp_path / "uvx.out").write_text(uvx_out)
    if changed is not None:
        listing = tmp_path / "changed.txt"
        listing.write_text("".join(f"{f}\n" for f in changed))
        env["MIFAL_CHANGED_FILES"] = str(listing)
    if probe:
        env["MIFAL_COVERAGE_PROBE"] = "1"
    proc = subprocess.run(["bash", str(script_for(tmp_path, repo, kind))], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_docs_only_diff_is_skipped_not_clean(tmp_path, repo):
    res = run(tmp_path, repo, changed=["docs/a.md", "README.md"])
    assert res["status"] == "pass"
    assert res["summary"] == "skipped: no code changed (docs only)"
    assert res["details"]["skipped"] is True
    assert {p["status"] for p in res["details"]["parts"]} == {"skipped"}


def test_typecheck_docs_only_is_skipped_too(tmp_path, repo):
    res = run(tmp_path, repo, changed=["docs/a.md"], kind="typecheck")
    assert res["summary"] == "skipped: no code changed (docs only)"


def test_python_change_runs_only_python_parts_and_names_them(tmp_path, repo):
    res = run(tmp_path, repo, changed=["server/app.py", "scripts/tool.py"])
    assert res["status"] == "pass"
    assert res["summary"] == "Python (scripts, server): 2 files clean · skipped: web (no changes)"


def test_web_and_python_change_reports_each_part(tmp_path, repo):
    res = run(tmp_path, repo, changed=["web/src/a.ts", "server/app.py"])
    assert res["summary"] == "web: clean · Python (server): 1 file clean · skipped: scripts (no changes)"


def test_undefined_name_in_a_changed_file_fails_naming_file_and_line(tmp_path, repo):
    res = run(tmp_path, repo, changed=["server/app.py"], uvx_out=RUFF_FINDING, uvx_code=1)
    assert res["status"] == "fail"
    assert "server/app.py:3" in res["summary"] and "F821" in res["summary"]
    assert res["details"]["findings"][0]["file"] == "server/app.py" and res["details"]["findings"][0]["line"] == 3


def test_a_finding_on_main_in_an_untouched_file_is_not_counted(tmp_path, repo):
    res = run(tmp_path, repo, changed=["server/app.py"], uvx_out=OLD_FINDING, uvx_code=1)
    assert res["status"] == "pass"
    assert "1 finding in files the diff did not change, not counted" in res["summary"]
    assert res["details"]["findings_not_counted"] == 1


def test_new_and_old_findings_fail_only_on_the_new_one(tmp_path, repo):
    res = run(tmp_path, repo, changed=["server/app.py"], uvx_out=RUFF_FINDING + OLD_FINDING, uvx_code=1)
    assert res["status"] == "fail"
    assert "server/old.py" not in res["summary"].split("·")[0] and "1 finding" in res["summary"]


def test_no_changed_file_list_runs_everything(tmp_path, repo):
    res = run(tmp_path, repo, changed=None, uvx_out=OLD_FINDING, uvx_code=1)
    assert res["status"] == "fail" and "server/old.py:9" in res["summary"]


def test_probe_counts_the_findings_on_main_and_never_fails_on_them(tmp_path, repo):
    res = run(tmp_path, repo, changed=None, uvx_out=RUFF_FINDING + OLD_FINDING, uvx_code=1, probe=True)
    assert res["status"] == "pass"
    assert "2 findings already on main, not counted" in res["summary"]
    assert {(p["part"], p["findings"]) for p in res["details"]["parts"] if p["language"] == "Python"} == {("server", 2), ("scripts", 0)}


def test_probe_fails_when_the_baseline_tool_cannot_run(tmp_path, repo):
    res = run(tmp_path, repo, changed=None, uvx_out="", uvx_code=2, probe=True)
    assert res["status"] == "fail" and "exit code 2" in res["summary"]


def test_repo_command_failure_fails_by_exit_code(tmp_path, repo):
    res = run(tmp_path, repo, changed=["web/src/a.ts"], extra={"STUB_NPM_CODE": "1"})
    assert res["status"] == "fail" and "web (exit code 1)" in res["summary"]


def test_missing_tool_is_an_environment_failure(tmp_path, repo):
    res = run(tmp_path, repo, changed=["server/app.py"], uvx_code=127)
    assert res["status"] == "fail" and res["category"] == "environment"


def test_override_env_replaces_everything(tmp_path, repo):
    res = run(tmp_path, repo, changed=["docs/a.md"], extra={"MIFAL_LINT_CMD": "echo custom"})
    assert res["status"] == "pass" and res["summary"] == "Lint clean" and res["details"]["command"] == "echo custom"


def test_single_repo_part_keeps_the_plain_script(tmp_path):
    root = tmp_path / "solo"
    (root / "web").mkdir(parents=True)
    (root / "web" / "package.json").write_text('{"scripts": {"lint": "x"}}')
    rows = parts.plan_coverage(root, {"lint": DetectedCommand(command="cd web && npm run lint", confidence="high")})
    assert check_script("lint", "cd web && npm run lint", "solo", rows) == check_script("lint", "cd web && npm run lint", "solo")


def test_generated_script_is_recognised_and_an_edit_is_not(tmp_path, repo):
    text = script_for(tmp_path, repo).read_text()
    assert is_generated_script("lint", text, "mifal")
    assert not is_generated_script("lint", text + "\n# mine\n", "mifal")
    plain = check_script("lint", "make lint", "mifal")
    assert is_generated_script("lint", plain, "mifal") and not is_generated_script("lint", plain + "echo\n", "mifal")
