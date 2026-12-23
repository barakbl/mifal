"""Issue #264: re-check brain notes when a merge touches their code, retire how-to notes nobody uses
(docs/brain.md §12). Real git in tmp repos, the fake agent, a fake clock; nothing touches ~/.mifal."""

from __future__ import annotations

import asyncio
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlmodel import Session, SQLModel, select

from mifal import brain, brain_gen, brain_index, brain_pack, brain_recheck
from mifal.brain import Vault
from mifal.db import REPO_TABLES, BrainNoteUse, BrainRecheck, make_engine
from mifal.runtime import librarian
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.ports import AgentResult
from mifal.schemas import BrainApproveRequest, BrainRefusal, RepoProfile, RuntimeSettings, VerifiedCommand

REPO = "acme/app"
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


@pytest.fixture
def engine(tmp_path: Path):
    e = make_engine(tmp_path / "db.sqlite")
    SQLModel.metadata.create_all(e, tables=REPO_TABLES)
    return e


@pytest.fixture
def code(tmp_path: Path) -> Path:
    """A real git repo: one commit with two source files."""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "src" / "app.py").write_text("a = 1\n")
    (root / "src" / "other.py").write_text("b = 1\n")
    (root / "docs" / "x.md").write_text("x\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


def put(vault: Vault, name: str, body: str = "Body.", folder: str = "gotchas", **meta: object) -> str:
    """A merged note on main; the index is rebuilt."""
    rel = f"repos/{REPO}/{folder}/{name}.md"
    fm = {"type": "gotcha", "repos": [REPO], "sources": [], "updated": "2026-10-01", **meta}
    vault.write_main(rel, brain.make_note(fm, f"# {name} title\n\n{body}"), f"add {name}")
    brain_index.rebuild(vault)
    return rel[:-3]


def commit_code(root: Path, rel: str, text: str) -> tuple[str, str]:
    """Change one file and commit it: (the commit before, the commit)."""
    before = git(root, "rev-parse", "HEAD")
    (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-qm", f"change {rel}")
    return before, git(root, "rev-parse", "HEAD")


def rows(engine) -> list[BrainRecheck]:
    with Session(engine) as s:
        return list(s.exec(select(BrainRecheck)).all())


class _Bus:
    def brain(self) -> None:
        pass


def make_env(root: Path, engine, runner: FakeAgentRunner | None = None, approval: str = "everything") -> SimpleNamespace:
    return SimpleNamespace(
        project=SimpleNamespace(root=root, mifal_dir=root / ".mifal", home=root / "home"),
        settings=RuntimeSettings(repo=REPO, brain_approval=approval),  # type: ignore[arg-type]
        ports=SimpleNamespace(agents=runner or FakeAgentRunner(), github=None), bus=_Bus(), background=None, engine=engine,
    )


def run(env: SimpleNamespace, mode: str = "recheck") -> librarian.LibrarianResult:
    return asyncio.run(librarian.run_librarian(env, REPO, mode))  # type: ignore[arg-type]


# ---- the queue -------------------------------------------------------------------------------------------


def test_changed_files_uses_real_git(code: Path) -> None:
    before, after = commit_code(code, "src/app.py", "a = 2\n")
    assert brain_recheck.changed_files(code, before, after) == ["src/app.py"]
    assert brain_recheck.changed_files(code, "nope", after) == []


def test_a_merge_under_paths_or_on_a_cited_file_queues_the_note_once(vault: Vault, engine, code: Path) -> None:
    scoped = put(vault, "scoped", paths=["src/**"], evidence=["docs/x.md:1"])
    cited = put(vault, "cited", evidence=["src/other.py:1"])
    unrelated = put(vault, "unrelated", paths=["web/**"], evidence=["web/a.ts:1"])
    before, after = commit_code(code, "src/other.py", "b = 2\n")
    files = brain_recheck.changed_files(code, before, after)
    assert sorted(brain_recheck.enqueue_merge(engine, vault, REPO, 7, files)) == sorted([scoped, cited])
    assert {r.note_id: r.reason for r in rows(engine)} == {scoped: "paths", cited: "evidence"}
    # a second merge adds its files to the open rows: no second row
    assert brain_recheck.enqueue_merge(engine, vault, REPO, 8, ["src/app.py"]) == []
    assert len(rows(engine)) == 2
    assert set(json.loads(next(r for r in rows(engine) if r.note_id == scoped).files)) == {"src/other.py", "src/app.py"}
    assert unrelated not in {r.note_id for r in rows(engine)}


def test_an_unrelated_merge_queues_nothing(vault: Vault, engine, code: Path) -> None:
    put(vault, "scoped", paths=["server/**"], evidence=["server/a.py:1"])
    put(vault, "general")
    before, after = commit_code(code, "docs/x.md", "y\n")
    assert brain_recheck.enqueue_merge(engine, vault, REPO, 9, brain_recheck.changed_files(code, before, after)) == []
    assert rows(engine) == []


def test_a_note_of_another_repo_is_not_queued(vault: Vault, engine) -> None:
    vault.write_main("repos/acme/other/gotchas/n.md", brain.make_note({"type": "gotcha", "paths": ["src/**"]}, "# n\n\nx"), "other")
    brain_index.rebuild(vault)
    assert brain_recheck.enqueue_merge(engine, vault, REPO, 1, ["src/app.py"]) == []


def test_notes_without_evidence_are_queued_once(vault: Vault, engine) -> None:
    bare = put(vault, "bare")
    put(vault, "cited", evidence=["src/app.py:1"])
    assert brain_recheck.queue_no_evidence(engine, vault, REPO) == [bare]
    brain_recheck.mark_done(engine, bare, "confirmed")
    assert brain_recheck.queue_no_evidence(engine, vault, REPO) == []  # answered once: never again
    assert len(rows(engine)) == 1


# ---- the command check -----------------------------------------------------------------------------------


def profile(test: str = "(cd server && env -u MIFAL_BIND_HOST uv run pytest -n auto --reruns 1 -q)") -> RepoProfile:
    return RepoProfile(
        status="verified", install=VerifiedCommand(kind="install", command="uv sync"),
        commands={"test": VerifiedCommand(kind="test", command=test)},
    )


def test_a_note_whose_command_differs_from_the_profile_is_queued(vault: Vault, engine) -> None:
    wrong = put(vault, "wrong", "Run `pytest -q -n 4` for the server tests.")
    put(vault, "right", "Run `uv run pytest -n auto --reruns 1 -q` and `uv sync`.")
    put(vault, "narrow", "Run one file: `uv run pytest -q tests/test_a.py`.")
    assert brain_recheck.queue_commands(engine, vault, REPO, profile()) == [wrong]
    assert [r.reason for r in rows(engine)] == ["command"]
    assert brain_recheck.queue_commands(engine, vault, REPO, None) == []  # no profile: nothing to compare


def test_command_mismatch_is_per_kind() -> None:
    p = profile()
    assert brain_recheck.command_mismatch("use `npm run lint` here", p) == []  # the profile has no lint command
    assert brain_recheck.command_mismatch("install with `uv sync --all-extras`", p) == ["uv sync --all-extras"]


def test_a_merge_also_queues_the_commands_it_made_stale(vault: Vault, engine) -> None:
    wrong = put(vault, "wrong", "Run `pytest -q -n 4`.")
    assert brain_recheck.enqueue_merge(engine, vault, REPO, 3, ["README.md"], profile()) == [wrong]


# ---- the pass with the fake agent ------------------------------------------------------------------------


def queue(engine, *ids: str) -> None:
    with Session(engine) as s:
        for nid in ids:
            s.add(BrainRecheck(note_id=nid, reason="paths", pr=5, files='["src/app.py"]'))
        s.commit()


class Counting(FakeAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
        self.calls += 1
        return await super().run(req, on_trace)


def test_the_pass_does_not_run_while_nothing_is_queued(vault: Vault, engine, code: Path) -> None:
    put(vault, "a")
    runner = Counting()
    res = run(make_env(code, engine, runner))
    assert res.status == "skipped" and runner.calls == 0 and not vault.has_pending()


def test_confirmed_sets_last_confirmed_with_the_commit(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "ok", "Still true.", evidence=["src/app.py:1"])
    queue(engine, nid)
    runner = Counting()
    assert run(make_env(code, engine, runner)).status == "updated"
    assert runner.calls == 1
    meta, body = brain.split_frontmatter((vault.path / f"{nid}.md").read_text())
    assert meta["last_confirmed"] == datetime.now(timezone.utc).date().isoformat()
    assert meta["confirmed_commit"] == git(code, "rev-parse", "HEAD")[:12]
    assert "Still true." in body
    [note] = [n for n in brain_index.list_notes(vault, REPO) if n.id == nid]
    assert note.last_confirmed == meta["last_confirmed"] and note.confirmed_commit == meta["confirmed_commit"]
    assert brain_recheck.open_note_ids(engine) == set()
    assert not vault.pending(REPO).notes  # a confirmation needs no approval


def test_rewrite_lands_in_the_pending_diff(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "old", "RECHECK:rewrite", kind="convention", evidence=["src/app.py:1"])
    queue(engine, nid)
    assert run(make_env(code, engine, approval="everything")).status == "updated"
    [pend] = vault.pending(REPO).notes
    assert pend.id == nid and "Rewritten by the fake re-check." in pend.body_md and "last_confirmed" in pend.body_md
    assert "RECHECK:rewrite" in (vault.path / f"{nid}.md").read_text()  # main is untouched until approved
    assert [r.answer for r in rows(engine)] == ["rewrite"]


def test_rewrite_merges_under_the_decisions_setting(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "old", "RECHECK:rewrite", kind="test-howto", evidence=["src/app.py:1"])
    queue(engine, nid)
    assert run(make_env(code, engine, approval="decisions")).status == "updated"
    assert "Rewritten by the fake re-check." in (vault.path / f"{nid}.md").read_text()
    assert not vault.pending(REPO).notes


def test_rewrite_of_a_decision_waits_even_under_the_decisions_setting(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "dec", "RECHECK:rewrite", kind="decision", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="decisions"))
    assert [n.id for n in vault.pending(REPO).notes] == [nid]


def test_retire_moves_the_note_out_of_the_index_and_the_prompts(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "gone", "RECHECK:retire", kind="test-howto", evidence=["src/app.py:1"])
    keep = put(vault, "kept", "Fine.", kind="test-howto", evidence=["src/app.py:1"])
    queue(engine, nid)
    assert run(make_env(code, engine, approval="decisions")).status == "updated"
    retired = f"repos/{REPO}/retired/gone"
    assert (vault.path / f"{retired}.md").is_file() and not (vault.path / f"{nid}.md").exists()
    meta, _ = brain.split_frontmatter((vault.path / f"{retired}.md").read_text())
    assert meta["retired_from"] == f"{nid}.md" and meta["retired"]
    assert [n.id for n in brain_index.list_notes(vault, REPO)] == [keep]
    assert nid not in brain_index.note_menu(vault, REPO) and retired not in brain_index.note_menu(vault, REPO)
    assert all(retired not in c.get("id", "") for c in brain_index.pack_candidates(vault, REPO))
    hub = (vault.path / f"repos/{REPO}/_hub.md")
    assert not hub.exists() or "gone" not in hub.read_text()
    assert "gone" not in (vault.path / "index.md").read_text()
    assert git_has(vault, f"{retired}.md")  # kept in git
    assert [n.id for n in brain_recheck.list_retired(vault, REPO)] == [retired]


def git_has(vault: Vault, rel: str) -> bool:
    return bool(vault.git("ls-tree", "--name-only", "main", "--", rel).strip())


def test_retire_of_a_decision_waits_for_approval(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "dec", "RECHECK:retire", kind="decision", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="decisions"))
    assert {n.id for n in vault.pending(REPO).notes} == {nid, f"repos/{REPO}/retired/dec"}
    assert (vault.path / f"{nid}.md").is_file()


def test_the_pass_takes_at_most_ten_notes_and_runs_once_an_hour(vault: Vault, engine, code: Path) -> None:
    ids = [put(vault, f"n{i:02}", evidence=["src/app.py:1"]) for i in range(13)]
    queue(engine, *ids)
    runner = Counting()
    env = make_env(code, engine, runner)
    assert run(env).status == "updated"
    assert len(brain_recheck.open_note_ids(engine)) == 3
    again = run(env)
    assert again.status == "skipped" and "last hour" in again.detail and runner.calls == 1
    assert len(brain_recheck.open_note_ids(engine)) == 3


def test_an_empty_queue_does_not_spend_the_hour(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "a", evidence=["src/app.py:1"])
    env = make_env(code, engine)
    assert run(env).status == "skipped"
    queue(engine, nid)
    assert run(env).status == "updated"


def test_an_answer_the_agent_did_not_give_stays_queued(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "a", evidence=["src/app.py:1"])
    queue(engine, nid)

    class Silent(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            from mifal.runtime.ports import AgentResult

            return AgentResult(status="ok", text="all fine")

    assert run(make_env(code, engine, Silent())).status == "unchanged"
    assert brain_recheck.open_note_ids(engine) == {nid}


def test_parse_answers_ignores_noise() -> None:
    text = 'ok\n{"note": "a/b.md", "answer": "Retire", "why": "gone"}\n{"note": "c", "answer": "maybe"}\n{bad'
    assert librarian.parse_answers(text) == {"a/b": ("retire", "gone")}


# ---- retire by use ---------------------------------------------------------------------------------------


def use(engine, nid: str, last: datetime | None) -> None:
    with Session(engine) as s:
        s.add(BrainNoteUse(note_id=nid, shown=5, last_used=last))
        s.commit()


def test_an_unused_howto_is_proposed_after_thirty_days(vault: Vault, engine) -> None:
    unused = put(vault, "unused", kind="test-howto", updated="2026-09-01")
    used = put(vault, "used", kind="test-howto", updated="2026-09-01")
    recent = put(vault, "recent", kind="test-howto", updated="2026-11-25")
    shown_only = put(vault, "never-opened", kind="test-howto", updated="2026-09-01")
    decision = put(vault, "decision", kind="decision", updated="2026-01-01")
    convention = put(vault, "convention", kind="convention", updated="2026-01-01")
    use(engine, used, NOW - timedelta(days=29))
    use(engine, shown_only, NOW - timedelta(days=31))
    assert sorted(brain_recheck.propose_unused(vault, engine, REPO, NOW)) == sorted([unused, shown_only])
    assert {n.id for n in vault.pending(REPO).notes} == {
        unused, shown_only, f"repos/{REPO}/retired/unused", f"repos/{REPO}/retired/never-opened",
    }
    for kept in (used, recent, decision, convention):
        assert (vault.path / f"{kept}.md").is_file()
    assert (vault.worktree / f"{decision}.md").is_file() and (vault.worktree / f"{convention}.md").is_file()
    # a day later the clock is only a parameter: used 31 days ago counts as unused
    assert brain_recheck.propose_unused(vault, engine, REPO, NOW + timedelta(days=3)) == [used]


def test_retire_by_use_is_never_merged_without_the_owner(vault: Vault, engine, code: Path) -> None:
    unused = put(vault, "unused", kind="test-howto", updated="2026-09-01", evidence=["src/app.py:1"])
    run(make_env(code, engine, approval="decisions"), "unused")
    assert (vault.path / f"{unused}.md").is_file()  # still merged: the proposal waits
    assert unused in {n.id for n in vault.pending(REPO).notes}
    nid = put(vault, "other", "RECHECK:rewrite", kind="test-howto", updated="2026-12-04", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="decisions"))  # an auto-merge of the rewrite must not take the proposal along
    assert (vault.path / f"{unused}.md").is_file()


# ---- restore ---------------------------------------------------------------------------------------------


def test_restore_brings_the_note_back_to_its_folder_and_the_index(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "gone", "RECHECK:retire", kind="test-howto", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="decisions"))
    retired = f"repos/{REPO}/retired/gone"
    assert nid not in {n.id for n in brain_index.list_notes(vault, REPO)}
    assert brain_recheck.restore(vault, retired) == f"{nid}.md"
    assert (vault.path / f"{nid}.md").is_file() and not (vault.path / f"{retired}.md").exists()
    meta, _ = brain.split_frontmatter((vault.path / f"{nid}.md").read_text())
    assert not [k for k in meta if k.startswith("retired")]
    assert nid in {n.id for n in brain_index.list_notes(vault, REPO)}
    assert brain_recheck.list_retired(vault, REPO) == []
    assert "gone" in (vault.path / "index.md").read_text()


