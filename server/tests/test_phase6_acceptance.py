"""Phase 6 acceptance (QA): eifo#174 reproduced with REAL check scripts, the real baseline service and the fake agent.

docs/repo-knowledge.md, "Motivating case": a pyproject repo whose test check dies with `ImportError while loading
conftest … ModuleNotFoundError: No module named …` (pytest exit 4), the same way on the base commit. Also: the
tvil-shaped migration, setup failures, the retro end to end, redaction of allow-listed values, re-verify de-duplication.
Fakes only; MIFAL_HOME and MIFAL_CLAUDE_DIR are tmp (conftest)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path

from engine_stubs import Harness, sh
from sqlmodel import Session

from mifal import brain
from mifal import profile as repo_profile
from mifal.brain import Vault
from mifal.checks import scan_checks
from mifal.explorer import check_script
from mifal.runtime import librarian, retro
from mifal.runtime.baseline import BaselineService
from mifal.runtime.checks_runner import ScriptCheckRunner
from mifal.schemas import (
    SETUP_TARGET,
    AnswerReviewRequest,
    CloseReviewRequest,
    LearningDraft,
    RepoProfile,
    RepoSettings,
    RunRecord,
    StepRecord,
    VerifiedCommand,
    WorkflowMeta,
)
from mifal.settings import save_repo_settings
from mifal.templates import load_template

from contract_helpers import without_contract
from mifal.workflows import WorkflowStore

FIXTURES = Path(__file__).parent / "fixtures" / "phase5_seeds"
SEEDS = Path(__file__).resolve().parents[1] / "src" / "mifal" / "seeds" / "checks"

#: what pytest printed in eifo#174 (exit code 4: usage error, no test result line)
EIFO_SHIM = """#!/usr/bin/env bash
echo "ImportError while loading conftest '$PWD/tests/conftest.py'." >&2
echo "tests/conftest.py:3: in <module>" >&2
echo "    from demo_core.settings import get_settings" >&2
echo "E   ModuleNotFoundError: No module named 'demo_core'" >&2
exit 4
"""


def run(coro):
    return asyncio.run(coro)


def steps(rec: RunRecord, name: str) -> list[StepRecord]:
    return [s for s in rec.steps if s.node_name == name]


def _exec(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def commit_and_push(h: Harness, files: dict[str, str], message: str = "layout") -> None:
    for rel, text in files.items():
        if rel.endswith(".sh"):
            _exec(h.root / rel, text)
        else:
            (h.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (h.root / rel).write_text(text)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", message, cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)


def real_harness(tmp_path: Path, shim: str, **kw) -> Harness:
    """A pyproject repo whose test check runs `bash pytest-shim.sh` through a REAL check script; real baseline."""
    h = Harness(tmp_path, checks=ScriptCheckRunner(), **kw)  # type: ignore[arg-type]
    commit_and_push(h, {
        "pyproject.toml": '[project]\nname = "demo"\nversion = "0.1.0"\n',
        "tests/conftest.py": "from demo_core.settings import get_settings  # noqa\n",
        "pytest-shim.sh": shim,
    })
    # the generic seed's slot (source "generic", exactly like dev/standard.yaml's run-tests.sh in eifo#174)
    _exec(h.project.checks_dir / "run-tests.sh", check_script("test", "bash pytest-shim.sh", "demo"))
    _exec(h.project.checks_dir / "lint.sh", check_script("lint", "true", "demo"))
    h.rt._baseline = BaselineService(h.project, h.ports, h.paths)  # type: ignore[assignment]
    return h


# --------------------------------------------------------------------------------------------
# 1. classified as environment, repaired, re-run, reviews, PR
# --------------------------------------------------------------------------------------------


def test_eifo_174_is_repaired_and_the_run_reaches_the_pr(tmp_path):
    async def main():
        h = real_harness(tmp_path, EIFO_SHIM)
        await h.rt.start()
        n = h.issue("Add the export [fake:repair:true]")
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        tests = steps(rec, "Run tests")
        first = tests[0]
        assert first.status == "failed" and first.failure_category == "environment"
        assert first.check_kind == "test" and first.check_source == "generic" and first.check_path == "run-tests.sh"
        # the real baseline ran the same script on the base commit and failed the same way
        assert first.baseline is not None and first.baseline.status == "fail"
        assert first.baseline.category == "environment" and first.baseline.base_sha == rec.base_sha
        # #351: what "Where the time goes" reads: the slot wait, the load at both ends, the CPU count, the baseline time
        assert first.slot_wait_ms is not None and first.slot_wait_ms >= 0 and first.cpus and first.cpus >= 1
        assert first.baseline.duration_ms is not None and first.baseline.duration_ms >= 0
        assert (first.load_start is None) == (first.load_end is None)
        # the coder was NOT looped: one Coder step, no retries counted
        assert len(steps(rec, "Coder")) == 1 and rec.retries == {}
        repair = steps(rec, "Repair Run tests")[0]
        assert repair.status == "succeeded" and repair.repair is not None and repair.repair.applied
        new_path = repair.repair.check_path
        assert new_path and new_path != "run-tests.sh" and new_path.endswith("-test.sh")
        diff = (h.paths.step_dir(str(n), 1, repair.id) / "diff.patch").read_text()
        assert "-default_cmd='bash pytest-shim.sh'" in diff and "+default_cmd=true" in diff
        # the check ran again with the rewritten script and passed; the run went on to the reviews and the PR
        assert tests[1].status == "succeeded" and tests[1].check_path == new_path and tests[1].check_source == "profile"
        assert any(s.node_name == "Code review" and s.status == "succeeded" for s in rec.steps)
        assert rec.pr is not None and h.gh.state.prs
        assert (h.project.checks_dir / "run-tests.sh").read_text() == check_script("test", "bash pytest-shim.sh", "demo")
        assert repo_profile.load_profile(h.project).commands["test"].check_path == new_path
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# 2. no fix: Environment review → Retry re-runs the check; Close works
# --------------------------------------------------------------------------------------------


def test_eifo_174_without_a_fix_asks_and_retry_reruns_the_check(tmp_path):
    async def main():
        h = real_harness(tmp_path, EIFO_SHIM)
        await h.rt.start()
        n = h.issue("Add the export")
        m = h.issue("Add the import")
        await h.run_to_idle(60)
        for num in (n, m):
            rec = h.record(num)
            assert rec.status == "waiting", rec.error
            review = steps(rec, "Environment problem")[0]
            assert review.status == "waiting" and review.review.kind == "environment" and review.review.target == "n_tests"
            assert review.review.diagnosis_md.strip()
            assert len(steps(rec, "Coder")) == 1 and len(steps(rec, "Repair Run tests")) == 1
            assert "mifal:needs-input" in h.gh.labels_of(num)
        # the board card is in the Review column with "Environment problem"
        from mifal.board import build_board

        board = build_board(h.project, h.engine, h.rt, "default")
        cards = {c.number: c for c in board.cards}
        for num in (n, m):
            assert cards[num].column == "review" and cards[num].run.review.kind == "environment"
            assert cards[num].run.review.node_name == "Environment problem"

        # Close: nothing to do
        await h.rt.close_review(m, CloseReviewRequest())
        assert h.record(m).status == "succeeded" and steps(h.record(m), "Environment problem")[0].review.closed

        # Retry (empty answer) re-runs the check: still broken → a second review, never a second repair
        await h.rt.answer_review(n, AnswerReviewRequest())
        await h.rt.run_until_idle(60)
        rec = h.record(n)
        assert rec.status == "waiting" and len(steps(rec, "Run tests")) == 2
        assert len(steps(rec, "Repair Run tests")) == 1 and len(steps(rec, "Environment problem")) == 2
        # the person fixes the environment, then retries: the check passes and the run finishes
        _exec(h.paths.worktree(str(n)) / "pytest-shim.sh", "#!/usr/bin/env bash\necho '3 passed'\n")
        await h.rt.answer_review(n, AnswerReviewRequest(note="installed the package"))
        await h.rt.run_until_idle(60)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert steps(rec, "Run tests")[-1].status == "succeeded"
        # #370: the note goes to the Coder (a second round), then the check runs again
        assert len(steps(rec, "Coder")) == 2
        assert "mifal:needs-input" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# 3. a coder retry that changes nothing after a code failure: no-progress → the same path
# --------------------------------------------------------------------------------------------


def test_coder_that_changes_nothing_takes_the_environment_path(tmp_path):
    # fails like a real test failure, but only once the Coder touched the tree: the baseline (base commit) passes
    shim = """#!/usr/bin/env bash
