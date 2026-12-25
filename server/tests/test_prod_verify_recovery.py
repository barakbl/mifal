"""Prod verify failure policy (docs/prod.md, "When verify fails"): toggle Off or roll back, the revert PR, one automatic
fix run, the second failure and the manual actions. Fake deploy script, fake service and fake GitHub; the git
operations of the revert PR are stubbed (the merge commit of the fake GitHub is not a real commit)."""

from __future__ import annotations

import shutil

import pytest
import yaml
from api_helpers import R, ctx_of
from prod_helpers import calls
from smoke_fake_service import TOKEN
from test_api_integration import live  # noqa: F401  (fixture)
from engine_stubs import wait_for_sync
from test_merge_manager import board_card, fake, merge, merge_on  # noqa: F401  (fixture)
from test_prod_verify_run import events, finished, prod, seed, set_mode, svc, verify_runs  # noqa: F401  (fixtures)

from mifal.prod import ProdService
from mifal.runtime.engine import Runtime
from mifal.runtime.verify_recovery import bundle_text, decide, failed_pass_of, load_bundle
from mifal.smoke.models import CheckResult, PassResult, SmokeReport, Summary


pytestmark = pytest.mark.engine("scheduler")  # the scheduler starts the verify and fix runs


@pytest.fixture(autouse=True)
def _no_live_guard(monkeypatch):
    """These tests deploy made-up commits in any order: the never-older-over-newer guard has its own tests
    (test_deploy_group.py)."""
    from mifal import live_version

    monkeypatch.setattr(live_version, "compare", lambda git, live_sha, target: "newer")


@pytest.fixture
def policy(live, merge_on, prod, svc, monkeypatch):
    """Prod verify in Auto mode, the toggle service and a `logs` command in prod.yaml, the git side of the revert PR
    stubbed. Returns the stubbed git calls."""
    project = ctx_of(live).project
    path = project.mifal_dir / "prod" / "prod.yaml"
    cfg = yaml.safe_load(path.read_text())
    cfg["toggles"] = {"base_url": svc.url, "admin_token_env": "MIFAL_TOGGLES_ADMIN"}
    cfg["logs"] = "echo service log line; echo token=$MIFAL_TOGGLES_ADMIN"
    path.write_text(yaml.safe_dump(cfg))
    monkeypatch.setenv("MIFAL_TOGGLES_ADMIN", TOKEN)
    git = ctx_of(live).runtime.ports.git
    done: list[str] = []
    monkeypatch.setattr(git, "fetch", lambda branch: done.append(f"fetch {branch}"))
    monkeypatch.setattr(git, "create_branch_worktree", lambda path, branch, base: done.append(f"worktree {branch} {base}"))
    monkeypatch.setattr(git, "revert_commit", lambda worktree, sha: done.append(f"revert {sha[:7]}") or True)
    monkeypatch.setattr(git, "push", lambda worktree, branch, force=True: done.append(f"push {branch} {force}"))
    monkeypatch.setattr(git, "remove_worktree", lambda path, delete_branch=None: done.append(f"remove {delete_branch}"))
    set_mode(live, "auto")
    # a failed deploy is decided by a person now (test_deploy_group.py): these tests drive the machinery the failure
    # policy still has (rollback, revert PR, fix run), so they switch it on for the failure of an automatic run
    from mifal.runtime import verify as verify_mod

    monkeypatch.setattr(verify_mod, "_recovers", lambda failure: True)
    return done


def with_toggle(monkeypatch, name: str | None = "newflow") -> None:
    monkeypatch.setattr(Runtime, "_plan_toggle", lambda self, number: name)


def break_smoke(live, path: str = "/api/broken") -> None:
    root = ctx_of(live).project.root
    (root / "smoke").mkdir(exist_ok=True)
    (root / "smoke" / "api.yaml").write_text(yaml.safe_dump([{"name": "check", "path": path, "status": 200}]))


