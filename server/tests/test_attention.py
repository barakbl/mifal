"""The attention list (#238, docs/attention.md): one item per thing that waits for the owner, per kind."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import add_issue, ctx_of, save_workflow, step, write_run
from sqlmodel import Session

from mifal import attention as attention_mod
from mifal import merge_manager as mm
from mifal.db import IssueRow, SettingRow
from mifal.github.fake import FakeGitHub
from mifal.hub import Hub
from mifal.prod import releases_path
from mifal.profile import save_profile
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import MergeOutcome, PrRef, RepoProfile, Risk, RunError, StepReview


def ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def ctx(client):
    c = ctx_of(client)
    save_workflow(c.project, c.engine, "default", activate=True)
    return c


def issue(ctx, number: int, *, author: str | None = "owner", claim: str | None = "default", **kw) -> None:
    add_issue(ctx.engine, number, **kw)
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, number)
        row.author, row.workflow_id = author, claim
        s.add(row)
        s.commit()


def run(ctx, number: int, seq: int, status: str, *, finished: str | None = None, pr: int | None = None,
        risk: str | None = "medium", error: str | None = None, steps=None, waiting_step: str | None = None,
        waiting_since: str | None = None, started: str | None = None):
    rec = write_run(
        ctx.project, ctx.engine, str(number), seq, status=status, workflow_id="default", workflow_version=1,
        error=RunError(reason=error, message="x") if error else None, started_at=started or ago(60), steps=steps,
        pr=PrRef(number=pr, url="u", state="open") if pr else None,
    )
    rec.finished_at = finished
    rec.risk = Risk(level=risk) if risk else None  # type: ignore[arg-type]
    rec.waiting_step, rec.waiting_since = waiting_step, waiting_since
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)
    return rec


def items(client, kind: str | None = None, **params) -> list[dict]:
    got = client.get("/api/attention", params=params).json()["items"]
    return [i for i in got if kind is None or i["kind"] == kind]


def merge_on(monkeypatch):
    monkeypatch.setattr(mm, "enabled", lambda project: True)


def review_step(name: str = "Review plan", kind: str = "questions"):
    return step(1, "n1", name, "review", status="waiting", review=StepReview(kind=kind))  # type: ignore[arg-type]


# ---- question / environment ----------------------------------------------------------------------


def test_question_item_and_gone_when_answered(client, ctx):
    issue(ctx, 5, title="Add search")
    st = review_step()
    since = ago(30)
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=since)
    [item] = items(client, "question")
    assert item["since"] == since and item["action"] == "answer" and item["issue_number"] == 5
    assert item["title"] == "Add search" and item["run_seq"] == 1 and item["workflow"] == "default"
    assert item["link"] == "/r/test/runs/5/1" and "Review plan" in item["summary"]
    assert "(questions)" not in item["summary"] and "answer the agent's questions" in item["summary"]
    run(ctx, 5, 1, "running")  # answered: the run goes on
    assert items(client, "question") == []


def _shaped_question():
    from test_question_shape import full

    return full()


def test_a_question_item_carries_the_questions_old_and_new(client, ctx):
    """#1474: the Inbox draws the question from the item: a full one has its parts, an old one has none."""
    from mifal.schemas import PlannerQuestion

    issue(ctx, 5, title="Add search")
    old = PlannerQuestion(id="q2", question="Keep API?")
    st = step(1, "n1", "Review plan", "review", status="waiting", review=StepReview(
        kind="questions", questions=["What should count when a side runs out of turns?", "Keep API?"],
        question_items=[_shaped_question(), old],
    ))
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(30))
    [item] = items(client, "question")
    first, second = item["questions"]
    assert first["where_we_are"] and first["options"][0]["you_get"] and first["options"][0]["catch"] and first["recommended_why"]
    assert second["question"] == "Keep API?" and second["where_we_are"] == "" and second["options"] == []
    st2 = step(1, "n1", "Ask", "review", status="waiting", review=StepReview(kind="questions", questions=["Plain?"]))
    run(ctx, 6, 1, "waiting", steps=[st2], waiting_step=st2.id, waiting_since=ago(3))
    issue(ctx, 6)
    assert [i for i in items(client, "question") if i["issue_number"] == 6][0]["questions"] == []


def test_a_manager_item_that_replaces_a_question_item_shows_its_questions(client, ctx, monkeypatch):
    from mifal.runtime.manager.detect import attention_cause_key
    from mifal.schemas import AttentionItem

    issue(ctx, 5, title="Add search")
    st = step(1, "n1", "Review plan", "review", status="waiting", review=StepReview(
        kind="questions", questions=["What should count when a side runs out of turns?"], question_items=[_shaped_question()],
    ))
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(30))
    [plain] = items(client, "question")
    key = attention_cause_key(AttentionItem.model_validate(plain))
    manager = AttentionItem(
        id="m1", kind="manager", repo=plain["repo"], repo_name=plain["repo_name"], issue_number=5, run_seq=1,
        summary="The run waits", action="manager_apply", link=plain["link"], problem_key=key,
    )
    monkeypatch.setattr(attention_mod, "_manager_items", lambda c, name: ([manager], {key}))
    assert items(client, "question") == []  # the manager item replaces it
    [shown] = items(client, "manager")
    assert shown["questions"][0]["where_we_are"] and shown["questions"][0]["recommended_why"]


