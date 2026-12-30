"""The open remarks of an autonomous umbrella's result (docs/autonomous-umbrella.md, "The gate and the result", #1567).

The should-fix findings of the newest finished `review` run of the final PR are read when the result is asked for (reading only):
the same remark from several reviewers is one row, and the owner can send chosen rows back as one fix ticket. The nice-to-have
findings are only counted."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from ..challenger_texts import shorten
from ..schemas import Finding
from . import umbrella_gate
from .finding_merge import same_problem
from .finding_outcomes import _norm_file, normalise

BODY_MAX = 9000  # a Coder's brief cuts a ticket at 12 KB (brief._ISSUE_BODY_CAP)
TITLE_MAX = 240


def latest_review(rt: Any, number: int, pr: int) -> int | None:
    """The newest `review` run of the final PR that ended well, or None."""
    seqs = [r.seq for r in rt.index.list(ticket=str(number), limit=50)
            if r.kind == "review" and r.pr is not None and r.pr.number == pr and r.status == "succeeded"]
    return max(seqs) if seqs else None


def _same(a: Finding, b: Finding) -> bool:
    fa, fb = _norm_file(a.file), _norm_file(b.file)
    if fa and fa == fb and a.line is not None and a.line == b.line:
        return True
    na = normalise(a.summary)
    if na and na == normalise(b.summary):
        return True
    return same_problem(a, b)


def _groups(items: list[tuple[str, Finding]]) -> list[list[tuple[str, Finding]]]:
    """The findings joined where two are the same problem; a later finding that connects two groups joins them."""
    parent = list(range(len(items)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        for j in range(i):
            if _same(items[i][1], items[j][1]):
                parent[root(i)] = root(j)
    out: dict[int, list[tuple[str, Finding]]] = {}
    for i, item in enumerate(items):
        out.setdefault(root(i), []).append(item)
    return sorted(out.values(), key=lambda g: items.index(g[0]))


def _place(f: Finding) -> str:
    file = (f.file or "").strip()
    return f"{file}:{f.line}" if file and f.line is not None else file


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v for v in values if v))


def _remark(group: list[tuple[str, Finding]]) -> dict[str, Any]:
    first = group[0][1]
    summary = first.summary.strip()
    text = shorten(summary)
    key = hashlib.sha1(f"{summary}|{first.file}|{first.line}".encode()).hexdigest()[:8]
    detail: list[str] = []
    if text != " ".join(summary.split()):
        detail.append(summary)
    for name, f in group[1:]:
        if normalise(f.summary) != normalise(first.summary) and f.summary.strip() not in detail:
            detail.append(f"{name}: {f.summary.strip()}")
    return {
        "id": f"remark:{key}", "text": text, "places": _unique([_place(f) for _n, f in group]),
        "reviewers": _unique([n for n, _f in group]), "detail": "\n\n".join(detail),
        "fix": "\n\n".join(_unique([(f.fix or "").strip() for _n, f in group])),
    }


def read(rt: Any, number: int, pr: int | None) -> tuple[list[dict[str, Any]], int, int | None]:
    """(the open remarks, how many nice-to-have ones, the review run they come from)."""
    if not pr:
        return [], 0, None
    seq = latest_review(rt, number, int(pr))
    if seq is None:
        return [], 0, None
    items: list[tuple[str, Finding]] = []
    for step, raw in umbrella_gate.review_findings(rt, number, seq):
        try:
            items.append((step.node_name, Finding.model_validate(raw)))
        except ValidationError:
            continue
    blocking = [f for _n, f in items if f.severity == "blocking"]

    def shown_above(f: Finding) -> bool:  # the same words as a blocking finding: it is under "Other problems"
        return any(normalise(f.summary) == normalise(b.summary) or same_problem(f, b) for b in blocking)

    rest = [(n, f) for n, f in items if f.severity != "blocking" and not shown_above(f)]
    remarks: list[dict[str, Any]] = []
    nice = 0
    for group in _groups(rest):
        severities = {f.severity for _n, f in group}
        if "should_fix" in severities:
            remarks.append(_remark(sorted(group, key=lambda x: x[1].severity != "should_fix")))
        else:
            nice += 1
    return remarks, nice, seq


def _cut(text: str, room: int) -> str:
    return text if len(text) <= room else text[: max(room - 1, 0)].rstrip() + "…"


def group_of(remarks: list[dict[str, Any]], i: int) -> dict[str, Any]:
    """One plan group (a fix ticket) that holds the chosen remarks, under `BODY_MAX` characters."""
    title = f"Gate: {remarks[0]['text']}" if len(remarks) == 1 else f"Gate: {len(remarks)} remarks of the reviewers"
    share = max(BODY_MAX // max(len(remarks), 1), 200)
    parts: list[str] = []
    for r in remarks:
        lines = f"File: {', '.join(r['places']) or 'not named'}\nSaid by: {', '.join(r['reviewers'])}"
        room_text = share - len(lines) - len("### \n\n") - 2
        head = f"### {_cut(r['text'], min(400, max(room_text, 20)))}\n\n{lines}"
        rest = [f"{label}\n{r[key]}" for label, key in (("Suggested fix:", "fix"), ("More:", "detail")) if r[key]]
        room = share - len(head) - 2
        body = ""
        for block in rest:
            if room - len(body) > 40:
                body += "\n\n" + _cut(block, room - len(body) - 2)
        parts.append(head + body)
    return {"i": i, "title": title[:TITLE_MAX], "body": "\n\n".join(parts)[:BODY_MAX], "keys": [], "promises": []}


def last_check(rt: Any, number: int, gate: dict[str, Any], pr: int | None) -> dict[str, Any] | None:
    """{usd, minutes} of the last round's final check, or None when neither is known (a row from before has no `last_check`)."""
    last = gate.get("last_check") if isinstance(gate.get("last_check"), dict) else None
    runs = {r.seq: r for r in rt.index.list(ticket=str(number), limit=50) if r.kind == "review"}
    seq = last.get("review_seq") if last else None
    if seq is None and not last and pr:
        seq = latest_review(rt, number, int(pr))
    usd = runs[int(seq)].cost_usd if seq is not None and int(seq) in runs else None
    minutes = None
    if last and last.get("began") and last.get("at"):
        try:
            secs = (datetime.fromisoformat(str(last["at"])) - datetime.fromisoformat(str(last["began"]))).total_seconds()
            minutes = max(1, round(secs / 60))
        except ValueError:
            minutes = None
    usd = usd if usd else None
    return None if usd is None and minutes is None else {"usd": usd, "minutes": minutes}