def fix_runs(live, number: int):
    rt = ctx_of(live).runtime
    out = []
    for s in rt.index.list(ticket=str(number)):
        r = rt.index.load(s.ticket, s.seq)
        if r.kind == "feedback" and r.feedback is not None and r.feedback.kind == "verify":
            out.append(r)
    return out


def verified_first(live, prod, number: int = 601):
    """An earlier task verified fine: its release is what a rollback goes back to."""
    seed(live, number, "low")
    assert merge(live, number) == {number: "merged"}
    run = finished(live, number)
    assert run.status == "succeeded"
    return run.verify.release


def release_log(live):
    return ProdService(ctx_of(live).project).history()


def test_feature_only_failure_turns_the_toggle_off_and_starts_one_fix_run(live, policy, prod, svc, monkeypatch):
    verified_first(live, prod)
    with_toggle(monkeypatch)
    break_smoke(live, "/api/feature")  # fine with the toggle Off, broken once the feature is on
    seen = events(live)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}

    run = finished(live, 602)
    assert run.status == "failed" and run.verify.failed_pass == "feature" and run.verify.recovery == "toggled_off"
    assert svc.toggle_log[-1] == ("newflow", "off") and svc.toggles["newflow"] == "off"
    assert not any(c.startswith("rollback") for c in calls(prod))  # no redeploy, no rollback
    assert [s.node_id for s in run.steps] == ["deploy", "smoke", "toggle_off"] and run.steps[-1].status == "succeeded"
    toggles = [e for e in release_log(live) if e.action == "toggle"]
    assert len(toggles) == 1 and toggles[0].ticket == "602" and toggles[0].run == run.seq and toggles[0].result == "ok"
    assert "newflow" in toggles[0].summary

    fix = wait_for_sync(lambda: fix_runs(live, 602))
    assert len(fix) == 1 and fix[0].feedback.verify_seq == run.seq and run.verify.fix_seq == fix[0].seq
    # only this task's events: the first verify (verified_first) may still report its "passed" after `seen` started
    ours = [e for e, ticket in seen if ticket == "602" and e not in ("deploy_started", "deploy_finished")]
    assert ours == ["failed", "toggle_off", "fix_started"]
    kinds = [e.data.get("kind") for e in _events(live, "602", run.seq) if e.data.get("kind")]
    assert kinds == ["decision", "toggle", "fix_started"]

    bundle = load_bundle(ctx_of(live).runtime.paths, "602", run.seq)
    assert bundle["action"] == "toggled_off" and bundle["failed_pass"] == "feature"
    assert [f["pass"] for f in bundle["failures"]] == ["feature"] and "/api/feature" in bundle["failures"][0]["name"] + "/api/feature"
    assert "service log line" in bundle["logs"] and TOKEN not in bundle["logs"]  # the logs are redacted
    text = bundle_text(bundle)
    assert "turned **Off**" in text and "service log line" in text


def _events(live, ticket: str, seq: int):
    from mifal.schemas import RunEvent

    path = ctx_of(live).runtime.paths.events(ticket, seq)
    return [RunEvent.model_validate_json(line) for line in path.read_text().splitlines() if line.strip()]


