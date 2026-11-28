"""Phase 6, S3: env allow-list, Claude memory writer, knowledge store, CLAUDE.md PR, retro, API, settings, board
(docs/repo-knowledge.md §8, §9)."""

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

from mifal import claude_memory, envvars, knowledge
from mifal import profile as profile_mod
from mifal import settings as settings_mod
from sqlmodel import Session

from mifal.board import build_board
from mifal.config import load_project
from mifal.db import IssueRow, create_tables, make_engine
from mifal.github.fake import FakeGitHub
from mifal.knowledge import KnowledgeStore, NothingApproved, WrongStatus, apply_claude_md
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
    KnowledgeItem,
    KnowledgeSource,
    LearningDraft,
    RepoProfile,
    RepoSettings,
    RunRecord,
    StepReview,
    UpdateKnowledgeRequest,
)
from mifal.vcs.git import GitCli


def aio(fn):
    """Run an async test body to completion (the suite has no async plugin)."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return wrapper


def draft(title: str, body: str = "Body.", **kw) -> LearningDraft:
    kw.setdefault("destination", "claude_md")
    return LearningDraft(title=title, body_md=body, **kw)


def item(title: str = "T", body: str = "Body.", **kw) -> KnowledgeItem:
    kind = kw.pop("kind", "learning")
    dest = kw.pop("destination", "claude_md")
    return KnowledgeItem(
        id="k20261122T153000-ab12", kind=kind, title=title, body_md=body, suggested_destination=dest,
        destination=dest, name="t", created_at="2026-11-22T15:30:00+00:00", **kw,
    )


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


def test_write_note_appends_and_never_overwrites(project, claude_dir) -> None:
    mem = claude_memory.memory_dir(project.root)
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("# Memory\n- [User note](user.md) — mine")  # no trailing newline
    (mem / "user.md").write_text("mine")
    it = item("Deploy host", "ssh into prod-1", destination="memory", memory_type="reference", description="Where to deploy")
    it.name = "deploy-host"
    first = claude_memory.write_note(project.root, it)
    second = claude_memory.write_note(project.root, it)
    assert (first, second) == ("mifal-deploy-host.md", "mifal-deploy-host-2.md")
    text = (mem / first).read_text()
    assert text.startswith("---\nname: \"deploy-host\"\ndescription: \"Where to deploy\"\nmetadata:\n  type: reference\n")
    assert "  source: mifal\n  mifal_item: k20261122T153000-ab12\n---\n\nssh into prod-1\n" in text
    index = (mem / "MEMORY.md").read_text()
    assert index.startswith("# Memory\n- [User note](user.md) — mine\n")  # existing lines untouched
    assert index.endswith("- [Deploy host](mifal-deploy-host-2.md) — Where to deploy (mifal)\n")
    assert index.count("(mifal)") == 2
    assert (mem / "user.md").read_text() == "mine"
    assert claude_memory.index_titles(project.root) == ["User note", "Deploy host", "Deploy host"]


def test_write_note_creates_index(project) -> None:
    it = item("A fact", "line one\nline two", destination="memory")
    claude_memory.write_note(project.root, it)
    index = (claude_memory.memory_dir(project.root) / "MEMORY.md").read_text()
    assert index.startswith("# Memory index\n\n- [A fact](mifal-t.md) — line one (mifal)")
    assert claude_memory.index_titles(project.root) == ["A fact"]


def test_index_titles_missing(project) -> None:
    assert claude_memory.index_titles(project.root) == []


# ---- store ---------------------------------------------------------------------------------------


def test_add_drafts_dedupe_and_cap(project) -> None:
    changes: list[int] = []
    store = KnowledgeStore(project, lambda: changes.append(1))
    (project.root / "CLAUDE.md").write_text("# Repo\n\n## Testing\n\n- **Run pytest with uv**: use `uv run pytest`.\n")
    mem = claude_memory.memory_dir(project.root)
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("# Memory\n- [Deploy Host!](deploy.md) — x\n")
    src = KnowledgeSource(ticket="7", seq=1, issue_title="Seven")
    ids = store.add_drafts(
        [draft("Needs Redis"), draft("needs  redis!"), draft("run pytest WITH uv"), draft("Testing"),
         draft("deploy host"), draft("Fresh one", destination="claude_md", section="Gotchas")],
        src,
    )
    assert len(ids) == 2 and changes
    items = {i.title: i for i in store.list()}
    assert set(items) == {"Needs Redis", "Fresh one"}
    fresh = items["Fresh one"]
    assert fresh.status == "pending" and fresh.suggested_destination == fresh.destination == "claude_md"
    assert fresh.section == "Gotchas" and fresh.source == src and fresh.name == "fresh-one"
    assert fresh.id.startswith("k") and (project.mifal_dir / "knowledge" / "items" / f"{fresh.id}.json").is_file()
    # a rejected item may be proposed again; a pending one may not
    store.reject(items["Needs Redis"].id)
    assert len(store.add_drafts([draft("Needs Redis")], None)) == 1
    assert store.add_drafts([draft("needs redis")], None) == []
    many = store.add_drafts([draft(f"Fact number {n}") for n in range(15)], None)
    assert len(many) == knowledge.MAX_DRAFTS_PER_CALL
    assert "Fact number 0" in store.existing_titles() and "Run pytest with uv" in store.existing_titles()
    assert "Deploy Host!" in store.existing_titles()


def test_counts_and_status_flow(project) -> None:
    store = KnowledgeStore(project)
    a, b, c = store.add_drafts([
        draft("Mem", destination="memory"), draft("Doc", destination="claude_md"), draft("Rejectme"),
    ], None)
    assert store.counts().pending == 3
    mem = store.approve(a)
    assert mem.status == "applied" and mem.applied_ref == "mifal-mem.md" and mem.applied_at and mem.decided_at
    assert (claude_memory.memory_dir(project.root) / "mifal-mem.md").is_file()
    doc = store.approve(b)
    assert doc.status == "approved" and doc.applied_ref is None
    assert store.reject(c).status == "rejected"
    counts = store.counts()
    assert (counts.pending, counts.approved, counts.applied) == (0, 1, 1)
    for bad in (store.approve, store.reject):
        with pytest.raises(WrongStatus):
            bad(a)
    with pytest.raises(WrongStatus):
        store.approve(c)
    with pytest.raises(WrongStatus):
        store.update(c, UpdateKnowledgeRequest(title="x"))
    with pytest.raises(KeyError):
        store.get("k20200101T000000-0000")
    with pytest.raises(KeyError):
        store.get("../etc/passwd")


def test_memory_failure_then_retry(project, monkeypatch) -> None:
    store = KnowledgeStore(project)
    (a,) = store.add_drafts([draft("Mem", destination="memory")], None)

    def boom(root, it):
        raise PermissionError("read-only")

    with monkeypatch.context() as m:  # never monkeypatch.undo(): it would drop the conftest MIFAL_CLAUDE_DIR too
        m.setattr(claude_memory, "write_note", boom)
        failed = store.approve(a)
    assert failed.status == "failed" and "read-only" in (failed.error or "")
    assert store.approve(a).status == "applied"
    assert store.get(a).error is None


def test_update_rules(project) -> None:
    store = KnowledgeStore(project)
    (a,) = store.add_drafts([draft("Doc", destination="claude_md", section="Testing")], None)
    out = store.update(a, UpdateKnowledgeRequest(title="New title", body_md="New body", section="Setup", memory_type="reference"))
    assert (out.title, out.body_md, out.section, out.memory_type, out.name) == ("New title", "New body", "Setup", "reference", "new-title")
    assert out.suggested_destination == "claude_md"
    with pytest.raises(ValueError):
        store.update(a, UpdateKnowledgeRequest(body_md="x" * 8001))
    store.approve(a)
    flipped = store.update(a, UpdateKnowledgeRequest(destination="memory"))  # approved claude_md -> memory: decide again
    assert flipped.destination == "memory" and flipped.status == "pending" and flipped.suggested_destination == "claude_md"
    assert store.approve(a).status == "applied"
    # drafts: 24000 cap, claude_md only
    draft_id = store.add_claude_md_draft("# CLAUDE\n\nHello", None)
    assert draft_id and store.add_claude_md_draft("again", None) is None and store.add_claude_md_draft("  ", None) is None
    assert store.update(draft_id, UpdateKnowledgeRequest(body_md="y" * 9000)).body_md == "y" * 9000
    with pytest.raises(ValueError):
        store.update(draft_id, UpdateKnowledgeRequest(destination="memory"))


# ---- apply_claude_md -------------------------------------------------------------------------------


def test_apply_no_file_draft_becomes_the_file() -> None:
    d = item("CLAUDE.md draft", "# Proj\n\nStuff", kind="claude_md_draft")
    assert apply_claude_md(None, [d]) == "# Proj\n\nStuff\n"
    out = apply_claude_md("  \n", [d, item("Trap", "Careful", section="Gotchas")])
    assert out == "# Proj\n\nStuff\n\n## Gotchas\n\n- **Trap**: Careful\n"


def test_apply_draft_appended_under_from_mifal() -> None:
    d = item("CLAUDE.md draft", "More facts", kind="claude_md_draft")
    out = apply_claude_md("# Proj\n\nText\n", [d])
    assert out == "# Proj\n\nText\n\n## From mifal\n\nMore facts\n"
    again = apply_claude_md(out, [item("CLAUDE.md draft", "Even more", kind="claude_md_draft")])
    assert again.count("## From mifal") == 1 and again.endswith("More facts\n\nEven more\n")


def test_apply_learning_sections() -> None:
    current = (
        "# Proj\n\n## Testing\n\nSome intro.\n\n- **Existing**: a\n\n## Setup\n\n- one\n\n```\n## Notes\n```\n"
    )
    items = [
        item("Run uv", "Use `uv run pytest`.\nSecond line.\n\nThird after blank", section="testing"),
        item("Plain", "Goes to notes"),
        item("Another", "also notes"),
        item("Setup thing", "do x", section="Setup"),
    ]
    out = apply_claude_md(current, items)
    assert "- **Existing**: a\n- **Run uv**: Use `uv run pytest`.\n  Second line.\n\n  Third after blank\n" in out
    assert out.count("## Notes") == 2 and "## Notes\n\n- **Plain**: Goes to notes\n- **Another**: also notes\n" in out
    assert out.index("## Setup") < out.index("- **Setup thing**") < out.rindex("## Notes")
    assert out.endswith("\n") and not out.endswith("\n\n")


def test_apply_section_after_paragraph_and_empty_heading() -> None:
    out = apply_claude_md("## Commands\n\nRun things.\n\n## Other\n", [item("X", "y", section="Commands")])
    assert out == "## Commands\n\nRun things.\n\n- **X**: y\n\n## Other\n"
    out2 = apply_claude_md("## Commands\n", [item("X", "y", section="Commands")])
    assert out2 == "## Commands\n\n- **X**: y\n"


def test_claude_md_titles() -> None:
    text = "# Title\n## Sec\n- **Bold one**: x\n* **Other:** y\n```\n# not a heading\n```\n"
    assert knowledge.claude_md_titles(text) == ["Title", "Sec", "Bold one", "Other"]


# ---- CLAUDE.md PR ---------------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    bare = make_repo(root)
    from mifal.initialize import seed_repo

    seed_repo(load_project(root))
    return load_project(root), bare


def test_open_pr_with_real_git_and_fake_github(repo) -> None:
    project, bare = repo
    git, gh = GitCli(project.root), FakeGitHub(state=FakeGitHubState())
    store = KnowledgeStore(project)
    with pytest.raises(NothingApproved):
        store.open_claude_md_pr(git, gh, "main")
    src = KnowledgeSource(ticket="174", seq=2, node_name="Coder", issue_title="Fix")
    a, b, c = store.add_drafts(
        [draft("Use uv", "`uv run pytest`", section="Testing"), draft("Cache dir", "~/.cache", destination="claude_md"),
         draft("Left out")], src,
    )
    store.add_claude_md_draft("# Proj\n\nGenerated overview", KnowledgeSource(ticket="explore", seq=3))
    for i in (a, b):
        store.approve(i)
    (d,) = [i.id for i in store.list() if i.kind == "claude_md_draft"]
    store.approve(d)
    result = store.open_claude_md_pr(git, gh, "main")
    assert set(result.items) == {a, b, d} and result.pr.number >= 1
    pr = gh.list_prs("mifal/knowledge-", "open")[0]
    assert pr.base == "main" and pr.head.startswith("mifal/knowledge-") and pr.title == "docs: update CLAUDE.md (mifal knowledge)"
    assert "Testing: Use uv" in pr.body and "issue #174, run 2, step Coder" in pr.body and "explorer run 3" in pr.body
    for i in (a, b, d):
        got = store.get(i)
        assert got.status == "applied" and got.pr and got.pr.number == pr.number and got.applied_ref == pr.url
    assert store.get(c).status == "pending"
    # the branch is on origin with the new file; the main checkout and the worktree are untouched
    sh("git", "fetch", "origin", cwd=project.root)
    shown = sh("git", "show", f"origin/{pr.head}:CLAUDE.md", cwd=project.root)
    assert shown.startswith("# Proj\n\nGenerated overview") and "- **Use uv**: `uv run pytest`" in shown
    assert not (project.root / "CLAUDE.md").exists()
    assert not (project.mifal_dir / "runtime" / "knowledge" / "worktree").exists()
    assert "mifal/knowledge-" not in sh("git", "branch", "--list", cwd=project.root)
    log = sh("git", "log", "-1", "--format=%s", f"origin/{pr.head}", cwd=project.root)
    assert log == "docs: update CLAUDE.md (mifal knowledge)"


def test_open_pr_error_keeps_items_approved(repo) -> None:
    project, _ = repo
    git, gh = GitCli(project.root), FakeGitHub(state=FakeGitHubState())
    store = KnowledgeStore(project)
    (a,) = store.add_drafts([draft("Fact")], None)
    store.approve(a)
    with pytest.raises(GitError):
        store.open_claude_md_pr(git, gh, "no-such-branch")
    got = store.get(a)
    assert got.status == "approved" and got.error
    result = store.open_claude_md_pr(git, gh, "main")  # retry works, clears the error
    assert result.items == [a] and store.get(a).error is None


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
         "trigger": "failure", "evidence": ["01-tests"]},
        {"title": "Deploy box", "body_md": "ssh prod", "destination": "memory", "trigger": "failure", "evidence": ["01-tests"]},
    ]})
    task = retro.schedule(ex)
    assert task is not None and ex.record.retro is not None and ex.record.retro.status in ("running", "succeeded")
    await retro.wait_idle()
    r = ex.record.retro
    assert r is not None and r.status == "succeeded" and r.items == [] and r.cost_usd == pytest.approx(0.02)
    assert ex.record.cost_usd == pytest.approx(0.52) and r.finished_at
    assert ex.record.tokens.input > 0 and ex.record.tokens.output > 0  # the retro's tokens count, like its cost
    assert KnowledgeStore(project).list() == []  # the inbox is replaced by the brain's pending diff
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
async def test_retro_dedupes_known_titles(project, tmp_path) -> None:
    KnowledgeStore(project).add_drafts([draft("Use uv run")], None)
    ex, _ = _executor(project, tmp_path, {"learnings": [{"title": "use uv run", "body_md": "b", "trigger": "failure", "evidence": ["01-tests"]}]})
    retro.schedule(ex)
    await retro.wait_idle()
    assert ex.record.retro.status == "succeeded" and ex.record.retro.items == []
    assert "Use uv run" in (ex.paths.run_dir("9", 1) / "retro" / "prompt.md").read_text()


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
    assert KnowledgeStore(project).list() == []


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
    assert retro.parse_retro({"learnings": [{"title": "t", "body_md": "b", "trigger": "failure", "evidence": ["x"]}] * 7}) is not None  # truncated to 5
    assert len(retro.parse_retro({"learnings": [{"title": "t", "body_md": "b", "trigger": "failure", "evidence": ["x"]}] * 7}).learnings) == 5
    assert retro.parse_retro(None) is None and retro.parse_retro({"learnings": [{"x": 1}]}).learnings == []


# ---- API -------------------------------------------------------------------------------------------


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def test_knowledge_routes_flow(api, project, stub) -> None:
    store = KnowledgeStore(project)
    mem_id, doc_id, rej_id = store.add_drafts([
        draft("Mem fact", destination="memory"), draft("Doc fact", destination="claude_md"), draft("Reject me"),
    ], KnowledgeSource(ticket="3", seq=1))
    (project.root / "CLAUDE.md").write_text("# x\n")
    view = api.get(f"{R}/knowledge").json()
    assert view["counts"] == {"pending": 3, "approved": 0, "applied": 0}
    assert view["claude_md_exists"] is True and view["claude_md_pr"] is None and view["repo_public"] is None
    assert view["memory_dir"] == str(claude_memory.memory_dir(project.root))
    assert {i["id"] for i in view["items"]} == {mem_id, doc_id, rej_id}
    r = api.patch(f"{R}/knowledge/{doc_id}", json={"title": "Doc renamed", "section": "Setup"})
    assert r.status_code == 200 and r.json()["title"] == "Doc renamed" and r.json()["section"] == "Setup"
    assert api.patch(f"{R}/knowledge/{doc_id}", json={"destination": "memory"}).json()["destination"] == "memory"
    assert api.patch(f"{R}/knowledge/{doc_id}", json={"body_md": "x" * 8001}).status_code == 422
    assert api.patch(f"{R}/knowledge/{doc_id}", json={"destination": "bogus"}).status_code == 422
    a = api.post(f"{R}/knowledge/{mem_id}/approve")
    assert a.status_code == 200 and a.json()["status"] == "applied" and a.json()["applied_ref"] == "mifal-mem-fact.md"
    again = api.post(f"{R}/knowledge/{mem_id}/approve")
    assert again.status_code == 409 and again.json()["reason"] == "wrong_status"
    assert api.post(f"{R}/knowledge/{rej_id}/reject").json()["status"] == "rejected"
    assert api.post(f"{R}/knowledge/{rej_id}/reject").json()["reason"] == "wrong_status"
    assert api.patch(f"{R}/knowledge/{rej_id}", json={"title": "z"}).status_code == 409
    assert api.post(f"{R}/knowledge/k20200101T000000-0000/approve").status_code == 404
    assert api.post(f"{R}/knowledge/not-an-id/approve").status_code == 422
    pending = api.get(f"{R}/knowledge").json()
    assert pending["counts"] == {"pending": 1, "approved": 0, "applied": 1}
    assert len(pending["items"]) == 3
    r = api.post(f"{R}/knowledge/claude-md/pr")
    assert r.status_code == 409 and r.json()["reason"] == "nothing_approved"


def test_knowledge_view_history_cap(api, project) -> None:
    store = KnowledgeStore(project)
    ids = store.add_drafts([draft(f"Fact {n}") for n in range(10)], None)
    for _ in range(6):
        ids += store.add_drafts([draft(f"More {len(ids)}-{n}") for n in range(10)], None)
    for i in ids[:-3]:
        store.reject(i)
    view = api.get(f"{R}/knowledge").json()
    statuses = [i["status"] for i in view["items"]]
    assert statuses.count("pending") == 3 and statuses.count("rejected") == knowledge_history_cap()


def knowledge_history_cap() -> int:
    from mifal.api.knowledge_routes import HISTORY_LIMIT

    return HISTORY_LIMIT


def test_knowledge_pr_route_and_visibility(project, web_dist, stub, tmp_path) -> None:
    make_repo(project.root)
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as api:
        rt = stub[0]
        rt.ports = Ports(github=FakeGitHub(state=FakeGitHubState()), git=GitCli(project.root), agents=None, checks=None, fake=True)  # type: ignore[arg-type]
        rt.ports.github._state.repo.visibility = "public"  # type: ignore[union-attr]
        store = KnowledgeStore(project)
        (a,) = store.add_drafts([draft("Run it", "bare")], None)
        assert api.post(f"{R}/knowledge/{a}/approve").json()["status"] == "approved"
        view = api.get(f"{R}/knowledge").json()
        assert view["repo_public"] is True and view["counts"]["approved"] == 1
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["items"] == [a] and body["pr"]["number"] >= 1
        view = api.get(f"{R}/knowledge").json()
        assert view["claude_md_pr"] == body["pr"] and view["counts"]["applied"] == 1
        assert view["items"][0]["pr"] == body["pr"]
        # 502 on git failure, items stay approved
        (b,) = store.add_drafts([draft("Second")], None)
        api.post(f"{R}/knowledge/{b}/approve")
        ctx_of(api).extra.clear()
        rt.ports.git = type("Broken", (), {"fetch": lambda self, br: (_ for _ in ()).throw(GitError("offline"))})()  # type: ignore[assignment]
        r = api.post(f"{R}/knowledge/claude-md/pr")
        assert r.status_code == 502 and "offline" in r.json()["detail"]
        assert store.get(b).status == "approved" and "offline" in (store.get(b).error or "")


def test_knowledge_pr_without_github(api) -> None:
    store = KnowledgeStore(ctx_of(api).project)
    (a,) = store.add_drafts([draft("Run it")], None)
    api.post(f"{R}/knowledge/{a}/approve")
    stub_rt = ctx_of(api).runtime
    stub_rt.ports.git = None  # type: ignore[union-attr]
    r = api.post(f"{R}/knowledge/claude-md/pr")
    assert r.status_code == 409 and r.json()["reason"] == "github_not_configured"


def test_knowledge_sse_event_and_badge(api, project) -> None:
    ctx = ctx_of(api)
    events: list[dict] = []
    ctx.bus.parent.publish = events.append  # type: ignore[method-assign]
    store = KnowledgeStore(project)
    store.add_drafts([draft("One"), draft("Two")], None)
    assert api.get("/api/repos").json()["repos"][0]["knowledge_pending"] == 2
    (first, *_rest) = [i.id for i in store.list()]
    api.post(f"{R}/knowledge/{first}/reject")
    assert {"type": "knowledge", "repo": "test"} in events and {"type": "repos"} in events
    assert api.get("/api/repos").json()["repos"][0]["knowledge_pending"] == 1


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


def test_ids_never_collide_within_one_second(project, monkeypatch) -> None:
    import itertools

    from mifal import knowledge

    suffixes = itertools.chain(["aaaa", "aaaa", "aaaa"], itertools.repeat("bbbb"))
    monkeypatch.setattr(knowledge.secrets, "token_hex", lambda n: next(suffixes) if n == 2 else "x" * (2 * n))
    frozen = knowledge._now()
    monkeypatch.setattr(knowledge, "_now", lambda: frozen)
    store = KnowledgeStore(project)
    ids = store.add_drafts([draft("One"), draft("Two")], None)
    assert len(set(ids)) == 2 and len(store.list()) == 2  # the second draft drew a used id and retried
