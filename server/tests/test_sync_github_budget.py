"""The sync pass's GitHub budget: closed issues are read once, and a used-up rate limit pauses syncing."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from engine_stubs import Harness
from sqlmodel import Session

from mifal.db import IssueRow
from mifal.runtime import engine as engine_mod
from mifal.runtime.ports import GitHubRateLimited


def run(coro):
    return asyncio.run(coro)


def _count(obj, name: str) -> list[int]:
    """Wrap `obj.name` so each call is recorded; returns the call log."""
    calls: list[int] = []
    inner = getattr(obj, name)

    def wrapped(*a, **kw):
        calls.append(1)
        return inner(*a, **kw)

    setattr(obj, name, wrapped)
    return calls


def test_a_closed_issue_with_runs_is_read_from_github_once(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        h.gh.close_issue(n)
        reads = _count(h.gh, "get_issue")
        await h.rt.sync_now()
        assert len(reads) == 1  # it just closed: refresh it once
        for _ in range(3):
            await h.rt.sync_now()
        assert len(reads) == 1  # already closed: never fetched again
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).state == "closed"
        await h.rt.stop()

    run(main())


def test_a_used_up_rate_limit_pauses_syncing_until_the_reset(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        reset = datetime.now(timezone.utc) + timedelta(minutes=20)
        real = h.gh.list_open_issues

        def limited(*a, **kw):
            raise GitHubRateLimited("API rate limit exceeded for user ID 1.", reset_at=reset)

        h.gh.list_open_issues = limited  # type: ignore[method-assign]
        calls = _count(h.gh, "list_open_issues")
        st = await h.rt.sync_now()
        assert len(calls) == 1
        resumes = (reset + timedelta(seconds=5)).astimezone().strftime("%H:%M")
        assert st.sync_error is not None and "rate limit" in st.sync_error and f"resumes at {resumes}" in st.sync_error
        for _ in range(3):  # the poll loop and the board's Sync button both wait for the reset
            st = await h.rt.sync_now()
        assert len(calls) == 1 and st.sync_error is not None and "resumes at" in st.sync_error

        h.gh.list_open_issues = real  # type: ignore[method-assign]
        h.rt._sync_paused_until = datetime.now(timezone.utc) - timedelta(seconds=1)  # the reset time has passed
        st = await h.rt.sync_now()
        assert st.sync_error is None and h.rt._sync_paused_until is None
        await h.rt.stop()

    run(main())


def test_a_rate_limit_without_a_reset_time_backs_off_a_minute(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()

        def limited(*a, **kw):
            raise GitHubRateLimited("You have exceeded a secondary rate limit.")

        h.gh.list_open_issues = limited  # type: ignore[method-assign]
        before = datetime.now(timezone.utc)
        await h.rt.sync_now()
        paused = h.rt._sync_paused_until
        assert paused is not None
        assert before + engine_mod.RATE_LIMIT_BACKOFF <= paused <= datetime.now(timezone.utc) + engine_mod.RATE_LIMIT_BACKOFF + timedelta(seconds=6)
        await h.rt.stop()

    run(main())