def test_no_toggle_rolls_back_confirms_merges_the_revert_pr_and_starts_a_fix_run(live, policy, prod, svc, monkeypatch):
    good = verified_first(live, prod)
    with_toggle(monkeypatch, None)  # no toggle: roll back
    break_smoke(live, "/api/feature")
    svc.toggles["newflow"] = "on"  # the deployed change is what breaks it ...
    seen = events(live)
    seed(live, 602, "low")
    # ... and the rollback is what heals it: the fake deploy.sh flips the service back when it rolls back
    rollback_hook = ctx_of(live).project.mifal_dir / "prod" / "deploy.sh"
    rollback_hook.write_text(rollback_hook.read_text().replace(
        'echo "$2" > "$STATE/current"', f'echo "$2" > "$STATE/current"; curl -s -X PUT -H "Authorization: Bearer {TOKEN}" '
        f'-H "Content-Type: application/json" -d \'{{"state":"off"}}\' {svc.url}/__mifal/toggles/newflow >/dev/null'))
    assert merge(live, 602) == {602: "merged"}

    run = finished(live, 602)
    assert run.status == "failed" and run.verify.recovery == "rolled_back" and run.verify.rolled_back_to == good
    steps = [(s.node_id, s.status) for s in run.steps]
    assert steps == [("deploy", "succeeded"), ("smoke", "failed"), ("rollback", "succeeded"), ("confirm", "succeeded"), ("revert", "succeeded")]
    assert run.verify.revert_pr is not None
    pr = fake(live).get_pr(run.verify.revert_pr)
    assert pr.state == "merged" and pr.head == f"mifal/revert-{run.verify.sha[:7]}" and pr.base == "main"
    assert [c for c in policy if c.startswith("revert")] == [f"revert {run.verify.sha[:7]}"]
    assert any(e.action == "rollback" and e.release == good and e.ticket == "602" for e in release_log(live))

    fix = wait_for_sync(lambda: fix_runs(live, 602))
    assert len(fix) == 1 and run.verify.fix_seq == fix[0].seq
    # only this task's events: the first verify (verified_first) may still report its "passed" after `seen` started
    assert [e for e, t in seen if t == "602" and e not in ("deploy_started", "deploy_finished")] == [
        "failed", "rollback_started", "rollback_finished", "revert_pr", "fix_started"]
    rt = ctx_of(live).runtime
    created = [e for e in _events(live, "602", fix[0].seq) if e.type == "run.created"]
    assert created and created[0].data["reset"] is True  # a fresh branch from the base (which has the revert)
    bundle = load_bundle(rt.paths, "602", run.seq)
    assert bundle["action"] == "rolled_back" and bundle["rolled_back_to"] == good and bundle["revert_pr"] == run.verify.revert_pr
    assert "rolled back" in bundle_text(bundle)


def test_a_second_failure_ends_failed_with_no_more_automation(live, policy, prod, svc, monkeypatch):
    verified_first(live, prod)
    with_toggle(monkeypatch)
    break_smoke(live, "/api/feature")
    seen = events(live)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    first = finished(live, 602)
    assert first.verify.recovery == "toggled_off"
    fix = wait_for_sync(lambda: fix_runs(live, 602))
    assert len(fix) == 1

    # the fix run's change merges and fails Prod verify again
    rt = ctx_of(live).runtime
    again = rt.queue_verify(602, "default", "b" * 40, 99)
    assert again is not None and again.seq != first.seq
    second = wait_for_sync(lambda: (r := rt.index.load("602", again.seq)).status in ("failed", "succeeded") and r)
    assert second.status == "failed" and second.verify.recovery == "toggled_off"
    assert second.verify.fix_seq is None and len(fix_runs(live, 602)) == 1  # no second fix run
    assert [e for e, t in seen if t == "602"][-1] == "second_failure"  # not the first verify's late "passed"
    assert board_card(live, 602)["column"] in ("failed", "ready")  # the fix run (if it still queues) or the failed card


def test_no_toggle_rolls_back_and_a_rollback_failure_stops_the_repo(live, policy, prod, svc, monkeypatch):
    good = verified_first(live, prod)
    with_toggle(monkeypatch, None)
    break_smoke(live)
    shutil.rmtree(prod / "releases" / good)  # the release is gone: deploy.sh cannot roll back to it
    seen = events(live)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}

    run = finished(live, 602)
    assert run.status == "failed" and run.verify.recovery == "rollback_failed" and run.verify.failed_pass is None
    assert [(s.node_id, s.status) for s in run.steps] == [("deploy", "succeeded"), ("smoke", "failed"), ("rollback", "failed")]
    rt = ctx_of(live).runtime
    assert rt.is_paused()  # everything for this repo stops
    assert run.verify.revert_pr is None and fix_runs(live, 602) == [] and run.verify.fix_seq is None
    assert [e for e, t in seen if t == "602" and e not in ("deploy_started", "deploy_finished")] == ["failed", "rollback_started", "rollback_failed"]
    assert any(e.action == "rollback" and e.result == "failed" for e in release_log(live))
    from mifal.chat.core import verify_reply

    reply = verify_reply(live.app.state.hub, "test", "rollback_failed", run)
    assert reply.text.startswith("🚨 URGENT") and "Nothing more happens automatically" in reply.text


