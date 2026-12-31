"""Prod verify (docs/prod.md): the `verify` run after a merge, the Ask / Auto modes, the kill switch and the merge train.

Fake deploy script (`prod_helpers`), fake service (`smoke_fake_service`) and the fake GitHub: nothing real is touched."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import yaml
from api_helpers import R, ctx_of, write_run
from prod_helpers import calls, setup_prod
from smoke_fake_service import TOKEN, FakeService
from test_api_integration import live  # noqa: F401  (fixture)
from engine_stubs import wait_for_sync
from test_merge_manager import ME, board_card, fake, merge, merge_all, merge_on, state_of, wait_for_stages  # noqa: F401
from test_merge_manager import seed as seed_row

from mifal import prod_verify
from mifal.prod import ProdService
from mifal.runtime.recovery import recover_interrupted
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, now_iso, save_record
from mifal.schemas import PrRef, ProdResult, Risk, StepRecord


pytestmark = pytest.mark.engine("scheduler")  # the scheduler starts the verify run a merge queues


@pytest.fixture
def svc():
    s = FakeService().start()
    yield s
    s.stop()


@pytest.fixture
def prod(live, svc, tmp_path, monkeypatch):
    """A repo with `.mifal/prod/` (fake deploy.sh, prod.yaml pointing at the fake service) and a Prod verify board.
    The repo's HEAD is live (so a later commit is newer). The fake GitHub's merge commits are not in git at all: for
    those, and only those, the comparison with the live commit says "newer" (a real commit is compared for real)."""
    from mifal import live_version

    real_compare = live_version.compare

    def compare(git, live_sha, target):
        rel = real_compare(git, live_sha, target)
        if rel == "unknown" and live_sha:
            try:
                git._out(["cat-file", "-e", f"{target}^{{commit}}"])
            except Exception:  # noqa: BLE001 - the commit is not in git: a made-up merge commit
                return "newer"
        return rel

    monkeypatch.setattr(live_version, "compare", compare)
    project = ctx_of(live).project
    state = setup_prod(project, tmp_path / "prod-state", live=True)
    (project.mifal_dir / "prod" / "prod.yaml").write_text(
        yaml.safe_dump({"url": svc.url, "smoke_token": TOKEN, "timeout_s": 10, "deploy_timeout_s": 60}), encoding="utf-8")
    return state


def seed(live, number: int, risk: str) -> int:
    """A task with an open PR whose finished run has a run.json (the verify run's seq follows it)."""
    pr = seed_row(live, number, risk)
    ctx = ctx_of(live)
    # The level lives in run.json: the runs table is rebuilt from it by any index refresh, so a row-only level is lost.
    record = write_run(ctx.project, ctx.engine, str(number), 1, status="succeeded", workflow_id="default",
                       workflow_version=1, pr=PrRef(number=pr, url=f"https://github.com/acme/widgets/pull/{pr}"))
    record.risk = Risk(level=risk, note="")  # type: ignore[arg-type]
    save_record(RuntimePaths(ctx.project), record)
    RunIndex(ctx.project, ctx.engine).upsert(record)
    return pr


def set_mode(live, mode: str) -> dict:
    r = live.put(f"{R}/workflows/default/prod-verify", json={"mode": mode})
    assert r.status_code == 200, r.text
    return r.json()


def set_paused(live, paused: bool) -> None:
    settings = live.get("/api/settings").json()
    r = live.put("/api/settings", json={**settings, "pause_deploys": paused})
    assert r.status_code == 200 and r.json()["pause_deploys"] is paused, r.text


def deploy_all(live):
    """Press Deploy all merged on what the page shows (a typed "yes" when mifal cannot tell what is live: the fake
    GitHub's merge commits are not real commits)."""
    view = live.get(f"{R}/deploy/merged").json()
    return live.post(f"{R}/deploy/merged", json={"expect": view["expect"] or "x", "confirm": "yes" if view["needs_yes"] else ""})


def verify_runs(live, number: int):
    return [r for r in ctx_of(live).runtime.index.list(ticket=str(number)) if r.kind == "verify"]


def verify_run(live, number: int):
    runs = wait_for_sync(lambda: verify_runs(live, number))
    return ctx_of(live).runtime.index.load(str(number), runs[0].seq)


def parked(live, number: int):
    """The verify run once the engine has parked it for approval (it exists a moment before it is `waiting`)."""
    def is_parked():
        run = verify_run(live, number)
        return run.status == "waiting" and run.verify.awaiting_approval

    wait_for_sync(is_parked)
    return verify_run(live, number)


def finished(live, number: int, timeout: float = 40.0):
    def done():
        runs = verify_runs(live, number)
        return runs and runs[0].status in ("succeeded", "failed", "cancelled")

    wait_for_sync(done, timeout)
    return verify_run(live, number)


def events(live) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []
    ctx_of(live).runtime.on_verify_event = lambda event, record: seen.append((event, record.ticket))
    return seen


def mm_stage(live, number: int) -> dict:
    from mifal import merge_manager as mm

    return mm.stage_records(ctx_of(live).engine)[number]


def test_a_merge_starts_a_verify_run_that_ends_the_task_done(live, prod):
    seen = events(live)
    set_mode(live, "auto")
    pr = seed(live, 501, "low")
    assert merge(live, 501) == {501: "merged"}

    run = finished(live, 501)
    assert run.status == "succeeded" and run.kind == "verify" and run.workflow_id == "default"
    assert [(s.node_id, s.status) for s in run.steps] == [("deploy", "succeeded"), ("smoke", "succeeded"), ("outcome", "succeeded")]
    merge_sha = fake(live).get_pr(pr).merge_commit_sha
    assert merge_sha and run.verify.sha == merge_sha
    assert calls(prod) == [f"deploy {merge_sha}"]  # the merged commit, not the PR head
    assert run.verify.release == f"r{merge_sha[:7]}" and run.verify.url == "https://prod.example"
    assert (ctx_of(live).runtime.paths.step_dir("501", run.seq, run.steps[1].id) / "smoke.json").is_file()
    # the run is saved as succeeded before the "passed" notification goes out: wait for the event
    wait_for_sync(lambda: "passed" in [e for e, _ in seen])
    assert [e for e, _ in seen] == ["deploy_started", "deploy_finished", "passed"]

    board = live.get(f"{R}/workflows/default/board").json()
    assert [c["kind"] for c in board["columns"] if c["kind"] in ("done", "deploying", "verifying", "verified")] == [
        "done", "deploying", "verifying", "verified"]
    assert board["prod_verify"] is True and board["prod_verify_mode"] == "auto"
    # the board is built from the saved runs and the stage record: wait for the card to catch up, then check it
    wait_for_sync(lambda: board_card(live, 501)["column"] == "verified")
    card = board_card(live, 501)
    assert card["column"] == "verified" and card["verify"]["release"] == f"r{merge_sha[:7]}"
    assert card["verify"]["url"] == "https://prod.example" and card["run"]["kind"] == "issue"
    # the merge stage record stays succeeded (not reset to running by the Verify step)
    def stage_done():
        s = mm_stage(live, 501)
        return s["status"] == "succeeded" and s["finished_at"] and {st["name"]: st["status"] for st in s["steps"]}.get("Verify") == "succeeded"

    wait_for_sync(stage_done)
    stage = mm_stage(live, 501)
    assert stage["status"] == "succeeded" and stage["finished_at"]
    assert {st["name"]: st["status"] for st in stage["steps"]}["Verify"] == "succeeded"
    # the verify run is not the task's state: the run page's latest run is still the issue run
    assert ctx_of(live).runtime.index.latest_for_issue(501).kind == "issue"
    assert state_of(live, pr) == "merged"


def test_a_smoke_failure_ends_the_task_failed(live, prod, svc):
    root = ctx_of(live).project.root
    (root / "smoke").mkdir()
    (root / "smoke" / "api.yaml").write_text(yaml.safe_dump([{"name": "broken", "path": "/api/broken", "status": 200}]))
    seen = events(live)
    set_mode(live, "auto")
    seed(live, 502, "low")
    merge(live, 502)

    run = finished(live, 502)
    assert run.status == "failed" and run.error.reason == "verify_failed" and "smoke" in run.error.message.lower()
    assert [(s.node_id, s.status) for s in run.steps] == [("deploy", "succeeded"), ("smoke", "failed")]
    # deployed, then failed: nothing is rolled back, reverted or fixed by itself, a person decides on the Deploy page
    # (docs/prod.md); the failed deploy is theirs to decide about, so it carries the deploy id
    assert len(calls(prod)) == 1 and run.verify.recovery is None and run.verify.fix_seq is None
    assert run.verify.deploy_id == f"502-{run.seq}" and run.verify.deploy_tickets == [502]
    wait_for_sync(lambda: [e for e, _ in seen][-1:] == ["failed"])
    assert [e for e, _ in seen][-1:] == ["failed"]
    assert live.get(f"{R}/deploy/merged").json()["failed"]["id"] == f"502-{run.seq}"


def test_a_failed_deploy_fails_the_run_before_the_smoke_tests(live, prod, svc):
    (prod / "mode").write_text("faildeploy")
    set_mode(live, "auto")
    seed(live, 503, "low")
    merge(live, 503)
    run = finished(live, 503)
    assert run.status == "failed" and [s.node_id for s in run.steps] == ["deploy"]
    assert svc.paths == []  # no smoke request went out


def test_a_report_count_of_a_good_deploy_reaches_the_step_summary(live, prod, monkeypatch):
    """#1472: under `report` the deploy works and the wall's count of blocked tries is shown on the run, not only in deploy.json."""
    real = ProdService.deploy
    hint = "The wall would block 3 tries of programs started by the deploy."

    async def deploy(self, *a, **kw):
        release, result = await real(self, *a, **kw)
        return release, result.model_copy(update={"logs_hint": hint})

    monkeypatch.setattr(ProdService, "deploy", deploy)
    set_mode(live, "auto")
    seed(live, 504, "low")
    merge(live, 504)
    run = finished(live, 504)
    assert run.status == "succeeded"
    assert hint in run.steps[0].summary and run.steps[0].summary.startswith("Deployed ")


def test_ask_mode_parks_the_run_until_the_deploy_is_approved(live, prod):
    seen = events(live)
    set_mode(live, "ask")
    seed(live, 504, "low")
    merge(live, 504)

    run = parked(live, 504)
    assert run.steps == []
    wait_for_sync(lambda: board_card(live, 504)["column"] == "deploying")
    card = board_card(live, 504)
    assert card["verify"]["awaiting_approval"] is True
    wait_for_sync(lambda: [e for e, _ in seen] == ["approval"])
    assert calls(prod) == [] and [e for e, _ in seen] == ["approval"]

    assert live.post(f"{R}/runs/504/{run.seq}/approve-deploy").status_code == 410  # the old per-ticket route
    assert deploy_all(live).status_code == 202
    assert deploy_all(live).status_code == 409  # only once
    run = finished(live, 504)
    assert run.status == "succeeded" and run.verify.approved_at and len(calls(prod)) == 1
    wait_for_sync(lambda: "passed" in [e for e, _ in seen])
    assert [e for e, _ in seen] == ["approval", "deploy_started", "deploy_finished", "passed"]


def test_the_next_pr_merges_while_the_first_waits_and_joins_the_group(live, prod):
    set_mode(live, "ask")
    seed(live, 511, "low")
    seed(live, 512, "low")

    out = merge(live)
    assert out[511] == "merged"  # one merge at a time, even before a verify run exists
    wait_for_stages(live)
    parked(live, 511)
    assert verify_runs(live, 512) == []
    assert ctx_of(live).runtime.line_holder("main") is None  # a ticket that waits for a person does not hold the line

    assert merge(live, 512) == {512: "merged"}
    parked(live, 512)
    view = live.get(f"{R}/deploy/merged").json()
    assert sorted(t["number"] for t in view["tickets"]) == [511, 512] and view["state"] == "waiting"

    assert deploy_all(live).status_code == 202
    assert finished(live, 511).status == "succeeded" and finished(live, 512).status == "succeeded"
    assert len(calls(prod)) == 1  # one deploy for both tickets


def test_the_train_ignores_a_repo_without_verify(live, prod):
    set_mode(live, "off")
    seed(live, 513, "low")
    seed(live, 514, "low")
    out = merge_all(live)
    assert out == {513: "merged", 514: "merged"}  # one at a time, but nothing holds the turn after the merge
    assert prod_verify.open_verify_runs(ctx_of(live).runtime.index) == []


def test_the_kill_switch_holds_the_verify_run_before_the_deploy(live, prod):
    set_mode(live, "auto")
    set_paused(live, True)
    seed(live, 505, "low")
    merge(live, 505)

    run = verify_run(live, 505)
    time.sleep(2.5)
    run = verify_run(live, 505)
    assert run.status == "queued" and calls(prod) == []
    assert live.get(f"{R}/workflows/default/board").json()["deploys_paused"] is True
    assert live.get(f"{R}/workflows/default/prod-verify").json()["paused"] is True

    set_paused(live, False)
    assert finished(live, 505).status == "succeeded" and len(calls(prod)) == 1


def test_no_prod_no_verify_run(live):
    set_mode(live, "auto")
    seed(live, 506, "low")
    assert merge(live, 506) == {506: "merged"}
    assert verify_runs(live, 506) == []
    card = board_card(live, 506)
    assert card["column"] == "done" and card["verify"] is None
    assert live.get(f"{R}/workflows/default/prod-verify").json()["available"] is False


def test_mode_off_starts_nothing(live, prod):
    assert live.get(f"{R}/workflows/default/prod-verify").json() == {"mode": "off", "available": True, "paused": False}
    seed(live, 507, "low")
    assert merge(live, 507) == {507: "merged"}
    time.sleep(1.2)
    assert verify_runs(live, 507) == [] and calls(prod) == []
    assert "deploying" not in [c["id"] for c in live.get(f"{R}/workflows/default/board").json()["columns"]]


def test_a_workflow_without_the_node_is_not_verified(live, prod):
    """Existing workflows get an empty After merge section: nothing changes until the node is added."""
    rt = ctx_of(live).runtime
    _, version = rt.load_active("default")
    graph = version.graph.model_copy(update={"nodes": [n for n in version.graph.nodes if n.type != "prod_verify"]})
    assert prod_verify.verify_node(graph) is None
    set_mode(live, "auto")
    assert not prod_verify.verify_enabled(ctx_of(live).project, ctx_of(live).engine, graph, "default")


def test_a_restart_in_the_middle_resumes_without_deploying_twice(live, prod):
    """The server stopped after the script finished but before the step was saved: the run goes on at the smoke tests."""
    set_mode(live, "auto")
    set_paused(live, True)  # hold the run so the test sets up its state first
    seed(live, 508, "low")
    merge(live, 508)
    run = verify_run(live, 508)
    rt = ctx_of(live).runtime
    sha = run.verify.sha

    svc = ProdService(ctx_of(live).project)
    svc._record("deploy", ProdResult(status="ok", release="rdone", url="https://prod.example"), sha=sha, ticket="508", run=run.seq)
    run.status, run.started_at = "running", now_iso()
    run.steps = [StepRecord(id="01-deploy", index=1, node_id="deploy", node_type="prod_verify", node_name="Deploy",
                            status="running", started_at=now_iso())]
    (rt.paths.step_dir("508", run.seq, "01-deploy")).mkdir(parents=True, exist_ok=True)
    save_record(rt.paths, run)
    rt.index.upsert(run)
    assert [r.seq for r in recover_interrupted(rt.paths, rt.index)] == [run.seq]
    set_paused(live, False)

    done = finished(live, 508)
    assert done.status == "succeeded" and calls(prod) == []  # the script never ran again
    assert [(s.node_id, s.status) for s in done.steps] == [
        ("deploy", "interrupted"), ("deploy", "succeeded"), ("smoke", "succeeded"), ("outcome", "succeeded")]
    assert done.verify.release == "rdone"


# ---- Telegram -------------------------------------------------------------------------------------------------------


def test_the_approval_message_has_an_approve_button_that_deploys(live, prod, monkeypatch):
    from mifal.chat.base import IncomingMessage
    from mifal.chat.core import verify_reply

    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "111")
    hub = live.app.state.hub
    set_mode(live, "ask")
    seed(live, 520, "low")
    merge(live, 520)
    run = verify_run(live, 520)

    reply = verify_reply(hub, "test", "approval", run)
    assert reply.text.splitlines()[0] == "🛑 Approve deploy?" and "#520" in reply.text
    assert f"/r/test/runs/520/{run.seq}" in reply.text and run.verify.sha[:7] in reply.text
    (button,) = [b for row in reply.buttons for b in row]
    assert button.label == "🚀 Open the deploy list" and button.data == "dl:test"

    def tap(data: str, user: str = "111"):
        return live.portal.call(hub.chat.controller.handle, IncomingMessage("telegram", "c1", user, "", callback=data))

    assert "Not authorized" in tap(button.data, user="999")  # only allowed people can approve
    old = tap(f"d:test:520:{run.seq}")  # an old per-ticket button never deploys
    assert "not approved per ticket" in old.text and calls(prod) == [] and verify_run(live, 520).status == "waiting"
    listing = tap(button.data)  # the list, with the one button that carries what it showed
    (deploy,) = [b for row in listing.buttons for b in row if b.data.startswith("dm:test:")]
    assert "#520" in listing.text and calls(prod) == []
    assert "list changed" in tap("dm:test:stale").text and calls(prod) == []  # an old list is shown again, not deployed
    assert "Deploy started" in tap(deploy.data).text
    assert finished(live, 520).status == "succeeded" and len(calls(prod)) == 1
    assert "Nothing waits" in tap(button.data).text  # a second tap is harmless


