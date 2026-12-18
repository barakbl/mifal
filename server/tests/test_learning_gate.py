"""Brain quality (#153, docs/brain.md §3): evidence on every learning, the bar, and lint of the notes' evidence."""

from __future__ import annotations

import asyncio
import functools
import json
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from api_helpers import iso_ago, step
from pydantic import ValidationError

from mifal import brain, brain_index
from mifal import settings as settings_mod
from mifal.db import create_tables, make_engine
from mifal.runtime import learning_gate, retro
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.bus import EventBus
from mifal.runtime.executor import ExecEnv, RunExecutor
from mifal.runtime.ports import Ports
from mifal.runtime.runindex import RunIndex
from mifal.schemas import IssueRef, RetroLearning, RetroOutput, RunRecord

REPO = "o/n"
CMD = "`uv run pytest -q` → 3 failed"  # the command of the failed check step `01-tests` of `run_of`


def aio(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return wrapper


def learning(title: str = "Use uv run", **kw) -> dict:
    return {"title": title, "body_md": "Run `uv run pytest`.", "destination": "memory",
            "trigger": "failure", "kind": "test-howto", "evidence": [CMD, "01-tests"], **kw}


def run_of(seq: int = 1, ticket: str = "9") -> RunRecord:
    return RunRecord(
        ticket=ticket, seq=seq, kind="issue", status="succeeded", created_at=iso_ago(5),  # type: ignore[arg-type]
        issue=IssueRef(number=9, title="Fix login", url="u"),
        steps=[step(1, "n1", "Tests", "check", status="failed", summary="pytest broke")],
    )


def evidence_of(tmp_path: Path, rec: RunRecord | None = None, **kw) -> learning_gate.RunEvidence:
    rec = rec or run_of()
    run_dir = tmp_path / f"run-{rec.ticket}-{rec.seq}"
    run_dir.mkdir(exist_ok=True)
    check_dir = run_dir / "steps" / "01-tests"
    check_dir.mkdir(parents=True, exist_ok=True)
    (check_dir / "command.txt").write_text("uv run pytest -q")
    return learning_gate.RunEvidence(
        record=rec, run_dir=run_dir, events_file=run_dir / "events.jsonl", worktree=kw.get("worktree"), project_root=None,
    )


def lr(title: str = "Use uv run", **kw) -> RetroLearning:
    return RetroLearning.model_validate(learning(title, **kw))


@pytest.fixture
def vault(tmp_path: Path) -> brain.Vault:
    v = brain.Vault(tmp_path / "vault")
    v.ensure()
    return v


# ---- the schema ------------------------------------------------------------------------------------------


def test_retro_schema_requires_trigger_and_evidence() -> None:
    RetroOutput.model_validate({"learnings": [learning()]})
    bare = {"title": "t", "body_md": "b"}
    for bad in (bare, {**bare, "trigger": "failure"}, {**bare, "evidence": ["01-tests"]},
                learning(evidence=[]), learning(evidence=["  "]), learning(trigger="hunch"),
                learning(evidence=["a", "b", "c", "d"])):
        with pytest.raises(ValidationError):
            RetroOutput.model_validate({"learnings": [bad]})
    props = retro._retro_schema()
    assert "evidence" in json.dumps(props) and "trigger" in json.dumps(props)


def test_a_learning_needs_a_known_kind() -> None:
    for kind in ("decision", "convention", "architecture", "environment", "flaky-test", "test-howto"):
        RetroLearning.model_validate(learning(kind=kind))
    for bad in ({"kind": "trivia"}, {"kind": ""}, {"kind": None}):
        with pytest.raises(ValidationError):
            RetroLearning.model_validate(learning(**bad))
    no_kind = learning()
    del no_kind["kind"]
    with pytest.raises(ValidationError):
        RetroLearning.model_validate(no_kind)
    # the retro drops (and counts) a learning without a kind
    valid, invalid = retro.split_learnings({"learnings": [no_kind, learning("kept")]})
    assert [d.title for d in valid] == ["kept"] and invalid == ["Use uv run"]
    assert '"kind"' in json.dumps(retro._retro_schema())


def test_parse_retro_drops_a_learning_without_evidence_and_keeps_the_rest() -> None:
    out = retro.parse_retro({"learnings": [{"title": "t", "body_md": "b"}, learning("kept")]})
    assert out is not None and [d.title for d in out.learnings] == ["kept"]
    assert retro.split_learnings({"learnings": [{"title": "t", "body_md": "b"}, learning("kept")]})[1] == ["t"]
    all_bad = retro.parse_retro({"learnings": [{"title": "t", "body_md": "b"}]})
    assert all_bad is not None and all_bad.learnings == []  # the retro does not fail; _gate counts "t" as dropped


# ---- evidence checks -------------------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_git(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("def run():\n    return 1\n\nclass Thing:\n    pass\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")
    return repo, _git(repo, "rev-parse", "HEAD")


def test_path_line_evidence_is_checked_at_the_final_commit(tmp_path: Path) -> None:
    repo, sha = make_git(tmp_path)
    rec = run_of()
    rec.steps[0].commit = sha
    (repo / "later.py").write_text("x = 1\n")  # after the final commit: not evidence
    ev = evidence_of(tmp_path, rec, worktree=repo)
    assert learning_gate.check_evidence("app.py:2", ev)
    assert learning_gate.check_evidence("app.py:5", ev)
    moved = learning_gate.explain_evidence("app.py:99", ev)  # no such line: the file is still the evidence
    assert moved.ok and moved.reason == "line_moved"
    assert not learning_gate.check_evidence("nowhere/missing.py:1", ev)
    assert not learning_gate.check_evidence("later.py:1", ev)
    assert not learning_gate.check_evidence("../etc/passwd:1", ev)


def test_command_and_id_evidence_are_checked_against_the_run(tmp_path: Path) -> None:
    rec = run_of()
    ev = evidence_of(tmp_path, rec)
    step_dir = ev.run_dir / "steps" / "02-coder"
    step_dir.mkdir(parents=True)
    (step_dir / "trace.jsonl").write_text(
        json.dumps({"seq": 0, "kind": "tool_use", "tool": "Bash", "id": "tr-abc",
                    "input": {"command": "uv run   pytest -q tests/x.py"}}) + "\n" + "not json\n"
    )
    ev.events_file.write_text(json.dumps({"ts": "t", "type": "info", "message": "m", "id": "ev-123"}) + "\n")
    check = learning_gate.check_evidence
    assert check("`uv run pytest -q tests/x.py` → 3 passed", ev)
    assert not check("`uv run pytest -q tests/y.py` → 3 passed", ev)
    assert check("tr:tr-abc", ev) and not check("tr:tr-zzz", ev)
    assert check("ev:ev-123", ev) and not check("ev:nope", ev)
    assert check("01-tests", ev) and not check("09-ghost", ev)
    assert not check("it just feels right", ev)


# ---- the bar ---------------------------------------------------------------------------------------------


def test_fake_evidence_is_dropped_and_counted(tmp_path: Path, vault: brain.Vault) -> None:
    out = learning_gate.gate(vault, REPO, [lr(evidence=["nowhere/missing.py:99"])], evidence_of(tmp_path))
    assert out.dropped == ["Use uv run"] and not out.qualified and not out.waiting
    stats = learning_gate.stats(vault, REPO)
    assert (stats.proposed, stats.dropped, stats.notes, stats.candidates) == (1, 1, 0, 0)


def test_one_good_item_is_enough_and_only_good_items_are_kept(tmp_path: Path, vault: brain.Vault) -> None:
    out = learning_gate.gate(vault, REPO, [lr(evidence=["nowhere.py:1", CMD])], evidence_of(tmp_path))
    assert [q.evidence for q in out.qualified] == [[CMD]]
    assert [q.kind for q in out.qualified] == ["test-howto"]


def test_a_step_id_or_a_trace_reference_alone_does_not_qualify(tmp_path: Path, vault: brain.Vault) -> None:
    ev = evidence_of(tmp_path)
    ev.events_file.write_text(json.dumps({"ts": "t", "type": "info", "message": "m", "id": "ev-1"}) + "\n")
    d = ev.run_dir / "steps" / "01-tests"
    (d / "trace.jsonl").write_text(json.dumps({"kind": "tool_use", "id": "tr-1", "input": {"command": "ls"}}) + "\n")
    for only in (["01-tests"], ["tr:tr-1"], ["ev:ev-1"], ["01-tests", "tr:tr-1", "ev:ev-1"], ["`uv run pytest -q`"],
                 ["`uv run pytest -q` →"]):
        out = learning_gate.gate(vault, REPO, [lr(evidence=only)], ev)
        assert out.dropped == ["Use uv run"] and not out.qualified, only
    # a command with its result, or a step id next to it, qualifies
    out = learning_gate.gate(vault, REPO, [lr(evidence=["01-tests", CMD])], ev)
    assert [q.evidence for q in out.qualified] == [["01-tests", CMD]]


def test_a_path_line_alone_qualifies(tmp_path: Path, vault: brain.Vault) -> None:
    repo, sha = make_git(tmp_path)
    rec = run_of()
    rec.steps[0].commit = sha
    ev = evidence_of(tmp_path, rec, worktree=repo)
    out = learning_gate.gate(vault, REPO, [lr(trigger="observation", evidence=["app.py:2"])], ev)
    assert out.waiting == ["Use uv run"]
    out = learning_gate.gate(vault, REPO, [lr("Symbol", trigger="answer", evidence=["app.py: Thing"])], ev)
    assert [q.learning.title for q in out.qualified] == ["Symbol"]


def test_a_failure_needs_a_failed_check_or_a_repair_step_it_points_at(tmp_path: Path, vault: brain.Vault) -> None:
    repo, sha = make_git(tmp_path)

    def evid(*steps) -> learning_gate.RunEvidence:
        rec = run_of()
        rec.steps = list(steps)
        rec.steps[0].commit = sha
        return evidence_of(tmp_path, rec, worktree=repo)

    ok = step(1, "n1", "Tests", "check", status="failed")
    passed = step(1, "n1", "Tests", "check", status="succeeded")
    # no failed check, no Repair step: handled as an observation (a candidate), whatever the evidence says
    out = learning_gate.gate(vault, REPO, [lr(evidence=["app.py:2", "01-tests"])], evid(passed))
    assert not out.qualified and out.waiting == ["Use uv run"]
    (cand,) = learning_gate.open_candidates(vault, REPO)
    assert cand["trigger"] == "observation" and cand["kind"] == "test-howto"
    # a failed check, but the evidence does not point at it: still an observation
    out = learning_gate.gate(vault, REPO, [lr("Elsewhere", evidence=["app.py:2"])], evid(ok))
    assert not out.qualified and out.waiting == ["Elsewhere"]
    # a failed check and a step id of it next to a path:line qualifies as a failure
    out = learning_gate.gate(vault, REPO, [lr("Pointed", evidence=["app.py:2", "01-tests"])], evid(ok))
    assert [(q.learning.title, q.trigger) for q in out.qualified] == [("Pointed", "failure")]
    # ... and so does the command of the failed check
    out = learning_gate.gate(vault, REPO, [lr("By command", evidence=[CMD])], evid(ok))
    assert [q.trigger for q in out.qualified] == ["failure"]
    # a Repair step counts for `repair`
    repair = step(2, "n2", "Repair", "repair", status="succeeded")
    out = learning_gate.gate(vault, REPO, [lr("Fixed", trigger="repair", evidence=["app.py:2", "02-repair"])], evid(passed, repair))
    assert [(q.learning.title, q.trigger) for q in out.qualified] == [("Fixed", "repair")]
    out = learning_gate.gate(vault, REPO, [lr("Not fixed", trigger="repair", evidence=["app.py:2", "01-tests"])], evid(passed, repair))
    assert not out.qualified and out.waiting == ["Not fixed"]


@pytest.mark.parametrize("trigger", ["failure", "answer"])
def test_failure_and_answer_qualify_at_once(tmp_path: Path, vault: brain.Vault, trigger: str) -> None:
    out = learning_gate.gate(vault, REPO, [lr(trigger=trigger)], evidence_of(tmp_path))
    assert [(q.trigger, q.runs) for q in out.qualified] == [(trigger, 1)]
    assert learning_gate.stats(vault, REPO).notes == 1 and not learning_gate.open_candidates(vault)


def test_observation_waits_and_qualifies_on_a_second_run(tmp_path: Path, vault: brain.Vault) -> None:
    first = learning_gate.gate(vault, REPO, [lr(trigger="observation")], evidence_of(tmp_path, run_of(1)))
    assert first.waiting == ["Use uv run"] and not first.qualified
    (cand,) = learning_gate.open_candidates(vault, REPO)
    assert cand["runs"] == ["9/1"] and cand["evidence"] == [CMD, "01-tests"] and cand["first_seen"] == cand["last_seen"]
    assert (tmp_path / "vault" / "raw" / ".candidates.json").is_file()
    # the same run again is not a second run
    again = learning_gate.gate(
        vault, REPO, [lr("Other words", trigger="observation", same_as=cand["id"])], evidence_of(tmp_path, run_of(1)),
    )
    assert not again.qualified and len(learning_gate.open_candidates(vault)) == 1
    # a second run reporting it qualifies, with the run count, and the candidate leaves the list
    second = learning_gate.gate(
        vault, REPO, [lr("Worded differently", trigger="observation", same_as=cand["id"])], evidence_of(tmp_path, run_of(2)),
    )
    assert [(q.learning.title, q.runs) for q in second.qualified] == [("Worded differently", 2)]
    assert learning_gate.open_candidates(vault) == []
    stats = learning_gate.stats(vault, REPO)
    assert (stats.proposed, stats.notes, stats.candidates) == (3, 1, 0)


def test_unknown_same_as_makes_a_new_candidate(tmp_path: Path, vault: brain.Vault) -> None:
    out = learning_gate.gate(vault, REPO, [lr(trigger="observation", same_as="c-00000000")], evidence_of(tmp_path))
    assert out.waiting and not out.qualified and len(learning_gate.open_candidates(vault)) == 1


def test_a_candidate_of_another_repo_is_not_confirmed(tmp_path: Path, vault: brain.Vault) -> None:
    learning_gate.gate(vault, "x/y", [lr(trigger="observation")], evidence_of(tmp_path, run_of(1)))
    (cand,) = learning_gate.open_candidates(vault)
    out = learning_gate.gate(vault, REPO, [lr(trigger="observation", same_as=cand["id"])], evidence_of(tmp_path, run_of(2)))
    assert not out.qualified and len(learning_gate.open_candidates(vault)) == 2


def test_expire_with_a_repo_removes_and_logs_only_that_repos_candidates(tmp_path: Path, vault: brain.Vault) -> None:
    t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    learning_gate.gate(vault, REPO, [lr("Mine", trigger="observation")], evidence_of(tmp_path, run_of(1)), now=t0)
    learning_gate.gate(vault, "x/y", [lr("Theirs", trigger="observation")], evidence_of(tmp_path, run_of(2)), now=t0)
    late = t0 + timedelta(days=31)
    _finish_runs(vault, REPO, learning_gate.EXPIRE_RUNS)
    assert [c["title"] for c in learning_gate.expired_candidates(vault, REPO, now=late)] == ["Mine"]
    assert len(learning_gate.load_candidates(vault)) == 2  # listing removes nothing
    assert [c["title"] for c in learning_gate.expire(vault, now=late, repo=REPO)] == ["Mine"]
    assert [c["title"] for c in learning_gate.load_candidates(vault)] == ["Theirs"]
    assert learning_gate.stats(vault, REPO, now=late).expired == 1
    assert learning_gate.stats(vault, "x/y", now=late).expired == 0


def _finish_runs(vault: brain.Vault, repo: str, n: int) -> None:
    """n more finished runs of the repo, as the gate counts them (a fake run count)."""
    for i in range(n):
        learning_gate.count_run(vault, repo, f"filler/{i}-{learning_gate.run_count(vault, repo)}")


def test_a_candidate_expires_after_30_days_and_20_runs(tmp_path: Path, vault: brain.Vault) -> None:
    t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    learning_gate.gate(vault, REPO, [lr(trigger="observation")], evidence_of(tmp_path, run_of(1)), now=t0)
    assert learning_gate.expire(vault, now=t0 + timedelta(days=29)) == []
    # the next run's gate expires it first: the late confirmation does not count
    late = t0 + timedelta(days=31)
    _finish_runs(vault, REPO, learning_gate.EXPIRE_RUNS - 1)  # the next run is the 20th
    (cand,) = learning_gate.open_candidates(vault)
    out = learning_gate.gate(
        vault, REPO, [lr("Again", trigger="observation", same_as=cand["id"])], evidence_of(tmp_path, run_of(2)), now=late,
    )
    assert [c["title"] for c in out.expired] == ["Use uv run"] and not out.qualified
    assert out.waiting == ["Again"]  # a fresh candidate
    stats = learning_gate.stats(vault, REPO, now=late)
    assert stats.expired == 1 and stats.candidates == 1
    assert learning_gate.stats(vault, REPO, now=late + timedelta(days=40)).expired == 0  # the counter is 30 days


# ---- through the retro -----------------------------------------------------------------------------------


def _executor(project, tmp_path: Path, structured: dict, monkeypatch: pytest.MonkeyPatch, *, gating: bool = True):
    monkeypatch.setattr(learning_gate, "enabled", lambda home: gating)
    script = tmp_path / "retro.yaml"
    script.write_text(yaml.safe_dump({
        "defaults": {"delay_s": 0, "cost_usd": 0.02}, "responses": [{"match": {"role": "retro"}, "structured": structured}],
    }))
    engine = make_engine(project.db_path)
    create_tables(engine)
    ports = Ports(github=None, git=None, agents=FakeAgentRunner(script), checks=None, fake=True)  # type: ignore[arg-type]
    settings = settings_mod.load_settings(project).model_copy(update={"repo": REPO})
    env = ExecEnv(
        project=project, engine=engine, bus=EventBus(), ports=ports, index=RunIndex(project, engine),
        settings=settings, is_paused=lambda: False,
    )
    ex = RunExecutor(env, run_of(), None)
    check_dir = ex.paths.run_dir("9", 1) / "steps" / "01-tests"
    check_dir.mkdir(parents=True, exist_ok=True)
    (check_dir / "command.txt").write_text("uv run pytest -q")
    return ex


def _digest(ex: RunExecutor) -> str:
    v = brain.Vault(brain.brain_dir(ex.env.settings.brain_dir))
    (raw,) = v.list_raw()
    return v.read_raw(raw.id).body_md  # type: ignore[union-attr]


@aio
async def test_retro_sends_a_failure_learning_and_drops_a_fake_one(project, tmp_path, monkeypatch) -> None:
    ex = _executor(project, tmp_path, {"learnings": [
        learning("Real fact"), learning("Made up", evidence=["nowhere/missing.py:99"]),
        learning("Seen once", trigger="observation"),
        {"title": "No evidence at all", "body_md": "b"},
    ]}, monkeypatch)
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro is not None and ex.record.retro.status == "succeeded"
    digest = _digest(ex)
    proposed = digest.split("## Proposed learnings")[1].split("\n## ")[0]
    assert "### Real fact" in proposed and "Trigger: failure" in proposed and f"Evidence: {CMD}; 01-tests" in proposed and "Kind: test-howto" in proposed
    assert "Made up" not in proposed and "Seen once" not in proposed
    assert "Made up - dropped: evidence not found" in digest and "No evidence at all - dropped: no evidence given" in digest
    assert "Seen once - waiting for a second run" in digest
    out = (ex.paths.run_dir("9", 1) / "retro" / "output.md").read_text()
    assert "Real fact" in out and "dropped: evidence not found: Made up" in out
    stats = learning_gate.stats(brain.Vault(brain.brain_dir(ex.env.settings.brain_dir)), REPO)
    assert (stats.proposed, stats.dropped, stats.notes, stats.candidates) == (4, 2, 1, 1)


@aio
async def test_retro_brief_lists_candidates_step_ids_and_answers(project, tmp_path, monkeypatch) -> None:
    from mifal.schemas import StepReview

    ex = _executor(project, tmp_path, {"learnings": [learning("Seen once", trigger="observation")]}, monkeypatch)
    retro.schedule(ex)
    await retro.wait_idle()
    (cand,) = learning_gate.open_candidates(brain.Vault(brain.brain_dir(ex.env.settings.brain_dir)), REPO)
    rec = run_of(2)
    rec.steps.append(step(2, "n2", "Ask", "review", status="succeeded"))
    rec.steps[-1].review = StepReview(
        kind="questions", questions=["Which port?"], answers=["6380"], answered_at="2026-11-28T00:00:00+00:00",
    )
    brief = retro.build_retro_brief(rec, tmp_path / "x", [], [cand])
    assert f"- {cand['id']}: Seen once" in brief.prompt and "## Open candidates" in brief.prompt
    assert "[01-tests] Tests (check)" in brief.prompt
    assert "## Review and question answers" in brief.prompt and "Which port?" in brief.prompt and "6380" in brief.prompt
    assert "evidence" in brief.system_prompt and "same_as" in brief.system_prompt
    assert "## Open candidates" not in retro.build_retro_brief(rec, tmp_path / "x", []).prompt


@aio
async def test_toggle_off_keeps_the_old_pipeline(project, tmp_path, monkeypatch) -> None:
    ex = _executor(project, tmp_path, {"learnings": [learning("Made up", evidence=["nowhere/missing.py:99"])]},
                   monkeypatch, gating=False)
    retro.schedule(ex)
    await retro.wait_idle()
    digest = _digest(ex)
    assert "### Made up" in digest and "dropped" not in digest


@aio
async def test_the_fake_agent_returns_valid_learnings(project, tmp_path) -> None:
    from mifal.runtime.ports import AgentRequest

    runner = FakeAgentRunner()

    def req(prompt: str) -> AgentRequest:
        return AgentRequest(
            step_dir=tmp_path, cwd=tmp_path, role="retro", agent_file=None, node_name="Retro", system_prompt="", prompt=prompt,
            model="m", tools=[], max_turns=1, timeout_s=5, max_budget_usd=None, output_schema={"type": "object"}, ticket="9",
        )

    res = await runner.run(req("Issue: Fix it [fake:learn] [fake:learn-observation] [fake:learn-bad]\n- [01-tests] T"), lambda e: None)
    out = RetroOutput.model_validate(res.structured)
    assert [d.trigger for d in out.learnings] == ["failure", "observation", "failure"]
    assert out.learnings[0].evidence == ["01-tests"] and out.learnings[0].kind and out.learnings[2].evidence == ["nowhere/missing.py:99"]


# ---- lint: the notes' evidence ---------------------------------------------------------------------------


def write_note(vault: brain.Vault, name: str, evidence: list[str], verified: str = "2026-01-01", **meta) -> str:
    rel = f"repos/{REPO}/gotchas/{name}.md"
    vault.write_main(
        rel,
        brain.make_note({"type": "gotcha", "repos": [REPO], "verified": verified, "evidence": evidence, **meta}, f"# {name}\n\nBody.\n"),
        f"add {name}",
    )
    return rel


def test_lint_flags_a_note_whose_cited_file_or_symbol_is_gone(tmp_path: Path, vault: brain.Vault) -> None:
    repo, _ = make_git(tmp_path)
    write_note(vault, "ok", ["app.py:2", "app.py: Thing", "`uv run pytest` → ok"])
    write_note(vault, "gone-file", ["removed/old.py:10"])
    write_note(vault, "gone-symbol", ["app.py: DeletedClass"])
    brain_index.rebuild(vault)
    problems = [p for p in brain_index.lint(vault, repo, REPO) if "cites missing code" in p]
    assert sorted(problems) == [
        f"repos/{REPO}/gotchas/gone-file.md cites missing code: removed/old.py:10",
        f"repos/{REPO}/gotchas/gone-symbol.md cites missing code: app.py: DeletedClass",
    ]
    # without a repo (the toggle off) nothing is checked, and other repos' notes are never checked against this repo
    assert not [p for p in brain_index.lint(vault) if "cites missing code" in p]
    assert not [p for p in brain_index.lint(vault, repo, "someone/else") if "cites missing code" in p]


def test_lint_checks_the_repos_main_branch_not_the_working_tree(tmp_path: Path, vault: brain.Vault) -> None:
    repo, _ = make_git(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feature")
    _git(repo, "rm", "-q", "app.py")
    _git(repo, "commit", "-q", "-m", "drop")
    write_note(vault, "n", ["app.py:2"])
    brain_index.rebuild(vault)
    assert not [p for p in brain_index.lint(vault, repo, REPO) if "cites missing code" in p]  # main still has it
    _git(repo, "checkout", "-q", "main")
    _git(repo, "rm", "-q", "app.py")
    _git(repo, "commit", "-q", "-m", "drop on main")
    assert [p for p in brain_index.lint(vault, repo, REPO) if "cites missing code" in p]


def test_lint_moves_verified_when_the_evidence_holds(tmp_path: Path, vault: brain.Vault) -> None:
    repo, _ = make_git(tmp_path)
    ok = write_note(vault, "ok", ["app.py:2"], verified="2026-01-01")
    gone = write_note(vault, "gone", ["removed/old.py:10"], verified="2026-01-01")
    plain = write_note(vault, "plain", [], verified="2026-01-01")
    brain_index.rebuild(vault)
    today = date.today().isoformat()
    brain_index.lint(vault, repo, REPO)  # a plain lint (the page) never writes
    assert brain.split_frontmatter(vault.read_note(ok))[0]["verified"] == "2026-01-01"
    brain_index.lint(vault, repo, REPO, bump=True)
    assert str(brain.split_frontmatter(vault.read_note(ok))[0]["verified"]) == today
    assert str(brain.split_frontmatter(vault.read_note(gone))[0]["verified"]) == "2026-01-01"  # not confirmed
    assert str(brain.split_frontmatter(vault.read_note(plain))[0]["verified"]) == "2026-01-01"  # nothing to check
    notes = {n.path: n for n in brain_index.list_notes(vault, REPO)}
    assert notes[ok].stale is False and notes[gone].stale is True  # stale = nothing confirmed it for 90 days


def test_evidence_line_in_the_body_counts_when_the_frontmatter_has_none(tmp_path: Path, vault: brain.Vault) -> None:
    repo, _ = make_git(tmp_path)
    rel = f"repos/{REPO}/gotchas/body-only.md"
    vault.write_main(rel, brain.make_note({"type": "gotcha", "repos": [REPO]}, "# t\n\nEvidence: `old/file.py:3`; app.py:1\n"), "add")
    brain_index.rebuild(vault)
    assert any(f"{rel} cites missing code: old/file.py:3" in p for p in brain_index.lint(vault, repo, REPO))


def test_the_librarian_brief_gets_the_missing_code_problems(tmp_path: Path, vault: brain.Vault) -> None:
    from mifal.runtime import librarian

    repo, _ = make_git(tmp_path)
    write_note(vault, "gone-file", ["removed/old.py:10"])
    brain_index.rebuild(vault)
    _, problems, skip = librarian.plan(vault, REPO, "lint", repo)
    assert skip is None and any("cites missing code" in p for p in problems)
    brief = librarian.build_brief(vault, REPO, [], problems, [{"title": "Old idea", "first_seen": "2026-10-01T00:00:00Z"}])
    assert "cites missing code" in brief and "Old idea" in brief and "Candidates expired" in brief
    assert "cites missing code" in librarian.SYSTEM_PROMPT and "Evidence:" in librarian.SYSTEM_PROMPT


# ---- the pending card ------------------------------------------------------------------------------------


def test_pending_notes_carry_trigger_evidence_and_runs(tmp_path: Path, vault: brain.Vault) -> None:
    wt = vault.ensure_pending()
    rel = f"repos/{REPO}/gotchas/new.md"
    (wt / rel).parent.mkdir(parents=True, exist_ok=True)
    (wt / rel).write_text(brain.make_note(
        {"type": "gotcha", "repos": [REPO], "why": "w", "solves": "s", "trigger": "observation", "runs": 2,
         "evidence": ["app.py:2", "`uv run pytest` → ok"]}, "# New\n\nBody.\nEvidence: app.py:2\n"), encoding="utf-8")
    plain = f"repos/{REPO}/gotchas/old-style.md"
    (wt / plain).write_text(brain.make_note({"type": "gotcha", "repos": [REPO]}, "# Old\n\nBody.\n"), encoding="utf-8")
    assert vault.commit_pending("add")
    notes = {n.path: n for n in vault.pending(REPO).notes}
    n = notes[rel]
    assert (n.trigger, n.runs, n.evidence) == ("observation", 2, ["app.py:2", "`uv run pytest` → ok"])
    o = notes[plain]
    assert (o.trigger, o.runs, o.evidence) == ("", 0, [])


# ---- the retro's list of known titles ---------------------------------------------------------------------


def test_the_retro_brief_lists_every_title_up_to_the_limit(tmp_path: Path) -> None:
    titles = [f"Note number {i}" for i in range(100)]
    prompt = retro.build_retro_brief(run_of(), tmp_path / "x", titles).prompt
    assert all(f"- {t}\n" in prompt + "\n" for t in titles)  # all 100, not the first 80
    assert "shown" not in prompt.split("## Already known titles")[1].split("\n")[0]


def test_over_the_limit_the_nearest_titles_are_kept_not_the_first(tmp_path: Path) -> None:
    titles = [f"Filler fact {i}" for i in range(retro.MAX_KNOWN_TITLES + 50)]
    titles[-1] = "Login redirect loop"  # the last of the list, but about this run
    titles[-2] = "Tests broke during login"
    prompt = retro.build_retro_brief(run_of(), tmp_path / "x", titles).prompt  # the issue is "Fix login"
    head = prompt.split("## Already known titles")[1]
    assert f"({retro.MAX_KNOWN_TITLES} of {len(titles)} shown" in head.split("\n")[0]
    assert "- Login redirect loop" in head and "- Tests broke during login" in head
    assert head.count("\n- ") == retro.MAX_KNOWN_TITLES
    assert "- Filler fact 0\n" in head  # ties keep the original order
    kept = retro.rank_titles(titles, "Fix login")
    assert len(kept) == retro.MAX_KNOWN_TITLES and kept == [t for t in titles if t in kept]
    assert retro.rank_titles(titles[:5], "x") == titles[:5]


def test_a_secret_in_a_candidate_is_redacted_in_the_saved_file(tmp_path: Path, vault: brain.Vault) -> None:
    secret = "ghp_" + "a1B2c3D4e5" * 3 + "a1B2c3"
    repo, sha = make_git(tmp_path)
    rec = run_of()
    rec.steps[0].commit = sha
    ev = evidence_of(tmp_path, rec, worktree=repo)
    bad = lr(f"Token {secret} rotated", body_md=f"Use {secret} for the API.", trigger="observation", evidence=["app.py:2"])
    out = learning_gate.gate(vault, REPO, [bad], ev)
    assert out.waiting
    (cand,) = learning_gate.open_candidates(vault, REPO)
    assert secret not in cand["title"] and secret not in cand["body_md"] and "«redacted»" in cand["title"]
    assert secret not in (vault.path / "raw" / ".candidates.json").read_text(encoding="utf-8")
    # evidence is redacted too, whichever way a candidate is saved
    cand["evidence"] = [f"`echo {secret}` → ok"]
    learning_gate._save_candidates(vault, [cand])  # noqa: SLF001
    assert secret not in (vault.path / "raw" / ".candidates.json").read_text(encoding="utf-8")