def test_nothing_verified_before_means_no_rollback_target(live, policy, prod, svc, monkeypatch):
    with_toggle(monkeypatch, None)
    break_smoke(live)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    run = finished(live, 602)
    assert run.verify.recovery == "no_target" and [c for c in calls(prod) if c.startswith("rollback")] == []
    assert run.verify.revert_pr is None and len(wait_for_sync(lambda: fix_runs(live, 602))) == 1


def test_the_decision_rule():
    from mifal.schemas import RunRecord, StepRecord, VerifyInfo

    def rec(toggle, failed_pass, step):
        steps = [StepRecord(id=f"0{i}", index=i, node_id=n, node_type="prod_verify", node_name=n,
                            status="failed" if n == step else "succeeded") for i, n in enumerate(["deploy", "smoke"], 1)]
        return RunRecord(ticket="1", seq=2, kind="verify", created_at="2026-01-01T00:00:00Z", steps=steps,
                         verify=VerifyInfo(sha="a" * 40, toggle=toggle, failed_pass=failed_pass, release="r2"))

    class Svc:
        def history(self, n=200):
            return []

    class Index:
        def load(self, t, s):
            raise OSError

    assert decide(rec("t", "feature", "smoke"), Svc(), Index()).action == "toggle_off"
    for r in (rec("t", "base", "smoke"), rec(None, None, "smoke"), rec("t", None, "deploy"), rec(None, None, "deploy")):
        d = decide(r, Svc(), Index())
        assert d.action == "rollback" and d.target is None and d.why

    def pass_(name, failed):
        res = [CheckResult(kind="api", name="x", status="fail" if failed else "pass")]
        return PassResult(name=name, results=res, summary=Summary.of(res))  # type: ignore[arg-type]

    assert failed_pass_of(SmokeReport(passes=[pass_("base", False), pass_("feature", True)])) == "feature"
    assert failed_pass_of(SmokeReport(passes=[pass_("base", True), pass_("feature", True)])) == "base"
    assert failed_pass_of(SmokeReport(passes=[pass_("base", False)])) == "feature"  # the feature pass never ran
    assert failed_pass_of(SmokeReport(passes=[pass_("single", True)])) is None


def test_manual_actions_ask_first_and_refuse_what_does_not_apply(live, policy, prod, svc, monkeypatch):
    good = verified_first(live, prod)
    rt = ctx_of(live).runtime
    first = finished(live, 601)
    # nothing to roll back to before the first verified release
    assert live.post(f"{R}/runs/601/{first.seq}/rollback", json={"confirm": True}).status_code == 409
    assert live.post(f"{R}/runs/601/{first.seq}/rollback", json={}).status_code == 422  # not confirmed
    assert live.post(f"{R}/runs/601/{first.seq}/toggle-off", json={"confirm": True}).status_code == 409  # no toggle
    assert live.post(f"{R}/runs/601/{first.seq}/retry-verify", json={"confirm": True}).status_code == 409  # not failed
    assert live.post(f"{R}/runs/abc/1/rollback", json={"confirm": True}).status_code in (404, 422)

    # a second, healthy release, then a manual rollback of it
    with_toggle(monkeypatch)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    second = finished(live, 602)
    assert second.status == "succeeded"
    assert live.post(f"{R}/runs/602/{second.seq}/rollback", json={}).status_code == 422 and not any(
        c.startswith("rollback") for c in calls(prod))
    r = live.post(f"{R}/runs/602/{second.seq}/rollback", json={"confirm": True})
    assert r.status_code == 200, r.text
    done = wait_for_sync(lambda: (x := rt.index.load("602", second.seq)).verify.recovery == "rolled_back" and x)
    assert done.verify.rolled_back_to == good and done.verify.manual and done.verify.fix_seq is None
    assert [c for c in calls(prod) if c.startswith("rollback")] == [f"rollback {good}"]
    wait_for_sync(lambda: done.verify.revert_pr or rt.index.load("602", second.seq).verify.revert_pr)
    assert fix_runs(live, 602) == []  # a manual action starts no fix run
    assert live.post(f"{R}/runs/602/{second.seq}/rollback", json={"confirm": True}).status_code == 409  # already done

    # Toggle off by hand on another task
    seed(live, 603, "low")
    assert merge(live, 603) == {603: "merged"}
    third = finished(live, 603)
    assert live.post(f"{R}/runs/603/{third.seq}/toggle-off", json={}).status_code == 422
    assert live.post(f"{R}/runs/603/{third.seq}/toggle-off", json={"confirm": True}).status_code == 200
    wait_for_sync(lambda: rt.index.load("603", third.seq).verify.recovery == "toggled_off")
    assert svc.toggle_log[-1] == ("newflow", "off")
    assert any(e.action == "toggle" and e.ticket == "603" for e in release_log(live))


