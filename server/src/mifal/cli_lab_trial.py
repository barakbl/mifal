"""`mifal lab show` for a Trial of the Planner (#1388): the estimate before it runs, the counts while it runs (never a result),
the result when it ended, and the limit of the measure, which always prints. `format_ticket` is `mifal lab show ID --ticket N`.
Pure: pairs of dicts from the API in, lines out."""

from __future__ import annotations

from typing import Any

from .cli_style import _usd, clean, one_line, style


def _num(v: Any, digits: int = 2) -> str:
    return "-" if v is None else f"{float(v):.{digits}f}"


def _signed(v: Any, unit: str = "") -> str:
    return "-" if v is None else f"{float(v):+.2f}{unit}"


#: the settings of a side that only travel with it (the text of instructions): `mifal lab show ID --instructions` prints them
HIDDEN = ("source", "ref", "text")


def instructions_of(data: dict[str, Any]) -> dict[str, Any] | None:
    """`{a: {label, source, text}, b: {...}}` of an experiment that changes the Planner's instructions, else None."""
    change = data.get("change")
    if not isinstance(change, dict) or change.get("field") != "planner_instructions":
        return None
    out: dict[str, Any] = {}
    for name in ("a", "b"):
        side = change.get(name) if isinstance(change.get(name), dict) else {}
        out[name] = {"label": str(side.get("instructions") or ""), "source": str(side.get("source") or ""), "text": str(side.get("text") or "")}
    return out


def format_instructions(texts: dict[str, Any], *, color: bool) -> list[str]:
    lines: list[str] = []
    for name in ("a", "b"):
        side = texts[name]
        lines.append(style(f"side {name.upper()}: {clean(side['label'])} ({clean(side['source'])})", bold=True, color=color))
        lines += ["", *side["text"].splitlines(), ""]
    return lines


def side_text(side: Any) -> str:
    """One side of the change in words: `opus, high effort` for `{model: opus, effort: high}`; a setting of the change's own
    (#1460) follows as `key value`, and a bare number or on/off is shown as it is."""
    if isinstance(side, dict):
        parts = [str(side["model"])] if side.get("model") else []
        if side.get("effort"):
            parts.append(f"{side['effort']} effort")
        parts += [f"{k.replace('_', ' ')} {v}" for k, v in side.items() if k not in ("model", "effort", *HIDDEN) and v is not None]
        return ", ".join(parts) or "default"
    return str(side)


def _unit(m: Any) -> str:
    """The unit of a measure as a suffix: nothing for a fraction (it shows as 0.00)."""
    unit = (m or {}).get("unit") if isinstance(m, dict) else None
    return "" if not unit or unit == "fraction" else f" {unit}"


def _lower(m: Any) -> bool:
    return isinstance(m, dict) and m.get("direction") == "lower"


def format_blocks(data: dict[str, Any], *, color: bool) -> list[str]:
    """`mifal lab blocks`: the steps, the changes and the measures of the catalog, with the id to write in a plan."""
    lines = [style("Steps (what is replayed)", bold=True, color=color)]
    for s in data.get("steps") or []:
        lines.append(f"  {s['id']}: {clean(s['name'])}. {clean(s['sentence'])}")
    lines += ["", style("Changes (what is different between side A and side B; one per experiment)", bold=True, color=color)]
    for c in data.get("changes") or []:
        more = f"; combines {', '.join(c['combines'])}" if c.get("combines") else ""
        lines.append(f"  {c['id']} ({c['step']}): {clean(c['name'])}. {clean(c['sentence'])} Type: {c['type'].replace('_', '/')}{more}.")
        if c.get("values"):
            shown = ", ".join(f"{v['value']} ({clean(v['label'])})" for v in c["values"])
            lines.append(f"    values: {shown}{'; other values are accepted too' if c.get('open') else ''}")
    lines += ["", style("Measures (what is counted)", bold=True, color=color)]
    for m in data.get("measures") or []:
        better = "lower is better" if m.get("direction") == "lower" else "higher is better"
        spread = f", usual spread {m['spread']:g}" if m.get("spread") is not None else ""
        lines.append(f"  {m['id']} ({m['step']}): {clean(m['name'])}. {clean(m['sentence'])} Unit: {m['unit']}, {better}{spread}.")
        lines.append(f"    does not say: {clean(m['limit_note'])}")
    return lines


def _block(text: str, indent: str = "      ") -> list[str]:
    """A text of the plan in full, newlines kept, each line indented. The server refused control characters, but the text of a record
    is cleaned again here: nothing of it may move the cursor."""
    out = []
    for line in str(text).rstrip("\n").split("\n"):
        out.append(indent + "".join(c if c == "\t" or c.isprintable() else "?" for c in line))
    return out


