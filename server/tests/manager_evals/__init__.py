"""The board manager's eval set (#473): the cases of 7 Dec as brief fixtures, with the expected cause and recommendation.

Each `*.json` file describes the facts as they were (redacted): the run, its steps, result.json, logs, the baseline, the
machine, the PR, the branch. `build` writes them as fake run files, a fake GitHub, a fake process list and a fake
Git, so `agent.build_brief` can read them. `tests/test_manager_evals.py` runs them with a fake agent in CI;
`scripts/manager_evals.py` runs them with the real models (it costs money)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from api_helpers import add_issue, step, write_run
from sqlmodel import Session

from mifal.db import IssueRow, ManagerProblemRow
from mifal.github.fake import FakeGitHub
from mifal.runtime import progress
from mifal.runtime.baseline import BASELINE_TICKET
from mifal.runtime.paths import RESULT_JSON, RuntimePaths
from mifal.runtime.runindex import RunIndex, append_event, save_record
from mifal.schemas import CheckRunResult, PrRef

HERE = Path(__file__).parent


def cases() -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(HERE.glob("*.json"))]


SNAPSHOTS = HERE / "snapshots"


def snapshot_files(folder: Path | None = None) -> list[Path]:
    """The eval snapshots (`tests/manager_evals/snapshots/*.json`): real cases the manager missed, exported by the harness
    review (runtime/manager/track.py). Each is `{kind, brief, expected: {recommended_action, must_not}}`."""
    return sorted((folder or SNAPSHOTS).glob("*.json"))


def snapshot_problems(case: Any) -> list[str]:
    """What is wrong with a snapshot case (empty = fine): its shape, and a brief that is not redacted."""
    from mifal.runtime.redact import default_redactor

    if not isinstance(case, dict):
        return ["not an object"]
    out: list[str] = []
    if not isinstance(case.get("kind"), str) or not case.get("kind"):
        out.append("no kind")
    brief = case.get("brief")
    if not isinstance(brief, str) or not brief.strip():
        out.append("no brief")
    elif default_redactor().text(brief) != brief:
        out.append("the brief is not redacted")
    expected = case.get("expected")
    if not isinstance(expected, dict) or set(expected) != {"recommended_action", "must_not"}:
        out.append("expected must hold recommended_action and must_not")
    else:
        rec, must = expected["recommended_action"], expected["must_not"]
        if rec is not None and not isinstance(rec, str):
            out.append("recommended_action is not a string")
        if not isinstance(must, list) or not all(isinstance(x, str) for x in must):
            out.append("must_not is not a list of actions")
        if rec is None and not must:
            out.append("a case needs a recommended_action or a must_not")
    return out


class FakeGit:
    """The read-only part of the Git port the brief reads."""

    def __init__(self, commits: list[list[str]], conflicts: list[str]) -> None:
        self.commits, self.conflicts = [tuple(c) for c in commits], conflicts

    def commits_ahead(self, base: str, head: str, cwd: Any = None) -> list[tuple[str, str]]:
        return list(self.commits)

    def merge_base(self, a: str, b: str, cwd: Any = None) -> str:
        return "5e5e5e5e5e5e"

    def merge_conflicts(self, a: str, b: str, cwd: Any = None) -> list[str]:
        return list(self.conflicts)


@dataclass
class Built:
    row: ManagerProblemRow
    github: FakeGitHub | None
    git: FakeGit | None
    finish: list[Any] = field(default_factory=list)

    def close(self) -> None:
        for fn in self.finish:
            fn()


def _ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def _issue(engine: Any, number: int) -> None:
    add_issue(engine, number)
    with Session(engine) as s:
        row = s.get(IssueRow, number)
        row.author, row.workflow_id = "owner", "default"
        s.add(row)
        s.commit()


def build(case: dict[str, Any], ctx: Any, rt: Any, facts_module: Any, monkeypatch: Any) -> Built:
    """Write the case as run files under the test's project; patch the process list and the load average."""
    number, spec = int(case["ticket"]), case["run"]
    paths = RuntimePaths(ctx.project)
    _issue(ctx.engine, number)
    github = None
    pr_ref = None
    if spec.get("pr"):
        github = FakeGitHub()
        github.create_pr(spec.get("branch", f"mifal/issue-{number}"), "main", "t", "b")
        pr = github.find_pr(spec.get("branch", f"mifal/issue-{number}"))
        assert pr is not None
        pr_ref = PrRef(number=pr.number, url="u", state="open")
        if case.get("pr", {}).get("conflict"):
            with github._mutate() as s:  # noqa: SLF001
                s.conflicts.append(pr.number)
        github.set_checks(pr.head_sha, [])
    # the history the "usual duration" is computed from
    steps = []
    for i, sp in enumerate(case["steps"], 1):
        kw: dict[str, Any] = {"status": sp["status"], "summary": sp.get("summary", "")}
        if sp.get("check_kind"):
            kw["check_kind"] = sp["check_kind"]
        if sp.get("review"):  # a User review step: the run waits for a person
            from mifal.schemas import StepReview

            kw["review"] = StepReview(**sp["review"])
        if sp["status"] == "running":
            kw["started_at"] = _ago(sp.get("started_minutes_ago", 5))
        steps.append(step(i, sp["node_id"], sp["name"], sp["node_type"], **kw))
        if sp.get("usual_minutes"):
            write_run(ctx.project, ctx.engine, "9000", i, status="succeeded", workflow_id="default", workflow_version=1,
                      steps=[step(1, sp["node_id"], sp["name"], sp["node_type"],
                                  duration_ms=int(sp["usual_minutes"] * 60_000))])
    record = write_run(
        ctx.project, ctx.engine, str(number), spec.get("seq", 1), status=spec["status"], workflow_id="default",
        workflow_version=1, steps=steps, pr=pr_ref, started_at=_ago(100),
    )
    record.branch = spec.get("branch")
    if spec.get("error"):
        from mifal.schemas import RunError

        record.error = RunError(reason=spec["error"], message="x")
        record.finished_at = _ago(5)
    save_record(paths, record)
    RunIndex(ctx.project, ctx.engine).upsert(record)
    for ev in case.get("events", []):
        append_event(paths, str(number), record.seq, ev["type"], ev["message"], step=ev.get("step"))
    target = record.steps[-1]
    step_dir = paths.step_dir(str(number), record.seq, target.id)
    step_dir.mkdir(parents=True, exist_ok=True)
    if "result" in case:
        r = case["result"]
        path = step_dir / RESULT_JSON
        path.write_text(CheckRunResult(
            status=r["status"], summary="s", exit_code=1, duration_ms=r["duration_ms"], failed_tests=r["failed"],
        ).model_dump_json())
        t = path.stat().st_mtime - r.get("age_minutes", 0) * 60
        os.utime(path, (t, t))
    if "stdout" in case:
        (step_dir / "stdout.log").write_text(case["stdout"])
    finish: list[Any] = []

    def track(ticket: str, seq: int, sid: str, done: int, failed: int, last_move_min: float = 0.0) -> None:
        t = progress.begin(ctx.project.root, ticket, seq, sid, None)
        t.on_progress({"done": done, "failed": failed, "total": 3300, "phase": "p", "current": None, "failures": [],
                       "updated_at": None})
        t.data["last_move_at"] = _ago(last_move_min)
        finish.append(lambda: progress.finish(ctx.project.root, ticket, seq, sid))

    if case.get("baseline"):
        b = case["baseline"]
        track(BASELINE_TICKET, 0, b["sha"], b["done"], b["failed"], b.get("last_move_minutes_ago", 0))
    if case.get("own_progress"):
        track(str(number), record.seq, target.id, case["own_progress"]["done"], case["own_progress"]["failed"])
    for other in case.get("other_runs", []):
        n = int(other["ticket"])
        _issue(ctx.engine, n)
        rec = write_run(
            ctx.project, ctx.engine, str(n), 1, status="running", workflow_id="default", workflow_version=1,
            steps=[step(1, "n3", other["step"], "check", status="running", check_kind="test", started_at=_ago(30))],
        )
        track(str(n), 1, rec.steps[0].id, other["done"], other["failed"])
    load = case.get("load", [1.0, 8])
    monkeypatch.setattr(facts_module, "loadavg", lambda: (load[0], load[1]))
    monkeypatch.setattr(facts_module, "ps", lambda: [tuple(p) for p in case.get("processes", [])])
    git = FakeGit(case["branch"]["commits"], case["branch"]["conflicts"]) if case.get("branch") else None
    row = ManagerProblemRow(key=f"eval-{number}", kind=case["kind"], ticket=number, summary=case["name"],
                            first_seen=datetime.now(timezone.utc).isoformat())
    return Built(row, github, git, finish)
