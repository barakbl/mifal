"""#1392: the brief of a step that goes on after a stopped one tells the truth about the worktree (uncommitted and new
files too), says what the stopped step did last, and every agent step is told its time limit."""

from __future__ import annotations

import asyncio
import itertools
import json
import subprocess
from pathlib import Path

from engine_stubs import Harness
from test_runner_brief import make_ctx, step

from mifal.config import Project
from mifal.runtime import stopped_step
from mifal.runtime.brief import (
    Brief,
    _worktree_section,
    build_brief,
    time_limit_text,
    with_time_limit,
)
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import WorktreeState
from mifal.runtime.redact import Redactor
from mifal.runtime.runindex import save_record
from mifal.schemas import RunError, RunRecord
from mifal.schemas.run_refs import RunRef
from mifal.vcs.git import GitCli
from mifal.workflows import WorkflowStore


def run(coro):
    return asyncio.run(coro)


# ---- GitCli.worktree_state --------------------------------------------------------------------------------------


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def make_repo(root: Path) -> tuple[Path, str]:
    """A repo with a base commit: a.txt, r.txt (6 lines), d.txt, .gitignore (`*.log`) and a tracked `.mifal/config.yaml`."""
    root.mkdir(parents=True)
    sh(root, "init", "-q", "-b", "main")
    sh(root, "config", "user.email", "t@example.com")
    sh(root, "config", "user.name", "t")
    (root / "a.txt").write_text("a\nb\nc\n")
    (root / "r.txt").write_text("1\n2\n3\n4\n5\n6\n")
    (root / "d.txt").write_text("gone\n")
    (root / ".gitignore").write_text("*.log\n")
    (root / ".mifal").mkdir()
    (root / ".mifal" / "config.yaml").write_text("x: 1\n")
    sh(root, "add", "-A")
    sh(root, "commit", "-qm", "base")
    return root, sh(root, "rev-parse", "HEAD").strip()


def by_name(state: WorktreeState) -> dict[str, tuple[int, int, str | None]]:
    return {name: (added, deleted, old) for name, added, deleted, old in state.files}


def test_worktree_state_of_an_untouched_worktree_is_empty(tmp_path: Path) -> None:
    root, base = make_repo(tmp_path / "repo")
    state = GitCli(root).worktree_state(root, base)
    assert state == WorktreeState(files=[], changed=0, new=0)


def test_worktree_state_lists_changed_new_deleted_and_renamed_files(tmp_path: Path) -> None:
    root, base = make_repo(tmp_path / "repo")
    (root / "a.txt").write_text("a\nb\nc\nd\n")  # changed
    (root / "r.txt").rename(root / "r2.txt")  # renamed (and one line more)
    (root / "r2.txt").write_text("1\n2\n3\n4\n5\n6\n7\n")
    (root / "d.txt").unlink()  # deleted
    (root / "n.txt").write_text("one\ntwo\n")  # new, never added to the index
    state = GitCli(root).worktree_state(root, base)
    assert by_name(state) == {
        "a.txt": (1, 0, None),
        "r2.txt": (1, 0, "r.txt"),
        "d.txt": (0, 1, None),
        "n.txt": (2, 0, None),
    }
    assert (state.changed, state.new) == (3, 1)


def test_worktree_state_lists_a_file_once_with_committed_and_uncommitted_changes(tmp_path: Path) -> None:
    root, base = make_repo(tmp_path / "repo")
    (root / "a.txt").write_text("a\nb\nc\nd\n")
    sh(root, "commit", "-qam", "committed")
    (root / "a.txt").write_text("a\nb\nc\nd\ne\nf\n")  # two more lines, not committed
    state = GitCli(root).worktree_state(root, base)
    assert [f[0] for f in state.files] == ["a.txt"]
    assert by_name(state)["a.txt"] == (3, 0, None)  # net against the base, not against HEAD
    assert (state.changed, state.new) == (1, 0)


def test_worktree_state_with_only_committed_changes_has_nothing_uncommitted(tmp_path: Path) -> None:
    root, base = make_repo(tmp_path / "repo")
    (root / "a.txt").write_text("a\nb\nc\nd\n")
    sh(root, "commit", "-qam", "committed")
    state = GitCli(root).worktree_state(root, base)
    assert by_name(state) == {"a.txt": (1, 0, None)}
    assert (state.changed, state.new) == (0, 0)


