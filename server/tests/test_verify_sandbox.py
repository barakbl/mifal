"""Issue #639: the sandbox stage of a verify run (docs/sandbox.md, "The verify stage"): the merged commit is
smoke-tested in the board's sandbox before prod is deployed; a failed smoke or a sandbox that cannot start parks the run
and asks. The deploy script, the service and the GitHub are fakes; the sandbox is a real folder with a small script."""

from __future__ import annotations

from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from engine_stubs import wait_for_sync
from prod_helpers import calls
from sandbox_helpers import make_sandbox
from sandbox_helpers import script as sb_script
from test_merge_manager import board_card, merge, merge_on  # noqa: F401
from test_prod_verify_run import (  # noqa: F401  (fixtures and helpers)
    deploy_all, events, finished, live, parked, prod, seed, set_mode, svc, verify_run,
)

from mifal import sandbox as sb
from mifal.prod import ProdService
from mifal.smoke.models import CheckResult, PassResult, SmokeReport, Summary
from mifal.vcs.git import GitCli

BAD_UP = sb_script('up) emit failed "docker: command not found" "no docker on this host" ;;\ndown) emit ok down ;;\nlogs) emit ok "" ;;')
CRASH_UP = sb_script(
    'up) emit failed "the app exited" "Traceback (most recent call last): ValueError: boom" ;;\ndown) emit ok down ;;\nlogs) emit ok "" ;;')


pytestmark = pytest.mark.engine("scheduler")  # the scheduler starts the verify run a merge queues


def report(ok: bool) -> SmokeReport:
    results = [CheckResult(kind="api", name="health", status="pass")]
    if not ok:
        results.append(CheckResult(kind="api", name="orders", status="fail", error="GET /api/orders returned 500"))
    return SmokeReport(passes=[PassResult(name="single", results=results, summary=Summary.of(results))]).finish()


