"""A sync pass publishes `board`/`runtime` only when it changed something; else a light `runtime` once a minute."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from engine_stubs import Harness

from mifal.runtime import engine as engine_mod
from mifal.runtime.ports import GitHubRateLimited


def run(coro):
    return asyncio.run(coro)


def _drain(q) -> list[dict]:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def _kinds(events: list[dict]) -> list[str]:
    return [e["type"] + (":light" if e.get("light") else "") for e in events if e["type"] in ("board", "runtime")]


async def _settled(tmp_path, **kw):
    """A started harness whose first passes are done, plus a queue of what is published from now on."""
    h = Harness(tmp_path, **kw)
    await h.rt.start()
    await h.rt.sync_now()
    await h.rt.sync_now()
    q = h.bus.subscribe()
    _drain(q)
    return h, q


def test_unchanged_passes_publish_no_board_and_at_most_one_light_runtime_a_minute(tmp_path, monkeypatch):
    async def main():
        h, q = await _settled(tmp_path)
        clock = [1_000_000.0]
        monkeypatch.setattr(engine_mod.time, "monotonic", lambda: clock[0])
        h.rt._last_runtime_at = clock[0]  # a publish just happened
        seen: list[str] = []
        for _ in range(10):  # 5 minutes at 2 passes a minute
            await h.rt.sync_now()
            seen += _kinds(_drain(q))
            clock[0] += 30
        assert "board" not in seen
        assert seen.count("runtime") == 0
        assert 4 <= seen.count("runtime:light") <= 5
        await h.rt.stop()

    run(main())


def test_two_quick_passes_publish_at_most_one_light_event(tmp_path, monkeypatch):
    async def main():
        h, q = await _settled(tmp_path)
        monkeypatch.setattr(engine_mod.time, "monotonic", lambda: 5_000_000.0)
        h.rt._last_runtime_at = 0.0
        for _ in range(5):
            await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["runtime:light"]
        await h.rt.stop()

    run(main())


def test_a_new_issue_and_a_label_change_publish_in_the_same_pass(tmp_path):
    async def main():
        h, q = await _settled(tmp_path)
        n = h.issue("Another", labels=())
        await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["board", "runtime"]
        h.gh.add_labels(n, ["bug"])
        await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["board", "runtime"]
        await h.rt.sync_now()
        assert "board" not in _kinds(_drain(q))
        await h.rt.stop()

    run(main())


def test_a_pr_state_change_is_published(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.sync_now()
        await h.rt.sync_now()
        q = h.bus.subscribe()
        _drain(q)
        pr = h.gh.find_pr(f"mifal/issue-{n}")
        assert pr is not None
        h.gh.merge_pr(pr.number)
        h.rt._syncer._cleanup_due = True  # PR states are read by the cleanup step, which is not due every pass
        await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["board", "runtime"]
        await h.rt.stop()

    run(main())


def test_a_sync_error_appearing_and_clearing_is_published(tmp_path):
    async def main():
        h, q = await _settled(tmp_path)
        real = h.gh.list_open_issues

        def boom(*a, **kw):
            raise RuntimeError("github is down")

        h.gh.list_open_issues = boom
        await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["board", "runtime"]
        await h.rt.sync_now()  # same error again: nothing new
        assert "board" not in _kinds(_drain(q))
        h.gh.list_open_issues = real
        await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["board", "runtime"]
        await h.rt.stop()

    run(main())


def test_a_rate_limit_pause_is_published(tmp_path):
    async def main():
        h, q = await _settled(tmp_path)
        reset = datetime.now(timezone.utc) + timedelta(minutes=20)

        def limited(*a, **kw):
            raise GitHubRateLimited("rate limit", reset)

        h.gh.list_open_issues = limited
        await h.rt.sync_now()
        assert _kinds(_drain(q)) == ["board", "runtime"]
        await h.rt.stop()

    run(main())
