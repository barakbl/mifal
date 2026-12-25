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
from ..schemas import RunError, RunRecord
from ..schemas.deploy_group import (
    Blocked, CommitRef, DeployMergedStarted, DeployMergedView, FailedDeploy, LiveVersion, RunningDeploy, TargetCommit,
    WaitingTicket,
)
from ..vcs.git import GitCli, GitError
from .runindex import append_event, end_wait, now_iso, run_duration_ms, save_record

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

_RISK = {"low": 0, "medium": 1, "high": 2}


class GroupError(Exception):
    """A request the group refuses; `status` is the HTTP status, `reason` a machine-readable code."""

    def __init__(self, status: int, message: str, reason: str) -> None:
        super().__init__(message)
        self.status, self.reason = status, reason


def deploy_id_of(record: RunRecord) -> str:
    return f"{record.ticket}-{record.seq}"


def _is_running(record: RunRecord) -> bool:
    return record.status != "waiting"


def _day(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %b").lstrip("0")
    except ValueError:
        return "earlier"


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

    # -- settle ------------------------------------------------------------------------------

    def settle(self) -> list[RunRecord]:
        """Finish every waiting verify run whose commit is live or contained in the live commit (the ticket is done)."""
        live = live_version.read(self.rt.project, self.rt.engine)
        if live.sha is None:
            return []
        git = self._git()
        done: list[RunRecord] = []
        for r in self._verify_runs():
            if r.status != "waiting" or r.verify is None:
                continue
            if live_version.compare(git, live.sha, r.verify.sha) == "contained":
                self._finish_live(r, live)
                done.append(r)
        return done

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
        """What the button would ship. Never runs deploy.sh (the live version comes from the release log)."""
        project = self.rt.project
        svc = ProdService(project)
        self.settle()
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
                id=deploy_id_of(lead), source="button" if info.deploy_id else "auto", sha=info.sha, tickets=tickets,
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
            view.target = TargetCommit(sha=target_sha, subject=self._subject(git, target_sha), at="")
            relation = live_version.compare(git, live.sha, target_sha)
            if live.sha is None and not live.release:
                relation = "newer"  # nothing was ever deployed through mifal: there is no live version to lose
            view.relation = relation
            view.needs_yes = relation in ("diverged", "unknown")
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
            digest = "|".join([live.sha or "-", target_sha, *(f"{t.number}:{t.seq}:{t.sha}" for t in view.tickets)])
            view.expect = hashlib.sha1(digest.encode()).hexdigest()[:12]
            if view.paused:
                view.blocked = Blocked(reason="paused", text="All deploys are paused (Settings → Pause all deploys)")
            elif view.state == "running" or svc.busy():
                view.blocked = Blocked(reason="busy", text="Another deploy or smoke test is running")
        elif view.state != "running":
            failed = self._failed(live)
            if failed is not None:
                view.state, view.failed = "failed", failed
        return view

    @staticmethod
    def _subject(git: GitCli, sha: str) -> str:
        try:
            return git._out(["log", "-1", "--format=%s", sha]).strip()
        except GitError:
            return ""

    def _failed(self, live: live_version.Live) -> FailedDeploy | None:
        """The newest deploy that failed and that nobody decided about (and that a later deploy did not replace)."""
        runs = [r for r in self.rt.index.list(limit=200) if r.kind == "verify"]
        for summary in sorted(runs, key=lambda r: r.created_at, reverse=True):
            record = self.rt.index.load(summary.ticket, summary.seq)
            info = record.verify
            if info is None or record.status != "failed" or not info.deploy_id or info.deploy_id != deploy_id_of(record):
                continue
            if info.decision or info.recovery:
                return None
            tickets = info.deploy_tickets or [int(record.ticket)]
            risky = self._suggested_fix(tickets)
            return FailedDeploy(
                id=info.deploy_id, sha=info.sha, release=info.release, tickets=tickets,
                error=record.error.message if record.error else "The deploy failed",
                link=f"/runs/{record.ticket}/{record.seq}", toggle=info.toggle, suggested_fix=risky)
        return None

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
            view = await asyncio.to_thread(self.view)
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
        parked or cancelled: they wait for a person again), and everything that is live is finished."""
        try:
            leader = self.rt.index.load(ticket, seq)
        except FileNotFoundError:
            return
        if leader.kind != "verify" or leader.verify is None:
            return
        for member in self.members_of(leader):
            info = member.verify
            assert info is not None
            if leader.status == "failed":
                member.error = RunError(reason=leader.error.reason if leader.error else "verify_failed",
                                        message=leader.error.message if leader.error else "The deploy failed",
                                        step=None)
                member.status, member.frontier, member.active = "failed", [], []
                info.release = leader.verify.release
                end_wait(member)
                member.finished_at = now_iso()
                member.duration_ms = run_duration_ms(member)
                self._save(member, f"The deploy with #{leader.ticket} failed: {member.error.message}")
            elif leader.status == "waiting" or leader.status == "cancelled":
                info.wait_for, info.awaiting_approval, info.leader = "", True, None
                self._save(member, "Waits for the next deploy")
            elif leader.status == "succeeded":
                if self._reached(member.verify.sha, leader.verify.sha):
                    live = live_version.Live(True, leader.verify.sha, leader.verify.release, now_iso())
                    self._finish_live(member, live)
                else:  # another line of history: this ticket still waits for a deploy
                    info.wait_for, info.awaiting_approval, info.leader = "", True, None
                    self._save(member, "Waits for the next deploy")
        self.settle()
        self._release_orphans()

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

    async def decide(self, deploy: str, action: str, fix_ticket: int | None, confirm: bool) -> None:
        view = await asyncio.to_thread(self.view)
        failed = view.failed
        if failed is None or failed.id != deploy:
            raise GroupError(404, "no such failed deploy", "not_found")
        if not confirm:
            raise GroupError(422, "Confirm the action first", "confirm")
        if fix_ticket is not None and fix_ticket not in failed.tickets:
            raise GroupError(422, f"#{fix_ticket} is not in this deploy", "unknown_ticket")
        leader_ticket, _, seq = deploy.partition("-")
        leader_ticket, seq_n = leader_ticket, int(seq)
        from .verify_recovery import RecoveryRefused

        try:
            if action == "keep":
                for n in failed.tickets:
                    runs = [r for r in self.rt.index.list(ticket=str(n), limit=50) if r.kind == "verify"]
                    if runs:
                        rec = self.rt.index.load(str(n), max(runs, key=lambda r: r.seq).seq)
                        if rec.verify is not None:
                            rec.verify.decision = "keep"
                            self._save(rec, "Kept live after the failed deploy: decided by a person")
            elif action == "rollback":
                await self.rt.rollback_now(int(leader_ticket), seq_n)
            else:
                await self.rt.toggle_off(int(leader_ticket), seq_n)
        except RecoveryRefused as exc:
            raise GroupError(409, str(exc), "not_applicable") from exc
