"""The run story: three or four sentences about a run, built by code from the run record (no agent).

One implementation serves the run page (`RunDetail.story`) and the first paragraph of the status comment on the issue.
Every sentence links to a step that exists in the record (or, for the merge, to the merge section).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .states import is_succeeded_or_failed
from ..schemas import MergeStageRecord, RunRecord, StepRecord, StorySentence

_MAX_REASON = 160


@dataclass(frozen=True)
class DiffTotals:
    """What the Coder steps changed: distinct files and the lines added and removed."""

    files: int
    additions: int
    deletions: int


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _MAX_REASON else text[: _MAX_REASON - 1].rstrip() + "…"


def _steps(record: RunRecord, role: str) -> list[StepRecord]:
    return sorted((s for s in record.steps if s.node_type == "agent" and s.role == role), key=lambda s: s.index)


def merge_state(record: RunRecord, stages: Sequence[MergeStageRecord] | None) -> tuple[str, str] | None:
    """(state, detail) of the PR's merge: merged, merging, waiting, failed. None = no merge stage yet."""
    if record.pr is not None and record.pr.state == "merged":
        return "merged", ""
    if not stages:
        return None
    last = max(stages, key=lambda s: s.n)
    if last.status == "running":
        return "merging", ""
    if last.status == "succeeded":
        return "merged", ""
    if last.waiting:
        return "waiting", ""
    return "failed", _short(last.summary or last.detail or "")


def _plan(record: RunRecord, toggle: str | None) -> StorySentence | None:
    planner = next(iter(_steps(record, "planner")), None)
    risk = record.risk or (planner.risk if planner else None)
    if risk is None:
        return None
    text = f"Planned as {risk.level} risk" + (f", behind the feature toggle `{toggle}`." if toggle else ".")
    return StorySentence(text=text, step_id=planner.id if planner else None)


def _change(record: RunRecord, diff: DiffTotals | None) -> StorySentence | None:
    coders = [s for s in _steps(record, "coder") if s.status == "succeeded"]
    if not coders:
        return None
    last = coders[-1]
    sha = next((s.commit for s in reversed(coders) if s.commit), None)
    parts = []
    if diff is not None and diff.files:
        parts.append(f"changed {_plural(diff.files, 'file')} (+{diff.additions} −{diff.deletions})")
    if sha:
        parts.append(f"committed `{sha[:7]}`")
    if not parts:
        return None
    text = "The Coder " + " and ".join(parts) + "."
    if len(coders) > 1:
        text = text[:-1] + f" in {_plural(len(coders), 'round')}."
    return StorySentence(text=text, step_id=last.id)


def _review(record: RunRecord) -> StorySentence | None:
    reviews = [s for s in _steps(record, "reviewer") if is_succeeded_or_failed(s.status) and s.approved_round is None]
    if not reviews:
        return None
    by_node: dict[str, list[StepRecord]] = {}
    for s in reviews:
        by_node.setdefault(s.node_id, []).append(s)
    rounds = max(len(v) for v in by_node.values())
    asked = [(v[0].node_name, sum(_findings(s) for s in v if s.verdict == "request_changes"))
             for v in by_node.values() if any(s.verdict == "request_changes" for s in v)]
    open_ = [(v[-1].node_name, _findings(v[-1])) for v in by_node.values() if v[-1].verdict == "request_changes"]
    text = f"{_plural(len(by_node), 'reviewer')} looked at it in {_plural(rounds, 'round')}"
    if asked:
        names = ", ".join(n for n, _ in asked)
        total = sum(c for _, c in asked)
        text += f"; {names} asked for changes ({_plural(total, 'finding')})"
    else:
        text += "; none asked for changes"
    if open_:
        text += f", {_plural(sum(c for _, c in open_), 'finding')} still open"
    elif asked:
        text += ", nothing stayed open"
    return StorySentence(text=text + ".", step_id=max(reviews, key=lambda s: s.index).id)


def _findings(step: StepRecord) -> int:
    f = step.findings
    return f.blocking + f.should_fix + f.nice_to_have if f else 0


def _step_name(record: RunRecord, step_id: str | None) -> str:
    step = next((s for s in record.steps if s.id == step_id), None)
    return step.node_name if step else (step_id or "a step")


#: run kinds that never have a pull request
_NO_PR_KINDS = ("verify", "review", "explore")


def _ending(record: RunRecord, stages: Sequence[MergeStageRecord] | None) -> StorySentence | None:
    last = max(record.steps, key=lambda s: s.index, default=None)
    if record.status == "failed" or record.status == "cancelled":
        err = record.error
        step_id = err.step if err and err.step and any(s.id == err.step for s in record.steps) else None
        step_id = step_id or next((s.id for s in reversed(record.steps) if s.status == "failed"), None) or (last.id if last else None)
        verb = "Cancelled" if record.status == "cancelled" else "Failed"
        where = f" at {_step_name(record, step_id)}" if step_id else ""
        why = f": {_short(err.message)}" if err and err.message else (f" ({err.reason})" if err else "")
        return StorySentence(text=f"{verb}{where}{why}" + ("" if why.endswith(".") else "."), step_id=step_id)
    if record.status == "waiting":
        step_id = record.waiting_step or next((s.id for s in record.steps if s.status == "waiting"), None)
        where = f" at {_step_name(record, step_id)}" if step_id else ""
        return StorySentence(text=f"Waiting for your answer{where}.", step_id=step_id)
    if record.status != "succeeded":
        return None
    if record.pr is None:
        if record.kind in _NO_PR_KINDS:
            return None  # a verify or review run never opens a PR: nothing to say
        end = next((s for s in reversed(record.steps) if s.node_type == "end"), last)
        return StorySentence(text="Finished without a pull request.", step_id=end.id if end else None)
    text = f"Opened PR #{record.pr.number}"
    state = merge_state(record, stages)
    anchor = None
    if state is not None:
        anchor = "merge" if stages else None  # the Merge section exists only with stage records
        kind, detail = state
        text += {
            "merged": ", and it is merged.",
            "merging": ", and it is being merged.",
            "waiting": ", and the merge is waiting for CI.",
            "failed": f", but the merge failed{': ' + detail if detail else ''}" + ("" if detail.endswith(".") else "."),
        }[kind]
    else:
        text += "."
    end = next((s for s in reversed(record.steps) if s.node_type == "end"), last)
    return StorySentence(text=text, step_id=None if anchor else (end.id if end else None), anchor=anchor)


def build_story(
    record: RunRecord, *, toggle: str | None = None, diff: DiffTotals | None = None,
    merge_stages: Sequence[MergeStageRecord] | None = None,
) -> list[StorySentence]:
    """The story of a run. An old record (no risk, no diff, no merge data) gives fewer sentences, never an error."""
    if record.kind == "explore":
        return []
    parts = [_plan(record, toggle), _change(record, diff), _review(record), _ending(record, merge_stages)]
    return [p for p in parts if p is not None]


def story_markdown(story: Sequence[StorySentence]) -> str:
    """The story as the first paragraph of the status comment."""
    return " ".join(s.text for s in story)