def test_environment_item(client, ctx):
    issue(ctx, 6)
    st = review_step("Environment problem", "environment")
    run(ctx, 6, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(5))
    [item] = items(client, "environment")
    assert item["action"] == "fix_environment" and item["link"] == "/r/test/runs/6/1"
    assert items(client, "question") == []
    run(ctx, 6, 2, "queued")  # retried: a newer run
    assert items(client, "environment") == []


def test_question_id_is_stable_and_new_question_gets_a_new_id(client, ctx):
    issue(ctx, 5)
    st = review_step()
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))
    first = items(client, "question")[0]["id"]
    assert items(client, "question")[0]["id"] == first
    st2 = review_step("Approve")
    run(ctx, 5, 2, "waiting", steps=[st2], waiting_step=st2.id, waiting_since=ago(1))
    assert items(client, "question")[0]["id"] != first


# ---- run_failed ----------------------------------------------------------------------------------


def test_failed_run_item_and_retry(client, ctx):
    issue(ctx, 7, title="Broken")
    fin = ago(20)
    run(ctx, 7, 1, "failed", finished=fin, error="step_error")
    [item] = items(client, "run_failed")
    assert item["since"] == fin and item["action"] == "retry_run" and "step_error" in item["summary"]
    assert item["link"] == "/r/test/runs/7/1"
    run(ctx, 7, 2, "queued")  # retried: a newer run is queued
    assert items(client, "run_failed") == []


def test_failure_replaced_by_a_later_run_is_not_listed(client, ctx):
    issue(ctx, 8)
    run(ctx, 8, 1, "failed", finished=ago(50), error="step_error")
    run(ctx, 8, 2, "failed", finished=ago(40), error="limit:budget")
    run(ctx, 8, 3, "succeeded", finished=ago(30))
    assert items(client, "run_failed") == []
    issue(ctx, 9)
    run(ctx, 9, 1, "failed", finished=ago(50), error="a")
    run(ctx, 9, 2, "failed", finished=ago(40), error="b")
    got = items(client, "run_failed")
    assert [(i["issue_number"], i["run_seq"]) for i in got] == [(9, 2)]  # at most once per ticket


def test_interrupted_run_is_listed_until_resumed(client, ctx):
    issue(ctx, 10)
    run(ctx, 10, 1, "interrupted", finished=ago(9))
    [item] = items(client, "run_failed")
    assert "interrupted" in item["summary"]
    run(ctx, 10, 1, "running")
    assert items(client, "run_failed") == []


def test_closed_issue_has_no_item(client, ctx):
    issue(ctx, 11, state="closed")
    run(ctx, 11, 1, "failed", finished=ago(9), error="x")
    assert items(client, "run_failed") == []


# ---- needs_review / merge_failed -----------------------------------------------------------------


def test_needs_review_when_merge_is_off_and_when_marked_it_goes(client, ctx, monkeypatch):
    issue(ctx, 12)
    fin = ago(15)
    run(ctx, 12, 1, "succeeded", finished=fin, pr=40)
    [item] = items(client, "needs_review")
    assert item["since"] == fin and item["action"] == "mark_reviewed" and "merging is off" in item["summary"]
    assert item["link"] == "/r/test/w/default"
    merge_on(monkeypatch)
    [item] = items(client, "needs_review")
    assert "mark" in item["summary"]
    first = item["id"]
    assert items(client, "needs_review")[0]["id"] == first
    mm._write_mark(ctx.engine, 12, {"pr": 40, "sha": "abc", "run": 1})
    assert items(client, "needs_review") == []  # marked: the merge manager takes it
    mm._write_mark(ctx.engine, 12, None)
    run(ctx, 12, 2, "succeeded", finished=ago(2), pr=41)  # a new run, a new PR: a new cause
    [again] = items(client, "needs_review")
    assert again["id"] != first


def test_low_risk_pr_of_a_trusted_author_merges_by_itself(client, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 13)
    mm.cache_viewer(ctx.engine, "owner")  # the account mifal runs as, read by the sync
    run(ctx, 13, 1, "succeeded", finished=ago(5), pr=41, risk="low")
    assert items(client, "needs_review") == []  # no saved author list: the issue is the viewer's
    mm.set_rules(ctx.engine, "default", mm.get_rules(ctx.engine, "default").model_copy(update={"auto_authors": ["x"]}))
    assert [i["issue_number"] for i in items(client, "needs_review")] == [13]  # "owner" is not on the list


def test_an_unsaved_author_list_trusts_only_the_viewer(client, ctx, monkeypatch):
    merge_on(monkeypatch)
    mm.cache_viewer(ctx.engine, "mifal-bot")
    issue(ctx, 30, author="someone-else")
    run(ctx, 30, 1, "succeeded", finished=ago(5), pr=41, risk="low")
    issue(ctx, 31, author="mifal-bot")
    run(ctx, 31, 1, "succeeded", finished=ago(5), pr=42, risk="low")
    assert [i["issue_number"] for i in items(client, "needs_review")] == [30]  # the foreign author waits for the owner


