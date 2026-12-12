"""Phase 6 (S2): repo profile, checks by role, generic seeds, explorer verify/materialize, baseline."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import stat
import subprocess
import sys
import types
from dataclasses import dataclass
from pathlib import Path

import pytest
from engine_stubs import make_repo, sh
from sqlmodel import Session

from mifal import explorer, profile
from mifal import graph as graph_mod
from mifal.checks import scan_checks
from mifal.config import Project, load_project
from mifal.db import make_engine
from mifal.explorer import check_script, explorer_brief, materialize, verify
from mifal.initialize import seed_repo
from mifal.runtime.baseline import KEEP_FILES, BaselineService
from mifal.runtime.checks_runner import ScriptCheckRunner
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import CheckRequest, Ports
from mifal.schemas import (
    CheckRunResult,
    DetectedCommand,
    EnvVarNote,
    ExplorerOutput,
    LearningDraft,
    RepoProfile,
    RuntimeLimits,
    VerifiedCommand,
)
from mifal.templates import load_template

from contract_helpers import without_contract
from mifal.vcs.git import GitCli
from mifal.workflows import WorkflowStore

SEEDS = Path(__file__).resolve().parents[1] / "src" / "mifal" / "seeds" / "checks"


@pytest.fixture(autouse=True)
def _brief_module():
    try:
        import mifal.runtime.brief  # noqa: F401
        yield
        return
    except ImportError:
        pass

    @dataclass
    class Brief:
        system_prompt: str
        prompt: str

    mod = types.ModuleType("mifal.runtime.brief")
    mod.Brief = Brief  # type: ignore[attr-defined]
    sys.modules["mifal.runtime.brief"] = mod
    yield
    sys.modules.pop("mifal.runtime.brief", None)


@pytest.fixture
def proj(tmp_path: Path) -> Project:
    root = tmp_path / "widgets"
    root.mkdir()
    seed_repo(load_project(root))
    return load_project(root)


@pytest.fixture
def engine(proj):
    e = make_engine(proj.db_path)
    yield e
    e.dispose()


def ports(git: GitCli | None = None, checks=None) -> Ports:
    return Ports(github=None, git=git, agents=None, checks=checks or ScriptCheckRunner())  # type: ignore[arg-type]


# ---- pure helpers ---------------------------------------------------------------------------


def test_fingerprint_is_order_independent_and_sensitive():
    a = profile.fingerprint([("uv.lock", "1"), ("pyproject.toml", "2")])
    assert a == profile.fingerprint([("pyproject.toml", "2"), ("uv.lock", "1")])
    assert a != profile.fingerprint([("pyproject.toml", "2"), ("uv.lock", "3")])
    assert profile.fingerprint([]) == profile.fingerprint([]) and len(a) == 64


def test_setup_globs_union_dedup():
    g = profile.setup_globs(RepoProfile(status="unverified", setup_files=["scripts/*.sh", "uv.lock"]))
    assert g[: len(profile.DEFAULT_SETUP_GLOBS)] == list(profile.DEFAULT_SETUP_GLOBS)
    assert g.count("uv.lock") == 1 and g[-1] == "scripts/*.sh"
    assert profile.setup_globs(None) == list(profile.DEFAULT_SETUP_GLOBS)


def test_bash_timeouts():
    limits = RuntimeLimits()
    assert profile.bash_timeouts(None, limits) == (300_000, 1_200_000)
    p = RepoProfile(status="verified", commands={"test": VerifiedCommand(kind="test", command="x", duration_ms=360_000)})
    assert profile.bash_timeouts(p, limits)[0] == 600_000  # 1.5 * 360 s + 60 s
    p.commands["test"].duration_ms = 1000
    assert profile.bash_timeouts(p, limits)[0] == 120_000  # floor
    p.commands["test"].duration_ms = 10_000_000
    assert profile.bash_timeouts(p, limits)[0] == 1_200_000  # ceiling
    assert profile.bash_timeouts(None, RuntimeLimits(agent_timeout_s=60))[1] == 600_000
    assert profile.bash_timeouts(None, RuntimeLimits(agent_timeout_s=86400))[1] == 3_600_000


def test_script_hash(tmp_path):
    f = tmp_path / "a.sh"
    f.write_text("x")
    assert len(profile.script_hash(f)) == 64 and profile.script_hash(tmp_path / "none") == ""


def test_infer_kind():
    assert profile.infer_kind("run-tests.sh") == "test" and profile.infer_kind("lint.sh") == "lint"
    assert profile.infer_kind("eifo-typecheck.sh") == "typecheck" and profile.infer_kind("w-2-build.sh") == "build"
    assert profile.infer_kind("custom.sh") is None


def test_setup_fingerprint_from_git(tmp_path):
    root = tmp_path / "repo"
    make_repo(root)
    git = GitCli(root)
    (root / "uv.lock").write_text("a")
    (root / "src").mkdir()
    (root / "src" / "x.py").write_text("x")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "lock", cwd=root)
    sha1 = sh("git", "rev-parse", "HEAD", cwd=root)
    globs = profile.setup_globs(None)
    fp1 = profile.setup_fingerprint(git, sha1, globs)
    (root / "src" / "x.py").write_text("changed")  # not a setup file
    sh("git", "commit", "-am", "code", cwd=root)
    assert profile.setup_fingerprint(git, "HEAD", globs) == fp1
    (root / "uv.lock").write_text("b")
    sh("git", "commit", "-am", "relock", cwd=root)
    assert profile.setup_fingerprint(git, "HEAD", globs) != fp1
    with pytest.raises(Exception):  # noqa: B017, PT011 - GitError
        profile.setup_fingerprint(git, "origin/nope", globs)


# ---- profile file ---------------------------------------------------------------------------


def test_profile_roundtrip_and_redaction(proj, monkeypatch):
    assert profile.load_profile(proj) is None
    monkeypatch.setattr("mifal.envvars.allowed_env", lambda p: {"API_URL": "https://secret.internal.example"})
    prof = RepoProfile(
        status="partial", install=VerifiedCommand(kind="install", command="uv sync", status="pass"),
        commands={"test": VerifiedCommand(
            kind="test", command="pytest", status="fail", output_tail="boom https://secret.internal.example ghp_" + "a" * 30)},
    )
    profile.save_profile(proj, prof)
    raw = profile.profile_path(proj).read_text()
    assert "secret.internal.example" not in raw and "ghp_" not in raw and "«redacted»" in raw
    loaded = profile.load_profile(proj)
    assert loaded is not None and loaded.status == "partial" and loaded.install.command == "uv sync"
    profile.profile_path(proj).write_text("{not json")
    assert profile.load_profile(proj) is None


def test_resolve_check_profile_generic_none(proj, engine):
    with Session(engine) as s:
        r = profile.resolve_check(proj, s, "test")
        assert r.source == "generic" and r.check.path == "run-tests.sh"
        assert profile.resolve_check(proj, s, "typecheck").check is None
        assert profile.resolve_check(proj, s, "typecheck").source is None
        (proj.checks_dir / "widgets-test.sh").write_text("#!/bin/sh\n")
        profile.save_profile(proj, RepoProfile(status="unverified", commands={
            "test": VerifiedCommand(kind="test", command="x", check_path="widgets-test.sh")}))
        r = profile.resolve_check(proj, s, "test")
        assert (r.source, r.check.path, r.kind) == ("profile", "widgets-test.sh", "test")
        (proj.checks_dir / "widgets-test.sh").unlink()  # vanished: back to the generic seed
        assert profile.resolve_check(proj, s, "test").source == "generic"
        (proj.checks_dir / "lint.sh").unlink()
        assert profile.resolve_check(proj, s, "lint").check is None


def test_apply_check_fix_generic_creates_script_and_profile(proj, engine):
    generic = (proj.checks_dir / "run-tests.sh").read_text()
    with Session(engine) as s:
        new, diff = profile.apply_check_fix(proj, s, "test", "run-tests.sh", "uv run pytest -q", "generic", "widgets")
        assert new == "widgets-test.sh" and (proj.checks_dir / new).stat().st_mode & stat.S_IXUSR
        assert (proj.checks_dir / "run-tests.sh").read_text() == generic  # the seed is never touched
        assert "uv run pytest -q" in diff and diff.startswith("--- a/run-tests.sh")
        assert new in {c.path for c in scan_checks(proj, s)}
        again, _ = profile.apply_check_fix(proj, s, "test", "run-tests.sh", "uv run pytest", "generic", "widgets")
        assert again == "widgets-test-2.sh"
    prof = profile.load_profile(proj)
    assert prof is not None and prof.status == "unverified"
    assert prof.commands["test"].check_path == "widgets-test-2.sh" and prof.commands["test"].status == "unverified"


def test_apply_check_fix_in_place_keeps_history(proj, engine):
    (proj.checks_dir / "widgets-test.sh").write_text(check_script("test", "pytest", "widgets"))
    profile.save_profile(proj, RepoProfile(status="verified", commands={
        "test": VerifiedCommand(kind="test", command="pytest", status="pass", check_path="widgets-test.sh")}))
    with Session(engine) as s:
        new, diff = profile.apply_check_fix(proj, s, "test", "widgets-test.sh", "uv run pytest", "profile", "widgets")
        assert new == "widgets-test.sh" and "-default_cmd=pytest" in diff and "+default_cmd='uv run pytest'" in diff
        new2, _ = profile.apply_check_fix(proj, s, None, "widgets-test.sh", "uv run pytest -x", "pinned", "widgets")
        assert new2 == "widgets-test.sh"
    hist = sorted(p.name for p in (proj.checks_dir / ".history").iterdir())
    assert hist == ["widgets-test.sh.1", "widgets-test.sh.2"]
    assert "default_cmd=pytest" in (proj.checks_dir / ".history" / "widgets-test.sh.1").read_text()
    assert profile.load_profile(proj).commands["test"].command == "uv run pytest -x"
    assert ".history/widgets-test.sh.1" not in {c.path for c in scan_checks(proj, Session(engine))}


def test_set_install_creates_minimal_profile(proj):
    profile.set_install(proj, "pnpm install")
    prof = profile.load_profile(proj)
    assert prof is not None and prof.status == "unverified" and prof.install.command == "pnpm install"
    assert prof.install.status == "unverified" and prof.setup_fingerprint == ""


# ---- generic seeds --------------------------------------------------------------------------


@pytest.fixture
def shim_path(tmp_path):
    """A PATH with python3, and fake uv/poetry/pnpm/yarn/npm that echo their arguments."""
    d = tmp_path / "shims"
    d.mkdir()
    (d / "python3").symlink_to(shutil.which("python3"))
    for tool in ("uv", "poetry", "pnpm", "yarn", "npm"):
        f = d / tool
        f.write_text('#!/bin/sh\necho "ran $0 $*"\nexit 0\n')
        f.chmod(0o755)
    return f"{d}:/usr/bin:/bin"


def run_seed(script: str, cwd: Path, path: str, **env: str) -> dict:
    r = subprocess.run([str(SEEDS / script)], cwd=cwd, capture_output=True, text=True,
                       env={"PATH": path, "HOME": str(cwd), **env})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize(("files", "expected"), [
    (["pyproject.toml", "uv.lock"], "uv run pytest -q"),
    (["pyproject.toml", "poetry.lock"], "poetry run pytest -q"),
    (["package.json", "pnpm-lock.yaml"], "pnpm test"),
    (["package.json", "yarn.lock"], "yarn test"),
    (["package.json", "package-lock.json"], "npm test --silent"),
    (["package.json"], "npm test --silent"),
    (["pyproject.toml"], "python3 -m pytest -q"),
])
def test_generic_test_seed_detects_runner(tmp_path, shim_path, files, expected):
    for f in files:
        (tmp_path / f).write_text('{"scripts": {"test": "x"}}' if f == "package.json" else "")
    data = run_seed("run-tests.sh", tmp_path, shim_path)
    assert data["details"]["command"] == expected, data
    if expected.startswith("python3"):
        assert data["status"] == "fail"  # no pytest installed in the empty dir's python path is fine either way


@pytest.mark.parametrize(("files", "expected"), [
    (["pyproject.toml", "uv.lock"], "uv run ruff check ."),
    (["pyproject.toml", "poetry.lock"], "poetry run ruff check ."),
    (["package.json", "pnpm-lock.yaml"], "pnpm run lint"),
    (["package.json", "yarn.lock"], "yarn run lint"),
    (["package.json"], "npm run lint --silent"),
])
def test_generic_lint_seed_detects_runner(tmp_path, shim_path, files, expected):
    for f in files:
        if f == "pyproject.toml":
            (tmp_path / f).write_text("[tool.ruff]\nline-length = 100\n")
        else:
            (tmp_path / f).write_text('{"scripts": {"lint": "x"}}' if f == "package.json" else "")
    data = run_seed("lint.sh", tmp_path, shim_path)
    assert data["status"] == "pass" and data["details"]["command"] == expected


@pytest.mark.parametrize("script", ["run-tests.sh", "lint.sh"])
def test_generic_seeds_exit_127_is_environment(tmp_path, shim_path, script):
    env = "MIFAL_TEST_CMD" if script == "run-tests.sh" else "MIFAL_LINT_CMD"
    data = run_seed(script, tmp_path, shim_path, **{env: "definitely-not-a-tool-xyz"})
    assert data["status"] == "fail" and data["category"] == "environment"
    data = run_seed(script, tmp_path, shim_path, **{env: "exit 3"})
    assert data["status"] == "fail" and "category" not in data
    data = run_seed(script, tmp_path, shim_path, **{env: "true"})
    assert data["status"] == "pass"
    data = run_seed(script, tmp_path, shim_path)  # nothing detected
    assert data["status"] == "pass" and "nothing to run" in data["summary"]


def test_generated_check_script_marks_127_environment(tmp_path):
    f = tmp_path / "w-test.sh"
    f.write_text(check_script("test", "definitely-not-a-tool-xyz", "w"))
    f.chmod(0o755)
    r = subprocess.run([str(f)], capture_output=True, text=True, cwd=tmp_path,
                       env={k: v for k, v in os.environ.items() if k != "MIFAL_TEST_CMD"})
    assert json.loads(r.stdout)["category"] == "environment"
    assert explorer._check_script is check_script


# ---- template + graph -----------------------------------------------------------------------


def test_dev_template_uses_check_kinds_and_typecheck():
    g = load_template("dev", {"run-tests.sh": 1, "lint.sh": 2})
    by = {n.id: n for n in g.nodes}
    assert [by[i].check_kind for i in ("n_tests", "n_lint", "n_typecheck")] == ["test", "lint", "typecheck"]
    out = {(e.source, e.outcome): e for e in g.edges}
    assert out[("n_code", "done")].target == "n_lint"
    assert out[("n_lint", "pass")].target == "n_typecheck"
    assert out[("n_typecheck", "pass")].target == "n_tests"
    for src in ("n_lint", "n_typecheck", "n_tests"):
        fail = out[(src, "fail")]
        assert (fail.target, fail.label, fail.max_retries) == ("n_code", "mifal:fixing", 3)
    assert {e.target for e in g.edges if e.source == "n_tests" and e.outcome == "pass"} == {"n_contract"}  # #624
    assert {e.target for e in g.edges if e.source == "n_contract" and e.outcome == "pass"} == {"n_net"}
    assert {e.target for e in g.edges if e.source == "n_net" and e.outcome == "pass"} == {
        "n_rev_code", "n_rev_ui", "n_rev_ux", "n_rev_sec", "n_rev_docs", "n_rev_mig", "n_rev_spec"}
    assert (out[("n_contract", "fail")].target, out[("n_contract", "fail")].label) == ("n_code", "mifal:fixing")
    assert by["n_contract"].check_kind == "contract"
    assert not any(e.source in ("n_lint", "n_typecheck") and e.target.startswith("n_rev") for e in g.edges)
    cols = sorted({n.position.x for n in g.nodes if n.id not in ("n_research", "n_ask", "n_verify")})
    assert all(b - a == 448 for a, b in zip(cols, cols[1:]))
    roles = {"agent-planner.md": "planner", "agent-coder.md": "coder", "agent-reviewer.md": "reviewer",
             "agent-ui.md": "reviewer", "agent-ux.md": "reviewer", "agent-security.md": "reviewer", "agent-docs.md": "reviewer",
             "agent-migration.md": "reviewer", "agent-spec.md": "reviewer", "agent-researcher.md": "researcher"}
    assert graph_mod.validate_graph(g, None, set(roles), roles) == []


def test_graph_accepts_check_kind_without_check_id():
    g = load_template("dev", {})
    for n in g.nodes:
        if n.type == "check":
            n.check_id = None
    roles = {"agent-planner.md": "planner", "agent-coder.md": "coder", "agent-reviewer.md": "reviewer",
             "agent-ui.md": "reviewer", "agent-ux.md": "reviewer", "agent-security.md": "reviewer", "agent-docs.md": "reviewer",
             "agent-migration.md": "reviewer", "agent-spec.md": "reviewer", "agent-researcher.md": "researcher"}
    assert graph_mod.validate_graph(g, [], set(roles), roles) == []
    next(n for n in g.nodes if n.id == "n_tests").check_kind = None  # a node with neither is still an error
    assert [i.code for i in graph_mod.validate_graph(g, None, set(roles), roles) if i.severity == "error"] == [
        "check-missing"]


# ---- migration ------------------------------------------------------------------------------


def test_old_seed_hashes_are_real_and_differ_from_current():
    for name, hashes in profile.OLD_SEED_HASHES.items():
        assert hashes and all(len(h) == 64 for h in hashes)
        assert profile.script_hash(SEEDS / name) not in hashes


def pinned_graph(engine, project):
    g = without_contract(load_template("dev", {}))
    with Session(engine) as s:
        ids = {c.path: c.id for c in scan_checks(project, s)}
    for n in g.nodes:
        if n.type == "check":
            n.check_kind = None
    by = {n.id: n for n in g.nodes}
    by["n_tests"].check_id = ids["run-tests.sh"]
    by["n_lint"].check_id = ids["lint.sh"]
    by["n_typecheck"].check_id = ids["widgets-typecheck.sh"]
    return g


def test_migrate_phase6(proj, engine):
    store = WorkflowStore(proj)
    # an old, unmodified generic seed and a customised one
    old = "#!/usr/bin/env bash\necho old seed\n"
    import hashlib

    profile.OLD_SEED_HASHES["run-tests.sh"].add(hashlib.sha256(old.encode()).hexdigest())
    try:
        (proj.checks_dir / "run-tests.sh").write_text(old)
        (proj.checks_dir / "lint.sh").write_text("#!/usr/bin/env bash\n# my own linter\n")
        # explorer scripts without a profile
        for kind, cmd in (("test", "uv run pytest -q"), ("lint", "ruff check ."), ("typecheck", "uv run mypy src")):
            f = proj.checks_dir / f"widgets-{kind}.sh"
            f.write_text(check_script(kind, cmd, "widgets"))
            f.chmod(0o755)
        (proj.checks_dir / "widgets-build.sh").write_text("#!/bin/sh\n# hand written, no default_cmd\n")
        g = pinned_graph(engine, proj)
        meta = store.meta("default")
        v1 = store.latest("default")
        pub = store.publish("default", g, "pinned")
        store.set_active("default", pub.version)
        # an inactive workflow whose latest version is pinned, and a draft that must stay untouched
        from mifal.schemas import WorkflowMeta

        store.create(WorkflowMeta(id="other", name="Other", description="d", type="dev", created_at="2026-01-01T00:00:00Z"),
                     g, note="x")
        store.put_draft("other", g)
        assert v1 is not None and meta.active_version in (None, v1.version)

        notes = profile.migrate_phase6(proj, store, engine)
    finally:
        profile.OLD_SEED_HASHES["run-tests.sh"].discard(hashlib.sha256(old.encode()).hexdigest())

    # seeds: only the unmodified one is refreshed
    assert (proj.checks_dir / "run-tests.sh").read_text() == (SEEDS / "run-tests.sh").read_text()
    assert (proj.checks_dir / "run-tests.sh").stat().st_mode & stat.S_IXUSR
    assert "my own linter" in (proj.checks_dir / "lint.sh").read_text()
    # bootstrapped profile
    prof = profile.load_profile(proj)
    assert prof is not None and prof.status == "unverified" and prof.verified_at is None
    assert prof.setup_fingerprint == "" and set(prof.commands) == {"test", "lint", "typecheck"}
    assert prof.commands["test"].command == "uv run pytest -q" and prof.commands["test"].check_path == "widgets-test.sh"
    assert prof.commands["test"].status == "unverified"
    # workflows: new version, activated only where the old one was active
    assert store.meta("default").active_version == pub.version + 1
    new = store.version("default", pub.version + 1)
    assert new.note == "Checks follow the repo profile"
    kinds = {n.id: (n.check_kind, n.check_id) for n in new.graph.nodes if n.type == "check"}
    assert kinds == {"n_tests": ("test", None), "n_lint": ("lint", None), "n_typecheck": ("typecheck", None)}
    assert store.version("default", pub.version).graph.model_dump() == g.model_dump()  # old version untouched
    assert store.meta("other").active_version is None
    assert [v.version for v in store.versions("other")] == [1, 2]
    assert store.draft("other") is not None
    assert any("Updated checks/run-tests.sh" in n for n in notes) and any("unverified repo profile" in n for n in notes)
    assert sum("checks follow the repo profile" in n for n in notes) == 2
    assert (proj.mifal_dir / ".migrations" / "phase6").is_file()

    # idempotent
    assert profile.migrate_phase6(proj, store, engine) == []
    assert [v.version for v in store.versions("default")][-1] == pub.version + 1


def test_migrate_phase6_without_pins_is_quiet_and_keeps_existing_profile(proj, engine):
    store = WorkflowStore(proj)
    (proj.checks_dir / "widgets-test.sh").write_text(check_script("test", "pytest", "widgets"))
    profile.save_profile(proj, RepoProfile(status="verified", commands={}))
    versions = [v.version for v in store.versions("default")]
    assert profile.migrate_phase6(proj, store, engine) == []  # new template already uses kinds; profile exists
    assert profile.load_profile(proj).status == "verified"
    assert [v.version for v in store.versions("default")] == versions


# ---- explorer: brief ------------------------------------------------------------------------


def test_brief_modes(proj):
    full = explorer_brief(proj)
    for needle in ("## Run and verify", "actually run things", "never the values", "`install`", "`claude_md`",
                   "`learnings`", "`setup_files`", "non-interactively"):
        assert needle in full.prompt, needle
    assert "re-verify" not in full.prompt
    (proj.root / "CLAUDE.md").write_text("# x")
    assert "leave empty, the repository already has a CLAUDE.md" in explorer_brief(proj).prompt
    prev = RepoProfile(
        status="partial", base_branch="main", base_sha="abcdef1234567",
        install=VerifiedCommand(kind="install", command="uv sync", status="pass"),
        commands={"test": VerifiedCommand(kind="test", command="uv run pytest -q", status="fail", exit_code=2,
                                          output_tail="ModuleNotFoundError: eifo_core")},
        env=[EnvVarNote(name="EIFO_CONFIG_FILE")],
    )
    v = explorer_brief(proj, "verify", prev)
    for needle in ("Your task: re-verify", "Previous profile", "uv run pytest -q", "fail, exit 2", "eifo_core",
                   "install: `uv sync` -> pass", "EIFO_CONFIG_FILE", "main @ abcdef1"):
        assert needle in v.prompt, needle


def test_explorer_agent_seed_runs_things():
    text = (SEEDS.parent / "agents" / "agent-explorer.md").read_text()
    assert "Do not run installs" not in text and "Run them" in text and "`env`" in text and "`claude_md`" in text


# ---- explorer: verify -----------------------------------------------------------------------


def sample_out(**kw) -> ExplorerOutput:
    base = dict(
        summary_md="# widgets", stack=["python"],
        install=DetectedCommand(command="touch installed.txt", confidence="high"),
        commands={
            "test": DetectedCommand(command="test -f installed.txt", confidence="high", note="fast"),
            "lint": DetectedCommand(command="echo 'bad line' >&2; exit 1", confidence="medium"),
            "typecheck": DetectedCommand(command="definitely-not-a-tool-xyz", confidence="low"),
        },
        env=[EnvVarNote(name="WIDGET_URL", required_for=["test"])], setup_files=["scripts/setup.sh"],
        reviewers=["code"],
    )
    base.update(kw)
    return ExplorerOutput(**base)


def run(coro):
    return asyncio.run(coro)


def test_verify_runs_install_and_scripts(proj, tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    step = tmp_path / "step"
    step.mkdir()
    res = run(verify(proj, sample_out(), wt, ports(), {"WIDGET_TOKEN": "supersecret-value"}, step, 60))
    by = {r.kind: r for r in res}
    assert [r.kind for r in res] == ["install", "test", "lint", "typecheck"]
    assert (wt / "installed.txt").is_file()
    assert by["install"].status == "pass" and by["install"].exit_code == 0 and by["install"].check_path is None
    assert by["test"].status == "pass" and by["test"].exit_code == 0 and by["test"].check_path == "widgets-test.sh"
    assert by["test"].note == "fast" and by["test"].confidence == "high" and by["test"].duration_ms is not None
    assert by["lint"].status == "fail" and by["lint"].exit_code == 1 and "bad line" in by["lint"].output_tail
    assert by["typecheck"].status == "fail" and by["typecheck"].exit_code == 127
    assert (step / "scripts" / "widgets-test.sh").stat().st_mode & stat.S_IXUSR
    assert (step / "scripts" / "widgets-test.sh").read_text() == check_script("test", "test -f installed.txt", "widgets")
    saved = json.loads((step / "verify.json").read_text())
    assert [s["kind"] for s in saved] == ["install", "test", "lint", "typecheck"]
    assert explorer.profile_status(res) == "partial"


def test_verify_failed_install_skips_commands_and_redacts(proj, tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    step = tmp_path / "step"
    step.mkdir()
    out = sample_out(install=DetectedCommand(command="echo token=$WIDGET_TOKEN; exit 4", confidence="medium"))
    res = run(verify(proj, out, wt, ports(), {"WIDGET_TOKEN": "supersecret-value"}, step, 60))
    assert res[0].status == "fail" and res[0].exit_code == 4
    assert "supersecret-value" not in res[0].output_tail and "supersecret-value" not in (step / "install.log").read_text()
    assert [r.status for r in res[1:]] == ["skipped"] * 3 and explorer.profile_status(res) == "failed"


def test_verify_install_timeout(proj, tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    step = tmp_path / "step"
    step.mkdir()
    out = sample_out(install=DetectedCommand(command="sleep 30", confidence="low"), commands={})
    res = run(verify(proj, out, wt, ports(), {}, step, 1))
    assert res[0].status == "error" and "timeout" in res[0].note


def test_profile_status_rules():
    def v(kind, status):
        return VerifiedCommand(kind=kind, command="x", status=status)

    assert explorer.profile_status([v("install", "pass"), v("test", "pass"), v("lint", "pass")]) == "verified"
    assert explorer.profile_status([v("test", "pass")]) == "verified"
    assert explorer.profile_status([v("test", "pass"), v("lint", "fail")]) == "partial"
    assert explorer.profile_status([v("test", "fail")]) == "failed"
    assert explorer.profile_status([v("install", "fail"), v("test", "pass")]) == "failed"
    assert explorer.profile_status([]) == "failed"


# ---- explorer: materialize ------------------------------------------------------------------


REPO = "acme/widgets"


@pytest.fixture
def brain_args(tmp_path):
    from mifal.brain import Vault
    from mifal.runtime.redact import Redactor

    return Vault(tmp_path / "brain"), REPO, Redactor()


def step_dir(tmp_path: Path) -> Path:
    d = tmp_path / "runtime" / "explore" / "runs" / "3" / "steps" / "03-materialize"
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_materialize_full_with_verified_profile(proj, engine, tmp_path, brain_args):
    root = tmp_path / "repo"
    make_repo(root)
    git = GitCli(root)
    (root / "uv.lock").write_text("lock")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "lock", cwd=root)
    sh("git", "push", "origin", "main", cwd=root)
    sh("git", "fetch", "origin", cwd=root)
    sha = sh("git", "rev-parse", "origin/main", cwd=root)
    out = sample_out(
        claude_md="# CLAUDE.md\n\nuse uv", learnings=[LearningDraft(title="Slow suite", body_md="takes 6 min")])
    sd = step_dir(tmp_path)
    wt = tmp_path / "wt"
    wt.mkdir()
    verified = run(verify(proj, out, wt, ports(), {}, sd, 60))
    res = materialize(
        proj, out, engine, sd, mode="full", verified=verified, base_branch="main", base_sha=sha, git=git, brain=brain_args,
    )
    assert res.workflow_id == "explored" and res.profile_status == "partial"
    vault = brain_args[0]
    assert len(res.knowledge_items) == 2 and all(i.startswith("inbox/") for i in res.knowledge_items)
    raw = {e.title: e for e in vault.list_raw() if e.kind == "inbox"}
    assert set(raw) == {"CLAUDE.md proposal", "Slow suite"}
    proposal = raw["CLAUDE.md proposal"]
    assert proposal.repo == REPO and "Proposed CLAUDE.md" in proposal.body_md and "team: true" in proposal.body_md
    assert "# CLAUDE.md\n\nuse uv" in proposal.body_md and "explorer run 3" in proposal.body_md
    assert "takes 6 min" in raw["Slow suite"].body_md and "explorer run 3" in raw["Slow suite"].body_md
    assert ".mifal/context/profile.json" in res.files and ".mifal/context/repo.md" in res.files

    prof = profile.load_profile(proj)
    assert prof is not None and prof.status == "partial" and prof.base_sha == sha and prof.base_branch == "main"
    assert prof.verified_at and prof.explore_run.seq == 3
    assert prof.setup_fingerprint == profile.setup_fingerprint(git, sha, prof.setup_files) != ""
    assert "scripts/setup.sh" in prof.setup_files and "uv.lock" in prof.setup_files
    assert prof.install.status == "pass" and prof.env[0].name == "WIDGET_URL"
    assert prof.commands["test"].check_path == "widgets-test.sh" and prof.commands["test"].status == "pass"
    assert prof.commands["lint"].status == "fail"
    # scripts on disk are exactly what verify ran
    assert (proj.checks_dir / "widgets-test.sh").read_text() == (sd / "scripts" / "widgets-test.sh").read_text()
    # the graph uses kinds
    g = WorkflowStore(proj).version("explored", 1).graph
    assert {n.id: (n.check_kind, n.check_id) for n in g.nodes if n.type == "check"} == {
        "n_test": ("test", None), "n_lint": ("lint", None), "n_typecheck": ("typecheck", None)}
    assert "Profile:** partial" in (sd / "output.md").read_text()


def test_materialize_without_a_brain_drops_the_knowledge_and_still_works(proj, engine, tmp_path):
    out = sample_out(claude_md="# hi", learnings=[LearningDraft(title="t", body_md="b")])
    res = materialize(proj, out, engine, step_dir(tmp_path))
    assert res.knowledge_items == []
    assert res.profile_status == "unverified" and res.workflow_id == "explored"
    prof = profile.load_profile(proj)
    assert prof.status == "unverified" and prof.verified_at is None and prof.setup_fingerprint == ""
    assert prof.commands["test"].status == "unverified" and prof.install.command == "touch installed.txt"
    assert not (proj.mifal_dir / "runtime").exists()


def test_materialize_verify_mode_overwrites_in_place(proj, engine, tmp_path):
    first = materialize(proj, sample_out(), engine, step_dir(tmp_path))
    assert first.workflow_id == "explored"
    agents_before = sorted(p.name for p in proj.agents_dir.iterdir())
    repo_md = (proj.mifal_dir / "context" / "repo.md").read_text()
    out = sample_out(
        summary_md="# changed", commands={"test": DetectedCommand(command="uv run pytest -q", confidence="high"),
                                           "build": DetectedCommand(command="make build", confidence="low")},
        claude_md="", learnings=[],
    )
    res = materialize(proj, out, engine, step_dir(tmp_path), mode="verify")
    assert res.workflow_id is None and res.profile_status == "unverified" and res.knowledge_items == []
    assert sorted(p.name for p in proj.agents_dir.iterdir()) == agents_before
    assert WorkflowStore(proj).ids().count("explored") == 1 and not WorkflowStore(proj).exists("explored-2")
    assert (proj.mifal_dir / "context" / "repo.md").read_text() == repo_md  # verify never rewrites repo.md
    assert "uv run pytest -q" in (proj.checks_dir / "widgets-test.sh").read_text()  # overwritten in place
    assert "test -f installed.txt" in (proj.checks_dir / ".history" / "widgets-test.sh.1").read_text()
    assert not (proj.checks_dir / "widgets-2-test.sh").exists()
    prof = profile.load_profile(proj)
    assert set(prof.commands) == {"test", "build"}  # lint and typecheck are gone from the repo
    assert prof.commands["test"].check_path == "widgets-test.sh" and prof.commands["build"].check_path == "widgets-build.sh"


def test_materialize_verify_mode_ignores_verify_paths_from_full_mode_call(proj, engine, tmp_path):
    materialize(proj, sample_out(), engine, step_dir(tmp_path))
    wt = tmp_path / "wt"
    wt.mkdir()
    sd = step_dir(tmp_path)
    verified = run(verify(proj, sample_out(), wt, ports(), {}, sd, 60))  # mode defaults to full: widgets-2-*.sh
    assert verified[1].check_path == "widgets-2-test.sh"
    materialize(proj, sample_out(), engine, sd, mode="verify", verified=verified)
    assert profile.load_profile(proj).commands["test"].check_path == "widgets-test.sh"
    assert not (proj.checks_dir / "widgets-2-test.sh").exists()
    run(verify(proj, sample_out(), wt, ports(), {}, sd, 60, mode="verify"))
    assert json.loads((sd / "verify.json").read_text())[1]["check_path"] == "widgets-test.sh"


# ---- baseline -------------------------------------------------------------------------------


class CountingChecks:
    def __init__(self):
        self.inner = ScriptCheckRunner()
        self.calls: list[CheckRequest] = []

    async def run(self, req: CheckRequest) -> CheckRunResult:
        self.calls.append(req)
        return await self.inner.run(req)


FAIL_IF_BAD = """#!/usr/bin/env bash
if [ -f bad.txt ]; then
  echo '{"status": "fail", "summary": "bad.txt exists", "details": {"output_tail": "'"$SECRET_X"'"}}'
