"""The bar by kind of learning, and the waiting window that counts runs (#1039, docs/brain.md §3)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_learning_gate import REPO, evidence_of, lr, run_of, vault  # noqa: F401  (vault: fixture)

from mifal import brain
from mifal.runtime import learning_gate, retro

T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _obs(title: str = "A fact", kind: str = "environment", **kw):
    return lr(title, trigger="observation", kind=kind, **kw)


def _finish_runs(vault: brain.Vault, n: int, repo: str = REPO) -> None:
    for i in range(n):
        learning_gate.count_run(vault, repo, f"filler/{learning_gate.run_count(vault, repo)}-{i}")


# ---- the bar by kind ----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["decision", "convention", "architecture"])
def test_a_decision_like_observation_qualifies_without_a_second_run(tmp_path: Path, vault: brain.Vault, kind: str) -> None:
    out = learning_gate.gate(vault, REPO, [_obs(kind=kind)], evidence_of(tmp_path, run_of(1)), now=T0)
    assert [(q.kind, q.runs, q.how) for q in out.qualified] == [(kind, 1, "kind_bar")]
    assert out.waiting == [] and learning_gate.open_candidates(vault) == []


@pytest.mark.parametrize("kind", ["environment", "test-howto", "flaky-test"])
def test_the_other_kinds_still_wait_for_a_second_run(tmp_path: Path, vault: brain.Vault, kind: str) -> None:
    out = learning_gate.gate(vault, REPO, [_obs(kind=kind)], evidence_of(tmp_path, run_of(1)), now=T0)
    assert out.qualified == [] and out.waiting == ["A fact"]
    (cand,) = learning_gate.open_candidates(vault)
    assert cand["runs_at_first_seen"] == 1


def test_a_decision_with_no_good_evidence_is_dropped(tmp_path: Path, vault: brain.Vault) -> None:
    out = learning_gate.gate(vault, REPO, [_obs(kind="decision", evidence=["01-tests"])], evidence_of(tmp_path, run_of(1)), now=T0)
    assert out.qualified == [] and out.dropped == ["A fact"]


def test_the_digest_says_how_a_learning_qualified() -> None:
    gated = learning_gate.Gated(qualified=[
        learning_gate.Qualified(_obs(kind="decision"), ["x:1"], 1, "observation", "decision", "kind_bar"),
        learning_gate.Qualified(_obs("B", kind="decision"), ["x:1"], 1, "observation", "decision", "new_bar"),
    ])
    text = "\n".join(retro._gated_parts(gated))
    assert "Qualified by the kind of learning" in text and "Qualified by the new bar" in text


# ---- the window counts runs ---------------------------------------------------------------------------


def _waiting(tmp_path: Path, vault: brain.Vault) -> dict:
    learning_gate.gate(vault, REPO, [_obs()], evidence_of(tmp_path, run_of(1)), now=T0)
    (cand,) = learning_gate.open_candidates(vault)
    return cand


@pytest.mark.parametrize(("days", "runs", "gone"), [
    (31, 5, False),  # days alone are not enough
    (5, 25, False),  # runs alone are not enough
    (31, 20, True),
    (30, 20, False),  # exactly 30 days is not "more than"
    (181, 0, True),  # the hard cap
    (179, 0, False),
])
def test_expiry_needs_days_and_runs_with_a_hard_cap(tmp_path: Path, vault: brain.Vault, days: int, runs: int, gone: bool) -> None:
    cand = _waiting(tmp_path, vault)
    _finish_runs(vault, runs)
    now = T0 + timedelta(days=days)
    assert bool(learning_gate.expired_candidates(vault, REPO, now=now)) is gone
    assert [c["id"] for c in learning_gate.expire(vault, now=now, repo=REPO)] == ([cand["id"]] if gone else [])
    assert learning_gate.stats(vault, REPO, now=now).expired == int(gone)


def test_the_same_run_twice_counts_once(vault: brain.Vault) -> None:
    assert learning_gate.count_run(vault, REPO, "9/1") == 1
    assert learning_gate.count_run(vault, REPO, "9/1") == 1
    assert learning_gate.count_run(vault, REPO, "9/2") == 2
    assert learning_gate.run_count(vault, "other/repo") == 0


def test_the_gate_counts_its_run_and_runs_left_shows_it(tmp_path: Path, vault: brain.Vault) -> None:
    cand = _waiting(tmp_path, vault)
    assert learning_gate.runs_left(cand, vault) == learning_gate.EXPIRE_RUNS
    learning_gate.gate(vault, REPO, [], evidence_of(tmp_path, run_of(2)), now=T0)
    learning_gate.gate(vault, REPO, [], evidence_of(tmp_path, run_of(2)), now=T0)  # a retro retry
    assert learning_gate.runs_left(cand, vault) == learning_gate.EXPIRE_RUNS - 1


def test_an_old_candidate_starts_its_run_clock_at_upgrade(tmp_path: Path, vault: brain.Vault) -> None:
    cand = _waiting(tmp_path, vault)
    old = {k: v for k, v in cand.items() if k != "runs_at_first_seen"}
    learning_gate._save_candidates(vault, [old])  # noqa: SLF001
    _finish_runs(vault, 50)
    late = T0 + timedelta(days=60)
    assert learning_gate.expired_candidates(vault, REPO, now=late) == []  # no clock yet: not expired at once
    assert learning_gate.expire(vault, now=late, repo=REPO) == []
    (started,) = learning_gate.open_candidates(vault)
    assert started["runs_at_first_seen"] == learning_gate.run_count(vault, REPO) and learning_gate.runs_left(started, vault) == learning_gate.EXPIRE_RUNS
    _finish_runs(vault, learning_gate.EXPIRE_RUNS)
    assert len(learning_gate.expire(vault, now=late, repo=REPO)) == 1


def test_a_quiet_repo_keeps_its_candidates(tmp_path: Path, vault: brain.Vault) -> None:
    _waiting(tmp_path, vault)
    out = learning_gate.gate(vault, REPO, [], evidence_of(tmp_path, run_of(2)), now=T0 + timedelta(days=100))
    assert out.expired == [] and len(learning_gate.open_candidates(vault)) == 1


def test_expiring_needs_the_runs_to_be_through(tmp_path: Path, vault: brain.Vault) -> None:
    _waiting(tmp_path, vault)
    near = T0 + timedelta(days=25)
    assert learning_gate.expiring(vault, REPO, now=near) == []
    _finish_runs(vault, learning_gate.EXPIRE_RUNS)
    assert len(learning_gate.expiring(vault, REPO, now=near)) == 1
    assert learning_gate.stats(vault, REPO, now=near).expiring_this_week == 1


def _before_the_pass(vault: brain.Vault) -> None:
    """The state of an upgrade: the candidates exist and the one-time pass has not run yet."""
    (vault.path / "raw" / learning_gate.BAR_MARKER).unlink(missing_ok=True)


# ---- the one-time pass --------------------------------------------------------------------------------


def test_requalify_open_moves_only_the_kinds_that_no_longer_wait_and_runs_once(tmp_path: Path, vault: brain.Vault) -> None:
    ev = evidence_of(tmp_path, run_of(1))
    learning_gate.gate(vault, REPO, [_obs("Env", kind="environment")], ev, now=T0)
    # candidates stored by the old gate: a decision with a kind, and one from before the kinds
    items = learning_gate.load_candidates(vault)
    base = items[0]
    old = [
        {**base, "id": "c-aaaaaaaa", "title": "Admin routes return 404", "kind": "decision"},
        {**{k: v for k, v in base.items() if k != "kind"}, "id": "c-bbbbbbbb", "title": "No kind"},
    ]
    learning_gate._save_candidates(vault, [*items, *old])  # noqa: SLF001
    _before_the_pass(vault)
    moved = learning_gate.requalify_open(vault, REPO, now=T0 + timedelta(days=3))
    assert [(q.learning.title, q.how, q.kind) for q in moved] == [("Admin routes return 404", "new_bar", "decision")]
    assert sorted(c["title"] for c in learning_gate.open_candidates(vault)) == ["Env", "No kind"]
    assert learning_gate.requalify_open(vault, REPO) == []  # once
    stats = learning_gate.stats(vault, REPO, now=T0 + timedelta(days=3))
    assert stats.by_kind["30"]["decision"].confirmed == 1


def test_the_gate_lists_the_moved_candidates_in_the_digest(tmp_path: Path, vault: brain.Vault) -> None:
    learning_gate.gate(vault, REPO, [_obs("Env")], evidence_of(tmp_path, run_of(1)), now=T0)
    (base,) = learning_gate.open_candidates(vault)
    learning_gate._save_candidates(vault, [base, {**base, "id": "c-aaaaaaaa", "title": "Old decision", "kind": "convention"}])  # noqa: SLF001
    _before_the_pass(vault)
    out = learning_gate.gate(vault, REPO, [], evidence_of(tmp_path, run_of(2)), now=T0 + timedelta(days=1))
    assert [(q.learning.title, q.how) for q in out.qualified] == [("Old decision", "new_bar")]
    assert "Qualified by the new bar" in "\n".join(retro._gated_parts(out))


# ---- the scores per kind ------------------------------------------------------------------------------


def test_scores_per_kind_hide_the_rate_below_five_candidates(tmp_path: Path, vault: brain.Vault) -> None:
    # six unrelated candidates, written as the gate stores them (the gate itself would match words and the shared command)
    learning_gate.gate(vault, REPO, [_obs("Env 0", kind="environment")], evidence_of(tmp_path, run_of(1)), now=T0)
    (base,) = learning_gate.open_candidates(vault)
    more = [{**base, "id": f"c-0000000{i}", "title": f"Env {i}", "kind": "environment"} for i in range(1, 5)]
    more.append({**base, "id": "c-0000000f", "title": "Flaky one", "kind": "flaky-test"})
    learning_gate._save_candidates(vault, [base, *more])  # noqa: SLF001
    for c in more:
        learning_gate.log_event(vault, "proposed", REPO, c["title"], T0, learning_kind=c["kind"])
        learning_gate.log_event(vault, "candidate", REPO, c["title"], T0, learning_kind=c["kind"])
    # two environment candidates are confirmed 2 and 4 days later by a second run
    for days, i in ((2, 0), (4, 1)):
        (c,) = [c for c in learning_gate.open_candidates(vault) if c["title"] == f"Env {i}"]
        learning_gate.gate(vault, REPO, [_obs(f"Env {i} again", kind="environment", same_as=c["id"])],
                           evidence_of(tmp_path, run_of(20 + i)), now=T0 + timedelta(days=days))
    now = T0 + timedelta(days=5)
    by_kind = learning_gate.stats(vault, REPO, now=now).by_kind
    env = by_kind["30"]["environment"]
    assert (env.candidates, env.confirmed, env.expired) == (5, 2, 0)
    assert env.rate == 1.0 and env.median_days_to_confirm == 3.0
    flaky = by_kind["30"]["flaky-test"]
    assert flaky.candidates == 1 and flaky.rate is None  # below 5 candidates: counts only
    assert "90" in by_kind
    line = learning_gate.rates_line(vault, REPO, now=now)
    assert "environment 2/2 confirmed" in line and "flaky-test 1 candidates" in line


def test_old_events_without_a_kind_count_as_unknown(vault: brain.Vault) -> None:
    learning_gate.log_event(vault, "proposed", REPO, "old", T0)
    assert learning_gate.stats(vault, REPO, now=T0).by_kind["30"]["unknown"].proposed == 1
    assert learning_gate.rates_line(vault, REPO, now=T0) == ""
