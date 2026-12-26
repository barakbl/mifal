"""Circles of a ticket, found without a model (docs/manager.md, "What is detected": `loop`).

Pure functions over the run records of one ticket. Each returns `Signal`s: a signature (what goes in circles), the rounds,
what the later rounds cost and the evidence. `causes.py` groups the signals of several tickets into one cause.

- the same CI job red in two rounds (progress in the test ids is not a circle), or CI that ran out of time twice;
- the same reviewer raising the same finding again while no Coder change touched its file;
- a Coder round that changed no code, followed by another round."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from itertools import combinations
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from ...schemas import RunRecord, StepRecord
from .. import finding_outcomes as fo
from ..paths import DIFF_PATCH, RESULT_JSON, VERDICT_JSON, RuntimePaths
from .signals import CIRCLE, Signal, when

#: the first time a job is red it joins a cause that exists; the second time it makes one (d1)
CI_ROUNDS = 2
#: the node types whose time is work (a User review waits for a person, so its time is not a cost of the circle)
WORK_TYPES = ("agent", "check", "research", "repair", "net", "studio", "prod_verify", "findings_check")
_PARTS = re.compile(r"\s*\(.*\)\s*$")
_FAILED_JOBS = re.compile(r"failed jobs?:\s*(.+?)(?:,\s*…|\.\.\.)?\s*$", re.IGNORECASE)
_TIMEOUT_MARKS = ("did not finish on", "still running:")
_NOT_A_FAILURE = ("a new commit",)


def base_name(job: str) -> str:
    """`phone-audit-run (webkit)` -> `phone-audit-run`."""
    return _PARTS.sub("", job).strip()


def split_jobs(text: str) -> list[str]:
    """The names of a `failed_jobs` text: split on `, ` outside brackets."""
    out: list[str] = []
    depth, cur = 0, ""
    for ch in text or "":
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            if cur.strip():
                out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def gathering_jobs(root: Path) -> set[str]:
    """The jobs of `.github/workflows` that only gather others (`needs` and `if: always()`): they are red whenever another
    job is, so they say nothing. An unreadable workflow drops nothing."""
    out: set[str] = set()
    folder = root / ".github" / "workflows"
    if not folder.is_dir():
        return out
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        jobs = doc.get("jobs") if isinstance(doc, dict) else None
        if not isinstance(jobs, dict):
            continue
        for key, job in jobs.items():
            if isinstance(job, dict) and job.get("needs") and "always()" in str(job.get("if") or ""):
                out.add(str(key))
                if job.get("name"):
                    out.add(str(job["name"]))
    return out


@dataclass
class Round:
    """One failed CI round of a ticket."""

    step: StepRecord
    seq: int
    head: str
    jobs: list[str]
    real: list[str]
    ids: list[str]
    start: datetime
    end: datetime
    url: str = ""
    timed_out: bool = False


@dataclass
class TicketData:
    """What the detectors read of one ticket: its runs, oldest first, and a reader of their step files."""

    ticket: int
    records: list[RunRecord]
    paths: RuntimePaths
    gathering: set[str] = field(default_factory=set)

    def steps(self) -> list[tuple[RunRecord, StepRecord]]:
        """Every step of every run, a step a resumed run carried over once (same start time), oldest first."""
        seen: set[tuple[str, str]] = set()
        out: list[tuple[RunRecord, StepRecord]] = []
        for record in self.records:
            for st in sorted(record.steps, key=lambda s: s.index):
                key = (st.node_id, st.started_at or f"{record.seq}:{st.index}")
                if key in seen:
                    continue
                seen.add(key)
                out.append((record, st))
        out.sort(key=lambda p: (p[0].seq, p[1].index))
        return out

    def read(self, record: RunRecord, st: StepRecord, name: str) -> str:
        try:
            return (self.paths.step_dir(record.ticket, record.seq, st.id) / name).read_text(encoding="utf-8")
        except OSError:
            return ""

    def result(self, record: RunRecord, st: StepRecord) -> dict[str, Any]:
        try:
            data = json.loads(self.read(record, st, RESULT_JSON) or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}


def _minutes(st: StepRecord) -> float:
    if st.duration_ms:
        return st.duration_ms / 60000
    start, end = when(st.started_at), when(st.finished_at)
    return (end - start).total_seconds() / 60 if start and end else 0.0


def cost_after(data: TicketData, after: datetime | None) -> int:
    """The minutes of work (agents and checks) that started after `after`."""
    if after is None:
        return 0
    total = 0.0
    for _, st in data.steps():
        start = when(st.started_at)
        if st.node_type in WORK_TYPES and start is not None and start >= after:
            total += _minutes(st)
    return int(round(total))


# ---- CI ------------------------------------------------------------------------------------------


def _rounds(data: TicketData) -> tuple[list[Round], int]:
    """The failed CI rounds after the last passed one, and how many CI steps passed before (they are not read again)."""
    ci = [(r, st) for r, st in data.steps() if st.node_type == "check" and st.check_kind == "ci"]
    last_pass = max((i for i, (_, st) in enumerate(ci) if st.status == "succeeded"), default=-1)
    out: list[Round] = []
    for record, st in ci[last_pass + 1:]:
        if st.status != "failed" or (st.summary or "").lower().startswith(_NOT_A_FAILURE):
            continue
        start, end = when(st.started_at), when(st.finished_at)
        if start is None or end is None:
            continue
        details = data.result(record, st).get("details")
        details = details if isinstance(details, dict) else {}
        jobs = split_jobs(str(details.get("failed_jobs") or ""))
        if not jobs:
            m = _FAILED_JOBS.search(st.summary or "")
            jobs = split_jobs(m.group(1)) if m else []
        real = [j for j in jobs if base_name(j) not in data.gathering and j not in data.gathering] or jobs
        summary = (st.summary or "").lower()
        out.append(Round(
            step=st, seq=record.seq, head=(st.ci_heads[-1] if st.ci_heads else ""), jobs=jobs, real=real,
            ids=sorted(st.new_failed_tests), start=start, end=end, url=str(details.get("run_url") or ""),
            timed_out=any(mark in summary for mark in _TIMEOUT_MARKS),
        ))
    return out, last_pass + 1


def _explained(r: Round) -> bool:
    """The test ids name at least as many failures as there are red real jobs."""
    return bool(r.ids) and len(r.ids) >= len(r.real)


def _progress(prev: Round, cur: Round) -> bool:
    """Both rounds name their failing tests, those explain every red job, and the failures are all new or fewer (d2)."""
    if not (_explained(prev) and _explained(cur)):
        return False
    a, b = set(prev.ids), set(cur.ids)
    return not (a & b) or b < a


def _round_text(r: Round) -> str:
    what = ", ".join(r.ids[:2]) if r.ids else ", ".join(r.real[:4]) or "no job named"
    link = f" {r.url}" if r.url else ""
    return f"Step {r.step.id} ({r.step.node_name}) failed on {r.head[:7] or 'a commit'}: {what}.{link}"


def _ci_signals(data: TicketData) -> list[Signal]:
    rounds, _ = _rounds(data)
    real = [r for r in rounds if not r.timed_out]
    found: dict[str, list[Round]] = defaultdict(list)
    for prev, cur in combinations(real, 2):  # every earlier round against every later one: A, B, A is a circle of A
        if _progress(prev, cur):
            continue
        shared_ids = sorted(set(prev.ids) & set(cur.ids))
        sigs = [f"test:{i}" for i in shared_ids]
        if not sigs:
            names = sorted(set(prev.real) & set(cur.real)) or sorted({base_name(j) for j in prev.real} & {base_name(j) for j in cur.real})
            sigs = [f"job:{base_name(n)}" for n in names]
        for sig in dict.fromkeys(sigs):
            for r in (prev, cur):
                if r not in found[sig]:
                    found[sig].append(r)
    for rs in found.values():
        rs.sort(key=lambda r: (r.seq, r.start))
    out: list[Signal] = []
    for sig, rs in found.items():
        out.append(Signal(
            sig=sig, kind=CIRCLE, ticket=data.ticket, run_seq=rs[-1].seq, rounds=len(rs), minutes=cost_after(data, rs[0].end),
            evidence=[_round_text(r) for r in rs[-3:]], first_at=rs[0].start.isoformat(), started_at=rs[-1].start.isoformat(),
        ))
    if len(real) == 1 and not _explained(real[0]):  # red once and not explained by its ids: it may join a cause that exists
        r = real[0]
        for base in dict.fromkeys(base_name(j) for j in r.real):
            out.append(Signal(
                sig=f"job:{base}", kind=CIRCLE, ticket=data.ticket, run_seq=r.seq, rounds=1, evidence=[_round_text(r)],
                first_at=r.start.isoformat(), started_at=r.start.isoformat(), once=True,
            ))
    timed = [r for r in rounds if r.timed_out]
    if timed:
        out.append(Signal(
            sig="timeout:ci", kind=CIRCLE, ticket=data.ticket, run_seq=timed[-1].seq, rounds=len(timed),
            minutes=cost_after(data, timed[0].end) if len(timed) > 1 else 0, once=len(timed) < CI_ROUNDS,
            evidence=[f"Step {r.step.id} ({r.step.node_name}): {r.step.summary}" for r in timed[-3:]],
            first_at=timed[0].start.isoformat(), started_at=timed[-1].start.isoformat(),
        ))
    return out


def _timeout_signals(data: TicketData) -> list[Signal]:
    """A local check that ran out of time more than once."""
    by_node: dict[str, list[tuple[RunRecord, StepRecord]]] = defaultdict(list)
    for record, st in data.steps():
        if st.node_type == "check" and st.check_kind != "ci" and st.status == "succeeded":
            by_node.pop(st.node_id, None)  # the check passed since: its earlier time-outs are over
            continue
        text = f"{st.summary or ''} {st.error.message if st.error else ''}"
        if st.node_type == "check" and st.check_kind != "ci" and st.status == "failed" and "Timed out after" in text:
            by_node[st.node_id].append((record, st))
    out: list[Signal] = []
    for node, items in by_node.items():
        start, first_end = when(items[-1][1].started_at), when(items[0][1].finished_at)
        out.append(Signal(
            sig=f"timeout:{node}", kind=CIRCLE, ticket=data.ticket, run_seq=items[-1][0].seq, rounds=len(items),
            minutes=cost_after(data, first_end) if len(items) > 1 else 0, once=len(items) < CI_ROUNDS,
            evidence=[f"Step {st.id} ({st.node_name}): {st.summary}" for _, st in items[-3:]],
            first_at=str(items[0][1].started_at or ""), started_at=start.isoformat() if start else "",
        ))
    return out


# ---- reviews and empty rounds --------------------------------------------------------------------


def _verdict_rounds(data: TicketData, record: RunRecord) -> dict[str, list[tuple[StepRecord, list[dict[str, Any]]]]]:
    rounds: dict[str, list[tuple[StepRecord, list[dict[str, Any]]]]] = defaultdict(list)
    for st in sorted(record.steps, key=lambda s: s.index):
        if st.role != "reviewer" or st.status != "succeeded":
            continue
        findings = fo._read_findings(data.paths.step_dir(record.ticket, record.seq, st.id) / VERDICT_JSON)  # noqa: SLF001
        if findings is not None:
            rounds[st.node_id].append((st, findings))
    return rounds


def _review_signals(data: TicketData) -> list[Signal]:
    """The same reviewer raising the same finding again although no Coder change in between touched the finding's file (d3)."""
    best: dict[str, Signal] = {}
    latest_record = {node: record.seq for record in data.records for node in _verdict_rounds(data, record)}
    for record in data.records:
        coders = [(st.index, fo.changed_files(data.read(record, st, DIFF_PATCH))) for st in record.steps if st.role == "coder"]
        for node, rounds in _verdict_rounds(data, record).items():
            if latest_record.get(node) != record.seq:
                continue  # a later run of this reviewer has the say
            involved: list[StepRecord] = []
            evidence: list[str] = []
            last_same = False
            for (a, fa), (b, fb) in zip(rounds, rounds[1:]):
                changed = set().union(*[c for idx, c in coders if a.index < idx < b.index] or [set()])
                same = False
                for i in sorted(fo._repeated(fa, fb)):  # noqa: SLF001
                    f = fa[i]
                    if str(f.get("severity") or "") == "nice_to_have":
                        continue
                    file = fo._norm_file(f.get("file"))  # noqa: SLF001
                    if (file and file in changed) or (not file and changed):
                        continue  # the Coder touched what the finding is about: a try, not a circle
                    same = True
                    evidence.append(f"{node} again, round {len(involved) + 2}: {file or 'no file'}"
                                    f"{':' + str(f['line']) if f.get('line') else ''} {str(f.get('summary') or '')[:140]}")
                last_same = same
                if same:
                    for st in (a, b):
                        if st not in involved:
                            involved.append(st)
            if not involved or not last_same:
                continue  # the reviewer's latest round no longer holds the repeated finding
            first_end, last_start = when(involved[0].finished_at), when(involved[-1].started_at)
            sig = f"review:{data.ticket}:{node}"
            signal = Signal(
                sig=sig, kind=CIRCLE, ticket=data.ticket, run_seq=record.seq, rounds=len(involved),
                minutes=cost_after(data, first_end), evidence=evidence[-4:],
                first_at=str(involved[0].started_at or ""), started_at=last_start.isoformat() if last_start else "",
            )
            if sig not in best or signal.rounds > best[sig].rounds:
                best[sig] = signal
    return list(best.values())


