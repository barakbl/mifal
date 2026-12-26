"""Schemas: the references a run record holds (issue, PR, error, feedback)."""

from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel

#: error.reason values (open set; these are the ones the runtime emits)
ERROR_REASONS = (
    "retries_exhausted", "step_error", "cancelled", "no_changes", "git_error", "github_error",
    "interrupted", "invalid_workflow", "invalid_output", "verify_failed", "sandbox_failed",
    "limit:agent_timeout", "limit:agent_turns", "limit:check_timeout", "limit:run_cost",
    "limit:run_duration", "disk_full", "web_refused", "replan", "killed_outside",
)


class RunError(BaseModel):
    reason: str
    message: str
    step: str | None = None  # step id, e.g. "04-coder"


class IssueRef(BaseModel):
    number: int
    title: str
    url: str


class PrRef(BaseModel):
    number: int
    url: str
    #: the PR's last known GitHub state (None = never looked up) and, once merged, when
    state: Literal["open", "closed", "merged"] | None = None
    merged_at: str | None = None


_ISSUE_URL = re.compile(r"^(https://[^/]+/[^/]+/[^/]+)/issues/\d+$")


def pr_url_from_issue(issue_url: str | None, number: int) -> str:
    """The URL of PR `number` in the repo of a GitHub issue URL; "" when `issue_url` is not one."""
    m = _ISSUE_URL.match(issue_url or "")
    return f"{m.group(1)}/pull/{number}" if m else ""


class RunRef(BaseModel):
    ticket: str
    seq: int
    from_step: str | None = None  # resume: the failed step id that was re-run


class FeedbackRef(BaseModel):
    #: `review`: a changes-requested review; `conflict`: the merge manager found the PR in conflict with its base;
    #: `verify`: Prod verify failed on the merged change (docs/prod.md), `verify_seq` is the failed verify run
    #: `checks`: a CI test the PR touches failed even after its in-job retry (docs/merge-stage.md), `ci_text` has the ids
    #: and the log excerpt
    #: `sendback`: the owner sent a finished run back to the Coder with a note (docs/workflows.md); `note` is the
    #: owner's text and `failure_text` the failed merge stage's text, when there was one
    #: `stub`: a stand-in the Coder declared waits on a ticket that has merged now (issue #532); `note` is the text
    kind: Literal["review", "conflict", "verify", "checks", "sendback", "stub"] = "review"
    pr_number: int
    review_id: int
    reviewer: str
    submitted_at: str
    verify_seq: int | None = None
    ci_text: str | None = None
    note: str | None = None
    failure_text: str | None = None
    #: `sendback` of a run that failed with `retries_exhausted`: the confirmed and unclear findings left, shown before `note`
    findings_text: str | None = None
