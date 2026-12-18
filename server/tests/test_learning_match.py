"""One fact, one entry (#1040, docs/brain.md §3): a restatement counts as a sighting of what the brain already holds."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from api_helpers import iso_ago, step

from mifal import brain, brain_index
from mifal.runtime import learning_gate, learning_match, retro
from mifal.schemas import IssueRef, RetroLearning, RunRecord

NOW = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc)

# The Seen once list of 18 Dec 2026, as (title, body, evidence): each group is one fact. The titles are the ones from the
# ticket or the vault. Bodies and evidence are copied from the vault's candidates, notes and run logs where it holds the
# entry (ARIA[0], SERIAL, PYTHONPATH[0] and [1], SED, ZSH, NPM); the other members are reconstructed (the vault no longer
# holds them: they were confirmed, merged or dropped), and so is the title of PYTHONPATH[1] (the run log keeps no title).
ARIA = [
    ("Playwright click on aria-disabled element needs force",
     "Playwright's `click()` waits forever on an element with `aria-disabled` (it never becomes actionable). In e2e specs "
     "use `click({ force: true })` when the disabled state is the thing under test.",
     ["04-coder", "`npm run e2e` → R21 timed out at 30s until force:true was added (per Coder learning in step 04-coder)"]),
    ("Playwright click on aria-disabled button needs force: true",
     "A click on a button with aria-disabled times out in Playwright; it needs force: true to go through.",
     ["web/e2e/run.spec.ts: openRun"]),
]
SERIAL = [
    ("Playwright serial mode skips tests after a failure",
     "`web/e2e/brain-map.spec.ts` uses `test.describe.configure({ mode: 'serial' })`, so one failure skips all later tests. "
     "Run new tests with `-g`. Playwright also clears `web/test-results/` (including `spec-shots`) on each run, so re-run "
     "the group before looking at screenshots.",
     ["`npx playwright test e2e/brain-map.spec.ts` → 18 passed, then R8 failed and 21 did not run"]),
    ("brain-map e2e: serial mode and pointer position",
     "`web/e2e/brain-map.spec.ts` runs in serial mode, so the first failure skips the rest. Iterate with "
     "`npx playwright test e2e/brain-map.spec.ts -g \"<name>\"`.\n\nAfter clicking a control such as fit, the pointer stays "
     "over its panel and a later `mouse.wheel` does nothing. Move the mouse onto the pane first. The canvas's top-left "
     "(crumb) and bottom-right (zoom bar) are panels, so start drags elsewhere.",
     ["`npx playwright test e2e/brain-map.spec.ts` → 1 failed, 38 did not run", "04-coder"]),
]
TITLE_ATTR = [
    ("Native title= attribute is not an accessible name",
     "A native title= tooltip is not read as the accessible name of a control; use aria-label.",
     ["web/src/components/Icon.tsx: IconButton"]),
    ("Do not rely on the native title= tooltip for an accessible name",
     "The native title= attribute is not the accessible name of a button, so getByRole with a name does not find it.",
     ["web/src/components/Toolbar.tsx: Toolbar"]),
    ("Native title= tooltips do not name a control for tests or screen readers",
     "A native title= tooltip is no accessible name: getByRole(name) fails. Give the control an aria-label.",
     ["web/src/components/Nav.tsx: NavLink"]),
]
PYTHONPATH = [
    ("PYTHONPATH is preset: append to it, don't replace it",
     "In agent sessions `PYTHONPATH` already points at the agent-tests plugin dir. Running `PYTHONPATH=tests uv run pytest "
     "-p chaos ...` (as written in CLAUDE.md) fails with `Error importing plugin \"mifal_agent_tests\"`. Use "
     "`PYTHONPATH=tests:$PYTHONPATH` instead.",
     ["`PYTHONPATH=tests uv run pytest -p nonexist_x` → plugin lookup uses the path (error names the missing module only)",
      "`uv run pytest tests/test_junit.py -p randomly` → prints `Using --randomly-seed=…`", "CLAUDE.md:1"]),
    ("The chaos command replaces the preset PYTHONPATH",  # title reconstructed; body and evidence are run 1060's learning
     "In this environment `PYTEST_ADDOPTS=-p mifal_agent_tests` is set and `PYTHONPATH` points at its plugin folder. "
     "Running with `PYTHONPATH=tests` alone drops that path and fails with \"No module named 'mifal_agent_tests'\". "
     "Use `PYTHONPATH=tests:$PYTHONPATH`.",
     ["`PYTHONPATH=tests uv run pytest -p chaos ...` → plugin import error; with `tests:$PYTHONPATH` → 107 passed."]),
    ("Replacing PYTHONPATH in the chaos command breaks the preset path",
     "`PYTHONPATH=tests uv run pytest -p chaos` in docs/flaky-tests.md sets PYTHONPATH and so replaces the preset one that "
     "points at the agent-tests plugin folder; the plugin import fails. Append to it: `PYTHONPATH=tests:$PYTHONPATH`.",
     ["docs/flaky-tests.md: chaos"]),
]
SED = ("BSD sed on macOS: use python for multi-line edits",
       "The dev machine is macOS (BSD `sed`). `sed -i` needs `-i ''`, and a newline in the replacement text fails with "
       "`extra characters at the end of p command`. For multi-line edits use a short python script or the Edit tool instead "
       "of sed.",
       ["`sed -i packages/eifo-api/src/e...` → sed: 1: \"packages/eifo-api/src/e ...\": extra characters at the end of p command",
        "03-coder"])
# the second sighting of the same fact (reconstructed: the ticket names it, the vault holds no second entry)
SED2 = ("macOS sed -i needs an empty suffix: sed -i ''",
        "BSD sed (macOS) takes the backup suffix as a separate argument, so sed -i '' edits in place; a newline in the "
        "replacement fails with extra characters at the end of p command.",
        ["`sed -i packages/eifo-api/src/e...` → sed: 1: \"packages/eifo-api/src/e ...\": extra characters at the end of p command"])
ZSH = ("Agent Bash runs under zsh: unmatched globs abort the command",
       "Agent shells are zsh, so an unquoted pattern like `grep --include=*.py` fails with `no matches found` before grep "
       "runs. Roles with Bash get a `setopt nonomatch` prefix, but only roles whose tools include Bash (the review fix "
       "scoped it that way). When writing agent Bash commands, quote globs.",
       ["04-coder", "34-coder", "`grep --include=*.py` → zsh: no matches found (issue 718 text, 221 calls a week)"])
NPM = ("Run npm ci in fe before building the UI",
       "`fe/node_modules` may be absent in a fresh worktree. Run `npm ci` in `fe/` first. Without it, `npm run build` fails "
       "with `tsc: command not found`.",
       ["`npm run build` → \"tsc: command not found\" (Coder handoff note, before npm ci)"])

GROUPS = [ARIA, SERIAL, TITLE_ATTR, PYTHONPATH, [SED, SED2], [ZSH], [NPM]]


def same(a: tuple, b: tuple) -> bool:
    lr = RetroLearning.model_validate({
        "title": a[0], "body_md": a[1], "destination": "memory", "trigger": "observation", "kind": "convention",
        "evidence": ["x.py:1"],
    })
    doc = learning_match.Doc("candidate", "c", b[0], b[1], tuple(b[2]))
    return learning_match.find_match(lr, list(a[2]), [doc]) is not None


@pytest.mark.parametrize("group", [g for g in GROUPS if len(g) > 1])
def test_every_pair_of_one_fact_matches(group: list[tuple]) -> None:
    for i, a in enumerate(group):
        for b in group[i + 1:]:
            assert same(a, b) and same(b, a), (a[0], b[0])


def test_unrelated_pairs_of_the_list_do_not_match() -> None:
    reps = [g[0] for g in GROUPS]
    for i, a in enumerate(reps):
        for b in reps[i + 1:]:
            assert not same(a, b), (a[0], b[0])
    # the three machine facts are different facts
    assert not same(SED, ZSH) and not same(ZSH, NPM) and not same(SED, NPM)
    # and a title-attribute learning is not a PYTHONPATH one even with the other members of the group
    for a in TITLE_ATTR + SERIAL:
        for b in PYTHONPATH:
            assert not same(a, b) and not same(b, a)


def test_a_shared_generic_command_alone_does_not_match_unrelated_learnings() -> None:
    a = ("Quote globs in zsh", "An unmatched pattern stops the shell.", ["`cd server && uv run pytest -q` → ok"])
    b = ("Playwright needs force on aria-disabled", "The click times out otherwise.", ["`uv run pytest -q` → ok"])
    assert learning_match.command_match(a[2], b[2])
    assert not same(a, b) and not same(b, a)


def test_a_command_or_a_symbol_alone_matches_and_a_trivial_command_or_bare_path_does_not() -> None:
    assert learning_match.command_match(["`cd server && uv run pytest -q tests/x.py` → ok"], ["`pytest -q tests/x.py` → ok"])
    assert not learning_match.command_match(["`git` → x"], ["`git` → y"])
    assert learning_match.symbol_match(["a/b.py: gate"], ["a/b.py: gate", "c.py:1"])
    assert not learning_match.symbol_match(["a/b.py:12"], ["a/b.py:12"])
    assert not learning_match.symbol_match(["a/b.py: gate"], ["a/b.py: other"])


def test_a_machine_fact_names_no_file_of_the_repo() -> None:
    assert learning_match.is_machine_fact("environment", SED[2])
    assert not learning_match.is_machine_fact("environment", [*SED[2], "server/x.py:3"])
    assert not learning_match.is_machine_fact("environment", ["a/b.py: gate"])
    assert not learning_match.is_machine_fact("convention", SED[2])
    assert not learning_match.is_machine_fact("environment", ["01-tests"])


# ---- the gate ---------------------------------------------------------------------------------------------


def run_with(tmp_path: Path, repo_dir: str, seq: int, commands: str = "") -> learning_gate.RunEvidence:
    rec = RunRecord(
        ticket="9", seq=seq, kind="issue", status="succeeded", created_at=iso_ago(5),  # type: ignore[arg-type]
        issue=IssueRef(number=9, title="Fix", url="u"),
        steps=[step(1, "n1", "Tests", "check", status="succeeded", summary="ok")],
    )
    run_dir = tmp_path / repo_dir / f"run-{seq}"
    (run_dir / "steps" / "01-tests").mkdir(parents=True, exist_ok=True)
    (run_dir / "steps" / "01-tests" / "command.txt").write_text(commands)
    return learning_gate.RunEvidence(
        record=rec, run_dir=run_dir, events_file=run_dir / "events.jsonl", worktree=None, project_root=None,
    )


def machine(t: tuple, **kw) -> RetroLearning:
    return RetroLearning.model_validate({
        "title": t[0], "body_md": t[1], "destination": "memory", "trigger": "observation", "kind": "environment",
        "evidence": t[2], **kw,
    })


CMDS = "sed -i '' s/a/b/ f.txt ; grep -rn x *.nothing ; npm ci ; sed -i packages/eifo-api/src/e..."


@pytest.fixture
def vault(tmp_path: Path) -> brain.Vault:
    v = brain.Vault(tmp_path / "vault")
    v.ensure()
    return v


def test_a_machine_fact_seen_in_two_repos_is_confirmed_with_both_repos(tmp_path: Path, vault: brain.Vault) -> None:
    a = learning_gate.gate(vault, "o/eifo", [machine(SED)], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    assert a.waiting == [SED[0]] and not a.qualified
    [cand] = learning_gate.open_candidates(vault, "o/eifo")
    assert cand["repo"] == "" and cand["scope"] == "machine"
    assert [c["id"] for c in learning_gate.open_candidates(vault, "o/mifal")] == [cand["id"]]  # every repo sees it

    b = learning_gate.gate(vault, "o/mifal", [machine(SED2)], run_with(tmp_path, "b", 2, CMDS), now=NOW)
    [q] = b.qualified
    assert (q.how, q.runs, q.scope, q.repos) == ("restated", 2, "machine", ["o/eifo", "o/mifal"])
    assert b.matched == [(SED2[0], SED[0])]
    assert learning_gate.open_candidates(vault) == []

    digest = retro.run_digest(run_with(tmp_path, "b", 2).record, tmp_path, [], gated=b)
    assert "Scope: machine (repos: o/eifo, o/mifal)" in digest
    assert f"- {SED2[0]} - matched {SED[0]} (restated)" in digest


def test_a_machine_fact_does_not_cross_into_another_home(tmp_path: Path, vault: brain.Vault) -> None:
    other = brain.Vault(tmp_path / "other-home-vault")
    other.ensure()
    learning_gate.gate(vault, "o/eifo", [machine(SED)], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    g = learning_gate.gate(other, "o/mifal", [machine(SED2)], run_with(tmp_path, "b", 2, CMDS), now=NOW)
    assert g.waiting == [SED2[0]] and not g.qualified and not g.matched


def test_a_restatement_of_an_open_candidate_is_its_second_run(tmp_path: Path, vault: brain.Vault) -> None:
    def obs(t: tuple) -> RetroLearning:
        return RetroLearning.model_validate({
            "title": t[0], "body_md": t[1], "destination": "memory", "trigger": "observation", "kind": "test-howto",
            "evidence": [f"`{CMDS.split(' ; ')[1]}` → zsh: no matches found"],
        })

    learning_gate.gate(vault, "o/r", [obs(ARIA[0])], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    g = learning_gate.gate(vault, "o/r", [obs(ARIA[1])], run_with(tmp_path, "b", 2, CMDS), now=NOW)
    [q] = g.qualified
    assert (q.how, q.runs) == ("restated", 2)
    assert g.matched == [(ARIA[1][0], ARIA[0][0])]
    assert learning_gate.open_candidates(vault) == []
    # the same run again is not a second run
    learning_gate.gate(vault, "o/r", [obs(SERIAL[0])], run_with(tmp_path, "c", 3, CMDS), now=NOW)
    g2 = learning_gate.gate(vault, "o/r", [obs(SERIAL[1])], run_with(tmp_path, "c", 3, CMDS), now=NOW)
    assert not g2.qualified and len(learning_gate.open_candidates(vault)) == 1


NOTE_REL = "repos/o/r/gotchas/pythonpath-is-preset.md"


def add_note(vault: brain.Vault, title: str, body: str, evidence: list[str]) -> None:
    meta = {"title": title, "type": "gotcha", "kind": "environment", "runs": 2, "evidence": evidence,
            "last_confirmed": "2026-11-01", "verified": "2026-11-01"}
    vault.write_main(NOTE_REL, brain.make_note(meta, body), "add note")
    brain_index.rebuild(vault)


def test_a_restatement_of_a_note_is_a_sighting_and_makes_no_candidate(tmp_path: Path, vault: brain.Vault) -> None:
    t, body, ev = PYTHONPATH[0]
    add_note(vault, t, body, ev)
    t2, body2, _ = PYTHONPATH[1]
    lr = RetroLearning.model_validate({
        "title": t2, "body_md": body2, "destination": "memory", "trigger": "observation", "kind": "convention",
        "evidence": [f"`{CMDS.split(' ; ')[2]}` → added 400 packages"],
    })
    g = learning_gate.gate(vault, "o/r", [lr], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    assert not g.qualified and not g.waiting and g.matched == [(t2, "repos/o/r/gotchas/pythonpath-is-preset")]
    assert learning_gate.open_candidates(vault) == []
    meta, _ = brain.split_frontmatter((vault.path / NOTE_REL).read_text())
    assert meta["runs"] == 3 and meta["last_confirmed"] == "2026-12-18"
    events = [e for e in learning_gate._jsonl(vault.path / "raw" / learning_gate.EVENTS) if e["kind"] == "restated"]
    assert [(e["note"], e["run"]) for e in events] == [("repos/o/r/gotchas/pythonpath-is-preset", "9/1")]
    assert learning_gate.stats(vault, "o/r", now=NOW).restated == 1
    # the same run again changes nothing
    learning_gate.gate(vault, "o/r", [lr], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    meta, _ = brain.split_frontmatter((vault.path / NOTE_REL).read_text())
    assert meta["runs"] == 3


def test_a_title_noted_in_the_last_90_days_is_matched_and_an_older_one_is_not(tmp_path: Path, vault: brain.Vault) -> None:
    learning_gate.log_event(vault, "noted", "o/r", TITLE_ATTR[0][0], NOW - timedelta(days=89))
    learning_gate.log_event(vault, "noted", "o/r", SERIAL[0][0], NOW - timedelta(days=91))

    def obs(t: tuple) -> RetroLearning:
        return RetroLearning.model_validate({
            "title": t[0], "body_md": t[1], "destination": "memory", "trigger": "observation", "kind": "test-howto",
            "evidence": [f"`{CMDS.split(' ; ')[2]}` → added 400 packages"],
        })

    g = learning_gate.gate(vault, "o/r", [obs(TITLE_ATTR[1]), obs(SERIAL[1])], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    assert g.matched == [(TITLE_ATTR[1][0], TITLE_ATTR[0][0])]
    assert g.waiting == [SERIAL[1][0]]


def test_a_failing_sighting_write_does_not_cost_the_run_its_digest(
    tmp_path: Path, vault: brain.Vault, monkeypatch: pytest.MonkeyPatch,
) -> None:
    t, body, ev = PYTHONPATH[0]
    add_note(vault, t, body, ev)

    def boom(*a: object, **k: object) -> None:
        raise brain.BrainError("index locked")

    monkeypatch.setattr(vault, "write_main", boom)
    t2, body2, _ = PYTHONPATH[1]
    lr = RetroLearning.model_validate({
        "title": t2, "body_md": body2, "destination": "memory", "trigger": "observation", "kind": "convention",
        "evidence": [f"`{CMDS.split(' ; ')[2]}` → added 400 packages"],
    })
    g = learning_gate.gate(vault, "o/r", [lr], run_with(tmp_path, "a", 1, CMDS), now=NOW)
    assert g.matched == [(t2, "repos/o/r/gotchas/pythonpath-is-preset")]


def test_a_restated_topic_note_lists_the_new_repo(tmp_path: Path, vault: brain.Vault) -> None:
    rel = "topics/bsd-sed.md"
    meta = {"title": SED[0], "type": "gotcha", "kind": "environment", "runs": 2, "evidence": ["`sed -i x`"],
            "repos": ["o/eifo"], "last_confirmed": "2026-11-01"}
    vault.write_main(rel, brain.make_note(meta, SED[1]), "add topic")
    brain_index.rebuild(vault)
    g = learning_gate.gate(vault, "o/mifal", [machine(SED2)], run_with(tmp_path, "b", 2, CMDS), now=NOW)
    assert g.matched and not g.qualified
    got, _ = brain.split_frontmatter((vault.path / rel).read_text())
    assert got["repos"] == ["o/eifo", "o/mifal"] and got["runs"] == 3


def test_the_librarian_brief_files_a_machine_fact_under_topics() -> None:
    from mifal.runtime import librarian

    assert "`Scope: machine`" in librarian.SYSTEM_PROMPT and "topics/" in librarian.SYSTEM_PROMPT
    assert "repos:" in librarian.SYSTEM_PROMPT
