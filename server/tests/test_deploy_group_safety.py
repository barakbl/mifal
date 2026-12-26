"""Deploy all merged, the safety rules (docs/prod.md): nothing ships by itself when the live version is not known, a
commit never goes over a newer live one (also one deployed outside mifal), and a rolled-back change is never deployed
again while its revert is open. A real small git repo and a fake `deploy.sh`: every test checks which commits the
script was really called with (`calls(prod)`)."""

from __future__ import annotations

import asyncio

import pytest
import yaml
from api_helpers import R, ctx_of
from engine_stubs import wait_for_sync
from prod_helpers import TOKEN, calls, setup_prod
import subprocess

from test_deploy_group import (  # noqa: F401  (fixtures and helpers)
    break_smoke_test, latest, merged, press, root_of, view,
)
from test_deploy_manager import commit
from test_prod_verify_run import finished, live, parked, prod, seed, set_mode, set_paused, svc, verify_run  # noqa: F401

from mifal.config import load_project
from mifal.prod import AlreadyLive, LiveUnknown, ProdService
from mifal.runtime.verify_recovery import _RevertFailed
from mifal.schemas import ProdResult

pytestmark = pytest.mark.engine("scheduler")  # the scheduler starts the verify runs


@pytest.fixture
def prod_unknown(live, svc, tmp_path):
    """Prod is set up but the release log is empty: nobody knows what is live."""
    project = ctx_of(live).project
    state = setup_prod(project, tmp_path / "prod-state")
    (project.mifal_dir / "prod" / "prod.yaml").write_text(
        yaml.safe_dump({"url": svc.url, "smoke_token": TOKEN, "timeout_s": 10, "deploy_timeout_s": 60}), encoding="utf-8")
    return state


def rolled_back_to(good: str) -> list[str]:
    """The script's log of a rollback to the release of `good` (the fake script logs the database downgrade too)."""
    return [f"rollback r{good[:7]}", "downgrade rev2"]


def run(coro):
    return asyncio.run(coro)


# -- rule 3 (d6): an empty release log is unknown ------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_a_first_deploy_with_an_empty_release_log_needs_one_typed_yes_also_in_auto(live, prod_unknown, mode):
    set_mode(live, mode)
    sha = merged(live, 901)
    parked(live, 901)  # in auto too: nothing deploys by itself
    body = view(live)
    assert body["live"]["known"] is False and body["relation"] == "unknown" and body["needs_yes"] is True
    assert calls(prod_unknown) == []
    refused = press(live)
    assert refused.status_code == 422 and refused.json()["reason"] == "confirm" and calls(prod_unknown) == []

    assert press(live, confirm="yes").status_code == 202
    assert finished(live, 901).status == "succeeded"
    assert calls(prod_unknown) == [f"deploy {sha}"]


# -- d4: the guard asks `deploy.sh current` under the lock ---------------------------------------------------------


def test_the_guard_asks_what_is_live_right_before_the_script_so_a_rollback_outside_mifal_counts(tmp_path):
    from cli_helpers import make_git_repo

    root = make_git_repo(tmp_path / "repo")
    project = load_project(root)
    c1, c2 = commit(root, "one (#1)"), commit(root, "two (#2)")
    state = setup_prod(project, tmp_path / "state")
    svc = ProdService(project)
    run(svc.deploy(c1, confirm_live="unknown"))  # the log is empty: the first deploy needs the yes
    run(svc.deploy(c2))
    (state / "current").write_text(f"r{c1[:7]}\n")  # somebody rolled prod back by hand: the log does not know
    run(svc.deploy(c2))  # the log says c2 is live, the script says c1: c2 is newer than what is live
    assert calls(state) == [f"deploy {c1}", f"deploy {c2}", f"deploy {c2}"]


def test_a_deploy_made_outside_mifal_is_never_put_under_by_an_older_commit(tmp_path):
    from cli_helpers import make_git_repo

    root = make_git_repo(tmp_path / "repo")
    project = load_project(root)
    c1, c2, c3 = commit(root, "one (#1)"), commit(root, "two (#2)"), commit(root, "three (#3)")
    state = setup_prod(project, tmp_path / "state")
    svc = ProdService(project)
    run(svc.deploy(c1, confirm_live="unknown"))
    # somebody deployed c3 by hand; the script switched the code but failed afterwards, and the log has it
    (state / "releases" / f"r{c3[:7]}").mkdir()
    (state / "releases" / f"r{c3[:7]}" / "db_revision").write_text("rev9\n")
    (state / "current").write_text(f"r{c3[:7]}\n")
    svc._record("deploy", ProdResult(status="failed", release=f"r{c3[:7]}"), sha=c3)
    with pytest.raises(AlreadyLive):
        run(svc.deploy(c2))  # the log alone says c1 is live and c2 is newer
    assert calls(state) == [f"deploy {c1}"]

    # a release nobody knows: not on any line the log can tell
    (state / "releases" / "rhand").mkdir()
    (state / "releases" / "rhand" / "db_revision").write_text("rev10\n")
    (state / "current").write_text("rhand\n")
    with pytest.raises(LiveUnknown):
        run(svc.deploy(c3))
    assert calls(state) == [f"deploy {c1}"]


