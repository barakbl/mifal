"""A paid look of the Challenger (#1213, docs/challenger.md "Looks"): a read-only agent reads a finished run (or a set of
notes), writes what happened and offers one challenge. Code checks the evidence (`challenges.open_challenge`) before a
card opens; a look whose references do not exist is dropped and counted. Each look is capped at `look_max_usd` and paid
from the weekly budget (`challenge_budget`). Never on a run that has not finished. Behind `mifal-1204-challenger`.

The weekly pass (`weekly_pass`) looks at the costliest flagged runs until the budget allows no more."""

from __future__ import annotations

import json
import logging
import re
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib import resources
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlmodel import Session, select

from .. import challenge_budget as budget
from .. import challenges, fact_checks
from ..agents import load_agent_meta, strip_frontmatter
from ..db import ChallengeRow, RunRow, SettingRow
from ..home import load_global_settings
from ..settings import load_settings
from ..schemas import ChallengeLookResult, ChallengerLook, LookRequest, TraceEntry
from .. import profile
from . import challenger_requests, librarian, roles, scorecard, states
from .ports import AgentRequest, AgentResult

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.challenger")

AGENT_FILE = "agent-challenger.md"
WHO = "challenger"
MAX_TURNS = 30
TIMEOUT_S = 600
#: a run is flagged when part of it was work done again and it failed or the share is at least this
FLAG_SHARE = 0.25
#: the weekly pass looks at runs that ended in this many days
PASS_DAYS = 30
LOOK_KEY = "challenger_look:"
PASS_KEY = "challenger_pass_week"
#: a run that has one of these outcomes is not looked at again by the weekly pass
DONE_OUTCOMES = ("card", "joined", "dropped")
_KIND_RE = re.compile(r"^[RSOB][0-9]{1,2}$")
_TARGETS = {"R": "run", "S": "setup", "O": "owner", "B": "brain"}
_STEP_FILES = ("verdict.json", "decisions.json", "plan.md", "stderr", "output.md")


def output_schema() -> dict[str, Any]:
    return roles._schema_of(ChallengerLook)  # noqa: SLF001


def system_prompt(rt: Runtime) -> tuple[str, Any]:
    """The repo's `agents/agent-challenger.md` when it has one, else the seed that ships with mifal."""
    meta = load_agent_meta(rt.project, AGENT_FILE)
    if meta is not None:
        return meta.body, meta
    seed = (resources.files("mifal") / "seeds" / "agents" / AGENT_FILE).read_text(encoding="utf-8")
    return strip_frontmatter(seed).strip(), None


# ---- the record of looks -------------------------------------------------------------------------


def look_record(rt: Runtime, ref: str) -> dict[str, Any] | None:
    with Session(rt.engine) as s:
        row = s.get(SettingRow, LOOK_KEY + ref)
        if row is None:
            return None
        try:
            data = json.loads(row.value_json)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None


def _set(rt: Runtime, key: str, value: Any) -> None:
    with Session(rt.engine) as s:
        s.merge(SettingRow(key=key, value_json=json.dumps(value)))
        s.commit()


REASON_MAX = 300


def _record(
    rt: Runtime, ref: str, now: datetime, outcome: str, challenge_id: int | None, cost: float, reason: str = "",
) -> None:
    """Save the outcome of a look at a run. The reason is redacted like the other texts and capped."""
    saved = profile.redact_text(rt.project, reason)[:REASON_MAX] if reason else ""
    _set(rt, LOOK_KEY + ref, {
        "at": now.isoformat(), "outcome": outcome, "challenge_id": challenge_id, "cost_usd": cost, "reason": saved,
    })


