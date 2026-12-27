"""The flaky-test registry (docs/flaky-tests.md): every test seen to fail and then pass on the same commit.

DB-only logic with no GitHub or git calls, so it is easy to test; `merge_ci.py` feeds it from the CI reports and acts on
what it says (fix ticket, quarantine). The states: `active` -> `quarantined` -> `fixed` (the fix ticket's PR merged and
its fix was proven) or `unproven` (merged, not proven: `fixed` after 14 quiet days, `active` again with the older ticket
linked on a new failure); `dormant`: an `active` row not seen for 7 days with no open fix ticket (a new flake makes it `active` again)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import Engine
from sqlmodel import Session, select

from .db import FlakyTest, IssueRow

log = logging.getLogger(__name__)

WINDOW = timedelta(days=7)  # flakes this recent count towards a fix ticket or a quarantine
UNPROVEN_QUIET = timedelta(days=14)  # an unproven fix is called fixed after this long without a failure
DEADLINE = timedelta(days=7)  # a test may stay quarantined this long before the board warns
FLAKES_FOR_TICKET = 2  # runs (or CI heads) within 7 days, from any source, that open a fix ticket
FAILS_FOR_QUARANTINE = 2  # CI runs within 7 days where both attempts failed, then passed on a rerun
OVERLOAD_RETRIES = 10  # a check that retries more tests than this ran on an overloaded machine: it teaches nothing
EMPTY_TEXT_SUSPECT = OVERLOAD_RETRIES // 2  # more flakes than this at once with no failure text: suspect, an environment problem
MAX_TICKETS_PER_HOUR = 3  # fix tickets opened per hour per repo; 22 in a few hours is never a real flake wave
RELEASE_PASSES = 20  # quarantine runs in a row that pass: ready to leave quarantine
MAX_OCCURRENCES = 10
EXCERPT_CAP = 4000  # the failure text kept on one occurrence
# The 7-8 Dec 2026 incident: base runs under launchd's 256-file limit failed in bulk and passed on retry (#614).
INCIDENT_START = datetime(2026, 12, 7, 18, 57, tzinfo=timezone.utc)
INCIDENT_END = datetime(2026, 12, 9, 1, 33, tzinfo=timezone.utc)
# The leftover burst of #726: `base` records with no failure text from 7 Dec 00:00 UTC to the merge of #615.
INCIDENT_726_START = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
INCIDENT_726_END = datetime(2026, 12, 10, 13, 28, tzinfo=timezone.utc)
RUN_BURST = 10  # more distinct tests than this from one run within BURST_WINDOW: an environment problem (#726)
WINDOW_BURST = 20  # more distinct tests than this from all local sources within BURST_WINDOW: the same
BURST_WINDOW = timedelta(minutes=30)
LOAD_RUNS = 3  # runs executing checks at once: a timeout recorded meanwhile is tagged `load`, not counted
TIMEOUT_MARKERS = ("TimeoutError", "Timeout >", "did not become idle", "timed out")


def is_timeout(text: str) -> bool:
    """The failure text is a timeout (`TimeoutError`, pytest-timeout, an engine-idle wait)."""
    return any(m in (text or "") for m in TIMEOUT_MARKERS)


def clean_id(test_id: str) -> str:
    """A test id comes from a CI report: no backticks or line breaks (they would break out of the markdown), capped."""
    return " ".join(test_id.replace("`", "'").split())[:300]


FIX_TITLE = "Fix flaky test `{}`"
MARKER = "<!-- mifal:flaky-fix {} -->"


def marker_of(test_id: str) -> str:
    """The hidden marker of the fix ticket of `test_id` (no `--` or `>` in it, they would end the comment)."""
    return MARKER.format(test_id.replace("--", "- -").replace(">", "&gt;"))


def is_fix_ticket(title: str, body: str) -> bool:
    """Is this a flaky-test fix ticket (any test id)? The marker comment in the body, or the title shape of tickets
    from before the marker."""
    if MARKER.split("{}")[0] in (body or ""):
        return True
    prefix, suffix = FIX_TITLE.split("{}")
    t = (title or "").strip()
    return t.startswith(prefix) and t.endswith(suffix) and len(t) > len(prefix) + len(suffix)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


def occurrences(row: FlakyTest) -> list[dict[str, Any]]:
    try:
        raw = json.loads(row.occurrences_json)
    except ValueError:
        return []
    return [o for o in raw if isinstance(o, dict)] if isinstance(raw, list) else []


def occurrence_key(o: dict[str, Any]) -> str:
    """What an occurrence counts as: its run (`<ticket>/<seq>`) whatever the source, else the PR head (CI)."""
    run = str(o.get("run") or "")
    return run if run else f"{o.get('pr') or ''}:{o.get('head') or ''}"


def _recent_keys(row: FlakyTest, now: datetime, *, both_failed: bool = False, load: bool = False) -> set[str]:
    """Keys of the recent occurrences: those not tagged `load`, or (`load=True`) all of them."""
    keys: set[str] = set()
    for o in occurrences(row):
        when = _when(o)
        if when is None or now - when > WINDOW:
            continue
        if (both_failed and not o.get("both_attempts_failed")) or (o.get("load") and not load):
            continue
        keys.add(occurrence_key(o))
    return keys


def _recent(row: FlakyTest, now: datetime, *, both_failed: bool = False, load: bool = False) -> int:
    return len(_recent_keys(row, now, both_failed=both_failed, load=load))


def runs_seen(row: FlakyTest, now: datetime | None = None) -> int:
    """Distinct runs (CI: heads) within 7 days that count towards a fix ticket (not the ones tagged `load`)."""
    return _recent(row, now or _now())


def load_runs(row: FlakyTest, now: datetime | None = None) -> int:
    """Distinct runs within 7 days seen only under load: shown, not counted."""
    now = now or _now()
    return len(_recent_keys(row, now, load=True) - _recent_keys(row, now))


def _counted(occ: list[dict[str, Any]]) -> set[str]:
    return {occurrence_key(o) for o in occ if not o.get("load")}


@dataclass(frozen=True)
class Recorded:
    row: FlakyTest  # a detached copy after the update
    added: bool  # False: the same occurrence was already recorded (a second scan of the same report)
    new: bool  # the test was not in the registry (or had been fixed): the first sighting


def record_flake(
    engine: Engine, test_id: str, *, pr: int | None, head: str, run_url: str, source: str,
    both_attempts_failed: bool = False, now: datetime | None = None, run: str = "", step: str = "", how: str = "", excerpt: str = "",
    load: bool = False, seed: int | None = None,
) -> Recorded:
    """Record that `test_id` failed and then passed on `head` (the commit). Idempotent per (head, source). `source`: `retry`
    (the in-job retry), `rerun` (a whole-job rerun of the same head) or `quarantine-job` from CI; `check` (a local test
    check) or `repair` (a Repair step's flake verdict), with the `run` (`<ticket>/<seq>`) and `step` they came from.
    `count` is the number of distinct runs (CI: heads) that count; a `load` occurrence (a timeout while several runs
    executed checks) is kept but not counted, until the same occurrence is recorded again without `load`."""
    now = now or _now()
    with Session(engine, expire_on_commit=False) as s:
        row = s.get(FlakyTest, test_id)
        reopen = row is not None and row.state == "unproven" and not load
        new = row is None or row.state in ("fixed", "dormant") or reopen
        if row is None:
            row = FlakyTest(test_id=test_id, first_seen=now, last_seen=now)
        elif reopen:  # it fails after a fix that was never proven: a new fix ticket, the older attempt linked
            row.state, row.count, row.prior_ticket, row.fix_ticket, row.fix_proof = "active", 0, row.fix_ticket, None, ""
            row.quarantine_passes, row.ready_noted, row.escalated = 0, False, False
        elif row.state in ("fixed", "dormant"):  # it flakes again after its fix, or after going quiet: a new episode
            row.state, row.count, row.fix_ticket, row.quarantined_at = "active", 0, None, None
            row.quarantine_passes, row.ready_noted, row.escalated = 0, False, False
            row.fix_proof, row.prior_ticket = "", None
        occ = occurrences(row)
        same = next((o for o in occ if o.get("head") == head and o.get("source") == source
                      and (o.get("run") or "") == run), None)
        if same is not None:
            if same.get("load") and not load:  # it repeats without the load: it counts now
                before = _counted(occ)
                same.pop("load", None)
                if occurrence_key(same) not in before:
                    row.count += 1
                row.occurrences_json = json.dumps(occ[-MAX_OCCURRENCES:])
                s.add(row)
                s.commit()
                return Recorded(row, added=True, new=False)
            return Recorded(row, added=False, new=False)
        before = _counted(occ)
        entry = {"pr": pr, "head": head, "run_url": run_url, "date": now.isoformat(), "source": source,
                    "both_attempts_failed": both_attempts_failed, "run": run, "step": step,
                    "how": how or source,
                    "excerpt": excerpt[-EXCERPT_CAP:]}
        if load:
            entry["load"] = True
        if seed is not None:
            entry["seed"] = int(seed)
        occ.append(entry)
        row.occurrences_json = json.dumps(occ[-MAX_OCCURRENCES:])
        if not load and occurrence_key(entry) not in before:
            row.count += 1
        row.last_seen = now
        s.add(row)
        s.commit()
        return Recorded(row, added=True, new=new)


def known_flaky(engine: Engine, test_ids: list[str], now: datetime | None = None) -> dict[str, FlakyTest]:
    """The `test_ids` that are known flaky: an `active` row with an occurrence in the last 7 days. A quarantined test is
    deselected from the run, a fixed one is not flaky any more and a dormant one went quiet, so none of them counts."""
    now = now or _now()
    out: dict[str, FlakyTest] = {}
    with Session(engine, expire_on_commit=False) as s:
        for tid in test_ids:
            row = s.get(FlakyTest, clean_id(tid))
            if row is not None and row.state == "active" and _recent(row, now, load=True) >= 1:
                out[tid] = row
    return out


SOURCE_TEXT = {"retry": "a CI retry", "rerun": "a CI rerun", "quarantine-job": "the CI quarantine job",
               "check": "a local check", "repair": "a repair step", "nightly": "the nightly flake hunt",
               "base": "a base-commit run", "stability": "the stability job"}


def get(engine: Engine, test_id: str) -> FlakyTest | None:
    with Session(engine, expire_on_commit=False) as s:
        return s.get(FlakyTest, test_id)


def list_all(engine: Engine) -> list[FlakyTest]:
    with Session(engine, expire_on_commit=False) as s:
        return list(s.exec(select(FlakyTest)).all())


NOTE_CAP = 500  # characters of one agent note on a row
MAX_NOTES = 5


def agent_notes(row: FlakyTest) -> list[str]:
    """What agents' retro learnings said about this test (`add_text`), oldest first."""
    out: list[str] = []
    for o in occurrences(row):
        out += [str(n) for n in o.get("notes") or [] if isinstance(n, str)]
    return list(dict.fromkeys(out))


def add_text(engine: Engine, test_id: str, text: str) -> bool:
    """Keep the text of a retro learning about a test the registry knows, on the row's newest occurrence (it moves no
    count). False when the row or its occurrence is not there, or the text is already kept."""
    from .runtime.redact import default_redactor  # local: the row text reaches a GitHub issue, so no secret may sit in it

    text = " ".join(default_redactor().text(text).split())[:NOTE_CAP]
    if not text:
        return False
    with Session(engine, expire_on_commit=False) as s:
        row = s.get(FlakyTest, test_id)
        if row is None:
            return False
        occ = occurrences(row)
        if not occ:
            return False
        if text in agent_notes(row):
            return False
        notes = [n for n in occ[-1].get("notes") or [] if isinstance(n, str)]
        occ[-1]["notes"] = [*notes, text][-MAX_NOTES:]
        row.occurrences_json = json.dumps(occ)
        s.add(row)
        s.commit()
        return True


def has_text(row: FlakyTest) -> bool:
    """At least one occurrence kept a failure text: without any, a fix ticket gives the Coder nothing to work with."""
    return any(str(o.get("excerpt") or "").strip() for o in occurrences(row))


def fix_ticket_due(row: FlakyTest, now: datetime | None = None) -> bool:
    """Two runs within 7 days, from any source (one run counts once), no open fix ticket, and a failure text on one of them.
    A test whose earlier fix was not proven needs one failure, with or without a text."""
    if row.state in ("fixed", "dormant", "unproven") or row.fix_ticket is not None:
        return False
    if row.prior_ticket:
        return _recent(row, now or _now()) >= 1
    return _recent(row, now or _now()) >= FLAKES_FOR_TICKET and has_text(row)


def quarantine_due(row: FlakyTest, now: datetime | None = None) -> bool:
    """Failed both in-job attempts at least twice within 7 days while passing on a rerun of the same commit."""
    return row.state == "active" and _recent(row, now or _now(), both_failed=True) >= FAILS_FOR_QUARANTINE


OVERLOAD_ERRORS = ("ENOSPC", "No space left", "timeout", "timed out")


def overloaded(retried: int, error: str | None = None) -> bool:
    """A run that retried more than 10 tests, or failed with a full disk or a timeout: the machine was overloaded, so
    its flakes say nothing about the tests (#383). The caller logs one event and records no flake."""
    text = error or ""
    return retried > OVERLOAD_RETRIES or any(m in text for m in OVERLOAD_ERRORS)


def _when(o: dict[str, Any]) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(o.get("date"))))
    except ValueError:
        return None