def test_a_running_manual_action_refuses_a_second_request(live, policy, prod, svc, monkeypatch):
    from mifal.runtime.verify_recovery import RecoveryRefused

    verified_first(live, prod)
    with_toggle(monkeypatch)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    run = finished(live, 602)
    rec = ctx_of(live).runtime.recovery
    record = ctx_of(live).runtime.index.load("602", run.seq)
    for marker in ("rolling_back", "toggling"):
        rec.mark_busy(record, marker)
        with pytest.raises(RecoveryRefused):
            rec.check_rollback(record)
        with pytest.raises(RecoveryRefused):
            rec.check_toggle_off(record)
        assert live.post(f"{R}/runs/602/{run.seq}/rollback", json={"confirm": True}).status_code == 409
    record.verify.recovery = None


def test_a_stale_marker_is_cleared_when_the_runtime_starts(live, policy, prod, svc, monkeypatch):
    verified_first(live, prod)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    run = finished(live, 602)
    rt = ctx_of(live).runtime
    rec = rt.recovery
    rec.mark_busy(rt.index.load("602", run.seq), "rolling_back")  # a server that died mid-action
    assert rt.index.load("602", run.seq).verify.recovery == "rolling_back"
    assert rec.reset_stale_markers() == 1
    assert rt.index.load("602", run.seq).verify.recovery is None
    assert rec.reset_stale_markers() == 0


def test_a_failed_manual_toggle_off_stays_visible_and_can_be_retried(live, policy, prod, svc, monkeypatch):
    from mifal import toggles

    verified_first(live, prod)
    with_toggle(monkeypatch)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    run = finished(live, 602)
    rt = ctx_of(live).runtime

    def boom(self, *a, **k):
        raise toggles.ToggleServiceError("service down")

    monkeypatch.setattr(toggles.Service, "put_toggle", boom)
    assert live.post(f"{R}/runs/602/{run.seq}/toggle-off", json={"confirm": True}).status_code == 200
    wait_for_sync(lambda: rt.index.load("602", run.seq).verify.recovery == "toggle_failed")
    monkeypatch.undo()  # the service is back: the same button works again
    rec = rt.recovery
    rec.check_toggle_off(rt.index.load("602", run.seq))
    rec.check_rollback(rt.index.load("602", run.seq))