# -- rule 2 of the owner's note: a rolled-back change is not shipped while its revert is open ------------------------


def _stub_git(ctx, monkeypatch) -> None:
    git = ctx.runtime.ports.git
    monkeypatch.setattr(git, "fetch", lambda branch: None)
    monkeypatch.setattr(git, "create_branch_worktree", lambda path, branch, base: None)
    monkeypatch.setattr(git, "revert_commit", lambda worktree, sha: True)
    monkeypatch.setattr(git, "push", lambda worktree, branch, force=True: None)
    monkeypatch.setattr(git, "remove_worktree", lambda path, delete_branch=None: None)

    async def never_merged(record, number):
        raise _RevertFailed("the revert PR's checks are still running")

    monkeypatch.setattr(ctx.runtime.recovery, "_merge_revert", never_merged)


def _revert_open(live, ticket: int, seq: int) -> bool:
    info = ctx_of(live).runtime.index.load(str(ticket), seq).verify
    return info is not None and info.recovery == "revert_failed" and info.revert_pending


def _nothing_ships(live, prod, expected_calls: list[str], newer: int) -> None:
    """A newer ticket is merged on top of the rolled-back change: the button, the Deploy page and Auto all refuse."""
    sha = merged(live, newer)
    parked(live, newer)
    body = view(live)
    assert body["blocked"]["reason"] == "revert_open" and body["blocked"]["text"]
    refused = press(live)
    assert refused.status_code == 409 and refused.json()["reason"] == "revert_open"
    page = live.post(f"{R}/deploy/deploy", json={"sha": sha, "confirm": "yes", "confirm_live": "yes"})
    assert page.status_code == 409 and page.json()["reason"] == "revert_open"
    assert calls(prod) == expected_calls  # the script was never called with the broken change again
    set_mode(live, "auto")
    auto_sha = merged(live, newer + 1)
    parked(live, newer + 1)  # automatic mode asks instead of deploying
    assert calls(prod) == expected_calls and auto_sha != sha
    set_mode(live, "ask")


def test_the_button_never_ships_the_change_of_a_ticket_whose_revert_is_open_also_when_it_is_the_leader(live, prod, monkeypatch):
    ctx = ctx_of(live)
    _stub_git(ctx, monkeypatch)
    set_mode(live, "ask")
    for n in (1401, 1402):
        seed(live, n, "low")
    good = merged(live, 1401)
    parked(live, 1401)
    assert press(live).status_code == 202 and finished(live, 1401).status == "succeeded"
    break_smoke_test(live)
    broken = merged(live, 1402)
    parked(live, 1402)
    assert press(live).status_code == 202 and finished(live, 1402).status == "failed"  # a deploy with one ticket
    body = view(live)
    (root_of(live) / "smoke" / "api.yaml").unlink()  # the rollback is what heals prod: the base smoke passes
    decision = {"deploy": body["failed"]["id"], "action": "rollback", "fix_ticket": 1402, "confirm": True}  # the leader
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    seq = finished(live, 1402).seq
    wait_for_sync(lambda: _revert_open(live, 1402, seq), 60)
    _nothing_ships(live, prod, [f"deploy {good}", f"deploy {broken}", *rolled_back_to(good)], 1403)


def test_the_button_never_ships_a_rolled_back_change_after_a_rollback_from_the_card(live, prod, monkeypatch):
    ctx = ctx_of(live)
    _stub_git(ctx, monkeypatch)
    set_mode(live, "ask")
    for n in (1411, 1412):
        seed(live, n, "low")
    good = merged(live, 1411)
    parked(live, 1411)
    assert press(live).status_code == 202 and finished(live, 1411).status == "succeeded"
    broken = merged(live, 1412)
    parked(live, 1412)
    assert press(live).status_code == 202
    run_1412 = finished(live, 1412)
    assert run_1412.status == "succeeded"
    # the card's (and the run page's, and Telegram's) Roll back: the same call
    rolled = live.post(f"{R}/runs/1412/{run_1412.seq}/rollback", json={"confirm": True})
    assert rolled.status_code == 200, rolled.text
    wait_for_sync(lambda: _revert_open(live, 1412, run_1412.seq), 60)
    _nothing_ships(live, prod, [f"deploy {good}", f"deploy {broken}", *rolled_back_to(good)], 1413)