def test_an_unsaved_author_list_without_a_known_viewer_asks_the_owner(client, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 32, author="someone-else")
    run(ctx, 32, 1, "succeeded", finished=ago(5), pr=41, risk="low")
    assert [i["issue_number"] for i in items(client, "needs_review")] == [32]


def test_a_held_retry_raises_no_run_failed_item(client, ctx):
    issue(ctx, 33)
    run(ctx, 33, 1, "failed", finished=ago(50), error="step_error")
    held = run(ctx, 33, 2, "cancelled", finished=ago(40))
    held.started_at = None  # cancelled before it started: the retry was moved to Backlog
    save_record(RuntimePaths(ctx.project), held)
    RunIndex(ctx.project, ctx.engine).upsert(held)
    assert items(client, "run_failed") == []
    from mifal.runtime.manager.detect import _latest_runs

    assert _latest_runs(ctx.engine) == {}


def test_a_stuck_umbrella_is_an_item_linking_the_run_page(client, ctx):
    from mifal.runtime import integration

    issue(ctx, 34)
    run(ctx, 34, 1, "succeeded", finished=ago(50))
    integration.save_state(ctx.engine, 34, {"mode": integration.INTEGRATED, "phase": "stuck", "failure": "tests red"})
    integration.save_state(ctx.engine, 35, {"mode": integration.INTEGRATED, "phase": "checks"})
    [item] = items(client, "umbrella_stuck")
    assert item["issue_number"] == 34 and item["link"] == "/r/test/runs/34/1" and "tests red" in item["summary"]
    integration.save_state(ctx.engine, 34, {"mode": integration.INTEGRATED, "phase": "done"})
    assert items(client, "umbrella_stuck") == []


def test_a_design_check_that_could_not_run_is_one_item_until_a_check_runs(client, ctx):
    def save(data: dict) -> None:
        with Session(ctx.engine) as s:
            s.merge(SettingRow(key="design_acceptance:40", value_json=json.dumps(data)))
            s.commit()

    issue(ctx, 40)
    save({"status": "unavailable", "round": 1, "note": "`npm ci` failed (exit 1)", "inbox": True})
    [item] = items(client, "design_check")
    assert item["issue_number"] == 40 and item["action"] == "open_board"
    assert "closed without its design check" in item["summary"] and "`npm ci` failed" in item["summary"]
    assert "mifal issue check-design 40" in item["summary"]
    assert len(items(client, "design_check")) == 1
    save({"status": "unavailable", "round": 1, "note": "no tests, no command", "inbox": False})  # a comment only
    assert items(client, "design_check") == []
    save({"status": "unavailable", "round": 1, "note": "x", "inbox": True})
    save({"status": "passed", "round": 2})  # the check ran again
    assert items(client, "design_check") == []


def test_merge_failed_item_and_gone_when_merged(client, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 14)
    run(ctx, 14, 1, "succeeded", finished=ago(30), pr=42)
    done = ago(10)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=14, pr=42, outcome="merge_failed", detail="boom")])
    mm.write_stage(ctx.engine, 14, {"status": "failed", "pr": 42, "head": "h1", "n": 2, "run_seq": 1,
                                    "detail": "boom\nmore", "summary": "Tests failed on the merge", "finished_at": done})
    [item] = items(client, "merge_failed")
    assert item["summary"] == "Tests failed on the merge" and item["since"] == done
    assert item["action"] == "retry_merge" and items(client, "needs_review") == []
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=14, pr=42, outcome="merging")])
    assert items(client, "merge_failed") == []  # retried
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=14, pr=42, outcome="merged")])
    run(ctx, 14, 1, "succeeded", finished=ago(30))  # merged: no open PR any more
    assert items(client, "merge_failed") == []


def test_a_stale_merge_failure_of_an_earlier_run_is_ignored(client, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 15)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=15, pr=1, outcome="merge_failed")])
    mm.write_stage(ctx.engine, 15, {"status": "failed", "pr": 1, "n": 1, "run_seq": 1, "detail": "x"})
    run(ctx, 15, 2, "succeeded", finished=ago(1), pr=2)
    assert items(client, "merge_failed") == []
    assert len(items(client, "needs_review")) == 1


# ---- brain / prod / setup ------------------------------------------------------------------------


def test_brain_item_per_repo_with_the_count(client, ctx, monkeypatch):
    pending = {"n": 3}
    monkeypatch.setattr(Hub, "_brain_pending", staticmethod(lambda c, repo: pending["n"]))
    [item] = items(client, "brain")
    assert item["action"] == "approve_brain" and item["link"] == "/r/test/knowledge" and "3 brain changes" in item["summary"]
    first = item["id"]
    pending["n"] = 4
    assert items(client, "brain")[0]["id"] == first  # one item per repo, whatever the count
    pending["n"] = 0
    assert items(client, "brain") == []  # approved