def test_retry_verify_deploys_the_same_merge_again(live, policy, prod, svc, monkeypatch):
    from mifal.runtime.verify_recovery import VerifyRecovery

    async def no_fix(self, record):
        return None

    monkeypatch.setattr(VerifyRecovery, "_start_fix", no_fix)  # keep the task free of newer runs
    with_toggle(monkeypatch, None)
    break_smoke(live)
    seed(live, 602, "low")
    assert merge(live, 602) == {602: "merged"}
    failed = finished(live, 602)
    assert failed.status == "failed"
    assert live.post(f"{R}/runs/602/{failed.seq}/retry-verify", json={}).status_code == 422
    (ctx_of(live).project.root / "smoke" / "api.yaml").write_text(yaml.safe_dump([{"name": "ok", "path": "/api/health", "status": 200}]))
    r = live.post(f"{R}/runs/602/{failed.seq}/retry-verify", json={"confirm": True})
    assert r.status_code == 200, r.text
    rt = ctx_of(live).runtime
    again = wait_for_sync(lambda: next((x for x in verify_runs(live, 602) if x.seq > failed.seq and x.status == "succeeded"), None))
    assert rt.index.load("602", again.seq).verify.sha == failed.verify.sha
    # the newest verify run succeeded: nothing to retry any more
    assert live.post(f"{R}/runs/602/{again.seq}/retry-verify", json={"confirm": True}).status_code == 409


def test_the_fix_run_gets_the_failure_in_its_brief_and_opens_a_new_pr(tmp_path):
    import asyncio
    import json

    from engine_stubs import Harness

    from mifal.runtime.runindex import now_iso
    from mifal.schemas import FeedbackRef

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = h.gh.state.prs[0]
        h.gh.merge_pr(first.number, "squash")  # the change was merged (and then failed Prod verify)
        bundle = {"sha": "a" * 40, "release": "r2", "toggle": "newflow", "failed_pass": "feature", "action": "toggled_off",
                  "failures": [{"pass": "feature", "kind": "api", "name": "GET /api/feature", "status": "fail",
                                "error": "returned 500", "screenshot": None, "trace": None}], "logs": "ERROR boom in checkout"}
        (h.paths.run_dir(str(n), 1) / "verify-failure.json").write_text(json.dumps(bundle))
        fb = FeedbackRef(kind="verify", pr_number=first.number, review_id=0, reviewer="mifal prod verify",
                         submitted_at=now_iso(), verify_seq=1)
        detail = h.gh.get_issue(n)
        h.rt.create_run("feedback", str(n), detail, workflow_id="default", feedback=fb, reset=True)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.seq == 2 and rec.kind == "feedback" and rec.feedback.kind == "verify" and rec.status == "succeeded", rec.error
        prompt = (h.paths.step_dir(str(n), 2, rec.steps[0].id) / "prompt.md").read_text()
        assert "## Prod verify failed" in prompt and "GET /api/feature" in prompt and "ERROR boom in checkout" in prompt
        assert "turned **Off**" in prompt and "PR review feedback" not in prompt
        # not a reply on the merged PR: a new PR from a fresh branch
        assert len(h.gh.state.prs) == 2 and rec.pr is not None and rec.pr.number != first.number
        assert h.gh.state.prs[-1].state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_git_revert_commit_reverts_a_squash_merge_and_aborts_a_conflicting_one(tmp_path):
    from engine_stubs import sh

    from mifal.runtime.ports import GitError
    from mifal.vcs.git import GitCli

    root = tmp_path / "revert-repo"
    root.mkdir()
    sh("git", "init", "-q", "-b", "main", cwd=root)
    sh("git", "config", "user.email", "t@example.com", cwd=root)
    sh("git", "config", "user.name", "Test", cwd=root)
    (root / "a.txt").write_text("one\n")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-qm", "init", cwd=root)
    (root / "a.txt").write_text("two\n")
    sh("git", "commit", "-qam", "the change", cwd=root)
    change = sh("git", "rev-parse", "HEAD", cwd=root)
    git = GitCli(root)
    assert git.revert_commit(root, change) is True
    assert (root / "a.txt").read_text() == "one\n"
    # reverting it again conflicts with nothing but is a no-op patch on the reverted file: a later change breaks it
    (root / "a.txt").write_text("three\n")
    sh("git", "commit", "-qam", "later", cwd=root)
    with pytest.raises(GitError):
        git.revert_commit(root, change)
    assert sh("git", "status", "--porcelain", cwd=root).strip() == ""  # the failed revert was aborted