def test_after_a_rollback_the_others_wait_and_settle_never_finishes_them_and_the_revert_holds_the_button(live, prod, monkeypatch):
    ctx = ctx_of(live)
    _stub_git(ctx, monkeypatch)
    set_mode(live, "ask")
    for n in (1421, 1422, 1423, 1424):
        seed(live, n, "low")
    good = merged(live, 1421)
    parked(live, 1421)
    assert press(live).status_code == 202 and finished(live, 1421).status == "succeeded"
    break_smoke_test(live)
    shas = {n: merged(live, n) for n in (1422, 1423, 1424)}
    for n in shas:
        parked(live, n)
    assert press(live).status_code == 202
    assert [finished(live, n).status for n in shas] == ["failed"] * 3
    failed = view(live)["failed"]
    (root_of(live) / "smoke" / "api.yaml").unlink()
    decision = {"deploy": failed["id"], "action": "rollback", "fix_ticket": 1423, "confirm": True}  # a middle one
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: view(live)["failed"] is None and [t["number"] for t in view(live)["tickets"]] == [1422, 1424], 60)
    expected = [f"deploy {good}", f"deploy {shas[1424]}", *rolled_back_to(good)]
    assert calls(prod) == expected

    async def settle() -> None:
        ctx.runtime.deploy_group.settle()  # prod went back: their commits are not live, they are not finished

    for _ in range(2):
        live.portal.call(settle)
    assert {t["wait_for"] for t in view(live)["tickets"]} == {"rolled_back"}
    assert [latest(live, n).status for n in (1422, 1424)] == ["waiting"] * 2
    assert view(live)["blocked"]["reason"] == "revert_open"  # 1424 is the leader; 1423's change is still on main
    refused = press(live)
    assert refused.status_code == 409 and refused.json()["reason"] == "revert_open"
    assert calls(prod) == expected


# -- rule 5: the fix run belongs to the ticket the person picked, whatever the action ---------------------------------


def _failed_deploy_of_three(live, first: int):
    """Three merged tickets, one deploy, a failed smoke test. Returns (the failed view, the tickets)."""
    seed(live, first - 1, "low")
    merged(live, first - 1)
    parked(live, first - 1)
    assert press(live).status_code == 202 and finished(live, first - 1).status == "succeeded"
    break_smoke_test(live)
    numbers = [first, first + 1, first + 2]
    for n in numbers:
        seed(live, n, "low")
        merged(live, n)
    for n in numbers:
        parked(live, n)
    assert press(live).status_code == 202
    assert [finished(live, n).status for n in numbers] == ["failed"] * 3
    return view(live)["failed"], numbers


def _fix_runs(live, number: int) -> list:
    return [r for r in ctx_of(live).runtime.index.list(ticket=str(number)) if r.kind == "feedback"]


def test_keeping_it_live_starts_the_fix_run_for_the_picked_ticket_and_nothing_else(live, prod):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1431)
    before = calls(prod)
    decision = {"deploy": failed["id"], "action": "keep", "fix_ticket": 1432, "confirm": True}  # not the leader
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1432), 60)
    assert [n for n in numbers if _fix_runs(live, n)] == [1432]
    assert calls(prod) == before  # prod was not touched: no rollback, no deploy


def test_turning_the_toggle_off_starts_the_fix_run_for_the_picked_ticket(live, prod, monkeypatch):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1441)
    ctx = ctx_of(live)
    leader = ctx.runtime.index.load(failed["id"].split("-")[0], int(failed["id"].split("-")[1]))
    leader.verify.toggle = "new-export"  # the deploy had a feature toggle
    from mifal.runtime.runindex import save_record

    save_record(ctx.runtime.paths, leader)
    ctx.runtime.index.upsert(leader)

    async def off(record) -> bool:
        record.verify.recovery = "toggled_off"
        return True

    monkeypatch.setattr(ctx.runtime.recovery, "_toggle_off", off)
    before = calls(prod)
    decision = {"deploy": failed["id"], "action": "toggle_off", "fix_ticket": 1441, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1441), 60)
    assert [n for n in numbers if _fix_runs(live, n)] == [1441]
    assert calls(prod) == before
    saved = ctx.runtime.index.load(leader.ticket, leader.seq)
    assert saved.verify.recovery == "toggled_off"  # the picked ticket's own save did not overwrite the leader's result