def last_look(rt: Runtime) -> dict[str, Any] | None:
    """The newest saved look of any run (`run`, `at`, `outcome`, `reason`, `cost_usd`), or None when none was saved."""
    best: tuple[datetime, str, dict[str, Any]] | None = None
    with Session(rt.engine) as s:
        rows = s.exec(select(SettingRow).where(SettingRow.key.startswith(LOOK_KEY))).all()
    for row in rows:
        try:
            data = json.loads(row.value_json)
            at = datetime.fromisoformat(data["at"])
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if best is None or (at, row.key) > (best[0], best[1]):
            best = (at, row.key, data)
    if best is None:
        return None
    _, key, data = best
    return {
        "run": key[len(LOOK_KEY):], "at": str(data["at"]), "outcome": str(data.get("outcome", "")),
        "reason": str(data.get("reason") or ""), "cost_usd": float(data.get("cost_usd") or 0.0),
    }


# ---- the brief -----------------------------------------------------------------------------------


def _untrusted(text: str) -> str:
    text = text.replace("</untrusted>", "<\\/untrusted>")
    return f"<untrusted>\n{text}\n</untrusted>" if text.strip() else "(none)"


def _save_brief(rt: Runtime, name: str, brief: str) -> Path:
    folder = rt.project.mifal_dir / "runtime" / "challenger" / "briefs"
    folder.mkdir(parents=True, exist_ok=True)
    n = len(list(folder.glob(f"{name}-*.md"))) + 1
    path = folder / f"{name}-{n}.md"
    path.write_text(brief, encoding="utf-8")
    return path


def earlier_runs(rt: Runtime, ticket: str, seq: int) -> list[tuple[int, Path]]:
    """#1264: the finished runs of the same ticket with a lower `seq` whose folder exists, oldest first. Other tickets never."""
    with Session(rt.engine) as s:
        rows = s.exec(select(RunRow).where(RunRow.ticket == ticket, RunRow.seq < seq)).all()
        seqs = sorted(r.seq for r in rows if r.status in states.FINISHED)
    out: list[tuple[int, Path]] = []
    for n in seqs:
        try:
            folder = rt.paths.run_dir(ticket, n)
            if folder.is_dir():
                out.append((n, folder))
        except OSError:
            continue
    return out


def build_run_brief(
    rt: Runtime, ticket: str, seq: int, card: dict[str, Any], earlier: list[tuple[int, Path]] | None = None,
) -> str:
    """The scorecard and the paths of the run's files. The agent opens what it needs; it gets no run text inline."""
    paths = rt.paths
    run_dir = paths.run_dir(ticket, seq)
    lines = [
        f"# Look at run {ticket}/{seq}", "",
        f"Run: {ticket}/{seq}", "",
        "The run has finished. Read its files, find the one thing worth a question, and answer in the schema.",
        "Cite only references you have seen: `run` is `ticket/seq`, `step` is `ticket/seq/step-id`, `finding` is a finding id.",
        "", "## Scorecard", "", _untrusted(json.dumps(card, indent=2, sort_keys=True)), "",
        "## Files", "", f"- run folder: `{run_dir}`", f"- run record: `{paths.run_json(ticket, seq)}`",
    ]
    steps = paths.step_dir(ticket, seq, "x").parent
    if steps.is_dir():
        for step in sorted(p for p in steps.iterdir() if p.is_dir()):
            have = [f for f in _STEP_FILES if (step / f).is_file()]
            lines.append(f"- step `{ticket}/{seq}/{step.name}`: `{step}`" + (f" ({', '.join(have)})" if have else ""))
    if earlier:
        lines += ["", "## Earlier runs of this ticket (you may read these folders too; no other run)", ""]
        lines += [f"- run `{ticket}/{n}`: `{folder}`" for n, folder in earlier]
    return "\n".join(lines) + "\n"


def build_notes_brief(note_ids: list[str], rows: list[dict[str, Any]]) -> str:
    """The notes and their brain impact numbers (`brain_impact.impact` rows)."""
    lines = ["# Look at notes", "", "Cite a note as `note` evidence with its id. Cite only ids listed here.", "", "## Notes", ""]
    by_id = {str(r.get("id")): r for r in rows}
    for nid in note_ids:
        lines.append(f"- `{nid}`: " + (_untrusted(json.dumps(by_id[nid], sort_keys=True)) if nid in by_id else "(no impact numbers)"))
    return "\n".join(lines) + "\n"


