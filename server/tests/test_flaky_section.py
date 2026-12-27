"""#1518: the "Flaky tests: rules and recent causes" section of the Coder and the code reviewer, and the `Flaky cause:` line
of a flaky-fix Coder that ends in the registry when its PR merges."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from engine_stubs import Harness
from test_runner_brief import _site_change_ctx, make_ctx

from mifal import flaky
from mifal.config import Project
from mifal.db import REPO_TABLES, create_tables, ensure_columns, make_engine
from mifal.profile import save_profile
from mifal.runtime import flaky_section
from mifal.runtime.brief import BriefContext, build_brief
from mifal.runtime.ports import GhIssueDetail
from mifal.schemas import RepoProfile, VerifiedCommand
from mifal.schemas.coverage import PartCommand

T0 = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
TID = "tests/t.py::t"
CAUSE = "Two runs raced to the same step and the test expected the first one to win."


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "db.sqlite")
    create_tables(e)
    return e


def causes(n: int, size: int = 30, name: str = "tests/test_file.py::test_") -> list[tuple[str, str]]:
    return [(f"{name}{i}", f"cause {i} " + "x" * size) for i in range(n)]


def give_profile(project: Project) -> None:
    cmd = VerifiedCommand(kind="test", command="pytest -q")
    save_profile(project, RepoProfile(status="verified", commands={"test": cmd}))


def store(engine, test_id: str, cause: str, days: int) -> None:
    """A fixed flaky test with a stored cause, `days` after T0."""
    flaky.record_flake(engine, test_id, pr=1, head="a", run_url="", source="retry", now=T0)
    flaky.set_fix_ticket(engine, test_id, 100 + days)
    flaky.set_fix_proof(engine, [test_id], True)
    flaky.mark_fixed(engine, 100 + days, cause=lambda: cause, now=T0 + timedelta(days=days))


# ---- the text -------------------------------------------------------------------------------------------------------


def test_no_cause_gives_the_rules_only():
    text = flaky_section.render([])
    assert text.startswith(flaky_section.TITLE)
    assert "win over an older note" in text
    assert text.count("\n- ") == 6 and len(text) <= 1000
    assert "Causes of the last" not in text


def test_five_causes_all_show_newest_first():
    text = flaky_section.render(causes(5))
    positions = [text.index(f"test_{i}`") for i in range(5)]
    assert positions == sorted(positions) and "Causes of the last flaky tests" in text
    assert text.count("\n- ") == 6 + 5 and len(text) <= flaky_section.MAX_CHARS


def test_seven_causes_show_the_newest_five():
    text = flaky_section.render(causes(7))
    assert "test_4`" in text and "test_5`" not in text and "test_6`" not in text


def test_the_text_never_goes_over_the_cap_and_all_five_still_show():
    long_id = "server/tests/" + "very_long_directory_name/" * 6 + "test_file.py::test_" + "n" * 100
    full = [(f"{long_id}{i}", f"cause {i} " + "y" * flaky.CAUSE_CAP) for i in range(5)]
    text = flaky_section.render(full)
    assert len(text) <= flaky_section.MAX_CHARS
    assert all(f"cause {i} " in text for i in range(5)) and "…" in text


def test_the_test_name_is_the_part_after_the_last_separator():
    assert flaky_section.test_name("tests/a.py::TestX::test_y") == "test_y"
    assert flaky_section.test_name("src/a.test.ts > panel > shows the cause") == "shows the cause"
    assert len(flaky_section.test_name("t::" + "z" * 200)) == flaky_section.NAME_CAP


# ---- for_repo ---------------------------------------------------------------------------------------------------------


def test_a_repo_without_a_profile_or_a_test_command_gets_no_section(project: Project, engine):
    assert flaky_section.for_repo(project, engine) == ""
    save_profile(project, RepoProfile(status="verified"))
    assert flaky_section.for_repo(project, engine) == ""


def test_a_repo_with_a_test_command_gets_the_rules_and_its_stored_causes(project: Project, engine):
    give_profile(project)
    assert flaky_section.for_repo(project, engine) == flaky_section.render([])
    store(engine, "tests/a.py::test_old", "Old cause.", 1)
    store(engine, "tests/a.py::test_new", CAUSE, 3)
    text = flaky_section.for_repo(project, engine)
    assert text.index("test_new`") < text.index("test_old`") and CAUSE in text


def test_a_part_with_a_test_command_counts(project: Project, engine):
    save_profile(project, RepoProfile(status="verified", parts=[PartCommand(part="web", language="TypeScript", kind="test", command="vitest")]))
    assert flaky_section.for_repo(project, engine).startswith(flaky_section.TITLE)


def test_a_database_error_gives_the_rules_only(project: Project, engine, monkeypatch):
    give_profile(project)
    monkeypatch.setattr(flaky, "recent_causes", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db is gone")))
    assert flaky_section.for_repo(project, engine) == flaky_section.render([])


# ---- the brief --------------------------------------------------------------------------------------------------------

SECTION = flaky_section.render([("tests/a.py::test_x", CAUSE)])


def test_the_coder_gets_the_section_before_its_step(project: Project, tmp_path: Path):
    """No brain note is picked in this context (`brain_hub`, `brain_menu` and `brain_pack` are empty)."""
    ctx = make_ctx(project, tmp_path, flaky_section=SECTION)
    assert not ctx.brain_hub and not ctx.brain_menu and ctx.brain_pack is None
    prompt = build_brief(ctx).prompt
    assert prompt.count(flaky_section.TITLE) == 1 and CAUSE in prompt
    assert prompt.index(flaky_section.TITLE) < prompt.index("## Your step")


def test_the_brief_has_no_section_when_there_is_none(project: Project, tmp_path: Path):
    assert flaky_section.TITLE not in build_brief(make_ctx(project, tmp_path)).prompt


def test_the_code_reviewer_gets_it_and_the_other_reviewers_and_the_planner_do_not(project: Project, tmp_path: Path):
    ctx = replace(_site_change_ctx(project, tmp_path), flaky_section=SECTION)

    def brief(agent: str):
        return build_brief(replace(ctx, step=ctx.step.model_copy(update={"agent": agent}), node=ctx.node.model_copy(update={"agent": agent})))

    code, ui = brief("agent-reviewer.md"), brief("agent-ui.md")
    for other in ("agent-ui.md", "agent-ux.md", "agent-security.md", "agent-docs.md", "agent-spec.md"):
        assert flaky_section.TITLE not in brief(other).prompt, other
    assert flaky_section.TITLE in code.prompt
    # it is not in the part the reviewers of a round share, so the cache of that part holds
    assert code.shared_len and code.prompt[: code.shared_len] == ui.prompt[: ui.shared_len]
    assert flaky_section.TITLE in code.prompt[code.shared_len:]
    (tmp_path / "other").mkdir()
    planner = build_brief(replace(make_ctx(project, tmp_path / "other", flaky_section=SECTION), role="planner"))
    assert flaky_section.TITLE not in planner.prompt


def test_a_stability_round_shows_the_section_once(project: Project, tmp_path: Path):
    change = "**A test this PR added is not stable.**\n\n" + SECTION
    prompt = build_brief(make_ctx(project, tmp_path, flaky_section=SECTION, issue_change=change)).prompt
    assert prompt.count(flaky_section.TITLE) == 1


def test_the_coder_of_a_fix_ticket_is_asked_for_the_cause_line_and_other_coders_are_not(project: Project, tmp_path: Path):
    ctx = make_ctx(project, tmp_path)
    assert "Flaky cause:" not in build_brief(ctx).prompt
    fix = GhIssueDetail(number=7, title="Fix flaky test `tests/t.py::t`", body=flaky.marker_of(TID), comments=[])
    prompt = build_brief(replace(ctx, issue=fix)).prompt
    assert "`Flaky cause: <what made the test fail now and then>`" in prompt


# ---- the line ---------------------------------------------------------------------------------------------------------


def test_parse_cause_takes_the_last_line_and_ignores_the_rest():
    assert flaky.parse_cause("Done.\nNothing here.") == ""
    assert flaky.parse_cause("Done.\n\nFlaky cause: " + CAUSE + "\n") == CAUSE
    assert flaky.parse_cause("Flaky cause: first\nmore\nflaky cause: second `one`") == "second 'one'"
    assert flaky.parse_cause(f"- **Flaky cause:** {CAUSE}") == CAUSE
    assert flaky.parse_cause(f"> `Flaky cause: {CAUSE}`") == CAUSE


@pytest.mark.parametrize("line", ["Flaky cause:", "Flaky cause: ...", "Flaky cause: …", "Flaky cause: <what made it fail>"])
def test_parse_cause_leaves_a_placeholder_out(line):
    assert flaky.parse_cause("Done.\n" + line) == ""


def test_clean_cause_redacts_before_it_cuts():
    from mifal.runtime.redact import default_redactor

    secret = "ghp_" + "A1b2C3d4" * 5
    out = flaky.clean_cause(f"The token {secret} leaked " + "z" * 300, default_redactor().text)
    assert secret not in out and len(out) == flaky.CAUSE_CAP


def test_clean_cause_caps_at_200():
    assert len(flaky.clean_cause("w " * 300, lambda t: t)) == flaky.CAUSE_CAP


# ---- the engine ---------------------------------------------------------------------------------------------------------


def run(coro):
    return asyncio.run(coro)


async def _no_proof(ex, step, outcome):
    return outcome


def _fix_issue(h: Harness, test_id: str = TID) -> int:
    flaky.record_flake(h.engine, test_id, pr=1, head="x", run_url="", source="retry")
    return h.gh.add_issue(f"Fix flaky test `{test_id}`", body=flaky.marker_of(test_id) + "\nFix it.", labels=("mifal:ready",)).number


async def _merge_and_sync(h: Harness, n: int, test_id: str = TID) -> None:
    flaky.set_fix_ticket(h.engine, test_id, n)
    h.gh.merge_pr(h.record(n).pr.number)
    for _ in range(10):  # the PR listing is refreshed every 10 minutes: force it until it lands
        h.rt._syncer._last_cleanup = float("-inf")
        await h.rt.sync_now()
        if flaky.get(h.engine, test_id).state == "fixed":
            return


def test_the_coder_prompt_has_the_section_when_the_brain_picks_no_note(tmp_path):
    async def main():
        h = Harness(tmp_path)
        give_profile(h.project)
        assert not (tmp_path / "brain").exists()
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        coder = next(s for s in h.record(n).steps if s.role == "coder")
        prompt = (h.paths.step_dir(str(n), 1, coder.id) / "prompt.md").read_text()
        assert flaky_section.TITLE in prompt and "Brain briefing" not in prompt
        await h.rt.stop()

    run(main())


def test_a_fix_ticket_cause_line_ends_in_the_registry_when_the_pr_merges(tmp_path, monkeypatch):
    monkeypatch.setattr("mifal.runtime.fix_proof.run", _no_proof)  # the proof has its own tests
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "text": f"Done.\n\nFlaky cause: {CAUSE}"}])
        give_profile(h.project)
        await h.rt.start()
        n = _fix_issue(h)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coder = next(s for s in rec.steps if s.role == "coder")
        assert coder.flaky_cause == CAUSE
        prompt = (h.paths.step_dir(str(n), 1, coder.id) / "prompt.md").read_text()
        assert "`Flaky cause: <what made the test fail now and then>`" in prompt
        assert flaky.get(h.engine, TID).cause == ""  # nothing is stored before the merge
        flaky.set_fix_proof(h.engine, [TID], True)  # the merge reads the proof of the run
        await _merge_and_sync(h, n)
        row = flaky.get(h.engine, TID)
        assert row.state == "fixed" and row.cause == CAUSE and row.cause_at is not None
        assert flaky.recent_causes(h.engine) == [(TID, CAUSE)]
        assert CAUSE in flaky_section.for_repo(h.project, h.engine)
        await h.rt.stop()

    run(main())


def test_a_fix_ticket_without_the_cause_line_still_succeeds_and_the_section_leaves_the_test_out(tmp_path, monkeypatch):
    monkeypatch.setattr("mifal.runtime.fix_proof.run", _no_proof)  # the proof has its own tests
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "text": "Done. Fixed the race."}])
        give_profile(h.project)
        await h.rt.start()
        n = _fix_issue(h)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert next(s for s in rec.steps if s.role == "coder").flaky_cause == ""
        flaky.set_fix_proof(h.engine, [TID], True)  # the merge reads the proof of the run
        await _merge_and_sync(h, n)
        row = flaky.get(h.engine, TID)
        assert row.state == "fixed" and row.cause == "" and row.cause_at is None
        text = flaky_section.for_repo(h.project, h.engine)
        assert text == flaky_section.render([]) and "Causes of the last" not in text
        await h.rt.stop()

    run(main())


def test_a_ticket_that_is_not_a_fix_ticket_keeps_no_cause(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "text": f"Done.\n\nFlaky cause: {CAUSE}"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert all(s.flaky_cause == "" for s in h.record(n).steps)
        await h.rt.stop()

    run(main())


# ---- the columns ----------------------------------------------------------------------------------------------------------

NEW_COLUMNS = ("cause", "cause_at")


def test_the_flaky_cause_columns_upgrade_downgrade_and_upgrade_again(tmp_path):
    """ensure_columns is the migration: upgrade an old flaky_tests table, drop the columns again (the downgrade), upgrade."""
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    table = next(t for t in REPO_TABLES if t.name == "flaky_tests")
    old = [c for c in table.columns if c.name not in NEW_COLUMNS]
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f'CREATE TABLE flaky_tests ({", ".join(f"{c.name} {c.type.compile(dialect=engine.dialect)}" for c in old)})')
        conn.exec_driver_sql("INSERT INTO flaky_tests (test_id, state) VALUES ('t::a', 'fixed')")

    def columns() -> set[str]:
        with engine.begin() as conn:
            return {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("flaky_tests")')}

    added = ensure_columns(engine, REPO_TABLES)
    assert {a.removeprefix("flaky_tests.") for a in added if a.startswith("flaky_tests.")} >= set(NEW_COLUMNS)
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT test_id, cause, cause_at FROM flaky_tests").one() == ("t::a", "", None)
    assert ensure_columns(engine, REPO_TABLES) == []  # idempotent
    with engine.begin() as conn:  # downgrade
        for name in NEW_COLUMNS:
            conn.exec_driver_sql(f'ALTER TABLE flaky_tests DROP COLUMN "{name}"')
    assert not set(NEW_COLUMNS) & columns()
    ensure_columns(engine, REPO_TABLES)
    assert set(NEW_COLUMNS) <= columns()
    with engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT state FROM flaky_tests").scalar() == "fixed"
