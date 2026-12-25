"""Cut the brain notes out of a saved Planner prompt (#1461, docs/lab.md "Blocks").

The notes have headings of their own (`##`, `###`), so the end of the section cannot be found by the next heading alone. The section
is cut only between a **known closing text** (the last thing `brief.brain_section` or `brain_pack.render` writes for a Planner) and
a **known next heading** (a section `build_brief` can write after the brain). Anything else is "unsure", and the Lab does not use
that ticket. Pure: no files, no clock."""

from __future__ import annotations

import re

START = "## Brain briefing (what earlier runs learned about this repo)"
NO_NOTES = "no_notes"
UNSURE = "unsure"

#: the sentences that close a brain section for the Planner: the guidance of `brief._brain_guidance` (with and without note
#: folders, with and without search), the guidance of `brain_pack`, and the vault paragraph of a pack with no notes
_CLOSINGS = tuple(re.compile(p) for p in (
    r"Before asking the person a question, check the [^\n]{1,80} notes in the menu, and do not ask about anything a note answers\.",
    r"Search the brain before asking the person a question\.",
    r"Before asking the person a question, check the decisions and conventions above, and do not ask about anything a note answers\.",
    r"For example: `Read [^\n`]*/repos/[^\n`]*/gotchas/<name>\.md`\.",
    r"This repo's notes are in `repos/[^\n`]*/`, shared ones in `topics/`\.",
    r"This repo's notes are in `repos/[^\n`]*/`, shared ones in `topics/`\. Search it before grep:\n`[^\n]*`",
))

#: the titles of the `## ` sections that can follow the brain section of a Planner's prompt, from `brief.build_brief`
_NEXT_TITLES = (
    "Progress so far", "Research findings", "Requested changes", "Notes that match this failure", "Your previous review",
    "PR review feedback", "Sent back by the owner", "Work in flight", "From the umbrella inspector", "Feature toggle",
    "Smoke test of the removed toggle", "Cleanup", "Migration", "Agent-friendly", "Plan (from run", "Earlier decisions", "Decisions",
    "Open questions in the ticket", "API contract", "Current API and conventions", "Safety net", "Web access", "Flows this ticket wires",
    "Spec rule", "Layout rule", "Requirements to verify by screenshot", "Accepted by the owner", "Pictures you did not open",
    "Missing rows", "A stand-in can be replaced now", "CI tests failed", "Prod verify failed", "Merge conflict",
    "Your last round ended before its tests finished", "The issue changed during this run", "Comments (", "Your step", "Time limit",
)
_NEXT = re.compile(r"\n\n## (?:" + "|".join(re.escape(t) for t in _NEXT_TITLES) + r")")


def cut(prompt: str) -> tuple[str | None, str | None]:
    """`(prompt without the brain section, None)`, or `(None, reason)` with reason `no_notes` (the prompt has no brain section) or
    `unsure` (it has one, but its end cannot be found for sure)."""
    starts = [m.start() for m in re.finditer(r"(?m)^" + re.escape(START) + r"$", prompt)]
    if not starts:
        return None, NO_NOTES
    if len(starts) > 1:
        return None, UNSURE
    start = starts[0]
    ends: set[int] = set()
    for closing in _CLOSINGS:
        for m in closing.finditer(prompt, start):
            at = m.end()
            if _NEXT.match(prompt, at) or not prompt[at:].strip():
                ends.add(at)
    # a closing that is the head of a longer one (the vault paragraph, then the search line) counts once, at its longest
    if len(ends) != 1:
        return None, UNSURE
    end = ends.pop()
    before, after = prompt[:start].rstrip("\n"), prompt[end:].lstrip("\n")
    return (f"{before}\n\n{after}" if after else f"{before}\n"), None