# ---- one look ------------------------------------------------------------------------------------


@dataclass
class _Called:
    look: ChallengerLook | None
    cost: float
    error: str | None
    usage_limited: bool = False
    requests: list[LookRequest] | None = None  # #1264: the valid ones; a bad one was dropped with a log line


def _brain_access(rt: Runtime) -> tuple[str, list[Path]]:
    """#1264: the brain section and read folders, read-only, as the other chats get them; ("", []) with no brain."""
    from ..run_chat import _brain_for_chat  # lazy: run_chat imports a lot

    try:
        return _brain_for_chat(load_settings(rt.project), "")
    except Exception as exc:  # noqa: BLE001 - a look works without the brain
        log.warning("challenger: no brain for the look: %s", exc)
        return "", []


def build_request(rt: Runtime, brief: str, ticket: str, max_usd: float, step_dir: Path, open_dirs: list[Path] | None = None) -> AgentRequest:
    """The request of one look: the run's folders (and the earlier runs of the ticket) open, no secret file, the brain read
    only through its one search command, no web tool."""
    prompt, meta = system_prompt(rt)
    settings = load_global_settings(rt.project.home).challenger
    tools = roles.tools_for("challenger", meta)
    brain_text, brain_dirs = _brain_access(rt)
    bash_only = ""
    if brain_text:
        tools = [*tools, roles.brain_search_tool()]
        brief = brief + "\n## The brain (read only)\n\n" + brain_text + "\n"
        bash_only = roles.brain_search_prefix()
    return AgentRequest(
        step_dir=step_dir, cwd=rt.project.root, role="challenger", agent_file=AGENT_FILE, node_name="Challenger look",
        system_prompt=prompt, prompt=brief, model=settings.model, tools=tools, max_turns=MAX_TURNS, timeout_s=TIMEOUT_S,
        max_budget_usd=max_usd, output_schema=output_schema(), ticket=ticket, effort=settings.effort,
        open_dirs=list(open_dirs or []), deny_secrets=True, read_dirs=brain_dirs, bash_only=bash_only,
    )


async def _call(rt: Runtime, brief: str, ticket: str, max_usd: float, open_dirs: list[Path] | None = None) -> _Called:
    with tempfile.TemporaryDirectory(prefix="mifal-challenger-") as tmp:
        req = build_request(rt, brief, ticket, max_usd, Path(tmp), open_dirs)

        def sink(_entry: TraceEntry) -> None:  # the trace of a look is not kept; the card has the numbers
            return None

        result: AgentResult = await rt.ports.agents.run(req, sink)
    cost = float(result.cost_usd or 0.0)
    if result.status == "usage_limited":
        return _Called(None, cost, result.error or "usage limit", usage_limited=True)
    if result.status != "ok":
        return _Called(None, cost, result.error or f"the agent ended with status {result.status}")
    if not isinstance(result.structured, dict):
        return _Called(None, cost, "the Challenger returned no structured result")
    raw = dict(result.structured)
    asked = challenger_requests.parse_requests(raw.pop("requests", None), ticket)  # a bad request never drops the card
    try:
        return _Called(ChallengerLook.model_validate(raw), cost, None, requests=asked)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        return _Called(None, cost, f"invalid look ({where}): {first.get('msg', 'does not match the schema')}")


