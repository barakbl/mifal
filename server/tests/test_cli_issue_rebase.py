"""`mifal issue rebase N` and the runtime call behind it (#1489): a PR that still carries a merged blocker's commits is
rebased onto the base branch. Real git with a bare origin and the fake GitHub (the harness of the stacked runs); the CLI
part runs against a scripted client."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
from cli_helpers import runner
from test_manager_rebase import stale_stack
from test_stacked_runs import fail_run, pr_of, remote, stacked_pair

from mifal import cli
from mifal.cli import app

A, B = 2, 3


def test_it_drops_the_blockers_commits_pushes_with_a_lease_and_retargets_the_pr(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)
        before = remote(h, "rev-parse", f"mifal/issue-{B}")
        preview = await h.rt.stack_rebase_preview(B)
        assert preview.case == "carried_from_merged" and preview.blocker == A
        assert len(preview.dropped) >= 1 and [c.subject for c in preview.kept]
        assert remote(h, "rev-parse", f"mifal/issue-{B}") == before  # the preview pushes nothing
        assert h.record(B).stack_on == A  # and records nothing
        done = await h.rt.stack_rebase(B)
        assert done.changed and done.case == "carried_from_merged" and done.resumed_seq is None
        assert done.kept_ref is not None and done.kept_ref.startswith("refs/mifal/replaced/")
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{B}") == "1"
        rb = h.record(B)
        assert rb.stack_on is None and rb.base_branch == "main" and pr_of(h, B).base == "main"
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_run_is_resumed_and_a_succeeded_one_is_left_as_it_is(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)
        resumed: list[tuple[int, str]] = []

        async def retry(number, mode, **kw):
            resumed.append((number, mode))
            return SimpleNamespace(seq=2, status="queued")

        monkeypatch.setattr(h.rt, "retry_issue", retry)
        fail_run(h, B)
        done = await h.rt.stack_rebase(B)
        assert resumed == [(B, "resume")] and done.resumed_seq == 2
        resumed.clear()
        again = await h.rt.stack_rebase(B)  # (the record still says failed, but nothing is carried now)
        assert again.case == "nothing_carried" and not again.changed
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_pushes_nothing_and_names_the_files(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        clone = stale_stack(h, A, B)
        clone.push_commit("main", f"f-{B}.txt", "somebody else's change\n")
        before = remote(h, "rev-parse", f"mifal/issue-{B}")
        with pytest.raises(ValueError, match=rf"conflicts in f-{B}\.txt; nothing was pushed"):
            await h.rt.stack_rebase(B)
        assert remote(h, "rev-parse", f"mifal/issue-{B}") == before
        assert h.record(B).stack_on == A
        await h.rt.stop()

    asyncio.run(main())


def test_failed_tests_push_nothing(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)
        before = remote(h, "rev-parse", f"mifal/issue-{B}")

        async def failing(rec, base_ref):
            return "test_x failed"

        monkeypatch.setattr(h.rt.stack, "_targeted_failure", failing)
        with pytest.raises(ValueError, match="tests failed.*nothing was pushed"):
            await h.rt.stack_rebase(B)
        assert remote(h, "rev-parse", f"mifal/issue-{B}") == before
        assert h.record(B).stack_on == A
        await h.rt.stop()

    asyncio.run(main())


def test_a_busy_run_and_a_ticket_without_a_pr_are_refused(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        rec = h.record(B)
        h.rt._run_tasks[(rec.ticket, rec.seq)] = object()  # noqa: SLF001 - an executor is working in the worktree
        try:
            with pytest.raises(ValueError, match="active"):
                await h.rt.stack_rebase(B)
        finally:
            h.rt._run_tasks.pop((rec.ticket, rec.seq), None)  # noqa: SLF001
        nopr = rec.model_copy(update={"pr": None})
        with pytest.raises(ValueError, match="no PR"):
            await h.rt.stack.rebase_onto_base(nopr)
        with pytest.raises(LookupError):
            await h.rt.stack_rebase(99)
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocker_that_has_not_merged_still_rebases_and_the_preview_warns(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        preview = await h.rt.stack_rebase_preview(B)
        assert preview.case == "blocker_not_merged" and preview.blocker == A
        assert any("no longer builds on #2" in w for w in preview.warnings)
        done = await h.rt.stack_rebase(B)
        assert done.changed and done.case == "blocker_not_merged"
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{B}") == "1"
        assert pr_of(h, B).base == "main"
        await h.rt.stop()

    asyncio.run(main())


def test_nothing_carried_changes_nothing_and_pushes_nothing(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)
        await h.rt.stack_rebase(B)
        head = remote(h, "rev-parse", f"mifal/issue-{B}")
        preview = await h.rt.stack_rebase_preview(B)
        assert preview.case == "nothing_carried" and preview.dropped == []
        done = await h.rt.stack_rebase(B)
        assert not done.changed and done.kept_ref is None
        assert remote(h, "rev-parse", f"mifal/issue-{B}") == head
        await h.rt.stop()

    asyncio.run(main())


# -- the command ------------------------------------------------------------------------------------------------

PREVIEW = {
    "case": "carried_from_merged", "blocker": 24, "base": "main", "branch": "mifal/issue-25",
    "dropped": [{"sha": "1a2b3c4", "subject": "Add the table (#24)"}],
    "kept": [{"sha": "5d6e7f8", "subject": "Show the table (#25)"}], "warnings": [],
}
RESULT = {**PREVIEW, "changed": True, "head": "9a8b7c6", "kept_ref": "refs/mifal/replaced/25-5d6e7f8", "resumed_seq": 2}


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def get(self, path: str) -> Any:
        self.calls.append(("GET", path))
        return PREVIEW

    def post_slow(self, path: str, timeout: float, body: Any = None) -> Any:
        self.calls.append(("POST", path))
        return RESULT


@pytest.fixture
def client(monkeypatch) -> FakeClient:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    c = FakeClient()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: c)
    return c


def test_dry_run_only_reads_and_lists_the_commits_it_would_drop(client):
    res = runner.invoke(app, ["issue", "rebase", "25", "--dry-run"])
    assert res.exit_code == 0, res.output
    assert client.calls == [("GET", "/issues/25/stack/rebase")]
    assert "carries commits of merged #24" in res.output and "1a2b3c4 Add the table (#24)" in res.output


def test_the_command_posts_and_prints_the_result(client):
    res = runner.invoke(app, ["issue", "rebase", "25"])
    assert res.exit_code == 0, res.output
    assert client.calls == [("POST", "/issues/25/stack/rebase")]
    assert "Rebased #25 onto main" in res.output and "Resumed as run 2" in res.output


def test_json_has_the_schema_and_the_fields(client):
    res = runner.invoke(app, ["issue", "rebase", "25", "--json"])
    assert res.exit_code == 0, res.output
    doc = json.loads(res.output)
    assert doc["schema"] == 1 and doc["ok"] is True and doc["case"] == "carried_from_merged" and doc["resumed_seq"] == 2
    dry = json.loads(runner.invoke(app, ["issue", "rebase", "25", "--dry-run", "--json"]).output)
    assert dry["dry_run"] is True and dry["dropped"][0]["sha"] == "1a2b3c4" and "head" not in dry


def test_a_mifal_agent_is_refused(client, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    res = runner.invoke(app, ["issue", "rebase", "25"])
    assert res.exit_code != 0 and client.calls == []


def test_a_run_that_cannot_resume_still_reports_the_rebase_with_a_warning(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)

        async def refuse(number, mode, **kw):
            raise ValueError("retries_exhausted")

        monkeypatch.setattr(h.rt, "retry_issue", refuse)
        fail_run(h, B)
        done = await h.rt.stack_rebase(B)  # the branch is pushed: this is a success, not a refusal
        assert done.changed and done.resumed_seq is None
        assert any("not resumed" in w and "retries_exhausted" in w for w in done.warnings)
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{B}") == "1"
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_as_one_sub_ticket_rebases_onto_its_umbrella_branch_not_main(tmp_path, monkeypatch):
    from mifal.runtime import integration

    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)
        monkeypatch.setattr(integration, "target_base", lambda engine, ticket: "mifal/umbrella-1")
        assert await h.rt.stack._rebase_base(h.record(B), h.rt.ports.github) == "mifal/umbrella-1"
        await h.rt.stop()

    asyncio.run(main())


def test_a_held_succeeded_run_is_released_but_not_started_again(tmp_path):
    from mifal.runtime.runindex import now_iso, save_record
    from mifal.schemas import StackHold

    async def main():
        h = await stacked_pair(tmp_path)
        stale_stack(h, A, B)
        rec = h.record(B)
        rec.stack_hold = StackHold(blocker=A, reason=f"Blocker #{A} failed", since=now_iso())
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        done = await h.rt.stack_rebase(B)
        assert done.changed and done.resumed_seq is None  # nothing was parked: no new run
        assert h.record(B).stack_hold is None
        assert h.paths.list_seqs(str(B)) == [1]
        await h.rt.stop()

    asyncio.run(main())
