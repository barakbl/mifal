"""Deploy all merged (docs/prod.md): the verify runs that wait for a deploy are one group, deployed once, and an older
commit never goes over a newer live one. A real small git repo and a fake `deploy.sh`: every test checks which commits
the script was really called with (`calls(prod)`)."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest
import yaml
from api_helpers import R, ctx_of
from engine_stubs import wait_for_sync
from prod_helpers import calls
from test_deploy_manager import commit, wait_job
from test_prod_verify_run import (  # noqa: F401  (fixtures and helpers)
    deploy_all, finished, live, parked, prod, set_mode, set_paused, svc, verify_run, verify_runs,
)

from mifal import deploy_manager as dm
from mifal import live_version
from mifal.chat.base import IncomingMessage
from mifal.prod import ProdService
from mifal.schemas import ProdResult
from mifal.vcs.git import GitCli

pytestmark = pytest.mark.engine("scheduler")  # the scheduler starts the verify runs


def root_of(client) -> Path:
    return ctx_of(client).project.root


def merged(live, number: int, subject: str | None = None) -> str:
    """A ticket is merged: a real commit on the base branch and its verify run, as the merge stage queues it."""
    root = root_of(live)
    sha = commit(root, subject or f"change {number} (#{number})")
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", sha], cwd=root, check=True)  # what the base is now

    async def queue() -> None:
        ctx_of(live).runtime.queue_verify(number, "default", sha, None)

    live.portal.call(queue)
    return sha


def view(live) -> dict:
    return live.get(f"{R}/deploy/merged").json()


def press(live, **extra):
    v = view(live)
    return live.post(f"{R}/deploy/merged", json={"expect": v["expect"] or "x", "confirm": "", **extra})


def log_live(live, sha: str, release: str = "rlive") -> None:
    """The release log says `sha` is live (as after a deploy through the CLI)."""
    ProdService(ctx_of(live).project)._record(
        "deploy", ProdResult(status="ok", release=release, url="https://prod.example"), sha=sha)


def test_one_waiting_ticket_goes_live_with_one_deploy(live, prod):
    set_mode(live, "ask")
    sha = merged(live, 701)
    parked(live, 701)
    body = view(live)
    assert body["state"] == "waiting" and [t["number"] for t in body["tickets"]] == [701]
    assert body["target"]["sha"] == sha and body["relation"] == "newer" and body["needs_yes"] is False
    assert calls(prod) == []  # reading the list never runs the script

    assert press(live).status_code == 202
    assert finished(live, 701).status == "succeeded"
    assert calls(prod) == [f"deploy {sha}"]


def test_three_waiting_tickets_are_one_deploy_of_the_newest_commit(live, prod):
    set_mode(live, "ask")
    shas = [merged(live, n) for n in (711, 712, 713)]
    for n in (711, 712, 713):
        parked(live, n)
    body = view(live)
    assert [t["number"] for t in body["tickets"]] == [711, 712, 713] and body["target"]["sha"] == shas[2]

    started = press(live)
    assert started.status_code == 202 and started.json()["tickets"] == [711, 712, 713]
    runs = [finished(live, n) for n in (711, 712, 713)]
    assert [r.status for r in runs] == ["succeeded"] * 3
    assert calls(prod) == [f"deploy {shas[2]}"]  # one deploy, the newest commit
    assert {r.verify.release for r in runs} == {f"r{shas[2][:7]}"}  # the same result for all of them


def test_a_ticket_merged_while_waiting_joins_the_group(live, prod):
    set_mode(live, "ask")
    first = merged(live, 721)
    parked(live, 721)
    old = view(live)["expect"]
    second = merged(live, 722)
    parked(live, 722)
    assert view(live)["expect"] != old
    stale = live.post(f"{R}/deploy/merged", json={"expect": old})  # what the person saw is not the list any more
    assert stale.status_code == 409 and stale.json()["reason"] == "changed" and calls(prod) == []

    assert press(live).status_code == 202
    assert finished(live, 721).status == "succeeded" and finished(live, 722).status == "succeeded"
    assert calls(prod) == [f"deploy {second}"] and first != second


def test_a_ticket_merged_while_deploying_goes_live_with_the_next_deploy(live, prod, monkeypatch):
    gate, entered = threading.Event(), threading.Event()
    from mifal.runtime import verify as verify_mod

    real = verify_mod.run_smoke

    def slow(*args, **kwargs):
        entered.set()
        assert gate.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(verify_mod, "run_smoke", slow)
    set_mode(live, "ask")
    first = merged(live, 731)
    parked(live, 731)
    assert press(live).status_code == 202
    assert entered.wait(30)  # the smoke test of the first deploy runs now
    second = merged(live, 732)
    wait_for_sync(lambda: view(live)["next"] == [732] if view(live)["state"] == "running" else False)
    assert view(live)["running"]["tickets"] == [731]
    gate.set()
    assert finished(live, 731).status == "succeeded"
    assert calls(prod) == [f"deploy {first}"]  # the late ticket was not in this deploy

    parked(live, 732)
    assert press(live).status_code == 202
    assert finished(live, 732).status == "succeeded"
    assert calls(prod) == [f"deploy {first}", f"deploy {second}"]


def test_a_part_from_the_deploy_page_leaves_the_rest_waiting(live, prod):
    set_mode(live, "ask")
    assert live.get(f"{R}/deploy").status_code == 200  # the first read records the baseline
    first = merged(live, 741)
    second = merged(live, 742)
    parked(live, 741), parked(live, 742)

    posted = live.post(f"{R}/deploy/deploy", json={"sha": first, "confirm": "yes"})
    assert posted.status_code == 202, posted.text
    job = posted.json()
    assert wait_job(live, job["id"])["state"] == "passed"
    assert calls(prod) == [f"deploy {first}"]
    run = finished(live, 741)  # what the page put live is finished by itself
    assert run.status == "succeeded" and run.verify.live_note.startswith("Live since")
    wait_for_sync(lambda: [t["number"] for t in view(live)["tickets"]] == [742])
    assert verify_run(live, 742).status == "waiting"  # the rest goes on waiting
    assert view(live)["target"]["sha"] == second


def test_the_late_approval_never_puts_an_old_commit_over_a_new_one(live, prod, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "111")
    """A waits, A goes live through the Deploy page, B is deployed, then the old approvals arrive."""
    set_mode(live, "ask")
    assert live.get(f"{R}/deploy").status_code == 200  # the first read records the baseline
    a = merged(live, 751)
    run_a = parked(live, 751)
    job = live.post(f"{R}/deploy/deploy", json={"sha": a, "confirm": "yes"}).json()
    assert wait_job(live, job["id"])["state"] == "passed"
    assert finished(live, 751).status == "succeeded"
    b = merged(live, 752)
    parked(live, 752)
    assert press(live).status_code == 202
    assert finished(live, 752).status == "succeeded"
    assert calls(prod) == [f"deploy {a}", f"deploy {b}"]

    late = live.post(f"{R}/runs/751/{run_a.seq}/approve-deploy")  # the API
    assert late.status_code == 410 and late.json()["reason"] == "replaced" and "/deploy/merged" in late.json()["detail"]
    hub = live.app.state.hub
    reply = live.portal.call(hub.chat.controller.handle, IncomingMessage(  # the old Telegram button
        "telegram", "c1", "111", "", callback=f"d:test:751:{run_a.seq}"))
    assert "not approved per ticket" in reply.text
    assert calls(prod) == [f"deploy {a}", f"deploy {b}"]  # the script was not called again
    assert verify_run(live, 751).status == "succeeded"


def test_the_guard_refuses_a_commit_the_live_one_contains(tmp_path):
    from cli_helpers import make_git_repo

    from mifal.config import load_project

    root = make_git_repo(tmp_path / "repo")
    project = load_project(root)
    old, new = commit(root, "one (#1)"), commit(root, "two (#2)")
    from prod_helpers import setup_prod

    state = setup_prod(project, root.parent / "state")
    svc = ProdService(project)
    import asyncio

    asyncio.run(svc.deploy(new, confirm_live="unknown"))  # the log is empty: the first deploy needs the yes
    from mifal.prod import AlreadyLive

    with pytest.raises(AlreadyLive):
        asyncio.run(svc.deploy(old))
    with pytest.raises(AlreadyLive):
        asyncio.run(svc.deploy(new, confirm_live=new))  # a typed "yes" never lets it through either
    assert calls(state) == [f"deploy {new}"]
    assert live_version.compare(GitCli(root), new, old) == "contained"


def test_an_unknown_live_version_needs_a_typed_yes(live, prod):
    set_mode(live, "ask")
    sha = merged(live, 761)
    parked(live, 761)
    ProdService(ctx_of(live).project)._record("deploy", ProdResult(status="ok", release="rmystery"), sha=None)
    body = view(live)
    assert body["live"]["known"] is False and body["relation"] == "unknown" and body["needs_yes"] is True
    refused = press(live)
    assert refused.status_code == 422 and refused.json()["reason"] == "confirm" and calls(prod) == []

    assert press(live, confirm="yes").status_code == 202
    assert finished(live, 761).status == "succeeded"
    assert calls(prod) == [f"deploy {sha}"]


def test_another_line_of_history_shows_what_would_be_lost(live, prod):
    set_mode(live, "ask")
    root = root_of(live)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", "-b", "side"], cwd=root, check=True)
    side = commit(root, "side change (#770)")
    subprocess.run(["git", "checkout", "-q", "main"], cwd=root, check=True)
    log_live(live, side)
    sha = merged(live, 771)
    parked(live, 771)
    body = view(live)
    assert base != side and body["relation"] == "diverged" and body["needs_yes"] is True
    assert [c["sha"] for c in body["lost"]] == [side]
    assert press(live).status_code == 422 and calls(prod) == []

    assert press(live, confirm="yes").status_code == 202
    assert finished(live, 771).status == "succeeded" and calls(prod) == [f"deploy {sha}"]


def test_two_presses_at_the_same_time_deploy_once(live, prod):
    set_mode(live, "ask")
    sha = merged(live, 781)
    parked(live, 781)
    expect = view(live)["expect"]
    codes: list[int] = []

    def go() -> None:
        codes.append(live.post(f"{R}/deploy/merged", json={"expect": expect}).status_code)

    threads = [threading.Thread(target=go, name="mifal-test-press") for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(codes) == [202, 409]
    assert finished(live, 781).status == "succeeded"
    assert calls(prod) == [f"deploy {sha}"]


def test_a_failed_deploy_fails_every_ticket_of_it(live, prod):
    set_mode(live, "ask")
    [merged(live, n) for n in (791, 792, 793)]
    for n in (791, 792, 793):
        parked(live, n)
    (prod / "mode").write_text("faildeploy")
    assert press(live).status_code == 202
    runs = [finished(live, n) for n in (791, 792, 793)]
    assert [r.status for r in runs] == ["failed"] * 3
    assert len({r.error.message for r in runs}) == 1 and "deploy" in runs[0].error.message.lower()
    assert len(calls(prod)) == 1


def test_a_failed_smoke_test_fails_all_three_tickets_with_the_same_error(live, prod):
    root = root_of(live)
    (root / "smoke").mkdir()
    (root / "smoke" / "api.yaml").write_text(yaml.safe_dump([{"name": "broken", "path": "/api/broken", "status": 200}]))
    set_mode(live, "ask")
    shas = [merged(live, n) for n in (801, 802, 803)]
    for n in (801, 802, 803):
        parked(live, n)
    assert press(live).status_code == 202
    runs = [finished(live, n) for n in (801, 802, 803)]
    assert [r.status for r in runs] == ["failed"] * 3
    assert len({r.error.message for r in runs}) == 1 and "smoke" in runs[0].error.message.lower()
    assert calls(prod) == [f"deploy {shas[2]}"]
    assert press(live).status_code == 409  # nothing waits any more: no second deploy by itself
    # nothing happened by itself: no rollback, no revert PR, no fix run
    assert all(r.verify.recovery is None and r.verify.fix_seq is None for r in runs)
    body = view(live)
    assert body["state"] == "failed" and body["failed"]["tickets"] == [801, 802, 803]
    assert body["failed"]["suggested_fix"] in (801, 802, 803) and "smoke" in body["failed"]["error"].lower()

    deploy = body["failed"]["id"]
    decide = f"{R}/deploy/merged/decision"
    assert live.post(decide, json={"deploy": "9-9", "action": "keep", "confirm": True}).status_code == 404
    assert live.post(decide, json={"deploy": deploy, "action": "keep", "confirm": False}).status_code == 422
    assert live.post(decide, json={"deploy": deploy, "action": "keep", "fix_ticket": 99, "confirm": True}).json()["reason"] == "unknown_ticket"
    agent = live.post(decide, json={"deploy": deploy, "action": "keep", "confirm": True}, headers={"X-Mifal-Agent": "1"})
    assert agent.status_code == 403 and view(live)["state"] == "failed"
    assert live.post(decide, json={"deploy": deploy, "action": "keep", "confirm": True}).status_code == 202
    assert view(live)["state"] == "empty" and calls(prod) == [f"deploy {shas[2]}"]


def test_automatic_mode_deploys_only_the_newest_once_for_all(live, prod):
    set_mode(live, "auto")
    set_paused(live, True)  # the three runs are queued together
    shas = [merged(live, n) for n in (811, 812, 813)]
    wait_for_sync(lambda: all(verify_runs(live, n) for n in (811, 812, 813)))
    set_paused(live, False)
    runs = [finished(live, n) for n in (811, 812, 813)]
    assert [r.status for r in runs] == ["succeeded"] * 3
    assert calls(prod) == [f"deploy {shas[2]}"]


def test_a_restart_in_the_middle_frees_a_member_whose_leader_is_gone(live, prod):
    set_mode(live, "ask")
    merged(live, 821)
    run = parked(live, 821)
    rt = ctx_of(live).runtime
    run.verify.wait_for, run.verify.awaiting_approval, run.verify.deploy_id = "group", False, "999-1"  # the leader never started
    rt.index.upsert(run)
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, run)
    assert [t["number"] for t in view(live)["tickets"]] == []
    live.portal.call(lambda: _repair(rt))
    again = verify_run(live, 821)
    assert again.verify.awaiting_approval is True and again.verify.wait_for == ""
    assert [t["number"] for t in view(live)["tickets"]] == [821]


async def _repair(rt) -> None:
    rt.deploy_group.repair()


def test_the_old_route_names_the_new_one_and_an_agent_cannot_press(live, prod):
    set_mode(live, "ask")
    merged(live, 831)
    run = parked(live, 831)
    gone = live.post(f"{R}/runs/831/{run.seq}/approve-deploy")
    assert gone.status_code == 410 and gone.json()["reason"] == "replaced" and "/deploy/merged" in gone.json()["detail"]
    v = view(live)
    refused = live.post(f"{R}/deploy/merged", json={"expect": v["expect"]}, headers={"X-Mifal-Agent": "1"})
    assert refused.status_code == 403 and refused.json()["reason"] == "agent_refused"
    assert calls(prod) == [] and verify_run(live, 831).status == "waiting"


def test_dm_asks_again_when_the_list_changed(live, prod, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "111")
    set_mode(live, "ask")
    merged(live, 841)
    parked(live, 841)
    hub = live.app.state.hub
    reply = live.portal.call(hub.chat.controller.handle, IncomingMessage("telegram", "c1", "111", "", callback="dl:test"))
    (button,) = [b for row in reply.buttons for b in row if b.data.startswith("dm:test:")]
    merged(live, 842)
    parked(live, 842)
    again = live.portal.call(hub.chat.controller.handle, IncomingMessage("telegram", "c1", "111", "", callback=button.data))
    assert "list changed" in again.text and calls(prod) == []
    assert any(b.data.startswith("dm:test:") and b.data != button.data for row in again.buttons for b in row)


# -- the review of the first build: smoke tests that are still running, retries, rollbacks, automatic deploys ---------------


def latest(live, number: int):
    runs = verify_runs(live, number)
    return ctx_of(live).runtime.index.load(str(number), max(runs, key=lambda r: r.seq).seq)


def break_smoke_test(live) -> None:
    root = root_of(live)
    (root / "smoke").mkdir(exist_ok=True)
    (root / "smoke" / "api.yaml").write_text(yaml.safe_dump([{"name": "broken", "path": "/api/broken", "status": 200}]))


def test_reading_the_list_during_a_smoke_test_does_not_finish_the_members(live, prod, monkeypatch):
    from mifal.runtime import verify as verify_mod

    gate, entered = threading.Event(), threading.Event()
    real = verify_mod.run_smoke

    def slow(*args, **kwargs):
        entered.set()
        assert gate.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(verify_mod, "run_smoke", slow)
    break_smoke_test(live)
    set_mode(live, "ask")
    [merged(live, n) for n in (1101, 1102, 1103)]
    for n in (1101, 1102, 1103):
        parked(live, n)
    assert press(live).status_code == 202
    assert entered.wait(30)  # deploy.sh returned: the release log says the commit is live, the smoke test still runs
    for _ in range(3):  # the column polls every few seconds
        assert view(live)["state"] == "running"
    assert [verify_run(live, n).status for n in (1101, 1102)] == ["waiting", "waiting"]
    gate.set()
    runs = [finished(live, n) for n in (1101, 1102, 1103)]
    assert [r.status for r in runs] == ["failed"] * 3  # the smoke test failed: every ticket shows it
    assert len(calls(prod)) == 1


def test_a_retry_after_a_failed_smoke_test_still_goes_through_the_smoke_test(live, prod):
    break_smoke_test(live)
    set_mode(live, "ask")
    merged(live, 1111)
    parked(live, 1111)
    assert press(live).status_code == 202
    first = finished(live, 1111)
    assert first.status == "failed" and len(calls(prod)) == 1
    rt = ctx_of(live).runtime
    retry = live.post(f"{R}/runs/1111/{first.seq}/retry-verify", json={"confirm": True})
    assert retry.status_code == 200, retry.text
    again_seq = retry.json()["seq"]
    for _ in range(3):  # reading the list must not turn the retry into a verified run
        view(live)
    wait_for_sync(lambda: rt.index.load("1111", again_seq).status in ("succeeded", "failed"))
    again = rt.index.load("1111", again_seq)
    assert again.status == "failed" and [(s.node_id, s.status) for s in again.steps][-1] == ("smoke", "failed")
    assert len(calls(prod)) == 1  # nothing was deployed again


def test_after_a_rollback_the_other_tickets_wait_again_and_only_the_picked_one_is_reverted(live, prod, monkeypatch):
    import asyncio

    script_calls = calls
    from test_prod_verify_run import seed

    ctx = ctx_of(live)
    git = ctx.runtime.ports.git
    done: list[str] = []
    monkeypatch.setattr(git, "fetch", lambda branch: done.append(f"fetch {branch}"))
    monkeypatch.setattr(git, "create_branch_worktree", lambda path, branch, base: done.append(f"worktree {branch}"))
    monkeypatch.setattr(git, "revert_commit", lambda worktree, sha: done.append(f"revert {sha}") or True)
    monkeypatch.setattr(git, "push", lambda worktree, branch, force=True: done.append(f"push {branch}"))
    monkeypatch.setattr(git, "remove_worktree", lambda path, delete_branch=None: done.append("remove"))
    set_mode(live, "ask")
    for n in (1201, 1202, 1203, 1204):
        seed(live, n, "low")
    good = merged(live, 1201)
    parked(live, 1201)
    assert press(live).status_code == 202 and finished(live, 1201).status == "succeeded"
    break_smoke_test(live)
    shas = {n: merged(live, n) for n in (1202, 1203, 1204)}
    for n in shas:
        parked(live, n)
    assert press(live).status_code == 202
    assert [finished(live, n).status for n in shas] == ["failed"] * 3
    body = view(live)
    assert body["failed"]["rollback_to"] and body["failed"]["tickets"] == [1202, 1203, 1204]

    (root_of(live) / "smoke" / "api.yaml").unlink()  # the rollback is what heals prod: the base smoke passes
    decision = {"deploy": body["failed"]["id"], "action": "rollback", "fix_ticket": 1203, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: [r for r in ctx.runtime.index.list(ticket="1203") if r.kind == "feedback"], 60)
    wait_for_sync(lambda: view(live)["failed"] is None and [t["number"] for t in view(live)["tickets"]] == [1202, 1204])
    assert done.count(f"revert {shas[1203]}") == 1 and not any(f"revert {shas[n]}" in done for n in (1202, 1204))
    assert not [r for n in (1202, 1204) for r in ctx.runtime.index.list(ticket=str(n)) if r.kind == "feedback"]  # no fix run
    body = view(live)
    assert {t["wait_for"] for t in body["tickets"]} == {"rolled_back"}
    n_calls = len(script_calls(prod))
    for _ in range(3):
        view(live)
    assert [c.split()[0] for c in script_calls(prod)].count("deploy") == 2 and len(script_calls(prod)) == n_calls
    assert good in script_calls(prod)[0]
    # an automatic deploy that would ship a rolled-back ticket asks first (d8)
    set_mode(live, "auto")
    shas[1205] = merged(live, 1205)
    wait_for_sync(lambda: [t["number"] for t in view(live)["tickets"]] == [1202, 1204, 1205])
    assert len(script_calls(prod)) == n_calls
    asyncio.run(asyncio.sleep(0))


def test_a_failed_deploy_stays_next_to_new_tickets_and_a_later_deploy_replaces_it(live, prod):
    break_smoke_test(live)
    set_mode(live, "ask")
    merged(live, 1301)
    parked(live, 1301)
    assert press(live).status_code == 202 and finished(live, 1301).status == "failed"
    merged(live, 1302)
    parked(live, 1302)
    body = view(live)
    assert body["state"] == "waiting" and [t["number"] for t in body["tickets"]] == [1302]
    assert body["failed"] is not None and body["failed"]["tickets"] == [1301]  # next to the waiting list, not instead
    (root_of(live) / "smoke" / "api.yaml").unlink()
    assert press(live).status_code == 202 and finished(live, 1302).status == "succeeded"
    assert view(live)["failed"] is None  # a later deploy that worked replaced it


def test_an_automatic_deploy_asks_before_it_ships_a_waiting_ask_ticket(live, prod):
    set_mode(live, "ask")
    merged(live, 1401)
    parked(live, 1401)
    set_mode(live, "auto")
    newest = merged(live, 1402)
    run = parked(live, 1402)
    assert run.verify.mode == "auto" and calls(prod) == []  # nothing went live by itself
    assert [t["number"] for t in view(live)["tickets"]] == [1401, 1402]
    assert press(live).status_code == 202
    assert finished(live, 1401).status == "succeeded" and finished(live, 1402).status == "succeeded"
    assert calls(prod) == [f"deploy {newest}"]


def test_an_automatic_deploy_stops_after_a_failed_deploy_nobody_decided_about(live, prod):
    break_smoke_test(live)
    set_mode(live, "auto")
    merged(live, 1501)
    run = finished(live, 1501)
    assert run.status == "failed" and run.verify.recovery is None and run.verify.fix_seq is None  # nothing by itself
    assert run.verify.deploy_id == f"1501-{run.seq}"
    assert view(live)["failed"]["id"] == run.verify.deploy_id  # the failed panel of the Deploy page has it
    (root_of(live) / "smoke" / "api.yaml").unlink()
    newest = merged(live, 1502)
    parked(live, 1502)
    assert len(calls(prod)) == 1  # the next merge did not ship the same broken change by itself
    assert press(live).status_code == 202 and finished(live, 1502).status == "succeeded"
    assert calls(prod)[-1] == f"deploy {newest}"


def test_the_button_works_when_another_process_owns_the_runtime(live, prod, monkeypatch):
    from mifal.runtime.requests import take_requests

    rt = ctx_of(live).runtime
    monkeypatch.setattr(rt, "_external", object())
    assert live.portal.call(rt.deploy_merged, "abc", "yes") is None
    (req,) = take_requests(rt.paths)
    assert req.action == "deploy_merged" and req.payload == {"expect": "abc", "confirm": "yes"}


def test_the_deploy_page_needs_the_typed_yes_when_the_live_version_is_unknown(live, prod):
    set_mode(live, "ask")
    assert live.get(f"{R}/deploy").status_code == 200
    sha = merged(live, 1601)
    parked(live, 1601)
    ProdService(ctx_of(live).project)._record("deploy", ProdResult(status="ok", release="rmystery"), sha=None)
    refused = live.post(f"{R}/deploy/deploy", json={"sha": sha, "confirm": ""})
    assert refused.status_code == 422 and refused.json()["reason"] == "confirm" and calls(prod) == []
    sandbox_yes = live.post(f"{R}/deploy/deploy", json={"sha": sha, "confirm": "yes"})  # the other warning's yes
    assert sandbox_yes.status_code == 422 and sandbox_yes.json()["reason"] == "confirm" and calls(prod) == []
    job = live.post(f"{R}/deploy/deploy", json={"sha": sha, "confirm": "yes", "confirm_live": "yes"})
    assert job.status_code == 202, job.text
    assert wait_job(live, job.json()["id"])["state"] == "passed" and calls(prod) == [f"deploy {sha}"]


def test_the_deploy_page_never_deploys_a_commit_the_live_one_contains(live, prod):
    set_mode(live, "ask")
    assert live.get(f"{R}/deploy").status_code == 200
    old = merged(live, 1611)
    new = merged(live, 1612)
    parked(live, 1611), parked(live, 1612)
    log_live(live, new)
    with pytest.raises(dm.DeployError) as refused:  # the page lists only newer commits; the guard holds anyway
        dm._live_check(ctx_of(live), old, "yes")  # a typed yes never lets it through
    assert refused.value.status == 409 and refused.value.reason == "already_live" and calls(prod) == []
    assert dm._live_check(ctx_of(live), merged(live, 1613), "") is None


def test_the_guard_counts_a_commit_marked_as_deployed(live, prod):
    import asyncio

    from mifal.prod import AlreadyLive

    set_mode(live, "ask")
    assert live.get(f"{R}/deploy").status_code == 200
    old = merged(live, 1621)
    new = merged(live, 1622)
    parked(live, 1621), parked(live, 1622)
    marked = live.post(f"{R}/deploy/mark", json={"sha": new, "confirm": "yes"})
    assert marked.status_code in (200, 201, 202), marked.text
    ctx = ctx_of(live)
    with pytest.raises(AlreadyLive):
        asyncio.run(ProdService(ctx.project, ctx.engine).deploy(old))
    assert calls(prod) == []


def test_a_running_deploy_page_job_holds_the_merge_line(live, prod, monkeypatch):
    from mifal.schemas import DeployJob

    rt = ctx_of(live).runtime
    assert rt._busy_line() is None
    job = DeployJob(id="j1", kind="deploy", state="running", sha="a" * 40, started_at="2026-12-25T10:00:00Z")
    monkeypatch.setattr(dm, "latest_job", lambda project: job)
    assert rt._busy_line() == 0  # no issue holds it, the deploy does
    monkeypatch.setattr(dm, "latest_job", lambda project: job.model_copy(update={"state": "passed"}))
    assert rt._busy_line() is None


def test_a_ticket_with_a_failed_sandbox_inside_the_target_is_named_and_needs_a_yes(live, prod):
    from mifal.schemas import SandboxStage

    set_mode(live, "ask")
    merged(live, 1701)
    held = parked(live, 1701)
    held.verify.sandbox = SandboxStage(name="stage", hold="smoke_failed")
    held.verify.awaiting_approval = False
    rt = ctx_of(live).runtime
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, held)
    rt.index.upsert(held)
    merged(live, 1702)
    parked(live, 1702)
    body = view(live)
    assert [t["number"] for t in body["tickets"]] == [1702] and [t["number"] for t in body["held"]] == [1701]
    assert body["needs_yes"] is True
    assert press(live).status_code == 422 and calls(prod) == []


def test_the_revert_of_a_rolled_back_ticket_ships_instead_of_the_commit_that_still_contains_it(live, prod):
    root = root_of(live)
    set_mode(live, "ask")
    broken = merged(live, 1801)
    parked(live, 1801)
    after = merged(live, 1802)
    parked(live, 1802)
    rt = ctx_of(live).runtime
    run = latest(live, 1801)  # 1801 was rolled back, its revert PR is not merged yet
    run.verify.revert_pr, run.verify.recovery, run.verify.awaiting_approval = 9, "revert_failed", False
    run.status = "failed"
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, run)
    rt.index.upsert(run)
    assert view(live)["blocked"]["reason"] == "revert_open"
    assert live.post(f"{R}/deploy/merged", json={"expect": view(live)["expect"]}).json()["reason"] == "revert_open"
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", f'Revert "change 1801 (#1801)"\n\nThis reverts commit {broken}.'],
                   cwd=root, check=True)  # what `git revert` writes (the real revert would conflict with the next commits)
    revert_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", revert_sha], cwd=root, check=True)
    body = view(live)
    assert body["target"]["sha"] == revert_sha and body["target"]["is_revert"] is True and body["blocked"] is None
    assert after != revert_sha
    assert press(live).status_code == 202
    assert finished(live, 1802).status == "succeeded" and calls(prod) == [f"deploy {revert_sha}"]


def test_one_approval_message_per_repo_is_edited_when_the_list_changes(live, prod, monkeypatch):
    import asyncio

    from mifal.chat.base import ChatService

    sent: list[str] = []
    edits: list[tuple[str, str]] = []

    class Recorder(ChatService):
        name = "telegram"

        async def start(self, handler) -> None: ...
        async def stop(self) -> None: ...
        async def send(self, chat_id: str, text: str) -> None: ...

        async def send_notification(self, chat_id: str, reply) -> str | None:
            if reply.text.startswith("🛑"):
                sent.append(reply.text)
                return "m1"
            return None

        async def edit_message(self, chat_id: str, message_id: str, reply) -> bool:
            edits.append((message_id, reply.text))
            return True

    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "111")
    hub = live.app.state.hub

    async def arm() -> None:
        hub.chat._loop = asyncio.get_running_loop()
        hub.chat._running["telegram"] = Recorder()

    live.portal.call(arm)
    try:
        set_mode(live, "ask")
        merged(live, 1901)
        parked(live, 1901)
        wait_for_sync(lambda: len(sent) == 1)
        merged(live, 1902)
        parked(live, 1902)
        wait_for_sync(lambda: len(edits) == 1)
        assert len(sent) == 1 and edits[0][0] == "m1" and "#1901, #1902" in edits[0][1]
    finally:
        hub.chat._running.clear()


def _recording_service(slow: bool = False):
    import asyncio

    from mifal.chat.base import ChatService

    class Recorder(ChatService):
        name = "telegram"

        def __init__(self) -> None:
            super().__init__()
            self.sent: list[str] = []
            self.edits: list[tuple[str, str]] = []

        async def start(self, handler) -> None: ...
        async def stop(self) -> None: ...
        async def send(self, chat_id: str, text: str) -> None: ...

        async def send_notification(self, chat_id: str, reply) -> str | None:
            if slow:
                await asyncio.sleep(0)  # the other event gets its turn while this one is still sending
                await asyncio.sleep(0)
            self.sent.append(reply.text)
            return "m1"

        async def edit_message(self, chat_id: str, message_id: str, reply) -> bool:
            self.edits.append((message_id, reply.text))
            return True

    return Recorder()


def test_the_approval_message_is_edited_after_a_restart_and_two_events_at_once_give_one_message(live, prod, monkeypatch):
    import asyncio

    from mifal.chat.manager import ChatManager
    from mifal.chat.base import Reply

    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "111")
    hub = live.app.state.hub
    reply = Reply(text="🛑 Waiting for a deploy")

    async def go() -> tuple:
        first = ChatManager(hub)
        first_svc = _recording_service(slow=True)
        first._running["telegram"] = first_svc
        await asyncio.gather(first._approval("test", reply), first._approval("test", reply))  # two events at once
        restarted = ChatManager(hub)  # a restart: nothing in memory
        again = _recording_service()
        restarted._running["telegram"] = again
        await restarted._approval("test", reply)
        return first_svc, again

    first_svc, again = live.portal.call(go)
    assert len(first_svc.sent) == 1 and len(first_svc.edits) == 1 and first_svc.edits[0][0] == "m1"
    assert again.sent == [] and [m for m, _ in again.edits] == ["m1"]

    async def after_a_deploy() -> int:
        manager = ChatManager(hub)
        await manager._forget_approvals("test")
        svc = _recording_service()
        manager._running["telegram"] = svc
        await manager._approval("test", reply)
        return len(svc.sent)

    assert live.portal.call(after_a_deploy) == 1  # a deploy started: the next approval is a message of its own


def test_rolling_back_a_single_ticket_keeps_its_revert_data(live, prod, monkeypatch):
    from test_prod_verify_run import seed

    ctx = ctx_of(live)
    git = ctx.runtime.ports.git
    monkeypatch.setattr(git, "fetch", lambda branch: None)
    monkeypatch.setattr(git, "create_branch_worktree", lambda path, branch, base: None)
    monkeypatch.setattr(git, "revert_commit", lambda worktree, sha: True)
    monkeypatch.setattr(git, "push", lambda worktree, branch, force=True: None)
    monkeypatch.setattr(git, "remove_worktree", lambda path, delete_branch=None: None)
    set_mode(live, "ask")
    for n in (1301, 1302):
        seed(live, n, "low")
    merged(live, 1301)
    parked(live, 1301)
    assert press(live).status_code == 202 and finished(live, 1301).status == "succeeded"
    break_smoke_test(live)
    merged(live, 1302)
    parked(live, 1302)
    assert press(live).status_code == 202 and finished(live, 1302).status == "failed"
    body = view(live)
    (root_of(live) / "smoke" / "api.yaml").unlink()
    decision = {"deploy": body["failed"]["id"], "action": "rollback", "fix_ticket": 1302, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: [r for r in ctx.runtime.index.list(ticket="1302") if r.kind == "feedback"], 60)
    saved = ctx.runtime.index.load("1302", finished(live, 1302).seq)
    assert saved.verify is not None
    assert saved.verify.recovery == "rolled_back" and saved.verify.revert_pr
    assert any(s.node_id == "rollback" for s in saved.steps) and any(s.node_id == "revert" for s in saved.steps)


def test_a_retry_that_passes_replaces_the_failed_deploy(live, prod):
    break_smoke_test(live)
    set_mode(live, "ask")
    merged(live, 1311)
    parked(live, 1311)
    assert press(live).status_code == 202
    first = finished(live, 1311)
    assert first.status == "failed" and view(live)["failed"] is not None
    (root_of(live) / "smoke" / "api.yaml").unlink()  # the smoke test is fixed
    rt = ctx_of(live).runtime
    retry = live.post(f"{R}/runs/1311/{first.seq}/retry-verify", json={"confirm": True})
    assert retry.status_code == 200, retry.text
    again_seq = retry.json()["seq"]
    wait_for_sync(lambda: view(live) and rt.index.load("1311", again_seq).status in ("succeeded", "failed"))  # a read settles
    assert rt.index.load("1311", again_seq).status == "succeeded"
    assert view(live)["failed"] is None


def _hold_the_leader_in_the_queue(live) -> None:
    """The scheduler never starts the run it is asked to: the pressed leader stays `queued`, not started."""
    rt = ctx_of(live).runtime
    rt._launch = lambda record: False  # type: ignore[method-assign]


def test_cancelling_a_queued_deploy_frees_the_other_tickets_without_a_restart(live, prod):
    """#1570: the leader was pressed and still waits in the queue; cancelling it must free its members at once."""
    set_mode(live, "ask")
    for n in (1601, 1602, 1603):
        merged(live, n)
        parked(live, n)
    _hold_the_leader_in_the_queue(live)
    assert press(live).status_code == 202
    members = wait_for_sync(lambda: [r for n in (1601, 1602, 1603) if (r := verify_run(live, n)).verify.wait_for == "group"] or None)
    assert len(members) == 2 and view(live)["tickets"] == []  # hidden while their deploy is in the queue
    (leader,) = [r for n in (1601, 1602, 1603) if (r := verify_run(live, n)).verify.wait_for != "group"]
    assert leader.status == "queued"

    assert live.post(f"{R}/runs/{leader.ticket}/{leader.seq}/cancel").status_code == 200

    assert verify_run(live, int(leader.ticket)).status == "cancelled"
    others = sorted(int(r.ticket) for r in members)
    assert sorted(t["number"] for t in view(live)["tickets"]) == others  # on the page again, waiting for a person
    assert all(verify_run(live, n).verify.wait_for == "" and verify_run(live, n).verify.awaiting_approval for n in others)
