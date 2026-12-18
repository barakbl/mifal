"""Issue #722: the brain learning funnel: evidence reasons, normalised commands, confirmation by trace, Seen once,
the retro's one retry, decisions, lint scope and the daily line (docs/brain.md §3)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)
from test_autonomy import questions_step
from test_learning_gate import REPO, _executor, aio, evidence_of, learning, lr, make_git, run_of, vault  # noqa: F401

from mifal import brain, brain_index
from mifal.runtime import daily_prompts, learning_gate, librarian, retro, retro_decisions
from mifal.runtime.paths import TRACE_JSONL
from mifal.runtime.ports import AgentResult
from mifal.schemas import AnswerReviewRequest, DailyRecap, RecapCounts

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def add_trace(ev: learning_gate.RunEvidence, *entries: dict) -> None:
    d = ev.run_dir / "steps" / "02-coder"
    d.mkdir(parents=True, exist_ok=True)
    with (d / TRACE_JSONL).open("a") as f:
        for e in entries:
            f.write(json.dumps(e) + "\n")


# ---- reasons and normalised commands ---------------------------------------------------------------------


def test_every_failed_item_says_why(tmp_path: Path) -> None:
    repo, sha = make_git(tmp_path)
    rec = run_of()
    rec.steps[0].commit = sha
    ev = evidence_of(tmp_path, rec, worktree=repo)
    why = {
        "nowhere/x.py:1": "file_missing",
        "`no such command` → x": "command_not_in_trace",
        "tr:zzz": "id_unknown",
        "02-nothing": "id_unknown",
        "some words that are nothing": "unparseable",
        "app.py: Missing": "symbol_missing",
    }
    for item, code in why.items():
        res = learning_gate.explain_evidence(item, ev)
        assert (res.ok, res.reason) == (False, code), item
    assert learning_gate.explain_evidence("app.py:2", ev) == learning_gate.EvidenceResult("app.py:2", True)


def test_only_run_ids_is_no_support(tmp_path: Path) -> None:
    verdict = learning_gate.evaluate(lr(evidence=["01-tests"]), evidence_of(tmp_path))
    assert not verdict.supported and verdict.reasons == ["no_support"]
    assert [r.reason for r in verdict.failures()] == ["no_support"]


def test_a_moved_line_is_accepted_as_the_path(tmp_path: Path) -> None:
    repo, sha = make_git(tmp_path)
    rec = run_of()
    rec.steps[0].commit = sha
    verdict = learning_gate.evaluate(lr(evidence=["app.py:400"]), evidence_of(tmp_path, rec, worktree=repo))
    assert verdict.supported and verdict.good == ["app.py"]


@pytest.mark.parametrize("item", [
    "`pytest -q tests/x.py` → 1 failed",
    "`uv run pytest -q tests/x.py` → 1 failed",
    "`cd server && env -u MIFAL_BIND_HOST uv run pytest -q tests/x.py` → 1 failed",
    "`FOO=bar   uv run pytest  -q tests/x.py` → 1 failed",
    "`cd /tmp/wt; pytest -q \"tests/x.py\"` → 1 failed",
])
def test_a_command_matches_after_normalising_cd_env_and_spaces(tmp_path: Path, item: str) -> None:
    ev = evidence_of(tmp_path)
    add_trace(ev, {"kind": "tool_use", "input": {"command": "cd server && env -u MIFAL_BIND_HOST uv run pytest -q tests/x.py -k a"}})
    assert learning_gate.check_evidence(item, ev)
    assert not learning_gate.check_evidence("`uv run pytest -q tests/other.py` → 1 failed", ev)


def test_a_dropped_learning_is_logged_with_its_reasons_and_counted(tmp_path: Path, vault: brain.Vault) -> None:
    out = learning_gate.gate(vault, REPO, [lr("Gone", evidence=["nowhere.py:1", "tr:zzz"])], evidence_of(tmp_path), now=T0)
    assert out.dropped == ["Gone"]
    assert [(r.item, r.reason) for r in out.dropped_why["Gone"]] == [("nowhere.py:1", "file_missing"), ("tr:zzz", "id_unknown")]
    assert "dropped: evidence not found: nowhere.py:1 (the file is not in the worktree" in retro._dropped_line(out, "Gone")
    stats = learning_gate.stats(vault, REPO, now=T0)
    assert stats.dropped == 1 and stats.dropped_by_reason == {"file_missing": 1, "id_unknown": 1}


# ---- candidates are confirmed by what happens ------------------------------------------------------------

SED = "`sed -i 's/a/b/' f` → sed: 1: f: extra characters at the end of command"


def _candidate(tmp_path: Path, vault: brain.Vault) -> dict:
    ev = evidence_of(tmp_path, run_of(1))
    add_trace(ev, {"kind": "tool_use", "input": {"command": "sed -i 's/a/b/' f"}})
    out = learning_gate.gate(
        vault, REPO, [lr("BSD sed on macOS rejects sed -i", trigger="observation", evidence=[SED], same_as=None)], ev, now=T0,
    )
    assert out.waiting
    (cand,) = learning_gate.open_candidates(vault)
    assert "signature" in cand and "sed" in cand["signature"]
    return cand


def _failing_run(tmp_path: Path, seq: int, text: str) -> learning_gate.RunEvidence:
    ev = evidence_of(tmp_path, run_of(seq))
    (ev.run_dir / "steps" / "01-tests" / "stdout.log").write_text(text)
    return ev


def test_a_signature_in_a_later_runs_failures_confirms_without_a_restating_retro(tmp_path: Path, vault: brain.Vault) -> None:
    _candidate(tmp_path, vault)
    later = _failing_run(tmp_path, 2, "sed: 1: f: extra characters at the end of command\nBSD sed on macOS rejects sed -i")
    out = learning_gate.gate(vault, REPO, [], later, now=T0 + timedelta(days=2))
    (q,) = out.qualified
    assert (q.how, q.runs, q.trigger, q.learning.title) == ("trace", 2, "observation", "BSD sed on macOS rejects sed -i")
    assert learning_gate.open_candidates(vault) == []
    events = [json.loads(ln) for ln in (vault.path / "raw" / learning_gate.EVENTS).read_text().splitlines()]
    assert {"kind": "confirmed", "how": "trace"}.items() <= [e for e in events if e["kind"] == "confirmed"][0].items()
    assert learning_gate.stats(vault, REPO, now=T0 + timedelta(days=2)).notes == 1
    assert "Confirmed by: trace" in retro._gated_parts(out)[0]


def test_the_same_run_never_confirms_twice_and_unrelated_failures_do_not(tmp_path: Path, vault: brain.Vault) -> None:
    _candidate(tmp_path, vault)
    same = _failing_run(tmp_path, 1, "sed: 1: f: extra characters at the end of command BSD sed macOS")
    assert learning_gate.gate(vault, REPO, [], same, now=T0).qualified == []  # run 1 first saw it
    other = _failing_run(tmp_path, 3, "AssertionError: expected 3 got 4 in test_total")
    assert learning_gate.gate(vault, REPO, [], other, now=T0).qualified == []
    assert len(learning_gate.open_candidates(vault)) == 1


def test_a_failure_search_hit_confirms(tmp_path: Path, vault: brain.Vault) -> None:
    ev = evidence_of(tmp_path, run_of(1))
    learning_gate.gate(vault, REPO, [lr("Collect errors come from conftest fixtures", trigger="observation", body_md="pytest collection fails when a conftest fixture imports the server", evidence=["`uv run pytest -q` → ok"])], ev, now=T0)
    (cand,) = learning_gate.open_candidates(vault)
    assert learning_gate.matches_failure(cand, "uv run pytest -q", "ERROR collecting tests\nconftest fixture import server failed")
    assert not learning_gate.matches_failure(cand, "npm test", "TypeError: undefined")


def test_a_retro_restating_a_candidate_the_run_confirmed_is_not_a_new_candidate(tmp_path: Path, vault: brain.Vault) -> None:
    cand = _candidate(tmp_path, vault)
    later = _failing_run(tmp_path, 2, "sed: 1: f: extra characters at the end of command BSD sed macOS")
    out = learning_gate.gate(vault, REPO, [lr("BSD sed on macOS rejects sed -i", trigger="observation", evidence=[SED], same_as=cand["id"])], later, now=T0)
    assert len(out.qualified) == 1 and out.waiting == [] and learning_gate.open_candidates(vault) == []


def test_expiring_lists_candidates_within_the_week_and_take_removes_one(tmp_path: Path, vault: brain.Vault) -> None:
    cand = _candidate(tmp_path, vault)
    assert learning_gate.expiring(vault, REPO, now=T0 + timedelta(days=10)) == []
    assert learning_gate.expiring(vault, REPO, now=T0 + timedelta(days=23)) == []  # the runs are not through yet
    for i in range(learning_gate.EXPIRE_RUNS):
        learning_gate.count_run(vault, REPO, f"filler/{i}")
    assert [c["id"] for c in learning_gate.expiring(vault, REPO, now=T0 + timedelta(days=23))] == [cand["id"]]
    assert learning_gate.stats(vault, REPO, now=T0 + timedelta(days=23)).expiring_this_week == 1
    assert learning_gate.take_candidate(vault, REPO, cand["id"], now=T0)["id"] == cand["id"]
    assert learning_gate.take_candidate(vault, REPO, cand["id"], now=T0) is None


# ---- Seen once: Keep and Drop ----------------------------------------------------------------------------


@pytest.fixture
def gating(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)


def _seed_candidate(live: TestClient) -> tuple[brain.Vault, str, str]:  # noqa: F811
    from mifal.api import brain_routes

    vault = brain.Vault(brain.brain_dir(None)).ensure()
    live.get(f"{R}/brain")
    repo = brain_routes.repo_name(ctx_of(live)) or "acme/widgets"
    seen = datetime.now(timezone.utc) - timedelta(days=25)
    ev = evidence_of(Path(vault.path).parent, run_of(1))
    learning_gate.gate(vault, repo, [lr("Seen once fact", trigger="observation")], ev, now=seen)
    (cand,) = learning_gate.open_candidates(vault, repo)
    for i in range(learning_gate.EXPIRE_RUNS):  # the repo has run enough: only the days are left
        learning_gate.count_run(vault, repo, f"filler/{i}")
    return vault, repo, cand["id"]


def test_the_view_lists_candidates_and_keep_files_a_pending_entry(live: TestClient, gating: None) -> None:  # noqa: F811
    vault, repo, cid = _seed_candidate(live)
    view = live.get(f"{R}/brain").json()
    (c,) = view["candidates"]
    assert c["id"] == cid and c["title"] == "Seen once fact" and c["expires_at"] > c["first_seen"]
    assert c["runs_left"] == 0
    assert view["learning_stats"]["expiring_this_week"] == 1
    res = live.post(f"{R}/brain/candidates/{cid}/keep")
    assert res.status_code == 200 and res.json()["candidates"] == []
    (fb,) = [e for e in vault.list_raw() if e.kind == "feedback"]
    assert fb.title == "Seen once fact" and "Kept by the person" in fb.body_md
    raw = (vault.path / "raw" / "feedback").glob("*.md")
    assert "trigger: answer" in next(iter(raw)).read_text()
    assert live.post(f"{R}/brain/candidates/{cid}/keep").status_code == 404  # gone: nothing is filed twice
    assert len([e for e in vault.list_raw() if e.kind == "feedback"]) == 1


def test_drop_forgets_the_candidate_and_dropping_twice_is_fine(live: TestClient, gating: None) -> None:  # noqa: F811
    vault, repo, cid = _seed_candidate(live)
    assert live.post(f"{R}/brain/candidates/{cid}/drop").json()["candidates"] == []
    assert live.post(f"{R}/brain/candidates/{cid}/drop").status_code == 200
    assert [e for e in vault.list_raw() if e.kind == "feedback"] == []
    assert live.post(f"{R}/brain/candidates/c-nope/keep").json()["detail"] == "unknown candidate"


# ---- the retro: one retry for its evidence, one for a transient error -------------------------------------


class Script:
    """An agent runner that answers the retro from a queue and records its requests."""

    def __init__(self, *results: AgentResult) -> None:
        self.results, self.reqs = list(results), []

    async def run(self, req, on_trace):  # noqa: ANN001
        self.reqs.append(req)
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok(*learnings: dict, cost: float = 0.2) -> AgentResult:
    return AgentResult(status="ok", structured={"learnings": list(learnings)}, cost_usd=cost)


def scripted(project, tmp_path, monkeypatch, *results: AgentResult):  # noqa: ANN001
    ex = _executor(project, tmp_path, {"learnings": []}, monkeypatch)
    script = Script(*results)
    ex.env.ports.agents = script  # type: ignore[misc]
    monkeypatch.setattr(retro, "RETRO_RETRY_DELAY_S", 0.0)
    return ex, script


def _digest_of(ex) -> str:  # noqa: ANN001
    v = brain.Vault(brain.brain_dir(ex.env.settings.brain_dir))
    return v.read_raw(v.list_raw()[0].id).body_md  # type: ignore[union-attr]


@aio
async def test_the_retro_corrects_its_evidence_once_with_the_reasons(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(
        project, tmp_path, monkeypatch,
        ok(learning("Real fact", evidence=["nowhere/missing.py:9", "tr:zzz"])),
        ok(learning("Real fact")),
    )
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro is not None and ex.record.retro.status == "succeeded"
    assert len(script.reqs) == 2
    assert "## Your evidence failed" in script.reqs[1].prompt
    assert "nowhere/missing.py:9: the file is not in the worktree" in script.reqs[1].prompt
    assert script.reqs[1].max_budget_usd == pytest.approx(retro.RETRO_BUDGET_USD - 0.2)
    assert "### Real fact" in _digest_of(ex).split("## Proposed learnings")[1]
    assert ex.record.cost_usd == pytest.approx(0.4)


@aio
async def test_a_failing_evidence_retry_keeps_the_first_answer(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(
        project, tmp_path, monkeypatch,
        ok(learning("Kept fact", evidence=["nowhere/missing.py:9"])), RuntimeError("second try blew up"),
    )
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro is not None and ex.record.retro.status == "succeeded" and len(script.reqs) == 2
    assert "Kept fact - dropped: evidence not found" in _digest_of(ex)


@pytest.mark.parametrize("error", ["HTTP 503 Service Unavailable", "Error 529 overloaded", "Connection reset by peer", "Request timed out"])
def test_transient_errors_match(error: str) -> None:
    assert retro.is_transient(error)


@pytest.mark.parametrize("error", ["listening on port 5030", "no connection string configured", "Invalid schema"])
def test_other_errors_are_not_transient(error: str) -> None:
    assert not retro.is_transient(error)


@aio
async def test_no_retry_without_proposals_or_when_one_learning_passes(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(project, tmp_path, monkeypatch, ok())
    retro.schedule(ex)
    await retro.wait_idle()
    assert len(script.reqs) == 1


@aio
async def test_no_retry_when_a_learning_has_good_evidence(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(project, tmp_path, monkeypatch, ok(learning("Good"), learning("Bad", evidence=["nowhere.py:1"])))
    retro.schedule(ex)
    await retro.wait_idle()
    assert len(script.reqs) == 1
    assert "Bad - dropped: evidence not found: nowhere.py:1 (the file is not in the worktree" in _digest_of(ex)


@aio
async def test_the_retry_gets_only_what_is_left_of_the_budget(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(project, tmp_path, monkeypatch, ok(learning("Bad", evidence=["nowhere.py:1"]), cost=retro.RETRO_BUDGET_USD))
    retro.schedule(ex)
    await retro.wait_idle()
    assert len(script.reqs) == 1  # nothing left: the first answer is gated as it is


@aio
async def test_a_transient_failure_is_retried_once_on_its_own(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(project, tmp_path, monkeypatch, AgentResult(status="error", error="Request timed out"), ok(learning("Real fact")))
    retro.schedule(ex)
    await retro.wait_idle()
    assert [r.status for r in [ex.record.retro]] == ["succeeded"] and ex.record.retro.attempts == 2
    assert len(script.reqs) == 2


@aio
async def test_a_second_transient_failure_stays_failed_and_a_manual_retry_runs_it_again(project, tmp_path, monkeypatch) -> None:
    boom = AgentResult(status="error", error="Overloaded, try again")
    ex, script = scripted(project, tmp_path, monkeypatch, boom, boom, ok(learning("Real fact")))
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro.status == "failed" and ex.record.retro.error_kind == "transient" and len(script.reqs) == 2
    assert retro.reset_failed(ex) and ex.record.retro is None
    ex.record.retro = None
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro.status == "succeeded" and not retro.reset_failed(ex)


@aio
async def test_a_permanent_failure_is_not_retried_on_its_own(project, tmp_path, monkeypatch) -> None:
    ex, script = scripted(project, tmp_path, monkeypatch, AgentResult(status="error", error="Invalid API key"))
    retro.schedule(ex)
    await retro.wait_idle()
    assert (ex.record.retro.status, ex.record.retro.error_kind, len(script.reqs)) == ("failed", "other", 1)


# ---- decisions ---------------------------------------------------------------------------------------------


def test_answering_a_planner_question_files_a_decision_entry(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)

    async def main() -> None:
        h = Harness(tmp_path, autonomy=1)
        await h.rt.start()
        n = h.issue("Do a small thing")
        await h.run_to_idle()
        step = questions_step(h, n)
        question = step.review.questions[0]
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["Extend the module in place", "Hide the section"]))
        env = h.rt._exec_env()
        vault = librarian.vault_of(env)
        entries = [e for e in vault.list_raw() if e.kind == "feedback"]
        assert len(entries) == 2 and all(e.title.startswith("Decision: ") for e in entries)  # one per question
        both = "\n".join(e.body_md for e in entries)
        assert question in both and "Extend the module in place" in both and "Hide the section" in both
        text = next((vault.path / "raw" / "feedback").glob("*.md")).read_text()
        assert "kind_note: decision" in text and "trigger: answer" in text
        await h.rt.stop()

    asyncio.run(main())


def _answered(kind: str, source_role: str, source_name: str, **review) -> tuple:
    from api_helpers import step
    from mifal.schemas import StepReview

    src = step(1, "n1", source_name, "agent", role=source_role)
    rv = step(2, "n2", "Review", "review")
    rv.review = StepReview(kind=kind, source_step=src.id, answered_at="2026-12-01T00:00:00Z", answer_source="ui", **review)  # type: ignore[arg-type]
    rec = run_of()
    rec.steps = [src, rv]
    return rec, rv


def test_a_plan_approval_is_a_decision_only_when_the_person_changed_the_plan() -> None:
    rec, rv = _answered("approval", "planner", "Planner", note="Use the existing bus, no new queue")
    (title, body), = retro_decisions.decisions_of(rec, rv)
    assert "plan was changed" in title and "existing bus" in body
    rec, rv = _answered("approval", "planner", "Planner", note="")
    assert retro_decisions.decisions_of(rec, rv) == []


def test_a_spec_or_design_brief_approval_is_a_decision() -> None:
    rec, rv = _answered("approval", "researcher", "Design brief", note="")
    (title, _body), = retro_decisions.decisions_of(rec, rv)
    assert title.startswith("Decision: Design brief approved")


def test_the_managers_answers_and_skipped_questions_are_not_decisions() -> None:
    rec, rv = _answered("questions", "planner", "Planner", questions=["A?", "B?"], answers=["", "yes"])
    assert [t for t, _ in retro_decisions.decisions_of(rec, rv)] == ["Decision: B?"]
    for source in ("manager", "github"):
        rv.review.answer_source = source
        assert retro_decisions.decisions_of(rec, rv) == []


def test_a_broken_brain_does_not_fail_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    rec, rv = _answered("questions", "planner", "Planner", questions=["A?"], answers=["yes"])
    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)

    class Env:
        project = type("P", (), {"home": None})()

    assert retro_decisions.file_decisions(Env(), rec, rv) == 0  # no repo, no vault: logged, not raised


def test_the_librarian_brief_files_decisions_under_decisions() -> None:
    assert "kind_note: decision" in librarian.SYSTEM_PROMPT and "decisions/" in librarian.SYSTEM_PROMPT


# ---- lint scope --------------------------------------------------------------------------------------------


def test_a_repos_lint_shows_only_its_own_and_topics_problems(tmp_path: Path, vault: brain.Vault) -> None:
    for repo in ("o/n", "x/other"):
        vault.write_main(f"repos/{repo}/gotchas/n.md", brain.make_note({"type": "gotcha"}, "# N\n\nFact.\n"), "add")
    vault.write_main("topics/t.md", brain.make_note({"type": "topic"}, "# T\n\nFact.\n"), "add")
    brain_index.rebuild(vault)
    mine = brain_index.lint(vault, tmp_path, "o/n")
    assert any("repos/o/n/gotchas/n.md has no kind" in p for p in mine)
    assert not any("x/other" in p for p in mine)
    assert any("x/other" in p for p in brain_index.lint(vault, tmp_path, "x/other"))


def test_the_lint_memo_of_a_fixed_repo_is_cleared(vault: brain.Vault) -> None:
    librarian._remember_lint(vault, REPO, ["index.md links to a missing note: [[gone]]"])
    librarian._remember_lint(vault, "x/y", ["old"])
    brain_index.rebuild(vault)
    _entries, problems, skip = librarian.plan(vault, REPO, "lint")
    assert problems == [] and skip is not None
    memo = librarian._read_memo(vault)
    assert REPO not in memo and "x/y" in memo  # only this repo's entry is judged


# ---- the daily ---------------------------------------------------------------------------------------------


def test_the_daily_says_how_many_candidates_expire_this_week() -> None:
    recap = DailyRecap(since="a", until="b", counts=RecapCounts(expiring_candidates=3))
    assert "Brain: 3 learnings seen once expire this week" in daily_prompts.recap_block(recap)
    assert "Brain:" not in daily_prompts.recap_block(DailyRecap(since="a", until="b"))


# ---- the retry route -----------------------------------------------------------------------------------------


def test_retry_retro_refuses_a_retro_that_did_not_fail_and_reruns_one_that_did(tmp_path) -> None:
    from mifal.runtime.verify_recovery import RecoveryRefused
    from mifal.schemas import RetroRecord

    async def main() -> None:
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Do a small thing")
        await h.run_to_idle()
        await retro.wait_idle()
        with pytest.raises(LookupError):
            await h.rt.retry_retro("999", 1)
        rec = h.record(n)
        rec.retro = RetroRecord(status="succeeded")
        h.rt.index.upsert(rec)
        from mifal.runtime.runindex import save_record

        save_record(h.rt.paths, rec)
        with pytest.raises(RecoveryRefused, match="did not fail"):
            await h.rt.retry_retro(str(n), rec.seq)
        rec.retro = RetroRecord(status="failed", error="Request timed out", error_kind="transient")
        save_record(h.rt.paths, rec)
        h.rt.index.upsert(rec)
        summary = await h.rt.retry_retro(str(n), rec.seq)
        assert summary.ticket == str(n)
        await retro.wait_idle()
        again = h.rt.index.load(str(n), rec.seq)
        assert again.retro is not None and again.retro.status in ("succeeded", "skipped", "running")
        await h.rt.stop()

    asyncio.run(main())


def test_the_retro_retry_route_is_404_for_an_unknown_run(live: TestClient) -> None:  # noqa: F811
    assert live.post(f"{R}/runs/999/1/retro/retry").status_code == 404


def test_a_failed_write_keeps_the_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    from mifal.api import brain_routes

    cand = {"id": "c-x", "repo": "o/r", "title": "T", "body_md": "b", "runs": ["1/1"], "first_seen": "2026-12-01T00:00:00Z"}

    class V:
        lock = threading.RLock()

        def write_raw(self, *a: object, **k: object) -> None:
            raise OSError("disk full")

    store: list[dict] = [cand]
    monkeypatch.setattr(learning_gate, "take_candidate", lambda v, r, c, **k: store.pop() if store else None)
    monkeypatch.setattr(learning_gate, "load_candidates", lambda v: list(store))
    monkeypatch.setattr(learning_gate, "_save_candidates", lambda v, items: store.__setitem__(slice(None), items))
    with pytest.raises(OSError):
        brain_routes._keep_candidate(V(), "o/r", "c-x")  # type: ignore[arg-type]
    assert store == [cand]
