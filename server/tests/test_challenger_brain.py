"""The Challenger's rules about the brain (#1210, docs/challenger.md): each rule has a case and a case just below it, on a
vault and step folders the test builds itself. `now` is passed in; no sleeps, no agent, nothing outside `tmp_path`."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from brain_impact_helpers import ALPHA_FAIL, OTHER, UNWARNED_FAIL, WARNS, R, make_vault, seed_run
from sqlmodel import Session, select

from mifal import brain, brain_index, brain_recheck, env_problems
from mifal import challenges as ch
from mifal import features
from mifal.brain import Vault
from mifal.config import Project
from mifal.db import BrainRecheck, ChallengeCaseRow, ChallengeRow, create_tables, make_engine
from mifal.home import Home, home_dir
from mifal.runtime import challenger_brain as cb
from mifal.runtime import engine as engine_mod
from mifal.runtime import librarian, learning_gate
from mifal.runtime.manager import detect, store, track
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import RepoProfile

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def ago(**kw: float) -> str:
    return (NOW - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def engine(tmp_path: Path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def home() -> Home:
    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    return h


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return make_vault(brain_dir)


@pytest.fixture
def paths(project: Project) -> RuntimePaths:
    return RuntimePaths(project)


def go(engine, paths, vault, home, now=NOW):
    return cb.run(engine, paths, vault, R, now, home=home)


def cases(engine) -> set[tuple[str, str]]:
    with Session(engine) as s:
        return {(c.kind, c.subject) for c in s.exec(select(ChallengeCaseRow)).all()}


def kinds(engine) -> set[str]:
    return {k for k, _s in cases(engine)}


def age_brain_json(root: Path, days: float = 1) -> None:
    """The step folders were written `days` ago, on the fake clock."""
    at = (NOW - timedelta(days=days)).timestamp()
    for p in root.glob("*/runs/*/steps/*/brain.json"):
        os.utime(p, (at, at))


def brain_step(root: Path, ticket: str, injected: list[str], reason: str = "paths", size: int = 1000) -> None:
    d = root / ticket / "runs" / "1" / "steps" / "01-coder"
    d.mkdir(parents=True, exist_ok=True)
    (d / "brain.json").write_text(json.dumps({
        "shown": injected, "injected": injected, "reasons": {n: reason for n in injected}, "bytes": size,
    }), encoding="utf-8")


def put_notes(vault: Vault, notes: dict[str, tuple[dict, str]]) -> None:
    """{id: (frontmatter, body)} written into the merged vault, then indexed."""
    for nid, (meta, body) in notes.items():
        p = vault.path / f"{nid}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(brain.make_note({"type": "gotcha", "repos": [R], "sources": [], **meta}, body), encoding="utf-8")
    vault._commit_all("seed notes")
    brain_index.rebuild(vault)


def mkrun(paths: RuntimePaths, ticket: str | int, seq: int = 1) -> None:
    paths.run_dir(str(ticket), seq).mkdir(parents=True, exist_ok=True)


# ---- the toggle ------------------------------------------------------------------------------------------------


def test_off_nothing_runs_and_nothing_is_stored(engine, paths, vault) -> None:
    root = paths.root
    for i in (10, 11):
        seed_run(root, str(i), at=ago(days=1), coder_had=[WARNS], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    assert go(engine, paths, vault, Home(home_dir())) == []
    assert cases(engine) == set()


def test_no_model_is_called(engine, paths, vault, home, monkeypatch) -> None:
    import claude_agent_sdk

    def boom(*_a, **_k):
        raise AssertionError("a model was called")

    monkeypatch.setattr(claude_agent_sdk, "query", boom)
    monkeypatch.setattr(claude_agent_sdk, "ClaudeSDKClient", boom)
    for i in (10, 11):
        seed_run(paths.root, str(i), at=ago(days=1), coder_had=[WARNS], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    assert go(engine, paths, vault, home)
    assert ("B4", WARNS) in cases(engine)


# ---- B3, B4, B8: brain impact ------------------------------------------------------------------------------------


@pytest.mark.parametrize("n,fires", [(2, True), (1, False)])
def test_b4_misleading_failure_with_the_note(engine, paths, vault, home, n, fires) -> None:
    for i in range(n):
        seed_run(paths.root, str(10 + i), at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    go(engine, paths, vault, home)
    assert (("B4", WARNS) in cases(engine)) is fires


@pytest.mark.parametrize("n,fires", [(2, True), (1, False)])
def test_b8_never_arrives(engine, paths, vault, home, n, fires) -> None:
    for i in range(n):
        seed_run(paths.root, str(10 + i), at=ago(days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    go(engine, paths, vault, home)
    assert (("B8", WARNS) in cases(engine)) is fires
    assert ("B4", WARNS) not in cases(engine)


@pytest.mark.parametrize("n,fires", [(9, False), (10, True)])
def test_b3_no_effect_needs_ten_fix_rounds_that_had_the_note(engine, paths, vault, home, n, fires) -> None:
    for i in range(n):  # the note was in the fix round, and the check still failed (2 rounds are chance: #1447)
        seed_run(paths.root, str(i), at=ago(days=1), coder_had=[OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    seed_run(paths.root, "13", at=ago(days=1), coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=True)
    go(engine, paths, vault, home)
    assert (("B3", WARNS) in cases(engine)) is fires


def test_b3_just_below(engine, paths, vault, home) -> None:
    # one fix round only: too few to say
    seed_run(paths.root, "10", at=ago(days=1), coder_had=[OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    # two fix rounds, both fixed, against a baseline of 50%: the note helps
    seed_run(paths.root, "11", at=ago(days=1), coder_had=[OTHER], fix_had=[OTHER], fail_text=UNWARNED_FAIL, retry_passes=True)
    seed_run(paths.root, "12", at=ago(days=1), coder_had=[OTHER], fix_had=[OTHER], fail_text=UNWARNED_FAIL, retry_passes=False)
    go(engine, paths, vault, home)
    assert "B3" not in kinds(engine)
    for i in (13, 14):
        seed_run(paths.root, str(i), at=ago(days=1), coder_had=[OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=True)
    go(engine, paths, vault, home)
    assert "B3" not in kinds(engine)  # 3 of 3 fixed after the note, baseline 50%: it helps


def test_the_evidence_names_real_runs(engine, paths, vault, home) -> None:
    for i in (10, 11):
        seed_run(paths.root, str(i), at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    go(engine, paths, vault, home)
    with Session(engine) as s:
        refs = {e["ref"] for c in s.exec(select(ChallengeCaseRow)).all() for e in json.loads(c.evidence_json)}
    assert {WARNS, "10/1", "11/1"} <= refs
    assert ch.dropped_count(engine) == 0


# ---- B5, B10: from brain.json -----------------------------------------------------------------------------------


@pytest.mark.parametrize("with_note,fires", [(4, True), (3, False)])
def test_b5_everywhere_at_40_percent_of_steps(engine, paths, vault, home, with_note, fires) -> None:
    for i in range(10):
        brain_step(paths.root, str(100 + i), [WARNS] if i < with_note else [])
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    assert (("B5", WARNS) in cases(engine)) is fires


def test_b5_ignores_steps_older_than_7_days_and_small_samples(engine, paths, vault, home) -> None:
    for i in range(10):
        brain_step(paths.root, str(100 + i), [WARNS])
    age_brain_json(paths.root, days=8)
    go(engine, paths, vault, home)
    assert "B5" not in kinds(engine)
    for p in paths.root.glob("*/runs/*/steps/*/brain.json"):
        if int(p.parents[4].name) >= 104:
            p.unlink()  # 4 steps left: under the minimum sample
    age_brain_json(paths.root, days=1)
    go(engine, paths, vault, home)
    assert "B5" not in kinds(engine)


@pytest.mark.parametrize("size,reason,fires", [
    (8000, "filler", True),
    (6000, "filler", False),  # not heavy enough
    (8000, "paths", False),  # heavy, but every note has a reason
])
def test_b10_weight(engine, paths, vault, home, size, reason, fires) -> None:
    for i in range(6):
        brain_step(paths.root, str(100 + i), [WARNS, OTHER], reason=reason, size=size)
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    assert (("B10", "brain") in cases(engine)) is fires


def test_b10_just_below_the_reason_share(engine, paths, vault, home) -> None:
    for i in range(6):  # 2 of 4 notes in each prompt have a reason: exactly the minimum share
        d = paths.root / str(100 + i) / "runs" / "1" / "steps" / "01-coder"
        d.mkdir(parents=True)
        (d / "brain.json").write_text(json.dumps({
            "injected": ["a", "b", "c", "d"], "reasons": {"a": "paths", "b": "failure", "c": "filler", "d": "filler"}, "bytes": 8000,
        }), encoding="utf-8")
    age_brain_json(paths.root)
    go(engine, paths, vault, home)
    assert ("B10", "brain") not in cases(engine)


# ---- B7: says it twice -----------------------------------------------------------------------------------------


def _twins(extra: int) -> dict[str, tuple[dict, str]]:
    base = " ".join(f"word{n:02d}" for n in range(12))
    more = " ".join(f"other{n:02d}" for n in range(extra))
    return {
        f"repos/{R}/gotchas/one": ({}, f"# One\n\n{base}"),
        f"repos/{R}/gotchas/two": ({}, f"# Two\n\n{base} {more}"),
        f"repos/{R}/gotchas/three": ({}, "# Three\n\nnothing alike appears here whatsoever, completely different vocabulary used throughout"),
    }


@pytest.mark.parametrize("extra,fires", [(3, True), (4, False)])  # 12/15 = 0.8, 12/16 = 0.75
def test_b7_two_notes_with_nearly_the_same_text(engine, paths, brain_dir, home, extra, fires) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, _twins(extra))
    go(engine, paths, v, home)
    subject = f"pair:repos/{R}/gotchas/one|repos/{R}/gotchas/two"
    assert (("B7", subject) in cases(engine)) is fires
    assert all(s.count("three") == 0 for _k, s in cases(engine))


# ---- B1: fix the cause, and B11 --------------------------------------------------------------------------------


NOTE = f"repos/{R}/gotchas/pythonpath"
TITLE = "PYTHONPATH replaces the plugin path"


def restate(vault: Vault, paths: RuntimePaths, n: int) -> None:
    for i in range(n):
        mkrun(paths, 100 + i)
        learning_gate.log_event(vault, "restated", R, TITLE, NOW - timedelta(days=1, minutes=i), note=NOTE, run=f"{100 + i}/1")


@pytest.mark.parametrize("n,fires", [(3, True), (2, False)])
def test_b1_a_note_restated_3_times_in_30_days(engine, paths, brain_dir, home, n, fires) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {NOTE: ({"title": TITLE, "updated": "2026-11-01"}, f"# {TITLE}\n\nUse `PYTHONPATH=tests:$PYTHONPATH`.")})
    restate(v, paths, n)
    go(engine, paths, v, home)
    assert (("B1", NOTE) in cases(engine)) is fires


def test_b1_a_note_with_a_relearning_item_gets_no_second_item(engine, paths, brain_dir, home) -> None:
    from mifal.runtime import brain_recurring

    v = Vault(brain_dir).ensure()
    put_notes(v, {NOTE: ({"title": TITLE, "updated": "2026-11-01"}, f"# {TITLE}\n\nUse `PYTHONPATH=tests:$PYTHONPATH`.")})
    restate(v, paths, 3)
    (r,) = brain_recurring.recurring(v, R, NOW)
    problem = detect.Problem(key=r.key, kind=track.KIND, ticket=None, summary=f"Agents keep re-learning {TITLE}")
    store.upsert_problem(engine, problem, NOW)
    go(engine, paths, v, home)
    go(engine, paths, v, home)
    assert cases(engine) == set()
    with Session(engine) as s:
        assert s.exec(select(ChallengeRow)).all() == []


def _occur(engine, paths, ticket: int, seq: int, text: str) -> str:
    mkrun(paths, ticket, seq)
    rec = env_problems.record(
        engine, target="test", cause="env", error_text=text, ticket=ticket, run_seq=seq, step_id="03-tests",
        repair="", diagnosis="", now=NOW - timedelta(days=2),
    )
    return rec.signature


ENV_ERR = "ModuleNotFoundError: No module named 'mifal_agent_tests'"
ENV_NOTE = f"repos/{R}/gotchas/agent-plugin"


@pytest.mark.parametrize("n,fires", [(2, True), (1, False)])
def test_b1_an_environment_problem_logged_again(engine, paths, brain_dir, home, n, fires) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {ENV_NOTE: ({"kind": "environment", "updated": "2026-12-01"}, f"# Agent plugin\n\nIf you see:\n\n{ENV_ERR}\n\nkeep `tests` on PYTHONPATH.")})
    sig = None
    for i in range(n):
        sig = _occur(engine, paths, 200 + i, 1, ENV_ERR)
    env_problems.set_ticket(engine, sig, 77, NOW)
    go(engine, paths, v, home)
    assert (("B1", ENV_NOTE) in cases(engine)) is fires
    if fires:
        with Session(engine) as s:
            facts = " ".join(e["fact"] for c in s.exec(select(ChallengeCaseRow)).all() for e in json.loads(c.evidence_json))
        assert "#77" in facts


def test_b1_ignores_a_note_of_another_kind(engine, paths, brain_dir, home) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {ENV_NOTE: ({"kind": "decision", "updated": "2026-12-01"}, f"# Agent plugin\n\n{ENV_ERR}")})
    for i in range(3):
        _occur(engine, paths, 200 + i, 1, ENV_ERR)
    go(engine, paths, v, home)
    assert cases(engine) == set()


@pytest.mark.parametrize("kind,updated,fires", [
    ("flaky-test", "2026-12-20", True),
    ("environment", "2026-12-19", True),  # written in the last day
    ("test-howto", "2026-12-18", False),  # two days ago
    ("decision", "2026-12-20", False),  # a kind that needs approval
])
def test_b11_unapproved_note_merged_in_the_last_day(engine, paths, brain_dir, home, kind, updated, fires) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {ENV_NOTE: ({"kind": kind, "updated": updated}, "# A note\n\nSome words that stand alone here.")})
    go(engine, paths, v, home)
    assert (("B1", ENV_NOTE) in cases(engine)) is fires


def test_a_ruling_on_a_pattern_silences_the_rule(engine, paths, brain_dir, home) -> None:
    v = Vault(brain_dir).ensure()
    put_notes(v, {ENV_NOTE: ({"kind": "flaky-test", "updated": "2026-12-20"}, "# A note\n\nSome words that stand alone here.")})
    from mifal.db import RulingRow

    with Session(engine) as s:
        s.add(RulingRow(pattern_key=f"B1:{ENV_NOTE}", kind="B1", subject=ENV_NOTE, reason="leave it", created_at=NOW.isoformat()))
        s.commit()
    go(engine, paths, v, home)
    assert cases(engine) == set()


# ---- the measured slot (the gap) -------------------------------------------------------------------------------


class _Runtime(SimpleNamespace):
    maybe_brain = engine_mod.Runtime.maybe_brain


def _runtime(engine, paths: RuntimePaths, vault: Vault, tmp_path: Path, monkeypatch) -> tuple[_Runtime, list[tuple[str, str]]]:
    calls: list[tuple[str, str]] = []
    root = tmp_path / "rt"
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(librarian, "repo_name", lambda _env: R)
    monkeypatch.setattr(librarian, "vault_of", lambda _env: vault)
    monkeypatch.setattr(librarian, "schedule", lambda _env, repo, mode="ingest": calls.append((repo, mode)) or object())
    monkeypatch.setattr(engine_mod.repo_profile, "load_profile", lambda _p: RepoProfile(status="verified", base_branch="main"))
    env = SimpleNamespace(project=paths.project, engine=engine)
    rt = _Runtime(
        _external=None, _started=True, project=paths.project, engine=engine, paths=SimpleNamespace(root=root),
        _exec_env=lambda: env,
    )
    return rt, calls


def _seed_measured(paths: RuntimePaths) -> None:
    """Two failures with the note in the prompt, a day before the real now (the librarian trigger reads the real clock)."""
    at = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for i in (10, 11):
        seed_run(paths.root, str(i), at=at, coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)


def test_a_quiet_repo_queues_the_measured_note_on_its_own_daily_slot(
    engine, paths, vault, tmp_path, monkeypatch, home,
) -> None:
    import asyncio

    features.set_feature(home, ch.TOGGLE, "on", by="test")
    rt, calls = _runtime(engine, paths, vault, tmp_path, monkeypatch)
    _seed_measured(paths)
    with Session(engine) as s:  # the notes were already re-checked for evidence: nothing waits in the queue
        for nid in (WARNS, OTHER):
            s.add(BrainRecheck(note_id=nid, reason="no-evidence", queued_at=datetime.now(timezone.utc), done_at=datetime.now(timezone.utc)))
        s.commit()
    assert brain_recheck.open_note_ids(engine) == set()  # the old code never got to queue anything from here
    started = asyncio.run(rt.maybe_brain())
    with Session(engine) as s:
        rows = s.exec(select(BrainRecheck)).all()
    assert [(r.note_id, r.reason) for r in rows if r.done_at is None] == [(WARNS, "failure-with-note")]
    assert "recheck" in started and (R, "recheck") in calls  # the queued note starts the re-check pass
    asyncio.run(rt.maybe_brain())
    with Session(engine) as s:
        assert len([r for r in s.exec(select(BrainRecheck)).all() if r.done_at is None]) == 1  # one slot a day


def test_the_challenger_pass_runs_once_a_day_and_only_when_on(
    engine, paths, vault, tmp_path, monkeypatch, home,
) -> None:
    import asyncio

    rt, _calls = _runtime(engine, paths, vault, tmp_path, monkeypatch)
    seen: list[str] = []
    monkeypatch.setattr(cb, "run", lambda *a, **k: seen.append("run") or [])
    features.set_feature(home, ch.TOGGLE, "off", by="test")
    asyncio.run(rt.maybe_brain())
    assert seen == []  # off: nothing runs
    features.set_feature(home, ch.TOGGLE, "on", by="test")
    asyncio.run(rt.maybe_brain())
    asyncio.run(rt.maybe_brain())
    assert seen == ["run"]


def test_the_measured_slot_is_off_with_the_toggle_off(engine, paths, vault, tmp_path, monkeypatch, home) -> None:
    import asyncio

    features.set_feature(home, ch.TOGGLE, "off", by="test")
    rt, calls = _runtime(engine, paths, vault, tmp_path, monkeypatch)
    _seed_measured(paths)
    asyncio.run(rt.maybe_brain())
    with Session(engine) as s:
        assert [r for r in s.exec(select(BrainRecheck)).all() if r.reason == "failure-with-note"] == []


def test_a_failing_challenger_pass_does_not_stop_the_recheck(engine, paths, vault, tmp_path, monkeypatch, home) -> None:
    import asyncio

    features.set_feature(home, ch.TOGGLE, "on", by="test")
    rt, calls = _runtime(engine, paths, vault, tmp_path, monkeypatch)
    _seed_measured(paths)

    def boom(*_a, **_k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(cb, "run", boom)
    started = asyncio.run(rt.maybe_brain())
    assert "recheck" in started and (R, "recheck") in calls


def test_a_brain_pass_with_no_draft_steps_a_waiting_card_back_when_its_note_is_queued(engine, paths, vault, home) -> None:
    note = "repos/acme/app/gotchas/gone"
    with Session(engine) as s:
        s.add(ChallengeRow(
            target="brain", kind="B1", subject="gone", pattern_key="B1:gone", title="Why?", state="your_call", source="rule",
            proposal_kind="own_action", action="queue_rewrite", action_note=note, created_at=ago(days=1), updated_at=ago(days=1),
        ))
        s.add(BrainRecheck(note_id=note))
        s.commit()
    assert go(engine, paths, vault, home) == []
    with Session(engine) as s:
        assert s.exec(select(ChallengeRow)).one().state == "new"


# ---- checked again (#1447) -----------------------------------------------------------------------------------------


def _b3_card_on_two_rounds(engine, paths, home) -> int:
    """The card of the old rule: it rested on 2 fix rounds that had the note, and the rule is "not above the baseline"."""
    from mifal.runtime import challenger_recheck as rc  # noqa: F401

    for i in (10, 11):
        seed_run(paths.root, str(i), at=ago(days=1), coder_had=[OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    seed_run(paths.root, "13", at=ago(days=1), coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=True)
    cid = 0
    for i in (10, 11):
        d = cb._draft(  # noqa: SLF001
            "B3", WARNS, "Does it change anything?", "The failure was fixed in 0 of 2 fix rounds that had the note.",
            [cb._note(WARNS, "x"), cb._run(i, 1, "not fixed")], None, run_ref=f"{i}/1")  # noqa: SLF001
        d.source = "rule"
        d.proposal_kind, d.proposal_text, d.action, d.action_note = "own_action", "Queue it.", "queue_rewrite", WARNS
        res = ch.open_challenge(engine, paths, d, NOW, home=home, note_exists=lambda _n: True, force_card=True)
        cid = res.challenge_id
    return cid


def test_a_b3_card_on_two_fix_rounds_closes_with_its_sentence(engine, paths, vault, home) -> None:
    from mifal.runtime import challenger_recheck as rc

    cid = _b3_card_on_two_rounds(engine, paths, home)
    row = ch.get_challenge(engine, cid)
    assert row.source == "rule" and len(ch.cases_of(engine, cid)) == 2 and row.state == "your_call"
    res = rc.recheck_card(rc.Ctx(engine, paths, home, NOW, lambda: (vault, R)), cid)
    assert res.status == "closed" and "only 2 tries, too few to say" in res.why
    closed = ch.get_challenge(engine, cid)
    assert (closed.state, closed.outcome) == ("closed", "not_proven")


def test_a_measured_card_with_too_few_steps_stays(engine, paths, vault, home) -> None:
    from mifal.runtime import challenger_recheck as rc

    d = cb._draft(  # noqa: SLF001
        "B5", WARNS, "Should it go everywhere?", "The note was delivered in 50% of 6 steps in 7 days.", [cb._note(WARNS, "x")],  # noqa: SLF001
        {"proposal_kind": "own_action", "proposal_text": "Queue it.", "action": "queue_rewrite", "action_note": WARNS},
        run_ref=f"measure:B5:{WARNS}", measure={"share": 0.5})
    res = ch.open_measured(engine, paths, d, NOW, home=home, note_exists=lambda _n: True)
    assert res.outcome == "card"
    out = rc.recheck_card(rc.Ctx(engine, paths, home, NOW, lambda: (vault, R)), res.challenge_id)  # no step folders: 0 < 5 steps
    assert out.status == "same" and ch.get_challenge(engine, res.challenge_id).state != "closed"


def test_an_unreadable_index_or_no_repo_name_is_unknown(engine, paths, vault, home) -> None:
    from mifal.runtime import challenger_recheck as rc

    cid = _b3_card_on_two_rounds(engine, paths, home)
    assert rc.recheck_card(rc.Ctx(engine, paths, home, NOW, lambda: None), cid).status == "same"  # no repo name: unknown
    assert rc.recheck_card(rc.Ctx(engine, paths, home, NOW), cid).status == "same"  # no loader: unknown