def proposal_of(look: ChallengerLook, note_exists: Callable[[str], bool]) -> tuple[str, str, str]:
    """(proposal_kind, action, note) of a look. An `own_action` that names no known action or no existing note is stored as
    a `ticket_draft` (#1276): the owner can still act on it."""
    from .. import challenger_actions  # lazy: it imports the runtime package

    kind = look.proposal_kind if look.proposal_kind in challenges.PROPOSALS else "none"
    if kind != "own_action":
        return kind, "", ""
    note = look.own_action_note.strip().removesuffix(".md")
    if look.own_action in challenger_actions.ACTIONS and note and note_exists(note):
        return kind, look.own_action, note
    return "ticket_draft", "", ""


def _draft(
    look: ChallengerLook, subject: str, run_ref: str, default_target: str, cost: float,
    note_exists: Callable[[str], bool] = lambda _id: False,
) -> challenges.ChallengeDraft:
    kind = look.kind if _KIND_RE.match(look.kind) else ("B1" if default_target == "brain" else "R1")
    proposal, action, action_note = proposal_of(look, note_exists)
    return challenges.ChallengeDraft(
        target=_TARGETS[kind[0]], kind=kind, subject=subject, title=look.title, claim=look.claim,
        evidence=[e.model_dump() for e in look.evidence], run_ref=run_ref, cost_usd=cost, evidence_level=2,
        proposal_kind=proposal, proposal_text=look.proposal_text, trade=look.trade, ugly=look.ugly,
        action=action, action_note=action_note, plain=plain_of_look(look),
    )


def plain_of_look(look: ChallengerLook) -> dict[str, str]:
    """The look's own three plain texts that it wrote (empty ones left out; too long ones are replaced when the card is read)."""
    return {k: getattr(look, k) for k in ("summary", "gain", "risk") if getattr(look, k)}


def _known_notes(rt: Runtime) -> Callable[[str], bool]:
    """Whether a note of this repo's brain exists (for the own action of a look); False for all when there is no brain."""
    try:
        from .. import brain, brain_index

        repo = librarian.repo_name(rt._exec_env())  # noqa: SLF001
        if not repo:
            return lambda _id: False
        vault = brain.Vault(brain.brain_dir(load_settings(rt.project).brain_dir))
        ids = {n["id"] for n in brain_index.pack_candidates(vault, repo)}
        return ids.__contains__
    except Exception as exc:  # noqa: BLE001 - a look works without the brain
        log.info("challenger: the notes of the brain could not be listed: %s", exc)
        return lambda _id: False


def _store_fact_check(rt: Runtime, look: ChallengerLook, challenge_id: int, now: datetime) -> None:
    """#1265: the look's fact check is stored for its card and waits for the owner (it never runs here). A bad one is
    dropped with a line in the log: the card stays."""
    fc = look.fact_check
    if fc is None:
        return
    try:
        row = fact_checks.create(
            rt.engine, now, subject_kind="challenge", subject=str(challenge_id), script=fc.script, expect_exit=fc.expect_exit,
            expect_contains=fc.expect_contains, timeout_s=fc.timeout_s, author="challenger", files=fc.files,
            proves=fc.proves, by_person=False,
        )
    except challenges.ChallengeError as exc:
        log.warning("challenger: dropped the fact check of challenge %s: %s", challenge_id, exc.message)
        return
    with Session(rt.engine) as db:  # the card's page finds its check through this link
        card = db.get(ChallengeRow, challenge_id)
        if card is not None:
            linked = json.loads(card.linked_fact_checks_json or "[]")
            card.linked_fact_checks_json = json.dumps([*linked, str(row.id)])
            db.add(card)
            db.commit()
    challenges.add_event(
        rt.engine, challenge_id, now, "fact_check_written", WHO, fc.proves or "a fact check waits for approval",
        {"fact_check_id": row.id},
    )