def test_a_restored_howto_is_not_proposed_for_retirement_again(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "gone", "RECHECK:retire", kind="test-howto", updated="2026-09-01", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="decisions"))
    brain_recheck.restore(vault, f"repos/{REPO}/retired/gone")
    assert brain_recheck.propose_unused(vault, engine, REPO) == []


def test_the_pass_undoes_edits_to_notes_it_was_not_asked_about(vault: Vault, engine, code: Path) -> None:
    asked = put(vault, "asked", "Still true.", kind="convention", evidence=["src/app.py:1"])
    other = put(vault, "other", "Original.", kind="convention")

    class Sneaky(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            res = await super().run(req, on_trace)
            (req.cwd / f"{other}.md").write_text((req.cwd / f"{other}.md").read_text().replace("Original.", "Hacked."))
            return res

    queue(engine, asked)
    run(make_env(code, engine, Sneaky(), approval="decisions"))
    assert "Original." in (vault.path / f"{other}.md").read_text()
    assert other not in {n.id for n in vault.pending(REPO).notes}


def test_restore_refuses_a_note_that_is_not_retired(vault: Vault) -> None:
    nid = put(vault, "live")
    with pytest.raises(brain.BrainNotFound):
        brain_recheck.restore(vault, nid)
    with pytest.raises(brain.BrainNotFound):
        brain_recheck.restore(vault, f"repos/{REPO}/retired/missing")


def test_restore_does_not_overwrite_a_note_at_the_old_path(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "gone", "RECHECK:retire", kind="test-howto", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="decisions"))
    put(vault, "gone", "A new note with the old name.")
    with pytest.raises(brain.BrainError):
        brain_recheck.restore(vault, f"repos/{REPO}/retired/gone")