def cleanup_base_incident(engine: Engine, not_planned: Callable[[int], bool], now: datetime | None = None, *,
                          windows: tuple[tuple[datetime, datetime], ...] = ((INCIDENT_START, INCIDENT_END),),
                          recompute: bool = False) -> dict[str, int]:
    """One-time cleanup (#614): drop the `base` occurrences with an empty excerpt dated inside the 7-8 Dec incident
    window (`windows`; #726 adds the 7-10 Dec one, with `recompute`: `count` is then the distinct runs left), delete the rows left empty, recompute `count`/`first_seen`/`last_seen` of the others and clear the fix-ticket
    link of a row whose ticket was closed as not planned (`not_planned(number)`), so a real flake can open a new one.
    Idempotent. Returns the counts."""
    out = {"occurrences_removed": 0, "rows_deleted": 0, "rows_recomputed": 0, "links_cleared": 0}
    verdicts: dict[int, bool] = {}
    with Session(engine) as s:
        for row in s.exec(select(FlakyTest)).all():
            occ = occurrences(row)
            kept = []
            for o in occ:
                when = _when(o)
                incident = (o.get("source") == "base" and not o.get("excerpt") and when is not None
                            and any(a <= when <= b for a, b in windows))
                if not incident:
                    kept.append(o)
            removed = len(occ) - len(kept)
            if removed:
                out["occurrences_removed"] += removed
                if not kept:
                    s.delete(row)
                    out["rows_deleted"] += 1
                    continue
                dates = [w for o in kept if (w := _when(o)) is not None]
                row.occurrences_json = json.dumps(kept)
                row.count = max(row.count - removed, len(kept))
                if dates:
                    row.first_seen, row.last_seen = min(dates), max(dates)
                out["rows_recomputed"] += 1
            if recompute and (removed or row.count != len(_counted(kept))):
                if not removed:
                    out["rows_recomputed"] += 1
                row.count = len(_counted(kept))
            if row.fix_ticket and row.state != "fixed":
                if row.fix_ticket not in verdicts:
                    verdicts[row.fix_ticket] = bool(not_planned(row.fix_ticket))
                if verdicts[row.fix_ticket]:
                    row.fix_ticket = None
                    out["links_cleared"] += 1
            s.add(row)
        s.commit()
    return out