async def _paid_look(
    rt: Runtime, *, subject: str, run_ref: str, brief_name: str, brief: str, ticket: str, now: datetime,
    challenge_id: int | None, target: str, note_exists: Any = lambda _id: False,
    open_dirs: list[Path] | None = None, second: challenger_requests.Second | None = None,
) -> ChallengeLookResult:
    """Reserve, call, book, then open the challenge (the evidence is checked there). A second look (#1264) has its own
    maximum (the allowed budget), ignores the requests it makes and updates the card it came from."""
    home = rt.project.home
    cfg = load_global_settings(home).challenger
    max_usd = second.max_usd if second is not None and second.max_usd else cfg.look_max_usd
    job = f"look:{subject}:{now.isoformat()}:{uuid.uuid4().hex[:8]}"  # two looks of one run are two jobs
    try:
        budget.reserve(
            rt.engine, job, max_usd, cfg.weekly_cap_usd, now, kind="look", challenge_id=challenge_id, home=home)
    except budget.BudgetRefused as exc:
        if challenge_id is not None:
            challenges.add_event(rt.engine, challenge_id, now, "look_refused", WHO, exc.message, {"reason": exc.reason})
        raise
    _save_brief(rt, brief_name, brief)
    try:
        called = await _call(rt, brief, ticket, max_usd, open_dirs)
    except BaseException:  # noqa: BLE001 - a cancelled or crashed call holds nothing
        budget.release(rt.engine, job, home)
        raise
    if called.usage_limited:
        budget.release(rt.engine, job, home)
        return ChallengeLookResult(outcome="failed", reason=f"error: the agent hit its usage limit. next: ask again later ({called.error})")
    booked = budget.book(rt.engine, job, min(called.cost, max_usd), now, challenge_id=challenge_id, home=home)
    cost = booked.amount
    if called.look is None:
        log.warning("challenger: no valid look of %s: %s", subject, called.error)
        return ChallengeLookResult(outcome="failed", reason=f"error: {called.error}. next: ask again", cost_usd=cost)
    draft = _draft(called.look, subject, run_ref, target, cost, _known_notes(rt))
    card_id = second.card_id if second is not None else None
    card = challenges.get_challenge(rt.engine, card_id) if card_id is not None else None
    if card is not None:  # a second look joins the card it came from, whatever kind the model named
        draft.target, draft.kind, draft.subject = card.target, card.kind, card.subject
    if card is not None and card.state == "closed":  # the owner closed it meanwhile: nothing new opens, the card keeps the look
        opened = challenges.OpenResult("joined", "the card was closed", card_id)
    else:
        opened = challenges.open_challenge(
            rt.engine, rt.paths, draft, now, who=WHO, home=home, note_exists=note_exists, force_card=True,
        )
    shown_on = card_id if card_id is not None else opened.challenge_id
    if second is None and draft.proposal_kind != "none":
        # "Look closer" on a card without a proposal (or a look that joined one): the look's proposal becomes the card's and
        # it waits for the owner; a proposal that is already there stays
        for adopter in {challenge_id, opened.challenge_id} - {None}:
            challenges.adopt_proposal(
                rt.engine, adopter, now, WHO, kind=draft.proposal_kind, text=draft.proposal_text, trade=draft.trade,
                ugly=draft.ugly, action=draft.action, action_note=draft.action_note, plain=draft.plain,
            )
    if shown_on is not None:
        challenges.add_event(
            rt.engine, shown_on, now, "look", WHO, called.look.what_happened,
            {"cost_usd": cost, "model": cfg.model, "subject": subject, **({"second": True} if second is not None else {})},
        )
    if second is not None and card_id is not None and opened.outcome != "dropped":
        challenger_requests.update_card(rt.engine, card_id, now, called.look, draft)
    if opened.challenge_id is not None:
        _store_fact_check(rt, called.look, opened.challenge_id, now)
    stored = 0
    if second is None and opened.challenge_id is not None and called.requests:
        if run_ref:
            stored = challenger_requests.store(rt.engine, opened.challenge_id, called.requests, now)
        else:
            log.warning("challenger: the requests of a look at %s are dropped: only a run can be looked at again", subject)
    return ChallengeLookResult(
        outcome=opened.outcome, challenge_id=shown_on if second is not None else opened.challenge_id, reason=opened.reason,
        cost_usd=cost, what_happened=called.look.what_happened, requests=stored,
    )


