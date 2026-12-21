"""#1263: a look reads the folder of its run and no secret file; the other agents keep the old rule."""

from __future__ import annotations

import asyncio
import os
import shutil
import stat
from pathlib import Path

import pytest
from test_challenger_look import LATER, counted, go, make, seed_run, spend

from mifal.challenges import ChallengeError
from mifal.runtime import challenger_look as cl
from mifal.runtime.agent_sdk import build_options, is_secret_name
from mifal.runtime.ports import AgentRequest

MARKER = "SECRET_MARKER_1263"


def hook_of(req: AgentRequest):
    return build_options(req).hooks["PreToolUse"][0].hooks[0]


def verdict(req: AgentRequest, tool: str, **tool_input) -> str | None:
    """The reason the real PreToolUse hook gives to refuse the call, or None when it lets it through."""
    out = asyncio.run(hook_of(req)({"tool_name": tool, "tool_input": tool_input}, None, None))
    return out.get("hookSpecificOutput", {}).get("permissionDecisionReason") if out else None


@pytest.fixture
def world(tmp_path):
    h = make(tmp_path)
    spy = counted(h)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    seed_run(h.paths, h.engine, "7", 1.0, seq=3)
    seed_run(h.paths, h.engine, "8", 1.0, seq=1)
    root = h.project.root
    run = h.paths.run_dir("7", 2)
    (h.paths.step_dir("7", 2, "01-planner") / "plan.md").write_text("the plan", encoding="utf-8")
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")
    db = h.project.mifal_dir / "mifal.db"
    if not db.exists():  # the harness may keep its database elsewhere; never overwrite a live one
        db.write_text("x", encoding="utf-8")
    (h.project.mifal_dir / "brain").mkdir(exist_ok=True)
    (h.project.mifal_dir / "brain" / "n.md").write_text("n", encoding="utf-8")
    (h.project.mifal_dir / "prod").mkdir(exist_ok=True)
    (h.project.mifal_dir / "prod" / "p.yaml").write_text("p", encoding="utf-8")
    go(cl.look(h.rt, ref, LATER))
    (req,) = spy.calls
    return h, req, root, run


def test_the_request_opens_one_run_and_closes_secrets(world):
    h, req, _root, run = world
    assert req.open_dirs == [run] and req.deny_secrets and "Bash" not in req.tools


def test_the_look_may_read_its_run_and_the_source(world):
    _h, req, root, run = world
    assert verdict(req, "Read", file_path=str(run / "run.json")) is None
    assert verdict(req, "Read", file_path=str(run / "steps" / "01-planner" / "plan.md")) is None
    assert verdict(req, "Glob", pattern="**/*.md", path=str(run)) is None
    assert verdict(req, "Grep", pattern="plan", path=str(run)) is None
    assert verdict(req, "Read", file_path=str(root / "src" / "app.py")) is None


def test_the_look_may_not_read_anything_else_in_mifal(world, tmp_path):
    h, req, root, run = world
    mifal = h.project.mifal_dir
    outside = tmp_path / "outside.txt"
    outside.write_text("o", encoding="utf-8")
    (run / "link-out").symlink_to(outside)
    (run / "link-run").symlink_to(h.paths.run_dir("7", 3))
    for path in (
        h.paths.run_json("7", 3), h.paths.run_json("8", 1), mifal / "mifal.db", mifal / "brain" / "n.md",
        mifal / "prod" / "p.yaml", run / ".." / "3" / "run.json", run / "link-out", run / "link-run" / "run.json", outside,
    ):
        assert verdict(req, "Read", file_path=str(path)), path
    assert verdict(req, "Grep", pattern="x", path=str(mifal))
    assert verdict(req, "Glob", pattern="*", path=str(h.paths.run_dir("7", 3)))


