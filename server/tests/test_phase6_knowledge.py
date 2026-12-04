"""Phase 6, S3: env allow-list, Claude memory paths, CLAUDE.md helpers and PR from brain team notes, retro, API,
settings, board (docs/repo-knowledge.md §8, §9)."""

from __future__ import annotations

import asyncio
import functools
import json
from pathlib import Path

import pytest
import yaml
from api_helpers import (
    R,
    StubRuntime,
    add_issue,
    app_client,
    ctx_of,
    iso_ago,
    save_workflow,
    step,
    stub_factory,
    write_run,
)
from engine_stubs import make_repo, sh

from mifal import brain, brain_index, claude_md, claude_memory, envvars, repo_base
from mifal import profile as profile_mod
from mifal import settings as settings_mod
from sqlmodel import Session

from mifal.board import build_board
from mifal.config import load_project
from mifal.db import IssueRow, create_tables, make_engine
from mifal.github.fake import FakeGitHub
from mifal.claude_md import ClaudeMdEntry, NothingToPropose, apply_claude_md
from mifal.runtime import retro
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.bus import EventBus
from mifal.runtime.executor import ExecEnv, RunExecutor
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState, GitError, Ports
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import (
    EnvVarNote,
    GlobalSettings,
    IssueRef,
    BrainApproveRequest,
    RepoProfile,
    RepoSettings,
    RunRecord,
    StepReview,
)
from mifal.vcs.git import GitCli