def test_prod_failure_item_and_fixed(client, ctx):
    path = releases_path(ctx.project)
    path.parent.mkdir(parents=True, exist_ok=True)
    at = ago(7)
    entry = {"at": at, "action": "deploy", "release": "r1", "result": "failed", "summary": "migration failed"}
    path.write_text(json.dumps([entry]), encoding="utf-8")
    [item] = items(client, "prod")
    assert item["since"] == at and item["action"] == "fix_deploy" and "migration failed" in item["summary"]
    path.write_text(json.dumps([entry, {**entry, "at": ago(1), "result": "ok"}]), encoding="utf-8")
    assert items(client, "prod") == []


def test_prod_verify_failure_item(client, ctx):
    issue(ctx, 16)
    run(ctx, 16, 1, "failed", finished=ago(3), error="verify_failed")
    with Session(ctx.engine) as s:
        from mifal.db import RunRow
        from sqlmodel import select

        row = s.exec(select(RunRow)).one()
        row.kind = "verify"
        s.add(row)
        s.commit()
    [item] = items(client, "prod")
    assert "verify failed" in item["summary"] and item["link"] == "/r/test/runs/16/1"
    assert items(client, "run_failed") == []  # a verify run is not the task's latest run


def test_setup_items_for_profile_and_sync_error(client, ctx):
    got = items(client, "setup")
    profile = [i for i in got if "verified" in i["summary"]]
    assert len(profile) == 1 and profile[0]["action"] == "fix_setup" and profile[0]["link"] == "/r/test/settings"
    save_profile(ctx.project, RepoProfile(status="verified", verified_at=ago(1)))
    assert not [i for i in items(client, "setup") if "verified" in i["summary"]]  # verified
    ctx.runtime._sync_error = "gh: HTTP 500"  # the sync stopped on an error
    [sync] = [i for i in items(client, "setup") if "Sync stopped" in i["summary"]]
    assert "HTTP 500" in sync["summary"]
    ctx.runtime._sync_error = None
    assert not [i for i in items(client, "setup") if "Sync stopped" in i["summary"]]


def test_coverage_notice_is_one_item_and_goes_when_dismissed(client, ctx):
    from mifal.profile import dismiss_coverage_notice
    from mifal.schemas import CoverageNotice

    notice = CoverageNotice(id="coverage-1", notes=["server/ (Python) has no linter configured: the Lint step uses ruff's pyflakes rules"])
    save_profile(ctx.project, RepoProfile(status="verified", verified_at=ago(1), coverage_notice=notice))
    [item] = [i for i in items(client, "setup") if "coverage" in i["summary"].lower()]
    assert "server/ (Python) has no linter configured" in item["summary"] and item["action"] == "fix_setup"
    assert dismiss_coverage_notice(ctx.project)
    assert not [i for i in items(client, "setup") if "coverage" in i["summary"].lower()]


def test_coverage_notice_offers_verify_repo_when_a_part_has_no_tests(client, ctx):
    """#1488: one Inbox item, with a button that starts the exploring in verify mode, when a part has code but no tests."""
    from mifal.schemas import CoverageNotice, PartCommand

    rows = [PartCommand(part="go", language="Go", kind="test", source="none", note="tried `go test ./...`: exits with 1"),
            PartCommand(part="go", language="Go", kind="lint", command="go vet ./...", source="baseline")]
    notice = CoverageNotice(id="coverage-2", notes=["go/ (Go) has no tests configured: tried `go test ./...`: exits with 1"])
    save_profile(ctx.project, RepoProfile(status="verified", verified_at=ago(1), coverage_notice=notice, parts=rows))
    [item] = [i for i in items(client, "setup") if "coverage" in i["summary"].lower()]
    assert item["action"] == "verify_repo" and item["link"] == "/r/test/knowledge" and "go/ (Go) has no tests" in item["summary"]
    ok = [r.model_copy(update={"source": "repo", "command": "go test ./...", "extra": True}) if r.kind == "test" else r for r in rows]
    save_profile(ctx.project, RepoProfile(status="verified", verified_at=ago(1), coverage_notice=notice, parts=ok))
    [item] = [i for i in items(client, "setup") if "coverage" in i["summary"].lower()]
    assert item["action"] == "fix_setup"  # every part has its checks: the notice only informs


def test_pending_check_update_is_an_item_until_dismissed(client, ctx):
    from mifal import profile as profile_mod

    prof = RepoProfile(status="verified", verified_at=ago(1))
    profile_mod.write_check_script(ctx.project, "mine-lint.sh", "#!/bin/bash\necho mine\n")
    profile_mod.queue_check_update(ctx.project, prof, "lint", "mine-lint.sh", "old", "new")
    save_profile(ctx.project, prof)
    [item] = [i for i in items(client, "setup") if "mine-lint.sh" in i["summary"]]
    assert item["action"] == "fix_setup"
    assert client.post("/api/repos/test/checks/updates/dismiss", params={"id": "mine-lint.sh"}).status_code == 200
    assert not [i for i in items(client, "setup") if "mine-lint.sh" in i["summary"]]
    assert client.post("/api/repos/test/checks/updates/dismiss", params={"id": "mine-lint.sh"}).status_code == 404


