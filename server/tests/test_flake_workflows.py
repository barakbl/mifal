"""The workflows that hunt flaky tests (.github/workflows): the nightly hunt cannot fail a PR, the stability job is not
required, and the retried-attempt file is uploaded."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from mifal import flake_hunt, merge_ci

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def triggers(wf: dict) -> dict:
    return wf.get("on", wf.get(True))  # YAML 1.1 reads a bare `on` as True


def test_the_nightly_hunt_runs_on_a_schedule_and_by_hand_and_never_for_a_pr() -> None:
    wf = load(flake_hunt.WORKFLOW)
    on = triggers(wf)
    assert set(on) == {"schedule", "workflow_dispatch"}  # no pull_request, no push: it cannot fail a PR
    assert wf["permissions"] == {"contents": "read"}


def test_the_hunt_runs_two_passes_a_night_and_chaos_by_hand_without_retries_and_uploads_each_report() -> None:
    job = load(flake_hunt.WORKFLOW)["jobs"]["hunt"]
    nightly, by_hand = re.findall(r"'(\[.*?\])'", job["strategy"]["matrix"]["mode"])
    assert "github.event_name == 'schedule' &&" in job["strategy"]["matrix"]["mode"]
    assert json.loads(nightly) == ["plain", "random"] and json.loads(by_hand) == list(flake_hunt.MODES)
    run = next(s["run"] for s in job["steps"] if s.get("name", "").startswith("Server tests"))
    assert "--reruns 0" in run and "-p chaos --chaos-delay 0.3" in run and "-p randomly --randomly-seed=" in run
    assert "echo" in run and "seed" in run  # the seed is printed
    names = {s["with"]["name"] for s in job["steps"] if "upload-artifact" in s.get("uses", "")}
    assert names == {"flake-hunt-${{ matrix.mode }}", "flake-hunt-rerun-text-${{ matrix.mode }}"}
    assert [flake_hunt.artifact(m) for m in flake_hunt.MODES] == ["flake-hunt-plain", "flake-hunt-chaos", "flake-hunt-random"]


def test_the_new_tests_job_runs_the_tests_of_the_last_week_with_many_seeds_in_30_minutes_and_uploads_its_report() -> None:
    job = load(flake_hunt.WORKFLOW)["jobs"]["new-tests"]
    assert job["timeout-minutes"] == 30
    assert next(s for s in job["steps"] if "checkout" in s.get("uses", ""))["with"]["fetch-depth"] == 0
    run = next(s["run"] for s in job["steps"] if s.get("name", "").startswith("Run the new tests"))
    assert "new_tests_hunt.py" in run and "--runs 300" in run and "--days 7" in run and "--budget-minutes 25" in run
    assert "-n auto" in run and "--reruns" not in run  # the script adds `--reruns 0` itself
    upload = next(s for s in job["steps"] if "upload-artifact" in s.get("uses", ""))
    assert upload["with"]["name"] == flake_hunt.NEW_ARTIFACT == "flake-hunt-new"
    assert set(flake_hunt.MODES) == {"plain", "chaos", "random"}  # the JUnit passes: the new report is not one of them


def test_the_stability_job_is_not_required_and_the_retried_attempt_text_is_uploaded() -> None:
    wf = load("ci.yml")
    job = wf["jobs"]["stability"]
    assert job["continue-on-error"] is True and "pull_request" in job["if"]
    assert "stability" not in wf["jobs"]["test"]["needs"]
    upload = next(s for s in job["steps"] if s.get("with", {}).get("name") == merge_ci.STABILITY_REPORT)
    assert "upload-artifact" in upload["uses"]
    server = {s.get("name"): s for s in wf["jobs"]["server"]["steps"]}
    assert server["Upload the failure text of the retried attempts"]["with"]["name"] == "server-rerun-text-shard-${{ matrix.shard }}"
    names = {s.get("with", {}).get("name") for s in wf["jobs"]["test"]["steps"]}
    assert merge_ci.RERUN_TEXT in names