if [ -f MIFAL_FAKE.md ]; then echo "FAILED tests/test_a.py::test_x - AssertionError"; echo "1 failed, 3 passed"; exit 1; fi
echo "4 passed"
"""
    async def main():
        h = real_harness(tmp_path, shim, responses=[
            {"match": {"role": "coder", "attempt": 2}, "edits": [], "text": "The test step is broken; nothing to change."},
        ])
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        first = steps(rec, "Run tests")[0]
        assert first.baseline is not None and first.baseline.status == "pass"
        coders = steps(rec, "Coder")
        assert len(coders) == 2 and coders[0].commit and coders[1].commit is None
        assert first.failure_category == "environment"  # re-labelled by the no-progress rule
        assert len(steps(rec, "Repair Run tests")) == 1 and len(steps(rec, "Run tests")) == 1
        review = steps(rec, "Environment problem")[0]
        assert rec.status == "waiting" and review.review.target == "n_tests"
        prompt = (h.paths.step_dir(str(n), 1, steps(rec, "Repair Run tests")[0].id) / "prompt.md").read_text()
        assert "The Coder changed nothing after Run tests failed" in prompt
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# 4. setup: a failing install → Repair setup → Environment review; Retry re-runs the install
# --------------------------------------------------------------------------------------------


def test_failing_install_is_repaired_or_asked_and_retry_reruns_setup(tmp_path):
    async def main():
        h = real_harness(tmp_path, "#!/usr/bin/env bash\necho '1 passed'\n")
        fp = repo_profile.setup_fingerprint(h.git, "origin/main", repo_profile.setup_globs(None))
        repo_profile.save_profile(h.project, RepoProfile(
            status="partial", setup_fingerprint=fp,
            install=VerifiedCommand(kind="install", command="echo resolving; exit 3", status="fail"),
        ))
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "waiting", rec.error
        assert rec.setup is not None and rec.setup.status == "fail" and rec.setup.exit_code == 3
        assert "resolving" in (h.paths.run_dir(str(n), 1) / "setup.log").read_text()
        assert steps(rec, "Repair setup")[0].status == "succeeded" and rec.repairs == {SETUP_TARGET: 1}
        review = steps(rec, "Environment problem")[0]
        assert review.review.target == SETUP_TARGET and not steps(rec, "Planner")  # nothing ran past setup
        # the person fixes the install command, then retries: setup re-runs (forced) and the run goes on
        prof = repo_profile.load_profile(h.project)
        prof.install = VerifiedCommand(kind="install", command="echo ok", status="unverified")
        repo_profile.save_profile(h.project, prof)
        await h.rt.answer_review(n, AnswerReviewRequest())
        await h.rt.run_until_idle(60)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.setup.status == "pass" and rec.setup.command == "echo ok"
        assert any(e["type"] == "setup.finished" for e in h.events(n))
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# 5. allow-listed secret values never land in a persisted run file or an API response
# --------------------------------------------------------------------------------------------

SECRET = "zq-fake-secret-8f3a1c"  # an allowed value whose name does not look secret (DEMO_CFG)
TOKEN = "tok42"  # short, but its name looks secret (DEMO_TOKEN)


def test_allowed_env_values_are_redacted_everywhere(tmp_path, web_dist):
    shim = '#!/usr/bin/env bash\necho "config=$DEMO_CFG token=$DEMO_TOKEN"\necho "1 passed"\n'

    async def main() -> Harness:
        h = real_harness(tmp_path, shim, responses=[
            {"match": {"role": "coder"}, "text": f"Used {SECRET} and {TOKEN} to connect.",
             "edits": [{"path": "MIFAL_FAKE.md", "append": "x\n"}]},
        ])
        (h.root / ".env").write_text(f"DEMO_CFG={SECRET}\nDEMO_TOKEN={TOKEN}\nOTHER=not-allowed-value-xyz\n")
        save_repo_settings(h.project, RepoSettings(env_allow=["DEMO_CFG", "DEMO_TOKEN"]))
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coder = steps(rec, "Coder")[0]
        assert "«redacted»" in coder.summary
        # the check really got the value (its JSON echoed it, redacted on the way in)
        tests = steps(rec, "Run tests")[0]
        out = (h.paths.step_dir(str(n), 1, tests.id) / "stdout.log").read_text()
        assert "config=«redacted» token=«redacted»" in out
        await retro.wait_idle()
        await h.rt.stop()
        return h

    h = run(main())
    leaks = []
    for p in (h.project.mifal_dir).rglob("*"):
        if p.is_file() and "worktree" not in p.parts and p.suffix in (".json", ".jsonl", ".md", ".log", ".patch", ".txt"):
            text = p.read_text(encoding="utf-8", errors="replace")
            if SECRET in text or f"token={TOKEN}" in text or f"Used {SECRET}" in text:
                leaks.append(str(p.relative_to(h.root)))
    assert leaks == []
    # a short value is redacted only when its name looks secret: plain words ("test", "tok42" elsewhere) survive
    assert "pytest-shim.sh" in (h.project.checks_dir / "run-tests.sh").read_text()

    from api_helpers import app_client, stub_factory

    with app_client(h.project, web_dist, runtime_factory=stub_factory()) as c:
        ticket = str(h.gh.state.issues[0].number)
        for url in (f"/api/repos/test/runs/{ticket}/1", f"/api/repos/test/runs?ticket={ticket}", "/api/repos/test/env",
                    "/api/repos/test/profile"):
            r = c.get(url)
            assert r.status_code == 200, (url, r.text)
            assert SECRET not in r.text and f"token={TOKEN}" not in r.text, url
        env = c.get("/api/repos/test/env").json()
        assert {e["name"] for e in env if e["allowed"]} == {"DEMO_CFG", "DEMO_TOKEN"}


def test_agent_learnings_are_redacted_before_they_reach_the_brain(project, tmp_path):
    from mifal.brain import Vault
    from mifal.runtime.redact import project_redactor

    (project.root / ".env").write_text(f"DEMO_CFG={SECRET}\n")
    save_repo_settings(project, RepoSettings(env_allow=["DEMO_CFG"]))
    vault = Vault(tmp_path / "brain")
    entry = vault.write_raw(
        "inbox", f"Connect with {SECRET}", f"export DEMO_CFG={SECRET}", repo="acme/widgets",
        redactor=project_redactor(project),
    )
    assert SECRET not in entry.title and SECRET not in entry.body_md and "«redacted»" in entry.body_md
    on_disk = "".join(p.read_text(encoding="utf-8") for p in (vault.path / "raw").rglob("*.md"))
    assert SECRET not in on_disk


# --------------------------------------------------------------------------------------------
# 6. retro end to end: run → retro → raw digest in the brain → API → (UI in e2e)
# --------------------------------------------------------------------------------------------


def test_retro_end_to_end_with_the_fake_agent(tmp_path, web_dist):
    """Phase 7: the retro writes a raw run digest into the brain instead of inbox items."""
    async def main() -> tuple[Harness, int]:
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Speed up imports [fake:learn]")
        await h.run_to_idle(60)
        await retro.wait_idle()
        await librarian.wait_idle()
        await h.rt.stop()
        return h, n

    h, n = run(main())
    rec = h.record(n)
    assert rec.status == "succeeded" and rec.retro is not None and rec.retro.status == "succeeded", rec.retro
    assert rec.retro.items == []
    retro_dir = h.paths.run_dir(str(n), 1) / "retro"
    assert (retro_dir / "prompt.md").is_file() and (retro_dir / "output.md").is_file()
    assert not (h.project.mifal_dir / "knowledge").exists()
    vault = Vault(brain.brain_dir(""))
    raw = [e for e in vault.list_raw() if e.kind == "run"]
    assert len(raw) == 1 and "Learning from Speed up imports" in raw[0].body_md and "## Steps" in raw[0].body_md

    from api_helpers import app_client, stub_factory

    with app_client(h.project, web_dist, runtime_factory=stub_factory()) as c:
        assert c.get("/api/repos/test/knowledge").status_code == 404  # the item routes are gone
        run_view = c.get(f"/api/repos/test/runs/{n}/1").json()
        assert run_view["record"]["retro"]["status"] == "succeeded" and run_view["record"]["retro"]["items"] == []


def test_runtime_stop_cancels_a_running_retro(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "retro"}, "delay_s": 30}])
        await h.rt.start()
        n = h.issue("Speed up imports [fake:learn]")
        await h.rt.sync_now()
        await h.rt.run_until_idle(60)  # runs only: the retro (30 s) must still be in the background set
        assert h.rt._background, "the retro runs in the runtime's background set"
        await asyncio.wait_for(h.rt.stop(), 10)
        assert not h.rt._background
        rec = h.record(n)
        assert rec.status == "succeeded" and rec.retro.status == "failed" and "Interrupted" in rec.retro.error

    run(main())


# --------------------------------------------------------------------------------------------
# 7. re-verify: a stale profile starts ONE verify, never a storm
# --------------------------------------------------------------------------------------------


def test_stale_profile_reverifies_once_not_at_every_run_start(tmp_path):
    async def main():
        h = Harness(tmp_path)
        repo_profile.save_profile(h.project, RepoProfile(status="unverified", setup_fingerprint=""))  # bootstrapped
        await h.rt.start()
        calls: list[str] = []
        real = h.rt.start_explore

        async def counting(mode="full"):
            calls.append(mode)
            return await real(mode)

        h.rt.start_explore = counting  # type: ignore[method-assign]
        # a bootstrapped (never verified) profile is never auto-verified: only a manual Re-verify runs it
        assert await h.rt.maybe_reverify(git_fetched=False) is None and calls == []
        prof = repo_profile.load_profile(h.project)
        prof.setup_fingerprint = "old"
        repo_profile.save_profile(h.project, prof)
        # every issue run start (and the hub's 15-minute loop) asks; the explore run fails or never fixes the
        # fingerprint: only the first ask starts a verify
        first = await h.rt.maybe_reverify(git_fetched=False)
        assert first is not None and calls == ["verify"]
        await h.rt.run_until_idle(60)
        for _ in range(3):
            assert await h.rt.maybe_reverify(git_fetched=True) is None
        assert calls == ["verify"]
        # a NEW change of the setup files is a new target: verify again
        prof = repo_profile.load_profile(h.project)
        prof.setup_fingerprint = "stale"
        repo_profile.save_profile(h.project, prof)
        commit_and_push(h, {"pyproject.toml": '[project]\nname = "demo"\n'}, "deps")
        assert await h.rt.maybe_reverify(git_fetched=False) is not None and calls == ["verify", "verify"]
        await h.rt.run_until_idle(60)
        await h.rt.stop()

    run(main())


def test_verified_fingerprint_matches_the_stale_check(tmp_path):
    """The fingerprint a verify run writes (at base_sha) equals the one maybe_reverify computes at origin/<base>."""
    async def main():
        h = Harness(tmp_path)
        commit_and_push(h, {"pyproject.toml": '[project]\nname = "demo"\n', "uv.lock": "x\n"})
        await h.rt.start()
        assert h.rt.status().has_profile is False  # the board's Verify banner renders with the board
        await h.rt.start_explore("verify")
        await h.rt.run_until_idle(60)
        rec = h.record("explore")
        assert rec.status == "succeeded", rec.error
        prof = repo_profile.load_profile(h.project)
        assert prof.setup_fingerprint and prof.base_sha == rec.base_sha
        now = repo_profile.setup_fingerprint(h.git, "origin/main", repo_profile.setup_globs(prof))
        assert now == prof.setup_fingerprint
        assert await h.rt.maybe_reverify(git_fetched=False) is None  # not stale: nothing starts
        assert h.rt.status().has_profile is True
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# 8. migration on a tvil-shaped repo: dev-new's test node follows the explorer's eifo-test.sh
# --------------------------------------------------------------------------------------------

_OLD_EXPLORER_SCRIPT = """#!/usr/bin/env bash
# mifal check ({kind}): generated by the explorer for eifo.
# Prints a JSON result on stdout: {{"status": "pass"|"fail", "summary": "...", "details": {{...}}}}
# Environment: MIFAL_{env}_CMD overrides the command below.

