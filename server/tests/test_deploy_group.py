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

    asyncio.run(svc.deploy(new))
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
    (prod / "mode").write_text("nojson")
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
