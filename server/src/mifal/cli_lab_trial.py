"""`mifal lab show` for a Trial of the Planner (#1388): the estimate before it runs, the counts while it runs (never a result),
the result when it ended, and the limit of the measure, which always prints. `format_ticket` is `mifal lab show ID --ticket N`.
Pure: pairs of dicts from the API in, lines out."""

from __future__ import annotations

from typing import Any

from .cli_style import _usd, clean, one_line, style


def _num(v: Any, digits: int = 2) -> str:
    return "-" if v is None else f"{float(v):.{digits}f}"


def _signed(v: Any) -> str:
    return "-" if v is None else f"{float(v):+.2f}"


def side_text(side: Any) -> str:
    """One side of the change in words: `opus, high effort` for `{model: opus, effort: high}`."""
    if isinstance(side, dict):
        parts = [str(side["model"])] if side.get("model") else []
        if side.get("effort"):
            parts.append(f"{side['effort']} effort")
        return ", ".join(parts) or "default"
    return str(side)


def trial_lines(e: dict[str, Any], *, color: bool) -> list[str]:
    """The lines a Planner Trial adds to `mifal lab show`; empty for any other experiment."""
    if e.get("mode") != "trial" or e.get("step") != "planner":
        return []
    lines: list[str] = []
    if e.get("self_check"):
        lines.append("  self-check: both sides are the same Planner, so it should end with \"no difference seen\"; it is not counted among the Trials")
    est = e.get("estimate")
    if isinstance(est, dict):
        lines.append(f"  estimate: {clean(est.get('text') or '')}")
        for name in ("a", "b"):
            side = (est.get("sides") or {}).get(name) or {}
            usd = "unknown" if side.get("usd") is None else f"{_usd(side['usd'])} a ticket"
            minutes = "" if side.get("minutes") is None else f", {side['minutes']:g} minutes"
            lines.append(f"    side {name.upper()}: {usd}{minutes} ({str(side.get('basis') or 'none').replace('_', ' ')}, {side.get('samples', 0)} past steps)")
    prog = e.get("progress")
    if isinstance(prog, dict) and e.get("state") in ("running", "paused"):
        out = f", {prog['left_out']} left out" if prog.get("left_out") else ""
        lines.append(f"  progress: {prog['counted']} of {prog['tickets']} tickets counted{out}; no result is shown before a look")
    result = e.get("result")
    if isinstance(result, dict):
        lines += _result_lines(result, color=color)
    if e.get("limit_note"):
        lines.append(f"  limit: {clean(e['limit_note'])}")
    return lines


def _result_lines(r: dict[str, Any], *, color: bool) -> list[str]:
    lines = [f"  verdict: {style(str(r.get('verdict')), bold=True, color=color)}: {clean(r.get('reason') or '')}"]
    counts = r.get("counts") or {}
    if counts.get("text"):
        lines.append(f"  tickets: {clean(counts['text'])} (better means side B)")
    if r.get("mean_difference") is not None:
        rng = f" (90% range {_signed(r.get('low'))} to {_signed(r.get('high'))})" if r.get("low") is not None else ""
        lines.append(f"  mean difference (B minus A): {_signed(r['mean_difference'])}{rng}")
    for name in ("a", "b"):
        s = (r.get("sides") or {}).get(name) or {}
        who = side_text({"model": s.get("model"), "effort": s.get("effort")})
        lines.append(
            f"  side {name.upper()} ({clean(who)}): cost {_usd(float(s.get('cost_usd') or 0))} in all, {_usd(float(s.get('mean_cost_usd') or 0))} a ticket; "
            f"{_num(s.get('mean_minutes'), 1)} minutes a ticket; file match {_num(s.get('mean_file_match'))}; "
            f"named {_num(s.get('mean_recall'))} of the merged files, {_num(s.get('mean_precision'))} of its files were changed; "
            f"{s.get('turns', 0)} turns, {s.get('questions', 0)} questions, {s.get('refused_calls', 0)} refused calls"
        )
    for x in r.get("left_out") or []:
        lines.append(f"  left out: ticket #{x['ticket']}: {clean(x['reason'])}")
    if r.get("rows"):
        lines.append("  ticket    A     B   B-A")
        lines += [f"  #{x['ticket']:<7} {_num(x['a'])} {_num(x['b'])} {_signed(x['difference'])}" for x in r["rows"]]
    return lines


def format_ticket(t: dict[str, Any], *, color: bool) -> list[str]:
    """`mifal lab show ID --ticket N`: both plans of one ticket with their measures."""
    lines = [style(f"ticket #{t['ticket']}", 'blue', color=color) + f" (side {str(t.get('first', 'a')).upper()} ran first)"]
    if t.get("left_out"):
        lines.append(f"  left out: {clean(t['left_out'])}")
    lines.append(f"  merged code files: {', '.join(clean(f) for f in t.get('merged_files') or []) or '-'}")
    for name in ("a", "b"):
        s = t.get(name)
        lines.append("")
        if s is None:
            lines.append(style(f"side {name.upper()}: not run", bold=True, color=color))
            continue
        lines.append(style(f"side {name.upper()}: {clean(side_text(s))}", bold=True, color=color))
        if s.get("error"):
            lines.append(f"  no plan: {one_line(clean(s['error']), 200)}")
            continue
        lines.append(
            f"  file match {_num(s.get('file_match'))} · named {_num(s.get('recall'))} of the merged files · "
            f"{_num(s.get('precision'))} of its files were changed · {_usd(float(s.get('cost_usd') or 0))} · {_num(s.get('minutes'), 1)} minutes · "
            f"{s.get('turns') if s.get('turns') is not None else '-'} turns · {s.get('questions', 0)} questions · "
            f"{s.get('refused_calls') if s.get('refused_calls') is not None else '-'} refused calls"
        )
        lines.append(f"  files: {', '.join(clean(f) for f in s.get('files') or []) or '(none)'}")
        lines.append("")
        lines += [f"  {ln}" for ln in (s.get("plan_md") or "").splitlines()]
    return lines