def test_a_deactivated_board_does_not_break_settling(live, prod, monkeypatch):
    from mifal.runtime.engine import WorkflowInactive

    set_mode(live, "ask")
    failed, _numbers = _failed_deploy_of_three(live, 1471)
    decision = {"deploy": failed["id"], "action": "keep", "fix_ticket": 1472, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1472), 60)
    (root_of(live) / "smoke" / "api.yaml").unlink()
    rt = ctx_of(live).runtime
    real = rt.create_run

    def inactive(kind, *a, **kw):
        if kind == "verify":
            raise WorkflowInactive("default")
        return real(kind, *a, **kw)

    merged(live, 1480)
    parked(live, 1480)
    monkeypatch.setattr(rt, "create_run", inactive)
    assert press(live).status_code == 202 and finished(live, 1480).status == "succeeded"
    assert latest(live, 1471).status == "failed"  # the board no longer verifies: it stays failed, nothing raised


def test_after_toggle_off_the_picked_leader_stays_failed_when_a_later_deploy_passes(live, prod, monkeypatch):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1451)
    ctx = ctx_of(live)
    leader_no = int(failed["id"].split("-")[0])
    leader = ctx.runtime.index.load(str(leader_no), int(failed["id"].split("-")[1]))
    leader.verify.toggle = "new-export"
    from mifal.runtime.runindex import save_record

    save_record(ctx.runtime.paths, leader)
    ctx.runtime.index.upsert(leader)

    async def off(record) -> bool:
        record.verify.recovery = "toggled_off"
        return True

    monkeypatch.setattr(ctx.runtime.recovery, "_toggle_off", off)
    decision = {"deploy": failed["id"], "action": "toggle_off", "fix_ticket": leader_no, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, leader_no), 60)
    (root_of(live) / "smoke" / "api.yaml").unlink()
    merged(live, 1460)
    parked(live, 1460)
    assert press(live).status_code == 202 and finished(live, 1460).status == "succeeded"
    for n in numbers:
        if n != leader_no:
            wait_for_sync(lambda n=n: latest(live, n).status == "succeeded", 60)
    assert latest(live, leader_no).status == "failed" and latest(live, leader_no).verify.live_note == ""


# -- rule 4: the leader's own commit stays in the record when a revert commit ships ---------------------------------


def test_a_revert_commit_that_ships_keeps_the_leaders_own_commit(live, prod):
    import subprocess

    root = root_of(live)
    set_mode(live, "ask")
    broken = merged(live, 1451)
    parked(live, 1451)
    after = merged(live, 1452)
    parked(live, 1452)
    rolled = latest(live, 1451)
    rolled.verify.revert_pr, rolled.verify.awaiting_approval, rolled.status = 9, False, "failed"
    from mifal.runtime.runindex import save_record

    rt = ctx_of(live).runtime
    save_record(rt.paths, rolled)
    rt.index.upsert(rolled)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", f'Revert "change 1451 (#1451)"\n\nThis reverts commit {broken}.'],
                   cwd=root, check=True)
    revert_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", revert_sha], cwd=root, check=True)
    assert press(live).status_code == 202 and finished(live, 1452).status == "succeeded"
    assert calls(prod) == [f"deploy {revert_sha}"]
    leader = latest(live, 1452).verify
    assert leader.sha == revert_sha and leader.own_sha == after and leader.own == after  # picking it later reverts `after`


def test_the_deploy_page_asks_for_a_yes_when_the_commit_has_a_reverted_change_without_its_revert(live, prod):
    import subprocess

    root = root_of(live)
    set_mode(live, "ask")
    broken = merged(live, 1461)
    parked(live, 1461)
    after = merged(live, 1462)
    parked(live, 1462)
    rolled = latest(live, 1461)
    rolled.verify.revert_pr, rolled.verify.awaiting_approval, rolled.status = 9, False, "failed"
    from mifal.runtime.runindex import save_record

    rt = ctx_of(live).runtime
    save_record(rt.paths, rolled)
    rt.index.upsert(rolled)
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", f'Revert "change 1461 (#1461)"\n\nThis reverts commit {broken}.'],
                   cwd=root, check=True)
    revert_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", revert_sha], cwd=root, check=True)
    page = live.post(f"{R}/deploy/deploy", json={"sha": after, "confirm": "yes", "confirm_live": ""})
    assert page.status_code == 422 and page.json()["reason"] == "confirm" and calls(prod) == []


# -- the guard finds what the log does not say: the person can type the yes ------------------------------------------


