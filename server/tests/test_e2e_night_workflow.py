"""The night workflow for the browser tests (.github/workflows/e2e-night.yml, #1391): a schedule and a manual start, never
a pull request, never required, and the parts it runs are the parts the issue script waits for."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def triggers(wf: dict) -> dict:
    return wf.get("on", wf.get(True))  # YAML 1.1 reads a bare `on` as True


def test_the_night_runs_on_a_schedule_and_by_hand_and_never_for_a_pull_request() -> None:
    wf = load("e2e-night.yml")
    on = triggers(wf)
    assert set(on) == {"schedule", "workflow_dispatch"}  # no pull_request, no push: it cannot fail a PR
    assert len(on["schedule"]) == 1 and on["schedule"][0]["cron"]
    assert wf["permissions"] == {"contents": "read"}


def test_no_job_of_the_night_is_a_required_check() -> None:
    wf = load("e2e-night.yml")
    names = set(wf["jobs"]) | {j.get("name", "") for j in wf["jobs"].values()}
    protect = (ROOT / "scripts" / "protect-main.sh").read_text()
    contexts = re.search(r'"contexts":\s*\[(.*?)\]', protect, re.S)
    assert contexts, "protect-main.sh has its list of required checks"
    required = set(re.findall(r'"([^"]+)"', contexts.group(1)))
    assert required and not any(n.split(" (")[0] in required for n in names)
    # and the required job of the pull requests does not wait for the night
    assert not (set(load("ci.yml")["jobs"]["test"]["needs"]) & set(wf["jobs"]))


def test_the_parts_cover_both_projects_and_every_shard_once_and_match_what_the_script_waits_for() -> None:
    wf = load("e2e-night.yml")
    job = wf["jobs"]["e2e"]
    assert job["strategy"]["fail-fast"] is False and job["timeout-minutes"] <= 20
    include = job["strategy"]["matrix"]["include"]
    assert {i["project"] for i in include} == {"desktop-chromium", "mobile"}
    parts = set()
    for project in ("desktop-chromium", "mobile"):
        mine = [i for i in include if i["project"] == project]
        assert len({i["total"] for i in mine}) == 1
        assert sorted(i["shard"] for i in mine) == list(range(1, mine[0]["total"] + 1))  # every shard 1..n, once
        parts |= {f"{project}-{i['shard']}" for i in mine}
    assert len({i["port"] for i in include}) == len(include)  # each part has its own port block
    run = next(s["run"] for s in wf["jobs"]["e2e-night-issue"]["steps"] if "e2e_night.py" in s.get("run", ""))
    assert set(re.findall(r"--expect (\S+)", run)) == parts


def test_the_parts_write_the_names_the_script_reads_and_upload_them_also_when_a_test_failed() -> None:
    job = load("e2e-night.yml")["jobs"]["e2e"]
    run = next(s for s in job["steps"] if s.get("name") == "Run the browser tests")
    assert "--global-timeout=" in run["run"] and "--reporter=list,html,json" in run["run"] and "--retries=1" in run["run"]
    assert re.fullmatch(r".*/e2e-night-\$\{\{ matrix.project \}\}-\$\{\{ matrix.shard \}\}\.json", run["env"]["PLAYWRIGHT_JSON_OUTPUT_NAME"])
    uploads = [s for s in job["steps"] if "upload-artifact" in s.get("uses", "")]
    assert {s["with"]["name"].rsplit("-", 2)[0] for s in uploads} == {"e2e-night-json", "e2e-night-report"}
    assert all(s["if"] == "always()" for s in uploads)
    report = next(s for s in uploads if s["with"]["name"].startswith("e2e-night-report"))
    assert "web/playwright-report/" in report["with"]["path"] and "web/test-results/" in report["with"]["path"]


def test_only_the_issue_job_may_write_issues_and_a_branch_run_is_a_dry_run() -> None:
    wf = load("e2e-night.yml")
    assert "permissions" not in wf["jobs"]["e2e"]  # the top level gives it read-only
    issue = wf["jobs"]["e2e-night-issue"]
    assert issue["permissions"] == {"contents": "read", "issues": "write"}
    assert issue["needs"] == "e2e" and "cancelled()" in issue["if"]  # also when a part failed or broke
    step = next(s for s in issue["steps"] if "e2e_night.py" in s.get("run", ""))
    assert "refs/heads/main" in step["env"]["DRY_RUN"] and "--dry-run" in step["run"]