def own_plan_lines(e: dict[str, Any], label: str) -> list[str]:
    """The plan of a bring-your-own test (#1465) in full: who approves must be able to read what runs."""
    ch, own = e["change"], e["own"]
    cases = own.get("cases")
    shown = f"{cases['repeat']} runs of each command (case 1 to {cases['repeat']})" if isinstance(cases, dict) else f"{len(cases)} cases: {', '.join(clean(c) for c in cases)}"
    lines = [f"  {label}: {ch['field']}: two commands, each run once for each case, in the box, in a copy of the repo at {str(own.get('commit') or '(the commit is written when the draft is saved)')[:12]}",
             "    command A:", *_block(ch["a"]), "    command B:", *_block(ch["b"]),
             f"    score script (gets the output folder of one side of one case, prints one number: {clean(own.get('unit') or '')}, {'lower' if own.get('better') == 'lower' else 'higher'} is better):",
             *_block(own.get("score") or ""), f"    cases: {shown}", f"    time limit: {own.get('time_limit_s')} s for each command"]
    if own.get("checked"):
        lines.append(f"    tried by `mifal lab check` and not used: {', '.join(clean(c) for c in own['checked'])}")
    return lines


def format_check(d: dict[str, Any], *, color: bool) -> list[str]:
    """`mifal lab check`: both sides of one case, no verdict."""
    used = "this case is not used in the Trial" if d.get("excluded") else "an extra case: nothing is used up"
    lines = [style(f"checked case {clean(d['case'])}", 'blue', color=color) + f" (side {str(d.get('first', 'a')).upper()} ran first; {used}; no verdict is made)"]
    for name in ("a", "b"):
        s = d[name]
        score = "no score" if s.get("score") is None else f"score {s['score']:g}"
        lines += ["", style(f"side {name.upper()}: {score}", bold=True, color=color)
                  + f" · exit {s.get('exit_code') if s.get('exit_code') is not None else '-'} · {_num(s.get('seconds'), 3)} s"]
        if s.get("error"):
            lines.append(f"  error: {one_line(clean(s['error']), 300)}")
        for label in ("stdout", "stderr"):
            text = str(s.get(label) or "")
            if text.strip():
                body = text.rstrip("\n").split("\n")
                cut = body[-12:]
                lines.append(f"  {label}{' (the last 12 lines)' if len(body) > 12 else ''}:")
                lines += _block("\n".join(cut), "    ")
        lines.append(f"  files: {', '.join(clean(f) for f in s.get('files') or []) or '(none)'}")
    return lines


def format_case(t: dict[str, Any], *, color: bool) -> list[str]:
    """`mifal lab show ID --ticket N` of a bring-your-own test: both commands in one case."""
    lines = [style(f"case {clean(str(t.get('case') or t['ticket']))}", 'blue', color=color) + f" (#{t['ticket']}, side {str(t.get('first', 'a')).upper()} ran first)"]
    if t.get("left_out"):
        lines.append(f"  left out: {clean(t['left_out'])}")
    for name in ("a", "b"):
        s = t.get(name)
        lines.append("")
        if s is None:
            lines.append(style(f"side {name.upper()}: not run", bold=True, color=color))
            continue
        score = "no score" if s.get("score") is None else f"score {s['score']:g}"
        lines.append(style(f"side {name.upper()}: {score}", bold=True, color=color) + f" · exit {s.get('exit_code') if s.get('exit_code') is not None else '-'} · {_num(s.get('seconds'), 3)} s")
        if s.get("error"):
            lines.append(f"  error: {one_line(clean(s['error']), 300)}")
        for label in ("stdout", "stderr"):
            if str(s.get(label) or "").strip():
                lines += [f"  {label}:", *_block(str(s[label])[-1200:], "    ")]
    return lines


def _own_result_lines(e: dict[str, Any], *, color: bool) -> list[str]:
    r = e.get("result") if isinstance(e.get("result"), dict) else None
    measure = e.get("measure") if isinstance(e.get("measure"), dict) else None
    lines = []
    prog = e.get("progress")
    if isinstance(prog, dict) and e.get("state") in ("running", "paused"):
        out = f", {prog['left_out']} left out" if prog.get("left_out") else ""
        lines.append(f"  progress: {prog['counted']} of {prog['tickets']} cases counted{out}; no result is shown before a look")
    if measure is not None:
        lines.append(f"  main measure: score in {clean(measure.get('unit') or '')}, {'lower' if _lower(measure) else 'higher'} is better")
    if r is not None:
        unit = _unit(measure)
        lines.append(f"  verdict: {style(str(r.get('verdict')), bold=True, color=color)}: {clean(r.get('reason') or '')}")
        counts = r.get("counts") or {}
        if counts.get("text"):
            how = ": the side with the smaller number is the better one" if _lower(measure) else ""
            lines.append(f"  cases: {clean(counts['text'])} (better means side B{how})")
        if r.get("mean_difference") is not None:
            rng = f" (90% range {_signed(r.get('low'), unit)} to {_signed(r.get('high'), unit)})" if r.get("low") is not None else ""
            lines.append(f"  mean difference (B minus A): {_signed(r['mean_difference'], unit)}{rng}")
        for name in ("a", "b"):
            s = (r.get("sides") or {}).get(name) or {}
            if s:
                lines.append(f"  command {name.upper()}: mean score {_num(s.get('mean_measure'), 3)}{unit}; mean time {_num(s.get('mean_seconds'), 3)} s; {s.get('failed_tries', 0)} failed tries")
        for x in r.get("left_out") or []:
            lines.append(f"  left out: case #{x['ticket']}: {clean(x['reason'])}")
        if r.get("rows"):
            lines.append("  case                   A          B        B-A")
            lines += [f"  {one_line(clean(str(x.get('case') or x['ticket'])), 20):<20} {_num(x['a'], 3):>8} {_num(x['b'], 3):>10} {_signed(x['difference']):>10}" for x in r["rows"]]
    if e.get("limit_note"):
        lines.append(f"  limit: {clean(e['limit_note'])}")
    return lines


