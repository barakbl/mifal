"""Recorded runs of 25 Dec 2026 for the cause detectors (#1486): `fixtures/manager_circles/*.json` become run folders
(run.json, result.json, verdict.json, diff.patch) the detectors read. No sleep, no clock but the manager's fake one."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from api_helpers import write_run
from test_manager_detect import issue

from mifal.runtime.paths import RuntimePaths
from mifal.schemas import StepRecord

FIXTURES = Path(__file__).parent / "fixtures" / "manager_circles"
DAY = "2026-12-25"


def at(hms: str, day: str = DAY) -> datetime:
    """`16:04:38` on the recorded day, UTC."""
    return datetime.fromisoformat(f"{day}T{hms}+00:00").astimezone(timezone.utc)


def recorded(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _ms(a: str | None, b: str | None) -> int | None:
    if not a or not b:
        return None
    return int((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() * 1000)


def step_of(raw: dict[str, Any]) -> StepRecord:
    return StepRecord(
        id=raw["id"], index=raw["index"], node_id=raw["node_id"], node_type=raw["node_type"], node_name=raw["name"],
        role=raw.get("role"), check_kind=raw.get("check_kind"), status=raw["status"], started_at=raw.get("started_at"),
        finished_at=raw.get("finished_at"), duration_ms=_ms(raw.get("started_at"), raw.get("finished_at")),
        summary=raw.get("summary", ""), ci_heads=raw.get("ci_heads", []), new_failed_tests=raw.get("new_failed_tests", []),
        commit=raw.get("commit"),
    )


def write_steps(ctx, ticket: int, seq: int, raws: list[dict[str, Any]], status: str = "running", pr: Any = None) -> None:
    """Write one run with these steps (as the recorded dicts) and the files of each step."""
    steps = [step_of(r) for r in raws]
    write_run(ctx.project, ctx.engine, str(ticket), seq, status=status, steps=steps, workflow_id="default", workflow_version=1,
              started_at=raws[0]["started_at"] if raws else None, pr=pr)
    paths = RuntimePaths(ctx.project)
    for raw in raws:
        folder = paths.step_dir(str(ticket), seq, raw["id"])
        folder.mkdir(parents=True, exist_ok=True)
        if raw.get("result") is not None:
            (folder / "result.json").write_text(json.dumps(raw["result"]), encoding="utf-8")
        if raw.get("verdict") is not None:
            (folder / "verdict.json").write_text(json.dumps(raw["verdict"]), encoding="utf-8")
        files = raw.get("diff_files")
        if files:
            (folder / "diff.patch").write_text("".join(f"diff --git a/{f} b/{f}\n+x\n" for f in files), encoding="utf-8")


def write_recorded(ctx, name: str, *, upto: int | None = None, status: str = "running") -> int:
    """The recorded ticket as it was after step `upto` (every step when None). Returns the ticket number."""
    data = recorded(name)
    number = data["ticket"]
    issue(ctx, number)
    raws = [s for s in data["steps"] if upto is None or s["index"] <= upto]
    write_steps(ctx, number, data["run"], raws, status)
    return number


def write_gathering_workflow(ctx) -> None:
    """The repo's workflow: `test` and `phone-audit` only gather the jobs they need (`needs` and `if: always()`)."""
    folder = ctx.project.root / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ci.yml").write_text(
        "name: CI\non: [pull_request]\njobs:\n"
        "  server:\n    runs-on: ubuntu-latest\n    steps: []\n"
        "  phone-audit-run:\n    runs-on: ubuntu-latest\n    steps: []\n"
        "  test:\n    needs: [server]\n    if: always()\n    runs-on: ubuntu-latest\n    steps: []\n"
        "  phone-audit:\n    needs: [phone-audit-run]\n    if: always()\n    runs-on: ubuntu-latest\n    steps: []\n",
        encoding="utf-8",
    )
