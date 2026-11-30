"""The server decides every move to Ready from the run state (docs/workflows.md "Moving cards"): a refused move
changes no labels and creates no run. A stale board (`expect`) is refused with the current card."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from engine_stubs import Harness, slow, wait_for
from test_api_integration import R, live  # noqa: F401 - the `live` fixture
from test_label_requests import coder_running, events, label_calls

from mifal.runtime.engine import MoveRefused
from mifal.schemas import ExpectedCard
from mifal.schemas import MoveIssueRequest as Move


def run(coro):
    return asyncio.run(coro)


def fake_latest(h: Harness, status: str, kind: str = "issue"):
    h.rt.index.latest_for_issue = lambda n: SimpleNamespace(status=status, kind=kind)  # type: ignore[method-assign]


@pytest.mark.parametrize("status", ["running", "waiting", "interrupted"])
def test_start_is_refused_while_a_run_is_active(tmp_path, status):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        fake_latest(h, status)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        assert exc.value.code == "run_active"
        assert str(exc.value) == f"#{n} is {status}. It goes back to Ready on its own if it fails."
        assert not label_calls(h, n) and h.gh.labels_of(n) == []
        await h.rt.stop()

    run(main())


def test_start_is_refused_with_a_before_too(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n, other = h.issue(labels=()), h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        calls = label_calls(h, n)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.move_issue(n, Move(to="ready", workflow="default", before=other))
        assert exc.value.code == "run_active"
        assert label_calls(h, n) == calls  # nothing changed
        await h.rt.stop()

    run(main())


def test_start_from_backlog_and_reorder_when_queued_are_allowed(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        a, b, c = h.issue(labels=()), h.issue(labels=()), h.issue(labels=())
        await h.rt.move_issue(a, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, a))
        await h.rt.move_issue(b, Move(to="ready", workflow="default"))
        await h.rt.move_issue(c, Move(to="ready", workflow="default"))
        assert h.record(b).status == "queued"
        await h.rt.move_issue(
            c, Move(to="ready", workflow="default", before=b, expect=ExpectedCard(column="ready", run_seq=1)),
        )
        await h.rt.stop()

    run(main())


def test_reorder_of_a_card_that_is_not_queued_is_refused(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        with pytest.raises(MoveRefused) as exc:
            await h.rt.move_issue(n, Move(to="ready", workflow="default", expect=ExpectedCard(column="ready")))
        assert exc.value.code == "not_in_ready"
        assert not label_calls(h, n) and not h.rt.index.active()
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_retry_from_failed_or_cancelled_is_allowed(tmp_path, status):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        fake_latest(h, status)
        await h.rt.move_issue(n, Move(to="ready", workflow="default", expect=ExpectedCard(column="failed", run_seq=1)))
        assert "mifal:ready" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_retry_refused_when_the_latest_run_did_not_fail(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        fake_latest(h, "succeeded")
        with pytest.raises(MoveRefused) as exc:
            await h.rt.move_issue(n, Move(to="ready", workflow="default", expect=ExpectedCard(column="failed")))
        assert exc.value.code == "not_failed"
        assert not label_calls(h, n)
        fake_latest(h, "running")
        with pytest.raises(MoveRefused) as exc2:
            await h.rt.move_issue(n, Move(to="ready", workflow="default", expect=ExpectedCard(column="failed")))
        assert exc2.value.code == "run_active"
        await h.rt.stop()

    run(main())


def test_return_to_backlog_still_cancels_and_releases(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        await h.rt.move_issue(n, Move(to="backlog"))
        assert h.record(n).status == "cancelled"
        assert not any(x.startswith("mifal:wf:") or x == "mifal:ready" for x in h.gh.labels_of(n))
        await h.rt.stop()

    run(main())


def test_ready_label_added_during_a_run_is_reverted_with_an_event(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        assert "mifal:ready" not in h.gh.labels_of(n)  # taken off once the run started
        await h.rt.sync_now()
        h.gh.add_labels(n, ["mifal:ready"])  # someone, from a stale page
        await h.rt.sync_now()
        assert "mifal:ready" not in h.gh.labels_of(n)
        ev = events(h, n, "label.reverted")
        assert len(ev) == 1 and "is running" in ev[0]["message"]
        await h.rt.stop()

    run(main())


def test_ready_label_of_a_queued_run_is_left_alone(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        a, b = h.issue(labels=()), h.issue(labels=())
        await h.rt.move_issue(a, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, a))
        await h.rt.move_issue(b, Move(to="ready", workflow="default"))
        await h.rt.sync_now()
        assert "mifal:ready" in h.gh.labels_of(b) and events(h, b, "label.reverted") == []
        await h.rt.stop()

    run(main())


def test_stale_expect_is_refused_with_the_current_card(live):  # noqa: F811
    live.post(f"{R}/sync")
    ok = live.post(
        f"{R}/issues/3/move",
        json={"to": "ready", "workflow": "default", "expect": {"column": "backlog", "run_seq": None}},
    )
    assert ok.status_code == 200
    # the board still thinks #4 is in Backlog, but it is not
    live.post(f"{R}/issues/4/move", json={"to": "ready", "workflow": "default"})
    r = live.post(
        f"{R}/issues/4/move",
        json={"to": "ready", "workflow": "default", "expect": {"column": "backlog", "run_seq": 0}},
    )
    assert r.status_code == 409
    body = r.json()
    assert body["reason"] == "stale" and body["code"] == "stale"
    assert body["card"]["number"] == 4 and body["card"]["column"] != "backlog"


def test_retry_stale_expect_and_coded_409s_over_http(live):  # noqa: F811
    live.post(f"{R}/sync")
    live.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
    # the board thought #3 was in Failed, but it is not (it is queued): stale, nothing happens
    r = live.post(
        f"{R}/issues/3/retry",
        json={"mode": "scratch", "workflow": "default", "expect": {"column": "failed", "run_seq": 1}},
    )
    assert r.status_code == 409
    assert r.json()["code"] == "stale" and r.json()["card"]["number"] == 3
    # without `expect`, a retry of a card with no failed run answers a coded 409
    r2 = live.post(f"{R}/issues/3/retry", json={"mode": "scratch"})
    assert r2.status_code == 409
    assert r2.json()["code"] in ("run_active", "not_failed")
