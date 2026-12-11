"""Where the time goes (#351, docs/dashboard.md): per merged ticket, how its time split into phases.

Everything is computed from what the runtime already records: the `runs` index (which tickets merged, when), each run's
`run.json` (queue wait, steps, finished User-review waits) and the merge stages (`merge/stages/<n>.json`). Nothing is
stored. A phase is the union of the time intervals of the steps that map to it, so parallel reviewers are not counted
twice. A ticket's total is the sum of its phases (time between steps that no phase covers is not counted)."""

from __future__ import annotations

import json
import logging
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from . import merge_manager
from .db import IssueRow, RunRow
from .runtime.paths import RuntimePaths
from .schemas import MergeStageRecord, PhaseStat, Throughput, ThroughputDay, TicketTime, TimePhaseInfo, TimeReport
from .util import iso

if TYPE_CHECKING:
    from .hub import Hub, RepoContext

log = logging.getLogger("mifal.time_report")

DEFAULT_LAST = 20
MAX_LAST = 200
THROUGHPUT_DAYS = 7

#: (id, label, group) in pipeline order
PHASES: list[TimePhaseInfo] = [TimePhaseInfo(id=i, label=lbl, group=g) for i, lbl, g in (
    ("run_wait", "Waiting for a run slot", "wait"),
    ("planning", "Planning", "run"),
    ("coding", "Coding", "run"),
    ("lint", "Lint", "check"),
    ("typecheck", "Typecheck", "check"),
    ("test_wait", "Waiting for a check slot", "wait"),
    ("tests", "Tests", "check"),
    ("baseline", "Baseline runs", "check"),
    ("review", "Review", "review"),
    ("needs_input", "Waiting for an answer", "wait"),
    ("feedback", "Feedback and fix rounds", "run"),
    ("merge_wait", "Waiting in the merge line", "wait"),
    ("rebase", "Rebase", "merge"),
    ("conflict_fix", "Conflict fix", "merge"),
    ("merge_tests", "Merge tests", "merge"),
    ("ci", "CI", "merge"),
    ("merge", "Merge", "merge"),
)]
PHASE_IDS = [p.id for p in PHASES]
_LABEL = {p.id: p.label for p in PHASES}
#: how the sentence names a phase ("Tests took 46% of the time; waiting for a check slot 18%")
_SENTENCE = {**{p.id: p.label[0].lower() + p.label[1:] for p in PHASES}, "tests": "tests", "lint": "lint",
             "typecheck": "typecheck", "ci": "CI"}

_Interval = tuple[float, float]