def trial_lines(e: dict[str, Any], *, color: bool) -> list[str]:
    """The lines a Planner Trial adds to `mifal lab show`; empty for any other experiment."""
    if e.get("mode") == "trial" and e.get("step") == "own":
        return _own_result_lines(e, color=color)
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
    measure = e.get("measure") if isinstance(e.get("measure"), dict) else None
    if measure is not None and (measure.get("unit") != "fraction" or _lower(measure)):  # a fraction that is higher-is-better needs no word
        lines.append(f"  main measure: {clean(measure.get('name') or measure['id'])} in {clean(measure.get('unit') or '')}, {'lower' if _lower(measure) else 'higher'} is better")
    if isinstance(result, dict):
        lines += _result_lines(result, color=color, measure=measure, sides=e.get("sides"))
    elif e.get("state") == "stopped":
        lines += _file_match_lines(e.get("file_match_check"))
    if e.get("limit_note"):
        lines.append(f"  limit: {clean(e['limit_note'])}")
    return lines


def _file_match_lines(check: Any) -> list[str]:
    """The file match of both sides, always next to the verdict of a cost, time or turns measure, with a sentence when the cheaper side was worse."""
    if not isinstance(check, dict):
        return []
    lines = [f"  file match: side A {_num(check.get('a'))}, side B {_num(check.get('b'))}"]
    if check.get("text"):
        lines.append(f"  watch out: {clean(check['text'])} A cheap bad plan is no win.")
    return lines


def _result_lines(r: dict[str, Any], *, color: bool, measure: dict[str, Any] | None = None, sides: Any = None) -> list[str]:
    unit = _unit(measure)
    lines = [f"  verdict: {style(str(r.get('verdict')), bold=True, color=color)}: {clean(r.get('reason') or '')}"]
    lines += _file_match_lines(r.get("file_match_check"))
    counts = r.get("counts") or {}
    if counts.get("text"):
        how = ": the side with the smaller number is the better one" if _lower(measure) else ""
        lines.append(f"  tickets: {clean(counts['text'])} (better means side B{how})")
    if r.get("mean_difference") is not None:
        rng = f" (90% range {_signed(r.get('low'), unit)} to {_signed(r.get('high'), unit)})" if r.get("low") is not None else ""
        lines.append(f"  mean difference (B minus A): {_signed(r['mean_difference'], unit)}{rng}")
    for name in ("a", "b"):
        s = (r.get("sides") or {}).get(name) or {}
        who = side_text((sides or {}).get(name) or {"model": s.get("model"), "effort": s.get("effort")})
        own = (
            f"{clean((measure or {}).get('name') or 'measure')} {_num(s.get('mean_measure'), 2)}{unit}; "
            if s.get("mean_measure") is not None else ""
        )
        lines.append(
            f"  side {name.upper()} ({clean(who)}): {own}cost {_usd(float(s.get('cost_usd') or 0))} in all, {_usd(float(s.get('mean_cost_usd') or 0))} a ticket; "
            f"{_num(s.get('mean_minutes'), 1)} minutes a ticket; file match {_num(s.get('mean_file_match'))}; "
            f"named {_num(s.get('mean_recall'))} of the merged files, {_num(s.get('mean_precision'))} of its files were changed; "
            f"{s.get('turns', 0)} turns, {s.get('questions', 0)} questions, {s.get('refused_calls', 0)} refused calls"
        )
    for x in r.get("left_out") or []:
        lines.append(f"  left out: ticket #{x['ticket']}: {clean(x['reason'])}")
    if r.get("rows"):
        lines.append("  ticket    A     B   B-A" + (f"   (in {unit.strip()}; lower is better)" if unit and _lower(measure) else f"   (in {unit.strip()})" if unit else ""))
        lines += [f"  #{x['ticket']:<7} {_num(x['a'])} {_num(x['b'])} {_signed(x['difference'])}" for x in r["rows"]]
    return lines


def format_ticket(t: dict[str, Any], *, color: bool, measure: dict[str, Any] | None = None) -> list[str]:
    """`mifal lab show ID --ticket N`: both plans of one ticket with their measures. `measure` names the main measure when it is not file match."""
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
        if s.get("value") is not None:
            lines.append(f"  {clean((measure or {}).get('name') or 'main measure')}: {_num(s['value'])}{_unit(measure)}")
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