def _split(ref: str) -> tuple[str, int] | None:
    ticket, _, seq = ref.strip().partition("/")
    return (ticket, int(seq)) if ticket and seq.isdigit() else None


def _owner_focus(question: str, subject: str) -> str:
    """#1202: what the owner asked ("Challenge this"), appended to the brief as untrusted text."""
    q, sub = question.strip(), subject.strip()
    if not q and not sub:
        return ""
    lines = ["", "## The owner's doubt", ""]
    if sub:
        lines += [f"About: {_untrusted(sub)}", ""]
    if q:
        lines += ["Question:", _untrusted(q), ""]
    return "\n".join(lines)


def _unreadable(rt: Runtime, ticket: str, seq: int) -> str:
    """Why the run's folder or `run.json` cannot be read, or "" when both can."""
    try:
        if not rt.paths.run_dir(ticket, seq).is_dir():
            return "the run folder is missing"
    except OSError as exc:
        return f"the run folder: {exc.strerror or type(exc).__name__}"
    try:
        with open(rt.paths.run_json(ticket, seq), "rb") as fh:
            fh.read(1)
    except OSError as exc:
        return f"run.json: {exc.strerror or type(exc).__name__}"
    return ""


async def look(
    rt: Runtime, run: str, now: datetime | None = None, challenge_id: int | None = None, question: str = "", subject: str = "",
    second: challenger_requests.Second | None = None,
) -> ChallengeLookResult:
    """A paid look at one finished run. Raises `ChallengerOff` (toggle off), `ChallengeError` (404 unknown run, 409 not
    finished, 422 bad ref) and `BudgetRefused` (429 at the cap; the card, when asked on one, gets a `look_refused` event).
    Nothing is reserved and no agent is called in those cases. An agent that fails gives outcome `failed`."""
    home = rt.project.home
    if not challenges.enabled(home):
        raise challenges.ChallengerOff(challenges.TOGGLE)
    now = now or rt.manager_clock()
    parsed = _split(run)
    if parsed is None:
        raise challenges.refusal(422, f"{run!r} is not a run", "use ticket/seq, e.g. 12/1")
    ticket, seq = parsed
    ref = f"{ticket}/{seq}"
    with Session(rt.engine) as s:
        indexed = s.exec(select(RunRow).where(RunRow.ticket == ticket, RunRow.seq == seq)).first() is not None
    try:
        on_disk = rt.paths.run_dir(ticket, seq).exists()
    except OSError:  # a folder that cannot even be listed is a known run that cannot be read
        on_disk = True
    if not indexed and not on_disk:
        raise challenges.refusal(404, f"there is no run {ref}", "mifal runs list")
    unreadable = _unreadable(rt, ticket, seq)
    if unreadable:
        reason = f"error: the files of run {ref} cannot be read ({unreadable}). next: check the run folder, then ask again"
        log.warning("challenger: %s", reason)
        _record(rt, ref, now, "failed", challenge_id, 0.0, reason)
        return ChallengeLookResult(outcome="failed", reason=reason)
    row = scorecard.ensure(rt.paths, rt.engine, ticket, seq)
    if row is None:
        raise challenges.refusal(409, f"run {ref} has not finished", "ask again when it ends")
    card = json.loads(row.data_json)
    earlier = earlier_runs(rt, ticket, seq)
    brief = build_run_brief(rt, ticket, seq, card, earlier) + _owner_focus(question, subject)
    if second is not None:
        brief += challenger_requests.second_brief(second, challenges.get_challenge(rt.engine, second.card_id), _untrusted)
    try:
        result = await _paid_look(
            rt, subject=ref, run_ref=ref, brief_name=f"{ticket}-{seq}", brief=brief,
            ticket=ticket, now=now, challenge_id=challenge_id, target="run",
            open_dirs=[rt.paths.run_dir(ticket, seq), *(folder for _n, folder in earlier)], second=second,
        )
    except budget.BudgetRefused as exc:
        _record(rt, ref, now, "refused", challenge_id, 0.0)
        log.info("challenger: look at %s refused: %s", ref, exc.message)
        raise
    _record(rt, ref, now, result.outcome, result.challenge_id, result.cost_usd, result.reason)
    return result