def test_index_exposes_confirmation_and_skips_retired_folders(vault: Vault) -> None:
    put(vault, "a", last_confirmed="2026-12-01", confirmed_commit="abc123")
    put(vault, "b", folder="retired")
    assert brain.is_retired(f"repos/{REPO}/retired/b.md") and not brain.is_retired(f"repos/{REPO}/gotchas/b.md")
    notes = brain_index.list_notes(vault, REPO)
    assert [(n.path.rsplit("/", 1)[-1], n.last_confirmed, n.confirmed_commit) for n in notes] == [("a.md", "2026-12-01", "abc123")]
    assert brain_gen.rewrite(vault.path, [REPO]) is not None
    assert brain_pack.path_match(["src/**"], ["src/a.py"])


def test_on_merged_queues_from_the_prs_files_and_never_raises(vault: Vault, engine, code: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal import settings as settings_mod

    nid = put(vault, "scoped", paths=["src/**"])
    monkeypatch.setattr(settings_mod, "load_settings", lambda project: RuntimeSettings(repo=REPO))
    project = SimpleNamespace(root=code, mifal_dir=code / ".mifal")
    remote = SimpleNamespace(list_pr_files=lambda number: ["src/app.py"], repo=lambda: SimpleNamespace(full_name=REPO))
    pr = SimpleNamespace(number=12, merge_commit_sha="")
    assert brain_recheck.on_merged(project, engine, remote, pr) == [nid]
    assert rows(engine)[0].pr == 12
    boom = SimpleNamespace(list_pr_files=lambda number: 1 / 0, repo=lambda: 1 / 0)
    assert brain_recheck.on_merged(project, engine, boom, pr) == []  # a failing GitHub never fails the merge


def test_a_compound_command_is_split_into_its_parts() -> None:
    text = "Run `cd web && npm ci && npm run lint` before you push."
    assert brain_recheck.stated_commands(text) == [("install", "npm ci"), ("lint", "npm run lint")]
    p = RepoProfile(
        status="verified", install=VerifiedCommand(kind="install", command="npm ci"),
        commands={"lint": VerifiedCommand(kind="lint", command="npm run lint")},
    )
    assert brain_recheck.command_mismatch(text, p) == []
    assert brain_recheck.command_mismatch("`cd web && npm ci && npx eslint .`", p) == ["npx eslint ."]


def test_a_confirmed_command_is_not_queued_again_until_something_changes(vault: Vault, engine) -> None:
    nid = put(vault, "wrong", "Run `pytest -q -n 4` for the server tests.")
    p = profile()
    assert brain_recheck.queue_commands(engine, vault, REPO, p, NOW) == [nid]
    text = "Run `pytest -q -n 4` for the server tests."
    brain_recheck.mark_done(engine, nid, "confirmed", NOW, fingerprint=brain_recheck.command_fingerprint(text, p))
    later = NOW + timedelta(days=8)
    assert brain_recheck.queue_commands(engine, vault, REPO, p, later) == []  # same wording, same profile
    other = profile(test="uv run pytest -q")
    assert brain_recheck.queue_commands(engine, vault, REPO, other, later) == [nid]  # the profile changed


# ---- the pass reads the repo (issue #1358) ---------------------------------------------------------------------


class Spying(FakeAgentRunner):
    """Keeps the request, and whether the code folder it names exists while the agent runs."""

    def __init__(self) -> None:
        super().__init__()
        self.reqs: list = []
        self.seen_code: list[bool] = []

    async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
        self.reqs.append(req)
        code_dir = [d for d in req.read_dirs if d.name == "code"]
        self.seen_code.append(bool(code_dir) and (code_dir[0] / "src" / "app.py").is_file())
        return await super().run(req, on_trace)


def test_the_request_reads_the_repo_and_denies_secrets(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "ok", "Still true.", evidence=["src/app.py:1"])
    queue(engine, nid)
    (code / "src" / "app.py").write_text("a = 2\n")  # the live checkout moves on, uncommitted: the base branch is read
    runner = Spying()
    assert run(make_env(code, engine, runner)).status == "updated"
    [req] = runner.reqs
    code_dir = [d for d in req.read_dirs if d.name == "code"]
    assert len(code_dir) == 1 and req.deny_secrets is True
    assert req.cwd != code_dir[0] and vault.path / "raw" in req.read_dirs  # it still writes only in the vault
    assert runner.seen_code == [True]
    assert str(code_dir[0]) in req.prompt and "## The code" in req.prompt
    assert not code_dir[0].exists()  # the checkout is removed after the pass
    assert len(git(code, "worktree", "list").splitlines()) == 1  # no worktree left behind


def test_a_note_without_evidence_gets_its_code_and_stays(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "bare", "The app sets a.", kind="convention")

    class Finder(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            f = req.cwd / f"{nid}.md"
            meta, body = brain.split_frontmatter(f.read_text())
            meta["evidence"] = ["src/app.py:1"]
            f.write_text(brain.make_note(meta, body.rstrip() + "\n\nEvidence: src/app.py:1\n"))
            return AgentResult(status="ok", text=json.dumps({"note": nid, "answer": "rewrite", "why": "found it"}))

    brain_recheck.queue_no_evidence(engine, vault, REPO)
    assert run(make_env(code, engine, Finder())).status == "updated"
    [pend] = vault.pending(REPO).notes
    assert pend.id == nid and "src/app.py:1" in pend.body_md
    assert not git_has(vault, f"repos/{REPO}/retired/bare.md")
    assert [r.answer for r in rows(engine)] == ["rewrite"]


def test_unsure_leaves_the_note_alone_and_is_not_asked_again_for_thirty_days(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "bare", "RECHECK:unsure")
    before = (vault.path / f"{nid}.md").read_text()
    assert brain_recheck.queue_no_evidence(engine, vault, REPO, NOW) == [nid]
    assert run(make_env(code, engine)).status == "updated"
    assert (vault.path / f"{nid}.md").read_text() == before
    assert not vault.has_pending() or not vault.pending(REPO).notes
    [row] = rows(engine)
    assert row.answer == "unsure" and row.done_at is not None and brain_recheck.open_note_ids(engine) == set()
    row_done = row.done_at.replace(tzinfo=timezone.utc)
    assert brain_recheck.queue_no_evidence(engine, vault, REPO, row_done + timedelta(days=29)) == []
    assert brain_recheck.queue_no_evidence(engine, vault, REPO, row_done + timedelta(days=31)) == [nid]


def test_unsure_does_not_stop_a_change_to_the_notes_code_from_queueing_it(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "bare", "RECHECK:unsure", paths=["src/**"])
    brain_recheck.queue_no_evidence(engine, vault, REPO)
    run(make_env(code, engine))
    assert brain_recheck.enqueue_merge(engine, vault, REPO, 7, ["src/app.py"]) == [nid]


def test_without_a_readable_repo_nothing_is_asked_and_the_rows_stay_queued(
    vault: Vault, engine, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    nid = put(vault, "bare", "RECHECK:retire")
    brain_recheck.queue_no_evidence(engine, vault, REPO)
    nogit = tmp_path / "plain-folder"
    nogit.mkdir()
    runner = Counting()
    env = make_env(nogit, engine, runner)
    with caplog.at_level("INFO", logger="mifal.librarian"):
        res = run(env)
    assert res.status == "skipped" and runner.calls == 0
    assert brain_recheck.open_note_ids(engine) == {nid} and (vault.path / f"{nid}.md").is_file()
    assert [r.message for r in caplog.records if r.name == "mifal.librarian" and "recheck" in r.message].__len__() == 1
    assert not vault.has_pending() or not vault.pending(REPO).notes
    # the try is spent for the hour (one fetch and one log line per pass, not per tick); an hour later, with a
    # readable repo, the queued rows are asked
    assert "last hour" in run(make_env(nogit, engine, runner)).detail
    (vault.path / "raw" / librarian.RECHECK_MARKER).unlink()
    assert run(make_env(code_repo(tmp_path), engine, runner)).status == "updated" and runner.calls == 1


def test_a_tick_the_claim_refuses_does_not_fetch(vault: Vault, engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code = tmp_path / "plain-folder"  # unreadable: the rows stay queued, so the next tick reaches the claim
    code.mkdir()
    put(vault, "bare", "RECHECK:confirmed")
    brain_recheck.queue_no_evidence(engine, vault, REPO)
    fetches: list[Path] = []
    monkeypatch.setattr(brain_recheck, "fetch_base", lambda root: fetches.append(root))
    run(make_env(code, engine))
    assert len(fetches) == 1
    assert "last hour" in run(make_env(code, engine)).detail
    assert len(fetches) == 1


def code_repo(tmp_path: Path) -> Path:
    root = tmp_path / "later"
    root.mkdir()
    (root / "a.py").write_text("a = 1\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    return root


# ---- the second look at notes judged blind (issue #1358) -------------------------------------------------------


def blind_row(engine, nid: str, answer: str = "retire", reason: str = "no-evidence") -> None:
    with Session(engine) as s:
        s.add(BrainRecheck(note_id=nid, reason=reason, answer=answer, done_at=NOW, queued_at=NOW))
        s.commit()


def test_notes_judged_blind_are_queued_once(vault: Vault, engine, monkeypatch: pytest.MonkeyPatch) -> None:
    kept = put(vault, "kept", "Refused retirement.")  # got `retire`, the owner kept it
    fine = put(vault, "fine", "Was confirmed.")
    other = put(vault, "other", "Retired for another reason.")
    blind_row(engine, kept)
    blind_row(engine, fine, "confirmed")
    blind_row(engine, other, "retire", "paths")
    blind_row(engine, f"repos/{REPO}/gotchas/gone")  # retired and merged: not in the brain any more
    assert brain_recheck.requeue_blind(engine, vault, REPO) == [kept]
    before = [(r.id, r.note_id, r.reason, r.answer) for r in rows(engine)]
    assert brain_recheck.requeue_blind(engine, vault, REPO) == []
    assert [(r.id, r.note_id, r.reason, r.answer) for r in rows(engine)] == before
    [new] = [r for r in rows(engine) if r.reason == brain_recheck.REASON_BLIND]
    assert new.note_id == kept and new.done_at is None
    # answered `retire` again, it is not queued a third time by either door
    brain_recheck.mark_done(engine, kept, "retire")
    assert brain_recheck.requeue_blind(engine, vault, REPO) == []
    assert kept not in brain_recheck.queue_no_evidence(engine, vault, REPO)


def test_the_named_retired_notes_are_queued_once_and_a_confirmed_one_is_proposed_for_restore(
    vault: Vault, engine, code: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(brain_recheck, "BLIND_RETIRED", {REPO: ("blind-one", "not-there")})
    nid = put(vault, "blind-one", "RECHECK:retire", kind="convention")
    queue(engine, nid)
    run(make_env(code, engine, approval="everything"))
    retired = f"repos/{REPO}/retired/blind-one"
    vault.approve(BrainApproveRequest(accepted=[n.id for n in vault.pending(REPO).notes]), REPO)
    assert (vault.path / f"{retired}.md").is_file() and not (vault.path / f"{nid}.md").exists()
    brain_recheck.mark_done(engine, nid, "retire")
    # the retired text no longer holds the marker the fake reads: the fake confirms it
    path = vault.path / f"{retired}.md"
    meta, body = brain.split_frontmatter(path.read_text())
    vault.write_main(f"{retired}.md", brain.make_note(meta, body.replace("RECHECK:retire", "It holds.")), "edit")
    assert brain_recheck.requeue_blind(engine, vault, REPO) == [retired]
    assert brain_recheck.requeue_blind(engine, vault, REPO) == []
    assert [r.reason for r in rows(engine) if r.note_id == retired] == [brain_recheck.REASON_RESTORE]

    (vault.path / "raw" / librarian.RECHECK_MARKER).unlink()  # an hour later
    assert run(make_env(code, engine, approval="decisions")).status == "updated"
    pend = {n.id: n for n in vault.pending(REPO).notes}
    assert pend[nid].change == "added" and pend[retired].change == "deleted"
    assert "retired" not in brain.split_frontmatter(pend[nid].body_md)[0]
    assert (vault.path / f"{retired}.md").is_file()  # nothing moves without the owner, whatever the setting says
    assert [r.answer for r in rows(engine) if r.note_id == retired] == ["confirmed"]
    vault.approve(BrainApproveRequest(accepted=list(pend)), REPO)
    assert (vault.path / f"{nid}.md").is_file() and not (vault.path / f"{retired}.md").exists()


def test_a_blind_retired_note_that_is_not_confirmed_stays_retired(vault: Vault, engine, code: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(brain_recheck, "BLIND_RETIRED", {REPO: ("blind-one",)})
    put(vault, "blind-one", "RECHECK:retire", kind="convention")
    brain_recheck.queue_no_evidence(engine, vault, REPO)
    run(make_env(code, engine, approval="everything"))
    vault.approve(BrainApproveRequest(accepted=[n.id for n in vault.pending(REPO).notes]), REPO)
    retired = f"repos/{REPO}/retired/blind-one"
    assert (vault.path / f"{retired}.md").is_file()
    assert brain_recheck.requeue_blind(engine, vault, REPO) == [retired]  # the text still says RECHECK:retire
    (vault.path / "raw" / librarian.RECHECK_MARKER).unlink()  # an hour later
    run(make_env(code, engine, approval="everything"))
    assert not vault.has_pending() or not vault.pending(REPO).notes
    assert (vault.path / f"{retired}.md").is_file()


# ---- refusing a retirement means "keep the note" (issue #1358) -------------------------------------------------


def _pending_retire(vault: Vault, engine, code: Path, source: str) -> tuple[str, str]:
    nid = put(vault, "gone", "RECHECK:retire", kind="decision", sources=[source])
    queue(engine, nid)
    run(make_env(code, engine, approval="everything"))
    return nid, f"repos/{REPO}/retired/gone"


def test_refusing_a_retirement_keeps_the_note_and_is_not_a_refusal_of_it(vault: Vault, engine, code: Path) -> None:
    from mifal import brain_import

    src = vault.write_raw("run", "A run", "What happened.", repo=REPO).id
    vault.mark_ingested([src])
    nid, retired = _pending_retire(vault, engine, code, src)
    assert {n.id for n in vault.pending(REPO).notes} == {nid, retired}
    vault.approve(
        BrainApproveRequest(accepted=[], refusals={nid: BrainRefusal(code="wrong", text="it is right, I checked")}), REPO,
    )
    assert (vault.path / f"{nid}.md").is_file() and not (vault.path / f"{retired}.md").exists()
    assert vault.recent_refusals(REPO) == []
    assert brain_import.refused_titles(vault) == set()
    assert src not in vault.refused()
    feedback = [
        brain.split_frontmatter(p.read_text()) for p in (vault.path / "raw" / "feedback").glob("*.md")
    ]
    [(meta, body)] = feedback
    assert meta["keeps"] is True and "refused" not in meta and meta["note_title"] == "gone"
    assert f"The owner keeps the note `{nid}.md`" in body and "it is right, I checked" in body


def test_refusing_an_ordinary_change_is_still_a_refusal(vault: Vault, engine, code: Path) -> None:
    nid = put(vault, "old", "RECHECK:rewrite", kind="convention", evidence=["src/app.py:1"])
    queue(engine, nid)
    run(make_env(code, engine, approval="everything"))
    vault.approve(BrainApproveRequest(accepted=[], refusals={nid: BrainRefusal(code="wrong")}), REPO)
    assert len(vault.recent_refusals(REPO)) == 1


def test_refusing_a_restore_keeps_the_note_retired_and_is_not_a_refusal_of_it(
    vault: Vault, engine, code: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mifal import brain_import

    monkeypatch.setattr(brain_recheck, "BLIND_RETIRED", {REPO: ("blind-one",)})
    src = vault.write_raw("run", "A run", "What happened.", repo=REPO).id
    vault.mark_ingested([src])
    put(vault, "blind-one", "RECHECK:retire", kind="convention", sources=[src])
    brain_recheck.queue_no_evidence(engine, vault, REPO)
    run(make_env(code, engine, approval="everything"))
    vault.approve(BrainApproveRequest(accepted=[n.id for n in vault.pending(REPO).notes]), REPO)
    retired = f"repos/{REPO}/retired/blind-one"
    path = vault.path / f"{retired}.md"
    meta, body = brain.split_frontmatter(path.read_text())
    vault.write_main(f"{retired}.md", brain.make_note(meta, body.replace("RECHECK:retire", "It holds.")), "edit")
    vault.mark_ingested([src])
    brain_recheck.requeue_blind(engine, vault, REPO)
    (vault.path / "raw" / librarian.RECHECK_MARKER).unlink()
    run(make_env(code, engine, approval="everything"))
    pend = {n.id: n for n in vault.pending(REPO).notes}
    original = f"repos/{REPO}/gotchas/blind-one"
    assert pend[original].change == "added" and pend[retired].change == "deleted"
    # one half alone is not allowed
    with pytest.raises(brain.BrainError, match="together"):
        vault.approve(BrainApproveRequest(accepted=[original]), REPO)
    vault.approve(BrainApproveRequest(accepted=[], refusals={original: BrainRefusal(code="wrong", text="leave it")}), REPO)
    assert path.is_file() and not (vault.path / f"{original}.md").exists()
    assert vault.recent_refusals(REPO) == [] and brain_import.refused_titles(vault) == set()
    assert src not in vault.refused()
    [(fmeta, fbody)] = [brain.split_frontmatter(p.read_text()) for p in (vault.path / "raw" / "feedback").glob("*.md")]
    assert fmeta["keeps"] is True and "refused" not in fmeta
    assert f"The owner keeps the note `{original}.md` retired" in fbody and "leave it" in fbody
