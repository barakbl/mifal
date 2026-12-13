"""Safety net intake (docs/safety-net.md): a `safety-net` label on an issue, or a move onto the Safety net board, starts a
net through `NetService.start` (the same call the dialog makes); the umbrella then parks at the board's Safety net stage."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..net_service import UMBRELLA_LABEL, NetError, NetService
from ..schemas import CloseReviewRequest, MoveIssueRequest, NetView, StartNetRequest

if TYPE_CHECKING:
    from .engine import Runtime
    from .ports import GhIssue, GitHub

log = logging.getLogger("mifal.net")

NET_WORKFLOW_TYPE = "net"
#: hidden marker of the one comment that tells the issue's author their net waits for the running one
WAITING_MARKER = "<!-- mifal:net-waiting -->"


async def start_for_issue(rt: Runtime, gh: GitHub, number: int) -> NetView:
    """Start a whole-repo net on issue `number` (it becomes the umbrella). Idempotent: an issue that already has a net
    returns it. `NetError` (409 `net_running`) when another net is running."""
    service = NetService(rt.project, gh)
    return await asyncio.to_thread(service.start, StartNetRequest(scope="repo", issue=number))


def net_workflow_id(rt: Runtime) -> str | None:
    """The first active workflow of type `net` (the Safety net board), or None."""
    return next((wid for wid, (meta, _) in rt.active_graphs().items() if meta.type == NET_WORKFLOW_TYPE), None)


async def sync_pass(rt: Runtime, gh: GitHub, issues: list[GhIssue], may_touch: Callable[[int], bool]) -> None:
    """Start a net for every open issue labelled `safety-net` that has none, and park each umbrella at the Safety net
    stage. A failing issue is logged and retried by the next pass; it never fails the sync."""
    service = NetService(rt.project, gh)
    for issue in issues:
        if issue.state != "open" or UMBRELLA_LABEL not in issue.labels or not may_touch(issue.number):
            continue
        try:
            if not (service._dir / f"{issue.number}.json").is_file():
                await start_for_issue(rt, gh, issue.number)
            await _park(rt, issue.number, service)
        except NetError as exc:
            log.info("safety net on #%s: %s", issue.number, exc)
            if exc.reason == "net_running":
                await _say_waiting(gh, issue.number, exc.extra.get("issue"))
        except Exception:  # noqa: BLE001 - one issue must not fail the pass
            log.warning("could not start the safety net on #%s", issue.number, exc_info=True)
    await release_closed(rt, service)


async def _say_waiting(gh: GitHub, number: int, running: object) -> None:
    """Comment once on the issue that its net waits for the running one (the marker makes it idempotent, also across
    restarts). A failure is logged: the next pass tries again."""
    try:
        detail = await asyncio.to_thread(gh.get_issue, number)
        if any(WAITING_MARKER in c.body for c in detail.comments):
            return
        which = f"Safety net #{running}" if running else "Another safety net"
        await asyncio.to_thread(
            gh.create_comment, number,
            f"{WAITING_MARKER}\n{which} is running, so the safety net for this issue waits. It starts when that one finishes.",
        )
    except Exception:  # noqa: BLE001 - the comment is a courtesy; the pass goes on
        log.info("could not tell #%s that its safety net waits", number, exc_info=True)


async def release_closed(rt: Runtime, service: NetService) -> None:
    """A closed net no longer needs its parked umbrella: end the waiting `net` run (like "Close design") and close the
    umbrella issue, so the card leaves the Review column. Retried by the next pass on failure."""
    for net in service.list():
        if net.state != "closed":
            continue
        latest = rt.index.latest_for_issue(net.issue)
        if latest is None or latest.status != "waiting":
            continue
        step = next((s for s in latest.steps if s.status == "waiting" and s.review is not None), None)
        if step is None or step.review.kind != "net":
            continue
        failed: set[int] = rt.__dict__.setdefault("_net_release_failed", set())
        try:
            await rt.close_review(net.issue, CloseReviewRequest(note="The safety net is closed."))
            failed.discard(net.issue)
        except Exception as exc:  # noqa: BLE001 - one net must not fail the pass
            if net.issue in failed:
                log.debug("still could not release the umbrella of closed net #%s: %s", net.issue, exc)
            else:
                failed.add(net.issue)  # once per net: the same failure on every sync pass says nothing new
                already_closed = await _issue_closed(service, net.issue)
                if already_closed:
                    log.info("the umbrella issue #%s of closed net is already closed: %s", net.issue, exc)
                else:
                    log.warning("could not release the umbrella of closed net #%s", net.issue, exc_info=True)


async def _issue_closed(service: NetService, number: int) -> bool:
    try:
        return (await asyncio.to_thread(service.github.get_issue, number)).state == "closed"
    except Exception:  # noqa: BLE001 - unknown: the caller logs the failure as a warning
        return False


async def _park(rt: Runtime, number: int, service: NetService) -> None:
    """Queue the umbrella on the Safety net board once (a run, or a claim by another workflow, means it is placed)."""
    workflow = net_workflow_id(rt)
    if workflow is None or service.get(number).state == "closed":
        return
    if rt.index.latest_for_issue(number) is not None or rt._owner_of(number) is not None:
        return
    await rt.move_issue(number, MoveIssueRequest(to="ready", workflow=workflow))