def retire_dormant(engine: Engine, ticket_open: Callable[[int], bool], now: datetime | None = None) -> list[str]:
    """An `active` row with no occurrence for 7 days and no open fix ticket becomes `dormant`. A claim (`fix_ticket` 0)
    counts as open. Returns the ids retired."""
    now = now or _now()
    gone: list[str] = []
    with Session(engine) as s:
        for row in s.exec(select(FlakyTest).where(FlakyTest.state == "active")).all():
            if _recent(row, now, load=True) > 0 or row.fix_ticket == 0 or (row.fix_ticket and ticket_open(row.fix_ticket)):
                continue
            row.state = "dormant"
            s.add(row)
            gone.append(row.test_id)
        s.commit()
    return gone


def set_fix_ticket(engine: Engine, test_id: str, number: int) -> None:
    with Session(engine) as s:
        row = s.get(FlakyTest, test_id)
        if row is not None:
            row.fix_ticket = number
            s.add(row)
            s.commit()


def claim_fix_ticket(engine: Engine, test_id: str, now: datetime | None = None) -> bool:
    """True once for a test that is due a fix ticket: claims it with the placeholder 0 so two scans cannot both open
    one. `set_fix_ticket` then stores the real number, `release_fix_ticket` undoes a claim whose ticket failed."""
    with Session(engine) as s:
        row = s.get(FlakyTest, test_id)
        if row is None or not fix_ticket_due(row, now):
            return False
        row.fix_ticket = 0
        s.add(row)
        s.commit()
        return True


