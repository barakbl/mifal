"""Approval modes and refusals of the brain (docs/brain.md, "Approval"): the setting "Decisions, conventions and
architecture" merges test-howto, environment and flaky-test notes with valid evidence; every refusal keeps its reason."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mifal import brain
from mifal.brain import Vault
from mifal.runtime import librarian, retro
from mifal.schemas import BrainApproveRequest, BrainRefusal

REPO = "acme/app"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
GOOD = "src/app.py:3"
CMD = "`pytest -q tests/test_a.py` → 3 passed"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


@pytest.fixture
def code(tmp_path: Path) -> Path:
    """A real git repo with the file the notes cite."""
    root = tmp_path / "code"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("a\nb\nc\nd\n")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    return root


def put(vault: Vault, name: str, kind: str | None, evidence: list[str] | None, **meta: object) -> str:
    rel = f"repos/{REPO}/gotchas/{name}.md"
    fm: dict = {"type": "gotcha", "repos": [REPO], "sources": [], **meta}
    if kind:
        fm["kind"] = kind
    if evidence is not None:
        fm["evidence"] = evidence
    p = vault.worktree / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brain.make_note(fm, f"# {name} title\n\nBody of {name}."), encoding="utf-8")
    return rel[:-3]


def commit(vault: Vault) -> None:
    assert vault.commit_pending("librarian")


def test_decisions_mode_merges_only_the_quiet_kinds_with_good_evidence(vault: Vault, code: Path) -> None:
    vault.ensure_pending()
    ok = put(vault, "howto", "test-howto", [GOOD])
    env = put(vault, "env", "environment", [CMD])
    decision = put(vault, "dec", "decision", [GOOD])
    nokind = put(vault, "nokind", None, [GOOD])
    bad = put(vault, "bad", "flaky-test", ["src/missing.py:3"])
    weak = put(vault, "weak", "test-howto", ["01-tests"])  # a step id backs no claim
    none = put(vault, "none", "test-howto", None)
    commit(vault)
    merged = vault.auto_merge(REPO, code, NOW)
    assert set(merged) == {ok, env}
    assert (vault.path / f"{ok}.md").is_file() and not (vault.path / f"{decision}.md").exists()
    waiting = {n.id for n in vault.pending(REPO).notes}
    assert waiting == {decision, nokind, bad, weak, none}
    assert {a.id for a in vault.auto_merged(REPO, NOW)} == {ok, env}
    assert vault.counts(REPO)[0] == 5  # only what waits counts for the attention item
    assert not [e for e in vault.list_raw() if e.kind == "feedback"]  # no refusal was recorded


def test_everything_is_the_default_setting() -> None:
    from mifal.schemas import GlobalSettings, RepoSettings
    from mifal.settings import effective_settings

    assert effective_settings(GlobalSettings(), RepoSettings()).brain_approval == "everything"
    assert effective_settings(GlobalSettings(), RepoSettings(brain_approval="decisions")).brain_approval == "decisions"


def test_a_hub_and_a_missing_repo_root_always_wait(vault: Vault, code: Path) -> None:
    vault.ensure_pending()
    hub = f"repos/{REPO}/_hub.md"
    meta = {"type": "hub", "kind": "test-howto", "evidence": [GOOD], "repos": [REPO]}
    (vault.worktree / hub).parent.mkdir(parents=True, exist_ok=True)
    (vault.worktree / hub).write_text(brain.make_note(meta, "# Hub\n\nhand"))
    howto = put(vault, "howto", "test-howto", [GOOD])
    commit(vault)
    assert vault.auto_merge(REPO, None, NOW) == []
    assert vault.auto_merge(REPO, code, NOW) == [howto]
    assert [n.id for n in vault.pending(REPO).notes] == [f"repos/{REPO}/_hub"]  # a hub's hand-written part waits
    vault.approve(BrainApproveRequest(accepted=[f"repos/{REPO}/_hub"]), REPO)
    vault.ensure_pending()
    (vault.worktree / hub).write_text(brain.make_note(meta, "# Hub\n\nnew hand part"))
    commit(vault)
    assert vault.auto_merge(REPO, code, NOW) == []
    assert [n.id for n in vault.pending(REPO).notes] == [f"repos/{REPO}/_hub"]


def test_the_list_lasts_seven_days(vault: Vault, code: Path) -> None:
    vault.ensure_pending()
    nid = put(vault, "howto", "test-howto", [GOOD])
    commit(vault)
    vault.auto_merge(REPO, code, NOW)
    assert [a.id for a in vault.auto_merged(REPO, NOW + timedelta(days=6, hours=23))] == [nid]
    assert vault.auto_merged(REPO, NOW + timedelta(days=7, minutes=1)) == []
    assert vault.auto_merged("other/repo", NOW) == []


def test_remove_reverts_an_added_note_and_stores_the_reason(vault: Vault, code: Path) -> None:
    vault.ensure_pending()
    src = vault.write_raw("run", "digest", "x", repo=REPO)
    nid = put(vault, "howto", "test-howto", [GOOD], sources=[src.id])
    commit(vault)
    vault.mark_ingested([src.id])
    vault.auto_merge(REPO, code, NOW)
    assert (vault.path / f"{nid}.md").is_file()
    vault.remove_auto_merged(nid, BrainRefusal(code="wrong", text="no it is not"), REPO, NOW)
    assert not (vault.path / f"{nid}.md").exists()
    assert nid not in (vault.path / "index.md").read_text()
    assert vault.auto_merged(REPO, NOW) == []
    (fb,) = [e for e in vault.list_raw() if e.kind == "feedback"]
    assert "howto title" in fb.body_md and "test-howto" in fb.body_md and "no it is not" in fb.body_md and "wrong" in fb.body_md
    assert fb.repo == REPO
    assert src.id in vault.refused() and src.id not in vault.ingested()
    assert src.id not in {e.id for e in vault.waiting(REPO)}
    with pytest.raises(brain.BrainNotFound):
        vault.remove_auto_merged(nid, BrainRefusal(), REPO, NOW)


def test_remove_restores_a_modified_note_and_refuses_after_an_edit(vault: Vault, code: Path) -> None:
    vault.ensure_pending()
    nid = put(vault, "howto", "test-howto", [GOOD])
    commit(vault)
    vault.approve(BrainApproveRequest(accepted=[nid]), REPO)
    before = (vault.path / f"{nid}.md").read_text()
    vault.ensure_pending()
    p = vault.worktree / f"{nid}.md"
    p.write_text(p.read_text() + "\nMore detail.\n")
    commit(vault)
    assert vault.auto_merge(REPO, code, NOW) == [nid]
    assert "More detail" in (vault.path / f"{nid}.md").read_text()
    vault.remove_auto_merged(nid, BrainRefusal(code="out_of_date"), REPO, NOW)
    assert (vault.path / f"{nid}.md").read_text() == before
    # a note edited after it merged is not removed
    vault.ensure_pending()
    other = put(vault, "other", "environment", [GOOD])
    commit(vault)
    vault.auto_merge(REPO, code, NOW)
    (vault.path / f"{other}.md").write_text("edited by hand")
    vault._commit_all("hand edit")
    with pytest.raises(brain.NoteChanged):
        vault.remove_auto_merged(other, BrainRefusal(), REPO, NOW)
    assert (vault.path / f"{other}.md").read_text() == "edited by hand"


def test_unticked_notes_keep_their_reason_and_their_raw_entry_is_refused(vault: Vault) -> None:
    vault.ensure_pending()
    s1 = vault.write_raw("run", "one", "x", repo=REPO)
    s2 = vault.write_raw("run", "two", "y", repo=REPO)
    a = put(vault, "a", "decision", [GOOD], sources=[s1.id])
    put(vault, "b", "convention", [GOOD], sources=[s2.id])
    put(vault, "c", "decision", [GOOD])
    commit(vault)
    vault.mark_ingested([s1.id, s2.id])
    vault.approve(BrainApproveRequest(
        accepted=[a], refusals={f"repos/{REPO}/gotchas/b": BrainRefusal(code="duplicate", text="same as a")},
    ), REPO)
    feedback = [e for e in vault.list_raw() if e.kind == "feedback"]
    assert len(feedback) == 2  # b with its reason, c with `other` and no text: every refusal is saved
    by_title = {e.title: e for e in feedback}
    b_body = by_title["Refused: b title"].body_md
    assert "Kind: convention" in b_body and "duplicate: same as a" in b_body and "Body of b" in b_body
    assert "Reason: other" in by_title["Refused: c title"].body_md
    assert vault.refused() == {s2.id} and s1.id in vault.ingested()
    assert s2.id not in vault.ingested() and s2.id not in {e.id for e in vault.waiting(REPO)}
    assert not {e.id for e in feedback} & {e.id for e in vault.waiting(REPO)}  # a refusal is not a source to compile
    lines = vault.recent_refusals(REPO)
    assert len(lines) == 2 and any(line.startswith("b title (convention): duplicate, same as a") for line in lines)
    assert vault.recent_refusals("other/repo") == []


def test_the_old_reasons_field_and_discard_all(vault: Vault) -> None:
    vault.ensure_pending()
    a = put(vault, "a", "decision", [GOOD])
    b = put(vault, "b", "decision", [GOOD])
    commit(vault)
    vault.approve(BrainApproveRequest(accepted=[a], reasons={b: "too obvious"}), REPO)
    (fb,) = [e for e in vault.list_raw() if e.kind == "feedback"]
    assert "too obvious" in fb.body_md and "Reason: other" in fb.body_md
    vault.ensure_pending()
    put(vault, "c", "decision", [GOOD])
    commit(vault)
    vault.reject({}, REPO)  # Discard all without reasons records nothing
    assert len([e for e in vault.list_raw() if e.kind == "feedback"]) == 1


def test_recent_refusals_are_newest_first_and_capped(vault: Vault) -> None:
    for i in range(12):
        vault.record_refusal(f"repos/{REPO}/gotchas/n{i}.md", f"note {i}", "decision", "# x", BrainRefusal(code="trivial"), REPO)
    lines = vault.recent_refusals(REPO)
    assert len(lines) == 10 and "trivial" in lines[0]
    assert {line.split(" (")[0] for line in lines} <= {f"note {i}" for i in range(12)}


def test_briefs_carry_the_refusals(vault: Vault, tmp_path: Path) -> None:
    from test_learning_gate import run_of

    vault.record_refusal(
        f"repos/{REPO}/gotchas/n.md", "Use port 6380", "test-howto", "# x", BrainRefusal(code="wrong", text="it is 6379"), REPO,
    )
    refusals = vault.recent_refusals(REPO)
    prompt = retro.build_retro_brief(run_of(), tmp_path / "x", [], None, refusals).prompt
    assert "The owner did not want these" in prompt and "Use port 6380 (test-howto): wrong, it is 6379" in prompt
    assert prompt.rstrip().endswith("Propose the learnings now.")
    assert "did not want" not in retro.build_retro_brief(run_of(), tmp_path / "x", []).prompt
    brief = librarian.build_brief(vault, REPO, [], [])
    assert "The owner did not want these" in brief and "Use port 6380 (test-howto): wrong, it is 6379" in brief
    assert brief.rstrip().endswith("Compile them now.")
    assert "did not want" not in librarian.build_brief(vault, "other/repo", [], [])


def test_the_counts_see_a_refusal(vault: Vault) -> None:
    vault.ensure_pending()
    src = vault.write_raw("run", "one", "x", repo=REPO)
    put(vault, "a", "decision", [GOOD], sources=[src.id])
    commit(vault)
    vault.mark_ingested([src.id])
    assert vault.counts(REPO) == (1, 0)
    vault.approve(BrainApproveRequest(accepted=[]), REPO)
    assert vault.counts(REPO) == (0, 0)  # refused: it does not wait again
    assert json.loads((vault.path / "raw" / ".refused.json").read_text()) == [src.id]


class _Writer:
    """A fake librarian agent that writes one test-howto note citing a file of the repo."""

    def __init__(self) -> None:
        from mifal.runtime.agent_fake import FakeAgentRunner

        self.inner = FakeAgentRunner()

    async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
        from mifal.runtime.ports import AgentResult

        note = req.cwd / "repos" / REPO / "gotchas" / "howto.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(
            f"---\ntype: gotcha\nkind: test-howto\nrepos: [{REPO}]\ntrigger: failure\nevidence:\n  - {GOOD}\n---\n\n# Howto\n\nBody.\n",
            encoding="utf-8",
        )
        return AgentResult(status="ok", text="done")


@pytest.mark.parametrize(("setting", "merged"), [("everything", False), ("decisions", True)])
def test_the_librarian_merges_quiet_notes_only_with_the_setting(vault: Vault, code: Path, setting: str, merged: bool) -> None:
    import asyncio
    from types import SimpleNamespace

    from mifal.schemas import RuntimeSettings

    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    bus = SimpleNamespace(brain=lambda: None, knowledge=lambda: None)
    env = SimpleNamespace(
        project=SimpleNamespace(root=code, mifal_dir=code / ".mifal", home=code / "home"),
        settings=RuntimeSettings(repo=REPO, brain_approval=setting), ports=SimpleNamespace(agents=_Writer(), github=None),
        bus=bus, background=None,
    )
    res = asyncio.run(librarian.run_librarian(env, REPO))  # type: ignore[arg-type]
    assert res.status == "updated"
    nid = f"repos/{REPO}/gotchas/howto"
    assert (vault.path / f"{nid}.md").is_file() is merged
    assert [n.id for n in vault.pending(REPO).notes] == ([] if merged else [nid])
    assert [a.id for a in vault.auto_merged(REPO)] == ([nid] if merged else [])


def _expired_cand(cid: str, repo: str, title: str) -> dict:
    return {"id": cid, "repo": repo, "title": title, "first_seen": "2020-01-01T00:00:00Z", "evidence": [], "runs": []}


class _Failing:
    async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
        from mifal.runtime.ports import AgentResult

        return AgentResult(status="error", text="", error="boom")


def _librarian_env(code: Path, agents: object):  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from mifal.schemas import RuntimeSettings

    return SimpleNamespace(
        project=SimpleNamespace(root=code, mifal_dir=code / ".mifal", home=code / "home"),
        settings=RuntimeSettings(repo=REPO, brain_approval="everything"), ports=SimpleNamespace(agents=agents, github=None),
        bus=SimpleNamespace(brain=lambda: None, knowledge=lambda: None), background=None,
    )


def test_the_librarian_expires_only_its_own_repos_candidates_after_the_commit(
    vault: Vault, code: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from mifal.runtime import learning_gate

    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)
    learning_gate._save_candidates(vault, [_expired_cand("c-a", REPO, "Mine"), _expired_cand("c-b", "other/repo", "Theirs")])
    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    briefs: list[str] = []

    class _Spy(_Writer):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            briefs.append(req.prompt)
            return await super().run(req, on_trace)

    res = asyncio.run(librarian.run_librarian(_librarian_env(code, _Spy()), REPO))  # type: ignore[arg-type]
    assert res.status == "updated"
    assert "Mine" in briefs[0] and "Theirs" not in briefs[0]
    assert [c["id"] for c in learning_gate.load_candidates(vault)] == ["c-b"]


def test_a_failed_librarian_run_keeps_the_expired_candidates(vault: Vault, code: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from mifal.runtime import learning_gate

    monkeypatch.setattr(learning_gate, "enabled", lambda home: True)
    learning_gate._save_candidates(vault, [_expired_cand("c-a", REPO, "Mine"), _expired_cand("c-b", "other/repo", "Theirs")])
    vault.write_raw("run", "x", "learned", repo=REPO, stem="rx")
    res = asyncio.run(librarian.run_librarian(_librarian_env(code, _Failing()), REPO))  # type: ignore[arg-type]
    assert res.status == "failed"
    assert sorted(c["id"] for c in learning_gate.load_candidates(vault)) == ["c-a", "c-b"]
