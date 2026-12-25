"""The ticket text of a rule's card (#1447, docs/challenger.md "The proposal fits the cause"): code only, no model.

R3 keeps "tune the reviewer". R4 proposes to find out why the fix was partial and names each finding with both rounds. R5
counts blocking and should-fix findings and lists the ones still open. A ticket lists every run of the card (at most 10, then
"and N more"), and `refresh` writes the text again from all the cases of a card, so a card that joined more runs, or lost
some in a check, always says what its cases say. Nothing here calls a model."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .. import challenges
from ..db import ChallengeCaseRow, ChallengeRow, FindingRow
from . import challenger_proposals as proposals

log = logging.getLogger("mifal.challenger_tickets")

SERIOUS = ("blocking", "should_fix")
FINDINGS_MAX = 10  # findings listed under one run, then "and N more"
SUMMARY_MAX = 160
KINDS = ("R3", "R4", "R5")
RUN_ONLY = ("R6", "B1")  # their text keeps its words: only the `Runs:` section follows the cases
_AT = re.compile(r"(?<![\w])@(?=[\w-])")
DELIVERY_NOTE = "mifal delivers with should-fix findings when the review rounds are used up."


@dataclass
class Entry:
    """One run of a card: its findings (rows of the rule's kind) and, when there are no rows, the count from the scorecard."""

    ref: str
    rows: list[FindingRow] = field(default_factory=list)
    count: int = 0

    @property
    def n(self) -> int:
        return len(self.rows) or self.count


def selected(kind: str, reviewer: str, rows: list[FindingRow]) -> list[FindingRow]:
    """The findings of one run that the rule `kind` is about, for `reviewer`."""
    mine = [f for f in rows if (f.reviewer or f.node_id) == reviewer and f.severity in SERIOUS]
    if kind == "R3":
        rounds: dict[tuple[str, int], list[FindingRow]] = {}
        for f in mine:
            rounds.setdefault((f.node_id, f.round), []).append(f)
        return [f for fs in rounds.values() if all(f.outcome == "not_confirmed" for f in fs) for f in fs]
    outcome = "raised_again" if kind == "R4" else "open_at_delivery"
    return [f for f in mine if f.outcome == outcome]


def _one_line(text: str) -> str:
    one = _AT.sub("@\u200b", " ".join((text or "").split()))
    return one if len(one) <= SUMMARY_MAX else one[: SUMMARY_MAX - 1].rstrip() + "…"


def _finding_line(kind: str, f: FindingRow) -> str:
    where = (f.file or "no file") + (f":{f.line}" if f.file and f.line else "")
    again = f" (raised in round {f.round} and again in round {f.round + 1})" if kind == "R4" else ""
    return f"{f.severity.replace('_', '-')} {where}{again}: {_one_line(f.summary)}"


def _item(kind: str, e: Entry) -> str:
    if not e.rows:
        return f"{e.ref} ({e.count} finding{'s' if e.count != 1 else ''})" if e.count else e.ref
    rows = sorted(e.rows, key=lambda f: (f.severity != "blocking", f.round, f.ordinal))
    lines = [f"  - {_finding_line(kind, f)}" for f in rows[:FINDINGS_MAX]]
    if len(rows) > FINDINGS_MAX:
        lines.append(f"  - and {len(rows) - FINDINGS_MAX} more")
    return "\n".join([e.ref, *lines])


def _split(entries: list[Entry]) -> str:
    """` : 2 blocking, 10 should-fix` when every run has its finding rows, else ``."""
    if not entries or any(not e.rows for e in entries):
        return ""
    rows = [f for e in entries for f in e.rows]
    return f": {sum(f.severity == 'blocking' for f in rows)} blocking, {sum(f.severity == 'should_fix' for f in rows)} should-fix"


def build(kind: str, reviewer: str, entries: list[Entry]) -> tuple[str, str]:
    """(claim, ticket text) of an R3, R4 or R5 card over `entries` (its runs, oldest first)."""
    n, total = len(entries), sum(e.n for e in entries)
    one = entries[0].ref if n == 1 else ""
    items = [_item(kind, e) for e in entries]
    if kind == "R3":
        claim = (f"Every serious finding of a {reviewer} round in run {one} ended not confirmed." if one
                 else f"Every serious finding of a {reviewer} round ended not confirmed, in {n} runs.")
        text = proposals.ticket_draft_text(
            f"Tune the reviewer {reviewer}", f"{claim} Look at the agent file of {reviewer} in .mifal/agents/.", items,
            "the reviewer's instructions no longer raise findings that end not confirmed.")
    elif kind == "R4":
        claim = (f"{total} serious finding(s) of {reviewer} in run {one} were raised again after a fix round." if one
                 else f"{total} serious finding(s) of {reviewer} were raised again after a fix round, in {n} runs.")
        text = proposals.ticket_draft_text(
            f"Find out why the fix was partial ({reviewer})",
            f"{claim} Read each finding and the Coder's fix between the two rounds, and find out why the fix did not hold.",
            items, "each finding below is fixed for good, or it is shown that the reviewer only repeated itself.")
    elif kind == "R5":
        split = _split(entries)
        claim = (f"Run {one} was delivered with {total} serious finding(s) of {reviewer} still open{split}." if one
                 else f"{n} runs were delivered with {total} serious finding(s) of {reviewer} still open{split}.")
        text = proposals.ticket_draft_text(
            f"Close the findings {reviewer} left open at delivery", f"{claim} {DELIVERY_NOTE}", items,
            "each finding below is fixed, or the ticket says why it stays.")
    else:
        raise ValueError(f"no ticket text for {kind}")
    return claim, text


def _stored_count(s: Session, kind: str, reviewer: str, ref: str) -> int:
    from ..db import ScorecardRow

    ticket, _, seq = ref.partition("/")
    if not seq.isdigit() or kind == "R3":
        return 0
    row = s.exec(select(ScorecardRow).where(ScorecardRow.ticket == ticket, ScorecardRow.seq == int(seq))).first()
    if row is None:
        return 0
    try:
        found = (json.loads(row.data_json).get("review") or {}).get("serious_findings") or {}
        return int((found.get(reviewer) or {}).get("raised_again" if kind == "R4" else "open_at_delivery") or 0)
    except (ValueError, TypeError, AttributeError):
        return 0


def entry_of(s: Session, kind: str, reviewer: str, ref: str) -> Entry:
    ticket, _, seq = ref.partition("/")
    rows: list[FindingRow] = []
    if seq.isdigit():
        rows = list(s.exec(select(FindingRow).where(FindingRow.run_ticket == ticket, FindingRow.run_seq == int(seq))).all())
    mine = selected(kind, reviewer, rows)
    return Entry(ref, mine, 0 if mine else _stored_count(s, kind, reviewer, ref))


def _refs(cases: list[ChallengeCaseRow]) -> list[str]:
    out: list[str] = []
    for c in cases:
        r = c.run_ref
        if r and "/" in r and not r.startswith(("note:", "week:", "measure:")) and r not in out:
            out.append(r)
    return out


def refresh(engine: Engine, challenge_id: int) -> bool:
    """Write the ticket text (and the claim of R3, R4, R5) of an unanswered rule card again from all its cases. Writes only
    when it differs: no event, no new `updated_at`. True when it wrote."""
    with challenges._LOCK, Session(engine) as s:  # noqa: SLF001 - one writer of cards at a time
        row = s.get(ChallengeRow, challenge_id)
        if row is None or row.proposal_kind != "ticket_draft":
            return False
        if not challenges._recheckable(s, row):  # noqa: SLF001
            return False
        cases = list(s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.challenge_id == challenge_id)
                            .order_by(col(ChallengeCaseRow.id))).all())
        refs = _refs(cases)
        claim, text = row.claim, row.proposal_text
        if row.kind in KINDS:
            if not refs:
                return False
            claim, text = build(row.kind, row.subject, [entry_of(s, row.kind, row.subject, r) for r in refs])
        elif refs and row.kind in RUN_ONLY:
            text = proposals.with_runs(text, refs)
        if proposals.RULE_LINE not in text:  # a card made before the line existed
            text = f"{text.rstrip()}\n\n{proposals.RULE_LINE}"
        if (claim, text) == (row.claim, row.proposal_text):
            return False
        row.claim, row.proposal_text = claim, text
        s.add(row)
        s.commit()
        return True
