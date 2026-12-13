"""#714: the context endpoints: one step, one run, the repo's medians."""

from __future__ import annotations

from api_helpers import R
from test_api_runtime import api, engine, rt, run, stub, write_step_files  # noqa: F401  (fixtures)

from mifal.runtime import context_report
from mifal.runtime.paths import CONTEXT_JSON
from mifal.schemas import ContextReport, PromptSection


def _report(role: str, start: int, peak: int, warn: bool = False) -> str:
    from mifal.schemas import ContextWarning

    now = context_report.now_utc().isoformat()
    return ContextReport(
        role=role, created_at=now, start_tokens=start, peak_tokens=peak, prompt_tokens=start,
        sections=[PromptSection(id="brain", title="Brain briefing", source="b", chars=40, tokens=10)],
        warnings=[ContextWarning(code="prompt_large", message="big")] if warn else [],
    ).model_dump_json()


def test_step_context_is_served_and_null_for_older_runs(api, run, project) -> None:  # noqa: F811
    assert api.get(f"{R}/runs/42/1/steps/02-planner/context").json() is None
    write_step_files(project, "42", 1, "02-planner", **{CONTEXT_JSON: _report("planner", 100, 400)})
    body = api.get(f"{R}/runs/42/1/steps/02-planner/context").json()
    assert body["role"] == "planner" and body["peak_tokens"] == 400 and body["sections"][0]["id"] == "brain"
    assert api.get(f"{R}/runs/42/1/steps/02-planner/files/{CONTEXT_JSON}").status_code == 200


def test_run_context_summary_names_the_largest_step_and_counts_warnings(api, run, project) -> None:  # noqa: F811
    write_step_files(project, "42", 1, "02-planner", **{CONTEXT_JSON: _report("planner", 100, 400)})
    write_step_files(project, "42", 1, "03-coder", **{CONTEXT_JSON: _report("coder", 200, 900, warn=True)})
    body = api.get(f"{R}/runs/42/1/context").json()
    assert [s["step_id"] for s in body["steps"]] == ["02-planner", "03-coder"]
    assert body["largest"] == "03-coder" and body["warnings"] == 1


def test_repo_context_gives_the_median_by_role(api, run, project) -> None:  # noqa: F811
    write_step_files(project, "42", 1, "02-planner", **{CONTEXT_JSON: _report("planner", 100, 400)})
    write_step_files(project, "42", 1, "03-coder", **{CONTEXT_JSON: _report("coder", 200, 900)})
    body = api.get(f"{R}/context").json()
    assert {r["role"]: (r["median_start"], r["median_peak"]) for r in body["roles"]} == {"planner": (100, 400), "coder": (200, 900)}
    assert body["sections"][0]["id"] == "brain" and body["warn_prompt_tokens"] == 20000
