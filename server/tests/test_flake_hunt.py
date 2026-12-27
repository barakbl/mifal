"""The nightly flake hunt is read into the flaky-test registry (flake_hunt.py): a failure of any pass is an occurrence with
`source: "nightly"` and its text; the hunt never needs a PR."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from engine_stubs import Harness

from mifal import flake_hunt, flaky
from mifal import merge_manager as mm
from mifal.runtime.ports import GhWorkflowRun, GitHubError

DATA = Path(__file__).parent / "data"
FAILED = (DATA / "junit_double_fail.xml").read_text()  # tests/test_b.py::test_bad failed
GREEN = '<testsuite><testcase classname="tests.test_b" name="test_ok" time="0.1"/></testsuite>'
BAD = "tests/test_b.py::test_bad"


def run(coro):
    return asyncio.run(coro)


def seed(h, run_id: int, sha: str, **reports: str) -> None:
    runs = h.gh.list_workflow_runs(flake_hunt.WORKFLOW, 10)
    h.gh.set_workflow_runs(flake_hunt.WORKFLOW, [GhWorkflowRun(id=run_id, head_sha=sha, url=f"https://x/runs/{run_id}",
                                                                conclusion="failure"), *runs])
    for mode, text in reports.items():
        h.gh.set_run_report(run_id, flake_hunt.artifact(mode), text)


def test_a_failure_of_a_pass_becomes_a_nightly_occurrence_with_its_text_once(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        seed(h, 11, "a" * 40, plain=GREEN, chaos=FAILED, random=GREEN)

        assert await flake_hunt.ingest(h.rt) == [BAD]
        assert await flake_hunt.ingest(h.rt) == []  # the same run is read once

        row = flaky.get(h.engine, BAD)
        occ = flaky.occurrences(row)
        assert len(occ) == 1 and occ[0]["source"] == "nightly" and occ[0]["head"] == "a" * 40
        assert occ[0]["pr"] is None and occ[0]["run_url"] == "https://x/runs/11"
        assert occ[0]["excerpt"].startswith("[chaos] ") and len(occ[0]["excerpt"]) > len("[chaos] ")

    run(main())


def test_three_nights_open_one_fix_ticket_and_a_green_night_records_nothing(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        seed(h, 11, "a" * 40, plain=FAILED, chaos=GREEN, random=GREEN)
        await flake_hunt.ingest(h.rt)
        seed(h, 12, "b" * 40, plain=GREEN, chaos=GREEN, random=GREEN)
        assert await flake_hunt.ingest(h.rt) == []
        assert flaky.get(h.engine, BAD).fix_ticket is None
        seed(h, 13, "c" * 40, plain=GREEN, chaos=GREEN, random=FAILED)
        await flake_hunt.ingest(h.rt)  # two different nights are two runs: the ticket opens (#726)

        row = flaky.get(h.engine, BAD)
        assert row.count == 2 and row.fix_ticket
        assert [i for i in h.gh.list_open_issues() if i.title.startswith("Fix flaky test")]

    run(main())


def test_a_run_without_reports_and_an_unreadable_report_are_skipped(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        seed(h, 11, "a" * 40, plain="not xml")
        assert await flake_hunt.ingest(h.rt) == []
        assert flaky.get(h.engine, BAD) is None

    run(main())


def test_a_repo_without_the_workflow_gives_nothing_and_a_warning(tmp_path, caplog, monkeypatch) -> None:
    def missing(*a, **k):
        raise GitHubError("GitHub returned HTTP 404 for GET actions/workflows/flake-hunt.yml/runs: Not Found")

    async def main():
        h = Harness(tmp_path)
        monkeypatch.setattr(h.gh, "list_workflow_runs", missing)
        with caplog.at_level("WARNING", logger="mifal.flaky"):
            assert await flake_hunt.ingest(h.rt) == []
        assert not [r for r in caplog.records if r.exc_info]
        assert any("cannot list" in r.getMessage() for r in caplog.records)
        assert mm.get_setting(h.engine, flake_hunt.STATE_KEY, None) is None

    run(main())


def new_report(*failures: dict) -> str:
    return json.dumps({"base": "b" * 40, "tests": [f["nodeid"] for f in failures], "runs": 300, "planned": 300,
                       "complete": True, "failures": list(failures)})


def test_a_failure_of_the_new_tests_job_is_a_nightly_occurrence_with_its_seed(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        seed(h, 11, "a" * 40, plain=GREEN)
        h.gh.set_run_report(11, flake_hunt.NEW_ARTIFACT,
                            new_report({"nodeid": BAD, "seed": 17, "failed_runs": 3, "text": "assert 3 == 4"}))
        assert await flake_hunt.ingest(h.rt) == [BAD]
        [occ] = flaky.occurrences(flaky.get(h.engine, BAD))
        assert occ["source"] == "nightly" and occ["seed"] == 17 and occ["excerpt"] == "[new] assert 3 == 4"

    run(main())


def test_a_test_found_by_both_the_suite_and_the_new_tests_job_keeps_the_entry_with_the_seed(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        seed(h, 11, "a" * 40, plain=FAILED)
        h.gh.set_run_report(11, flake_hunt.NEW_ARTIFACT, new_report({"nodeid": BAD, "seed": 5, "failed_runs": 1, "text": "x"}))
        assert await flake_hunt.ingest(h.rt) == [BAD]  # once
        [occ] = flaky.occurrences(flaky.get(h.engine, BAD))
        assert occ["seed"] == 5

    run(main())


def test_an_unreadable_new_tests_report_is_skipped_and_the_junit_passes_still_count(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        seed(h, 11, "a" * 40, plain=FAILED)
        h.gh.set_run_report(11, flake_hunt.NEW_ARTIFACT, "not json")
        assert await flake_hunt.ingest(h.rt) == [BAD]
        assert flaky.occurrences(flaky.get(h.engine, BAD))[0].get("seed") is None

    run(main())