def release_fix_ticket(engine: Engine, test_id: str) -> None:
    with Session(engine) as s:
        row = s.get(FlakyTest, test_id)
        if row is not None and row.fix_ticket == 0:
            row.fix_ticket = None
            s.add(row)
            s.commit()


def quarantine(engine: Engine, test_id: str, now: datetime | None = None) -> bool:
    """Mark the test quarantined. False when it already is (or is unknown)."""
    with Session(engine) as s:
        row = s.get(FlakyTest, test_id)
        if row is None or row.state != "active":
            return False
        row.state, row.quarantined_at, row.quarantine_passes = "quarantined", now or _now(), 0
        s.add(row)
        s.commit()
        return True


def quarantined_ids(engine: Engine) -> set[str]:
    with Session(engine) as s:
        return {r.test_id for r in s.exec(select(FlakyTest).where(FlakyTest.state == "quarantined")).all()}


CAUSE_CAP = 200  # characters of the cause kept on a row (#1518)
_CAUSE_LINE = re.compile(r"^[\s>*\-_`]*flaky\s+cause\s*:\s*(.*)$", re.IGNORECASE)


def parse_cause(text: str) -> str:
    """The `Flaky cause: ...` line a flaky-fix Coder ends its answer with (the last such line wins): one line of plain
    text; "" when there is none, or it is empty or a placeholder (`...`, `<what made it fail>`)."""
    value = ""
    for line in (text or "").splitlines():
        m = _CAUSE_LINE.match(line)
        if m:
            value = m.group(1)
    if value.count("`") % 2 and value.rstrip().endswith("`"):  # the whole line sat in one code span
        value = value.rstrip()[:-1]
    value = " ".join(value.replace("`", "'").replace("**", " ").split()).strip(" *_")
    if not value or value.startswith("<") or not value.strip(".\u2026 "):
        return ""
    return value


