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


def test_a_report_with_absolute_paths_is_made_relative_and_what_is_outside_is_dropped(project, tmp_path) -> None:
    inside = str(project.root.resolve() / "app" / "api.py")
    report = {"files": {inside: {"executed_lines": [1]}, "/somewhere/else/x.py": {"executed_lines": [1]}, "../up.py": {}, "app/b.py": {"executed_lines": [2]}}}
    clean = net_reach.relative_report(report, project.root)
    assert sorted(clean["files"]) == ["app/api.py", "app/b.py"]
    istanbul = {inside: {"statementMap": {}}, "/other/y.js": {"statementMap": {}}}
    assert list(net_reach.relative_report(istanbul, project.root)) == ["app/api.py"]


def test_a_recipe_runs_in_the_given_tree_and_never_in_the_repo(project, tmp_path) -> None:
    tree = tmp_path / "tree"
    (tree / CFG.folder / "harness").mkdir(parents=True)
    (tree / CFG.folder / "harness" / "harness.json").write_text(json.dumps({"reach": _recipe("import json, os, sys; json.dump({'cwd': os.getcwd()}, open(sys.argv[1], 'w'))".replace("sys.argv[1]", "'r.json'"), "r.json")}), encoding="utf-8")
    report, reason = net_reach.run_reach(project, CFG, "python", timeout=30, root=tree)
    assert reason == "" and report["cwd"] == str(tree.resolve())  # the manifest and the command are the tree's
    assert not (project.root / "r.json").exists()


def test_reach_per_scenario_runs_each_scenario_alone_and_records_what_it_reaches(project, tmp_path) -> None:
    script = (
        "import json, sys\n"
        "name = sys.argv[1].split('/')[-1]\n"
        "files = {'app/a.py': {'executed_lines': [1], 'missing_lines': []}} if name == 'a.spec.ts' else {'app/b.py': {'executed_lines': [1], 'missing_lines': []}}\n"
        "files['e2e/net/helper.py'] = {'executed_lines': [1], 'missing_lines': []}\n"
        "json.dump({'files': files}, open(sys.argv[2], 'w'))\n"
    )
    (project.root / "emit.py").write_text(script, encoding="utf-8")
    _manifest(project, {"python": {"command": f'"{PY}" emit.py {{scenarios}} {{report}}', "report": "reach.json"}})
    got = net_reach.per_scenario(project, CFG, "python", project.root, {"a.spec.ts": {"http_route:/a"}, "b.spec.ts": {"http_route:/b"}})
    assert got == {"a.spec.ts": {"files": ["app/a.py"], "surfaces": ["http_route:/a"]},
                   "b.spec.ts": {"files": ["app/b.py"], "surfaces": ["http_route:/b"]}}  # the net's own files are left out


def test_a_recipe_without_the_scenarios_placeholder_cannot_tell_scenarios_apart(project) -> None:
    _manifest(project, _recipe("pass"))
    assert net_reach.per_scenario(project, CFG, "python", project.root, {"a.spec.ts": set()}) is None
