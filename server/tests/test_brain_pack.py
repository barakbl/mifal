"""Issue #260: a scoped pack of notes (by the files a step touches) replaces the hub and the note menu."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from test_runner_brief import make_ctx

from mifal import brain, brain_index, brain_migration, brain_pack, features
from mifal.brain import Vault
from mifal.config import Project
from mifal.db import create_tables, make_engine
from mifal.home import Home, home_dir
from mifal.runtime import brain_usage
from mifal.runtime.brief import RepairBriefContext, build_brief, build_repair_brief
from mifal.runtime.executor import RunExecutor
from mifal.schemas import RunRecord

R = "acme/app"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def _note(kind: str, body: str, paths: list[str] | None = None, roles: list[str] | None = None) -> str:
    meta: dict = {"type": kind, "repos": [R], "sources": []}
    if roles is not None:
        meta["roles"] = roles
    if paths is not None:
        meta["paths"] = paths
    return brain.make_note(meta, body)


def _merge(vault: Vault, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = vault.path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    vault._commit_all("seed notes")
    brain_index.rebuild(vault)


def _gotcha(name: str, body: str, paths: list[str] | None = None) -> dict[str, str]:
    return {f"repos/{R}/gotchas/{name}.md": _note("gotcha", body, paths)}


def _select(vault: Vault, role="coder", files=("web/src/app.ts",), issue="", **kw) -> brain_pack.Pack:
    return brain_pack.select(vault, R, role, list(files), issue, **kw)


def test_path_match_beats_a_note_with_more_word_overlap(vault: Vault) -> None:
    _merge(vault, {
        **_gotcha("scoped", "# Scoped\n\nUnrelated words here.", ["web/**"]),
        **_gotcha("wordy", "# Merge stage tests rebase\n\nmerge stage tests failing after a rebase merge stage"),
    })
    pack = _select(vault, issue="merge stage tests failing after a rebase", files=["web/src/app.ts"])
    assert pack.ids[0] == f"repos/{R}/gotchas/scoped"
    assert "Unrelated words here." in pack.notes[0][1]  # in full


def test_caps_notes_and_bytes_and_core_words(vault: Vault, tmp_path: Path) -> None:
    files = {}
    for i in range(12):
        files.update(_gotcha(f"g{i:02d}", f"# G{i}\n\n" + "word " * 200, ["web/**"]))
    files[f"repos/{R}/_hub.md"] = brain.make_note({"type": "hub"}, "# hub\n\n" + "map of code " * 200)
    _merge(vault, files)
    root = tmp_path / "root"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "a.md").write_text("x")
    pack = _select(vault, project_root=root)
    assert len(pack.notes) <= 8
    assert brain_pack.word_count(pack.core) <= 300 and "`docs/a.md`" in pack.core
    text = brain_pack.render(role="coder", pack=pack, vault=str(vault.path), repo=R, search=True)
    assert len(text.encode()) <= 8 * 1024
    assert len(pack.notes) < 8  # 1 KB notes: the cap, not the count, stopped it


def test_a_note_too_big_for_the_room_is_skipped_not_cut(vault: Vault) -> None:
    _merge(vault, {**_gotcha("huge", "# Huge\n\n" + "x" * 20000, ["web/**"]), **_gotcha("small", "# Small\n\nfits", ["web/**"])})
    pack = _select(vault)
    assert pack.ids == [f"repos/{R}/gotchas/small"]


def test_same_input_same_pack_and_reviewers_ignore_counters(vault: Vault) -> None:
    _merge(vault, {**_gotcha("a", "# A\n\nalpha", ["web/**"]), **_gotcha("b", "# B\n\nbeta", ["web/**"])})
    a = f"repos/{R}/gotchas/a"
    b = f"repos/{R}/gotchas/b"
    assert _select(vault) == _select(vault)
    assert _select(vault, role="reviewer", use=None) == _select(vault, role="reviewer", use=None)
    assert _select(vault, use={b: 5}).ids == [b, a]  # counters order notes that tie
    assert _select(vault, use={a: 5}).ids == [a, b]


def test_failure_names_the_test_over_command_words(vault: Vault) -> None:
    _merge(vault, {
        **_gotcha("names-test", "# Flaky\n\n`test_merge_stage_after_rebase` needs `npm ci` first."),
        **_gotcha("command-words", "# Pytest\n\npytest uv run quiet flag explained"),
    })
    tail = "FAILED tests/test_merge.py::test_merge_stage_after_rebase - assert 1 == 2\n1 failed"
    pack = _select(vault, role="repairer", files=[], failure_text=tail)
    assert pack.ids[0] == f"repos/{R}/gotchas/names-test"
    tests, errors = brain_index.failure_query(tail + "\npytest -q")
    assert tests == ["test_merge_stage_after_rebase"] and any("assert" in e for e in errors)


def test_role_order_of_kinds(vault: Vault) -> None:
    _merge(vault, {
        **_gotcha("g", "# G\n\ngotcha", ["web/**"]),
        f"repos/{R}/decisions/d.md": _note("decision", "# D\n\ndecision", ["web/**"]),
        f"repos/{R}/conventions/c.md": _note("convention", "# C\n\nconvention", ["web/**"]),
    })

    def kinds(role: str) -> list[str]:
        return [i.split("/")[3] for i in _select(vault, role=role).ids]

    assert kinds("planner") == ["decisions", "conventions", "gotchas"]
    assert kinds("coder")[0] == "gotchas" and kinds("reviewer")[0] == "conventions"


def test_core_has_no_commands_or_links(vault: Vault) -> None:
    hub = (
        "# hub\n\nThe server is in `server/`.\n\n- [[a-link]]: a gotcha\n\nRun `npm test` to test.\n\n"
        "```\nuv run pytest\n```\n\nThe web app is in web."
    )
    _merge(vault, {f"repos/{R}/_hub.md": brain.make_note({"type": "hub"}, hub)})
    core = brain_pack.core_for(vault, R)
    assert "npm" not in core and "pytest" not in core and "[[" not in core
    assert "The server is in `server/`." in core and "The web app is in web." in core


def test_paths_in_text_and_match() -> None:
    assert brain_pack.paths_in_text("Fix `server/src/a.py` and web/x.ts, see README.md.") == [
        "server/src/a.py", "web/x.ts", "README.md"]
    assert brain_pack.path_match(["server/**"], ["server/src/a.py"])
    assert not brain_pack.path_match(["server/**"], ["web/x.ts"])
    assert brain_pack.path_match(["server/src/a.py"], ["server/src/*.py"])  # a planned glob


# ---- briefs ---------------------------------------------------------------------------------------


def _pack(vault: Vault) -> brain_pack.Pack:
    _merge(vault, {
        **_gotcha("g", "# G\n\nThe gotcha body.", ["web/**"]),
        f"repos/{R}/_hub.md": brain.make_note({"type": "hub"}, "# hub\n\nThe hub prose."),
    })
    return _select(vault)


@pytest.mark.parametrize("role", ["planner", "coder", "reviewer"])
def test_brief_has_pack_not_hub_or_menu(project: Project, tmp_path: Path, vault: Vault, role: str) -> None:
    pack = _pack(vault)
    prompt = build_brief(make_ctx(
        project, tmp_path, role=role, brain_pack=pack, brain_vault=str(vault.path), brain_repo=R, brain_search=True,
        brain_hub="HUB TEXT", brain_menu="- [[x]] (gotcha): m",
    )).prompt
    assert "The gotcha body." in prompt and "The hub prose." in prompt
    assert "HUB TEXT" not in prompt and "### Notes (" not in prompt
    assert f'--repo {R} --vault "{vault.path}"' in prompt  # the search line stays


def test_repair_brief_has_pack(project: Project, vault: Vault) -> None:
    pack = _pack(vault)
    run = RunRecord(ticket="7", seq=1, kind="issue", created_at="t")
    prompt = build_repair_brief(RepairBriefContext(
        project=project, run=run, target="n1", name="Run tests", reason="boom", brain_pack=pack,
        brain_vault=str(vault.path), brain_repo=R, brain_menu="- [[x]] (gotcha): m",
    )).prompt
    assert "The gotcha body." in prompt and "### Notes (" not in prompt and "-m mifal brain search" in prompt


def test_without_pack_the_brief_is_unchanged(project: Project, tmp_path: Path, vault: Vault) -> None:
    kw = dict(brain_hub="The hub text.", brain_menu="- [[x]] (gotcha): m", brain_vault=str(vault.path), brain_repo=R)
    other = tmp_path / "other"
    other.mkdir()
    plain = build_brief(make_ctx(project, tmp_path, **kw)).prompt
    assert plain == build_brief(make_ctx(project, other, brain_pack=None, **kw)).prompt.replace(str(other), str(tmp_path))
    assert "### Notes (" in plain and "The hub text." in plain


# ---- the executor's choice ----------------------------------------------------------------------------


def test_executor_context_toggle_and_brain_json(project: Project, tmp_path: Path, vault: Vault) -> None:
    _pack(vault)
    engine = make_engine(tmp_path / "t.db")
    create_tables(engine)
    stub = SimpleNamespace(
        env=SimpleNamespace(project=SimpleNamespace(home=Home(home_dir()), root=project.root, mifal_dir=project.mifal_dir), engine=engine),
        _issue=SimpleNamespace(title="Add thing", body="in web/src/app.ts"),
        _brain_repo=lambda: R, _brain_vault=lambda: vault,
    )
    off = RunExecutor._brain_context(stub, "web/src/app.ts", role="coder", files=["web/src/app.ts"])
    assert set(off) == {"brain_hub", "brain_menu", "brain_vault", "brain_repo"}
    assert off["brain_menu"] == brain_index.note_menu(vault, R, "web/src/app.ts")
    assert off["brain_hub"] == brain.hub_for_repo(vault, R)
    features.set_feature(Home(home_dir()), "mifal-260-brain-pack", "on", by="test")
    on = RunExecutor._brain_context(stub, "", role="coder", files=["web/src/app.ts"])
    assert on["brain_hub"] == "" and on["brain_menu"] == "" and on["brain_pack"].ids == [f"repos/{R}/gotchas/g"]
    shown = RunExecutor._brain_shown(stub, on)
    assert shown.injected == [f"repos/{R}/gotchas/g"] and shown.shown == shown.injected
    assert shown.reasons == {f"repos/{R}/gotchas/g": "paths"} and shown.pack_bytes > 0
    data = brain_usage.build(
        vault.path, tmp_path / "none.jsonl", "", shown.shown, shown.inlined, shown.injected,
        reasons=shown.reasons, pack_bytes=shown.pack_bytes,
    )
    assert data["injected"] == [f"repos/{R}/gotchas/g"]
    assert data["reasons"] == shown.reasons and data["bytes"] == shown.pack_bytes


def test_each_chosen_note_gets_a_reason(vault: Vault) -> None:
    _merge(vault, {
        **_gotcha("names-test", "# Flaky\n\n`test_merge_stage_after_rebase` needs `npm ci` first.", ["docs/**"]),
        **_gotcha("scoped", "# Scoped\n\nweb stuff", ["web/**"]),
        **_gotcha("filler", "# Filler\n\nnothing alike", ["docs/**"]),
    })
    tail = "FAILED tests/test_merge.py::test_merge_stage_after_rebase - assert 1 == 2"
    pack = _select(vault, files=["web/src/app.ts"], issue="quokka parser", failure_text=tail)
    base = f"repos/{R}/gotchas/"
    assert pack.reasons[base + "names-test"] == "failure"
    assert pack.reasons[base + "scoped"] == "paths"
    assert base + "filler" not in pack.ids
    assert set(pack.reasons) == set(pack.ids)
    assert set(pack.reasons.values()) <= {"failure", "paths", "text"}


def test_a_step_without_a_failure_has_only_paths_reasons(vault: Vault) -> None:
    _merge(vault, {**_gotcha("scoped", "# Scoped\n\nweb", ["web/**"]), **_gotcha("other", "# Other\n\nzzz", ["docs/**"])})
    pack = _select(vault)
    assert pack.reasons == {f"repos/{R}/gotchas/scoped": "paths"}


def test_filler_off_changes_nothing_because_filler_is_never_picked(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    _merge(vault, {
        **_gotcha("scoped", "# Scoped\n\nweb", ["web/**"]),
        **_gotcha("stale", "# Stale\n\nnothing `test_x_stale` here", ["docs/**"]),
        **_gotcha("other", "# Other\n\nzzz", ["docs/**"]),
    })
    off = frozenset({base + "stale"})
    assert _select(vault, filler_off=off) == _select(vault) and _select(vault).ids == [base + "scoped"]
    assert _select(vault, filler_off=off, failure_text="FAILED tests/t.py::test_x_stale").reasons[base + "stale"] == "failure"
    assert _select(vault, filler_off=off, files=["docs/a.md"]).reasons[base + "stale"] == "paths"


# ---- relevance, minimum, no padding, roles (#720) ---------------------------------------------------------


def test_planner_gets_the_relevant_convention_and_no_unrelated_decision(vault: Vault) -> None:
    base = f"repos/{R}"
    _merge(vault, {
        f"{base}/decisions/d1.md": _note("decision", "# Parking\n\nA workflow parks refuses conflict"),
        f"{base}/decisions/d2.md": _note("decision", "# Phone audit\n\nTime limit per side settings"),
        f"{base}/decisions/d3.md": _note("decision", "# Partial create\n\nDialog stays open with notice"),
        f"{base}/conventions/c.md": _note("convention", "# Quokka tokens\n\nThe quokka parser reads tokens in order"),
    })
    pack = _select(vault, role="planner", files=[], issue="Make the quokka parser read tokens faster")
    assert pack.ids == [f"{base}/conventions/c"]


def test_failure_and_paths_stay_first_over_text_and_kind(vault: Vault) -> None:
    base = f"repos/{R}"
    _merge(vault, {
        f"{base}/gotchas/by-failure.md": _note("gotcha", "# Misc\n\n`test_zeta_case` is flaky", ["docs/**"]),
        f"{base}/gotchas/by-path.md": _note("gotcha", "# Other\n\nnothing alike", ["web/**"]),
        f"{base}/decisions/texty.md": _note("decision", "# Quokka parser tokens\n\nquokka parser tokens everywhere"),
    })
    pack = _select(vault, role="planner", issue="quokka parser tokens", failure_text="FAILED tests/t.py::test_zeta_case")
    assert pack.ids == [f"{base}/gotchas/by-failure", f"{base}/gotchas/by-path"]  # the failure's words are the text query
    pack = _select(vault, role="planner", issue="quokka parser tokens")
    assert pack.ids == [f"{base}/gotchas/by-path", f"{base}/decisions/texty"]
    assert pack.reasons == {f"{base}/gotchas/by-path": "paths", f"{base}/decisions/texty": "text"}


def test_one_common_word_is_not_a_text_match(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    files = {f"{base}n{i}.md": _note("gotcha", f"# Note {i}\n\nThe pipeline word appears here {i}") for i in range(10)}
    _merge(vault, files)
    assert _select(vault, files=[], issue="pipeline changes").ids == []  # in every note: not rare, not in a title
    _merge(vault, {f"{base}rare.md": _note("gotcha", "# Rare\n\nzebra stripes pipeline")})
    assert _select(vault, files=[], issue="zebra pipeline").ids == []  # one rare word only
    assert _select(vault, files=[], issue="zebra stripes pipeline").ids == [f"{base}rare"]  # two rare words


def test_a_common_word_in_the_titles_is_not_a_text_match(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    _merge(vault, {f"{base}c{i}.md": _note("gotcha", f"# Workflow page {i}\n\nbody {i}") for i in range(10)})
    assert _select(vault, files=[], issue="workflow trouble").ids == []


def test_plural_and_singular_are_one_word(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    _merge(vault, {f"{base}t.md": _note("gotcha", "# Zebra crossing\n\nbody"), f"{base}u.md": _note("gotcha", "# Other\n\nbody")})
    assert _select(vault, files=[], issue="the zebras problem").ids == [f"{base}t"]


def test_a_word_of_the_title_is_a_text_match(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    _merge(vault, {f"{base}t.md": _note("gotcha", "# Zebra crossing\n\nbody"), f"{base}u.md": _note("gotcha", "# Other\n\nbody")})
    assert _select(vault, files=[], issue="the zebra problem").ids == [f"{base}t"]


def test_two_relevant_notes_make_a_pack_of_two(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    _merge(vault, {
        **{f"{base}x{i}.md": _note("gotcha", f"# X{i}\n\nunrelated {i}") for i in range(7)},
        f"{base}a.md": _note("gotcha", "# A\n\nscoped", ["web/**"]),
        f"{base}b.md": _note("gotcha", "# B\n\nscoped too", ["web/**"]),
    })
    assert len(_select(vault).notes) == 2


@pytest.mark.parametrize("role", ["planner", "coder", "reviewer", "repairer"])
def test_manager_notes_reach_no_other_role(vault: Vault, role: str) -> None:
    base = f"repos/{R}"
    _merge(vault, {
        f"{base}/conventions/how-the-owner-handles-ci.md": _note("convention", "# How the owner handles ci\n\nweb", ["web/**"]),
        f"{base}/conventions/m.md": _note("convention", "# M\n\nweb", ["web/**"], roles=["manager"]),
        f"{base}/conventions/both.md": _note("convention", "# Both\n\nweb", ["web/**"], roles=["Manager", role]),
        f"{base}/conventions/ok.md": _note("convention", "# Ok\n\nweb", ["web/**"]),
    })
    assert _select(vault, role=role).ids == [f"{base}/conventions/both", f"{base}/conventions/ok"]
    ids = {n["id"] for n in brain_index.pack_candidates(vault, R)}
    assert f"{base}/conventions/m" in ids and f"{base}/conventions/how-the-owner-handles-ci" in ids  # the index keeps them


def test_roles_of_reads_a_string_or_a_list() -> None:
    assert brain_index.roles_of({"roles": "Manager"}) == ["manager"]
    assert brain_index.roles_of({"roles": ["planner", " Coder "]}) == ["planner", "coder"]
    assert brain_index.roles_of({}) == [] and brain_index.roles_of({"roles": 3}) == []


def test_a_round_of_reviewers_gets_the_same_section_byte_for_byte(vault: Vault) -> None:
    base = f"repos/{R}/gotchas/"
    _merge(vault, {
        f"{base}a.md": _note("gotcha", "# A\n\nalpha", ["web/**"]), f"{base}b.md": _note("gotcha", "# B\n\nbeta", ["web/**"]),
        f"{base}c.md": _note("gotcha", "# Quokka parser\n\nquokka parser"),
    })
    def section() -> str:
        pack = _select(vault, role="reviewer", use=None, issue="quokka parser")
        return brain_pack.render(role="reviewer", pack=pack, vault=str(vault.path), repo=R, search=True)
    assert section() == section() and "quokka" in section()


# ---- the one-time pass ---------------------------------------------------------------------------


def test_scope_notes_gives_paths_once_through_the_pending_branch(project: Project, vault: Vault) -> None:
    (project.root / "server").mkdir(exist_ok=True)
    for n in ("a.py", "b.py", "c.py"):
        (project.root / "server" / n).write_text("x")
    (project.root / "web.ts").write_text("x")
    _merge(vault, {
        f"repos/{R}/gotchas/cites.md": brain.make_note(
            {"type": "gotcha", "evidence": ["server/a.py:12", "server/b.py: foo", "run 12"]},
            "# Cites\n\nSee `server/c.py` and `web.ts`.\n\nEvidence: server/a.py:12"),
        f"repos/{R}/gotchas/plain.md": _note("gotcha", "# Plain\n\nNo code here."),
        f"repos/{R}/gotchas/done.md": _note("gotcha", "# Done\n\nSee `web.ts`.", ["keep/**"]),
    })
    changed = brain_migration.scope_notes(project, vault, R)
    assert changed == [f"repos/{R}/gotchas/cites.md"]
    meta, _ = brain.split_frontmatter((vault.worktree / changed[0]).read_text())
    assert meta["paths"] == ["server/**", "web.ts"]
    assert "paths" not in brain.split_frontmatter((vault.path / changed[0]).read_text())[0]  # main is untouched
    assert brain_migration.scope_notes(project, vault, R) == []  # safe to run again