def clean_cause(text: str, redact: Callable[[str], str]) -> str:
    """A cause as it is stored: redacted first (a cut could split a secret), then capped."""
    return " ".join(redact(text or "").split())[:CAUSE_CAP]


def mark_fixed(
    engine: Engine, ticket: int, sha: str = "", cause: Callable[[], str] | None = None, now: datetime | None = None,
) -> list[str]:
    """The fix ticket's PR merged (merge commit `sha`): its tests are `fixed` when the run proved the fix (`set_fix_proof`),
    else `unproven` (`settle_unproven` makes them fixed after 14 quiet days); a row that is already one of them is left alone.
    Returns the ids that were not fixed or unproven yet.
    `cause()` gives the Coder's `Flaky cause:` line; it is asked only when a row becomes fixed now (sync calls this on every
    pass), and a failing lookup counts as no cause. A newly fixed row gets the cause, or none: a fix without the line
    clears the cause of an earlier fix."""
    stamp = now or _now()
    with Session(engine) as s:
        rows = s.exec(select(FlakyTest).where(FlakyTest.fix_ticket == ticket)).all()
        text = ""
        if cause is not None and any(r.state not in ("fixed", "unproven") for r in rows):
            from .runtime.redact import default_redactor

            try:
                text = clean_cause(cause() or "", default_redactor().text)
            except Exception:  # noqa: BLE001 - a missing cause never blocks a merge
                log.warning("flaky: could not read the cause of the fix of #%s", ticket, exc_info=True)
        newly = []
        for row in rows:
            if row.state in ("fixed", "unproven"):
                if sha and row.fixed_sha != sha:  # the sync pass corrects a merge sha that was a fallback or empty
                    row.fixed_sha = sha
                    s.add(row)
                continue
            newly.append(row.test_id)
            row.cause = text
            row.cause_at = stamp if text else None
            row.state = "fixed" if row.fix_proof == "proven" else "unproven"
            row.fixed_at, row.prior_ticket = stamp, None
            if sha:
                row.fixed_sha = sha
            s.add(row)
        s.commit()
        return newly