def test_when_only_deploy_sh_current_disagrees_the_page_shows_it_and_the_yes_deploys(live, prod):
    set_mode(live, "ask")
    sha = merged(live, 1471)
    parked(live, 1471)
    (prod / "releases" / "rhand").mkdir(parents=True)
    (prod / "releases" / "rhand" / "db_revision").write_text("rev9\n")
    (prod / "current").write_text("rhand\n")  # a release made by hand: the log does not know it
    before = calls(prod)
    assert view(live)["needs_yes"] is False  # a read never runs the script: the log says the commit is newer
    assert press(live).status_code == 202  # the guard asks `current` and parks the run
    parked(live, 1471)
    assert calls(prod) == before  # nothing was deployed
    body = view(live)
    assert body["needs_yes"] is True and body["live"]["known"] is False and body["live"]["reason"]
    refused = press(live)
    assert refused.status_code == 422 and refused.json()["reason"] == "confirm" and calls(prod) == before

    assert press(live, confirm="yes").status_code == 202
    assert finished(live, 1471).status == "succeeded"
    assert calls(prod) == [*before, f"deploy {sha}"]


# -- a restart never lifts the block of a rolled-back change -----------------------------------------------------------


def test_a_restart_does_not_release_a_rolled_back_change_whose_revert_did_not_open(live, prod, monkeypatch):
    ctx = ctx_of(live)
    _stub_git(ctx, monkeypatch)

    async def no_pr(record):
        raise _RevertFailed("push failed")

    monkeypatch.setattr(ctx.runtime.recovery, "_open_revert_pr", no_pr)
    set_mode(live, "ask")
    for n in (1481, 1482):
        seed(live, n, "low")
    good = merged(live, 1481)
    parked(live, 1481)
    assert press(live).status_code == 202 and finished(live, 1481).status == "succeeded"
    break_smoke_test(live)
    broken = merged(live, 1482)
    parked(live, 1482)
    assert press(live).status_code == 202 and finished(live, 1482).status == "failed"
    body = view(live)
    (root_of(live) / "smoke" / "api.yaml").unlink()
    decision = {"deploy": body["failed"]["id"], "action": "rollback", "fix_ticket": 1482, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    seq = finished(live, 1482).seq
    wait_for_sync(lambda: _revert_open(live, 1482, seq), 60)

    async def restart() -> None:
        ctx.runtime.recovery.reset_stale_markers()

    live.portal.call(restart)
    assert ctx.runtime.index.load("1482", seq).verify.revert_pending  # the restart did not clear it
    _nothing_ships(live, prod, [f"deploy {good}", f"deploy {broken}", *rolled_back_to(good)], 1483)


# -- the own commit survives a reopen and a retry ------------------------------------------------------------------


def test_a_reopened_or_retried_ticket_keeps_its_own_commit_when_a_revert_commit_shipped(live, prod):
    set_mode(live, "ask")
    own = merged(live, 1491)
    parked(live, 1491)
    rt = ctx_of(live).runtime
    old = latest(live, 1491)
    old.verify.sha, old.verify.own_sha = "f" * 40, own  # a revert commit shipped as the run's sha
    old.status = "failed"
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, old)
    rt.index.upsert(old)

    async def reopen() -> None:
        rt.deploy_group.reopen_rolled_back([1491], None)

    live.portal.call(reopen)
    again = latest(live, 1491)
    assert again.seq > old.seq and again.verify.sha == "f" * 40 and again.verify.own == own
    assert again.verify.wait_for == "rolled_back"


# -- the other failed tickets finish with the next deploy that passes --------------------------------------------------


def test_after_keep_it_live_a_later_deploy_that_passes_finishes_the_other_failed_tickets(live, prod):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1501)
    decision = {"deploy": failed["id"], "action": "keep", "fix_ticket": 1502, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1502), 60)
    (root_of(live) / "smoke" / "api.yaml").unlink()  # the next deploy's smoke test passes
    newest = merged(live, 1510)
    parked(live, 1510)
    before = len(calls(prod))
    assert press(live).status_code == 202 and finished(live, 1510).status == "succeeded"
    assert calls(prod)[before:] == [f"deploy {newest}"]
    for n in (1501, 1503):  # not the picked one: it has its fix run
        wait_for_sync(lambda n=n: latest(live, n).status == "succeeded", 60)
        assert latest(live, n).verify.live_note.startswith("Live since")
    assert latest(live, 1502).status == "failed" and latest(live, 1502).verify.live_note == ""  # it has its fix run
    assert len(calls(prod)) == before + 1  # settling deployed nothing


# -- a leader that failed in its sandbox does not fail the others --------------------------------------------------------