set -u

emit() {{
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import json, sys
status, summary, command, output = sys.argv[1:5]
print(json.dumps({{
    "status": status,
    "summary": summary,
    "details": {{"command": command, "output_tail": output[-4000:]}},
}}))
PY
}}

default_cmd={cmd}
cmd="${{MIFAL_{env}_CMD:-$default_cmd}}"

output="$(bash -c "$cmd" 2>&1)"
code=$?

if [ "$code" -eq 0 ]; then
  emit "pass" 'ok' "$cmd" "$output"
else
  emit "fail" "failed (exit code $code)" "$cmd" "$output"
fi
exit 0
"""


def _tvil_layout(h: Harness) -> tuple[WorkflowStore, dict[str, int]]:
    """`.mifal/checks/`: the phase-5 generic seeds + eifo-{test,lint,typecheck,build}.sh (phase-2 explorer format),
    no profile.json; workflows "eifo" (pinned to eifo-*.sh), "dev-new" (pinned to run-tests.sh and lint.sh, with an
    unsaved draft) and "default"."""
    checks = h.project.checks_dir
    for name in ("run-tests.sh", "lint.sh"):
        _exec(checks / name, (FIXTURES / name).read_text())
    cmds = {"test": "'uv run pytest -q'", "lint": "'uv run ruff check .'", "typecheck": "'uv run mypy src'",
            "build": "'uv build'"}
    for kind, cmd in cmds.items():
        _exec(checks / f"eifo-{kind}.sh", _OLD_EXPLORER_SCRIPT.format(kind=kind, env=kind.upper(), cmd=cmd))
    assert repo_profile.load_profile(h.project) is None
    with Session(h.engine) as s:
        ids = {c.path: c.id for c in scan_checks(h.project, s)}
    store = WorkflowStore(h.project)

    def pinned(paths: dict[str, str], typecheck: bool) -> object:
        g = without_contract(load_template("dev", {}))
        if not typecheck:  # dev-new came from the phase-5 template: Lint → Tests → reviews
            g.nodes = [n for n in g.nodes if n.id != "n_typecheck"]
            g.edges = [e for e in g.edges if e.target != "n_typecheck" and not (e.source == "n_typecheck" and e.outcome == "fail")]
            for e in g.edges:
                if e.source == "n_typecheck":
                    e.source, e.id = "n_lint", e.id.replace("typecheck", "lint2")
            g.edges = [e for e in g.edges if not (e.source == "n_lint" and e.target == "n_typecheck")]
        for node in g.nodes:
            if node.type == "check":
                node.check_kind = None
                node.check_id = ids[paths[node.id]]
        return g

    eifo = pinned({"n_tests": "eifo-test.sh", "n_lint": "eifo-lint.sh", "n_typecheck": "eifo-typecheck.sh"}, True)
    devnew = pinned({"n_tests": "run-tests.sh", "n_lint": "lint.sh"}, False)
    for wid, graph in (("eifo", eifo), ("dev-new", devnew)):
        store.create(WorkflowMeta(id=wid, name=wid, description="d", type="dev", created_at="2026-01-01T00:00:00Z"),
                     graph, note="before phase 6")  # type: ignore[arg-type]
    store.set_active("dev-new", 1)
    store.put_draft("dev-new", devnew)  # type: ignore[arg-type]
    return store, ids


def test_migration_on_a_tvil_shaped_repo_follows_the_profile(tmp_path):
    h = Harness(tmp_path, workflow=None)
    store, ids = _tvil_layout(h)
    default_versions = [v.version for v in store.versions("default")]
    draft_before = store.draft("dev-new")[0].model_dump()

    notes = repo_profile.migrate_phase6(h.project, store, h.engine)

    # the unmodified phase-5 seeds are replaced by the runner-detecting ones
    for name in ("run-tests.sh", "lint.sh"):
        assert (h.project.checks_dir / name).read_text() == (SEEDS / name).read_text()
    # an unverified profile bootstrapped from the explorer scripts (commands parsed from `default_cmd=`)
    prof = repo_profile.load_profile(h.project)
    assert prof is not None and prof.status == "unverified" and prof.setup_fingerprint == ""
    assert {k: (c.command, c.check_path) for k, c in prof.commands.items()} == {
        "test": ("uv run pytest -q", "eifo-test.sh"), "lint": ("uv run ruff check .", "eifo-lint.sh"),
        "typecheck": ("uv run mypy src", "eifo-typecheck.sh"), "build": ("uv build", "eifo-build.sh"),
    }
    # dev-new: a new ACTIVE version whose checks follow the profile; the draft is kept as it was
    meta = store.meta("dev-new")
    assert meta.active_version == 2 and store.version("dev-new", 2).note == "Checks follow the repo profile"
    nodes = {n.id: n for n in store.version("dev-new", 2).graph.nodes if n.type == "check"}
    assert (nodes["n_tests"].check_kind, nodes["n_tests"].check_id) == ("test", None)
    assert (nodes["n_lint"].check_kind, nodes["n_lint"].check_id) == ("lint", None)
    assert store.draft("dev-new")[0].model_dump() == draft_before
    # eifo (inactive): a new version too, never activated; default (already by kind) is untouched
    assert [v.version for v in store.versions("eifo")] == [1, 2] and store.meta("eifo").active_version is None
    assert [v.version for v in store.versions("default")] == default_versions
    # THE eifo#174 fix: at step time dev-new's test node resolves to eifo-test.sh, not the generic run-tests.sh
    with Session(h.engine) as s:
        test = repo_profile.resolve_check(h.project, s, "test")
        lint = repo_profile.resolve_check(h.project, s, "lint")
    assert (test.source, test.check.path) == ("profile", "eifo-test.sh")
    assert (lint.source, lint.check.path) == ("profile", "eifo-lint.sh")
    assert any("dev-new" in n for n in notes) and any("unverified repo profile" in n for n in notes)

    # idempotent: nothing changes the second time (marker), versions and drafts stay
    assert repo_profile.migrate_phase6(h.project, store, h.engine) == []
    assert [v.version for v in store.versions("dev-new")] == [1, 2]
    (h.project.mifal_dir / ".migrations" / "phase6").unlink()  # even without the marker: no new versions
    repo_profile.migrate_phase6(h.project, store, h.engine)
    assert [v.version for v in store.versions("dev-new")] == [1, 2] and [v.version for v in store.versions("eifo")] == [1, 2]

    # and an actual run of dev-new runs eifo-test.sh (a scripted runner records the script names)
    async def main():
        h.ports.checks = h.checks  # type: ignore[assignment]
        h.rt = h.make_runtime()
        repo_profile.save_profile(h.project, prof.model_copy(update={  # current fingerprint: no re-verify noise
            "setup_fingerprint": repo_profile.setup_fingerprint(h.git, "origin/main", repo_profile.setup_globs(prof)),
        }))
        await h.rt.start()
        n = h.issue("Fix the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.workflow_id == "dev-new"
        names = [c.script.name for c in h.checks.calls]
        assert names[:2] == ["eifo-lint.sh", "eifo-test.sh"] and "run-tests.sh" not in names
        await h.rt.stop()

    run(main())


def test_migration_survives_a_broken_workflow(tmp_path):
    h = Harness(tmp_path, workflow=None)
    store, _ = _tvil_layout(h)
    (store.dir("eifo") / "versions" / "v1.yaml").write_text("{not: valid")  # unreadable
    repo_profile.migrate_phase6(h.project, store, h.engine)
    assert store.meta("dev-new").active_version == 2  # the others still migrate
    assert (h.project.mifal_dir / ".migrations" / "phase6").is_file()


def test_e2e_server_never_writes_the_real_claude_dir():
    """The e2e webServer runs with its own MIFAL_CLAUDE_DIR (web/playwright.config.ts)."""
    cfg = (Path(__file__).resolve().parents[2] / "web" / "playwright.config.ts").read_text()
    assert "MIFAL_CLAUDE_DIR" in cfg
    assert os.environ.get("MIFAL_CLAUDE_DIR")  # conftest sets it at import time too
    assert json.dumps(os.environ.get("MIFAL_CLAUDE_DIR")).find("/.claude") == -1


def test_check_result_details_drop_terminal_colour_codes(tmp_path):
    """pytest/npm colour their output even without a tty; the run view and briefs show the text, not escape codes."""
    from mifal.runtime.ports import CheckRequest

    script = tmp_path / "check.sh"
    _exec(script, check_script("test", "printf '\\033[31mE   ModuleNotFoundError\\033[0m\\n'; exit 4", "demo"))
    (tmp_path / "step").mkdir()
    res = asyncio.run(ScriptCheckRunner().run(CheckRequest(script=script, cwd=tmp_path, step_dir=tmp_path / "step",
                                                           timeout_s=30, env={})))
    assert res.status == "fail" and "\x1b" not in res.details["output_tail"]
    assert "E   ModuleNotFoundError" in res.details["output_tail"]