def test_worktree_state_leaves_out_ignored_files_mifal_and_nested_worktrees(tmp_path: Path) -> None:
    root, base = make_repo(tmp_path / "repo")
    (root / "build.log").write_text("ignored\n")
    (root / ".mifal" / "config.yaml").write_text("x: 2\n")
    (root / ".mifal" / "agents").mkdir()
    (root / ".mifal" / "agents" / "new.md").write_text("new\n")
    sh(root, "worktree", "add", "--detach", str(root / ".base-wt"), "HEAD")  # a nested worktree, as #1375 left behind
    (root / "real.txt").write_text("real\n")
    state = GitCli(root).worktree_state(root, base)
    assert by_name(state) == {"real.txt": (1, 0, None)}
    assert (state.changed, state.new) == (0, 1)


def test_worktree_state_does_not_touch_the_index_or_the_files(tmp_path: Path) -> None:
    root, base = make_repo(tmp_path / "repo")
    (root / "a.txt").write_text("a\nchanged\n")
    (root / "n.txt").write_text("new\n")
    sh(root, "add", "a.txt")  # one staged, one new file left untracked
    (root / "d.txt").unlink()
    index = (root / ".git" / "index").read_bytes()
    status = sh(root, "status", "--porcelain")
    GitCli(root).worktree_state(root, base)
    assert (root / ".git" / "index").read_bytes() == index
    assert sh(root, "status", "--porcelain") == status
    assert (root / "n.txt").read_text() == "new\n" and not (root / "d.txt").exists()


# ---- the brief's worktree section -------------------------------------------------------------------------------


def stopped(**kw) -> stopped_step.Stopped:
    base = dict(node_id="coder", name="Coder", role="coder", reason="time limit", timed_out=True, duration_s=7200)
    base.update(kw)
    return stopped_step.Stopped(**base)


_made = itertools.count()


def section(project: Project, tmp_path: Path, **kw) -> str:
    ctx = make_ctx(project, tmp_path / f"ctx{next(_made)}", **kw)
    ctx.run.base_branch = "main"
    return _worktree_section(ctx)


def test_an_untouched_worktree_still_says_the_branch_is_at_the_base(project: Project, tmp_path: Path) -> None:
    for kw in ({"branch_stat": []}, {"worktree_state": WorktreeState()}):
        text = section(project, tmp_path, **kw)
        assert "(empty: the branch is at `main`)" in text
        assert "not committed yet" not in text and "step before" not in text


def test_uncommitted_work_is_listed_and_named_as_the_work_of_the_stopped_step(project: Project, tmp_path: Path) -> None:
    state = WorktreeState(
        files=[("a.py", 5, 1, None), ("b.py", 2, 0, None), ("c.py", 0, 4, None), ("new.py", 1, 0, "old.py")],
        changed=76, new=6,
    )
    text = section(project, tmp_path, worktree_state=state, stopped=stopped(), branch_stat=[])
    assert "the branch is at" not in text
    assert "- `a.py` (+5 -1)" in text and "- `c.py` (+0 -4)" in text and "- `old.py` → `new.py` (+1 -0)" in text
    assert (
        "76 changed and 6 new files are not committed yet. They are the work of the step before "
        "(Coder, stopped after 2 h 0 min: time limit). Continue from them."
    ) in text


def test_uncommitted_work_without_a_stopped_step_is_counted_but_not_attributed(project: Project, tmp_path: Path) -> None:
    text = section(project, tmp_path, worktree_state=WorktreeState(files=[("a.py", 1, 0, None)], new=1))
    assert "1 new file is not committed yet." in text
    assert "step before" not in text and "Continue from" not in text


def test_uncommitted_changes_that_undo_the_commits_are_not_called_empty(project: Project, tmp_path: Path) -> None:
    text = section(project, tmp_path, worktree_state=WorktreeState(files=[], changed=2))
    assert "the branch is at" not in text
    assert "2 changed files are not committed yet." in text and "undo the commits" in text


def test_more_than_60_files_are_cut_with_a_count(project: Project, tmp_path: Path) -> None:
    files = [(f"f{i:03d}.py", 1, 0, None) for i in range(75)]
    text = section(project, tmp_path, worktree_state=WorktreeState(files=files, changed=75))
    assert "- `f059.py` (+1 -0)" in text and "f060.py" not in text
    assert "…and 15 more file(s)" in text
    old = section(project, tmp_path, branch_stat=[(f"g{i}.py", 1, 0) for i in range(61)])  # without a worktree state
    assert "…and 1 more file(s)" in old


