"""Per-part coverage through the explorer and the profile (#797): verify (probe mode), materialize, migration, the
owner-edit rule and the Inbox items. The command runner is stubbed: no real uvx or npx runs."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from test_parts import WEB_CMDS, make_repo
from test_phase6_profile import step_dir
from sqlmodel import Session

from mifal import profile
from mifal.config import Project, load_project
from mifal.db import make_engine
from mifal.explorer import check_script, materialize, repo_name, verify
from mifal.initialize import seed_repo
from mifal import parts as parts_mod
from mifal.runtime.ports import Ports
from mifal.schemas import CheckRunResult, ExplorerOutput, RepoProfile, VerifiedCommand


@pytest.fixture
def proj(tmp_path: Path) -> Project:
    root = make_repo(tmp_path / "widgets")
    seed_repo(load_project(root))
    return load_project(root)


@pytest.fixture
def engine(proj):
    e = make_engine(proj.db_path)
    yield e
    e.dispose()


def explorer_out(**kw) -> ExplorerOutput:
    return ExplorerOutput(summary_md="# widgets", commands=dict(WEB_CMDS), reviewers=["code"], **kw)


class StubChecks:
    """The command runner: records the request and answers like the per-part script would."""

    def __init__(self) -> None:
        self.requests: list = []

    async def run(self, request):
        self.requests.append(request)
        parts = [{"part": "server", "language": "Python", "status": "pass", "findings": 12, "files": 0},
                 {"part": "web", "language": "TypeScript", "status": "pass", "findings": 0, "files": 0}]
        return CheckRunResult(status="pass", summary="ok", details={"output_tail": "x", "parts": parts}, duration_ms=5)


def test_verify_probes_the_per_part_script_and_keeps_the_part_results(proj, tmp_path):
    step = tmp_path / "step"
    step.mkdir()
    checks = StubChecks()
    res = asyncio.run(verify(proj, explorer_out(), proj.root, Ports(github=None, git=None, agents=None, checks=checks), {}, step, 60))  # type: ignore[arg-type]
    lint = next(r for r in res if r.kind == "lint")
    assert [(p.part, p.findings) for p in lint.parts_result] == [("server", 12), ("web", 0)]
    probes = {Path(r.script).stem: r.env.get("MIFAL_COVERAGE_PROBE") for r in checks.requests}
    assert probes == {"widgets-test": None, "widgets-lint": "1", "widgets-typecheck": "1"}
    text = (step / "scripts" / "widgets-lint.sh").read_text()
    assert "uvx ruff check --select F" in text and "MIFAL_PARTS_TABLE" in text


def test_materialize_writes_the_part_table_scripts_and_one_notice(proj, engine, tmp_path):
    materialize(proj, explorer_out(), engine, step_dir(tmp_path))
    prof = profile.load_profile(proj)
    assert {(p.part, p.kind, p.source) for p in prof.parts} >= {
        ("server", "lint", "baseline"), ("web", "lint", "repo"), ("server", "typecheck", "none")}
    lint = (proj.checks_dir / prof.commands["lint"].check_path).read_text()
    assert "uvx ruff check --select F" in lint
    assert "## Check coverage (per part)" in (proj.mifal_dir / "context" / "repo.md").read_text()
    notice = prof.coverage_notice
    assert notice is not None and any("server/ (Python) has no linter configured" in n for n in notice.notes)


def test_the_notice_does_not_come_back_after_dismissal_but_changes_make_a_new_one(proj, engine, tmp_path):
    materialize(proj, explorer_out(), engine, step_dir(tmp_path))
    first = profile.load_profile(proj).coverage_notice
    assert profile.dismiss_coverage_notice(proj)
    materialize(proj, explorer_out(), engine, step_dir(tmp_path), mode="verify")
    again = profile.load_profile(proj).coverage_notice
    assert again.id == first.id and again.dismissed
    (proj.root / "server" / "pyproject.toml").write_text('[project]\nname = "srv"\n[tool.ruff]\nline-length = 90\n')
    materialize(proj, explorer_out(), engine, step_dir(tmp_path), mode="verify")
    changed = profile.load_profile(proj).coverage_notice
    assert changed.id != first.id and not changed.dismissed
    lint = (proj.checks_dir / profile.load_profile(proj).commands["lint"].check_path).read_text()
    assert "uv run ruff check" in lint  # a repo that configures ruff uses it


def old_profile(proj: Project) -> None:
    """A repo explored before #797: plain single-command scripts."""
    repo = repo_name(proj)
    cmds = {}
    for kind in ("lint", "typecheck"):
        rel = f"widgets-{kind}.sh"
        profile.write_check_script(proj, rel, check_script(kind, WEB_CMDS[kind].command, repo))
        cmds[kind] = VerifiedCommand(kind=kind, command=WEB_CMDS[kind].command, check_path=rel, status="pass")
    profile.save_profile(proj, RepoProfile(status="verified", commands=cmds))