else
  echo '{"status": "pass", "summary": "fine"}'
fi
"""


@pytest.fixture
def brepo(tmp_path):
    root = tmp_path / "repo"
    make_repo(root)
    (root / "bad.txt").write_text("x")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "bad", cwd=root)
    bad = sh("git", "rev-parse", "HEAD", cwd=root)
    sh("git", "rm", "-q", "bad.txt", cwd=root)
    sh("git", "commit", "-m", "good", cwd=root)
    good = sh("git", "rev-parse", "HEAD", cwd=root)
    project = load_project(root)
    seed_repo(project)
    script = project.checks_dir / "bad.sh"
    script.write_text(FAIL_IF_BAD)
    script.chmod(0o755)
    return project, GitCli(root), bad, good


def service(project, git, checks=None):
    from mifal.runtime.redact import Redactor

    checks = checks or CountingChecks()
    return BaselineService(project, ports(git, checks), RuntimePaths(project), Redactor({"SECRET_X": "sekret-value-1"})), checks


def test_baseline_computes_caches_and_checks_hash(brepo):
    project, git, bad, good = brepo
    svc, checks = service(project, git)
    h = profile.script_hash(project.checks_dir / "bad.sh")
    env = {"SECRET_X": "sekret-value-1"}

    async def go():
        r_bad = await svc.get(bad, "bad.sh", h, env=env, timeout_s=30)
        r_good = await svc.get(good, "bad.sh", h, env=env, timeout_s=30)
        again = await svc.get(good, "bad.sh", h, env=env, timeout_s=30)
        return r_bad, r_good, again

    r_bad, r_good, again = run(go())
    assert r_bad.status == "fail" and r_good.status == "pass" and again == r_good
    assert len(checks.calls) == 2  # the third was cached
    assert "sekret-value-1" not in (project.mifal_dir / "context" / "baseline" / f"{bad}.json").read_text()
    assert svc.cached(good, "bad.sh", h) == r_good and svc.cached(good, "bad.sh", "other-hash") is None
    assert svc.worktree.is_dir() and (svc.worktree / "README.md").is_file()
    # a changed script recomputes
    (project.checks_dir / "bad.sh").write_text(FAIL_IF_BAD + "# changed\n")
    h2 = profile.script_hash(project.checks_dir / "bad.sh")
    run(svc.get(good, "bad.sh", h2, env=env, timeout_s=30))
    assert len(checks.calls) == 3


def test_concurrent_gets_share_one_baseline_run(brepo):
    project, git, bad, good = brepo
    svc, checks = service(project, git)
    h = profile.script_hash(project.checks_dir / "bad.sh")

    async def go():
        return await asyncio.gather(*(svc.get(good, "bad.sh", h, env={}, timeout_s=30) for _ in range(3)))

    results = run(go())
    assert all(r is not None and r.status == "pass" for r in results)
    assert len(checks.calls) == 1


def test_baseline_installs_once_per_sha_and_survives_restart(brepo, tmp_path):
    project, git, bad, good = brepo
    log = tmp_path / "install.log"
    profile.set_install(project, f"echo run >> {log}")
    svc, checks = service(project, git)
    for name in ("one.sh", "two.sh"):
        f = project.checks_dir / name
        f.write_text(FAIL_IF_BAD)
        f.chmod(0o755)
    hashes = {n: profile.script_hash(project.checks_dir / n) for n in ("one.sh", "two.sh")}

    async def go():
        await svc.get(good, "one.sh", hashes["one.sh"], env={}, timeout_s=30)
        await svc.get(good, "two.sh", hashes["two.sh"], env={}, timeout_s=30)
        await svc.get(bad, "one.sh", hashes["one.sh"], env={}, timeout_s=30)

    run(go())
    assert log.read_text().count("run") == 2  # once for `good`, once for `bad`
    svc2, _ = service(project, git)
    assert svc2.cached(good, "two.sh", hashes["two.sh"]) is not None  # cache is on disk
    # changing the install command invalidates the cached entries
    profile.set_install(project, "echo other")
    assert svc2.cached(good, "two.sh", hashes["two.sh"]) is None


def test_baseline_unavailable_cases(brepo):
    project, git, bad, good = brepo
    h = profile.script_hash(project.checks_dir / "bad.sh")
    svc, _ = service(project, git)
    nogit = BaselineService(project, ports(None), RuntimePaths(project))

    async def go():
        assert await nogit.get(good, "bad.sh", h, env={}, timeout_s=10) is None
        assert await svc.get("", "bad.sh", h, env={}, timeout_s=10) is None
        assert await svc.get("not a sha", "bad.sh", h, env={}, timeout_s=10) is None
        assert await svc.get("deadbeefdeadbeef", "bad.sh", h, env={}, timeout_s=10) is None  # unknown commit
        assert await svc.get(good, "missing.sh", h, env={}, timeout_s=10) is None

    run(go())
    # a failing install makes the baseline unavailable, and is not retried for that sha
    profile.set_install(project, "exit 9")
    svc2, checks = service(project, git)
    run(svc2.get(good, "bad.sh", h, env={}, timeout_s=10))
    assert run(svc2.get(good, "bad.sh", h, env={}, timeout_s=10)) is None and checks.calls == []
    # a timeout is not cached
    slow = project.checks_dir / "slow.sh"
    slow.write_text("#!/usr/bin/env bash\nsleep 20\n")
    slow.chmod(0o755)
    profile.set_install(project, "true")
    svc3, _ = service(project, git)
    hs = profile.script_hash(slow)
    assert run(svc3.get(good, "slow.sh", hs, env={}, timeout_s=1)) is None
    assert svc3.cached(good, "slow.sh", hs) is None


def test_baseline_prefetch_seed_and_retention(brepo):
    project, git, bad, good = brepo
    svc, checks = service(project, git)
    h = profile.script_hash(project.checks_dir / "bad.sh")

    async def go():
        svc.prefetch(good, ["bad.sh", "nope.sh"], env={}, timeout_s=30)
        assert not checks.calls  # never blocks
        await asyncio.gather(*svc._tasks)
        assert svc.cached(good, "bad.sh", h) is not None
        # a get while nothing is cached for another sha computes; prefetch of cached entries does nothing
        svc.prefetch(good, ["bad.sh"], env={}, timeout_s=30)
        await asyncio.gather(*svc._tasks)

    run(go())
    assert len(checks.calls) == 1
    BaselineService(project, ports(git), RuntimePaths(project)).prefetch(good, ["bad.sh"], env={}, timeout_s=5)  # no loop

    seeded = CheckRunResult(status="fail", summary="seeded", exit_code=1, duration_ms=5)
    svc.seed(bad, "bad.sh", h, seeded)
    assert svc.cached(bad, "bad.sh", h).summary == "seeded"
    # retention: only the newest KEEP_FILES files stay
    for i in range(KEEP_FILES + 5):
        svc.seed(f"{i:040x}", "bad.sh", h, seeded)
    files = list(svc.cache_dir.glob("*.json"))
    assert len(files) == KEEP_FILES


def test_base_branch_of_prefers_settings_then_profile_then_github_then_main(proj: Project) -> None:
    from mifal import repo_base
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    class Gh:
        def repo(self):
            return types.SimpleNamespace(default_branch="trunk")

    assert repo_base.base_branch_of(proj, None) == "main"
    assert repo_base.base_branch_of(proj, Gh()) == "trunk"  # type: ignore[arg-type]
    assert repo_base.base_branch_of(proj, Gh(), "develop") == "develop"  # type: ignore[arg-type]
    save_repo_settings(proj, RepoSettings(base_branch="release"))
    assert repo_base.base_branch_of(proj, Gh(), "develop") == "release"  # type: ignore[arg-type]
