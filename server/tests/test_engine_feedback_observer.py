from __future__ import annotations

import asyncio
import json
import os
import socket

import pytest
from engine_stubs import Harness, slow, wait_for
from sqlmodel import Session, delete

from mifal.db import RunRow
from mifal.runtime import requests as req
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import MoveIssueRequest


def run(coro):
    return asyncio.run(coro)


def test_feedback_run_replies_on_same_pr_and_dedupes(tmp_path):
    async def main():
        h = Harness(tmp_path)
        sent: list[tuple[int, str]] = []
        original = h.gh.create_comment

        def spy(number: int, body: str) -> int:
            sent.append((number, body))
            return original(number, body)

        h.gh.create_comment = spy  # type: ignore[method-assign]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        pr = h.gh.state.prs[0]
        h.gh.add_review(pr.number, "COMMENTED", author="bob", body="looks fine")
        h.gh.add_review(pr.number, "CHANGES_REQUESTED", author="mifal-bot", body="my own review")
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == [1]  # nobody actionable yet
        h.gh.add_review(pr.number, "CHANGES_REQUESTED", author="alice", body="Please rename the helper")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.seq == 2 and rec.kind == "feedback" and rec.status == "succeeded", rec.error
        assert rec.feedback.reviewer == "alice" and rec.feedback.pr_number == pr.number
        assert rec.steps[0].node_name == "Coder"  # second agent in flow order
        assert len(h.gh.state.prs) == 1 and rec.pr.number == pr.number
        assert rec.pr.url == pr.url  # the board's PR link (it was "", which reloaded the board)
        replies = [b for num, b in sent if num == pr.number]
        assert len(replies) == 1 and "addressed the review from @alice" in replies[0]
        prompt = (h.paths.step_dir(str(n), 2, rec.steps[0].id) / "prompt.md").read_text()
        assert "Please rename the helper" in prompt
        assert set(h.labels(n)) == {"mifal:done"}
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == [1, 2]  # deduped
        await h.rt.stop()

    run(main())