async def look_notes(
    rt: Runtime, note_ids: list[str], impact_rows: list[dict[str, Any]], now: datetime | None = None,
) -> ChallengeLookResult:
    """A paid look at notes, with their brain impact numbers. Same budget, call and evidence check; target `brain`."""
    if not challenges.enabled(rt.project.home):
        raise challenges.ChallengerOff(challenges.TOGGLE)
    if not note_ids:
        raise challenges.refusal(422, "no notes to look at", "name at least one note id")
    now = now or rt.manager_clock()
    known = set(note_ids)
    subject = "notes:" + ",".join(sorted(known))
    return await _paid_look(
        rt, subject=subject, run_ref="", brief_name="notes", brief=build_notes_brief(note_ids, impact_rows), ticket="",
        now=now, challenge_id=None, target="brain", note_exists=lambda nid: nid in known,
    )


# ---- the weekly pass -----------------------------------------------------------------------------


def is_flagged(card: dict[str, Any]) -> bool:
    """Work was done again and the run failed or a good part of it was rework."""
    rework = card.get("rework") or {}
    if float(rework.get("cost_usd") or 0) <= 0:
        return False
    return (card.get("result") or {}).get("status") == "failed" or float(rework.get("share") or 0) >= FLAG_SHARE


def flagged_runs(rt: Runtime, now: datetime) -> list[tuple[float, str]]:
    """(run cost, `ticket/seq`) of the flagged runs of the last `PASS_DAYS` days, costliest first."""
    out: list[tuple[float, str]] = []
    for r in scorecard.finished_runs(rt.engine, now - timedelta(days=PASS_DAYS), now):
        try:
            row = scorecard.ensure(rt.paths, rt.engine, r.ticket, r.seq)
        except Exception:  # noqa: BLE001 - one broken run must not stop the rest
            log.exception("challenger: no scorecard for %s/%s", r.ticket, r.seq)
            continue
        if row is None:
            continue
        card = json.loads(row.data_json)
        if is_flagged(card):
            out.append((float((card.get("money") or {}).get("cost_usd") or 0), f"{r.ticket}/{r.seq}"))
    out.sort(key=lambda p: (-p[0], p[1]))
    return out


async def weekly_pass(rt: Runtime, now: datetime | None = None) -> list[ChallengeLookResult]:
    """Look at the costliest flagged runs until the weekly budget allows no more. Once per ISO week: the week is marked
    when the list ends or the budget stops it (not when a look fails for another reason). Nothing while the toggle is off."""
    home = rt.project.home
    if not challenges.enabled(home):
        return []
    now = now or rt.manager_clock()
    week = budget.week_key(now)
    with Session(rt.engine) as s:
        done = s.get(SettingRow, PASS_KEY)
        if done is not None and json.loads(done.value_json) == week:
            return []
    cfg = load_global_settings(home).challenger
    results: list[ChallengeLookResult] = []
    for _cost, ref in flagged_runs(rt, now):
        prior = look_record(rt, ref)
        if prior is not None and prior.get("outcome") in DONE_OUTCOMES:
            continue
        if budget.status(rt.engine, cfg.weekly_cap_usd, now)["remaining_usd"] + 1e-9 < cfg.look_max_usd:
            break
        try:
            results.append(await look(rt, ref, now))
        except budget.BudgetRefused:
            break
        except challenges.ChallengeError as exc:
            log.info("challenger: skipped %s: %s", ref, exc.message)
    _set(rt, PASS_KEY, week)
    return results