def test_the_other_messages_have_links_and_no_button(live, prod):
    hub = live.app.state.hub
    set_mode(live, "auto")
    seed(live, 521, "low")
    merge(live, 521)
    run = finished(live, 521)
    from mifal.chat.core import verify_reply

    for event, title in (("deploy_started", "Deploy started"), ("deploy_finished", "Deploy finished"), ("passed", "Verify passed"), ("failed", "Verify failed")):
        reply = verify_reply(hub, "test", event, run)
        assert title in reply.text.splitlines()[0]
        # a failed verify offers the manual actions; every other message has no button
        assert (len(reply.buttons) == 2) == (event == "failed") and (reply.buttons == ()) == (event != "failed")
        assert f"/r/test/runs/521/{run.seq}" in reply.text and "Prod: https://prod.example" in reply.text


def test_the_hub_sends_verify_events_to_every_allowed_chat(live, prod, monkeypatch):
    import asyncio

    from mifal.chat.base import ChatService

    sent: list[tuple[str, object]] = []

    class Recorder(ChatService):
        name = "telegram"

        async def start(self, handler) -> None: ...
        async def stop(self) -> None: ...
        async def send(self, chat_id: str, text: str) -> None: ...

        async def send_buttons(self, chat_id: str, reply) -> None:
            sent.append((chat_id, reply))

        async def send_notification(self, chat_id: str, reply) -> str | None:
            if reply.text.startswith("🛑"):  # the one approval message of the repo; attention pushes (#241) are not our business
                sent.append((chat_id, reply))
            return None

    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "111,222")
    hub = live.app.state.hub

    async def arm() -> None:
        hub.chat._loop = asyncio.get_running_loop()
        hub.chat._running["telegram"] = Recorder()

    live.portal.call(arm)
    try:
        set_mode(live, "ask")
        seed(live, 522, "low")
        merge(live, 522)
        wait_for_sync(lambda: len(sent) == 2)
        assert sorted(c for c, _ in sent) == ["111", "222"]
        assert all(r.text.startswith("🛑 Deploy all merged?") and r.buttons for _, r in sent)
        verify_run(live, 522)
        assert deploy_all(live).status_code == 202
        finished(live, 522)
        wait_for_sync(lambda: len(sent) == 2 + 2 * 3)  # deploy started, deploy finished, passed: to both chats
        assert [r.text.splitlines()[0] for _, r in sent[2::2]] == ["🚀 Deploy started", "📦 Deploy finished", "✅ Verify passed"]
    finally:
        hub.chat._running.clear()


def test_the_tasks_own_verify_run_does_not_replace_its_merge_outcome(live, prod):
    from mifal import merge_manager as mm

    set_mode(live, "ask")
    seed(live, 521, "low")
    assert merge(live, 521) == {521: "merged"}
    wait_for_stages(live)
    assert verify_run(live, 521).status == "waiting"
    assert ctx_of(live).runtime.line_holder("main") is None  # it waits for a person: the next PR may merge
