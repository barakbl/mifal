"""Issue #1192: measure whether brain notes help, and act on it (docs/brain.md §12). Agents are never run."""

from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from brain_impact_helpers import ALPHA_FAIL, BASE, OTHER, UNWARNED_FAIL, WARNS, R, make_vault, seed_run
from sqlmodel import Session, SQLModel, select

from mifal import brain_index, brain_pack
from mifal.brain import Vault
from mifal.db import REPO_TABLES, BrainNoteUse, BrainRecheck, make_engine
from mifal.runtime import brain_impact

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def ago(**kw: float) -> str:
    return (NOW - timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return make_vault(brain_dir)


@pytest.fixture
def engine(tmp_path: Path):
    e = make_engine(tmp_path / "db.sqlite")
    SQLModel.metadata.create_all(e, tables=REPO_TABLES)
    return e


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "runtime"


def _by_check(events: list[brain_impact.FailureEvent]) -> dict[str, brain_impact.FailureEvent]:
    out: dict[str, brain_impact.FailureEvent] = {}
    for e in events:
        out.setdefault(e.ticket, e)  # the first failed check of a run
    return out


def test_with_it_missed_and_fixed_after(vault: Vault, root: Path) -> None:
    seed_run(root, "10", at=ago(days=1), coder_had=[WARNS], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=True)
    seed_run(root, "11", at=ago(days=1), coder_had=[WARNS], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=False)
    seed_run(root, "12", at=ago(days=1), coder_had=[], fix_had=[OTHER], fail_text=ALPHA_FAIL, retry_passes=True)
    seed_run(root, "13", at=ago(days=1), coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=True)
    seed_run(root, "14", at=ago(days=1), coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=False)
    events = brain_impact.scan(root, vault, R)
    by = _by_check(events)
    assert by["10"].warned == [WARNS] and by["10"].with_note == [WARNS] and by["10"].missed == []
    assert by["11"].with_note == [WARNS]
    assert by["12"].missed == [WARNS] and by["12"].with_note == []
    assert by["13"].warned == []

    rows, baseline = brain_impact.impact(events, {}, NOW)
    row = {r["id"]: r for r in rows}[WARNS]
    assert (row["with_note"], row["missed"]) == (2, 1)
    # fixed after: only fix rounds whose Coder had the note: run 10 passed, run 11 did not; run 12's did not have it
    assert row["fixed_after"] == {"n": 1, "m": 2}
    assert "failure_with_it" in row["flags"] and "missed" in row["flags"]
    assert baseline == {"fixed": 1, "total": 2}  # the unwarned failures: 13 fixed, 14 not


def test_the_note_that_names_nothing_is_never_warned(vault: Vault, root: Path) -> None:
    seed_run(root, "10", at=ago(days=1), coder_had=[OTHER], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    (event,) = brain_impact.scan(root, vault, R)
    assert OTHER not in event.warned and event.fixed is None and event.fix_step is None


def test_a_missing_brain_json_means_the_note_was_not_delivered(vault: Vault, root: Path) -> None:
    run = seed_run(root, "10", at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    (run / "steps" / "01-coder" / "brain.json").unlink()
    brain_impact._CACHE.clear()  # noqa: SLF001
    (event,) = brain_impact.scan(root, vault, R)
    assert event.missed == [WARNS] and event.with_note == []


def test_the_warning_uses_the_pack_matcher(vault: Vault, root: Path) -> None:
    seed_run(root, "10", at=ago(days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    (event,) = brain_impact.scan(root, vault, R)
    body = next(n["body"] for n in brain_index.pack_candidates(vault, R) if n["id"] == WARNS)
    assert brain_pack.failure_match(body, event.tests, event.lines) and event.tests == ["test_alpha"]


def test_summary_of_the_last_seven_days(vault: Vault, root: Path) -> None:
    seed_run(
        root, "10", at=ago(days=1), coder_had=[WARNS, OTHER], fix_had=[WARNS], fail_text=ALPHA_FAIL, retry_passes=True,
        reasons={WARNS: "failure", OTHER: "filler"},
    )
    seed_run(root, "11", at=ago(days=2), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    events = brain_impact.scan(root, vault, R)
    # the step folders were just written: their mtime is real time, so the window ends at the real now
    s = brain_impact.summary(root, vault, R, events, datetime.now(timezone.utc))
    assert s["steps"] == 3 and s["avg_brain_bytes"] == 1000
    assert s["filler_share"] == pytest.approx(1 / 3, abs=0.001)  # one filler of 3 reasoned notes (the fix Coder's has "paths")


def test_summary_counts_failures_in_the_window_only(vault: Vault, root: Path) -> None:
    seed_run(root, "10", at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "11", at=ago(days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "12", at=ago(days=20), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    s = brain_impact.summary(root, vault, R, brain_impact.scan(root, vault, R), NOW)
    assert (s["warned"], s["with_note"], s["missed"]) == (2, 1, 1)


def test_flags() -> None:
    row = {"delivered": 5, "relevant": 0, "with_note": 0, "missed": 0}
    assert brain_impact.flags(row) == ["only_filler"]
    row = {"delivered": 5, "relevant": 2, "with_note": 1, "missed": 1}
    assert brain_impact.flags(row, True) == ["failure_with_it", "missed", "code_changed"]
    assert brain_impact.flags({"delivered": 0, "relevant": 0, "with_note": 0, "missed": 0}) == []
    assert brain_impact.code_changed_ids([f"{WARNS}.md cites missing code: x.py", "other problem"]) == {WARNS}


# ---- the filler rule ----------------------------------------------------------------------------------


def _relevant(engine, note: str, when: datetime) -> None:
    with Session(engine) as s:
        s.add(BrainNoteUse(note_id=note, delivered=3, relevant=1, last_delivered=when, last_relevant=when))
        s.commit()


def test_an_old_note_with_no_relevant_delivery_for_30_days_stops_being_filler(brain_dir: Path, engine) -> None:
    vault = make_vault(brain_dir, updated="2026-10-01")
    _relevant(engine, WARNS, NOW - timedelta(days=10))  # relevant 10 days ago: stays
    off = brain_impact.filler_off(engine, vault, R, NOW)
    assert WARNS not in off and OTHER in off
    assert off[OTHER].date().isoformat() == "2026-10-31"
    assert brain_impact.filler_off_set(engine, vault, R, NOW) == {OTHER}


def test_a_note_younger_than_30_days_is_never_switched_off(brain_dir: Path, engine) -> None:
    vault = make_vault(brain_dir, updated="2026-12-01")
    assert brain_impact.filler_off(engine, vault, R, NOW) == {}


def test_30_days_after_the_last_relevant_delivery_not_before(brain_dir: Path, engine) -> None:
    vault = make_vault(brain_dir, updated="2026-10-01")
    _relevant(engine, WARNS, NOW - timedelta(days=29))
    assert WARNS not in brain_impact.filler_off(engine, vault, R, NOW)
    assert WARNS in brain_impact.filler_off(engine, vault, R, NOW + timedelta(days=2))


def test_a_switched_off_note_is_chosen_by_failure_or_files_but_not_as_filler(brain_dir: Path, engine) -> None:
    vault = make_vault(brain_dir, updated="2026-10-01")
    off = brain_impact.filler_off_set(engine, vault, R, NOW)
    assert off == {WARNS, OTHER}
    assert brain_pack.select(vault, R, "coder", ["web/a.ts"], "", filler_off=off).ids == []
    by_failure = brain_pack.select(vault, R, "coder", [], "", failure_text=ALPHA_FAIL, filler_off=off)
    assert by_failure.reasons == {WARNS: "failure"}


def test_the_owner_switch_restores_filler_use(brain_dir: Path, engine) -> None:
    vault = make_vault(brain_dir, updated="2026-10-01")
    brain_impact.turn_filler_on(engine, OTHER, NOW)
    off = brain_impact.filler_off_set(engine, vault, R, NOW)
    assert OTHER not in off and WARNS in off
    assert OTHER in brain_pack.select(vault, R, "coder", [], "", filler_off=off).ids
    assert OTHER in brain_impact.filler_off_set(engine, vault, R, NOW + timedelta(days=31))  # the 30 days count again


# ---- the librarian triggers ---------------------------------------------------------------------------


def _head(vault: Vault) -> str:
    return subprocess.run(["git", "-C", str(vault.path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout


def _queued(engine) -> list[BrainRecheck]:
    with Session(engine) as s:
        return list(s.exec(select(BrainRecheck).order_by(BrainRecheck.id)).all())


def test_two_failures_with_the_note_queue_it_with_the_evidence(vault: Vault, root: Path, engine) -> None:
    for n in ("10", "11"):
        seed_run(root, n, at=ago(days=2), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    head, files = _head(vault), sorted(p.name for p in vault.path.rglob("*.md"))
    events = brain_impact.scan(root, vault, R)
    assert brain_impact.queue_actions(engine, vault, R, events, NOW) == [(WARNS, "failure-with-note")]
    (row,) = _queued(engine)
    assert row.note_id == WARNS and row.reason == "failure-with-note" and row.done_at is None
    text = brain_impact.evidence_text(row.reason, row.evidence)
    assert "test_alpha" in text and "#10/1" in text and "#11/1" in text and "02-tests" in text
    assert brain_impact.queue_actions(engine, vault, R, events, NOW) == []  # not twice
    assert len(_queued(engine)) == 1
    assert _head(vault) == head and sorted(p.name for p in vault.path.rglob("*.md")) == files  # no note edited


def test_two_missed_deliveries_queue_the_note(vault: Vault, root: Path, engine) -> None:
    for n in ("10", "11"):
        seed_run(root, n, at=ago(days=2), coder_had=[OTHER], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    assert brain_impact.queue_actions(engine, vault, R, brain_impact.scan(root, vault, R), NOW) == [(WARNS, "missed-delivery")]
    assert "missed" in brain_impact.evidence_text("missed-delivery", _queued(engine)[0].evidence).lower()


def test_one_failure_or_old_failures_queue_nothing(vault: Vault, root: Path, engine) -> None:
    seed_run(root, "10", at=ago(days=2), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "11", at=ago(days=40), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    assert brain_impact.queue_actions(engine, vault, R, brain_impact.scan(root, vault, R), NOW) == []
    assert _queued(engine) == []


def test_the_librarian_brief_carries_the_evidence(vault: Vault, root: Path, engine) -> None:
    from mifal import brain_recheck

    for n in ("10", "11"):
        seed_run(root, n, at=ago(days=2), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    brain_impact.queue_actions(engine, vault, R, brain_impact.scan(root, vault, R), NOW)
    (due,) = brain_recheck.due(engine)
    assert due.reasons == ["failure-with-note"] and "failure-with-note" in due.evidence


# ---- the daily ------------------------------------------------------------------------------------------


def test_daily_numbers_count_the_window_and_are_zero_without_failures(vault: Vault, root: Path, engine) -> None:
    seed_run(root, "10", at=ago(days=1), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "11", at=ago(days=1), coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    events = brain_impact.scan(root, vault, R)
    got = brain_impact.daily_numbers(events, engine, vault, R, NOW - timedelta(days=2), NOW)
    assert got == {"warned": 2, "missed": 1, "flagged": 0}
    quiet = brain_impact.daily_numbers(events, engine, vault, R, NOW - timedelta(days=30), NOW - timedelta(days=10))
    assert quiet == {"warned": 0, "missed": 0, "flagged": 0}


def test_a_note_flagged_in_the_window_counts(vault: Vault, root: Path, engine) -> None:
    for n in ("10", "11"):
        seed_run(root, n, at=ago(days=2), coder_had=[WARNS], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    events = brain_impact.scan(root, vault, R)
    brain_impact.queue_actions(engine, vault, R, events, NOW - timedelta(hours=1))
    assert brain_impact.daily_numbers(events, engine, vault, R, NOW - timedelta(days=1), NOW)["flagged"] == 1
    assert brain_impact.daily_numbers([], engine, vault, R, NOW - timedelta(days=1), NOW) == {"warned": 0, "missed": 0, "flagged": 1}


def _stamp(run: Path, when: datetime, *, reasons: bool) -> None:
    import json
    import os

    for p in run.glob("steps/*/brain.json"):
        data = json.loads(p.read_text(encoding="utf-8"))
        if not reasons:
            data.pop("reasons", None)
        p.write_text(json.dumps(data), encoding="utf-8")
        os.utime(p, (when.timestamp(), when.timestamp()))


def test_the_filler_clock_starts_with_the_first_recorded_reason(brain_dir: Path, engine, root: Path) -> None:
    vault = make_vault(brain_dir, updated="2026-08-01")  # older than 60 days, only reason-less history
    old = seed_run(root, "10", at=ago(days=50), coder_had=[OTHER], fix_had=None, fail_text=UNWARNED_FAIL, retry_passes=None)
    _stamp(old, NOW - timedelta(days=50), reasons=False)
    # no step has recorded a reason yet: nothing is switched off
    assert brain_impact.filler_off(engine, vault, R, NOW, runtime_root=root) == {}
    first = seed_run(root, "11", at=ago(days=10), coder_had=[OTHER], fix_had=None, fail_text=UNWARNED_FAIL, retry_passes=None)
    _stamp(first, NOW - timedelta(days=10), reasons=True)
    brain_impact._MEASURED.clear()  # noqa: SLF001
    assert OTHER not in brain_impact.filler_off(engine, vault, R, NOW, runtime_root=root)
    off = brain_impact.filler_off(engine, vault, R, NOW + timedelta(days=21), runtime_root=root)
    assert OTHER in off
    assert off[OTHER] == NOW - timedelta(days=10) + timedelta(days=30)
