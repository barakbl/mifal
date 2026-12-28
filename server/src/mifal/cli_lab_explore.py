"""`mifal lab show` for an Explore (#1464): the report, the drafts with their numbers or the reason they are only text, what the agent
asked for, how it ended and where its patch is. Pure: the dict of the API in, lines out. Everything the agent wrote goes through
`clean`, so a control character in it cannot reach the terminal."""

from __future__ import annotations

from typing import Any

from .cli_style import clean, one_line, style


def explore_lines(e: dict[str, Any], *, color: bool) -> list[str]:
    """The lines an Explore adds to `mifal lab show`; empty for a Trial. Nothing before it ended (or was stopped) with an outcome."""
    if e.get("mode") != "explore":
        return []
    out = e.get("result")
    if not isinstance(out, dict) or not out.get("report"):
        return ["  explore: no report yet" if e.get("state") in ("running", "paused") else "  explore: it left no report"]
    lines = [f"  how it ended: {clean(out.get('end_reason') or 'unknown')}", "  report:"]
    lines += [f"    {clean(ln)}" if ln.strip() else "" for ln in str(out["report"]).rstrip().splitlines()]
    drafts = out.get("drafts") or []
    lines.append(f"  drafts of Trials: {len(drafts) or 'none'}")
    for n, d in enumerate(drafts, 1):
        if d.get("ok"):
            made = f"draft Trial #{d['id']}" if d.get("id") else "ready to be a draft"
            lines.append(f"    {n}. {made}: {one_line(_question(d.get('text')), 80)}")
        else:
            lines.append(f"    {n}. kept as text, not a draft: {one_line(d.get('reason') or 'unknown reason', 160)}")
            lines += [f"       {clean(ln)}" for ln in str(d.get("text") or "").rstrip().splitlines()[:40]]
    needs = out.get("needs") or []
    lines.append("  it asked for (shown to you; nothing is granted by itself):" if needs else "  it asked for: nothing")
    lines += [f"    - {clean(x)}" for x in needs]
    patch = out.get("patch")
    if isinstance(patch, dict):
        lines.append(f"  patch: {patch.get('lines')} lines, saved at {clean(patch.get('path'))}; it is only shown and mifal never applies it (mifal lab show {e['id']} --patch prints it)")
    if out.get("numbers_not_found"):
        lines.append(style(f"  {out['numbers_not_found']} numbers in the report are marked: not found in the files", "yellow", color=color))
    if out.get("refused_calls"):
        lines.append(f"  tool calls it made outside the box, refused: {out['refused_calls']}")
    if out.get("left_out"):
        lines.append(f"  files left out of the results: {len(out['left_out'])}")
    return lines


def _question(text: Any) -> str:
    for line in str(text or "").splitlines():
        if line.startswith("question:"):
            return line.removeprefix("question:").strip().strip("'\"")
    return "(no question)"


def patch_lines(e: dict[str, Any]) -> list[str] | None:
    """The patch an Explore left, one line each; None when it left none."""
    text = e.get("patch_text")
    return None if not text else [clean(ln) for ln in str(text).splitlines()]