def _empty_rounds(data: TicketData) -> list[Signal]:
    """A succeeded Coder round with no commit and no diff, followed by another check or review round."""
    steps = data.steps()
    found: list[tuple[RunRecord, StepRecord]] = []
    for n, (record, st) in enumerate(steps):
        if st.role != "coder" or st.status != "succeeded" or st.commit or data.read(record, st, DIFF_PATCH).strip():
            continue
        later_steps = [later for _, later in steps[n + 1:]]
        if any(later.role == "coder" and later.status == "succeeded" and later.commit for later in later_steps):
            continue  # a later round did change the code: the ticket moved on
        if any(later.node_type in ("check", "review") or later.role == "reviewer" for later in later_steps):
            found.append((record, st))
    if not found:
        return []
    record, st = found[-1]
    end = when(st.finished_at)
    return [Signal(
        sig=f"empty:{data.ticket}", kind=CIRCLE, ticket=data.ticket, run_seq=record.seq, rounds=len(found),
        minutes=cost_after(data, end), first_at=str(found[0][1].started_at or ""), started_at=str(st.started_at or ""),
        evidence=[f"Step {s.id} ({s.node_name}): the Coder made no code change, and another round followed." for _, s in found[-2:]],
    )]


def ticket_signals(data: TicketData) -> list[Signal]:
    """Every circle of one ticket. An empty Coder round joins the ticket's review circle when it has one."""
    out = [*_ci_signals(data), *_timeout_signals(data)]
    reviews = _review_signals(data)
    for empty in _empty_rounds(data):
        mine = next(iter(reviews), None)
        if mine is not None:
            mine.evidence.extend(empty.evidence)
            mine.minutes = max(mine.minutes, empty.minutes)
        else:
            reviews.append(empty)
    return [*out, *reviews]