def set_fix_proof(engine: Engine, test_ids: list[str], proven: bool) -> None:
    """The run of a fix ticket proved (or could not prove) the fix of these tests; a merge then reads it."""
    with Session(engine) as s:
        for tid in test_ids:
            row = s.get(FlakyTest, tid)
            if row is not None:
                row.fix_proof = "proven" if proven else "not_proven"
                s.add(row)
        s.commit()


def settle_unproven(engine: Engine, now: datetime | None = None) -> list[str]:
    """An `unproven` row with no failure for 14 days since its merge becomes `fixed`. Returns the ids."""
    now = now or _now()
    done: list[str] = []
    with Session(engine) as s:
        for row in s.exec(select(FlakyTest).where(FlakyTest.state == "unproven")).all():
            since = _aware(row.fixed_at) if row.fixed_at is not None else _aware(row.last_seen)
            if now - since >= UNPROVEN_QUIET:
                row.state = "fixed"
                s.add(row)
                done.append(row.test_id)
        s.commit()
    return done


def fix_test_ids(engine: Engine, ticket: int, title: str, body: str) -> list[str]:
    """The tests a fix ticket is about: the rows linked to it, else the id in its marker, else the one in its title."""
    with Session(engine) as s:
        ids = [r.test_id for r in s.exec(select(FlakyTest).where(FlakyTest.fix_ticket == ticket)).all()]
    if ids:
        return ids
    prefix = MARKER.split("{}")[0]
    if prefix in (body or ""):
        raw = body.split(prefix, 1)[1].split(" -->", 1)[0]
        return [clean_id(raw.replace("&gt;", ">").replace("- -", "--"))]
    pre, suf = FIX_TITLE.split("{}")
    t = (title or "").strip()
    if t.startswith(pre) and t.endswith(suf) and len(t) > len(pre) + len(suf):
        return [clean_id(t[len(pre):len(t) - len(suf)])]
    return []