def test_the_stopped_steps_last_line_and_commands_come_after_the_files(project: Project, tmp_path: Path) -> None:
    s = stopped(last_line="Now the docs.", commands=("94 min: `npx playwright test` → ok", "3 min: `pytest -q` → failed"))
    text = section(project, tmp_path, worktree_state=WorktreeState(), stopped=s)
    assert "(empty: the branch is at" in text  # a clean worktree: the stopped step's activity is still told
    assert "### What the step before did last (Coder, stopped after 2 h 0 min: time limit)" in text
    assert "Its last progress line: Now the docs." in text
    assert "- 94 min: `npx playwright test` → ok" in text and "- 3 min: `pytest -q` → failed" in text
    assert "What the step before did last" not in section(project, tmp_path, worktree_state=WorktreeState())


def test_the_planner_gets_the_same_facts(project: Project, tmp_path: Path) -> None:
    state = WorktreeState(files=[("a.py", 1, 0, None)], changed=1)
    text = section(project, tmp_path, role="planner", worktree_state=state, stopped=stopped())
    assert "1 changed file is not committed yet. It is the work of the step before" in text
    assert section(project, tmp_path, role="reviewer", worktree_state=state, stopped=stopped()) == ""


def test_the_planner_is_told_the_coders_limit_and_a_third_of_it(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path / "a", role="planner", planner_options=["code"], coder_timeout_s=7200)
    prompt = build_brief(ctx).prompt
    assert "The Coder's step has 120 minutes, commands included." in prompt
    assert "fit into a third of that (40 minutes)" in prompt and "belongs to CI" in prompt
    none = build_brief(make_ctx(project, tmp_path / "b", role="planner", planner_options=["code"], coder_timeout_s=0)).prompt
    assert "The Coder's step has" not in none


# ---- the time limit line ----------------------------------------------------------------------------------------


def test_time_limit_text() -> None:
    coder = time_limit_text("coder", 7200)
    assert "This step has 120 minutes." in coder
    assert "Commands count. A test suite that takes long: run only the part near your change, and once." in coder
    reviewer = time_limit_text("reviewer", 900)
    assert "This step has 15 minutes." in reviewer and "Commands count" not in reviewer
    assert "This step has 1 minutes." in time_limit_text("planner", 30)
    assert time_limit_text("coder", 0) == ""


def test_time_limit_after_a_stop_at_the_limit_says_the_limit_is_the_same() -> None:
    used_up = time_limit_text("coder", 7200, stopped(duration_s=7200))
    assert "This step has the same limit, and the step before used all of it." in used_up
    shorter = time_limit_text("coder", 7200, stopped(duration_s=600))
    assert "same limit" not in shorter and "stopped at its time limit after 10 min" in shorter
    other = time_limit_text("coder", 7200, stopped(duration_s=7200, timed_out=False, reason="interrupted"))
    assert "step before" not in other


def test_with_time_limit_appends_a_section_and_keeps_the_rest(project: Project, tmp_path: Path) -> None:
    brief = build_brief(make_ctx(project, tmp_path))
    out = with_time_limit(brief, time_limit_text("coder", 1200))
    assert out.prompt.startswith(brief.prompt.rstrip("\n")) and out.prompt.rstrip().endswith("once.")
    assert [s.id for s in out.sections][-1] == "time_limit" and out.shared_len == brief.shared_len
    assert "time_limit" not in [s.id for s in brief.sections]  # the original is not changed
    assert with_time_limit(brief, "") is brief


# ---- the stopped step -------------------------------------------------------------------------------------------

T0 = "2026-12-20T10:00:00+00:00"


def at(minutes: float) -> str:
    total = round(minutes * 60)
    return f"2026-12-20T{10 + total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}+00:00"