def test_a_failed_leader_sandbox_frees_the_members_instead_of_failing_them(live, prod):
    set_mode(live, "ask")
    first = merged(live, 1521)
    parked(live, 1521)
    merged(live, 1522)
    parked(live, 1522)
    rt = ctx_of(live).runtime
    leader, member = latest(live, 1522), latest(live, 1521)
    member.verify.wait_for, member.verify.deploy_id, member.verify.awaiting_approval = "group", f"1522-{leader.seq}", False
    from mifal.runtime.runindex import save_record
    from mifal.schemas import RunError

    leader.status, leader.error = "failed", RunError(reason="sandbox_failed", message="the sandbox failed", step=None)
    for r in (member, leader):
        save_record(rt.paths, r)
        rt.index.upsert(r)

    async def ended() -> None:
        rt.deploy_group.on_run_ended("1522", leader.seq)

    live.portal.call(ended)
    freed = latest(live, 1521)
    assert freed.status == "waiting" and freed.verify.awaiting_approval and freed.verify.wait_for == ""
    assert freed.error is None and calls(prod) == [] and first


# -- a failed or running recovery action keeps the failed deploy visible ---------------------------------------------


@pytest.mark.parametrize("recovery,visible", [("toggle_failed", True), ("rollback_failed", True), ("rolling_back", True),
                                               ("toggled_off", False)])
def test_only_a_resolved_recovery_decides_a_failed_deploy(live, prod, recovery, visible):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1541)
    rt = ctx_of(live).runtime
    ticket, _, seq = failed["id"].partition("-")
    leader = rt.index.load(ticket, int(seq))
    leader.verify.recovery = recovery
    from mifal.runtime.runindex import save_record

    save_record(rt.paths, leader)
    rt.index.upsert(leader)
    assert (view(live)["failed"] is not None) is visible


# -- Pause all deploys: a queued run holds no merge line -------------------------------------------------------------


def test_a_queued_run_under_pause_all_deploys_does_not_hold_the_merge_line(live, prod):
    set_mode(live, "auto")
    set_paused(live, True)
    try:
        merged(live, 1551)
        rt = ctx_of(live).runtime
        assert latest(live, 1551).status == "queued"

        async def holds() -> bool:
            return bool(rt._line_runs(-1))

        assert live.portal.call(holds) is False
    finally:
        set_paused(live, False)


# -- "Deploy anyway" after a sandbox hold does not go around the revert (rule 4) --------------------------------------


@pytest.mark.parametrize("action", ["deploy_anyway", "deploy_without_sandbox"])
def test_a_sandbox_decision_never_ships_a_rolled_back_change_while_its_revert_is_open(live, prod, action):
    from mifal.runtime.runindex import save_record
    from mifal.runtime.verify_recovery import RecoveryRefused
    from mifal.schemas import SandboxStage

    set_mode(live, "ask")
    merged(live, 1901)
    parked(live, 1901)
    merged(live, 1902)
    held = parked(live, 1902)
    rt = ctx_of(live).runtime
    rolled = latest(live, 1901)  # rolled back; its revert PR #9 is not merged
    rolled.verify.revert_pr, rolled.verify.recovery, rolled.verify.awaiting_approval = 9, "revert_failed", False
    rolled.status = "failed"
    held.verify.sandbox = SandboxStage(name="stage", hold="smoke_failed" if action == "deploy_anyway" else "cannot_start")
    held.verify.awaiting_approval = False
    for rec in (rolled, held):
        save_record(rt.paths, rec)
        rt.index.upsert(rec)

    async def decide() -> None:
        await rt.sandbox_decision(1902, action)

    with pytest.raises(RecoveryRefused, match="#9"):
        live.portal.call(decide)
    assert calls(prod) == []  # nothing was deployed
    assert latest(live, 1902).verify.sandbox.decision is None


# -- a kept deploy is finished only by a later deploy whose smoke test passed -----------------------------------------


def test_two_failed_and_kept_deploys_do_not_finish_each_other(live, prod):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1601)
    assert live.post(f"{R}/deploy/merged/decision",
                     json={"deploy": failed["id"], "action": "keep", "fix_ticket": 1602, "confirm": True}).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1602), 60)
    seed(live, 1610, "low")
    merged(live, 1610)  # the smoke test is still broken: the second deploy fails too
    parked(live, 1610)
    before = len(calls(prod))
    assert press(live).status_code == 202 and finished(live, 1610).status == "failed"
    assert len(calls(prod)) == before + 1  # deploy.sh worked, the smoke test did not
    second = view(live)["failed"]
    assert second is not None and second["id"] != failed["id"]
    assert live.post(f"{R}/deploy/merged/decision",
                     json={"deploy": second["id"], "action": "keep", "fix_ticket": 1610, "confirm": True}).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1610), 60)
    ctx = ctx_of(live)

    async def settle() -> None:
        ctx.runtime.deploy_group.settle()

    live.portal.call(settle)
    for n in (1601, 1603):  # nothing passed since: they are not "Live since"
        assert latest(live, n).status == "failed" and latest(live, n).verify.live_note == ""


