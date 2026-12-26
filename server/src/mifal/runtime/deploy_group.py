"""Deploy all merged (docs/prod.md): the verify runs that wait for a deploy are one group, deployed once.

The group is derived, not stored: every `verify` run of the repo that is parked for a deploy. The run of the newest
commit is the **leader**; it runs `deploy.sh` and the smoke test in `VerifyExecutor`. The others are **members**: they
wait (`wait_for == "group"`) and take the leader's result when it ends. `settle()` finishes every waiting run whose
commit is live or contained in the live one, so an old approval can never deploy an older commit over a newer one."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from .. import deploy_manager, live_version, prod_verify
from ..prod import ProdService
from ..repo_base import base_branch_of
from ..schemas import RunError, RunRecord, VerifyInfo
from ..schemas.deploy_group import (
    Blocked, CommitRef, DeployMergedStarted, DeployMergedView, FailedDeploy, LiveVersion, RunningDeploy, TargetCommit,
    WaitingTicket,
)
from ..vcs.git import GitCli, GitError
from ..workflows import WorkflowNotFound
from .states import is_finished, is_succeeded_or_failed
from .runindex import append_event, end_wait, now_iso, run_duration_ms, save_record

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

_UNRESOLVED = ("rolling_back", "toggling", "toggle_failed", "rollback_failed")  # `VerifyInfo.recovery` that decides nothing
_RISK = {"low": 0, "medium": 1, "high": 2}


class GroupError(Exception):
    """A request the group refuses; `status` is the HTTP status, `reason` a machine-readable code."""

    def __init__(self, status: int, message: str, reason: str) -> None:
        super().__init__(message)
        self.status, self.reason = status, reason


def deploy_id_of(record: RunRecord) -> str:
    return f"{record.ticket}-{record.seq}"


def tried_to_deploy(index, old: RunRecord) -> bool:
    """mifal tried to deploy `old`'s commit in `old` (a verify run) or, for a member of a group, in its leader: the
    script was started, whatever came out of it (succeeded, failed or interrupted). A deploy that was rolled back or
    toggled off does not count; a kept one does (its smoke test is still owed)."""
    def tried(r: RunRecord) -> bool:
        info = r.verify
        if info is None or info.recovery in ("rolled_back", "toggled_off"):
            return False
        if info.tried_sha is not None and info.tried_sha == info.sha:
            return True
        steps = [s for s in r.steps if s.node_id == "deploy"]  # runs from before `tried_sha`
        return (any(s.status == "failed" for s in steps)
                or (any(s.status == "succeeded" for s in steps) and not info.live_note))

    info = old.verify
    if info is None or info.recovery in ("rolled_back", "toggled_off"):
        return False
    if tried(old):
        return True
    if not info.deploy_id or info.deploy_id == deploy_id_of(old):
        return False
    ticket, _, seq = info.deploy_id.partition("-")
    try:
        leader = index.load(ticket, int(seq))
    except (LookupError, ValueError, OSError):
        return False
    return tried(leader)


def _is_running(record: RunRecord) -> bool:
    return record.status != "waiting"


def _day(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %b").lstrip("0")
    except ValueError:
        return "earlier"


def _inactive() -> type[Exception]:
    from .engine import WorkflowInactive  # engine imports this module
    return WorkflowInactive


class DeployGroup:
    def __init__(self, rt: Runtime) -> None:
        self.rt = rt
        self._press = asyncio.Lock()

    # -- reading -----------------------------------------------------------------------------

    def _git(self) -> GitCli:
        return GitCli(self.rt.project.root)

    def _verify_runs(self) -> list[RunRecord]:
        return [r for r in prod_verify.open_verify_runs(self.rt.index) if r.verify is not None]

    def waiting(self) -> list[RunRecord]:
        """Runs that wait for a person to deploy (not group members: the leader carries them)."""
        return [r for r in self._verify_runs()
                if r.status == "waiting" and r.verify is not None and r.verify.awaiting_approval and r.verify.wait_for != "group"]

    def members_of(self, leader: RunRecord) -> list[RunRecord]:
        key = deploy_id_of(leader)
        return [r for r in self._verify_runs()
                if r.verify is not None and r.verify.wait_for == "group" and r.verify.deploy_id == key and r is not leader
                and not (r.ticket == leader.ticket and r.seq == leader.seq)]

    def pick_leader(self, runs: list[RunRecord]) -> RunRecord:
        """The run of the newest commit: one that no other waiting commit contains, the latest merged of those."""
        git = self._git()
        heads: list[RunRecord] = []
        for r in runs:
            assert r.verify is not None
            inside = False
            for other in runs:
                if other is r or other.verify is None or other.verify.sha == r.verify.sha:
                    continue
                try:
                    if git.is_ancestor(r.verify.sha, other.verify.sha):
                        inside = True
                        break
                except GitError:
                    continue
            if not inside:
                heads.append(r)
        return max(heads or runs, key=lambda r: (r.created_at, r.seq))

    def newer_auto_run(self, record: RunRecord) -> RunRecord | None:
        """The automatic verify run that will deploy a commit which contains `record`'s (and is not itself held back)."""
        assert record.verify is not None
        git = self._git()
        heads: list[RunRecord] = []
        for other in self._verify_runs():
            info = other.verify
            if other.ticket == record.ticket and other.seq == record.seq or info is None:
                continue
            if info.mode != "auto" or other.status == "waiting" or info.sha == record.verify.sha or info.wait_for == "group":
                continue
            try:
                if git.is_ancestor(record.verify.sha, info.sha):
                    heads.append(other)
            except GitError:
                continue
        return self.pick_leader(heads) if heads else None

    def settle_if_owner(self) -> None:
        """`settle` on the caller's loop, only when this process owns the runtime (an observer never writes runs)."""
        if self.rt._external is None:
            self.settle()

    def auto_blocker(self, record: RunRecord) -> str:
        """Why an automatic deploy of `record`'s commit must ask a person first ("" when it may go): it would also ship a
        waiting ticket nobody approved (an Ask board, a rolled-back ticket, a sandbox hold), or an earlier deploy failed
        and nobody decided about it yet."""
        assert record.verify is not None
        sha, git = record.verify.sha, self._git()
        for other in self._verify_runs():
            info = other.verify
            if info is None or other.status != "waiting" or info.wait_for == "group" or (other.ticket, other.seq) == (record.ticket, record.seq):
                continue
            try:
                inside = info.sha == sha or git.is_ancestor(info.sha, sha)
            except GitError:
                continue
            if inside:
                what = "was rolled back" if info.wait_for == "rolled_back" else "waits for an approval"
                return f"#{other.ticket} {what} and would go live with it"
        revert_sha, revert_open = self._revert_state(git, sha, base_branch_of(self.rt.project, None))
        if revert_open:
            return "a rolled-back change is not reverted on main yet and would go live with it"
        if revert_sha is not None:
            return "it still contains a rolled-back change whose revert is not in it"
        if self._failed(live_version.read(self.rt.project, self.rt.engine)) is not None:
            return "an earlier deploy failed and nobody decided about it yet"
        return ""

    # -- settle ------------------------------------------------------------------------------

    def settle(self) -> list[RunRecord]:
        """Finish every waiting verify run whose commit is live or contained in the live commit (the ticket is done).
        Writes runs and events: call it on the runtime's loop, never from a worker thread.

        Not while the live commit is still unproven: a deploy that is running (its smoke test too), a Deploy page job in
        its smoke phase or one whose smoke test failed, or a failed deploy nobody decided about. Members of a group wait
        for their leader (`on_run_ended` gives them its result). A ticket whose smoke test is still owed (a retry after a
        failed smoke test) goes through the smoke test instead."""
        live = live_version.read(self.rt.project, self.rt.engine)
        if live.sha is None:
            return []
        git = self._git()
        done: list[RunRecord] = []
        for r in self._verify_runs():
            if (r.status == "waiting" and r.verify is not None and r.verify.wait_for not in ("group", "rolled_back", "live_unknown")
                    and live_version.compare(git, live.sha, r.verify.sha) == "contained" and self._smoke_owed(r)):
                self._queue_smoke(r)
        if live.sha in self._unproven(live):
            return []
        for r in self._verify_runs():
            if r.status != "waiting" or r.verify is None or r.verify.wait_for == "group":
                continue
            if live_version.compare(git, live.sha, r.verify.sha) == "contained":
                self._finish_live(r, live)
                done.append(r)
        done += self._finish_kept(live, git)
        return done

    def _decided_failure(self, rec: RunRecord) -> RunRecord | None:
        """The leader of the failed deploy `rec` was part of, when a person decided to leave it live (keep it, toggle
        off); None while undecided, after a rollback, or when `rec` did not fail in a deploy."""
        info = rec.verify
        if info is None or rec.status != "failed" or not info.deploy_id:
            return None
        leader = rec
        if info.deploy_id != deploy_id_of(rec):
            ticket, _, seq = info.deploy_id.partition("-")
            try:
                leader = self.rt.index.load(ticket, int(seq))
            except (LookupError, ValueError, OSError):
                return None
        lv = leader.verify
        if lv is None or lv.recovery == "rolled_back" or lv.revert_pr or lv.revert_pending:
            return None
        if info.decision == "keep" or lv.decision == "keep" or lv.recovery == "toggled_off":
            return leader
        return None

    def _finish_kept(self, live: live_version.Live, git: GitCli) -> list[RunRecord]:
        """A deploy that passed ships the tickets of an earlier failed deploy that a person left live (Keep it live, Toggle
        off): each gets a new run that ends at once as live. The failed run is not rewritten; a ticket with a newer run
        (the fix run) or one that was rolled back is skipped."""
        if live.sha is None:
            return []
        done: list[RunRecord] = []
        seen: set[str] = set()
        for rec in self.rt.index.records_of_kind("verify", status="failed"):  # newest first
            if rec.ticket in seen:
                continue
            seen.add(rec.ticket)
            info = rec.verify
            leader = self._decided_failure(rec)
            if info is None or leader is None or leader.verify is None or rec.workflow_id is None:
                continue
            if info.picked or info.fix_seq is not None:
                continue  # the ticket a person picked for the fix run stays failed until the fix run's own merge
            newest = self.latest_verify(int(rec.ticket)) if rec.ticket.isdigit() else None
            if newest is None or newest.seq != rec.seq:
                continue  # a newer run exists (the fix run, or a retry)
            if live.sha == leader.verify.sha or live_version.compare(git, live.sha, info.sha) != "contained":
                continue
            since = leader.started_at or leader.created_at
            if not self._passed_since(git, info.sha, leader.verify.sha, since):
                continue  # no later deploy whose smoke test passed: the kept release is still the unproven one
            try:
                again = self.rt.create_run(
                    "verify", rec.ticket, workflow_id=rec.workflow_id, issue_ref=rec.issue, pr=rec.pr,
                    verify=VerifyInfo(sha=info.sha, own_sha=info.own_sha, pr=info.pr, mode=info.mode,
                                      suites=list(info.suites), wait_s=info.wait_s, on_failure=info.on_failure,
                                      toggle=info.toggle))
            except (WorkflowNotFound, _inactive()):
                continue  # the board no longer verifies: the ticket stays failed
            self._finish_live(again, live)
            done.append(again)
        return done

    def _passed_since(self, git: GitCli, sha: str, failed_sha: str, since: str) -> bool:
        """A deploy newer than `since` whose smoke test passed, and whose commit contains `sha`: a verify run whose smoke
        step succeeded or a Deploy page job whose smoke test passed. "Mark as deployed" and rollbacks prove nothing."""
        for summary in self.rt.index.records_of_kind("verify", status="succeeded"):
            v = summary.verify
            if v is None or v.sha == failed_sha or not live_version._later(summary.created_at, since):
                continue
            if any(s.node_id == "smoke" and s.status == "succeeded" for s in summary.steps) \
                    and live_version.compare(git, v.sha, sha) == "contained":
                return True
        base = deploy_manager.manager_dir(self.rt.project)
        if base.is_dir():
            for d in base.iterdir():
                job = deploy_manager.get_job(self.rt.project, d.name)
                if (job is not None and job.kind == "deploy" and job.state == "passed" and job.smoke_ok is True
                        and job.sha != failed_sha and live_version._later(job.started_at, since)
                        and live_version.compare(git, job.sha, sha) == "contained"):
                    return True
        return False

    def _unproven(self, live: live_version.Live) -> set[str]:
        """Commits that may be live but whose smoke test has not passed (or was not decided about)."""
        out = {r.verify.sha for r in self._verify_runs() if r.status != "waiting" and r.verify is not None}
        job = deploy_manager.latest_job(self.rt.project)
        if job is not None and (job.state == "running" or (job.kind == "deploy" and job.state == "failed" and not job.rolled_back
                                                             and job.phase == "post_smoke")):
            out.add(job.sha)
        failed = self._failed(live)
        if failed is not None:
            out.add(failed.sha)
        return out

    def _smoke_owed(self, record: RunRecord) -> bool:
        """An earlier verify run of this ticket tried to deploy this very commit (and it was not rolled back or toggled
        off): its smoke test is not proven, whatever became of the deploy."""
        info = record.verify
        assert info is not None
        for earlier in self.rt.index.list(ticket=record.ticket, limit=100):
            if earlier.kind != "verify" or earlier.seq >= record.seq:
                continue
            old = self.rt.index.load(earlier.ticket, earlier.seq)
            if old.verify is not None and old.verify.sha == info.sha and tried_to_deploy(self.rt.index, old):
                return True
        return False

    def _queue_smoke(self, record: RunRecord) -> None:
        """Nothing is deployed again: the run only owes its smoke test (`VerifyExecutor._deploy` sees the commit is live)."""
        info = record.verify
        assert info is not None
        info.awaiting_approval, info.wait_for, info.approved_at = False, "", now_iso()
        end_wait(record)
        record.status = "queued"
        self._save(record, "A deploy of this commit was not verified: its smoke test runs, nothing is deployed again")
        self.rt.wake()

    def _finish_live(self, record: RunRecord, live: live_version.Live) -> None:
        info = record.verify
        assert info is not None
        note = f"Live since {_day(live.at)}, with release {live.release or 'unnamed'}"
        info.awaiting_approval, info.wait_for, info.live_note = False, "", note
        info.release = info.release or live.release
        end_wait(record)
        record.status, record.frontier, record.active = "succeeded", [], []
        record.finished_at = now_iso()
        record.duration_ms = run_duration_ms(record)
        save_record(self.rt.paths, record)
        append_event(self.rt.paths, record.ticket, record.seq, "run.finished", f"Run {record.seq} succeeded: {note}")
        self.rt.index.upsert(record)
        self.rt.bus.run(record.ticket, record.seq)
        self.rt.bus.board()

    # -- the view ----------------------------------------------------------------------------

    def _risk_of(self, git: GitCli, sha: str) -> str:
        files = deploy_manager.commit_files(git, self.rt.project.root, sha)
        return deploy_manager.overall_level(deploy_manager.risk_rules(sha, files))

    def view(self) -> DeployMergedView:
        """What the button would ship. Read only (it is called from worker threads): the caller settles first. Never runs
        deploy.sh (the live version comes from the release log)."""
        project = self.rt.project
        svc = ProdService(project, self.rt.engine)
        live = live_version.read(project, self.rt.engine)
        base = base_branch_of(project, None)
        live_view = LiveVersion(known=live.known, sha=live.sha, release=live.release, at=live.at, reason=live.reason)
        view = DeployMergedView(state="empty", configured=svc.configured(), paused=prod_verify.deploys_paused(project),
                                base=base, live=live_view, relation="unknown")
        git = self._git()
        open_runs = self._verify_runs()
        active = [r for r in open_runs if _is_running(r) and r.verify is not None]
        job = deploy_manager.latest_job(project)
        if active:
            lead = next((r for r in active if r.verify and r.verify.deploy_id == deploy_id_of(r)), active[0])
            info = lead.verify
            assert info is not None
            tickets = info.deploy_tickets or [int(lead.ticket)]
            view.state = "running"
            view.running = RunningDeploy(
                id=deploy_id_of(lead), source="auto" if info.mode == "auto" else "button", sha=info.sha, tickets=tickets,
                step=info.phase, started_at=lead.started_at or "", link=f"/runs/{lead.ticket}/{lead.seq}")
            view.next = sorted(int(r.ticket) for r in self.waiting() if r.created_at > (lead.started_at or lead.created_at))
        elif job is not None and job.state == "running":
            view.state = "running"
            view.running = RunningDeploy(id=job.id, source="deploy_page", sha=job.sha, tickets=[],
                                         step="smoke" if job.phase == "post_smoke" else "deploy", started_at=job.started_at)
        waiting = self.waiting()
        if waiting:
            leader = self.pick_leader(waiting)
            assert leader.verify is not None
            target_sha = leader.verify.sha
            revert_sha, revert_open = self._revert_state(git, target_sha, base)
            is_revert = revert_sha is not None
            if revert_sha is not None:
                target_sha = revert_sha
            view.target = TargetCommit(sha=target_sha, subject=self._subject(git, target_sha), at=self._when(git, target_sha),
                                       is_revert=is_revert)
            relation = live_version.compare(git, live.sha, target_sha)
            view.relation = relation
            view.held = self._held(git, target_sha, waiting)
            view.needs_yes = relation in ("diverged", "unknown") or bool(view.held)
            risks: list[str] = []
            for r in sorted(waiting, key=lambda r: (r.created_at, r.seq)):
                assert r.verify is not None
                risk = self._risk_of(git, r.verify.sha)
                risks.append(risk)
                view.tickets.append(WaitingTicket(
                    number=int(r.ticket), title=r.issue.title if r.issue else "", seq=r.seq, workflow=r.workflow_id,
                    sha=r.verify.sha, risk=risk, wait_for=r.verify.wait_for or "approval"))  # type: ignore[arg-type]
            view.risk = max(risks, key=lambda x: _RISK[x], default="low")  # type: ignore[assignment]
            if live.sha and relation == "newer":
                try:
                    ahead = len(git.behind_commits(target_sha, live.sha))
                except GitError:
                    ahead = len(waiting)
                view.other_commits = max(0, ahead - len(waiting))
            if live.sha and relation in ("diverged",):
                view.lost = [CommitRef(sha=s, subject=subj) for s, subj in live_version.lost(git, live.sha, target_sha)]
            if view.state != "running":
                view.state = "waiting"
            digest = "|".join([live.sha or "-", live.reason, target_sha, *(f"{t.number}:{t.seq}:{t.sha}" for t in [*view.tickets, *view.held])])
            view.expect = hashlib.sha1(digest.encode()).hexdigest()[:12]
            if view.paused:
                view.blocked = Blocked(reason="paused", text="All deploys are paused (Settings → Pause all deploys)")
            elif revert_open:
                view.blocked = Blocked(reason="revert_open", text=self.revert_open_text(target_sha))
            elif view.state == "running" or svc.busy():
                view.blocked = Blocked(reason="busy", text="Another deploy or smoke test is running")
        failed = self._failed(live)
        if failed is not None:  # shown next to the waiting list: a later deploy replaces it, a person decides about it
            view.failed = failed
            if view.state == "empty":
                view.state = "failed"
        return view

    @staticmethod
    def _when(git: GitCli, sha: str) -> str:
        try:
            return git._out(["log", "-1", "--format=%cI", sha]).strip()
        except GitError:
            return ""

    def _held(self, git: GitCli, target: str, waiting: list[RunRecord]) -> list[WaitingTicket]:
        """Tickets whose sandbox test failed or is on hold but whose commit is inside the target: they ship too, so they
        are named and the person types yes (docs/prod.md)."""
        named = {r.verify.sha for r in waiting if r.verify is not None}
        out: list[WaitingTicket] = []
        for r in self._verify_runs():
            info = r.verify
            if r.status != "waiting" or info is None or info.sha in named or info.sandbox is None or info.sandbox.hold is None:
                continue
            if live_version.compare(git, target, info.sha) != "contained":
                continue
            out.append(WaitingTicket(number=int(r.ticket), title=r.issue.title if r.issue else "", seq=r.seq,
                                     workflow=r.workflow_id, sha=info.sha, risk=self._risk_of(git, info.sha), wait_for="approval"))
        return out

    def revert_open_text(self, target: str) -> str:
        """Why the revert of a rolled-back change blocks `target`: the PR number when there is one, else the commit that
        needs reverting by hand (the revert PR could not be opened: a conflict or a failed push). It names the newest
        record whose revert is not merged: the one `_revert_state` counts as open."""
        base = base_branch_of(self.rt.project, None)
        for info, found in self._rolled_back_changes(self._git(), target, base):
            if found is not None:
                continue  # merged: it does not block
            if info.revert_pr:
                return f"Revert PR #{info.revert_pr} is not merged yet: the list waits until it is merged"
            return f"{info.own[:7]} was rolled back and no revert PR could be opened: run `git revert {info.own}` on {base} and push"
        return "A revert PR is still open: the list waits until it is merged"

    def revert_status(self, target: str) -> tuple[str | None, bool]:
        """`_revert_state` for a caller outside the group (the Deploy page): (revert commit to ship instead, open)."""
        base = base_branch_of(self.rt.project, None)
        return self._revert_state(self._git(), target, base)

    def _rolled_back_changes(self, git: GitCli, target: str, base: str) -> list[tuple[VerifyInfo, str | None]]:
        """Every rolled-back change that `target` contains, newest record first, with the commit of its merged revert
        (None while the revert is not merged yet)."""
        out: list[tuple[VerifyInfo, str | None]] = []
        for record in self.rt.index.records_of_kind("verify"):  # all of them: a stuck revert must outlive any amount of activity
            info = record.verify
            if info is None or not (info.revert_pr or info.revert_pending):
                continue
            own = info.own  # the ticket's own commit, not the revert commit that may have shipped as `sha`
            try:
                if not (own == target or git.is_ancestor(own, target)):
                    continue
            except GitError:
                continue
            found = None
            for ref in (f"origin/{base}", base):
                try:
                    res = git._out(["log", "--format=%H", "-F", "--grep", own, f"{own}..{ref}"]).split()
                except GitError:
                    continue
                found = res[0] if res else None
                break
            out.append((info, found))
        return out

    def _revert_state(self, git: GitCli, target: str, base: str) -> tuple[str | None, bool]:
        """A ticket that was rolled back and is being taken out of main: when the target still contains its change but
        not its revert, the revert commit ships instead (`revert_sha`). `open` while its revert PR is not merged yet
        (a rollback is under way, the PR is open or its merge failed): nothing that contains the change ships then."""
        merged: list[str] = []
        revert_open = False
        for _info, found in self._rolled_back_changes(git, target, base):
            if found is None:
                revert_open = True
                continue
            try:
                if found == target or git.is_ancestor(found, target):
                    continue
            except GitError:
                continue
            if found not in merged:
                merged.append(found)
        if revert_open:  # any open revert blocks, whatever else is merged
            return None, True
        if not merged:
            return None, False
        for cand in merged:  # one commit that contains all the merged reverts, else the newest found
            if all(o == cand or self._contains(git, cand, o) for o in merged):
                return cand, False
        return merged[0], False

    @staticmethod
    def _contains(git: GitCli, newer: str, older: str) -> bool:
        try:
            return git.is_ancestor(older, newer)
        except GitError:
            return False

    @staticmethod
    def _subject(git: GitCli, sha: str) -> str:
        try:
            return git._out(["log", "-1", "--format=%s", sha]).strip()
        except GitError:
            return ""

    def _failed(self, live: live_version.Live) -> FailedDeploy | None:
        """The newest deploy that failed and that nobody decided about, unless a later deploy or rollback that worked
        replaced it (the release log says)."""
        runs = [r for r in self.rt.index.list(limit=200) if r.kind == "verify"]
        history: list | None = None
        for summary in sorted(runs, key=lambda r: r.created_at, reverse=True):
            record = self.rt.index.load(summary.ticket, summary.seq)
            info = record.verify
            if info is None or record.status != "failed" or not info.deploy_id or info.deploy_id != deploy_id_of(record):
                continue
            if (record.error is not None and record.error.reason == "sandbox_failed") or not any(
                    s.node_id == "deploy" for s in record.steps):
                continue  # nothing was deployed: the sandbox "Fix run" path owns this failure
            # only a resolved outcome decides it: a failed or running action keeps the failure (and its panel) visible
            if info.decision or (info.recovery and info.recovery not in _UNRESOLVED):
                return None
            if self._retried_ok(record):
                return None
            svc = ProdService(self.rt.project, self.rt.engine)
            if history is None:
                history = svc.history(200)
            since = record.started_at or record.created_at
            for e in history:
                if e.action in ("deploy", "rollback") and e.result == "ok" and e.sha != info.sha and live_version._later(e.at, since):
                    return None
            tickets = info.deploy_tickets or [int(record.ticket)]
            from .verify_recovery import last_verified_release

            return FailedDeploy(
                id=info.deploy_id, sha=info.sha, release=info.release, tickets=tickets,
                error=record.error.message if record.error else "The deploy failed",
                link=f"/runs/{record.ticket}/{record.seq}", toggle=info.toggle, suggested_fix=self._suggested_fix(tickets),
                rollback_to=last_verified_release(svc, self.rt.index, info.release))
        return None

    def _retried_ok(self, failed: RunRecord) -> bool:
        """A later verify run of the same commit passed its smoke test: the failure is replaced."""
        assert failed.verify is not None
        for summary in self.rt.index.list(limit=200):
            if summary.kind != "verify" or summary.created_at <= failed.created_at:
                continue
            later = self.rt.index.load(summary.ticket, summary.seq)
            if (later.verify is not None and later.verify.sha == failed.verify.sha and later.status == "succeeded"
                    and any(s.node_id == "smoke" and s.status == "succeeded" for s in later.steps)):
                return True
        return False

    def _suggested_fix(self, tickets: list[int]) -> int | None:
        best: tuple[int, int] | None = None
        git = self._git()
        for n in tickets:
            runs = [r for r in self.rt.index.list(ticket=str(n), limit=50) if r.kind == "verify"]
            if not runs:
                continue
            rec = self.rt.index.load(str(n), max(runs, key=lambda r: r.seq).seq)
            if rec.verify is None:
                continue
            rank = _RISK[self._risk_of(git, rec.verify.sha)]
            if best is None or rank > best[0]:
                best = (rank, n)
        return best[1] if best else None

    # -- the button --------------------------------------------------------------------------

    async def start(self, expect: str, confirm: str) -> DeployMergedStarted:
        """Deploy the newest merged commit once for every waiting ticket. Two presses at the same time: the first
        wins, the second sees a running deploy (409)."""
        async with self._press:
            self.settle_if_owner()
            view = await asyncio.to_thread(self.view)
            if view.blocked is not None and view.blocked.reason == "revert_open":
                raise GroupError(409, view.blocked.text, "revert_open")
            if view.paused:
                raise GroupError(409, "All deploys are paused (Settings → Pause all deploys)", "paused")
            if view.state == "running" or (view.blocked is not None and view.blocked.reason == "busy"):
                raise GroupError(409, "A deploy or a smoke test is running: wait for it to finish", "busy")
            if not view.tickets:
                raise GroupError(409, "No merged ticket waits for a deploy", "nothing_waiting")
            if view.expect != expect:
                raise GroupError(409, "The list changed since you looked. Read it again and press once more.", "changed")
            if view.needs_yes and confirm.strip().lower() != "yes":
                raise GroupError(422, 'mifal cannot tell what is live: type "yes" to deploy anyway', "confirm")
            waiting = {int(r.ticket): r for r in self.waiting()}
            leader = self.pick_leader(list(waiting.values()))
            assert leader.verify is not None
            deploy_id = deploy_id_of(leader)
            numbers = sorted(waiting)
            for number, record in waiting.items():  # the members first, the leader last
                if record is leader:
                    continue
                info = record.verify
                assert info is not None
                info.wait_for, info.deploy_id, info.leader, info.deploy_tickets = "group", deploy_id, int(leader.ticket), numbers
                info.awaiting_approval = False
                self._save(record, "Goes live with the deploy of #%s" % leader.ticket)
            info = leader.verify
            info.deploy_id, info.leader, info.deploy_tickets, info.wait_for = deploy_id, int(leader.ticket), numbers, ""
            info.confirm_live = (view.live.sha or "unknown") if view.needs_yes else None
            if view.target is not None and view.target.is_revert:  # the revert of a reverted ticket ships, not its commit
                info.own_sha = info.own_sha or info.sha  # a later rollback of this ticket must not revert the revert
                info.sha = view.target.sha
            info.awaiting_approval, info.approved_at = False, now_iso()
            end_wait(leader)
            leader.status = "queued"
            self._save(leader, "Deploy approved: all merged tickets go live together")
            self.rt.wake()
            return DeployMergedStarted(id=deploy_id, sha=info.sha, tickets=numbers)

    def _save(self, record: RunRecord, message: str) -> None:
        save_record(self.rt.paths, record)
        append_event(self.rt.paths, record.ticket, record.seq, "info", message)
        self.rt.index.upsert(record)
        self.rt.bus.run(record.ticket, record.seq)
        self.rt.bus.board()

    # -- the end of a deploy -----------------------------------------------------------------

    def on_run_ended(self, ticket: str, seq: int) -> None:
        """A verify run ended or parked: its members take its result (succeeded: they are live, failed: the same error,
        parked or cancelled: they wait for a person again), and everything that is live is finished. On the loop."""
        try:
            leader = self.rt.index.load(ticket, seq)
        except FileNotFoundError:
            return
        if leader.kind != "verify" or leader.verify is None:
            return
        for member in self.members_of(leader):
            info = member.verify
            assert info is not None
            if leader.status == "failed" and self._nothing_deployed(leader):
                # the leader's sandbox failed before any deploy: the members did nothing wrong. Ask members wait for a
                # person again; automatic ones go back to the queue so a new leader is picked
                info.wait_for, info.leader, info.deploy_id, info.deploy_tickets = "", None, "", []
                if info.mode == "auto":
                    info.awaiting_approval, info.approved_at = False, None
                    end_wait(member)
                    member.status = "queued"
                    self._save(member, f"The sandbox of #{leader.ticket} failed before any deploy: this one is queued again")
                    self.rt.wake()
                else:
                    info.awaiting_approval = True
                    self._save(member, "Waits for the next deploy")
            elif leader.status == "failed":
                member.error = RunError(reason=leader.error.reason if leader.error else "verify_failed",
                                        message=leader.error.message if leader.error else "The deploy failed",
                                        step=None)
                member.status, member.frontier, member.active = "failed", [], []
                info.wait_for = ""
                info.release, info.url = leader.verify.release, leader.verify.url
                end_wait(member)
                member.finished_at = now_iso()
                member.duration_ms = run_duration_ms(member)
                self._save(member, f"The deploy with #{leader.ticket} failed: {member.error.message}")
            elif (leader.status == "cancelled" or (leader.status == "waiting" and leader.verify.sandbox is not None
                                                   and leader.verify.sandbox.hold)) and info.mode == "auto":
                # the leader stopped before any deploy: automatic members go back to the queue so a new leader is picked
                info.wait_for, info.leader, info.deploy_id, info.deploy_tickets = "", None, "", []
                info.awaiting_approval, info.approved_at = False, None
                end_wait(member)
                member.status = "queued"
                self._save(member, f"#{leader.ticket} stopped before the deploy: this one is queued again")
                self.rt.wake()
            elif leader.status == "waiting" or leader.status == "cancelled":
                info.wait_for, info.awaiting_approval, info.leader = "", True, None
                self._save(member, "Waits for the next deploy")
            elif leader.status == "succeeded":
                if self._reached(member.verify.sha, leader.verify.sha):
                    live = live_version.Live(True, leader.verify.sha, leader.verify.release, now_iso())
                    info.url = leader.verify.url
                    self._finish_live(member, live)
                else:  # another line of history: this ticket still waits for a deploy
                    info.wait_for, info.awaiting_approval, info.leader = "", True, None
                    self._save(member, "Waits for the next deploy")
        self.settle()
        self._release_orphans()

    @staticmethod
    def _nothing_deployed(leader: RunRecord) -> bool:
        """The run failed in its sandbox stage, or before any deploy step: nothing reached prod."""
        if leader.error is not None and leader.error.reason == "sandbox_failed":
            return True
        return not any(s.node_id == "deploy" for s in leader.steps)

    def _reached(self, sha: str, leader_sha: str) -> bool:
        """The leader's deploy ships `sha`. When git cannot answer (a commit it does not have) the ticket was selected
        into the group by a person looking at the list, so it counts as shipped."""
        if sha == leader_sha:
            return True
        try:
            return self._git().is_ancestor(sha, leader_sha)
        except GitError:
            return True

    def _release_orphans(self) -> None:
        """Members whose leader is gone (a crash between the saves) wait for a person again."""
        runs = self._verify_runs()
        leaders = {deploy_id_of(r) for r in runs if r.verify is not None and r.status != "waiting"}
        for r in runs:
            info = r.verify
            if info is not None and r.status == "waiting" and info.wait_for == "group" and info.deploy_id not in leaders:
                info.wait_for, info.awaiting_approval, info.leader = "", True, None
                self._save(r, "Waits for the next deploy")

    def repair(self) -> None:
        """At start: finish what is live, repair a half-finished group."""
        self.settle()
        self._release_orphans()

    # -- a failed deploy ---------------------------------------------------------------------

    def latest_verify(self, number: int) -> RunRecord | None:
        runs = [r for r in self.rt.index.list(ticket=str(number), limit=50) if r.kind == "verify"]
        return self.rt.index.load(str(number), max(runs, key=lambda r: r.seq).seq) if runs else None

    def reopen_rolled_back(self, tickets: list[int], keep: int | None) -> None:
        """After a rollback every ticket of the deploy that is not the one being fixed waits again ("Was live and was
        rolled back"): a fresh run that is parked, so nothing deploys it by itself (auto mode included)."""
        for n in tickets:
            old = self.latest_verify(n)
            if n == keep or old is None or old.verify is None or old.workflow_id is None:
                continue
            again = self.rt.queue_verify(n, old.workflow_id, old.verify.sha, old.verify.pr, force=True, own=old.verify.own)
            if again is None or again.verify is None or is_finished(again.status):
                continue
            again.verify.awaiting_approval, again.verify.wait_for, again.verify.approved_at = True, "rolled_back", None
            again.status, again.waiting_since = "waiting", now_iso()
            self._save(again, "Was live and was rolled back: waits for a person to deploy it again")

    def reopen_after_rollback(self, rolled_sha: str, target_release: str | None, keep: int | None) -> list[int]:
        """After any rollback (card, run page, Telegram, Deploy page): the finished tickets whose commit was in the
        rolled-back range (in `rolled_sha`, not in the restored release) wait again. Returns their numbers."""
        git = self._git()
        target_sha = next((e.sha for e in ProdService(self.rt.project, self.rt.engine).history(200)
                           if e.release == target_release and e.sha), None)
        if target_sha is None:
            return []
        picked: list[int] = []
        for number in sorted({int(r.ticket) for r in self.rt.index.list(limit=1000) if r.kind == "verify" and r.ticket.isdigit()}):
            rec = self.latest_verify(number)
            if rec is None or rec.verify is None or not is_succeeded_or_failed(rec.status) or number == keep:
                continue
            sha = rec.verify.sha
            try:
                if (sha == rolled_sha or git.is_ancestor(sha, rolled_sha)) and not (sha == target_sha or git.is_ancestor(sha, target_sha)):
                    picked.append(number)
            except GitError:
                continue
        self.reopen_rolled_back(picked, keep)
        return picked

    async def decide(self, deploy: str, action: str, fix_ticket: int | None, confirm: bool) -> None:
        self.settle_if_owner()
        view = await asyncio.to_thread(self.view)
        failed = view.failed
        if failed is None or failed.id != deploy:
            raise GroupError(404, "no such failed deploy", "not_found")
        if not confirm:
            raise GroupError(422, "Confirm the action first", "confirm")
        if fix_ticket is not None and fix_ticket not in failed.tickets:
            raise GroupError(422, f"#{fix_ticket} is not in this deploy", "unknown_ticket")
        if ProdService(self.rt.project, self.rt.engine).busy():
            raise GroupError(409, "Another production action is running: wait for it to finish", "busy")
        if self.rt._external is not None:
            raise GroupError(409, "Another mifal process runs this repo: decide there", "no_runtime")
        leader_ticket, _, seq = deploy.partition("-")
        seq_n = int(seq)
        from .verify_recovery import RecoveryRefused

        try:
            leader = self.rt.index.load(leader_ticket, seq_n)
            pick = self.latest_verify(fix_ticket) if fix_ticket is not None else None
            if pick is not None and (pick.ticket, pick.seq) == (leader.ticket, leader.seq):
                pick = leader  # one object carries every write
            if action == "keep":
                self.rt._spawn(self.rt.recovery.keep_group(leader, pick, failed.tickets), leader, "Keep it live")
            elif action == "rollback":
                self.rt.recovery.check_rollback(leader)
                self.rt.recovery.mark_busy(leader, "rolling_back")
                self.rt._spawn(self.rt.recovery.rollback_group(leader, pick, failed.tickets), leader, "Roll back")
            else:
                self.rt.recovery.check_toggle_off(leader)
                self.rt.recovery.mark_busy(leader, "toggling")
                self.rt._spawn(self.rt.recovery.toggle_off_group(leader, pick), leader, "Toggle off")
        except RecoveryRefused as exc:
            raise GroupError(409, str(exc), "not_applicable") from exc
