"""Hand edits of mifal labels on GitHub are requests (docs/workflows.md §4, docs/phase2.md §4).

The local run state is the truth. A person who edits a mifal label on GitHub asks for something; sync either applies it
exactly as the same action in the UI would be, or puts the label back and says why in one comment (marker
`<!-- mifal:label-reverted -->`):

- the claim `mifal:wf:<id>`: with no active run it is the UI's move to that workflow (`Runtime.claim_issue`); with a
  started run, an unknown workflow or two claim labels it is reverted;
- the trigger (`mifal:ready`) removed from a queued run that has not started: the run is cancelled, back to Backlog;
- the output labels (in-progress, done, failed, edge labels, risk, needs-input): put back to what the latest run says;
- the node label of the node that owns the active run.

Everything here is guarded by `Syncer._may_touch`, so mifal's own label changes and mutations in flight are never read
as hand edits."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from .states import can_hold_label_request, is_in_flight, is_settled
from ..db import IssueRow
from ..graph import load_graph_file
from ..schemas import MoveIssueRequest, RunRecord, WorkflowMeta, WorkflowVersion
from ..settings import load_settings
from ..workflows import WorkflowNotFound, claim_label
from .labels import FAILED, IN_PROGRESS, NEEDS_INPUT, RISK_PREFIX, final_label, trigger_label
from .nodes import ensure_node_label
from .ports import GhIssue, GitHub
from .runindex import append_event

if TYPE_CHECKING:
    from .engine import Runtime
    from .sync import Syncer

log = logging.getLogger("mifal.runtime")

MARKER = "<!-- mifal:label-reverted -->"
CLAIM_PREFIX = "mifal:wf:"

#: statuses whose labels are reconciled: nothing is changing them (a running or queued run is mid-update)
_RUN_KINDS = ("issue", "feedback")


@dataclass(frozen=True)
class ClaimRequest:
    """A claim label on GitHub that is not the local claim: `claims` are the workflow ids of every `mifal:wf:*` label
    on the issue, `local` the local claim (None = unclaimed)."""

    number: int
    claims: tuple[str, ...]
    local: str | None
    labels: tuple[str, ...]  # every label of the issue in the snapshot


def claim_ids(labels: list[str]) -> list[str]:
    """The workflow ids of every `mifal:wf:<id>` label, in order."""
    return [x[len(CLAIM_PREFIX):] for x in labels if x.startswith(CLAIM_PREFIX) and len(x) > len(CLAIM_PREFIX)]


class LabelReconciler:
    def __init__(self, syncer: Syncer) -> None:
        self.sync = syncer
        self.rt: Runtime = syncer.rt
        self._status_seen: dict[int, tuple] = {}  # issue -> the status difference seen on the previous pass

    async def run(
        self, gh: GitHub, issues: list[GhIssue], active: dict[str, tuple[WorkflowMeta, WorkflowVersion]],
        claims: list[ClaimRequest], trigger_removed: list[int], trigger_added: list[int] | None = None,
    ) -> None:
        """One pass. A failing issue is logged and retried by the next pass; it never fails the sync."""
        handled: set[int] = set()
        for req in claims:
            handled.add(req.number)
            await self._guarded(req.number, self._claim, gh, req, active)
        for number in trigger_removed:
            if number not in handled and self.sync._may_touch(number):
                handled.add(number)
                await self._guarded(number, self._trigger_removed, number)
        for number in trigger_added or []:
            if number not in handled and self.sync._may_touch(number):
                handled.add(number)
                await self._guarded(number, self._trigger_added, gh, number)
        by_number = {i.number: i for i in issues}
        locked = load_settings(self.rt.project).labels_locked
        node = load_settings(self.rt.project).node_name
        for issue in issues:
            if issue.number in handled or not self.sync._may_touch(issue.number):
                continue
            if await self._guarded(issue.number, self._status, gh, issue, active, locked):
                handled.add(issue.number)
        if node:
            await self._node_labels(gh, by_number, node, handled)
        self._clear_signatures(by_number, handled)

    async def _guarded(self, number: int, fn, *args) -> bool:  # noqa: ANN001
        try:
            return bool(await fn(*args))
        except Exception as exc:  # noqa: BLE001 - one issue must not fail the pass; the next pass retries
            log.warning("could not reconcile the labels of #%s: %s", number, exc)
            return False

    # ---- claims -----------------------------------------------------------------------------------------

    async def _claim(self, gh: GitHub, req: ClaimRequest, active: dict) -> bool:
        from .engine import WorkflowInactive

        number, rt = req.number, self.rt
        known = rt.store.ids()
        foreign = [c for c in req.claims if c != req.local]
        labels = ", ".join(f"`{claim_label(c).replace('`', '')}`" for c in foreign)
        #: the one workflow a clean swap names; two claim labels or an unknown workflow are never a move
        target = foreign[0] if len(req.claims) == 1 and foreign and foreign[0] in known else None
        current = rt._active_run(number)
        # a queued run that has not started is cancelled by the move, as the UI's move does; any other active run stays
        started = current is not None and not (current.status == "queued" and not current.started_at and current.kind == "issue")
        if started:
            reason = f"running in {req.local}"
            note = f"#{number} is running in {req.local}; to move it, cancel the run or move it from the board."
        elif req.local is None:
            reason = "claim labels are locked"
            note = f"#{number} is not claimed by a workflow, and mifal sets claim labels (setting \"Only mifal changes labels\"); use the board."
        elif target is None:
            reason = f"claimed by {req.local}"
            note = (
                f"#{number} is claimed by {req.local}. A `mifal:wf:` label must name exactly one existing workflow; "
                "to move the issue, use the board."
            )
        else:
            if target in active:
                try:
                    await rt.claim_issue(number, target)
                except (WorkflowInactive, WorkflowNotFound):
                    pass  # deactivated meanwhile: reverted below
                else:
                    self._event(number, f"Label {labels} added on GitHub: applied (moved to {target})")
                    return True
            reason = f"{target} is not active"
            note = f"#{number} is claimed by {req.local}, and {target} is not active; to move it, use the board."
        await self._revert_claim(gh, req, note, reason, labels)
        return True

    async def _revert_claim(self, gh: GitHub, req: ClaimRequest, note: str, reason: str, labels: str) -> None:
        number = req.number
        keep = claim_label(req.local) if req.local else None
        remove = [x for x in req.labels if x.startswith(CLAIM_PREFIX) and x != keep]
        if remove:
            await asyncio.to_thread(gh.remove_labels, number, remove)
        add = [keep] if keep and keep not in req.labels else []
        if add:
            await asyncio.to_thread(gh.add_labels, number, add)
        self._patch_cache(number, remove, add)
        self._event(number, f"Label {labels} added on GitHub: reverted ({reason})")
        await self._comment(gh, number, note, "|".join(sorted([*remove, *(f"+{a}" for a in add)])))

    # ---- the trigger ------------------------------------------------------------------------------------

    async def _trigger_removed(self, number: int) -> bool:
        """`mifal:ready` was taken off an issue whose run has not started: cancel it like "Return to Backlog"."""
        rt = self.rt
        latest = rt.index.latest_for_issue(number)
        if latest is None or latest.kind != "issue" or latest.status != "queued" or latest.started_at:
            return False  # a started run already lost its trigger label (`labels.on_start`)
        if (latest.ticket, latest.seq) in rt._run_tasks:
            return False  # launched, and its start is what took the label off (`started_at` is set a moment later)
        await rt.move_issue(number, MoveIssueRequest(to="backlog"))
        self._event(number, "Label `mifal:ready` removed on GitHub: applied (queued run cancelled, back to Backlog)", run=latest)
        return True

    async def _trigger_added(self, gh: GitHub, number: int) -> bool:
        """`mifal:ready` was added on GitHub while a run is active: the same as a refused move (`run_active`). A queued
        run is a legitimate Ready card, so its label stays."""
        rt = self.rt
        latest = rt.index.latest_for_issue(number)
        if latest is None or latest.kind not in _RUN_KINDS or not can_hold_label_request(latest.status):
            return False
        with Session(rt.engine) as s:
            row = s.get(IssueRow, number)
            owner = row.workflow_id if row is not None else None
        if owner is None:
            return False
        trigger = next((trigger_label(v.graph) for wid, (_, v) in rt.active_graphs().items() if wid == owner), None)
        if trigger is None:
            return False
        await asyncio.to_thread(gh.remove_labels, number, [trigger])
        self._patch_cache(number, [trigger], [])
        message = f"#{number} is {latest.status}. It goes back to Ready on its own if it fails."
        self._event(number, f"Label `{trigger}` added on GitHub: reverted ({message[:-len(' It goes back to Ready on its own if it fails.')]})", run=latest, type="label.reverted")
        await self._comment(gh, number, f"{message} The `{trigger}` label was removed.", f"-{trigger}")
        return True

    # ---- output labels ----------------------------------------------------------------------------------

    async def _status(self, gh: GitHub, issue: GhIssue, active: dict, locked: bool) -> bool:
        """Put the output labels back to what the latest run says (one add and one remove call at most)."""
        rt = self.rt
        number = issue.number
        with Session(rt.engine) as s:
            row = s.get(IssueRow, number)
            owner = row.workflow_id if row is not None else None
        if owner is None or issue.state != "open":
            return False
        latest = rt.index.latest_for_issue(number)
        triggers = {trigger_label(v.graph) for _, v in active.values()}
        if latest is None:
            if not locked:
                return False
            managed = self._managed(None, active) - triggers
            desired: set[str] = set()
            record = None
        else:
            if latest.workflow_id != owner or latest.kind not in _RUN_KINDS or not is_settled(latest.status):
                return False
            snapshot = rt.paths.run_snapshot(latest.ticket, latest.seq)
            if not snapshot.is_file():
                return False
            managed = self._managed(load_graph_file(snapshot), active) - triggers
            desired = {h for h in latest.labels if h in managed}
            record = latest
        present = set(issue.labels)
        risk_wanted = {h for h in (record.labels if record else []) if h.startswith(RISK_PREFIX)}
        add = sorted((desired | risk_wanted) - present)
        remove = sorted(((managed - desired) & present) | ({x for x in present if x.startswith(RISK_PREFIX)} - risk_wanted if risk_wanted else set()))
        if not add and not remove:
            self._status_seen.pop(number, None)
            return False
        # The run may have settled after this pass took its issue snapshot (executor label writes are not guarded by
        # `_may_touch`), so act only when the same difference shows on two passes in a row.
        diff = (latest.seq if latest else 0, tuple(add), tuple(remove))
        if self._status_seen.get(number) != diff:
            self._status_seen[number] = diff
            return False
        self._status_seen.pop(number, None)
        if remove:
            await asyncio.to_thread(gh.remove_labels, number, remove)
        if add:
            await asyncio.to_thread(gh.add_labels, number, add)
        self._patch_cache(number, remove, add)
        parts = [f"added {', '.join(f'`{x}`' for x in add)}" if add else "", f"removed {', '.join(f'`{x}`' for x in remove)}" if remove else ""]
        what = " and ".join(p for p in parts if p)
        self._event(number, f"Status labels edited on GitHub: reverted ({what}, as the run says)", labels=[*add, *remove], run=record)
        if locked:
            await self._comment(
                gh, number,
                f"mifal sets the status labels of #{number} (setting \"Only mifal changes labels\"): {what}.",
                "|".join([*(f"+{a}" for a in add), *(f"-{r}" for r in remove)]),
            )
        return True

    @staticmethod
    def _managed(graph, active: dict) -> set[str]:  # noqa: ANN001
        """The output labels sync may add or remove: the fixed ones, plus the final and edge labels of the graph (of
        every active workflow when there is no run). Risk labels are handled apart (they outlive a run)."""
        out = {IN_PROGRESS, FAILED, NEEDS_INPUT}
        graphs = [graph] if graph is not None else [v.graph for _, v in active.values()]
        for g in graphs:
            out.update(x for x in (final_label(g), *(e.label for e in g.edges)) if x)
        return {x for x in out if not x.startswith((CLAIM_PREFIX, "mifal:node:"))}

    # ---- node labels ------------------------------------------------------------------------------------

    async def _node_labels(self, gh: GitHub, by_number: dict[int, GhIssue], node: str, handled: set[int]) -> None:
        """This node owns the active run: its label stays on the issue and no other node's label does."""
        for record in self.rt.index.active():
            if record.kind not in _RUN_KINDS or not is_in_flight(record.status) or record.issue is None:
                continue
            issue = by_number.get(record.issue.number)
            if issue is None or not self.sync._may_touch(issue.number):
                continue
            try:
                changed = await asyncio.to_thread(ensure_node_label, gh, issue.number, node, issue.labels)
            except Exception as exc:  # noqa: BLE001 - the next pass retries
                log.warning("could not keep the node label of #%s: %s", issue.number, exc)
                continue
            if changed:
                self._event(issue.number, "Node label edited on GitHub: reverted (this node owns the run)", run=record)

    # ---- bookkeeping ------------------------------------------------------------------------------------

    def _patch_cache(self, number: int, remove: list[str], add: list[str]) -> None:
        """Keep the cached labels in line with what was just changed on GitHub (the board reads the cache)."""
        with Session(self.rt.engine) as s:
            row = s.get(IssueRow, number)
            if row is None:
                return
            labels = [x for x in json.loads(row.labels_json) if x not in remove]
            labels.extend(a for a in add if a not in labels)
            row.labels_json = json.dumps(labels)
            s.add(row)
            s.commit()

    def _event(
        self, number: int, message: str, *, run: RunRecord | None = None, type: str = "label.request", **data: object,
    ) -> None:
        """A timeline event on the run (the latest one, or `run`); an issue without runs only gets a log line."""
        message = message.replace("`", "")  # the timeline shows plain text, not markdown
        record = run or self.rt.index.latest_for_issue(number)
        if record is None:
            log.info("#%s: %s", number, message)
            return
        append_event(self.rt.paths, record.ticket, record.seq, type, message, **data)
        self.rt.bus.run(record.ticket, record.seq)

    async def _comment(self, gh: GitHub, number: int, text: str, sig: str) -> None:
        """One comment per change: the same signature is not posted twice in a row."""
        with Session(self.rt.engine) as s:
            row = s.get(IssueRow, number)
            if row is None or row.label_revert_sig == sig:
                return
            row.label_revert_sig = sig
            s.add(row)
            s.commit()
        try:
            await asyncio.to_thread(gh.create_comment, number, f"{MARKER}\n{text}")
        except Exception as exc:  # noqa: BLE001 - the labels are already back; the comment is explanation only
            log.warning("could not post the label note on #%s: %s", number, exc)

    def _clear_signatures(self, by_number: dict[int, GhIssue], handled: set[int]) -> None:
        """An issue whose labels are in line again may get a comment for its next hand edit."""
        with Session(self.rt.engine) as s:
            changed = False
            for row in s.exec(select(IssueRow).where(IssueRow.label_revert_sig != None)).all():  # noqa: E711
                if row.number in handled or row.number not in by_number or not self.sync._may_touch(row.number):
                    continue
                row.label_revert_sig = None
                s.add(row)
                changed = True
            if changed:
                s.commit()