def test_merged_pr_removes_worktree(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.paths.worktree(str(n)).exists()
        h.gh.merge_pr(h.gh.state.prs[0].number)
        h.rt._syncer._last_cleanup -= 601  # cleanup runs every 10 minutes
        await h.rt.sync_now()
        assert not h.paths.worktree(str(n)).exists()
        await h.rt.stop()

    run(main())


def test_closed_issue_with_runs_stays_closed(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        other = h.issue("other", labels=())
        await h.run_to_idle()
        h.gh.close_issue(n)
        h.gh.close_issue(other)
        await h.rt.sync_now()
        with Session(h.engine) as s:
            assert s.get(__import__("mifal.db", fromlist=["IssueRow"]).IssueRow, n).state == "closed"
            assert s.get(__import__("mifal.db", fromlist=["IssueRow"]).IssueRow, other) is None
        await h.rt.stop()

    run(main())


def test_observer_mode_and_forwarded_cancel(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        obs = h.make_runtime(mode="headless")
        await obs.start()
        st = obs.status()
        assert st.state == "external" and "mifal ui" in st.external_owner and not obs.is_owner
        assert h.rt.status().state == "running"
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(lambda: any(s.node_name == "Coder" and s.status == "running" for s in h.record(n).steps) if h.paths.list_seqs(str(n)) else False)
        summary = await obs.cancel_issue(n)
        assert summary.status == "running"  # the owner has not acted yet
        assert list(h.paths.requests_dir.glob("*.json")) or h.paths.cancel_flag(str(n), 1).exists()
        await h.rt.run_until_idle(10)
        assert h.record(n).status == "cancelled"
        assert not list(h.paths.requests_dir.glob("*.json"))
        # an observer moves issues straight on GitHub
        m = h.issue("another", labels=())
        await obs.move_issue(m, MoveIssueRequest(to="ready", workflow="default"))
        assert "mifal:ready" in h.labels(m)
        assert obs.index.active() == []  # only the owner queues runs
        with pytest.raises(LookupError):
            await obs.cancel_issue(9999)
        await obs.stop()
        await h.rt.stop()
        assert not h.paths.lock.exists()

    run(main())


def test_observer_forwards_retry_and_explore(tmp_path):
    async def main():
        h = Harness(tmp_path, checks=__import__("engine_stubs").ScriptedChecks({"run-tests.sh": ["fail"]}))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        h.checks.results = {}
        obs = h.make_runtime(mode="headless")
        await obs.start()
        s = await obs.retry_issue(n, "scratch")
        assert s.status == "queued" and s.seq == 2
        ex = await obs.start_explore()
        assert ex.ticket == "explore" and ex.status == "queued"
        await wait_for(lambda: not list(h.paths.requests_dir.glob("*.json")), 30)
        await h.rt.run_until_idle(120)
        assert h.record(n, 2).status == "succeeded"
        assert h.record("explore").status == "succeeded"
        await obs.stop()
        await h.rt.stop()

    run(main())


def test_run_until_idle_waits_for_a_taken_request(tmp_path):
    """take_requests deletes a request's file before it is handled; idle must not be declared in between."""
    async def main():
        h = Harness(tmp_path, checks=__import__("engine_stubs").ScriptedChecks({"run-tests.sh": ["fail"]}))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        h.checks.results = {}
        handle = h.rt._handle_request

        async def slow_handle(r):
            await asyncio.sleep(0.5)  # a slow runner: the file is gone, the retry not queued yet
            await handle(r)

        h.rt._handle_request = slow_handle  # type: ignore[method-assign]
        obs = h.make_runtime(mode="headless")
        await obs.start()
        await obs.retry_issue(n, "scratch")
        await wait_for(lambda: not list(h.paths.requests_dir.glob("*.json")), 30)
        await h.rt.run_until_idle(60)
        assert h.record(n, 2).status == "succeeded"
        await obs.stop()
        await h.rt.stop()

    run(main())


def test_lock_stale_takeover_and_live_owner(tmp_path):
    from mifal.config import load_project
    from mifal.initialize import seed_repo

    seed_repo(load_project(tmp_path / "p"))
    paths = RuntimePaths(load_project(tmp_path / "p"))
    paths.lock.parent.mkdir(parents=True, exist_ok=True)
    paths.lock.write_text(json.dumps({"pid": 2**22 + 12345, "host": socket.gethostname(), "mode": "ui", "started_at": "x"}))
    ok, info = req.acquire_lock(paths, "headless")
    assert ok and info.pid == os.getpid()
    ok2, other = req.acquire_lock(paths, "ui")  # we are alive: second acquire loses
    assert not ok2 and other.pid == os.getpid() and other.describe().startswith("mifal run")
    req.release_lock(paths, info)
    assert not paths.lock.exists()
    paths.lock.write_text("garbage")
    assert req.acquire_lock(paths, "ui")[0]
    # another host's lock is never stolen
    paths.lock.write_text(json.dumps({"pid": 1, "host": "elsewhere", "mode": "ui", "started_at": "x"}))
    assert not req.acquire_lock(paths, "ui")[0]


def test_reindex_rebuilds_table_from_files(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        before = h.rt.index.list()
        assert len(before) == 1 and before[0].status == "succeeded"
        with Session(h.engine) as s:
            s.exec(delete(RunRow))
            s.commit()
        assert h.rt.index.list() == []
        bad = h.paths.run_dir("77", 1)
        bad.mkdir(parents=True)
        (bad / "run.json").write_text("{not json")
        h.rt.index.reindex()
        after = h.rt.index.list()
        assert [r.model_dump() for r in after] == [r.model_dump() for r in before]
        assert h.rt.index.latest_for_issue(n).seq == 1 and h.rt.index.list(ticket="42") == []
        with pytest.raises(FileNotFoundError):
            h.rt.index.load("5", 1)
        await h.rt.stop()

    run(main())


def test_conflict_run_merges_the_base_in_and_runs_the_checks_again(tmp_path):
    from engine_stubs import sh

    from mifal import merge_manager

    async def main():
        h = Harness(tmp_path, responses=[{
            "match": {"role": "coder"}, "text": "Done.", "edits": [{"path": "MIFAL_FAKE.md", "content": "both\n"}],
        }])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        pr = h.gh.state.prs[0]
        other = tmp_path / "other"  # main moves on and touches the file the Coder added: add/add conflict
        sh("git", "clone", "-q", str(h.bare), str(other), cwd=tmp_path)
        sh("git", "config", "user.email", "t@example.com", cwd=other)
        sh("git", "config", "user.name", "Test", cwd=other)
        (other / "MIFAL_FAKE.md").write_text("from main\n")
        sh("git", "add", "-A", cwd=other)
        sh("git", "commit", "-qm", "main change", cwd=other)
        sh("git", "fetch", "-q", str(other), "+HEAD:refs/heads/main", cwd=h.bare)  # main moves on in origin
        sent: list[tuple[int, str]] = []
        original = h.gh.create_comment
        h.gh.create_comment = lambda num, body: (sent.append((num, body)), original(num, body))[1]  # type: ignore[method-assign]
        assert await h.rt.start_conflict_run(n, pr.number, "default") is True
        assert merge_manager.conflict_holds(h.engine) == {n: {"pr": pr.number, "run": 2}}
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.seq == 2 and rec.kind == "feedback" and rec.feedback.kind == "conflict"
        assert rec.status == "succeeded", rec.error
        assert [s.node_name for s in rec.steps][0] == "Coder" and len(h.gh.state.prs) == 1
        assert rec.pr is not None and rec.pr.url == pr.url
        # the commit is recalculated by the conflict run: it is the head that was pushed (the fake Coder's resolution
        # equals the old content, so the commit itself may be the same as the first run's)
        assert rec.verified_sha
        assert rec.verified_sha == sh("git", "rev-parse", f"mifal/issue-{n}", cwd=h.bare)
        prompt = (h.paths.step_dir(str(n), 2, rec.steps[0].id) / "prompt.md").read_text()
        assert "## Merge conflict" in prompt and "- `MIFAL_FAKE.md`" in prompt
        assert any("resolved the merge conflicts with `main`" in b for num, b in sent if num == pr.number)
        assert any("Merged main into" in e["message"] for e in h.events(n))
        # the hold stays until the PR is merged: a fresh task would not start meanwhile
        assert merge_manager.active_conflict_holds(h.engine, h.rt.index) == [n]
        await h.rt.stop()

    run(main())


def test_conflict_run_fails_when_the_coder_leaves_conflict_markers(tmp_path):
    from engine_stubs import sh

    from mifal import merge_manager

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        pr = h.gh.state.prs[0]
        other = tmp_path / "other"  # main moves on and touches the file the Coder added: add/add conflict
        sh("git", "clone", "-q", str(h.bare), str(other), cwd=tmp_path)
        sh("git", "config", "user.email", "t@example.com", cwd=other)
        sh("git", "config", "user.name", "Test", cwd=other)
        (other / "MIFAL_FAKE.md").write_text("from main\n")
        sh("git", "add", "-A", cwd=other)
        sh("git", "commit", "-qm", "main change", cwd=other)
        sh("git", "fetch", "-q", str(other), "+HEAD:refs/heads/main", cwd=h.bare)  # main moves on in origin
        sent: list[tuple[int, str]] = []
        original = h.gh.create_comment
        h.gh.create_comment = lambda num, body: (sent.append((num, body)), original(num, body))[1]  # type: ignore[method-assign]
        assert await h.rt.start_conflict_run(n, pr.number, "default") is True
        assert merge_manager.conflict_holds(h.engine) == {n: {"pr": pr.number, "run": 2}}
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "invalid_output"
        assert "MIFAL_FAKE.md" in rec.error.message
        assert merge_manager.active_conflict_holds(h.engine, h.rt.index) == []  # failed: the hold is released
        await h.rt.stop()

    run(main())


def test_a_stored_run_without_a_pr_url_gets_one_from_its_issue():
    """Feedback runs stored before the fix have `pr.url == ""`: loading them fills it in from the issue's repo."""
    from mifal.schemas import RunRecord

    base = {"ticket": "29", "seq": 6, "kind": "feedback", "created_at": "2026-11-26T00:00:00+00:00",
            "issue": {"number": 29, "title": "t", "url": "https://github.com/acme/widgets/issues/29"}}
    rec = RunRecord.model_validate({**base, "pr": {"number": 83, "url": ""}})
    assert rec.pr is not None and rec.pr.url == "https://github.com/acme/widgets/pull/83"
    kept = RunRecord.model_validate({**base, "pr": {"number": 83, "url": "https://example.test/pr/83"}})
    assert kept.pr is not None and kept.pr.url == "https://example.test/pr/83"
    odd = RunRecord.model_validate({**base, "issue": {**base["issue"], "url": "u"}, "pr": {"number": 83, "url": ""}})
    assert odd.pr is not None and odd.pr.url == ""