@pytest.fixture
def sandbox_env(live, prod, monkeypatch):
    """A `local` sandbox that serves the checkout, no real checkout and a scripted smoke: `box.ok` picks the result."""
    box = type("Box", (), {})()
    box.ok, box.calls = True, []
    make_sandbox(ctx_of(live).project, "local")

    def fake_smoke(project, git, sha, out_dir, url, ticket=None, toggle=None, suites=None):
        box.calls.append({"sha": sha, "url": url, "ticket": ticket, "toggle": toggle})
        out_dir.mkdir(parents=True, exist_ok=True)
        rep = report(box.ok)
        (out_dir / "smoke.json").write_text(rep.model_dump_json(), encoding="utf-8")
        return rep

    monkeypatch.setattr("mifal.runtime.verify.smoke_in_snapshot", fake_smoke)
    monkeypatch.setattr(GitCli, "ensure_detached_worktree", lambda self, path, ref: Path(path).mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(GitCli, "remove_worktree", lambda self, path, delete_branch=None: None)
    return box


def held(live, number: int):
    def is_held():
        run = verify_run(live, number)
        return run.status == "waiting" and run.verify.sandbox is not None and run.verify.sandbox.hold

    wait_for_sync(is_held)
    return verify_run(live, number)


def decide(live, number: int, seq: int, action: str, confirm: str = ""):
    return live.post(f"{R}/runs/{number}/{seq}/sandbox-decision", json={"action": action, "confirm": confirm})


def start(live, number: int, mode: str = "auto"):
    set_mode(live, mode)
    seed(live, number, "low")
    merge(live, number)


def test_a_passed_sandbox_comes_before_the_deploy(live, prod, sandbox_env):
    seen = events(live)
    start(live, 601)
    run = finished(live, 601)
    assert run.status == "succeeded"
    assert [(s.node_id, s.status) for s in run.steps] == [
        ("sandbox", "succeeded"), ("sandbox_smoke", "succeeded"), ("sandbox_down", "succeeded"),
        ("deploy", "succeeded"), ("smoke", "succeeded"), ("outcome", "succeeded")]
    assert len(sandbox_env.calls) == 1 and sandbox_env.calls[0]["sha"] == run.verify.sha
    assert sandbox_env.calls[0]["url"].startswith("http://127.0.0.1:")  # the sandbox, not prod
    assert run.verify.sandbox.passed_sha == run.verify.sha and run.verify.sandbox.result == "passed"
    assert calls(prod) == [f"deploy {run.verify.sha}"]
    entry = next(e for e in ProdService(ctx_of(live).project).history() if e.action == "deploy")
    assert (entry.sandbox, entry.sandbox_result) == ("local", "passed")
    assert sb.holder_of(ctx_of(live).project, "local") is None  # released
    wait_for_sync(lambda: "passed" in [e for e, _ in seen])
    assert "sandbox_hold" not in [e for e, _ in seen]


def test_a_smoke_the_wall_refused_holds_as_cannot_start_not_as_a_failed_smoke(live, prod, sandbox_env, monkeypatch):
    """#1472: the wall could not start, so no spec ran: Retry (not Fix), and nothing is deployed."""
    from mifal.smoke.models import NOT_RUN_PREFIX, SmokeReport

    refused = SmokeReport(repo="r", errors=[f"{NOT_RUN_PREFIX}error: the wall did not start next: fix it"]).finish()

    def fake(project, git, sha, out_dir, url, ticket=None, toggle=None, suites=None):
        out_dir.mkdir(parents=True, exist_ok=True)
        return refused

    monkeypatch.setattr("mifal.runtime.verify.smoke_in_snapshot", fake)
    start(live, 603)
    sbx = held(live, 603).verify.sandbox
    assert sbx.hold == "cannot_start" and sbx.result == "cannot_start" and "did not run" in sbx.reason
    assert calls(prod) == []


def test_a_failed_smoke_parks_the_run_and_deploys_nothing(live, prod, sandbox_env):
    seen = events(live)
    sandbox_env.ok = False
    start(live, 602)
    run = held(live, 602)
    sbx = run.verify.sandbox
    assert sbx.hold == "smoke_failed" and sbx.result == "failed" and any("orders" in c for c in sbx.checks)
    assert calls(prod) == []  # prod is untouched
    assert [s.node_id for s in run.steps] == ["sandbox", "sandbox_smoke", "sandbox_down"]
    assert sb.holder_of(ctx_of(live).project, "local") is None  # down and released before it waits
    wait_for_sync(lambda: board_card(live, 602)["column"] == "sandbox")
    card = board_card(live, 602)["verify"]
    assert card["sandbox"]["hold"] == "smoke_failed" and card["sandbox"]["name"] == "local"
    assert [e for e, _ in seen] == ["sandbox_hold"]  # notified once
    columns = [c["kind"] for c in live.get(f"{R}/workflows/default/board").json()["columns"]]
    assert columns.index("done") < columns.index("sandbox") < columns.index("deploying")


def test_deploy_anyway_needs_a_typed_yes_and_is_recorded(live, prod, sandbox_env):
    sandbox_env.ok = False
    start(live, 603)
    run = held(live, 603)
    assert decide(live, 603, run.seq, "deploy_anyway").status_code == 422
    assert decide(live, 603, run.seq, "deploy_anyway", "no").status_code == 422
    assert decide(live, 603, run.seq, "retry").status_code == 409  # not offered for a failed smoke
    assert decide(live, 603, run.seq, "deploy_anyway", "yes").status_code == 200
    run = finished(live, 603)
    assert run.status == "succeeded" and len(calls(prod)) == 1
    entry = next(e for e in ProdService(ctx_of(live).project).history() if e.action == "deploy")
    assert (entry.sandbox, entry.sandbox_result) == ("local", "deployed_anyway")
    assert decide(live, 603, run.seq, "stop").status_code == 409  # nothing waits any more


def test_fix_run_after_a_failed_sandbox_smoke(live, prod, sandbox_env):
    sandbox_env.ok = False
    start(live, 604)
    run = held(live, 604)
    assert decide(live, 604, run.seq, "fix").status_code == 200
    run = finished(live, 604)
    assert run.status == "failed" and run.error.reason == "sandbox_failed"
    assert calls(prod) == [] and run.verify.recovery is None  # no rollback, no revert: prod was never touched
    wait_for_sync(lambda: verify_run(live, 604).verify.fix_seq is not None)
    run = verify_run(live, 604)
    bundle = (ctx_of(live).runtime.paths.run_dir("604", run.seq) / "verify-failure.json").read_text()
    assert "orders" in bundle and "sandbox" in bundle


def test_stop_fails_the_run_with_sandbox_failed(live, prod, sandbox_env):
    sandbox_env.ok = False
    start(live, 605)
    run = held(live, 605)
    assert decide(live, 605, run.seq, "stop").status_code == 200
    run = finished(live, 605)
    assert run.status == "failed" and run.error.reason == "sandbox_failed"
    assert calls(prod) == [] and run.verify.fix_seq is None


def test_a_sandbox_that_cannot_start_asks_and_retry_goes_on_after_the_repair(live, prod, sandbox_env):
    project = ctx_of(live).project
    make_sandbox(project, "local", script=BAD_UP)
    start(live, 606)
    run = held(live, 606)
    sbx = run.verify.sandbox
    assert sbx.hold == "cannot_start" and "docker" in sbx.reason and "no docker on this host" in sbx.log_tail
    assert calls(prod) == [] and sandbox_env.calls == []
    assert decide(live, 606, run.seq, "deploy_anyway", "yes").status_code == 409  # that is for a failed smoke
    assert decide(live, 606, run.seq, "fix").status_code == 409  # not a code problem
    make_sandbox(project, "local")  # repaired
    assert decide(live, 606, run.seq, "retry").status_code == 200
    run = finished(live, 606)
    assert run.status == "succeeded" and len(sandbox_env.calls) == 1 and len(calls(prod)) == 1
    assert [s.status for s in run.steps if s.node_id == "sandbox"] == ["failed", "succeeded"]


def test_deploy_without_the_sandbox_is_typed_and_recorded(live, prod, sandbox_env):
    make_sandbox(ctx_of(live).project, "local", script=BAD_UP)
    start(live, 607)
    run = held(live, 607)
    assert decide(live, 607, run.seq, "deploy_without_sandbox").status_code == 422
    assert decide(live, 607, run.seq, "deploy_without_sandbox", "yes").status_code == 200
    run = finished(live, 607)
    assert run.status == "succeeded" and sandbox_env.calls == [] and len(calls(prod)) == 1
    entry = next(e for e in ProdService(ctx_of(live).project).history() if e.action == "deploy")
    assert (entry.sandbox, entry.sandbox_result) == ("local", "without_sandbox")


def test_stop_when_the_sandbox_cannot_start(live, prod, sandbox_env):
    make_sandbox(ctx_of(live).project, "local", script=BAD_UP)
    start(live, 608)
    run = held(live, 608)
    assert decide(live, 608, run.seq, "stop").status_code == 200
    run = finished(live, 608)
    assert run.status == "failed" and run.error.reason == "sandbox_failed" and calls(prod) == []


def test_a_crash_with_a_traceback_offers_a_fix_run(live, prod, sandbox_env):
    make_sandbox(ctx_of(live).project, "local", script=CRASH_UP)
    start(live, 609)
    run = held(live, 609)
    assert run.verify.sandbox.hold == "crash" and "Traceback" in run.verify.sandbox.log_tail
    assert decide(live, 609, run.seq, "fix").status_code == 200
    run = finished(live, 609)
    assert run.status == "failed" and run.error.reason == "sandbox_failed" and calls(prod) == []
    wait_for_sync(lambda: verify_run(live, 609).verify.fix_seq is not None)


def test_ask_before_deploy_asks_after_the_sandbox_passed(live, prod, sandbox_env):
    seen = events(live)
    start(live, 610, mode="ask")
    run = parked(live, 610)
    assert [s.node_id for s in run.steps] == ["sandbox", "sandbox_smoke", "sandbox_down"]  # the approval shows its result
    assert run.verify.sandbox.passed_sha == run.verify.sha and calls(prod) == []
    wait_for_sync(lambda: board_card(live, 610)["column"] == "deploying")
    wait_for_sync(lambda: [e for e, _ in seen] == ["approval"])
    assert deploy_all(live).status_code == 202
    run = finished(live, 610)
    assert run.status == "succeeded" and len(calls(prod)) == 1
    assert len(sandbox_env.calls) == 1  # the resumed run did not smoke the sandbox again


def test_ask_before_deploy_still_asks_when_the_sandbox_is_gone_by_the_time_the_run_starts(live, prod, sandbox_env, monkeypatch):
    monkeypatch.setattr("mifal.runtime.verify.VerifyExecutor._pick_sandbox", lambda self: "")  # queued with a sandbox, run without
    start(live, 612, mode="ask")
    run = parked(live, 612)
    assert run.verify.awaiting_approval is True and calls(prod) == [] and sandbox_env.calls == []
    assert deploy_all(live).status_code == 202
    assert finished(live, 612).status == "succeeded" and len(calls(prod)) == 1


def test_ask_mode_with_a_failed_sandbox_asks_about_the_sandbox_first(live, prod, sandbox_env):
    sandbox_env.ok = False
    start(live, 611, mode="ask")
    run = held(live, 611)
    assert run.verify.awaiting_approval is False and calls(prod) == []


def test_the_sandbox_smoke_never_touches_prods_toggles(live, monkeypatch):
    from mifal import sandbox_smoke as ss

    project = ctx_of(live).project
    (project.mifal_dir / "prod").mkdir(parents=True, exist_ok=True)
    (project.mifal_dir / "prod" / "prod.yaml").write_text("url: https://prod.example\ntoggles_base: https://t.example\n")
    seen = {}

    def fake_run(root, out_dir, **kw):
        seen["yaml"] = (root / ".mifal" / "prod" / "prod.yaml").read_text()
        seen.update(kw)
        return report(True)

    monkeypatch.setattr(ss, "snapshot", lambda git, sha, root: None)
    monkeypatch.setattr(ss, "run_smoke", fake_run)
    ss.smoke_in_snapshot(project, GitCli(project.root), "abc", Path("."), "http://127.0.0.1:9", "12", "my_toggle", ["api"])
    assert "toggles_base" not in seen["yaml"] and "http://127.0.0.1:9" in seen["yaml"]
    assert seen["toggle"] == "my_toggle" and seen["ticket"] == "12" and seen["suites"] == ["api"]


def test_without_a_sandbox_the_flow_is_the_old_one(live, prod):
    start(live, 612)
    run = finished(live, 612)
    assert [s.node_id for s in run.steps] == ["deploy", "smoke", "outcome"] and run.verify.sandbox is None