def test_migration_regenerates_scripts_the_explorer_wrote(proj):
    old_profile(proj)
    notes = profile.migrate_check_parts(proj)
    text = (proj.checks_dir / "widgets-lint.sh").read_text()
    assert "MIFAL_PARTS_TABLE" in text and "uvx ruff check --select F" in text
    assert (proj.checks_dir / ".history" / "widgets-lint.sh.1").is_file()  # the old text is kept
    assert len(notes) == 2 and "covers every part" in notes[0]
    prof = profile.load_profile(proj)
    assert prof.pending_check_updates == [] and prof.parts and prof.coverage_notice is not None
    assert profile.migrate_check_parts(proj) == []  # once


def test_migration_keeps_an_edited_script_and_offers_the_new_one(proj):
    old_profile(proj)
    mine = (proj.checks_dir / "widgets-lint.sh").read_text() + "\necho 'my own line' >&2\n"
    (proj.checks_dir / "widgets-lint.sh").write_text(mine)
    profile.migrate_check_parts(proj)
    assert (proj.checks_dir / "widgets-lint.sh").read_text() == mine
    [update] = profile.load_profile(proj).pending_check_updates
    assert update.path == "widgets-lint.sh" and "MIFAL_PARTS_TABLE" in update.diff and update.kind == "lint"
    assert "MIFAL_PARTS_TABLE" in (proj.root / update.new_text_path).read_text()
    # the typecheck script was not edited: regenerated
    assert "MIFAL_PARTS_TABLE" in (proj.checks_dir / "widgets-typecheck.sh").read_text()


def test_accept_and_dismiss_a_pending_update(proj, engine):
    old_profile(proj)
    (proj.checks_dir / "widgets-lint.sh").write_text("#!/bin/bash\necho mine\n")
    profile.migrate_check_parts(proj)
    with Session(engine) as session:
        assert not profile.accept_check_update(proj, session, "nope")
        assert profile.accept_check_update(proj, session, "widgets-lint.sh")
    assert "MIFAL_PARTS_TABLE" in (proj.checks_dir / "widgets-lint.sh").read_text()
    assert (proj.checks_dir / ".history" / "widgets-lint.sh.1").read_text() == "#!/bin/bash\necho mine\n"
    assert profile.load_profile(proj).pending_check_updates == []
    (proj.checks_dir / "widgets-typecheck.sh").write_text("#!/bin/bash\necho mine too\n")
    profile.queue_check_update(proj, (p := profile.load_profile(proj)), "typecheck", "widgets-typecheck.sh", "a", "b")
    profile.save_profile(proj, p)
    assert profile.dismiss_check_update(proj, "widgets-typecheck.sh")
    assert (proj.checks_dir / "widgets-typecheck.sh").read_text() == "#!/bin/bash\necho mine too\n"
    assert profile.load_profile(proj).pending_check_updates == []


def test_re_explore_regenerates_old_scripts_and_keeps_edited_ones(proj, engine, tmp_path):
    old_profile(proj)
    (proj.checks_dir / "widgets-typecheck.sh").write_text("#!/bin/bash\necho mine\n")
    materialize(proj, explorer_out(), engine, step_dir(tmp_path), mode="verify")
    assert "MIFAL_PARTS_TABLE" in (proj.checks_dir / "widgets-lint.sh").read_text()
    assert (proj.checks_dir / "widgets-typecheck.sh").read_text() == "#!/bin/bash\necho mine\n"
    assert [u.path for u in profile.load_profile(proj).pending_check_updates] == ["widgets-typecheck.sh"]
    # a second explore keeps the same single offer
    materialize(proj, explorer_out(), engine, step_dir(tmp_path), mode="verify")
    assert [u.path for u in profile.load_profile(proj).pending_check_updates] == ["widgets-typecheck.sh"]


def test_migration_with_no_profile_only_writes_the_marker(proj):
    assert profile.migrate_check_parts(proj) == []
    assert (proj.mifal_dir / ".migrations" / profile.CHECK_PARTS_MARKER).exists()


def test_plan_matches_what_the_script_covers(proj):
    rows = parts_mod.plan_coverage(proj.root, WEB_CMDS)
    assert "web" in check_script("lint", WEB_CMDS["lint"].command, "widgets", rows)


def test_accepting_an_update_whose_parked_file_is_gone_drops_it(proj, engine):
    old_profile(proj)
    mine = "#!/bin/bash\necho mine\n"
    (proj.checks_dir / "widgets-lint.sh").write_text(mine)
    profile.migrate_check_parts(proj)
    [update] = profile.load_profile(proj).pending_check_updates
    (proj.root / update.new_text_path).unlink()
    with Session(engine) as session:
        assert profile.accept_check_update(proj, session, "widgets-lint.sh") is False
    assert profile.load_profile(proj).pending_check_updates == []
    assert (proj.checks_dir / "widgets-lint.sh").read_text() == mine
