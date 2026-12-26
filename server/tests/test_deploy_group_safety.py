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
from test_deploy_group import (  # noqa: F401  (fixtures and helpers)
    break_smoke_test, latest, merged, press, root_of, view,
)
from test_deploy_manager import commit
from test_prod_verify_run import finished, live, parked, prod, seed, set_mode, svc  # noqa: F401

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