def recent_causes(engine: Engine, limit: int = 5) -> list[tuple[str, str]]:
    """(test id, cause) of the rows that have a cause, newest cause first, whatever their state now."""
    with Session(engine) as s:
        rows = s.exec(
            select(FlakyTest).where(FlakyTest.cause != "").order_by(FlakyTest.cause_at.desc())  # type: ignore[union-attr]
        ).all()
        return [(r.test_id, r.cause) for r in rows[:limit]]


def drop_before_fix(engine: Engine, test_id: str, is_ancestor: Any) -> None:
    """Flakes recorded on a commit that does not contain the merged fix (`fixed_sha`) do not count (#496). `is_ancestor(fix,
    head)` is git's answer; an empty head or a git error keeps the occurrence (cannot tell)."""
    with Session(engine) as s:
        row = s.get(FlakyTest, test_id)
        if row is None or not row.fixed_sha:
            return
        occ = occurrences(row)
        keep = []
        for o in occ:
            head = str(o.get("head") or "")
            try:
                stale = bool(head) and not is_ancestor(row.fixed_sha, head)
            except Exception:  # noqa: BLE001 - unknown commit or git failure: cannot tell, keep it
                stale = False
            if not stale:
                keep.append(o)
        if len(keep) != len(occ):
            row.occurrences_json = json.dumps(keep)
            row.count = len(keep)  # the count restarts from what still counts (a reset keeps the old occurrences on file)
            if not keep and row.state == "active" and row.prior_ticket:  # only failures on commits without the fix: as it was
                row.state, row.fix_ticket, row.prior_ticket = "unproven", row.prior_ticket, None
            s.add(row)
            s.commit()


def days_quarantined(row: FlakyTest, now: datetime | None = None) -> int | None:
    if row.state != "quarantined" or row.quarantined_at is None:
        return None
    return max(((now or _now()) - _aware(row.quarantined_at)).days, 0)


def overdue(engine: Engine, now: datetime | None = None) -> list[FlakyTest]:
    """Tests quarantined for over 7 days."""
    now = now or _now()
    return [r for r in list_all(engine)
            if r.state == "quarantined" and r.quarantined_at is not None and now - _aware(r.quarantined_at) > DEADLINE]


def overdue_count(engine: Engine, now: datetime | None = None) -> int:
    return len(overdue(engine, now))


def escalate_overdue(engine: Engine, now: datetime | None = None) -> list[int]:
    """The fix ticket of a test quarantined for over 7 days moves to the top of Ready (once). Returns the tickets."""
    return _promote(engine, [r for r in overdue(engine, now) if not r.escalated and r.fix_ticket], mark=True)


def promote_fix_tickets(engine: Engine, test_ids: list[str]) -> list[int]:
    """The fix tickets of these tests move to the top of Ready (red `main` with only known flaky tests). Returns them."""
    rows = [r for tid in test_ids if (r := get(engine, clean_id(tid))) is not None and r.fix_ticket]
    return _promote(engine, rows, mark=False)


def _promote(engine: Engine, late: list[FlakyTest], *, mark: bool) -> list[int]:
    moved: list[int] = []
    if not late:
        return moved
    with Session(engine) as s:
        top = min((r.queue_pos for r in s.exec(select(IssueRow)).all() if r.queue_pos is not None), default=1.0)
        for row in late:
            ticket = s.get(IssueRow, row.fix_ticket)
            live = s.get(FlakyTest, row.test_id)
            if ticket is None or live is None:
                continue
            ticket.low_priority = False
            top -= 1.0
            ticket.queue_pos = top
            if mark:
                live.escalated = True
            s.add(ticket)
            s.add(live)
            moved.append(int(row.fix_ticket or 0))
        s.commit()
    return moved