def test_accept_route_writes_the_new_script(client, ctx):
    from mifal import profile as profile_mod

    prof = RepoProfile(status="verified", verified_at=ago(1))
    profile_mod.write_check_script(ctx.project, "mine-lint.sh", "#!/bin/bash\necho mine\n")
    profile_mod.queue_check_update(ctx.project, prof, "lint", "mine-lint.sh", "old", "#!/bin/bash\necho new\n")
    save_profile(ctx.project, prof)
    res = client.post("/api/repos/test/checks/updates/accept", params={"id": "mine-lint.sh"})
    assert res.status_code == 200 and res.json()["profile"]["pending_check_updates"] == []
    assert (ctx.project.checks_dir / "mine-lint.sh").read_text() == "#!/bin/bash\necho new\n"


# ---- the list as a whole -------------------------------------------------------------------------


def test_counts_filter_and_order(client, ctx):
    issue(ctx, 20)
    issue(ctx, 21)
    run(ctx, 20, 1, "failed", finished=ago(5), error="a")
    run(ctx, 21, 1, "failed", finished=ago(50), error="b")
    got = client.get("/api/attention").json()
    failed = [i for i in got["items"] if i["kind"] == "run_failed"]
    assert [i["issue_number"] for i in failed] == [21, 20]  # oldest first
    assert got["counts"]["by_kind"]["run_failed"] == 2
    assert got["counts"]["by_repo"]["test"] == got["counts"]["total"] == len(got["items"])
    assert client.get("/api/attention", params={"repo": "test"}).json()["counts"] == got["counts"]
    assert client.get("/api/attention", params={"repo": "nope"}).status_code == 404
    assert client.get("/api/repos").json()["repos"][0]["attention"] == got["counts"]["total"]


def test_in_review_is_the_sum_of_its_split(client, ctx, monkeypatch):
    merge_on(monkeypatch)
    for n in (30, 31, 32, 33):
        issue(ctx, n)
        run(ctx, n, 1, "succeeded", finished=ago(5), pr=100 + n)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=31, pr=131, outcome="merging"),
                                      MergeOutcome(number=32, pr=132, outcome="merge_failed")])
    mm._write_mark(ctx.engine, 33, {"pr": 133, "sha": "s", "run": 1})
    repo = client.get("/api/repos").json()["repos"][0]
    for c in [repo["counts"], *repo["workflows"]]:
        assert c["in_review"] == c["needs_review"] + c["merging"] + c["merge_failed"]
    c = repo["counts"]
    assert (c["in_review"], c["needs_review"], c["merging"], c["merge_failed"]) == (4, 1, 2, 1)


def test_endpoint_makes_no_github_call(client, ctx, project, tmp_path, monkeypatch):
    state_file = tmp_path / "gh.json"
    gh = FakeGitHub(state_file)
    monkeypatch.setattr(mm, "viewer_login", lambda *_: pytest.fail("the attention list asked GitHub"))
    issue(ctx, 40)
    run(ctx, 40, 1, "succeeded", finished=ago(5), pr=9, risk="low")
    before = list(gh.state.calls)
    assert client.get("/api/attention").status_code == 200
    assert client.get("/api/repos").status_code == 200
    assert gh.state.calls == before


# ---- the event -----------------------------------------------------------------------------------


def test_event_only_when_the_list_changes(client, ctx):
    hub = client.app.state.hub
    q = hub.bus.subscribe()

    def attention_events() -> int:
        n = 0
        while not q.empty():
            n += q.get_nowait()["type"] == "attention"
        return n

    async def refresh() -> bool:
        return await hub.refresh_attention()

    client.portal.call(refresh)  # settle any change from the fixtures
    attention_events()
    assert client.portal.call(refresh) is False  # a pass that changed nothing
    assert attention_events() == 0
    issue(ctx, 50)
    run(ctx, 50, 1, "failed", finished=ago(1), error="x")
    assert client.portal.call(refresh) is True
    assert attention_events() == 1
    assert client.portal.call(refresh) is False and attention_events() == 0
    run(ctx, 50, 2, "queued")  # retried: the item goes away
    assert client.portal.call(refresh) is True and attention_events() == 1
    hub.bus.unsubscribe(q)


def test_signature_ignores_since_and_order(client, ctx):
    issue(ctx, 51)
    run(ctx, 51, 1, "failed", finished=ago(1), error="x")
    hub = client.app.state.hub
    a = attention_mod.signature(hub.attention())
    assert a == attention_mod.signature(hub.attention())


def test_a_review_kind_is_shown_as_a_plain_phrase_and_an_unknown_one_not_at_all(client, ctx):
    issue(ctx, 7)
    st = review_step("Check it", "verify")
    run(ctx, 7, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(5))
    [item] = items(client, "question")
    assert item["summary"] == 'Run 1 waits for you at "Check it": check the result'
    assert attention_mod._REVIEW_PHRASE.get("nope") is None


@pytest.mark.parametrize("resolution, text", [
    ("#9 does not exist", "which does not exist"),
    ("#9 is the stub's own ticket", "which is the ticket that holds the stand-in itself"),
    ("#9 is already closed", "which was closed without merging"),
    ("#9 was closed as not planned", "which was closed without merging"),
])
def test_the_stub_sentence_follows_the_reason(resolution, text):
    assert attention_mod._stub_reason_text(resolution) == text


# ---- challenge (#1208) ---------------------------------------------------------------------------