def write_trace(folder: Path, entries: list[dict | str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    lines = [e if isinstance(e, str) else json.dumps(e) for e in entries]
    (folder / "trace.jsonl").write_text("\n".join(lines) + "\n")


def bash(n: int, minute: float, command: str) -> dict:
    return {"seq": n, "ts": at(minute), "kind": "tool_use", "tool": "Bash", "tool_use_id": f"t{n}", "input": {"command": command}}


def result(n: int, minute: float, *, error: bool = False) -> dict:
    return {"seq": n, "ts": at(minute), "kind": "tool_result", "tool_use_id": f"t{n}", "is_error": error, "text": "out"}


def coder_step(index: int, status: str = "failed", reason: str | None = "limit:agent_timeout", **kw):
    error = RunError(reason=reason, message="stopped", step=f"{index:02d}-coder") if reason else None
    return step(index, "Coder", "agent", role="coder", node_id="coder", status=status, error=error,
                duration_ms=7_200_000, started_at=T0, **kw)


def saved_run(project: Project, steps, ticket: str = "7", seq: int = 1, **kw) -> RunRecord:
    rec = RunRecord(ticket=ticket, seq=seq, kind="issue", created_at="t", steps=steps, **kw)
    save_record(RuntimePaths(project), rec)
    return rec


def next_coder(index: int):
    return coder_step(index, status="running", reason=None)


def test_the_stopped_step_is_found_in_the_same_run(project: Project) -> None:
    paths = RuntimePaths(project)
    rec = saved_run(project, [coder_step(2), next_coder(3)])
    found = stopped_step.find(rec, rec.steps[1], paths)
    assert found is not None and found[0].id == "02-coder"
    assert found[1] == paths.step_dir("7", 1, "02-coder")


def test_a_succeeded_coder_step_before_means_there_is_nothing_to_tell(project: Project) -> None:
    paths = RuntimePaths(project)
    rec = saved_run(project, [coder_step(2), coder_step(3, "succeeded", None), next_coder(4)])
    assert stopped_step.find(rec, rec.steps[2], paths) is None
    verdict = saved_run(project, [coder_step(2, "failed", None), next_coder(3)], seq=2)  # failed, but with no error
    assert stopped_step.find(verdict, verdict.steps[1], paths) is None


def test_an_interrupted_and_a_cancelled_step_count_as_stopped(project: Project) -> None:
    paths = RuntimePaths(project)
    for status in ("interrupted", "cancelled"):
        rec = saved_run(project, [coder_step(2, status, None), next_coder(3)], seq=2 if status == "cancelled" else 1)
        found = stopped_step.find(rec, rec.steps[1], paths)
        assert found is not None and stopped_step.reason_text(found[0]) == status


def test_the_stopped_step_is_found_through_resume_of(project: Project) -> None:
    paths = RuntimePaths(project)
    planner = step(1, "Planner", "agent", role="planner", node_id="planner", started_at=T0)
    old = saved_run(project, [planner, coder_step(2)])
    new = saved_run(project, [planner.model_copy(), next_coder(2)], seq=2,
                    resume_of=RunRef(ticket="7", seq=1, from_step="02-coder"))
    found = stopped_step.find(new, new.steps[1], paths)
    assert found is not None and found[1] == paths.step_dir("7", old.seq, "02-coder")


def test_a_resumed_run_that_made_its_own_coder_step_looks_at_that_one(project: Project) -> None:
    paths = RuntimePaths(project)
    saved_run(project, [coder_step(2)])
    own = coder_step(2, "succeeded", None).model_copy(update={"started_at": "2026-12-21T10:00:00+00:00"})
    new = saved_run(project, [own, next_coder(3)], seq=2, resume_of=RunRef(ticket="7", seq=1, from_step="02-coder"))
    assert stopped_step.find(new, new.steps[1], paths) is None  # its own Coder step finished


def test_a_resume_from_a_step_that_is_not_a_coder_or_the_same_node_tells_nothing(project: Project) -> None:
    paths = RuntimePaths(project)
    review = step(3, "Review", "agent", role="reviewer", node_id="review", status="failed",
                  error=RunError(reason="limit:agent_timeout", message="slow", step="03-review"))
    saved_run(project, [coder_step(2, "succeeded", None), review])
    new = saved_run(project, [coder_step(2, "succeeded", None)], seq=2,
                    resume_of=RunRef(ticket="7", seq=1, from_step="03-review"))
    assert stopped_step.find(new, next_coder(3), paths) is None


def test_a_discarded_run_has_no_step_before(project: Project) -> None:
    rec = saved_run(project, [coder_step(2), next_coder(3)], discarded=True)
    assert stopped_step.find(rec, rec.steps[1], RuntimePaths(project)) is None


def test_a_missing_run_record_gives_nothing_and_does_not_raise(project: Project) -> None:
    rec = RunRecord(ticket="7", seq=2, kind="issue", created_at="t", steps=[next_coder(2)],
                    resume_of=RunRef(ticket="7", seq=9, from_step="02-coder"))
    assert stopped_step.facts(rec, rec.steps[0], RuntimePaths(project), Redactor().text) is None


def test_reason_and_duration_texts() -> None:
    assert stopped_step.reason_text(coder_step(2)) == "time limit"
    assert stopped_step.reason_text(coder_step(2, reason="limit:agent_turns")) == "turns limit"
    assert stopped_step.reason_text(coder_step(2, reason="limit:run_cost")) == "run cost limit"
    assert stopped_step.reason_text(coder_step(2, reason="step_error")) == "failed"
    assert [stopped_step.duration_text(s) for s in (7200, 5400, 3600, 90, 10)] == ["2 h 0 min", "1 h 30 min", "1 h 0 min", "2 min", "<1 min"]


def test_facts_has_the_last_line_and_the_longest_commands(project: Project) -> None:
    paths = RuntimePaths(project)
    rec = saved_run(project, [coder_step(2), next_coder(3)])
    write_trace(paths.step_dir("7", 1, "02-coder"), [
        {"seq": 0, "ts": at(0), "kind": "text", "text": "Starting.\nFirst part done."},
        bash(1, 1, "pytest tests/test_a.py"), result(1, 3),
        bash(2, 4, "npx playwright test"), result(2, 98, error=True),
        {"seq": 5, "ts": at(100), "kind": "text", "text": "Docs next.\n\nNow writing the docs section."},
        bash(3, 101, "npm run build"),  # no result: it was still running at the end
        {"seq": 7, "ts": at(120), "kind": "limit", "text": "Hit the time limit"},
    ])
    got = stopped_step.facts(rec, rec.steps[1], paths, Redactor().text)
    assert got is not None
    assert got.who == "Coder, stopped after 2 h 0 min: time limit" and got.timed_out and got.node_id == "coder"
    assert got.last_line == "Now writing the docs section."
    assert got.commands == (
        "94 min: `npx playwright test` → failed",
        "19 min: `npm run build` → did not finish",
        "2 min: `pytest tests/test_a.py` → ok",
    )


def test_at_most_five_commands_are_kept_and_each_is_one_short_line(project: Project) -> None:
    paths = RuntimePaths(project)
    rec = saved_run(project, [coder_step(2), next_coder(3)])
    entries: list[dict | str] = []
    for n in range(8):
        entries += [bash(n, n * 10, f"cmd{n}"), result(n, n * 10 + n + 1)]  # command n takes n+1 minutes
    entries += [bash(20, 90, "echo `whoami`\n" + "x" * 400), result(20, 110)]
    write_trace(paths.step_dir("7", 1, "02-coder"), entries)
    got = stopped_step.facts(rec, rec.steps[1], paths, Redactor().text)
    assert got is not None and len(got.commands) == 5
    assert got.commands[0].startswith("20 min: `echo 'whoami' xxx") and got.commands[0].endswith("…` → ok")
    assert all("\n" not in c and len(c) < 260 for c in got.commands)
    assert [c.split(":")[0] for c in got.commands[1:]] == ["8 min", "7 min", "6 min", "5 min"]


def test_a_secret_in_a_command_or_the_last_line_is_redacted(project: Project) -> None:
    paths = RuntimePaths(project)
    rec = saved_run(project, [coder_step(2), next_coder(3)])
    secret = "tok-0123456789abcdefSECRET"
    write_trace(paths.step_dir("7", 1, "02-coder"), [
        {"seq": 0, "ts": at(0), "kind": "text", "text": f"Used {secret} to log in"},
        bash(1, 1, f"curl -H 'X-Key: {secret}' https://example.com"), result(1, 5),
    ])
    got = stopped_step.facts(rec, rec.steps[1], paths, Redactor(extra_values=[secret]).text)
    assert got is not None
    assert secret not in got.last_line and secret not in got.commands[0]
    assert "«redacted»" in got.last_line and "«redacted»" in got.commands[0]


def test_a_missing_or_broken_trace_does_not_break_the_facts(project: Project) -> None:
    paths = RuntimePaths(project)
    rec = saved_run(project, [coder_step(2), next_coder(3)])
    got = stopped_step.facts(rec, rec.steps[1], paths, Redactor().text)  # no trace.jsonl at all
    assert got is not None and got.last_line == "" and got.commands == ()
    write_trace(paths.step_dir("7", 1, "02-coder"), [
        "not json", "[1, 2]", '{"kind": "tool_use", "tool": "Bash", "tool_use_id": "x", "input": 5}',
        '{"kind": "tool_result", "tool_use_id": "x", "ts": "garbage"}', '{"kind": "text", "text": 7}',
        {"seq": 5, "ts": at(1), "kind": "text", "text": "Still here."},
    ])
    got = stopped_step.facts(rec, rec.steps[1], paths, Redactor().text)
    assert got is not None and got.last_line == "Still here." and got.commands == ()


def test_a_brief_with_a_stopped_step_and_no_trace_still_builds(project: Project, tmp_path: Path) -> None:
    ctx = make_ctx(project, tmp_path, worktree_state=WorktreeState(files=[("a.py", 1, 0, None)], new=1), stopped=stopped())
    prompt = build_brief(ctx).prompt
    assert "## The worktree" in prompt and "It wrote no progress line." in prompt


# ---- through the engine -----------------------------------------------------------------------------------------


def prompts_of(h: Harness, node: str) -> list[str]:
    return [p for name, p, _ in h.agents.prompts_seen if name == node]


def test_every_agent_step_has_its_limit_from_the_run(tmp_path: Path) -> None:
    async def main() -> None:
        h = Harness(tmp_path, runtime_settings={"limits": {"agent_timeout_s": 900}})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        steps = [(name, p) for name, p, _ in h.agents.prompts_seen if name not in ("Retro", "Librarian")]
        assert {name for name, _ in steps} >= {"Planner", "Coder"} and len(steps) >= 5  # reviewers too
        missing = [name for name, p in steps if "## Time limit\n\nThis step has 15 minutes." not in p]
        assert missing == []
        assert "Commands count." in prompts_of(h, "Coder")[0]
        assert [name for name, p in steps if "Commands count." in p and name != "Coder"] == []
        planner = prompts_of(h, "Planner")[0]
        assert "The Coder's step has 15 minutes, commands included." in planner and "(5 minutes)" in planner
        await h.rt.stop()

    run(main())


def test_an_agent_file_limit_wins_over_the_runs_for_that_step_and_for_the_planners_third(tmp_path: Path) -> None:
    async def main() -> None:
        h = Harness(tmp_path, runtime_settings={"limits": {"agent_timeout_s": 900}})
        graph = WorkflowStore(h.project).latest("default").graph
        coder = next(n for n in graph.nodes if n.type == "agent" and n.name == "Coder")
        path = h.project.mifal_dir / "agents" / coder.agent
        text = path.read_text()
        assert text.startswith("---\n")
        path.write_text("---\ntimeout_s: 1800\n" + text.removeprefix("---\n"))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert "This step has 30 minutes." in prompts_of(h, "Coder")[0]
        assert "This step has 15 minutes." in prompts_of(h, "Planner")[0]
        assert "The Coder's step has 30 minutes" in prompts_of(h, "Planner")[0] and "(10 minutes)" in prompts_of(h, "Planner")[0]
        await h.rt.stop()

    run(main())


def test_a_resumed_coder_is_told_about_the_work_the_stopped_one_left(tmp_path: Path) -> None:
    async def main() -> None:
        h = Harness(tmp_path, responses=[{"match": {"node": "Coder", "attempt": 1}, "limit": "agent_timeout"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        old = h.record(n)
        assert old.status == "failed" and old.error is not None and old.error.reason == "limit:agent_timeout"
        first_coder = prompts_of(h, "Coder")[0]
        assert "step before" not in first_coder and "(empty: the branch is at `main`)" in first_coder

        h.agents.prompts_seen.clear()
        await h.rt.retry_issue(n, "resume")
        await h.rt.run_until_idle(30)
        resumed = prompts_of(h, "Coder")[0]
        assert "(empty: the branch is at" not in resumed
        assert "`MIFAL_FAKE.md`" in resumed and "new file is not committed yet." in resumed
        assert "It is the work of the step before (Coder, stopped after" in resumed and "time limit)." in resumed
        assert "Continue from it." in resumed
        assert "### What the step before did last" in resumed
        assert "This step has 20 minutes." in resumed and "The step before was stopped at its time limit" in resumed
        await h.rt.stop()

    run(main())