def record_quarantine_run(engine: Engine, head: str, passed: dict[str, bool]) -> list[FlakyTest]:
    """The quarantine job ran on `head`: a pass adds to a test's streak, a failure resets it. Each head counts once.
    Returns the tests that just reached 20 passes in a row (their fix ticket gets the "ready to leave" comment)."""
    ready: list[FlakyTest] = []
    with Session(engine, expire_on_commit=False) as s:
        for test_id, ok in passed.items():
            row = s.get(FlakyTest, test_id)
            if row is None or row.state != "quarantined" or row.last_pass_head == head:
                continue
            row.last_pass_head = head
            row.quarantine_passes = row.quarantine_passes + 1 if ok else 0
            if row.quarantine_passes >= RELEASE_PASSES and not row.ready_noted:
                row.ready_noted = True
                ready.append(row)
            s.add(row)
        s.commit()
    return ready


# ---- texts ------------------------------------------------------------------------------------------------------


def occurrence_lines(row: FlakyTest) -> list[str]:
    lines = []
    for o in occurrences(row):
        pr = f"PR #{o['pr']}" if o.get("pr") else "no PR"
        head = str(o.get("head") or "")[:7]
        link = f" · [CI run]({o['run_url']})" if o.get("run_url") else ""
        source = SOURCE_TEXT.get(str(o.get("source")), o.get("source"))
        where = f" · run {o['run']}" + (f" step {o['step']}" if o.get("step") else "") if o.get("run") else ""
        load = " · under load" if o.get("load") else ""
        seed = f" · seed {o['seed']} (`MIFAL_TEST_SEED={o['seed']}`)" if o.get("seed") is not None else ""
        lines.append(f"- {str(o.get('date'))[:10]} · {pr} · `{head}` · seen in {source}{where}{load}{seed}{link}")
    return lines


def fix_ticket_body(row: FlakyTest, excerpts: dict[str, str] | None = None) -> str:
    lines = [
        f"The test `{row.test_id}` failed and then passed on the same commit in {runs_seen(row)} runs; mifal opened this "
        "ticket automatically.", "",
        "Find the cause (a race, shared state, a timing or ordering assumption) and fix the test or the code. Do not "
        "delete the test or skip it. How mifal handles flaky tests: `docs/flaky-tests.md`.", "",
        "## Occurrences", "",
    ]
    lines += occurrence_lines(row)
    if row.prior_ticket:
        sha = f" (merge commit `{row.fixed_sha[:7]}`)" if row.fixed_sha else ""
        lines[2:2] = ["", "## Earlier attempt", "",
                      f"#{row.prior_ticket}{sha} was merged as a fix of this test, but its fix was not proven: the test "
                      "failed again. Look at what it changed before you try again."]
    ex = (excerpts or {}).get(row.test_id)
    if ex:
        lines += ["", "## Log excerpt", "", "```", ex.replace("```", "'''"), "```"]
    notes = agent_notes(row)
    if notes:
        from .runtime.redact import default_redactor

        red = default_redactor()
        lines += ["", "## What agents noted", "", *(f"- {red.text(n)}" for n in notes)]
    lines += ["", marker_of(row.test_id)]
    return "\n".join(lines)


def brain_note(row: FlakyTest) -> tuple[str, str]:
    """(title, body) of the raw brain note for a new flaky test."""
    title = f"Flaky test {row.test_id}"
    body = (f"The test `{row.test_id}` is flaky: it failed and then passed on the same commit in CI. mifal records it in "
            "its flaky-test registry. A failure of this test on a PR may not be the PR's fault; a rerun of the CI job "
            "may pass. After flakes in two runs in a week a fix ticket opens, and a test that fails often is quarantined "
            "(`@pytest.mark.quarantine`, run apart from the required `test` job). Do not delete or skip it: fix the "
            "cause. See `docs/flaky-tests.md`.")
    return title, body