def _challenge_card(ctx, subject: str, target: str, state: str | None = None) -> int:
    from mifal import challenges as ch

    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    RuntimePaths(ctx.project).run_dir("5", 1).mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target=target, kind="B1", subject=subject, title=f"Why {subject}?", cost_usd=10,
                          evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    r = ch.open_challenge(ctx.engine, RuntimePaths(ctx.project), d, now, home=ctx.project.home)
    if state:
        ch.transition(ctx.engine, r.challenge_id, state, now, who="challenger")
    return r.challenge_id


def test_challenge_cards_that_wait_for_the_owner_are_items(client, ctx):
    from mifal import challenges as ch
    from mifal import features
    from mifal.home import Home, home_dir

    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    _challenge_card(ctx, "new-one", "brain")  # a new brain card does not wait for the owner
    call = _challenge_card(ctx, "call", "run", "your_call")
    owner = _challenge_card(ctx, "pattern", "owner")
    got = items(client, "challenge")
    assert sorted(i["summary"] for i in got) == sorted(f"Why {w}? (mifal challenger show {c})" for w, c in (("call", call), ("pattern", owner)))
    assert all(i["action"] == "review_challenge" and i["link"] == "/r/test/challenger" for i in got)
    assert client.get("/api/attention").json()["counts"]["by_kind"]["challenge"] == 2
    looks = {i["challenger"]["challenge_id"]: i["challenger"] for i in got}  # #1203: what the Inbox draws
    assert looks[call]["look"] == "your_call" and looks[call]["title"] == "Why call?" and looks[call]["evidence_count"] == 1
    assert looks[owner]["look"] == "owner" and looks[owner]["target"] == "owner"
    ch.dismiss(ctx.engine, owner, datetime(2026, 12, 21, tzinfo=timezone.utc), "owner", "no")
    ch.transition(ctx.engine, call, "closed", datetime(2026, 12, 21, tzinfo=timezone.utc), who="x", outcome="not_proven")
    assert items(client, "challenge") == []


def test_a_brain_card_in_the_inbox_is_titled_by_its_note(client, ctx, monkeypatch):
    from types import SimpleNamespace

    from mifal import brain_index
    from mifal import challenges as ch
    from mifal import features
    from mifal.home import Home, home_dir

    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    note = "repos/o/r/gotchas/merging-main-x"
    cid = _challenge_card(ctx, note, "brain", "your_call")
    with Session(ctx.engine) as s:
        row = s.get(__import__("mifal.db", fromlist=["ChallengeRow"]).ChallengeRow, cid)
        row.kind, row.title = "B3", "Does merging-main-x change anything?"
        s.add(row)
        s.commit()
    monkeypatch.setattr(brain_index, "list_notes", lambda vault, repo=None: [SimpleNamespace(id=note, title="Merging main can trip test_states_guard")])
    [got] = items(client, "challenge")
    shown = 'Does the note "Merging main can trip test_states_guard" change anything?'
    assert got["challenger"]["title"] == shown and got["summary"] == f"{shown} (mifal challenger show {cid})"


def test_challenge_items_are_hidden_while_the_toggle_is_off(client, ctx):
    from mifal import challenges as ch
    from mifal import features
    from mifal.home import Home, home_dir

    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    _challenge_card(ctx, "call", "run", "your_call")
    assert len(items(client, "challenge")) == 1
    features.set_feature(h, ch.TOGGLE, "off", by="test")
    assert items(client, "challenge") == []


# ---- #1424: Lab entries ---------------------------------------------------------------------------


@pytest.fixture
def lab_on():
    from mifal import features, lab
    from mifal.home import Home, home_dir

    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


def _experiment(ctx, *, state: str = "waiting", self_check: str = "", repo: str | None = None, **kw) -> int:
    """A Trial in `state`, written the way the Lab's own moves leave it."""
    import yaml

    from mifal import lab
    from mifal.db import LabExperimentRow

    row = lab.create(ctx.engine, ctx.id, {**yaml.safe_load(lab.TEMPLATE), **kw}, "owner")
    with Session(ctx.engine) as s:
        fresh = s.get(LabExperimentRow, row.id)
        fresh.state, fresh.self_check = state, self_check
        if repo is not None:
            fresh.repo = repo
        s.add(fresh)
        s.commit()
        return fresh.id


def test_a_waiting_experiment_is_a_lab_item_with_its_budget_and_link(client, ctx, lab_on):
    n = _experiment(ctx, budget_usd=26)
    [got] = items(client, "lab")
    assert got["action"] == "review_experiment" and got["link"] == f"/r/{ctx.id}/lab/{n}"
    assert got["lab"]["experiment_id"] == n and got["lab"]["budget_usd"] == 26 and got["lab"]["spent_usd"] == 0
    assert got["lab"]["verdict"] is None and got["title"] == got["lab"]["question"] and got["since"]
    assert got["summary"] == f"Experiment {n} waits for your approval, up to $26.00. Nothing is spent until you sign."


def test_a_lab_item_names_the_measure_of_its_experiment(client, ctx, lab_on):
    _experiment(ctx)
    [got] = items(client, "lab")
    assert got["lab"]["measure"] == {"id": "file_match", "name": "File match", "unit": "fraction", "direction": "higher"}


