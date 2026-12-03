"""The dashboard's Reviewers table: sessions, cost, findings by severity, accepted, rates; filters; no zero division (#251)."""

from __future__ import annotations

import pytest
from sqlmodel import Session
from test_dashboard import dash, mk, t, two  # noqa: F401  (`two` is a fixture)

from mifal.db import FindingRow, utcnow
from mifal.schemas import StepRecord


def rstep(i: int, node: str, verdict: str, cost: float, status: str = "succeeded") -> StepRecord:
    return StepRecord(
        id=f"{i:02d}-{node.lower().replace(' ', '-')}", index=i, node_id=f"n{i}", node_type="agent", node_name=node,
        role="reviewer", status=status, verdict=verdict, cost_usd=cost,  # type: ignore[arg-type]
        started_at=t(9), finished_at=t(9, 13),
    )


def finding(ctx, ticket: str, node: str, ordinal: int, severity: str, outcome: str | None, seq: int = 1, rnd: int = 1) -> None:
    with Session(ctx.engine) as s:
        s.add(FindingRow(run_ticket=ticket, run_seq=seq, round=rnd, step_id=f"01-{node.lower().replace(' ', '-')}",
                         reviewer=node, ordinal=ordinal, severity=severity, summary=f"{node} {ordinal}", outcome=outcome,
                         outcome_at=utcnow() if outcome else None))
        s.commit()


def reviewers(d) -> dict[str, dict]:
    return {r["node_name"]: r for r in d["breakdowns"]["reviewers"]}


def test_reviewers_table_numbers(client, two):
    a, _ = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), steps=[
        rstep(1, "Code review", "request_changes", 0.5), rstep(2, "Code review", "approve", 0.25),
        rstep(3, "Docs review", "approve", 0.1), rstep(4, "Code review", "request_changes", 0.05, status="failed"),
    ])
    finding(a, "1", "Code review", 0, "blocking", "fixed")
    finding(a, "1", "Code review", 1, "should_fix", "raised_again")
    finding(a, "1", "Code review", 2, "nice_to_have", "ticket")
    finding(a, "1", "Code review", 3, "nice_to_have", "follow_up")
    finding(a, "1", "Docs review", 0, "nice_to_have", "follow_up")
    rv = reviewers(dash(client))
    code = rv["Code review"]
    assert (code["sessions"], code["rounds"], code["rounds_changes"]) == (2, 2, 1)
    assert code["cost_usd"] == pytest.approx(0.8) and code["changes_share"] == 0.5
    assert (code["blocking"], code["should_fix"], code["nice_to_have"]) == (1, 1, 2)
    assert (code["raised"], code["accepted"]) == (4, 2) and code["resolution_rate"] == 0.5
    assert code["cost_per_accepted"] == pytest.approx(0.4)
    docs = rv["Docs review"]  # nothing accepted: no division by zero
    assert docs["accepted"] == 0 and docs["resolution_rate"] == 0.0 and docs["cost_per_accepted"] is None
    assert list(reviewers(dash(client))) == ["Code review", "Docs review"]  # most expensive first


def test_reviewer_with_no_findings_and_no_rounds_has_no_rates(client, two):
    a, _ = two
    mk(a, "1", 1, "failed", t(9), t(9, 13), steps=[rstep(1, "UI review", "approve", 0.2, status="failed")])
    ui = reviewers(dash(client))["UI review"]
    assert ui["sessions"] == 0 and ui["raised"] == 0
    assert ui["resolution_rate"] is None and ui["changes_share"] is None and ui["cost_per_accepted"] is None


def test_reviewers_follow_the_repo_workflow_and_time_filters(client, two):
    a, b = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), steps=[rstep(1, "Code review", "approve", 1.0)])
    mk(a, "2", 1, "succeeded", t(10), t(10, 13), workflow="other-wf", steps=[rstep(1, "Code review", "approve", 2.0)])
    mk(b, "3", 1, "succeeded", t(11), t(11, 13), steps=[rstep(1, "Security review", "approve", 4.0)])
    mk(a, "4", 1, "succeeded", t(1), t(1, 13), steps=[rstep(1, "Code review", "approve", 8.0)])  # before the window
    finding(a, "2", "Code review", 0, "blocking", "fixed")
    finding(a, "4", "Code review", 0, "blocking", "fixed")
    assert reviewers(dash(client))["Code review"]["cost_usd"] == pytest.approx(3.0)
    assert reviewers(dash(client))["Code review"]["accepted"] == 1
    only_other = reviewers(dash(client, repo="other"))
    assert set(only_other) == {"Security review"}
    wf = reviewers(dash(client, workflow="other-wf"))
    assert set(wf) == {"Code review"} and wf["Code review"]["cost_usd"] == pytest.approx(2.0)


def test_explore_runs_and_old_runs_without_findings_are_fine(client, two):
    a, _ = two
    mk(a, "explore", 1, "succeeded", t(11), t(11, 13), kind="explore", workflow=None)
    mk(a, "5", 1, "succeeded", t(9), t(9, 13), steps=[rstep(1, "Code review", "approve", 1.0)])  # no findings rows
    d = dash(client)
    assert reviewers(d)["Code review"]["raised"] == 0 and reviewers(d)["Code review"]["resolution_rate"] is None


def test_step_detail_carries_each_findings_outcome(client, two):
    import json

    from api_helpers import R

    from mifal.runtime.paths import VERDICT_JSON, RuntimePaths

    a, _ = two
    mk(a, "6", 1, "succeeded", t(9), t(9, 13), steps=[rstep(1, "Code review", "request_changes", 0.5)])
    d = RuntimePaths(a.project).step_dir("6", 1, "01-code-review")
    d.mkdir(parents=True, exist_ok=True)
    (d / VERDICT_JSON).write_text(json.dumps({"verdict": "request_changes", "summary": "s", "findings": [
        {"severity": "blocking", "summary": "one"}, {"severity": "nice_to_have", "summary": "two"}]}))
    finding(a, "6", "Code review", 0, "blocking", "fixed")
    out = client.get(f"{R}/runs/6/1/steps/01-code-review").json()["verdict"]["findings"]
    assert out[0]["outcome"] == "fixed" and out[0]["outcome_at"]
    assert out[1]["outcome"] is None  # no row: no label
