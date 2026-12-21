"""Colour and plain-text formatting for the board, triage and merged-tickets commands (docs/cli.md).

Colour follows https://no-color.org: off when `NO_COLOR` is set and non-empty, when `TERM=dumb` or when the stream is
not a terminal; `FORCE_COLOR` turns it on for a pipe (but never against `NO_COLOR`). The formatters are pure
(schema objects -> lines), so they are tested without a server.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Any, TextIO

_CODES = {"red": "31", "green": "32", "yellow": "33", "blue": "34", "magenta": "35", "cyan": "36", "gray": "90"}


def use_color(stream: TextIO | None = None, env: dict[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    if env.get("NO_COLOR"):
        return False
    if env.get("FORCE_COLOR"):
        return True
    if env.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty())


def style(text: str, fg: str | None = None, *, bold: bool = False, color: bool) -> str:
    """`text` wrapped in ANSI codes when `color`, else unchanged."""
    codes = ([_CODES[fg]] if fg else []) + (["1"] if bold else [])
    if not color or not codes:
        return text
    return f"\033[{';'.join(codes)}m{text}\033[0m"


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean(text: object) -> str:
    """Server text with control characters (ESC and friends) removed: issue titles are written by strangers."""
    return _CONTROL.sub("", str(text))


def one_line(text: str, limit: int = 70) -> str:
    flat = clean(" ".join(str(text).split()))
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def ago(stamp: str | datetime | None, now: datetime | None = None) -> str:
    """`3h ago` / `2d ago` for an ISO timestamp; `-` when missing or unreadable."""
    if stamp is None:
        return "-"
    try:
        when = stamp if isinstance(stamp, datetime) else datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        delta = (now or datetime.now(when.tzinfo)) - when
    except (ValueError, TypeError):
        return "-"
    secs = max(int(delta.total_seconds()), 0)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if secs >= size:
            return f"{secs // size}{unit} ago"
    return "just now"


def duration(ms: int | None) -> str:
    secs = int((ms or 0) / 1000)
    hours, rest = divmod(secs, 3600)
    mins = rest // 60
    if hours:
        return f"{hours}h{mins:02d}m"
    return f"{mins}m" if mins else f"{secs}s"


_COLUMN_COLOR = {"backlog": "gray", "ready": "cyan", "done": "green", "verified": "green", "failed": "red", "review": "yellow"}


def column_color(kind: str) -> str | None:
    return _COLUMN_COLOR.get(kind)


def format_workflows(workflows: list[dict[str, Any]], *, color: bool) -> list[str]:
    """`mifal board list`: one line per workflow with its card counts."""
    if not workflows:
        return ["No workflows."]
    lines = []
    for w in workflows:
        meta, counts = w["meta"], w.get("counts") or {}
        active = meta.get("active_version")
        tag = style(f"v{active}", "green", color=color) if active else style("inactive", "gray", color=color)
        extra = ", ".join(f"{k} {v}" for k, v in counts.items() if isinstance(v, int) and not isinstance(v, bool) and v)
        lines.append(f"{style(meta['id'], bold=True, color=color)}  {tag}  {one_line(meta.get('name', ''), 40)}" + (f"  ({extra})" if extra else ""))
    return lines


def format_board(board: dict[str, Any], *, color: bool, column: str | None = None) -> list[str]:
    """`mifal board show`: each column (title, count) with its cards `#n title`."""
    cards: dict[str, list[dict[str, Any]]] = {}
    for card in board.get("cards") or []:
        cards.setdefault(card["column"], []).append(card)
    lines: list[str] = []
    for col in board.get("columns") or []:
        if column and column.lower() not in (col["id"].lower(), col["title"].lower()):
            continue
        mine = cards.get(col["id"], [])
        head = f"{col['title']} ({len(mine)})"
        lines.append(style(head, column_color(col["kind"]), bold=True, color=color))
        for card in mine:
            run = card.get("run") or {}
            note = style(f"  [{run['status']}]", "gray", color=color) if run.get("status") else ""
            lines.append(f"  {style('#' + str(card['number']), 'blue', color=color)} {one_line(card['title'])}{note}")
            if card.get("merge_state") == "needs_review" and card.get("merge_detail"):
                lines.append(style(f"      {one_line(card['merge_detail'], 100)}", "gray", color=color))
        if not mine:
            lines.append(style("  (empty)", "gray", color=color))
    return lines or [f"No column matches {column!r}."]


def format_triage(listing: dict[str, Any], *, color: bool, recent: bool = False, show_repo: bool = False) -> list[str]:
    """`mifal triage list`: untriaged tickets with the stored suggestion, or (`recent`) the recently triaged ones."""
    lines: list[str] = []

    def where_from(row: dict[str, Any]) -> str:
        return "  " + style(clean(row.get("repo") or "-"), "gray", color=color) if show_repo else ""

    if recent:
        for r in listing.get("recent") or []:
            where = f"{r.get('board') or '-'} / {r.get('priority') or '-'}"
            undo = style("undo", "yellow", color=color) if r.get("undo_available") else ""
            lines.append(f"{style('#' + str(r['number']), 'blue', color=color)} {one_line(r['title'], 50)}  {where}  {ago(r.get('triaged_at'))} {undo}".rstrip() + where_from(r))
        return lines or ["Nothing triaged recently."]
    for t in listing.get("items") or []:
        sug = t.get("suggestion")
        hint = style(f"-> {sug['board']} ({round(sug['confidence'] * 100)}%)", "green", color=color) if sug else style("no suggestion", "gray", color=color)
        lines.append(f"{style('#' + str(t['number']), 'blue', color=color)} {one_line(t['title'], 50)}  {hint}  {ago(t.get('arrived_at'))}{where_from(t)}")
    return lines or ["Nothing to triage."]


def format_challenges(rows: list[dict[str, Any]], *, color: bool) -> list[str]:
    """`mifal challenger list`: one line per challenge, newest first."""
    lines = []
    for c in rows:
        state = style(c["state"], "yellow" if c["state"] == "your_call" else "gray", color=color)
        lines.append(f"{style('#' + str(c['id']), 'blue', color=color)} {c['kind']:<4} {c['target']:<6} {state:<9} {one_line(c['title'], 60)}  {ago(c.get('created_at'))}")
        lines.extend(_effect_lines(c.get("effect")))
    return lines or ["No challenges."]


def _effect_lines(eff: dict[str, Any] | None) -> list[str]:
    """The expected effect of an applied change (#1219): what should improve, by when, and where it stands."""
    if not eff:
        return []
    line = f"  expected: {clean(eff.get('text'))} - {eff.get('status')}, due {str(eff.get('due_at') or '')[:10]}"
    if eff.get("result") is not None and eff.get("baseline") is not None:
        line += f" ({eff['baseline']:g} -> {eff['result']:g})"
    return [line]


def format_challenge(c: dict[str, Any], *, color: bool) -> list[str]:
    """`mifal challenger show`: the challenge, its evidence and its events."""
    lines = [
        f"{style('#' + str(c['id']), 'blue', color=color)} {style(clean(c['title']), bold=True, color=color)}",
        f"  {c['kind']} · {c['target']} · {c['state']}" + (f" ({c['outcome']})" if c.get("outcome") else "") + f" · evidence level {c.get('evidence_level', 1)}",
    ]
    plain = c.get("plain") or {}
    for label, key in (("in short", "summary"), ("what you get", "gain"), ("the risk", "risk")):  # #1281
        if plain.get(key):
            lines.append(f"  {label}: {one_line(plain[key], 240)}")
    est = c.get("cost_estimate") or {}  # #1289: a typical cost, not this card's and not the cost chip
    if est.get("text") or est.get("summary"):
        lines.append(f"  cost estimate: {one_line(est.get('text') or est.get('summary'), 240)}")
    if c.get("trade"):  # #1288: the cost, never the gain
        lines.append(f"  what it costs: {one_line(c['trade'], 240)}")
    if c.get("claim"):
        lines.append(f"  claim: {one_line(c['claim'], 200)}")
    for e in c.get("evidence") or []:
        lines.append(f"  evidence: {e.get('type')} {clean(e.get('ref'))}" + (f" - {one_line(e['fact'], 100)}" if e.get("fact") else ""))
    lines.extend(_effect_lines(c.get("effect")))
    if c.get("proposal_kind") not in (None, "none"):
        lines.append(f"  proposal ({c['proposal_kind']}): {one_line(c.get('proposal_text', ''), 200)}")
    if c.get("action"):  # #1276: an own action carries the action and the note as fields
        lines.append(f"  action: {clean(c['action'])} {clean(c.get('action_note'))}".rstrip())
    for r in c.get("requests") or []:  # #1264: what the look asked the owner for (the whole URL, never shortened)
        what = clean(r.get("url", "")) if r.get("kind") == "web_page" else f"${float(r.get('amount_usd') or 0):.2f} more budget"
        lines.append(f"  request {r['id']} ({r['state']}): {what} - {one_line(r.get('why', ''), 100)}")
    for ev in c.get("events") or []:
        move = f" {ev['from_state']} -> {ev['to_state']}" if ev.get("to_state") else ""
        why = f": {one_line(ev['why'], 80)}" if ev.get("why") else ""
        lines.append(f"  {ago(ev.get('at')):<8} {ev['kind']}{move} by {clean(ev['who'])}{why}")
    return lines


def format_merged(report: dict[str, Any], *, color: bool) -> list[str]:
    """`mifal merged`: the latest merged tickets, newest first."""
    lines = []
    for t in report.get("tickets") or []:
        pr = f"PR #{t['pr']}" if t.get("pr") else "no PR"
        num = f"#{t['number']}" if t.get("number") is not None else "-"
        lines.append(
            f"{style(num, 'blue', color=color)} {one_line(t.get('title', ''), 50)}  {style(pr, 'green', color=color)}  "
            f"{ago(t.get('merged_at'))}  {style(duration(t.get('total_ms')), 'gray', color=color)}  {style(clean(t.get('repo', '')), 'gray', color=color)}"
        )
    return lines or ["No merged tickets yet."]