# -- #1497: a commit mifal tried to deploy is never live without its smoke test --------------------------------------


def _script_mode(prod, mode: str) -> None:
    (prod / "mode").write_text(mode)


def _retry(live, number: int, seq: int):
    """"Retry verify" of a failed run; waits until the new run ends (it is pressed when it waits for a person)."""
    retry = live.post(f"{R}/runs/{number}/{seq}/retry-verify", json={"confirm": True})
    assert retry.status_code == 200, retry.text
    again = retry.json()["seq"]
    rt = ctx_of(live).runtime

    def ended() -> bool:
        view(live)  # a read settles
        run = rt.index.load(str(number), again)
        if run.status == "waiting" and run.verify is not None and run.verify.awaiting_approval and run.verify.wait_for == "":
            press(live)
        return run.status in ("succeeded", "failed")

    wait_for_sync(ended, 60)
    return rt.index.load(str(number), again)


def _steps(run) -> list[str]:
    return [s.node_id for s in run.steps]


def _switched_then_failed(live, prod, number: int):
    """deploy.sh switches the code and exits 1: the deploy step fails. Returns (the commit, the failed run)."""
    set_mode(live, "ask")
    sha = merged(live, number)
    parked(live, number)
    _script_mode(prod, "switchfail")
    assert press(live).status_code == 202
    first = finished(live, number)
    assert first.status == "failed" and first.verify.tried_sha == sha
    assert any(s.node_id == "deploy" and s.status == "failed" for s in first.steps)
    _script_mode(prod, "ok")
    return sha, first


def test_a_deploy_that_switched_the_code_and_failed_runs_its_smoke_test_on_the_retry(live, prod):
    sha, first = _switched_then_failed(live, prod, 1601)
    break_smoke_test(live)
    again = _retry(live, 1601, first.seq)
    assert calls(prod) == [f"deploy {sha}"]  # nothing was deployed a second time
    assert "smoke" in _steps(again) and again.status == "failed"  # the smoke test ran, and it is not live
    assert again.verify.live_note == ""


def test_the_same_retry_with_a_working_smoke_test_goes_live_after_it(live, prod):
    sha, first = _switched_then_failed(live, prod, 1611)
    again = _retry(live, 1611, first.seq)
    assert again.status == "succeeded" and "smoke" in _steps(again) and calls(prod) == [f"deploy {sha}"]


def test_an_interrupted_deploy_step_also_owes_its_smoke_test(live, prod):
    from mifal.runtime.runindex import save_record

    sha, first = _switched_then_failed(live, prod, 1621)
    ctx = ctx_of(live)
    record = ctx.runtime.index.load("1621", first.seq)
    for step in record.steps:
        if step.node_id == "deploy":
            step.status = "interrupted"  # the connection was lost: the step has no result at all
    save_record(ctx.runtime.paths, record)
    ctx.runtime.index.upsert(record)
    break_smoke_test(live)
    again = _retry(live, 1621, first.seq)
    assert "smoke" in _steps(again) and again.status == "failed" and calls(prod) == [f"deploy {sha}"]


def test_a_member_of_a_group_that_failed_after_the_switch_runs_its_smoke_test_on_the_retry(live, prod):
    set_mode(live, "ask")
    numbers = [1631, 1632]
    for n in numbers:
        seed(live, n, "low")
        merged(live, n)
    for n in numbers:
        parked(live, n)
    _script_mode(prod, "switchfail")
    assert press(live).status_code == 202
    assert [finished(live, n).status for n in numbers] == ["failed"] * 2
    leader_id = view(live)["failed"]["id"]
    member = next(n for n in numbers if not leader_id.startswith(f"{n}-"))
    first = latest(live, member)
    assert first.verify.deploy_id == leader_id and first.verify.deploy_id != f"{member}-{first.seq}"
    assert not any(s.node_id == "deploy" for s in first.steps)  # a member has no deploy step of its own
    _script_mode(prod, "ok")
    break_smoke_test(live)
    again = _retry(live, member, first.seq)
    assert "smoke" in _steps(again) and again.status == "failed"
    assert len([c for c in calls(prod) if c.startswith("deploy")]) == 1