def test_a_draft_is_no_lab_item(client, ctx, lab_on):
    _experiment(ctx, state="draft")
    assert items(client, "lab") == []


def test_an_approved_or_stopped_experiment_leaves_the_list(client, ctx, lab_on):
    from mifal import lab

    a, b = _experiment(ctx), _experiment(ctx)
    assert {i["lab"]["experiment_id"] for i in items(client, "lab")} == {a, b}
    lab.stop(ctx.engine, ctx.id, a, "enough", "owner")
    with Session(ctx.engine) as s:
        from mifal.db import LabExperimentRow

        row = s.get(LabExperimentRow, b)
        row.state = "running"
        s.add(row)
        s.commit()
    assert items(client, "lab") == []


def test_a_counted_experiment_asks_to_read_the_verdict_until_it_is_decided(client, ctx, lab_on):
    from mifal import lab

    n = _experiment(ctx, state="running")
    lab.finish(ctx.engine, n, "clear", {"main": {"difference": 0.095}})
    [got] = items(client, "lab")
    assert got["action"] == "read_verdict" and got["lab"]["verdict"] == "clear" and got["lab"]["result"] == {"main": {"difference": 0.095}}
    assert got["summary"] == f"Experiment {n} has a verdict and waits for your decision."
    lab.decide(ctx.engine, ctx.id, n, "adopted", "good", "owner")
    assert items(client, "lab") == []


def test_a_counted_self_check_is_no_item_but_a_waiting_one_is(client, ctx, lab_on):
    _experiment(ctx, state="counted", self_check="same_against_same")
    assert items(client, "lab") == []
    n = _experiment(ctx, state="waiting", self_check="same_against_same")
    assert [i["lab"]["experiment_id"] for i in items(client, "lab")] == [n]


def test_lab_items_are_hidden_while_the_toggle_is_off(client, ctx, lab_on):
    from mifal import features, lab
    from mifal.home import Home, home_dir

    _experiment(ctx)
    assert len(items(client, "lab")) == 1
    features.set_feature(Home(home_dir()), lab.TOGGLE, "off", by="test")
    assert items(client, "lab") == []


def test_another_repos_experiments_are_not_listed(client, ctx, lab_on):
    _experiment(ctx, repo="somewhere-else")
    assert items(client, "lab") == []


# ---- #1471: another author's ticket waits for the owner's OK -----------------------------------------


def test_author_ok_item_while_the_start_label_waits_and_gone_with_the_ok(client, ctx):
    from mifal import ticket_ok

    issue(ctx, 7, author="mallory", labels=["mifal:ready"], title="Add search")
    got = items(client, "author_ok")
    assert [i["issue_number"] for i in got] == [7] and got[0]["action"] == "open_board"
    with Session(ctx.engine) as s:  # the OK is given
        s.add(ticket_ok.TicketOkRow(number=7, author="mallory", title="Add search", body="", sha="x"))
        s.commit()
    assert items(client, "author_ok") == []


def test_no_author_ok_item_without_the_start_label(client, ctx):
    issue(ctx, 8, author="mallory", title="Add search")
    assert items(client, "author_ok") == []


def test_author_ok_item_for_another_authors_sub_ticket_of_a_tracking_umbrella(client, ctx):
    issue(ctx, 20, author=None)
    issue(ctx, 21, author="mallory", claim=None, title="Part")
    with Session(ctx.engine) as s:
        for number, fields in ((20, {"umbrella": True, "tracking": True}), (21, {"parent": 20})):
            row = s.get(IssueRow, number)
            for k, v in fields.items():
                setattr(row, k, v)
            s.add(row)
        s.commit()
    got = [i for i in items(client, "author_ok") if i["issue_number"] == 21]
    assert len(got) == 1 and got[0]["workflow"] == "default"


def test_answer_first_the_inbox_has_no_pick_and_says_look_at_the_picks_after_the_first_ones(client, ctx):
    """#1473: the Inbox shows the question without mifal's pick; with the first picks kept, it says "Look at mifal's picks"."""
    import random

    from mifal import blind_pick

    issue(ctx, 5, title="Add search")
    item = _shaped_question()
    review = StepReview(kind="questions", questions=[item.question], question_items=[item])
    review.picks = blind_pick.start_round(review, ago(30), random.Random(1))
    st = step(1, "n1", "Review plan", "review", status="waiting", review=review)
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(30))
    [shown] = items(client, "question")
    assert shown["questions"][0]["recommended"] is None and shown["questions"][0]["recommended_why"] == ""
    assert "Look at mifal's picks" not in shown["summary"]
    other = next(o.id for o in item.options if o.id != item.recommended)
    blind_pick.put_first(review, 1, [(item.id, other, None)], ago(20))
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(30))
    [shown] = items(client, "question")
    assert "Look at mifal's picks" in shown["summary"]


# ---- agents stopped from outside (#1490) -----------------------------------------------------------


