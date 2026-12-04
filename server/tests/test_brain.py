"""brain.py, brain_index.py, the librarian (fake agent), migration and the scheduling helpers (docs/brain.md)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from mifal import brain, brain_index
from mifal import claude_memory as cm
from mifal.brain import Vault
from mifal.runtime import librarian
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.redact import Redactor
from mifal.schemas import (
    BrainApproveRequest,
    EnvVarNote,
    RepoProfile,
    RuntimeSettings,
    VerifiedCommand,
)

REPO = "acme/app"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def note(vault: Vault, rel: str, text: str) -> None:
    p = vault.worktree / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def fm(title: str, body: str = "", **meta: object) -> str:
    return brain.make_note({"type": "gotcha", "repos": [REPO], "sources": [], **meta}, f"# {title}\n\n{body}")


def test_setup_creates_vault(vault: Vault) -> None:
    for name in ("BRAIN.md", "index.md", "log.md", ".gitignore"):
        assert (vault.path / name).is_file()
    assert "raw/" in (vault.path / ".gitignore").read_text()
    assert vault.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    vault.ensure()  # idempotent


def test_refuses_outside_tmp_under_pytest(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="refusing"):
        Vault(Path.home() / "never-brain").ensure()
    monkeypatch.delenv("MIFAL_BRAIN_DIR")
    with pytest.raises(RuntimeError, match="refusing"):
        Vault(Path("/tmp/x-brain")).ensure()


def test_brain_dir_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert brain.brain_dir("") == Path(__import__("os").environ["MIFAL_BRAIN_DIR"])
    monkeypatch.delenv("MIFAL_BRAIN_DIR")
    assert brain.brain_dir(str(tmp_path / "set")) == tmp_path / "set"
    assert brain.brain_dir("", tmp_path) == tmp_path / "brain"


def test_raw_is_redacted_and_never_overwritten(vault: Vault) -> None:
    red = Redactor(extra_values=["hunter2-secret-value"])
    a = vault.write_raw("run", "t", "token hunter2-secret-value here", repo=REPO, stem="same", redactor=red)
    b = vault.write_raw("run", "t", "second", repo=REPO, stem="same", redactor=red)
    assert a.id != b.id
    text = (vault.path / "raw" / f"{a.id}.md").read_text()
    assert "hunter2" not in text and "«redacted»" in text
    assert vault.read_raw(a.id).repo == REPO  # type: ignore[union-attr]
    assert {e.id for e in vault.waiting(REPO)} == {a.id, b.id}
    vault.mark_ingested([a.id])
    assert [e.id for e in vault.waiting(REPO)] == [b.id]
    assert vault.read_raw("../../etc/passwd") is None


def test_pending_diff_and_partial_merge_with_feedback(vault: Vault) -> None:
    vault.ensure_pending()
    note(vault, f"repos/{REPO}/gotchas/a.md", fm("A note", "links [[b]]"))
    note(vault, f"repos/{REPO}/gotchas/b.md", fm("B note", "links [[a]]"))
    note(vault, "index.md", "# Index\n\n- [[a]] gotcha: a\n- [[b]] gotcha: b\n")  # shared: merges, never reviewed
    assert vault.commit_pending("x")
    pend = vault.pending()
    ids = {n.id: n for n in pend.notes}
    assert set(ids) == {f"repos/{REPO}/gotchas/a", f"repos/{REPO}/gotchas/b"}
    assert ids[f"repos/{REPO}/gotchas/a"].change == "added"
    assert "A note" in ids[f"repos/{REPO}/gotchas/a"].diff
    # nothing merged yet: agents/search see nothing
    assert not (vault.path / "repos" / REPO / "gotchas" / "a.md").exists()
    rejected = f"repos/{REPO}/gotchas/b"
    merged = vault.approve(BrainApproveRequest(
        accepted=[f"repos/{REPO}/gotchas/a"], reasons={rejected: "too obvious"}))
    assert set(merged) == {f"repos/{REPO}/gotchas/a"}
    assert "[[a]]" in (vault.path / "index.md").read_text()  # the shared index travels with the approved notes
    assert (vault.path / "repos" / REPO / "gotchas" / "a.md").is_file()
    assert not (vault.path / "repos" / REPO / "gotchas" / "b.md").exists()
    assert not vault.has_pending() and not vault.worktree.exists()
    fb = [e for e in vault.list_raw() if e.kind == "feedback"]
    assert len(fb) == 1 and "too obvious" in fb[0].body_md and fb[0].repo == REPO
    # the index was rebuilt from the merged files only
    assert [h.id for h in brain_index.search(vault, "note", REPO)] == [f"repos/{REPO}/gotchas/a"]


def test_pending_carries_why_and_solves_from_frontmatter(vault: Vault) -> None:
    vault.ensure_pending()
    long = "word " * 200
    note(vault, f"repos/{REPO}/gotchas/a.md",
         f"---\ntype: gotcha\nwhy: |\n  Tests failed\n  on a fresh checkout.\nsolves: {long!r}\n---\n# A note\n")
    note(vault, f"repos/{REPO}/gotchas/b.md", "---\ntype: gotcha\nwhy: [not, text]\n---\n# B note\n")
    assert vault.commit_pending("x")
    ids = {n.id: n for n in vault.pending().notes}
    a, b = ids[f"repos/{REPO}/gotchas/a"], ids[f"repos/{REPO}/gotchas/b"]
    assert a.why == "Tests failed on a fresh checkout."
    assert 0 < len(a.solves) <= 400 and a.solves.endswith("…")
    assert b.why == "" and b.solves == ""


def test_reject_discards_branch_but_keeps_reasons(vault: Vault) -> None:
    vault.ensure_pending()
    note(vault, f"repos/{REPO}/gotchas/a.md", fm("A note"))
    vault.commit_pending("x")
    nid = f"repos/{REPO}/gotchas/a"
    vault.reject({nid: "wrong"})
    assert not vault.has_pending()
    assert any("wrong" in e.body_md for e in vault.list_raw() if e.kind == "feedback")


def test_approve_without_pending_raises(vault: Vault) -> None:
    with pytest.raises(brain.BrainError):
        vault.approve(BrainApproveRequest())


def _merge(vault: Vault, files: dict[str, str]) -> None:
    vault.ensure_pending()
    for rel, text in files.items():
        note(vault, rel, text)
    vault.commit_pending("x")
    vault.approve(BrainApproveRequest(accepted=[r[:-3] for r in files]))


def test_index_search_scope_backlinks_orphans_lint(vault: Vault) -> None:
    _merge(vault, {
        f"repos/{REPO}/gotchas/uv.md": fm("Use uv sync", "install with uv sync, see [[pytest-topic]]"),
        "topics/pytest-topic.md": fm("Pytest topic", "run pytest -q", type="topic"),
        "repos/other/repo/gotchas/uv.md": fm("Other uv", "uv sync elsewhere", repos=["other/repo"]),
        f"repos/{REPO}/gotchas/lonely.md": fm("Lonely", "nothing links here", verified="2020-01-01"),
        "index.md": "# Index\n- [[uv]] x\n- [[pytest-topic]] y\n- [[ghost]] z\n",
    })
    paths = {h.path for h in brain_index.search(vault, "uv sync", REPO)}
    assert f"repos/{REPO}/gotchas/uv.md" in paths and "repos/other/repo/gotchas/uv.md" not in paths
    assert {h.path for h in brain_index.search(vault, "uv sync")} >= {"repos/other/repo/gotchas/uv.md"}
    assert "topics/pytest-topic.md" in {h.path for h in brain_index.search(vault, "pytest", REPO)}
    assert brain_index.search(vault, '"; DROP TABLE') == []  # query syntax is never interpreted
    notes = {n.id: n for n in brain_index.list_notes(vault, REPO)}
    assert notes["topics/pytest-topic"].backlinks == 1 and not notes["topics/pytest-topic"].orphan
    lonely = notes[f"repos/{REPO}/gotchas/lonely"]
    assert lonely.orphan and lonely.stale and lonely.obsidian_url.startswith("obsidian://open?path=")
    problems = "\n".join(brain_index.lint(vault))
    assert "lonely.md is not listed in index.md" in problems
    assert "missing note: [[ghost]]" in problems
    assert "lonely.md has no backlinks" in problems
    # derived: delete and rebuild
    (vault.path / ".index.db").unlink()
    assert brain_index.search(vault, "uv sync", REPO)


def test_how_to_run_from_profile_has_no_env_values(vault: Vault) -> None:
    prof = RepoProfile(
        status="verified", verified_at="2026-11-01T00:00:00Z", setup_fingerprint="abc",
        install=VerifiedCommand(kind="install", command="uv sync", status="pass"),
        commands={"test": VerifiedCommand(kind="test", command="uv run pytest", status="pass")},
        env=[EnvVarNote(name="API_TOKEN", purpose="the API", secret=True)],
    )
    assert vault.sync_how_to_run(REPO, prof)
    text = (vault.path / "repos" / REPO / "how-to-run.md").read_text()
    assert "uv sync" in text and "API_TOKEN" in text and "(secret)" in text
    assert not vault.sync_how_to_run(REPO, prof)  # unchanged: no commit
    assert brain_index.search(vault, "pytest", REPO)


def test_hub_cap_helpers() -> None:
    long = "\n".join(f"line {i} " + "word " * 9 for i in range(400))
    assert brain.word_count(brain.truncate_words(long, 1500)) <= 1500


def test_claim_dedupes(tmp_path: Path) -> None:
    m = tmp_path / "m.json"
    assert brain.claim(m, "lint", 100, now=1000)
    assert not brain.claim(m, "lint", 100, now=1050)
    assert brain.claim(m, "lint", 100, now=1101)
    assert brain.claim(m, "other", 100, now=1050)


def test_memory_pointer_is_one_idempotent_line(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    mem = cm.memory_dir(root)
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("- [Mine](mine.md) — my own note")
    assert cm.write_brain_pointer(root, Path("/b/repos/a/b/_hub.md"))
    assert not cm.write_brain_pointer(root, Path("/b/repos/a/b/_hub.md"))
    lines = (mem / "MEMORY.md").read_text().splitlines()
    assert lines[0] == "- [Mine](mine.md) — my own note" and len(lines) == 2


# ---- the librarian with the fake agent ------------------------------------------------------------


class _Bus:
    def __init__(self) -> None:
        self.events: list[str] = []

    def brain(self) -> None:
        self.events.append("brain")


def make_env(tmp_path: Path, runner: FakeAgentRunner | None = None) -> SimpleNamespace:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    return SimpleNamespace(
        project=SimpleNamespace(root=root, mifal_dir=root / ".mifal", home=tmp_path / "home"),
        settings=RuntimeSettings(repo=REPO), ports=SimpleNamespace(agents=runner or FakeAgentRunner(), github=None),
        bus=_Bus(), background=None,
    )


def test_librarian_skips_when_nothing_new(vault: Vault, tmp_path: Path) -> None:
    class Boom(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            raise AssertionError("no agent must run")

    env = make_env(tmp_path, Boom())
    res = asyncio.run(librarian.run_librarian(env, REPO))  # type: ignore[arg-type]
    assert res.status == "skipped" and not vault.has_pending()


def test_librarian_compiles_raw_into_pending(vault: Vault, tmp_path: Path) -> None:
    for i in (1, 2):
        vault.write_raw("run", f"run {i}", f"learned thing {i}", repo=REPO, stem=f"r{i}")
    env = make_env(tmp_path)
    res = asyncio.run(librarian.run_librarian(env, REPO))  # type: ignore[arg-type]
    assert res.status == "updated" and env.bus.events == ["brain"]
    pend = vault.pending()
    paths = {n.path for n in pend.notes}
    assert f"repos/{REPO}/_hub.md" in paths and "index.md" not in paths and "log.md" not in paths
    assert sum(1 for p in paths if "/gotchas/" in p) == 2
    assert vault.waiting(REPO) == []  # compiled: not processed twice
    assert asyncio.run(librarian.run_librarian(env, REPO)).status == "skipped"  # type: ignore[arg-type]


def test_librarian_enforces_hub_cap(vault: Vault, tmp_path: Path) -> None:
    vault.ensure_pending()
    hub = vault.worktree / "repos" / REPO / "_hub.md"
    hub.parent.mkdir(parents=True)
    hub.write_text("---\ntype: hub\n---\n\n" + "\n".join("word " * 10 for _ in range(300)))
    librarian._enforce_hub_cap(vault.worktree, REPO)
    assert brain.word_count(hub.read_text()) <= 1500


def test_librarian_redacts_allowed_env_values_everywhere(vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal import envvars

    monkeypatch.setattr(envvars, "allowed_env", lambda project: {"MY_VAR": "super-secret-value-123"})
    vault.write_raw("run", "x", "title", repo=REPO, stem="leak")
    vault.ensure_pending()
    note(vault, f"repos/{REPO}/gotchas/leak.md", fm("Leak", "value super-secret-value-123"))
    env = make_env(tmp_path)
    librarian._redact_changed(vault, vault.worktree, librarian._redactor(env))  # type: ignore[arg-type]
    assert "super-secret" not in (vault.worktree / "repos" / REPO / "gotchas" / "leak.md").read_text()


def test_read_scope_is_the_repo_topics_and_index(vault: Vault) -> None:
    scope = vault.read_scope(REPO)
    assert scope == [vault.path / "repos" / REPO, vault.path / "topics", vault.path / "index.md"]
    with pytest.raises(brain.BrainError):
        vault.read_scope("../evil")


def test_json_roundtrip_of_ingested(vault: Vault) -> None:
    vault.mark_ingested(["runs/a"])
    vault.mark_ingested(["runs/b"])
    assert json.loads((vault.path / "raw" / ".ingested.json").read_text()) == ["runs/a", "runs/b"]


# ---- one librarian run per vault (two repos, or two mifal processes, share the pending worktree) -----------------


def test_concurrent_runs_of_two_repos_do_not_lose_notes(vault: Vault, tmp_path: Path) -> None:
    """The race seen live: repo B's run ends with nothing written and discards the pending worktree while repo A's
    librarian is still writing into it; A's notes then land in a plain folder and are never committed."""
    other = "acme/other"
    vault.write_raw("run", "a", "learned in A", repo=REPO, stem="ra")
    vault.write_raw("run", "b", "learned in B", repo=other, stem="rb")

    from mifal.runtime.ports import AgentResult

    class Runner(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            if f"Repo: {other}" in req.prompt:
                return AgentResult(status="ok", text="nothing to add")  # writes nothing
            await asyncio.sleep(0.2)  # B's run ends meanwhile
            return await super().run(req, on_trace)

    env_a, env_b = make_env(tmp_path, Runner()), make_env(tmp_path, Runner())
    env_b.settings = RuntimeSettings(repo=other)

    async def both():  # type: ignore[no-untyped-def]
        a = asyncio.create_task(librarian.run_librarian(env_a, REPO))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        b = asyncio.create_task(librarian.run_librarian(env_b, other))  # type: ignore[arg-type]
        return await a, await b

    res_a, res_b = asyncio.run(both())
    assert res_a.status == "updated" and res_b.status == "unchanged"
    assert any(f"repos/{REPO}/gotchas/" in n.path for n in vault.pending().notes)
    assert vault.waiting(REPO) == []
    assert [e.id for e in vault.waiting(other)] != []  # B wrote nothing: its entry is still waiting


def test_run_lock_excludes_another_holder(vault: Vault) -> None:
    vault.ensure()
    fd = vault.try_run_lock()
    assert fd is not None
    assert vault.try_run_lock() is None  # a second open file description (another process) cannot take it
    vault.release_run_lock(fd)
    fd2 = vault.try_run_lock()
    assert fd2 is not None
    vault.release_run_lock(fd2)


def test_librarian_waits_for_the_run_lock_of_another_process(vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(librarian, "RUN_LOCK_POLL_S", 0.01)
    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    vault.ensure()
    held = vault.try_run_lock()  # "the other process"
    assert held is not None
    env = make_env(tmp_path)

    async def go():  # type: ignore[no-untyped-def]
        task = asyncio.create_task(librarian.run_librarian(env, REPO))  # type: ignore[arg-type]
        await asyncio.sleep(0.1)
        assert not task.done() and not vault.has_pending()
        vault.release_run_lock(held)
        return await task

    assert asyncio.run(go()).status == "updated"


def test_commit_pending_refuses_a_vanished_worktree(vault: Vault) -> None:
    vault.ensure_pending()
    vault.discard_pending()
    (vault.worktree / "repos").mkdir(parents=True)  # a Write recreating the folder after the worktree went away
    (vault.worktree / "repos" / "n.md").write_text("x")
    with pytest.raises(brain.BrainError):
        vault.commit_pending("x")


def test_librarian_that_writes_nothing_keeps_entries_waiting(vault: Vault, tmp_path: Path) -> None:
    from mifal.runtime.ports import AgentResult

    class Idle(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            return AgentResult(status="ok", text="Bash was denied, so I wrote nothing.")

    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    res = asyncio.run(librarian.run_librarian(make_env(tmp_path, Idle()), REPO))  # type: ignore[arg-type]
    assert res.status == "unchanged" and "still waiting" in res.detail
    assert len(vault.waiting(REPO)) == 1 and not vault.has_pending()


# ---- librarian output: `trigger` and `kind` are values, not text; the one-time kind pass -------------------------


class _BadTrigger(FakeAgentRunner):
    """Writes one note whose `trigger` is free text; with `fix_on` set, writes it right on that attempt."""

    def __init__(self, fix_on: int | None = None) -> None:
        super().__init__()
        self.fix_on = fix_on
        self.prompts: list[str] = []

    async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
        from mifal.runtime.ports import AgentResult

        self.prompts.append(req.prompt)
        trigger = "failure" if self.fix_on == req.attempt else "the coder tripped over it"
        note = req.cwd / "repos" / REPO / "gotchas" / "x.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(
            f"---\ntype: gotcha\nkind: convention\nrepos: [{REPO}]\ntrigger: {trigger}\n---\n\n# X\n\nBody.\n", encoding="utf-8",
        )
        return AgentResult(status="ok", text="done")


def test_free_text_in_trigger_is_retried_once_then_accepted_when_fixed(vault: Vault, tmp_path: Path) -> None:
    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    runner = _BadTrigger(fix_on=2)
    res = asyncio.run(librarian.run_librarian(make_env(tmp_path, runner), REPO))  # type: ignore[arg-type]
    assert res.status == "updated" and len(runner.prompts) == 2
    assert "`trigger` must be exactly one of" in runner.prompts[1] and "the coder tripped" in runner.prompts[1]
    (note,) = [n for n in vault.pending().notes if n.path.endswith("gotchas/x.md")]
    assert note.trigger == "failure" and note.kind == "convention"


def test_free_text_in_trigger_twice_is_refused_and_nothing_is_pending(vault: Vault, tmp_path: Path) -> None:
    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    runner = _BadTrigger()
    res = asyncio.run(librarian.run_librarian(make_env(tmp_path, runner), REPO))  # type: ignore[arg-type]
    assert res.status == "failed" and "refused" in res.detail and len(runner.prompts) == 2
    assert not any(n.path.endswith("gotchas/x.md") for n in vault.pending().notes)
    assert len(vault.waiting(REPO)) == 1  # not ingested: it is tried again


def test_invalid_frontmatter_names_a_bad_trigger_and_a_bad_kind(vault: Vault) -> None:
    wt = vault.ensure_pending()
    d = wt / "repos" / REPO / "gotchas"
    d.mkdir(parents=True)
    (d / "a.md").write_text("---\ntrigger: it broke\nkind: trivia\n---\n# A\n")
    (d / "b.md").write_text("---\ntrigger: observation\nkind: flaky-test\n---\n# B\n")
    (d / "c.md").write_text("---\ntype: gotcha\nkind: convention\n---\n# C (no trigger: allowed here)\n")
    (d / "d.md").write_text("---\ntype: gotcha\n---\n# D (no kind)\n")
    (wt / "repos" / REPO / "_hub.md").write_text("---\ntype: hub\n---\n# Hub (no kind: allowed)\n")
    problems = brain.invalid_frontmatter(vault, wt, REPO)
    assert len(problems) == 3
    assert "`trigger`" in problems[0] and "gotchas/a.md" in problems[1] and "`kind`" in problems[1]
    assert "gotchas/d.md" in problems[2] and "missing" in problems[2]


def test_the_kind_pass_gives_every_note_a_kind_through_the_pending_diff(vault: Vault, tmp_path: Path) -> None:
    for name in ("one", "two", "three"):
        vault.write_main(
            f"repos/{REPO}/gotchas/{name}.md",
            brain.make_note({"type": "gotcha", "repos": [REPO]}, f"# {name}\n\nA fact.\n"), f"add {name}",
        )
    vault.write_main(
        f"repos/{REPO}/gotchas/done.md",
        brain.make_note({"type": "gotcha", "repos": [REPO], "kind": "decision"}, "# done\n\nA fact.\n"), "add done",
    )
    brain_index.rebuild(vault)
    assert {n.title for n in brain_index.notes_without_kind(vault, REPO)} == {"one", "two", "three"}
    env = make_env(tmp_path)
    res = asyncio.run(librarian.run_librarian(env, REPO, "kinds"))  # type: ignore[arg-type]
    assert res.status == "updated"
    pend = vault.pending()
    assert {n.title: n.kind for n in pend.notes} == {"one": "convention", "two": "convention", "three": "convention"}
    vault.approve(BrainApproveRequest(accepted=[n.id for n in pend.notes], reasons={}))
    brain_index.rebuild(vault)
    assert brain_index.notes_without_kind(vault, REPO) == []
    assert {n.kind for n in brain_index.list_notes(vault, REPO) if n.title == "done"} == {"decision"}
    # nothing lacks a kind any more: no agent run
    class Boom(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            raise AssertionError("no agent must run")

    again = asyncio.run(librarian.run_librarian(make_env(tmp_path, Boom()), REPO, "kinds"))  # type: ignore[arg-type]
    assert again.status == "skipped"


def test_the_index_carries_the_kind_and_rebuilds_an_old_index(vault: Vault) -> None:
    import sqlite3

    vault.write_main(
        f"repos/{REPO}/conventions/c.md", brain.make_note({"type": "convention", "kind": "convention"}, "# C\n\nRule.\n"), "add c",
    )
    brain_index.rebuild(vault)
    assert [(n.title, n.kind) for n in brain_index.list_notes(vault, REPO) if n.title == "C"] == [("C", "convention")]
    # an index from before notes had a kind: a column is missing, the next read rebuilds it
    db = vault.path / brain_index.DB_NAME
    con = sqlite3.connect(db)
    con.execute("ALTER TABLE notes DROP COLUMN kind")
    con.commit()
    con.close()
    assert [n.kind for n in brain_index.list_notes(vault, REPO) if n.title == "C"] == ["convention"]


def test_lint_flags_a_note_without_a_kind_only_when_gating(vault: Vault, tmp_path: Path) -> None:
    vault.write_main(f"repos/{REPO}/gotchas/n.md", brain.make_note({"type": "gotcha"}, "# N\n\nFact.\n"), "add n")
    brain_index.rebuild(vault)
    assert not [p for p in brain_index.lint(vault) if "no kind" in p]
    assert [p for p in brain_index.lint(vault, tmp_path, REPO) if "gotchas/n.md has no kind" in p]


# ---- links between notes that share a file name (every repo has _hub and how-to-run) ------------------------------

OTHER = "other/repo"


def _two_repos(vault: Vault, hub_body: str, extra: dict[str, str] | None = None) -> None:
    _merge(vault, {
        f"repos/{REPO}/_hub.md": fm("App hub", hub_body, type="hub"),
        f"repos/{REPO}/how-to-run.md": fm("App how-to-run", "uv sync", type="how-to-run"),
        f"repos/{OTHER}/_hub.md": fm("Other hub", f"[[repos/{OTHER}/how-to-run]]", type="hub", repos=[OTHER]),
        f"repos/{OTHER}/how-to-run.md": fm("Other how-to-run", "npm ci", type="how-to-run", repos=[OTHER]),
        "index.md": (f"# Index\n- [[repos/{REPO}/_hub]] a\n- [[repos/{REPO}/how-to-run]] b\n"
                     f"- [[repos/{OTHER}/_hub]] c\n- [[repos/{OTHER}/how-to-run]] d\n"),
        **(extra or {}),
    })


def test_a_path_link_resolves_to_that_note_even_when_another_repo_shares_the_name(vault: Vault) -> None:
    """The live loop: `[[repos/barakbl/mifal/how-to-run]]` resolved to eifo's how-to-run (the first note with that
    file name), so mifal's stayed an orphan and every lint run rewrote the hub link again."""
    _two_repos(vault, f"Run: [[repos/{REPO}/how-to-run|how-to-run]]")
    notes = {n.id: n for n in brain_index.list_notes(vault)}
    assert notes[f"repos/{REPO}/how-to-run"].backlinks == 1 and not notes[f"repos/{REPO}/how-to-run"].orphan
    assert notes[f"repos/{OTHER}/how-to-run"].backlinks == 1
    assert not [p for p in brain_index.lint(vault) if "how-to-run" in p]


def test_a_bare_shared_name_resolves_in_the_linking_notes_repo(vault: Vault) -> None:
    _two_repos(vault, "Run: [[how-to-run]]")
    notes = {n.id: n for n in brain_index.list_notes(vault)}
    assert notes[f"repos/{REPO}/how-to-run"].backlinks == 1
    assert notes[f"repos/{OTHER}/how-to-run"].backlinks == 1  # its own hub only, not the app hub's bare link
    assert not [p for p in brain_index.lint(vault) if "how-to-run" in p]


def test_a_bare_shared_name_outside_a_repo_folder_is_ambiguous(vault: Vault) -> None:
    _two_repos(vault, f"[[repos/{REPO}/how-to-run]] [[shared-topic]]", {
        "topics/shared-topic.md": fm("Shared", "see [[how-to-run]]", type="topic"),
    })
    problems = "\n".join(brain_index.lint(vault))
    assert "topics/shared-topic.md has an ambiguous link: [[how-to-run]]" in problems
    assert "broken link: [[how-to-run]]" not in problems


def test_unique_stems_still_resolve_from_anywhere(vault: Vault) -> None:
    _merge(vault, {
        f"repos/{REPO}/gotchas/uv.md": fm("Use uv", "see [[pytest-topic]]"),
        "topics/pytest-topic.md": fm("Pytest", f"back to [[repos/{REPO}/gotchas/uv]] and [[uv]]", type="topic"),
    })
    notes = {n.id: n for n in brain_index.list_notes(vault)}
    assert notes["topics/pytest-topic"].backlinks == 1 and notes[f"repos/{REPO}/gotchas/uv"].backlinks >= 1


# ---- the librarian never re-runs an agent on lint problems it already tried ---------------------------------------


def _orphan_vault(vault: Vault) -> None:
    _merge(vault, {
        f"repos/{REPO}/_hub.md": fm("Hub", "nothing linked", type="hub"),
        f"repos/{REPO}/gotchas/lonely.md": fm("Lonely", "nobody links here"),
        "index.md": f"# Index\n- [[repos/{REPO}/_hub]] h\n- [[lonely]] l\n",
    })


class _Idle(FakeAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
        from mifal.runtime.ports import AgentResult

        self.calls += 1
        return AgentResult(status="ok", text="could not fix it")


def test_lint_with_the_same_problems_as_last_time_does_not_run_an_agent(vault: Vault, tmp_path: Path) -> None:
    _orphan_vault(vault)
    runner = _Idle()
    env = make_env(tmp_path, runner)
    assert asyncio.run(librarian.run_librarian(env, REPO, "lint")).status == "unchanged"  # type: ignore[arg-type]
    res = asyncio.run(librarian.run_librarian(env, REPO, "lint"))  # type: ignore[arg-type]
    assert res.status == "skipped" and "already tried" in res.detail and runner.calls == 1


def test_lint_runs_again_when_problems_change_entries_arrive_or_the_memo_is_old(
    vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _orphan_vault(vault)
    runner = _Idle()
    env = make_env(tmp_path, runner)
    asyncio.run(librarian.run_librarian(env, REPO, "lint"))  # type: ignore[arg-type]
    vault.write_raw("run", "x", "new learning", repo=REPO, stem="new")  # new entry: runs
    asyncio.run(librarian.run_librarian(env, REPO, "lint"))  # type: ignore[arg-type]
    assert runner.calls == 2
    vault.mark_ingested([e.id for e in vault.waiting(REPO)])
    _merge(vault, {f"repos/{REPO}/gotchas/lonely2.md": fm("Lonely 2", "also alone")})  # different problems: runs
    asyncio.run(librarian.run_librarian(env, REPO, "lint"))  # type: ignore[arg-type]
    assert runner.calls == 3
    real_time = librarian.time.time
    monkeypatch.setattr(librarian.time, "time", lambda: real_time() + librarian.LINT_RETRY_S + 1)  # memo expired
    asyncio.run(librarian.run_librarian(env, REPO, "lint"))  # type: ignore[arg-type]
    assert runner.calls == 4


def test_a_failed_lint_run_is_not_remembered(vault: Vault, tmp_path: Path) -> None:
    from mifal.runtime.ports import AgentResult

    class Broken(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            return AgentResult(status="error", error="boom")

    _orphan_vault(vault)
    env = make_env(tmp_path, Broken())
    assert asyncio.run(librarian.run_librarian(env, REPO, "lint")).status == "failed"  # type: ignore[arg-type]
    _e, _p, skip = librarian.plan(vault, REPO, "lint")
    assert skip is None  # still worth a retry


def test_a_new_vault_has_no_lint_problems(vault: Vault) -> None:
    """index.md's header documents the syntax as `[[link]]`: code is not a link, so a fresh vault lints clean."""
    brain_index.rebuild(vault)
    assert brain_index.lint(vault) == []
    assert brain_index.links_in("see `[[x]]` and ```\n[[y]]\n``` but [[z|Z]]") == ["z"]


def test_lint_flags_notes_outside_the_layout_and_ignores_links_in_the_log(vault: Vault) -> None:
    _merge(vault, {
        f"repos/{REPO}/_hub.md": fm("Hub", "[[stray]]", type="hub"),
        "gotchas/stray.md": fm("Stray", "written at the vault root by mistake"),
        "index.md": f"# Index\n- [[repos/{REPO}/_hub]] h\n- [[stray]] s\n",
        "log.md": "# Log\n\n- replaced broken [[old-name]] links\n",
    })
    problems = "\n".join(brain_index.lint(vault))
    assert "gotchas/stray.md is outside the vault layout" in problems
    assert "old-name" not in problems
    _e, found, _s = librarian.plan(vault, REPO, "lint")  # the librarian of any repo is asked to move it
    assert any("outside the vault layout" in p for p in found)


def test_librarian_starts_no_agent_when_the_digest_qualified_nothing(
    vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mifal.runtime import learning_gate

    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)

    class Boom(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            raise AssertionError("no agent must run")

    vault.write_raw("run", "run 1", "## Steps\n- Coder ok\n\n## Candidates waiting\n- x - waiting", repo=REPO, stem="r1")
    env = make_env(tmp_path, Boom())
    res = asyncio.run(librarian.run_librarian(env, REPO))  # type: ignore[arg-type]
    assert res.status == "skipped" and res.detail == "nothing qualified"
    assert vault.waiting(REPO) == []  # marked ingested
    log_md = (vault.worktree / "log.md").read_text()
    assert f"ingest {REPO}: 1 raw entries, nothing qualified" in log_md
    assert asyncio.run(librarian.run_librarian(env, REPO)).status == "skipped"  # type: ignore[arg-type]


def test_librarian_still_runs_for_a_qualified_learning_or_other_kinds(
    vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mifal.runtime import learning_gate

    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)
    vault.write_raw("run", "run 1", "## Proposed learnings\n### A fact (gotcha)\nTrigger: failure.", repo=REPO, stem="r1")
    res = asyncio.run(librarian.run_librarian(make_env(tmp_path), REPO))  # type: ignore[arg-type]
    assert res.status == "updated"
    assert not librarian.nothing_qualified([])
    vault.write_raw("feedback", "no", "not that", repo=REPO, stem="f1")
    assert not librarian.nothing_qualified(vault.waiting(REPO))


def test_pending_reads_every_note_diff_with_one_git_process(vault: Vault) -> None:
    """issue #257: the listing does not start a `git diff` per note, and `ensure` reads HEAD once per Vault."""
    vault.ensure_pending()
    for i in range(5):
        note(vault, f"repos/{REPO}/gotchas/n{i}.md", fm(f"Note {i}", "text"))
    assert vault.commit_pending("x")
    before = vault.git_calls
    pend = vault.pending()
    assert len(pend.notes) == 5
    assert len({n.diff for n in pend.notes}) == 5
    # branch list, name-status, one diff, one show per note, log: no `diff` per note
    assert vault.git_calls - before == 1 + 1 + 1 + 5 + 1
    before = vault.git_calls
    vault.ensure()
    vault.ensure()
    assert vault.git_calls == before  # the vault already has its first commit: nothing to read


def test_the_kind_pass_waits_for_a_pending_diff_and_does_not_repeat(vault: Vault) -> None:
    vault.write_main(
        f"repos/{REPO}/gotchas/one.md", brain.make_note({"type": "gotcha", "repos": [REPO]}, "# one\n\nA fact.\n"), "add one",
    )
    brain_index.rebuild(vault)
    assert librarian.plan(vault, REPO, "kinds")[2] is None
    librarian._remember_lint(vault, REPO, [f"repos/{REPO}/gotchas/one.md has no kind"], librarian._kinds_key(REPO))
    assert "already tried" in (librarian.plan(vault, REPO, "kinds")[2] or "")
    # a different missing set runs again
    vault.write_main(
        f"repos/{REPO}/gotchas/two.md", brain.make_note({"type": "gotcha", "repos": [REPO]}, "# two\n\nA fact.\n"), "add two",
    )
    brain_index.rebuild(vault)
    assert librarian.plan(vault, REPO, "kinds")[2] is None
    # an open pending diff holds the pass back
    wt = vault.ensure_pending()
    (wt / "repos" / REPO / "gotchas" / "three.md").write_text("---\ntype: gotcha\nkind: decision\n---\n# three\n")
    vault.commit_pending("pending")
    assert "pending change" in (librarian.plan(vault, REPO, "kinds")[2] or "")
