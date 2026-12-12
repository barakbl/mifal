"""Reach recipe (#701): the harness manifest's `reach.<language>` command runs and its coverage report is read."""

from __future__ import annotations

import json
import sys

from mifal import net_gauges, net_reach
from mifal.schemas import NetConfig

CFG = NetConfig()
PY = sys.executable
REPORT = {"files": {"app/api.py": {"executed_lines": [1, 2], "missing_lines": [3, 4]}}}


def _manifest(project, reach) -> None:
    d = project.root / CFG.folder / "harness"
    d.mkdir(parents=True, exist_ok=True)
    (d / "harness.json").write_text(json.dumps({"reach": reach}), encoding="utf-8")


def _recipe(code: str, report: str = "reach.json") -> dict:
    return {"python": {"command": f'"{PY}" -c "{code}"', "report": report}}


def test_a_recipe_runs_and_its_report_feeds_the_reach_gauge(project) -> None:
    (project.root / "emit.py").write_text(f"import json, sys; json.dump({REPORT!r}, open(sys.argv[1], 'w'))", encoding="utf-8")
    _manifest(project, {"python": {"command": f'"{PY}" emit.py {{report}}', "report": "reach.json"}})
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=30)
    assert reason == "" and report == REPORT
    assert net_gauges.reach_pct("python", report) == 50.0


def test_no_manifest_or_no_entry_for_the_language(project) -> None:
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=5)
    assert report is None and "no harness manifest" in reason
    _manifest(project, _recipe("pass"))
    report, reason = net_reach.run_reach(project, CFG, "typescript", timeout=5)
    assert report is None and "no reach recipe for typescript" in reason


def test_a_failing_command_gives_its_last_stderr_lines(project) -> None:
    _manifest(project, _recipe("import sys; sys.stderr.write('boom'); sys.exit(3)"))
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=30)
    assert report is None and "exit 3" in reason and "boom" in reason


def test_a_missing_or_invalid_report(project) -> None:
    _manifest(project, _recipe("pass"))
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=30)
    assert report is None and "wrote no report" in reason
    _manifest(project, _recipe("open('{report}', 'w').write('nope')"))
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=30)
    assert report is None and "not valid JSON" in reason


def test_a_report_path_outside_the_repo_is_refused(project) -> None:
    _manifest(project, _recipe("pass", report="../escape.json"))
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=5)
    assert report is None and "leaves the repo" in reason


def test_a_stale_report_is_not_read(project) -> None:
    (project.root / "reach.json").write_text(json.dumps(REPORT), encoding="utf-8")
    _manifest(project, _recipe("pass"))
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=30)
    assert report is None and "wrote no report" in reason


def test_a_command_over_the_timeout_is_killed(project) -> None:
    marker = project.root / "survived"
    _manifest(project, _recipe(f"import time; time.sleep(30); open('{marker.as_posix()}', 'w')"))
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=1)
    assert report is None and "timed out" in reason
    assert not marker.exists()