def aio(fn):
    """Run an async test body to completion (the suite has no async plugin)."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return wrapper


def entry(title: str = "T", body: str = "Body.") -> ClaudeMdEntry:
    return ClaudeMdEntry(title=title, body=body)


def merge_notes(vault: brain.Vault, files: dict[str, str]) -> None:
    """Merged brain notes: write into the pending worktree, commit, approve."""
    vault.ensure_pending()
    for rel, text in files.items():
        f = vault.worktree / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    vault.commit_pending("x")
    vault.approve(BrainApproveRequest(accepted=[r[:-3] for r in files]))


def team_note(repo: str, title: str, body: str, *, team: bool = True) -> str:
    meta: dict = {"type": "gotcha", "repos": [repo], "sources": []}
    if team:
        meta["team"] = True
    return brain.make_note(meta, f"# {title}\n\n{body}")


REPO = "acme/widgets"


# ---- env ------------------------------------------------------------------------------------------


def test_parse_dotenv() -> None:
    text = (
        "# comment\n\nA=1\nexport B=two words\nC='sin gle # kept'\nD=\"dq \\\"x\\\"\\nnl\"\nE=val # trailing\n"
        "F=a#b\nbad line\n1X=no\nA=last\nG=\n  H = spaced  \nI='unterminated\n"
    )
    env = envvars.parse_dotenv(text)
    assert env == {
        "A": "last", "B": "two words", "C": "sin gle # kept", "D": 'dq "x"\nnl', "E": "val", "F": "a#b",
        "G": "", "H": "spaced",
    }


def test_allowed_env_and_candidates(project, monkeypatch) -> None:
    (project.root / ".env").write_text("API_KEY=from-dotenv\nOTHER=1\n")
    monkeypatch.setenv("API_KEY", "from-environ")
    monkeypatch.setenv("ONLY_ENV", "e")
    monkeypatch.delenv("MISSING_ONE", raising=False)
    settings_mod.save_repo_settings(
        project, RepoSettings(env_allow=["API_KEY", "ONLY_ENV", "MISSING_ONE"])
    )
    assert envvars.allowed_env(project) == {"API_KEY": "from-dotenv", "ONLY_ENV": "e"}
    prof = RepoProfile(status="verified", env=[EnvVarNote(name="DB_URL", purpose="database", secret=True)])
    monkeypatch.setattr(profile_mod, "load_profile", lambda p: prof)
    cands = {c.name: c for c in envvars.env_candidates(project)}
    assert list(cands) == sorted(cands) == ["API_KEY", "DB_URL", "MISSING_ONE", "ONLY_ENV", "OTHER"]
    assert cands["API_KEY"].in_dotenv and cands["API_KEY"].in_environ and cands["API_KEY"].allowed
    assert cands["DB_URL"].suggested and cands["DB_URL"].secret and cands["DB_URL"].purpose == "database"
    assert not cands["OTHER"].allowed and not cands["OTHER"].in_environ
    assert "from-dotenv" not in json.dumps([c.model_dump() for c in cands.values()])


def test_allowed_env_default_is_none(project) -> None:
    (project.root / ".env").write_text("X=1\n")
    assert envvars.allowed_env(project) == {}


# ---- claude memory --------------------------------------------------------------------------------


def test_claude_dir_precedence(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MIFAL_CLAUDE_DIR", str(tmp_path / "a"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "b"))
    assert claude_memory.claude_dir() == tmp_path / "a"
    monkeypatch.delenv("MIFAL_CLAUDE_DIR")
    assert claude_memory.claude_dir() == tmp_path / "b"
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    assert claude_memory.claude_dir() == Path.home() / ".claude"


def test_conftest_keeps_claude_dir_in_tmp(claude_dir, project) -> None:
    assert claude_memory.memory_dir(project.root).is_relative_to(claude_dir)


def test_project_key(tmp_path) -> None:
    root = tmp_path / "my proj.v2"
    root.mkdir()
    key = claude_memory.project_key(root)
    assert key == str(root.resolve()).replace("/", "-").replace(" ", "-").replace(".", "-").replace("_", "-")
    assert key.startswith("-") and "/" not in key and "." not in key


def test_index_titles_missing(project) -> None:
    assert claude_memory.index_titles(project.root) == []


# ---- apply_claude_md -------------------------------------------------------------------------------


def test_apply_without_a_file_starts_a_new_one() -> None:
    assert apply_claude_md(None, [entry("Trap", "Careful")]) == "# CLAUDE.md\n\n## Notes\n\n- **Trap**: Careful\n"
    assert apply_claude_md("  \n", [entry("Trap", "Careful")]) == "# CLAUDE.md\n\n## Notes\n\n- **Trap**: Careful\n"
    assert apply_claude_md(None, []) == "\n"


def test_apply_adds_bullets_under_notes() -> None:
    current = "# Proj\n\n## Testing\n\n```\n## Notes\n```\n\n- **Existing**: a\n\n## Notes\n\n- one\n"
    out = apply_claude_md(current, [
        entry("Run uv", "Use `uv run pytest`.\nSecond line.\n\nThird after blank"), entry("Another", "also notes"),
    ])
    assert "- one\n- **Run uv**: Use `uv run pytest`.\n  Second line.\n\n  Third after blank\n- **Another**: also notes\n" in out
    assert out.count("## Notes") == 2  # the fenced one is not a heading
    assert out.endswith("\n") and not out.endswith("\n\n")


def test_apply_creates_the_notes_section_when_missing() -> None:
    out = apply_claude_md("# Proj\n\nText\n", [entry("X", "y")])
    assert out == "# Proj\n\nText\n\n## Notes\n\n- **X**: y\n"
    assert apply_claude_md("## Notes\n", [entry("X", "y")]) == "## Notes\n\n- **X**: y\n"


def test_claude_md_titles() -> None:
    text = "# Title\n## Sec\n- **Bold one**: x\n* **Other:** y\n```\n# not a heading\n```\n"
    assert claude_md.claude_md_titles(text) == ["Title", "Sec", "Bold one", "Other"]


# ---- CLAUDE.md PR ---------------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    bare = make_repo(root)
    from mifal.initialize import seed_repo

    seed_repo(load_project(root))
    return load_project(root), bare


def _team_vault(project) -> brain.Vault:
    vault = brain.Vault(brain.brain_dir(""))
    merge_notes(vault, {
        f"repos/{REPO}/gotchas/use-uv.md": team_note(REPO, "Use uv", "`uv run pytest`"),
        f"repos/{REPO}/gotchas/cache-dir.md": team_note(REPO, "Cache dir", "~/.cache"),
        f"repos/{REPO}/gotchas/private.md": team_note(REPO, "Private fact", "not for the team", team=False),
        f"repos/{REPO}/gotchas/known.md": team_note(REPO, "Already there", "in CLAUDE.md"),
        "repos/other/repo/gotchas/other.md": team_note("other/repo", "Other repo", "x"),
    })
    return vault


def test_team_entries_skip_what_claude_md_has_and_other_notes(project) -> None:
    vault = _team_vault(project)
    entries = claude_md.team_entries(vault, REPO, "# Proj\n\n- **already there**: yes\n")
    assert [e.title for e in entries] == ["Cache dir", "Use uv"]
    assert entries[1].body == "`uv run pytest`" and entries[1].path == f"repos/{REPO}/gotchas/use-uv.md"
    assert [e.title for e in claude_md.team_entries(vault, REPO, "")] == ["Cache dir", "Already there", "Use uv"]


def test_open_pr_from_team_notes_with_real_git_and_fake_github(repo) -> None:
    project, _bare = repo
    git, gh = GitCli(project.root), FakeGitHub(state=FakeGitHubState())
    with pytest.raises(NothingToPropose):
        claude_md.open_claude_md_pr(project, git, gh, "main", [])
    entries = claude_md.team_entries(_team_vault(project), REPO, "")
    result = claude_md.open_claude_md_pr(project, git, gh, "main", entries)
    assert set(result.items) == {"Use uv", "Cache dir", "Already there"} and result.pr.number >= 1
    pr = gh.list_prs("mifal/knowledge-", "open")[0]
    assert pr.base == "main" and pr.head.startswith("mifal/knowledge-") and pr.title == "docs: update CLAUDE.md (mifal knowledge)"
    assert "Notes: Use uv" in pr.body and "team note" in pr.body
    # the branch is on origin with the new file; the main checkout and the worktree are untouched
    sh("git", "fetch", "origin", cwd=project.root)
    shown = sh("git", "show", f"origin/{pr.head}:CLAUDE.md", cwd=project.root)
    assert shown.startswith("# CLAUDE.md") and "- **Use uv**: `uv run pytest`" in shown and "Private fact" not in shown
    assert not (project.root / "CLAUDE.md").exists()
    assert not (project.mifal_dir / "runtime" / "knowledge" / "worktree").exists()
    assert "mifal/knowledge-" not in sh("git", "branch", "--list", cwd=project.root)
    log = sh("git", "log", "-1", "--format=%s", f"origin/{pr.head}", cwd=project.root)
    assert log == "docs: update CLAUDE.md (mifal knowledge)"


def test_open_pr_error_propagates_and_cleans_up(repo) -> None:
    project, _ = repo
    git, gh = GitCli(project.root), FakeGitHub(state=FakeGitHubState())
    with pytest.raises(GitError):
        claude_md.open_claude_md_pr(project, git, gh, "no-such-branch", [entry("Fact")])
    assert not (project.mifal_dir / "runtime" / "knowledge" / "worktree").exists()
    result = claude_md.open_claude_md_pr(project, git, gh, "main", [entry("Fact")])  # a retry works
    assert result.items == ["Fact"]


# ---- retro ------------------------------------------------------------------------------------------


def _executor(project, tmp_path, structured, *, status: str = "succeeded", agent_error: str | None = None):
    rule: dict = {"match": {"role": "retro"}}
    if agent_error:
        rule["error"] = agent_error
    else:
        rule["structured"] = structured
    script = tmp_path / "retro.yaml"
    script.write_text(yaml.safe_dump({"defaults": {"delay_s": 0, "cost_usd": 0.02}, "responses": [rule]}))
    engine = make_engine(project.db_path)
    create_tables(engine)
    bus = EventBus()
    events: list[dict] = []
    bus.publish = events.append  # type: ignore[method-assign]
    ports = Ports(github=None, git=None, agents=FakeAgentRunner(script), checks=None, fake=True)  # type: ignore[arg-type]
    env = ExecEnv(
        project=project, engine=engine, bus=bus, ports=ports, index=RunIndex(project, engine),
        settings=settings_mod.load_settings(project), is_paused=lambda: False,
    )
    rec = RunRecord(
        ticket="9", seq=1, kind="issue", status=status, created_at=iso_ago(5), cost_usd=0.5,  # type: ignore[arg-type]
        issue=IssueRef(number=9, title="Fix login", url="u"),
        steps=[step(1, "n1", "Tests", "check", status="failed", summary="pytest broke", failure_category="environment")],
    )
    return RunExecutor(env, rec, None), events


@aio
async def test_retro_writes_raw_digest_and_cost(project, tmp_path) -> None:
    ex, events = _executor(project, tmp_path, {"learnings": [
        {"title": "Use uv run", "body_md": "Run `uv run pytest`.", "destination": "claude_md", "section": "Testing",
         "trigger": "failure", "kind": "convention", "evidence": ["01-tests"]},
        {"title": "Deploy box", "body_md": "ssh prod", "destination": "memory", "trigger": "failure", "kind": "convention", "evidence": ["01-tests"]},
    ]})
    task = retro.schedule(ex)
    assert task is not None and ex.record.retro is not None and ex.record.retro.status in ("running", "succeeded")
    await retro.wait_idle()
    r = ex.record.retro
    assert r is not None and r.status == "succeeded" and r.items == [] and r.cost_usd == pytest.approx(0.02)
    assert ex.record.cost_usd == pytest.approx(0.52) and r.finished_at
    assert ex.record.tokens.input > 0 and ex.record.tokens.output > 0  # the retro's tokens count, like its cost
    assert not (project.mifal_dir / "knowledge").exists()  # no inbox items: the brain holds them
    from mifal import brain

    raws = brain.Vault(brain.brain_dir(ex.env.settings.brain_dir)).list_raw()
    assert len(raws) == 1
    digest = brain.Vault(brain.brain_dir(ex.env.settings.brain_dir)).read_raw(raws[0].id)
    assert digest is not None and "Use uv run" in digest.body_md and "Deploy box" in digest.body_md
    d = ex.paths.run_dir("9", 1) / "retro"
    assert (d / "prompt.md").is_file() and (d / "trace.jsonl").is_file() and (d / "output.md").is_file()
    prompt = (d / "prompt.md").read_text()
    assert "Fix login" in prompt and "pytest broke" in prompt and "environment failure" in prompt
    assert any(e.get("type") == "knowledge" for e in events)
    saved = RunRecord.model_validate_json(ex.paths.run_json("9", 1).read_text())
    assert saved.retro is not None and saved.retro.status == "succeeded"


@aio
async def test_retro_keeps_what_others_saved_on_the_run_while_it_ran(project, tmp_path) -> None:
    """The retro runs after the run finished; sync (a PR merged by hand) and the merge stage (the rebased verified
    commit) may save the record meanwhile. The retro's save must not put the executor's older copy back."""
    from mifal.schemas import PrRef

    ex, _ = _executor(project, tmp_path, {"learnings": []})
    ex.record.pr = PrRef(number=12, url="u")
    agents = ex.env.ports.agents
    real_run = agents.run

    async def run_while_others_save(req, sink):
        result = await real_run(req, sink)
        ex.env.index.set_pr_state(9, 12, "merged", "2026-11-28T00:00:00+00:00")
        ex.env.index.set_verified_sha("9", 1, "rebased")
        return result

    agents.run = run_while_others_save  # type: ignore[method-assign]
    retro.schedule(ex)
    await retro.wait_idle()
    saved = RunRecord.model_validate_json(ex.paths.run_json("9", 1).read_text())
    assert saved.pr is not None and saved.pr.state == "merged" and saved.verified_sha == "rebased"
    assert saved.retro is not None and saved.retro.status == "succeeded"
    assert saved.cost_usd == pytest.approx(0.52) and saved.tokens.input > 0  # the retro's own fields still land


@aio
async def test_retro_dedupes_against_brain_notes_and_claude_md_headings(project, tmp_path) -> None:
    ex, _ = _executor(project, tmp_path, {"learnings": [{"title": "use uv run", "body_md": "b", "trigger": "failure", "kind": "convention", "evidence": ["01-tests"]}]})
    ex.env.settings.repo = REPO
    merge_notes(brain.Vault(brain.brain_dir("")), {
        f"repos/{REPO}/gotchas/use-uv.md": team_note(REPO, "Use uv run", "x"),
        "repos/other/repo/gotchas/o.md": team_note("other/repo", "Other repos secret", "x"),
    })
    (project.root / "CLAUDE.md").write_text("# Proj\n\n## Deploy steps\n")
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro.status == "succeeded" and ex.record.retro.items == []
    prompt = (ex.paths.run_dir("9", 1) / "retro" / "prompt.md").read_text()
    assert "- Use uv run" in prompt and "- Deploy steps" in prompt and "Other repos secret" not in prompt


@aio
async def test_retro_failure_never_fails_the_run(project, tmp_path) -> None:
    ex, _ = _executor(project, tmp_path, None, agent_error="boom")
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro.status == "failed" and "boom" in (ex.record.retro.error or "")
    assert ex.record.status == "succeeded"
    from mifal import brain

    vault = brain.Vault(brain.brain_dir(ex.env.settings.brain_dir))
    raws = vault.list_raw()  # the digest needs no agent: a failed retro still feeds the brain
    assert len(raws) == 1 and "pytest broke" in (vault.read_raw(raws[0].id).body_md or "")
    bad, _ = _executor(project, tmp_path, {"learnings": "nope"})
    retro.schedule(bad)
    await retro.wait_idle()
    assert bad.record.retro.status == "failed" and "structured" in (bad.record.retro.error or "")


@aio
async def test_retro_skipped_when_learning_is_off(project, tmp_path) -> None:
    settings_mod.save_repo_settings(project, RepoSettings(learn_from_runs=False))
    ex, _ = _executor(project, tmp_path, {"learnings": []})
    assert retro.schedule(ex) is None
    assert ex.record.retro.status == "skipped"
    assert not (project.mifal_dir / "knowledge").exists()


@aio
async def test_retro_not_for_cancelled_or_explore(project, tmp_path) -> None:
    ex, _ = _executor(project, tmp_path, {"learnings": []}, status="cancelled")
    assert retro.schedule(ex) is None and ex.record.retro is None
    ex2, _ = _executor(project, tmp_path, {"learnings": []})
    ex2.record.kind = "explore"
    assert retro.schedule(ex2) is None and ex2.record.retro is None
    assert retro.wants_retro(ex.record, True) is False
    assert retro.wants_retro(RunRecord(ticket="1", seq=1, kind="feedback", status="failed", created_at="x"), True)
    assert not retro.wants_retro(RunRecord(ticket="1", seq=1, kind="issue", status="failed", created_at="x"), False)


def test_retro_brief_collects_learnings_sections(project, tmp_path) -> None:
    ex, _ = _executor(project, tmp_path, {"learnings": []})
    rec = ex.record
    rec.steps.append(step(2, "n2", "Coder", "agent", status="succeeded", summary="did it", files={"output": "output.md"}))
    sd = ex.paths.step_dir("9", 1, rec.steps[-1].id)
    sd.mkdir(parents=True)
    (sd / "output.md").write_text("Done.\n\n## Learnings\n- Tests need REDIS\n- Use port 6380\n\n## Next\nignored")
    brief = retro.build_retro_brief(rec, ex.paths.run_dir("9", 1), ["Known one"])
    assert "Tests need REDIS" in brief.prompt and "ignored" not in brief.prompt and "- Known one" in brief.prompt
    assert retro.parse_retro({"learnings": [{"title": "t", "body_md": "b", "trigger": "failure", "kind": "convention", "evidence": ["x"]}] * 7}) is not None  # truncated to 5
    assert len(retro.parse_retro({"learnings": [{"title": "t", "body_md": "b", "trigger": "failure", "kind": "convention", "evidence": ["x"]}] * 7}).learnings) == 5
    assert retro.parse_retro(None) is None and retro.parse_retro({"learnings": [{"x": 1}]}).learnings == []


# ---- API -------------------------------------------------------------------------------------------


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def _wire_brain(rt, project) -> None:
    """The stub runtime has no executor env: give the routes the repo name and ports the real one has."""
    from types import SimpleNamespace

    settings = settings_mod.load_settings(project)
    settings.repo = REPO
    rt._exec_env = lambda: SimpleNamespace(settings=settings, ports=rt.ports)


def test_the_inbox_item_routes_are_gone(api) -> None:
    assert api.get(f"{R}/knowledge").status_code in (404, 405)
    assert api.patch(f"{R}/knowledge/k20261122T153000-ab12", json={"title": "x"}).status_code in (404, 405)
    assert api.post(f"{R}/knowledge/k20261122T153000-ab12/approve").status_code in (404, 405)
    assert api.post(f"{R}/knowledge/k20261122T153000-ab12/reject").status_code in (404, 405)
    assert api.post(f"{R}/brain/promote").status_code in (404, 405)


def test_knowledge_pr_route_builds_the_pr_from_team_notes(project, web_dist, stub, tmp_path) -> None:
    make_repo(project.root)
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as api:
        rt = stub[0]
        rt.ports = Ports(github=FakeGitHub(state=FakeGitHubState()), git=GitCli(project.root), agents=None, checks=None, fake=True)  # type: ignore[arg-type]
        _wire_brain(rt, project)
        # no brain yet / no team notes: 409 nothing_approved
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 409 and r.json()["reason"] == "nothing_approved"
        merge_notes(brain.Vault(brain.brain_dir("")), {
            f"repos/{REPO}/gotchas/run-it.md": team_note(REPO, "Run it", "bare"),
            f"repos/{REPO}/gotchas/mine.md": team_note(REPO, "Not shared", "private", team=False),
        })
        events: list[dict] = []
        ctx_of(api).bus.parent.publish = events.append  # type: ignore[method-assign]
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["items"] == ["Run it"] and body["pr"]["number"] >= 1
        assert {"type": "knowledge", "repo": "test"} in events
        pr = rt.ports.github.list_prs("mifal/knowledge-", "open")[0]  # type: ignore[union-attr]
        assert pr.head.startswith("mifal/knowledge-")
        # a second click while the PR is open does not open a duplicate
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 409 and r.json()["reason"] == "pr_already_open"
        assert len(rt.ports.github.list_prs("mifal/knowledge-", "open")) == 1  # type: ignore[union-attr]
        # the note is in CLAUDE.md on the base branch now: nothing left to propose
        (project.root / "CLAUDE.md").write_text("# Proj\n\n- **Run it**: bare\n")
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 409 and r.json()["reason"] == "nothing_approved"
        # 502 on git failure (the first PR is closed, so the open-PR guard passes)
        (project.root / "CLAUDE.md").unlink()
        rt.ports.github.close_pr(pr.number)  # type: ignore[union-attr]
        rt.ports.git = type("Broken", (), {"fetch": lambda self, br: (_ for _ in ()).throw(GitError("offline"))})()  # type: ignore[assignment]
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 502 and "offline" in r.json()["detail"]


def test_knowledge_pr_without_github(api, project, stub) -> None:
    _wire_brain(ctx_of(api).runtime, project)
    stub_rt = ctx_of(api).runtime
    stub_rt.ports.git = None  # type: ignore[union-attr]
    r = api.post(f"{R}/knowledge/claude-md/pr")
    assert r.status_code == 409 and r.json()["reason"] == "github_not_configured"


def test_knowledge_badge_counts_pending_notes_and_raw_entries_waiting(api, project, stub) -> None:
    _wire_brain(ctx_of(api).runtime, project)

    def badge() -> int:
        return api.get("/api/repos").json()["repos"][0]["knowledge_pending"]

    # settings.repo of the hub summary comes from the repo settings
    settings_mod.save_repo_settings(project, RepoSettings(repo=REPO))
    assert badge() == 0  # no brain at all: no badge
    vault = brain.Vault(brain.brain_dir(""))
    vault.ensure()
    assert badge() == 0  # a brain with nothing waiting: no badge
    vault.write_raw("inbox", "A repair learning", "body", repo=REPO)
    vault.write_raw("inbox", "Other repo", "body", repo="other/repo")
    assert badge() == 1  # a raw entry the librarian has not compiled yet
    vault.mark_ingested([e.id for e in vault.waiting(REPO)])
    assert badge() == 0
    vault.ensure_pending()
    for name in ("a", "b"):
        f = vault.worktree / "repos" / REPO / "gotchas" / f"{name}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(team_note(REPO, name.upper(), "x"), encoding="utf-8")
    vault.commit_pending("two notes")
    assert badge() == 2  # notes waiting for approval
    vault.approve(BrainApproveRequest(accepted=[f"repos/{REPO}/gotchas/a", f"repos/{REPO}/gotchas/b"]), REPO)
    assert badge() == 0


def test_profile_route(api, project, stub, monkeypatch) -> None:
    view = api.get(f"{R}/profile").json()
    assert view["profile"] is None or view["profile"]["status"]
    prof = RepoProfile(status="verified", base_branch="main", setup_fingerprint="old")
    monkeypatch.setattr(profile_mod, "load_profile", lambda p: prof)
    calls: list[str] = []

    def fp(git, ref, globs):
        calls.append(ref)
        return "new" if len(calls) < 3 else "old"

    monkeypatch.setattr(profile_mod, "setup_fingerprint", fp)
    monkeypatch.setattr(profile_mod, "setup_globs", lambda p: ["uv.lock"])
    rt = stub[0]
    rt.ports.git = object()  # type: ignore[assignment]
    v = api.get(f"{R}/profile").json()
    assert v["stale"] is True and v["checked_at"] and v["verifying"] is False and v["explore_run"] is None
    assert calls == ["origin/main"]
    api.get(f"{R}/profile")
    assert len(calls) == 1  # cached (15 minutes), no recompute per GET
    ctx_of(api).extra.clear()
    assert api.get(f"{R}/profile").json()["stale"] is True  # second compute still "new"
    ctx_of(api).extra.clear()
    assert api.get(f"{R}/profile").json()["stale"] is False  # profile now matches origin
    write_run(project, ctx_of(api).engine, "explore", 4, status="running", kind="explore")
    v = api.get(f"{R}/profile").json()
    assert v["verifying"] is True and v["explore_run"] == {"ticket": "explore", "seq": 4, "from_step": None}


def test_profile_route_unknown_ref_is_not_stale(api, stub, monkeypatch) -> None:
    monkeypatch.setattr(profile_mod, "load_profile", lambda p: RepoProfile(status="partial", setup_fingerprint="x"))

    def boom(git, ref, globs):
        raise GitError("unknown revision")

    monkeypatch.setattr(profile_mod, "setup_fingerprint", boom)
    stub[0].ports.git = object()  # type: ignore[assignment]
    v = api.get(f"{R}/profile").json()
    assert v["stale"] is False and v["checked_at"] is None and v["profile"]["status"] == "partial"


def test_env_route_and_settings_round_trip(api, project) -> None:
    (project.root / ".env").write_text("TOKEN=s3cret\nDB=1\n")
    r = api.put(f"{R}/settings", json={"env_allow": ["TOKEN"], "learn_from_runs": False})
    assert r.status_code == 200
    body = r.json()
    assert body["overrides"]["env_allow"] == ["TOKEN"] and body["overrides"]["learn_from_runs"] is False
    assert body["effective"]["env_allow"] == ["TOKEN"] and body["effective"]["learn_from_runs"] is False
    cfg = yaml.safe_load((project.root / ".mifal" / "config.yaml").read_text())
    assert cfg["runtime"] == {"env_allow": ["TOKEN"], "learn_from_runs": False}
    assert "s3cret" not in (project.root / ".mifal" / "config.yaml").read_text()
    env = api.get(f"{R}/env")
    assert env.status_code == 200 and "s3cret" not in env.text
    assert [(c["name"], c["allowed"], c["in_dotenv"]) for c in env.json()] == [("DB", False, True), ("TOKEN", True, True)]
    assert api.put(f"{R}/settings", json={"env_allow": ["bad name"]}).status_code == 422
    assert api.put(f"{R}/settings", json={"env_allow": [f"V{n}" for n in range(51)]}).status_code == 422
    cleared = api.put(f"{R}/settings", json={}).json()
    assert cleared["overrides"]["env_allow"] == [] and cleared["overrides"]["learn_from_runs"] is None
    assert cleared["effective"]["learn_from_runs"] is True
    assert "runtime" not in yaml.safe_load((project.root / ".mifal" / "config.yaml").read_text() or "{}")


def test_learn_from_runs_inherits_global(api, project) -> None:
    import mifal.home as home_mod

    assert api.get("/api/settings").status_code == 200
    g = api.get("/api/settings").json()
    assert g["learn_from_runs"] is True
    put = api.put("/api/settings", json={**g, "learn_from_runs": False})
    assert put.status_code == 200 and put.json()["learn_from_runs"] is False
    assert api.get(f"{R}/settings").json()["effective"]["learn_from_runs"] is False
    api.put(f"{R}/settings", json={"learn_from_runs": True})
    assert api.get(f"{R}/settings").json()["effective"]["learn_from_runs"] is True
    assert home_mod.load_global_settings(home_mod.home_dir()).learn_from_runs is False


def test_explore_mode_body(api, stub) -> None:
    assert api.post(f"{R}/explore").status_code == 200
    assert api.post(f"{R}/explore", json={"mode": "verify"}).status_code == 200
    assert api.post(f"{R}/explore", json={"mode": "bogus"}).status_code == 422
    assert [c for c in stub[0].calls if c[0] == "explore"] == [("explore", None)] * 2


def test_explore_passes_mode_when_supported(api, stub) -> None:
    seen: list[str] = []

    async def start_explore(mode: str = "full"):
        seen.append(mode)
        return stub[0]._summary("explore")

    stub[0].start_explore = start_explore  # type: ignore[method-assign]
    api.post(f"{R}/explore")
    api.post(f"{R}/explore", json={"mode": "verify"})
    assert seen == ["full", "verify"]


def test_setup_log_route(api, project, stub) -> None:
    ctx = ctx_of(api)
    write_run(project, ctx.engine, "5", 1, status="succeeded")
    assert api.get(f"{R}/runs/5/1/setup.log").status_code == 404
    (RuntimePaths(project).run_dir("5", 1) / "setup.log").write_text("installing…\nok\n")
    r = api.get(f"{R}/runs/5/1/setup.log")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain") and r.text == "installing…\nok\n"
    assert api.get(f"{R}/runs/5/9/setup.log").status_code == 404


# ---- hub ---------------------------------------------------------------------------------------------


def test_hub_migrates_and_reverifies(project, web_dist, monkeypatch) -> None:
    from mifal import hub as hub_mod

    calls: list = []
    monkeypatch.setattr(profile_mod, "migrate_phase6", lambda p, store, engine: calls.append(p.root) or ["Rebound a workflow"])
    with app_client(project, web_dist, runtime_factory=stub_factory([])) as c:
        assert calls == [project.root]
        ctx = ctx_of(c)
        rt = ctx.runtime

        class FakeGit:
            def __init__(self) -> None:
                self.fetched: list[str] = []

            def fetch(self, branch: str) -> None:
                self.fetched.append(branch)

        git = FakeGit()
        rt.ports.git = git  # type: ignore[union-attr]
        rt.is_owner = True  # type: ignore[union-attr]
        verified: list[bool] = []

        async def maybe_reverify(git_fetched: bool = False):
            verified.append(git_fetched)

        rt.maybe_reverify = maybe_reverify  # type: ignore[union-attr]
        hub = c.app.state.hub
        c.portal.call(hub._check_profile, ctx)
        assert git.fetched == ["main"] and verified == [True]
        rt.is_owner = False  # type: ignore[union-attr]
        c.portal.call(hub._check_profile, ctx)
        assert git.fetched == ["main"]  # an observer never fetches or re-verifies
    assert hub_mod.REVERIFY_INTERVAL_S == 900


def test_hub_survives_failing_migration(project, web_dist, monkeypatch) -> None:
    def boom(p, store, engine):
        raise RuntimeError("nope")

    monkeypatch.setattr(profile_mod, "migrate_phase6", boom)
    with app_client(project, web_dist, runtime_factory=stub_factory([])) as c:
        assert c.get(f"{R}/runtime").status_code == 200


# ---- board ---------------------------------------------------------------------------------------------


def test_environment_review_on_the_card(project, api) -> None:
    engine = ctx_of(api).engine
    save_workflow(project, engine, "p6", activate=True)
    add_issue(engine, 1)
    rev = StepReview(kind="environment", target="__setup__", diagnosis_md="no uv", env_needed=["TOKEN"], comment_id=5)
    rec = write_run(
        project, engine, "1", 1, status="waiting", workflow_id="p6", started_at=iso_ago(50),
        steps=[
            step(1, "nope-not-in-graph", "Repair setup", "repair", status="succeeded"),
            step(2, "__setup__", "Environment problem", "review", status="waiting", review=rev, started_at=iso_ago(10)),
        ],
        active=["__setup__"],
    )
    rec.waiting_step = rec.steps[1].id
    save_record(RuntimePaths(project), rec)
    RunIndex(project, engine).upsert(rec)
    with Session(engine) as s:
        row = s.get(IssueRow, 1)
        row.workflow_id = "p6"
        s.add(row)
        s.commit()
    board = build_board(project, engine, StubRuntime(project, engine, EventBus()), "p6")
    card = board.cards[0]
    assert card.column == "review"
    assert card.run.review.kind == "environment" and card.run.review.node_name == "Environment problem"
    assert card.run.review.comment_url == "u#issuecomment-5"
    # a running synthetic repair step on a node id the graph lacks does not break the board either
    rec.status, rec.waiting_step = "running", None
    rec.steps[1].status = "succeeded"
    rec.active = ["nope-not-in-graph"]
    save_record(RuntimePaths(project), rec)
    RunIndex(project, engine).upsert(rec)
    again = build_board(project, engine, StubRuntime(project, engine, EventBus()), "p6")
    assert again.cards[0].column in {c.id for c in again.columns}
    assert GlobalSettings().learn_from_runs is True