def test_a_kept_deploy_still_owes_its_smoke_test_on_a_retry(live, prod):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1641)
    decision = {"deploy": failed["id"], "action": "keep", "fix_ticket": 1642, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: _fix_runs(live, 1642), 60)
    kept = latest(live, 1643)
    assert kept.verify.decision == "keep"
    before = len(calls(prod))
    again = _retry(live, 1643, kept.seq)  # the smoke test is still broken
    assert "smoke" in _steps(again) and again.status == "failed" and again.verify.live_note == ""
    assert len(calls(prod)) == before


def test_a_commit_that_was_live_before_mifal_tried_to_deploy_it_ends_live_without_a_smoke_test(live, prod):
    from prod_helpers import seed_live

    set_mode(live, "ask")
    sha = merged(live, 1651)
    seed_live(ctx_of(live).project, prod, sha, release="rbefore")  # somebody deployed it outside mifal
    parked(live, 1651)
    press(live)
    done = finished(live, 1651)
    assert done.status == "succeeded" and done.verify.live_note.startswith("Live since")
    assert done.verify.tried_sha is None and "smoke" not in _steps(done) and calls(prod) == []


def test_the_text_names_the_open_revert_not_the_newest_merged_one(live, prod):
    from mifal.runtime.runindex import save_record

    ctx = ctx_of(live)
    root = ctx.project.root
    set_mode(live, "ask")
    seed(live, 1661, "low")
    seed(live, 1662, "low")
    older = merged(live, 1661)  # its revert is not merged yet
    parked(live, 1661)
    newer = merged(live, 1662)  # its revert is merged, and its record is the newest
    parked(live, 1662)
    revert = commit(root, f"Revert change 1662\n\nThis reverts commit {newer}.")
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", revert], cwd=root, check=True)
    for number, pr in ((1661, 61), (1662, 62)):
        record = ctx.runtime.index.load(str(number), verify_run(live, number).seq)
        record.verify.revert_pr = pr
        save_record(ctx.runtime.paths, record)
        ctx.runtime.index.upsert(record)
    text = ctx.runtime.deploy_group.revert_open_text(revert)
    assert "#61" in text and "#62" not in text
    assert older != newer


def test_a_restart_between_keep_it_live_and_the_fix_run_still_starts_the_fix_run(live, prod, monkeypatch):
    set_mode(live, "ask")
    failed, numbers = _failed_deploy_of_three(live, 1671)
    ctx = ctx_of(live)
    real = ctx.runtime.recovery._start_fix

    async def lost(record, source=None) -> None:
        return None  # the server stopped before the fix run started

    monkeypatch.setattr(ctx.runtime.recovery, "_start_fix", lost)
    decision = {"deploy": failed["id"], "action": "keep", "fix_ticket": 1672, "confirm": True}
    assert live.post(f"{R}/deploy/merged/decision", json=decision).status_code == 202
    wait_for_sync(lambda: latest(live, 1672).verify.picked and latest(live, 1672).verify.fix_owed, 60)
    assert _fix_runs(live, 1672) == []
    monkeypatch.setattr(ctx.runtime.recovery, "_start_fix", real)  # the restart

    async def restart() -> int:
        return await ctx.runtime.recovery.resume_owed_fixes()

    assert live.portal.call(restart) == 1
    assert [n for n in numbers if _fix_runs(live, n)] == [1672]
    saved = latest(live, 1672)
    assert saved.verify.fix_owed is False and saved.verify.fix_seq is not None
    assert live.portal.call(restart) == 0  # a second restart starts nothing more
    assert len(_fix_runs(live, 1672)) == 1


@pytest.mark.parametrize("recovery,steps,tried_sha,note,expected", [
    (None, [], "abc", "", True),  # the script was started: whatever came out of it
    (None, [], None, "", False),  # never started
    (None, ["failed"], None, "", True),  # a run from before `tried_sha`
    (None, ["succeeded"], None, "", True),
    (None, ["succeeded"], None, "Live since 2026-12-01, with release r1", False),  # "Nothing deployed" is no try
    ("rolled_back", [], "abc", "", False),
    ("toggled_off", ["failed"], "abc", "", False),
    ("needs_you", [], "abc", "", True),
])
def test_what_counts_as_a_try_to_deploy(recovery, steps, tried_sha, note, expected):
    from types import SimpleNamespace

    from mifal.runtime.deploy_group import tried_to_deploy

    info = SimpleNamespace(sha="abc", tried_sha=tried_sha, recovery=recovery, live_note=note, deploy_id=None)
    old = SimpleNamespace(verify=info, ticket="1", seq=1, steps=[SimpleNamespace(node_id="deploy", status=s) for s in steps])
    assert tried_to_deploy(None, old) is expected  # type: ignore[arg-type]
