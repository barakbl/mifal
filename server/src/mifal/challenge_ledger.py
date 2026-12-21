"""The Challenger's rows in the `suggestions` ledger (#1219): role `challenger`, one row per challenge
(`problem_key` = `challenge:<id>`). The manager's scoreboard code serves them; its own scoreboard stays on role
`manager`. Writers take the open session, so a row moves with the state change it records. No FastAPI, no clock."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, select

from .db import ChallengeRow, SuggestionRow

ROLE = "challenger"
MINUTES_PER_DAY = 1440
#: challenge outcome -> ledger outcome (the ledger's words: pending | worked | failed | undone | dismissed | expired)
SETTLE = {"worked": "worked", "did_not_work": "failed", "dismissed": "dismissed", "not_proven": "expired"}


def key_of(challenge_id: int | None) -> str:
    return f"challenge:{challenge_id}"


def row_of(s: Session, challenge_id: int | None) -> SuggestionRow | None:
    return s.exec(select(SuggestionRow).where(
        SuggestionRow.role == ROLE, SuggestionRow.problem_key == key_of(challenge_id))).first()


def opened(s: Session, row: ChallengeRow, now: datetime) -> SuggestionRow:
    """The row of a new card; pending until the challenge is settled."""
    led = SuggestionRow(
        at=now.isoformat(), role=ROLE, kind=row.kind, problem_key=key_of(row.id), source="challenger",
        recommended=row.proposal_kind,
    )
    s.add(led)
    return led


def applied(
    s: Session, row: ChallengeRow, now: datetime, who: str, *, window_days: int | None, direction: str | None,
) -> None:
    led = row_of(s, row.id) or opened(s, row, now)
    led.chosen = "accept"
    led.person = who
    led.agreed = True
    led.applied_at = now.isoformat()
    led.applied_action = row.proposal_kind
    if window_days is not None:
        led.expect_within_min = window_days * MINUTES_PER_DAY
        led.expect_sign = direction
    s.add(led)


def settle(s: Session, row: ChallengeRow, outcome: str, now: datetime, reason: str = "") -> None:
    """The challenge closed with `outcome`: the ledger row follows."""
    led = row_of(s, row.id) or opened(s, row, now)
    if led.outcome == "undone":  # the owner took it back before the window ended: the score keeps that
        return
    led.outcome = SETTLE.get(outcome, outcome)
    led.outcome_at = now.isoformat()
    led.outcome_reason = reason
    if outcome == "dismissed":
        led.chosen = "dismiss"
        led.agreed = False
    if outcome == "worked":
        led.on_time = True
    s.add(led)


def undone(s: Session, challenge_id: int, now: datetime, reason: str = "") -> None:
    """The owner took the change back. A change that already `worked` keeps that: it did help, the owner chose otherwise."""
    led = row_of(s, challenge_id)
    if led is None or led.outcome == "worked":
        return
    led.outcome = "undone"
    led.outcome_at = now.isoformat()
    led.outcome_reason = reason
    s.add(led)