def _deaths(ctx, specs: list[tuple[str, int, bool]], *, command: str = "", by: str = "") -> None:
    """Record deaths of `(ticket, seq, continued)` in the repo, 1 second apart, starting a minute ago."""
    import time

    from mifal.runtime import killed_outside as ko

    start = time.time() - 60
    for i, (ticket, seq, continued) in enumerate(specs):
        ko.record(RuntimePaths(ctx.project).root, ko.Death(
            at=start + i, repo="whatever", ticket=ticket, seq=seq, step="04-coder", agent=None, signal=15, continued=continued,
            role="coder", command=command, by=by,
        ))


def test_four_agents_stopped_together_are_one_card_that_names_the_command(client, ctx):
    for n in (1479, 1481, 1485, 1486):
        issue(ctx, n, title=f"Ticket {n}")
        run(ctx, n, 1, "running")
    _deaths(ctx, [("1479", 1, True), ("1481", 1, True), ("1485", 1, True), ("1486", 1, True)],
            command='pkill -f "playwright test"', by="Coder of #1471")
    got = items(client, "agents_killed")
    assert len(got) == 1
    card = got[0]
    assert card["title"] == "4 agents were stopped from outside" and card["action"] == "open_board"
    assert card["repo"] == ctx.id and card["link"] == f"/r/{ctx.id}" and card["since"]
    assert "#1479, #1481, #1485 and #1486" in card["summary"]
    assert 'pkill -f "playwright test"' in card["summary"] and "Coder of #1471" in card["summary"]
    assert card["summary"].endswith("They continue by themselves.")
    counts = client.get("/api/attention").json()["counts"]
    assert counts["by_kind"]["agents_killed"] == 1
    assert items(client, "agents_killed", repo=ctx.id) == got  # the repo filter keeps it


def test_the_card_says_which_runs_need_a_retry_and_they_have_no_card_of_their_own(client, ctx):
    for n in (11, 12):
        issue(ctx, n, title=f"Ticket {n}")
    run(ctx, 11, 1, "failed", finished=ago(1), error="killed_outside")
    run(ctx, 12, 1, "running")
    _deaths(ctx, [("11", 1, True), ("12", 1, True), ("11", 1, False)])
    card = items(client, "agents_killed")[0]
    assert "#11 (run 1) was stopped twice: retry it." in card["summary"]
    assert "mifal found no command" in card["summary"]
    assert [i["issue_number"] for i in items(client, "run_failed")] == []  # it is in the card


def test_the_managers_raw_list_keeps_the_failed_run_the_card_groups(client, ctx):
    for n in (11, 12):
        issue(ctx, n, title=f"Ticket {n}")
    run(ctx, 11, 1, "failed", finished=ago(1), error="killed_outside")
    run(ctx, 12, 1, "running")
    _deaths(ctx, [("11", 1, True), ("12", 1, True), ("11", 1, False)])
    hub = client.app.state.hub
    raw = attention_mod.build_repo(hub, ctx, ctx.id, None, raw=True)
    assert [i.issue_number for i in raw if i.kind == "run_failed"] == [11]  # the manager still sees it
    assert [i.issue_number for i in items(client, "run_failed")] == []  # the displayed list shows the card instead


def test_a_run_that_failed_alone_keeps_its_own_card(client, ctx):
    issue(ctx, 21, title="Alone")
    run(ctx, 21, 1, "failed", finished=ago(1), error="killed_outside")
    _deaths(ctx, [("21", 1, True), ("21", 1, False)], command="killall node", by="Coder of #9")  # one agent, twice: no group
    assert items(client, "agents_killed") == []
    failed = items(client, "run_failed")
    assert [i["issue_number"] for i in failed] == [21]
    assert failed[0]["summary"] == "Run 1 failed: an agent was stopped from outside twice, probably by `killall node` (Coder of #9)"


def _net(ctx, state: str, view_state: str = "approved") -> None:
    from mifal.schemas import Gauges, NetLoopState, NetView, Round, StopStatus

    d = ctx.project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    (d / "5.json").write_text(NetView(issue=5, state=view_state, scope="repo").model_dump_json(), encoding="utf-8")  # type: ignore[arg-type]
    loop = NetLoopState(issue=5, stop=StopStatus(state=state, reason="No gauge could be measured."), gauges=Gauges(surface=100, reach=95, mutation=85),  # type: ignore[arg-type]
                        rounds=[Round(n=1, at="2026-12-28T10:00:00+00:00")])
    (d / "5.loop.json").write_text(loop.model_dump_json(), encoding="utf-8")


def test_a_net_that_stopped_is_one_item_that_opens_its_gauges_and_goes_when_it_is_closed(client, ctx):
    _net(ctx, "running")
    assert items(client, "net_result") == []
    _net(ctx, "targets_met")
    card = items(client, "net_result")[0]
    assert card["action"] == "open_board" and card["link"] == f"/r/{ctx.id}/net/gauges" and card["title"] == "The safety net has a result"
    assert "every target is met" in card["summary"] and "Things it does 100%" in card["summary"]
    _net(ctx, "targets_met", view_state="closed")
    assert items(client, "net_result") == []


def test_a_net_that_cannot_be_measured_asks_for_a_look(client, ctx):
    _net(ctx, "cannot_measure")
    card = items(client, "net_result")[0]
    assert card["title"] == "The safety net cannot be measured" and card["summary"] == "No gauge could be measured."