class _Acc:
    """The intervals and load flags of one ticket, per phase."""

    def __init__(self) -> None:
        self.spans: dict[str, list[_Interval]] = defaultdict(list)
        self.extra: dict[str, int] = defaultdict(int)  # ms with no position on the clock (queue wait, answers)
        self.loaded: set[str] = set()

    def add(self, phase: str, start: float, end: float) -> None:
        if end > start:
            self.spans[phase].append((start, end))

    def phases(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for p in PHASE_IDS:
            ms = int(_union(self.spans.get(p, [])) * 1000) + self.extra.get(p, 0)
            if ms > 0:
                out[p] = ms
        return out


def _union(spans: list[_Interval]) -> float:
    total, cur_s, cur_e = 0.0, None, None
    for s, e in sorted(spans):
        if cur_e is None or s > cur_e:
            if cur_s is not None and cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_s is not None and cur_e is not None:
        total += cur_e - cur_s
    return total


def _ts(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _loaded(*steps: Any) -> bool:
    """Any of the load readings is above the core count (`cpus`)."""
    for s in steps:
        cpus = _num(s.get("cpus"))
        if cpus is None:
            continue
        if any((v := _num(s.get(k))) is not None and v > cpus for k in ("load_start", "load_end")):
            return True
    return False


def _step_span(s: dict[str, Any]) -> _Interval | None:
    start, end = _ts(s.get("started_at")), _ts(s.get("finished_at"))
    if start is None or end is None or end <= start:
        return None
    return start, end


def _add_run_step(acc: _Acc, s: dict[str, Any]) -> None:
    span = _step_span(s)
    if span is None:
        return
    start, end = span
    node_type, role, kind = s.get("node_type"), s.get("role"), s.get("check_kind")
    if node_type == "check":
        base = s.get("baseline") if isinstance(s.get("baseline"), dict) else {}
        b = min(max(0.0, (_num(base.get("duration_ms")) or 0.0) / 1000), end - start)
        if b > 0:  # the baseline runs after the check itself, inside the step
            acc.add("baseline", end - b, end)
            end -= b
        wait = min(max(0.0, (_num(s.get("slot_wait_ms")) or 0.0) / 1000), end - start)
        if kind == "lint":
            acc.add("lint", start, end)
        elif kind == "typecheck":
            acc.add("typecheck", start, end)
        else:  # test, build, and checks with no kind are heavy: they hold a slot
            acc.add("test_wait", start, start + wait)
            acc.add("tests", start + wait, end)
            if _loaded(s):
                acc.loaded.add("tests")
        if kind in ("lint", "typecheck") and _loaded(s):
            acc.loaded.add(kind)
    elif node_type == "review" or role == "reviewer":
        acc.add("review", start, end)
    elif role == "planner":
        acc.add("planning", start, end)
    elif node_type == "repair" or role in ("coder", "repairer"):
        acc.add("coding", start, end)
    # other steps (start, join, end, User review waits, research) are not a phase


_MERGE_STEPS: tuple[tuple[str, str], ...] = (
    ("Rebase", "rebase"), ("Resolve conflict", "conflict_fix"), ("Fix after rebase", "conflict_fix"), ("Fix tests", "merge_tests"),
    ("Tests", "merge_tests"), ("Review", "review"),
    ("Checks", "ci"), ("Push", "merge"), ("Merge", "merge"), ("Verify", "merge"),
)


def _add_stage(acc: _Acc, st: MergeStageRecord) -> None:
    stage_end = _ts(st.finished_at)
    for step in st.steps:
        start = _ts(step.started_at)
        end = _ts(step.finished_at) or stage_end
        if start is None or end is None or end <= start:
            continue
        phase = next((p for prefix, p in _MERGE_STEPS if step.name.startswith(prefix)), None)
        if phase is None:
            continue
        if phase == "merge_tests" and step.name.startswith("Tests"):
            wait = min(max(0.0, (step.slot_wait_ms or 0) / 1000), end - start)
            acc.add("test_wait", start, start + wait)
            start += wait
        acc.add(phase, start, end)
        if _loaded(step.model_dump()):
            acc.loaded.add(phase)


def _ticket_time(ctx: RepoContext, row: RunRow, title: str, url: str | None) -> TicketTime:
    paths = RuntimePaths(ctx.project)
    acc = _Acc()
    finished: dict[int, float] = {}
    with Session(ctx.engine) as s:
        seqs = list(s.exec(select(RunRow.seq, RunRow.kind).where(RunRow.ticket == row.ticket).order_by(RunRow.seq)).all())
    for seq, kind in seqs:
        if kind in ("explore", "review"):
            continue
        try:
            data = json.loads(paths.run_json(row.ticket, seq).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("time report: unreadable run.json for %s/%s", row.ticket, seq)
            continue
        if not isinstance(data, dict):
            continue
        created, started, ended = _ts(data.get("created_at")), _ts(data.get("started_at")), _ts(data.get("finished_at"))
        if created is not None and started is not None:
            acc.add("run_wait", created, started)
        acc.extra["needs_input"] += int(_num(data.get("waited_ms")) or 0)
        if ended is not None:
            finished[seq] = ended
        steps = [s for s in data.get("steps") or [] if isinstance(s, dict)]
        if kind != "issue" or data.get("feedback"):
            if started is not None and ended is not None:  # the whole working time of a round after the first delivery
                # the finished waits sit inside the span and are counted as needs-input, so take them out here
                waited_s = (_num(data.get("waited_ms")) or 0) / 1000
                acc.add("feedback", started, max(started, ended - waited_s))
                for s in steps:
                    if s.get("node_type") == "check" and _loaded(s):
                        acc.loaded.add("feedback")
            continue
        for s in steps:
            _add_run_step(acc, s)
    # a run's own finished waits sit inside [started, finished] but are excluded from duration_ms; the steps are what count
    previous_end: float | None = None
    for st in merge_manager.list_stages(paths, row.ticket):
        started = _ts(st.started_at)
        anchors = [a for a in (previous_end, finished.get(st.run_seq) if st.run_seq is not None else None) if a is not None]
        if started is not None and anchors:
            acc.add("merge_wait", max(anchors), started)
        _add_stage(acc, st)
        previous_end = _ts(st.finished_at) or previous_end
    phases = acc.phases()
    return TicketTime(
        repo=ctx.id, repo_name=ctx.name, number=row.issue_number, title=title or f"#{row.issue_number}", url=url,
        pr=row.pr_number, merged_at=row.pr_merged_at, total_ms=sum(phases.values()), phases=phases,
        high_load=[p for p in PHASE_IDS if p in acc.loaded and p in phases],
    )


def _merged_rows(ctx: RepoContext, since: str | None = None, limit: int | None = None) -> list[RunRow]:
    """Runs whose PR merged, newest merge first, one per (issue, PR)."""
    stmt = select(RunRow).where(RunRow.pr_state == "merged", col(RunRow.pr_merged_at).is_not(None),
                                col(RunRow.pr_number).is_not(None))
    if since is not None:
        stmt = stmt.where(col(RunRow.pr_merged_at) >= since)
    stmt = stmt.order_by(col(RunRow.pr_merged_at).desc(), col(RunRow.seq).desc())
    out: list[RunRow] = []
    seen: set[tuple[int | None, int | None]] = set()
    with Session(ctx.engine) as s:
        for r in s.exec(stmt):
            key = (r.issue_number, r.pr_number)
            if key in seen:
                continue
            seen.add(key)
            out.append(r)
            if limit is not None and len(out) >= limit:
                break
    return out


def merged_between(ctx: RepoContext, since: str, until: str) -> list[tuple[RunRow, TicketTime]]:
    """The tickets whose PR merged in [since, until], newest first, each with its phases (what the daily recap reuses).
    `ctx` needs only `id`, `name`, `project` and `engine`."""
    rows = [r for r in _merged_rows(ctx, since=since) if (r.pr_merged_at or "") <= until]
    return [(r, _ticket_time(ctx, r, "", None)) for r in rows]


def phase_label(phase_id: str) -> str:
    return next((p.label for p in PHASES if p.id == phase_id), phase_id)


def _titles(ctx: RepoContext, numbers: set[int]) -> dict[int, tuple[str, str]]:
    if not numbers:
        return {}
    with Session(ctx.engine) as s:
        rows = s.exec(select(IssueRow.number, IssueRow.title, IssueRow.url).where(col(IssueRow.number).in_(numbers))).all()
    return {n: (t, u) for n, t, u in rows}


def throughput(merged_at: list[str], now: datetime) -> Throughput:
    """Merged PRs per hour and per day over the last 7 days, plus the merges of each day (UTC)."""
    lo = now - timedelta(days=THROUGHPUT_DAYS)
    days = {(now - timedelta(days=i)).date().isoformat(): 0 for i in range(THROUGHPUT_DAYS - 1, -1, -1)}
    n = 0
    for ts in merged_at:
        t = _ts(ts)
        if t is None or not (lo.timestamp() <= t <= now.timestamp()):
            continue
        n += 1
        day = datetime.fromtimestamp(t, timezone.utc).date().isoformat()
        if day in days:
            days[day] += 1
    return Throughput(
        days=THROUGHPUT_DAYS, merged=n, per_hour=round(n / (THROUGHPUT_DAYS * 24), 3), per_day=round(n / THROUGHPUT_DAYS, 2),
        series=[ThroughputDay(date=d, merged=c) for d, c in days.items()],
    )


def summarize(stats: list[PhaseStat], count: int = 3) -> str:
    """The top phases by total time in one sentence: "Tests took 46% of the time; waiting for a check slot 18%; ..."."""
    top = sorted((s for s in stats if s.total_ms > 0), key=lambda s: s.total_ms, reverse=True)[:count]
    if not top:
        return ""
    parts = []
    for i, s in enumerate(top):
        name = _SENTENCE.get(s.id, s.label.lower())
        pct = f"{round(s.share * 100)}%"
        parts.append(f"{name[0].upper() + name[1:]} took {pct} of the time" if i == 0 else f"{name} {pct}")
    return "; ".join(parts) + "."


def aggregate(tickets: list[TicketTime]) -> tuple[list[PhaseStat], int]:
    grand = sum(t.total_ms for t in tickets)
    stats = []
    for p in PHASES:
        vals = [t.phases.get(p.id, 0) for t in tickets]
        total = sum(vals)
        stats.append(PhaseStat(
            id=p.id, label=p.label, group=p.group, total_ms=total,
            median_ms=int(statistics.median(vals)) if vals else 0, share=round(total / grand, 4) if grand else 0.0,
            high_load_tickets=sum(1 for t in tickets if p.id in t.high_load),
        ))
    return stats, grand


def build(hub: Hub, repos: list[str] | None = None, last: int = DEFAULT_LAST, now: datetime | None = None) -> TimeReport:
    now = now or datetime.now(timezone.utc)
    contexts = [c for c in hub.contexts() if not repos or c.id in repos]
    picked: list[tuple[RepoContext, RunRow]] = []
    merged_at: list[str] = []
    since = iso(now - timedelta(days=THROUGHPUT_DAYS))
    for ctx in contexts:
        picked.extend((ctx, r) for r in _merged_rows(ctx, limit=last))
        merged_at.extend(r.pr_merged_at or "" for r in _merged_rows(ctx, since=since))
    picked.sort(key=lambda cr: cr[1].pr_merged_at or "", reverse=True)
    picked = picked[:last]
    titles = {c.id: _titles(c, {r.issue_number for cc, r in picked if cc is c and r.issue_number is not None})
              for c in contexts}
    tickets = [
        _ticket_time(c, r, *titles[c.id].get(r.issue_number or -1, ("", None)) or ("", None)) for c, r in picked
    ]
    stats, grand = aggregate(tickets)
    return TimeReport(
        last=last, repos=[c.id for c in contexts], phases=stats, tickets=tickets, total_ms=grand,
        throughput=throughput(merged_at, now), summary=summarize(stats),
    )


# ---- the CLI table ----------------------------------------------------------------------------


def format_ms(ms: int) -> str:
    s = round(ms / 1000)
    if s < 60:
        return f"{s}s" if s else "-"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m{s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m"


def render_table(report: TimeReport) -> str:
    """Rows are tickets, columns the phases that appear; `*` marks a phase that ran above the core count."""
    used = [s for s in report.phases if s.total_ms > 0]
    if not report.tickets:
        return "No merged tickets yet."
    head = ["Ticket", *[s.label + ("*" if s.high_load_tickets else "") for s in used], "Total"]
    rows = [[f"{t.repo}#{t.number}" if t.number is not None else t.repo,
             *[format_ms(t.phases.get(s.id, 0)) + ("*" if s.id in t.high_load else "") for s in used],
             format_ms(t.total_ms)] for t in report.tickets]
    rows.append(["Total", *[format_ms(s.total_ms) for s in used], format_ms(report.total_ms)])
    rows.append(["Median", *[format_ms(s.median_ms) for s in used], ""])
    rows.append(["Share", *[f"{round(s.share * 100)}%" for s in used], ""])
    widths = [max(len(r[i]) for r in [head, *rows]) for i in range(len(head))]
    lines = ["  ".join(c.ljust(widths[i]) if i == 0 else c.rjust(widths[i]) for i, c in enumerate(r)) for r in [head, *rows]]
    tp = report.throughput
    lines.append("")
    lines.append(f"Merged in the last {tp.days} days: {tp.merged} ({tp.per_hour:.2f}/hour, {tp.per_day:.1f}/day)")
    if report.summary:
        lines.append(report.summary)
    if any(s.high_load_tickets for s in used):
        lines.append("* ran while the load average was above the core count")
    return "\n".join(lines)