def test_secret_files_are_refused_and_examples_allowed(world):
    _h, req, root, run = world
    (root / "server").mkdir(exist_ok=True)
    for rel in (".env", "server/.env.local", "key.pem", "deploy.key", "id_rsa", "id_ed25519"):
        (root / rel).write_text(f"{MARKER}\n", encoding="utf-8")
        assert verdict(req, "Read", file_path=str(root / rel)), rel
    (run / ".env").write_text(MARKER, encoding="utf-8")
    assert verdict(req, "Read", file_path=str(run / ".env"))
    (root / ".env.example").write_text("A=1\n", encoding="utf-8")
    assert verdict(req, "Read", file_path=str(root / ".env.example")) is None


def test_grep_and_glob_over_a_folder_with_a_secret_are_refused(world):
    _h, req, root, run = world
    (root / ".env").write_text(f"TOKEN={MARKER}\n", encoding="utf-8")
    for tool_input in ({"pattern": MARKER, "path": str(root)}, {"pattern": MARKER}, {"pattern": MARKER, "glob": ".env*"}):
        reason = verdict(req, "Grep", **tool_input)
        assert reason and MARKER not in reason
    assert verdict(req, "Glob", pattern="**/.env", path=str(root / "src"))
    assert verdict(req, "Grep", pattern=MARKER, path=str(root / "src")) is None
    assert verdict(req, "Grep", pattern="plan", path=str(run)) is None


def test_another_agent_with_the_run_folder_in_read_dirs_is_refused(world):
    h, req, root, run = world
    other = AgentRequest(
        step_dir=req.step_dir, cwd=root, role="reviewer", agent_file=None, node_name="x", system_prompt="", prompt="",
        model="m", tools=["Read", "Grep", "Glob"], max_turns=1, timeout_s=1, max_budget_usd=None, read_dirs=[run],
    )
    assert "inside .mifal/" in (verdict(other, "Read", file_path=str(run / "run.json")) or "")
    (root / ".env").write_text("A=1", encoding="utf-8")
    assert verdict(other, "Read", file_path=str(root / ".env")) is None  # the secret rule is the Challenger's only


def test_is_secret_name():
    for name in (".env", ".ENV.prod", "a.pem", "a.key", "id_rsa", "id_ed25519"):
        assert is_secret_name(name), name
    for name in (".env.example", ".env.sample", ".env.template", "env.py", "id_rsa.pub", "keys.md"):
        assert not is_secret_name(name), name


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_run_whose_files_cannot_be_read_fails_before_any_call(tmp_path):
    h = make(tmp_path)
    spy = counted(h)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    run_json = h.paths.run_json("7", 2)
    run_json.chmod(0)
    try:
        res = go(cl.look(h.rt, ref, LATER))
    finally:
        run_json.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert res.outcome == "failed" and "cannot be read" in res.reason and ref in res.reason
    assert spy.calls == [] and spend(h.engine) == []
    assert cl.look_record(h.rt, ref)["outcome"] == "failed"


def _fails_unread(h, spy, ref):
    res = go(cl.look(h.rt, ref, LATER))
    assert res.outcome == "failed" and "cannot be read" in res.reason and ref in res.reason
    assert spy.calls == [] and spend(h.engine) == []


def test_a_known_run_without_run_json_fails_before_any_call(tmp_path):
    h = make(tmp_path)
    spy = counted(h)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    h.paths.run_json("7", 2).unlink()
    _fails_unread(h, spy, ref)


def test_a_known_run_without_its_folder_fails_before_any_call(tmp_path):
    h = make(tmp_path)
    spy = counted(h)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    shutil.rmtree(h.paths.run_dir("7", 2))
    _fails_unread(h, spy, ref)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_a_run_folder_with_no_access_fails_before_any_call(tmp_path):
    h = make(tmp_path)
    spy = counted(h)
    ref = seed_run(h.paths, h.engine, "7", 2.0)
    run = h.paths.run_dir("7", 2)
    run.chmod(0)
    try:
        _fails_unread(h, spy, ref)
    finally:
        run.chmod(stat.S_IRWXU)


def test_a_run_nobody_knows_is_still_a_404(tmp_path):
    h = make(tmp_path)
    with pytest.raises(ChallengeError):
        go(cl.look(h.rt, "7/9", LATER))
