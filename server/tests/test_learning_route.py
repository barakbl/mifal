"""Where a learning goes when it is not a note (#1041, docs/brain.md, "Routing"): the cases of the 18 Dec 2026 review of
the "Seen once" list. A fake clock, a scratch vault and registry, no agent."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from test_learning_gate import CMD, REPO, evidence_of, lr, vault  # noqa: F401  (fixture)

from mifal import flaky
from mifal.db import create_tables, make_engine
from mifal.runtime import learning_gate, learning_route, retro

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
NODE = "tests/test_review_wait.py::test_a_wait_past_its_limit_is_reported"


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "db.sqlite")
    create_tables(e)
    return e


def gate(vault, tmp_path, learnings, engine=None, ev=None):
    return learning_gate.gate(vault, REPO, learnings, ev or evidence_of(tmp_path), now=NOW, engine=engine)


def events(vault, kind="dropped"):
    import json

    path = vault.path / "raw" / learning_gate.EVENTS
    return [e for e in map(json.loads, path.read_text().splitlines()) if e["kind"] == kind]


@pytest.mark.parametrize("title", [
    "test_review_stagger.py takes about 54 s",
    "test_base_compare + test_phase6_runtime take about 2 minutes",
])
def test_a_duration_is_dropped_with_its_reason(vault, tmp_path, title):
    out = gate(vault, tmp_path, [lr(title, kind="test-howto", evidence=[CMD])])
    assert out.dropped == [title] and not out.qualified and not out.waiting
    assert [r.reason for r in out.dropped_why[title]] == ["duration"]
    assert events(vault)[-1]["reasons"] == ["duration"]
    assert "machine and the load" in retro._dropped_line(out, title)
    assert learning_gate.stats(vault, REPO, now=NOW).dropped_by_reason == {"duration": 1}


def test_a_fact_that_only_mentions_a_number_is_kept(vault, tmp_path):
    out = gate(vault, tmp_path, [lr("Retries are capped", kind="decision", evidence=[CMD],
                                    body_md="The runner retries 3 times, then fails.")])
    assert [q.learning.title for q in out.qualified] == ["Retries are capped"]


def test_a_known_flaky_test_goes_to_the_registry_row(vault, tmp_path, engine):
    flaky.record_flake(engine, NODE, pr=7, head="a1", run_url="", source="check", now=NOW, excerpt="boom")
    title = "test_a_wait_past_its_limit_... flakes"
    out = gate(vault, tmp_path, [lr(title, kind="flaky-test", evidence=[CMD], body_md="Fails when the box is busy.")], engine)
    assert out.dropped == [title] and not out.waiting and not out.qualified
    assert [r.reason for r in out.dropped_why[title]] == ["flaky_registry"]
    row = flaky.get(engine, NODE)
    assert row.count == 1  # a note moves no count
    assert any("Fails when the box is busy." in n for n in flaky.agent_notes(row))
    assert "What agents noted" in flaky.fix_ticket_body(row)
    assert "registry already knows" in retro._dropped_line(out, title)
    # the same text twice is kept once
    assert flaky.add_text(engine, NODE, f"{title}: Fails when the box is busy.") is False


def test_an_unknown_flaky_test_stays_a_candidate_with_its_id_in_the_body(vault, tmp_path, engine):
    flaky.record_flake(engine, "tests/test_other.py::test_other", pr=7, head="a1", run_url="", source="check", now=NOW)
    out = gate(vault, tmp_path, [lr("tests/test_stacked_runs.py::test_rebase can time out", kind="flaky-test",
                                    trigger="observation", evidence=[CMD],
                                    body_md="It times out in the full suite.")], engine)
    assert out.waiting == ["tests/test_stacked_runs.py::test_rebase can time out"] and not out.dropped
    cand = learning_gate.load_candidates(vault)[0]
    assert "Test: `tests/test_stacked_runs.py::test_rebase`" in cand["body_md"]


def test_a_flaky_test_is_not_looked_up_without_a_registry(vault, tmp_path):
    out = gate(vault, tmp_path, [lr("test_x flakes", kind="flaky-test", trigger="observation", evidence=[CMD])])
    assert out.waiting == ["test_x flakes"]


def test_an_error_the_tool_names_is_dropped(vault, tmp_path):
    ev = evidence_of(tmp_path)
    (ev.run_dir / "steps" / "01-tests" / "stdout.log").write_text("app.py:3:1: F821 Undefined name `progress`\n")
    title = "Import `progress` explicitly"
    out = gate(vault, tmp_path, [lr(title, kind="convention", evidence=[CMD], body_md="ruff F821 flagged a missing import.")], ev=ev)
    assert [r.reason for r in out.dropped_why[title]] == ["tool_explains"]
    assert "tool's own output" in retro._dropped_line(out, title)


def test_without_the_code_in_the_failing_output_the_learning_is_kept(vault, tmp_path):
    ev = evidence_of(tmp_path)
    (ev.run_dir / "steps" / "01-tests" / "stdout.log").write_text("3 failed\n")
    out = gate(vault, tmp_path, [lr("Import `progress` explicitly", kind="convention", evidence=[CMD],
                                    body_md="ruff F821 flagged a missing import.")], ev=ev)
    assert [q.learning.title for q in out.qualified] == ["Import `progress` explicitly"]


def test_the_digest_lists_the_reason(vault, tmp_path):
    out = gate(vault, tmp_path, [lr("a takes about 5 min", kind="test-howto", evidence=[CMD])])
    assert retro._dropped_listing(out, "a takes about 5 min").startswith("\n- dropped: a duration changes")


def test_the_retro_prompt_says_the_same():
    assert "Do not propose" in retro.SYSTEM_PROMPT and "takes" in retro.SYSTEM_PROMPT
    assert set(learning_route.REASONS) <= set(learning_gate.REASONS)


def test_add_text_redacts_a_secret_before_it_is_kept(engine):
    flaky.record_flake(engine, NODE, pr=7, head="a1", run_url="", source="check", now=NOW, excerpt="boom")
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    assert flaky.add_text(engine, NODE, f"flaky, log shows token {secret}")
    from sqlmodel import Session

    from mifal.db import FlakyTest

    with Session(engine) as s:
        row = s.get(FlakyTest, NODE)
    assert secret not in "".join(flaky.agent_notes(row))
    assert secret not in flaky.fix_ticket_body(row)
