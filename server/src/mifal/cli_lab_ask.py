"""`mifal lab ask` (#1462): the answer of the Lab to a question in plain words, as lines. Pure: the API's answer in, lines out.
Every number and sentence comes from the server (`lab_ask`, `lab_before`), so the page and the CLI say the same."""

from __future__ import annotations

from typing import Any

from .cli_lab_trial import side_text
from .cli_style import _usd, clean, style

_PARTS = (
    ("blocks", "The one change"), ("h1", "What you expect (H1)"), ("h0", "If the change does nothing (H0)"),
    ("min_difference", "Smallest difference worth having"), ("tickets", "Tickets"), ("budget", "Budget"),
)


def _plan_lines(r: dict[str, Any], *, color: bool) -> list[str]:
    plan, sides, why = r["plan"], r.get("sides") or {}, r.get("why") or {}
    change = plan["change"]
    values = {
        "blocks": f"{change['field']}: A {side_text(sides.get('a') or change['a'])}, B {side_text(sides.get('b') or change['b'])}",
        "h1": clean(plan["h1"]), "h0": clean(plan["h0"]),
        "min_difference": f"{plan['min_difference']:g} on {plan['main_measure']}" if plan.get("min_difference") else "none chosen",
        "tickets": str(plan["tickets"]), "budget": _usd(plan["budget_usd"]),
    }
    lines = [f"  {style('Question', bold=True, color=color)}: {clean(plan['question'])}"]
    for key, label in _PARTS:
        lines.append(f"  {style(label, bold=True, color=color)}: {values[key]}")
        if why.get(key):
            lines.append(f"    why: {clean(why[key])}")
    return lines


def _before_lines(before: dict[str, Any] | None, *, color: bool) -> list[str]:
    if not before:
        return []
    est = before.get("estimate") or {}
    out = ["", style("Before you send it for approval", bold=True, color=color)]
    out.append(f"  It costs: {clean(est['text']) if est.get('text') else 'not known'}. It may spend at most {_usd(before['budget_usd'])}.")
    out.append(f"  Chance of finding it: {clean(before['power_text'])}")
    out.append(f"  Trials so far: {clean(before['trials_text'])}")
    earlier = before.get("earlier")
    out.append(f"  Tested before: {clean(earlier['text'])}" if earlier else "  Tested before: no earlier experiment with the same blocks.")
    return out


def format_ask(ask: dict[str, Any], saved: dict[str, Any] | None, page: str, *, color: bool) -> list[str]:
    """The lines of a question that ended with an answer. `page` is the Lab page that opens this very answer (it lasts until mifal restarts)."""
    r = ask["result"]
    lines = [style(f"Question: {clean(ask['question'])}", bold=True, color=color), ""]
    if r["answer"] == "cannot_test":
        lines += [style("This cannot be tested.", bold=True, color=color), f"  {clean(r['reason'])}", f"  {clean(r['explore_note'])}"]
    else:
        if r["answer"] == "missing_block":
            m, t = r["missing"], r["ticket"]
            lines += [style("Not with today's blocks.", bold=True, color=color), f"  Missing block: {clean(m['block'])}", f"    why: {clean(m['why'])}", "",
                      style("The nearest test that is possible today", bold=True, color=color)]
        else:
            lines.append(style("A draft of a Trial (nothing is saved yet)", bold=True, color=color))
        lines += _plan_lines(r, color=color)
        lines += _before_lines(r.get("before"), color=color)
        lines += [f"  warning: {clean(w)}" for w in r.get("warnings") or []]
        if r["answer"] == "missing_block":
            lines += ["", style("Ticket for the missing block (not opened)", bold=True, color=color), f"  title: {clean(t['title'])}"]
            lines += [f"  {line}" for line in t["body"].splitlines()]
    lines += ["", f"This question cost ${ask['cost_usd']:.2f} of at most ${ask['max_usd']:.2f}. It counts in no experiment's budget."]
    if saved is not None:
        lines.append(f"Saved as draft #{saved['id']}. next: mifal lab show {saved['id']}, then mifal lab edit {saved['id']} --submit")
    elif r["answer"] == "cannot_test":
        lines.append("next: ask something that can be repeated and counted, or mifal lab blocks")
    else:
        lines.append(f"next: open {page} to fill in this plan, or save it from there. Asking again costs again and may draft differently; --save works only when it is given with the question.")
    return lines
