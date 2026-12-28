"""Every path under `.mifal/runtime/` (docs/phase2.md §3). Build runtime paths only through here."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..config import Project

EXPLORE_TICKET = "explore"
LAB_DIR = "_lab"
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(name: str, max_len: int = 40) -> str:
    s = _SLUG_RE.sub("-", name.lower()).strip("-")
    return (s[:max_len].rstrip("-")) or "step"


def step_id(index: int, node_name: str) -> str:
    """`step_id(4, "Coder") == "04-coder"` (3 digits from step 100 on)."""
    return f"{index:02d}-{slugify(node_name)}"


def issue_branch(number: int) -> str:
    return f"mifal/issue-{number}"


@dataclass(frozen=True)
class RuntimePaths:
    project: Project

    @property
    def root(self) -> Path:
        return self.project.mifal_dir / "runtime"

    @property
    def lock(self) -> Path:
        return self.root / ".lock"

    def lab_dir(self, experiment: int) -> Path:
        """Everything the Lab stores for one experiment: its traces and, from #1463, `inputs.json` and `results/`."""
        return self.root / LAB_DIR / str(experiment)

    @property
    def requests_dir(self) -> Path:
        return self.root / "requests"

    @property
    def context_repo_md(self) -> Path:
        return self.project.mifal_dir / "context" / "repo.md"

    @property
    def fake_github_state(self) -> Path:
        return self.root / "fake-github.json"

    def ticket_dir(self, ticket: str) -> Path:
        return self.root / ticket

    def issue_json(self, ticket: str) -> Path:
        return self.ticket_dir(ticket) / "issue.json"

    def worktree(self, ticket: str) -> Path:
        return self.ticket_dir(ticket) / "worktree"

    def runs_dir(self, ticket: str) -> Path:
        return self.ticket_dir(ticket) / "runs"

    def run_dir(self, ticket: str, seq: int) -> Path:
        return self.runs_dir(ticket) / str(seq)

    def merge_dir(self, ticket: str) -> Path:
        """The merge stage's files: `stages/<n>.json` and the Coder's `resolve-<k>/` rounds (docs/merge-stage.md)."""
        return self.ticket_dir(ticket) / "merge"

    def merge_stages_dir(self, ticket: str) -> Path:
        return self.merge_dir(ticket) / "stages"

    def run_json(self, ticket: str, seq: int) -> Path:
        return self.run_dir(ticket, seq) / "run.json"

    def run_workflow(self, ticket: str, seq: int) -> Path:
        """The graph snapshot a run executes (written at queue time)."""
        return self.run_dir(ticket, seq) / "workflow.yaml"

    def run_snapshot(self, ticket: str, seq: int) -> Path:
        """`workflow.yaml`, or a phase-3 run's `factory.yaml` when only that exists."""
        new = self.run_workflow(ticket, seq)
        old = self.run_dir(ticket, seq) / "factory.yaml"
        return old if not new.exists() and old.exists() else new

    def design_dir(self, ticket: str, seq: int) -> Path:
        """A design run's state on disk (docs/design-studio.md): brief, demo versions, pins, reviews, jobs."""
        return self.run_dir(ticket, seq) / "design"

    def events(self, ticket: str, seq: int) -> Path:
        return self.run_dir(ticket, seq) / "events.jsonl"

    def cancel_flag(self, ticket: str, seq: int) -> Path:
        return self.run_dir(ticket, seq) / "cancel"

    def step_dir(self, ticket: str, seq: int, step: str) -> Path:
        return self.run_dir(ticket, seq) / "steps" / step

    def list_tickets(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            p.name for p in self.root.iterdir()
            if p.is_dir() and (p.name.isdigit() or p.name == EXPLORE_TICKET)
        )

    def list_seqs(self, ticket: str) -> list[int]:
        d = self.runs_dir(ticket)
        if not d.is_dir():
            return []
        return sorted(int(p.name) for p in d.iterdir() if p.is_dir() and p.name.isdigit())

    def next_seq(self, ticket: str) -> int:
        seqs = self.list_seqs(ticket)
        return (seqs[-1] + 1) if seqs else 1


# Step folder file names (StepFiles values).
PROMPT_MD = "prompt.md"
TRACE_JSONL = "trace.jsonl"
OUTPUT_MD = "output.md"
VERDICT_JSON = "verdict.json"
DIFF_PATCH = "diff.patch"
RESULT_JSON = "result.json"
STDOUT_LOG = "stdout.log"
STDERR_LOG = "stderr.log"
STEP_JSON = "step.json"
BLOBS_DIR = "blobs"
# phase 5 (docs/research-review.md §3-§5)
DECISIONS_JSON = "decisions.json"  # the plan's decisions, fixed for the Coder (issue #621)
CONTRACT_DIR = "contract"  # the plan's contract fragments, one file per format (issue #624)
PLANNER_JSON = "planner.json"  # PlannerOutput of a planner step
RESEARCH_JSON = "research.json"  # ResearchItem[] of a research step
REVIEW_JSON = "review.json"  # StepReview of a User review step
RESEARCH_MD = "research.md"  # run folder: the finished research document of a no-PR research run
AGENTS_DIR = "agents"  # research sub-agents: <step>/agents/NN/


def research_agent_dir(index: int) -> str:
    """`agents/01` for research sub-agent 1 (relative to the step folder; `ResearchAgentRecord.dir`)."""
    return f"{AGENTS_DIR}/{index:02d}"

#: files the API may serve raw from a step folder (plus blobs/<n>.txt)
BRAIN_JSON = "brain.json"  # which brain notes the step was shown, opened and cited (docs/brain.md §11)
CONTEXT_JSON = "context.json"  # what the step was given: prompt sections, hidden context, context per turn (#714)
FINDINGS_JSON = "findings.json"  # a failed join: the merged findings and the checker's answers (finding_merge)
FINDINGS_CHECK_JSON = "findings_check.json"  # a Check findings step: FindingsCheckReport
SMOKE_JSON = "smoke.json"  # SmokeReport of a smoke step (docs/smoke.md)
SERVABLE_STEP_FILES = {PROMPT_MD, CONTEXT_JSON, OUTPUT_MD, DIFF_PATCH, STDOUT_LOG, STDERR_LOG, SMOKE_JSON}
#: smoke artifacts (binary): artifacts/<pass>/<check>/screenshot.png | trace.zip | har.json
ARTIFACT_RE = re.compile(r"^artifacts/(?:base|feature|single)/[A-Za-z0-9._-]+/(?:screenshot\.png|trace\.zip|har\.json)$")
ARTIFACT_MEDIA = {".png": "image/png", ".zip": "application/zip", ".json": "application/json"}
BLOB_RE = re.compile(r"^blobs/[0-9]{1,6}\.txt$")
