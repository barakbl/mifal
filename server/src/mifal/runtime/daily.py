"""The per-repo daily stand-up (docs/daily.md).

One `DailyService` per runtime. `start` stores the daily and spawns ONE task (`mifal-daily-<id>`) that conducts it: the
scrum master opens, asks every participant for a report (the participant's own role answers from its facts packet; a
run that is going on is never interrupted), answers the people who joined, then writes the summary and the action
items. Everything said is a row of the transcript; its id is the cursor of the event stream. Time (the grace period
when nobody is present, the longest length) goes through `DailyClock`, so tests drive it without sleeping."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..schemas import (
    ActionItemOut, AgentReportOut, ChallengeAnswerOut, ChallengerReportOut, DailyEntry, DailyItem, DailyParticipant, DailyRecap, DailyState, DailyView, ScrumSummaryOut, ScrumTurnOut,
)
from ..util import iso
from . import daily_facts as facts
from . import daily_prompts as prompts
from . import daily_store as store
from . import roles
from .ports import AgentRequest
from .redact import project_redactor

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.daily")

#: with nobody present for this long the daily finishes and saves (seconds)
GRACE_S = 60.0
#: the scrum master's turns (replies) in one daily
MAX_TURNS = 12
#: the longest a daily goes on (seconds)
MAX_DURATION_S = 45 * 60.0
#: one participant's call
AGENT_TIMEOUT_S, AGENT_TURNS, AGENT_BUDGET_USD = 120, 3, 0.5
#: one scrum-master call
SCRUM_TIMEOUT_S, SCRUM_TURNS, SCRUM_BUDGET_USD = 180, 3, 1.0
MAX_ITEMS = 10

NO_PARTICIPANTS = "No agent has an active ticket or run in this repo, and nothing happened since the last daily"

M = TypeVar("M", bound=BaseModel)


_NOT = r"(?:do not|don't|would not|wouldn't|should not|shouldn't|will not|won't|can not|cannot|can't|never|not)"
_COMMAND = re.compile(
    rf"(?P<neg>{_NOT}\s+)?\b(?P<verb>accept|dismiss)\s+(?P<ids>#\d+(?:(?:\s*,\s*and\s+|\s*,\s*|\s+and\s+)#\d+)*)(?!\d)")
_LEAD = re.compile(r"(?:^|[,;.:!]\s*|\band\s+|\bthen\s+)(?:(?:yes|ok|okay|please|i|no)\s*,?\s*)*$")


def _says(text: str, action: str, challenge_id: int) -> bool | None:
    """What a message (lowercase, straight apostrophes) says about `action` on the card: True when it tells mifal to do it,
    False when it says not to, None when it does not speak of it (a question never does)."""
    if text.rstrip().endswith("?"):
        return None
    found: bool | None = None
    for m in _COMMAND.finditer(text):
        if m["verb"] != action or not _LEAD.search(text[: m.start()]):
            continue
        if str(challenge_id) not in (n.lstrip("0") or "0" for n in re.findall(r"#(\d+)", m["ids"])):
            continue
        if m["neg"]:
            return False
        found = True
    return found


class DailyError(Exception):
    """A refused call: `status` is the HTTP status, `reason` a machine-readable word the clients show text for."""

    def __init__(self, status: int, reason: str, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status, self.reason, self.detail, self.extra = status, reason, detail, extra


class DailyClock:
    """The clock of a daily: `now` and a wait that ends early when an event is set. Tests replace it."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    async def wait(self, event: asyncio.Event, timeout: float) -> bool:
        """True when `event` was set, False after `timeout` seconds."""
        try:
            await asyncio.wait_for(event.wait(), timeout)
        except asyncio.TimeoutError:
            return False
        return True


@dataclass
class _User:
    name: str
    joined: bool = True
    streams: int = 0
    #: a stream was open once: from then on the user is present only while one is open
    seen_stream: bool = False


@dataclass
class _Reply:
    data: Any = None
    error: str | None = None
    timed_out: bool = False
    limited: bool = False


@dataclass
class _Live:
    """A daily that goes on in this process."""

    id: int
    participants: list[DailyParticipant]
    started: float
    recap: DailyRecap | None = None
    users: dict[str, _User] = field(default_factory=dict)
    inbox: asyncio.Event = field(default_factory=asyncio.Event)
    #: replaced on every change: a stream waits on the current one
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    speaking: str | None = None
    waiting_for: list[str] = field(default_factory=list)
    turns: int = 0
    unanswered: int = 0
    end_requested: str | None = None
    ended_by: str | None = None
    nobody_since: float | None = None
    task: asyncio.Task[None] | None = None
    #: the challenges the Challenger named: the only ones an answer in the stand-up may touch
    named_challenges: dict[int, str] = field(default_factory=dict)

    def present(self) -> int:
        return sum(1 for u in self.users.values() if u.joined and (u.streams > 0 or not u.seen_stream))


def _output_schema(model: type[BaseModel]) -> dict[str, Any]:
    return roles._schema_of(model)  # noqa: SLF001


class DailyService:
    def __init__(self, rt: Runtime) -> None:
        self.rt = rt
        self.clock = DailyClock()
        self._live: dict[int, _Live] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._item_locks: dict[int, asyncio.Lock] = {}

    # ---- small helpers ---------------------------------------------------------------------

    def _ts(self) -> float:
        return self.clock.now().timestamp()

    def _at(self) -> str:
        return iso(self.clock.now())

    def _notify(self, live: _Live) -> None:
        old, live.changed = live.changed, asyncio.Event()
        old.set()

    def _say(
        self, live: _Live, kind: str, speaker: str, text: str, *, agent: str | None = None, ticket: int | None = None,
        in_progress: bool = False, data: dict[str, Any] | None = None,
    ) -> DailyEntry:
        entry = store.add_entry(
            self.rt.engine, live.id, at=self._at(), kind=kind, speaker=speaker, text=project_redactor(self.rt.project).text(text),
            agent=agent, ticket=ticket, in_progress=in_progress, data=data,
        )
        self._notify(live)
        return entry

    def _set_status(self, live: _Live, status: str, **fields: Any) -> None:
        store.update(self.rt.engine, live.id, status=status, **fields)
        self.rt.bus.daily(live.id, status)
        self._notify(live)

    def _presence(self, live: _Live) -> None:
        """Remember since when nobody is present (the grace period counts from here)."""
        if live.present() > 0:
            live.nobody_since = None
        elif live.nobody_since is None:
            live.nobody_since = self._ts()

    def _end_reason(self, live: _Live) -> str | None:
        if live.end_requested:
            return live.end_requested
        now = self._ts()
        if now - live.started >= MAX_DURATION_S:
            return "max_duration"
        if live.nobody_since is not None and now - live.nobody_since >= GRACE_S:
            return "no_users"
        return None

    # ---- reads -----------------------------------------------------------------------------

    def running(self) -> store.DailyRow | None:
        return store.running(self.rt.engine)

    @staticmethod
    def _waiting_names(live: "_Live") -> list[str]:
        names = {p.key: p.node_name for p in live.participants}
        return [names.get(k, k) for k in live.waiting_for]

    def state(self, daily_id: int) -> DailyState | None:
        row = store.get(self.rt.engine, daily_id)
        if row is None:
            return None
        live = self._live.get(daily_id)
        if live is None:
            return DailyState(status=row.status)  # type: ignore[arg-type]
        return DailyState(
            status=row.status, speaking=live.speaking, waiting_for=self._waiting_names(live), present=live.present(),  # type: ignore[arg-type]
        )

    def view(self, daily_id: int) -> DailyView | None:
        row = store.get(self.rt.engine, daily_id)
        state = self.state(daily_id)
        if row is None or state is None:
            return None
        base = store.summary_of(row)
        users = [{"user_id": k, "name": u.name, "joined": u.joined} for k, u in self._live[daily_id].users.items()] \
            if daily_id in self._live else store.users_of(row)
        return DailyView(
            **base.model_dump(), summary=row.summary, error=row.error, cost_usd=row.cost_usd,
            participant_list=store.participants_of(row), entries=store.entries_after(self.rt.engine, daily_id),
            item_list=store.items_of(row), users=users, recap=store.recap_of(row), state=state,
        )

    def live(self, daily_id: int) -> _Live | None:
        return self._live.get(daily_id)

    # ---- the calls of the owner's clients ----------------------------------------------------

    def recap_at(self, until: str) -> DailyRecap:
        """The "Since last daily" recap of a daily that starts at `until` (see `daily_store.window_start`)."""
        since, capped = store.window_start(self.rt.engine, datetime.fromisoformat(until))
        return facts.recap(self.rt, since, until, capped)

    def start(self, user_id: str, name: str) -> int:
        if self.rt.usage_limit.active():
            raise DailyError(409, "usage_limit", "Claude's usage limit is in effect; a daily starts after it resets")
        row = self.running()
        if row is not None:
            raise DailyError(409, "daily_running", "A daily is already running in this repo", id=row.id)
        started_at = self._at()
        recap = self.recap_at(started_at)
        found = facts.participants(self.rt, recap)
        if not found and not recap.happened():
            raise DailyError(409, "no_participants", NO_PARTICIPANTS)
        seat = facts.challenger_seat(self.rt, recap)  # speaks last; None with the toggle off
        if seat is not None:
            found = [*found, seat]
        users = {user_id: _User(name=name)}
        daily_id = store.create(
            self.rt.engine, started_at=started_at, started_by=name or user_id, participants=found,
            users=[{"user_id": user_id, "name": name}], recap=recap,
        )
        live = _Live(id=daily_id, participants=found, started=self._ts(), users=users, recap=recap)
        self._live[daily_id] = live
        self.rt.bus.daily(daily_id, "starting")
        self._spawn(live, self._main(live))
        return daily_id

    def _open_live(self, daily_id: int) -> _Live:
        live = self._live.get(daily_id)
        row = store.get(self.rt.engine, daily_id)
        if row is None:
            raise DailyError(404, "not_found", f"No daily {daily_id}")
        if live is None or row.status not in ("starting", "running"):
            raise DailyError(409, "not_running", "This daily is not running")
        return live

    def join(self, daily_id: int, user_id: str, name: str) -> None:
        live = self._open_live(daily_id)
        user = live.users.get(user_id)
        if user is not None and user.joined:
            return
        live.users[user_id] = _User(name=name or (user.name if user else ""))
        self._persist_users(live)
        self._presence(live)
        self._say(live, "system", "", f"{name or user_id} joined")
        live.inbox.set()

    def leave(self, daily_id: int, user_id: str) -> None:
        live = self._open_live(daily_id)
        user = live.users.get(user_id)
        if user is None or not user.joined:
            return
        user.joined = False
        self._persist_users(live)
        self._presence(live)
        self._say(live, "system", "", f"{user.name or user_id} left")
        live.inbox.set()

    def post_message(self, daily_id: int, user_id: str, name: str, text: str) -> DailyEntry:
        live = self._open_live(daily_id)
        user = live.users.get(user_id)
        if user is None or not user.joined:
            live.users[user_id] = _User(name=name)
            self._persist_users(live)
            self._presence(live)
        speaker = name or (user.name if user else "") or user_id
        entry = self._say(live, "user", speaker, text, data={"user_id": user_id})
        live.unanswered += 1
        live.inbox.set()
        return entry

    def end(self, daily_id: int, user_id: str) -> None:
        live = self._open_live(daily_id)
        live.end_requested = live.end_requested or "user"
        live.inbox.set()
        log.info("daily %s: ended by %s", daily_id, user_id)

    def stream_opened(self, daily_id: int, user_id: str | None) -> None:
        live = self._live.get(daily_id)
        user = live.users.get(user_id or "") if live is not None else None
        if live is None or user is None:
            return
        user.streams += 1
        user.seen_stream = True
        self._presence(live)
        self._notify(live)

    def stream_closed(self, daily_id: int, user_id: str | None) -> None:
        live = self._live.get(daily_id)
        user = live.users.get(user_id or "") if live is not None else None
        if live is None or user is None:
            return
        user.streams = max(0, user.streams - 1)
        self._presence(live)
        live.inbox.set()

    def _persist_users(self, live: _Live) -> None:
        store.update(
            self.rt.engine, live.id,
            users_json=json.dumps([{"user_id": k, "name": u.name, "joined": u.joined} for k, u in live.users.items()]),
        )

    def retry_summary(self, daily_id: int) -> None:
        row = store.get(self.rt.engine, daily_id)
        if row is None:
            raise DailyError(404, "not_found", f"No daily {daily_id}")
        if row.status != "summary_failed" or daily_id in self._live:
            raise DailyError(409, "not_failed", "The summary of this daily did not fail")
        if self.rt.usage_limit.active():
            raise DailyError(409, "usage_limit", "Claude's usage limit is in effect; retry after it resets")
        live = _Live(
            id=daily_id, participants=store.participants_of(row), started=self._ts(), ended_by=row.ended_by, recap=store.recap_of(row),
        )
        self._live[daily_id] = live
        self._set_status(live, "summarizing", error=None)
        self._say(live, "system", "", "Writing the summary again")
        self._spawn(live, self._retry(live))

    # ---- action items --------------------------------------------------------------------------

    def item_lock(self, daily_id: int) -> asyncio.Lock:
        return self._item_locks.setdefault(daily_id, asyncio.Lock())

    def decide_item(self, daily_id: int, item_id: str, **fields: Any) -> DailyItem:
        row = store.get(self.rt.engine, daily_id)
        if row is None:
            raise DailyError(404, "not_found", f"No daily {daily_id}")
        items = store.items_of(row)
        for i, item in enumerate(items):
            if item.id == item_id:
                items[i] = item.model_copy(update=fields)
                store.update(self.rt.engine, daily_id, items_json=json.dumps([x.model_dump(mode="json") for x in items]))
                return items[i]
        raise DailyError(404, "no_item", f"No action item {item_id}")

    # ---- lifecycle -----------------------------------------------------------------------------

    def _spawn(self, live: _Live, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro, name=f"mifal-daily-{live.id}")
        live.task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def interrupt_leftovers(self) -> int:
        """At the runtime's start: a daily still open died with the last server (never resumed)."""
        n = store.interrupt_open(self.rt.engine, self._at())
        if n:
            log.warning("daily: %s daily(ies) were left open by the last server; marked interrupted", n)
        return n

    async def shutdown(self) -> None:
        """Cancel the running dailies and wait for them; what they left open is `interrupted`."""
        tasks = list(self._tasks)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._live.clear()
        if tasks:  # a daily of another process (an observer's owner) is not ours to end
            self.interrupt_leftovers()

    async def _main(self, live: _Live) -> None:
        try:
            await self._conduct(live)
            await self._summarize(live)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the daily must end in a state a client can show
            log.exception("daily %s failed", live.id)
            self._finish(live, "summary_failed", error=f"The daily failed: {exc}")
        finally:
            self._done(live)

    async def _retry(self, live: _Live) -> None:
        try:
            await self._summarize(live)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("daily %s: the summary failed", live.id)
            self._finish(live, "summary_failed", error=f"The summary failed: {exc}")
        finally:
            self._done(live)

    def _done(self, live: _Live) -> None:
        live.speaking, live.waiting_for = None, []
        self._notify(live)
        if self._live.get(live.id) is live:
            del self._live[live.id]
        self._item_locks.pop(live.id, None)

    def _finish(self, live: _Live, status: str, **fields: Any) -> None:
        row = store.get(self.rt.engine, live.id)
        at = row.ended_at if row is not None and row.ended_at else self._at()
        live.speaking, live.waiting_for = None, []
        self._set_status(live, status, ended_at=at, ended_by=live.ended_by, **fields)

    # ---- the daily -----------------------------------------------------------------------------

    async def _ask(
        self, *, role: Any, agent_file: str, node_name: str, system: str, prompt: str, model_cls: type[M], model: str,
        tools: list[str], max_turns: int, timeout_s: int, budget: float, live: _Live,
    ) -> _Reply:
        """One agent call. A usage limit sets the account's limit and ends the daily; any other failure is returned."""
        rt = self.rt
        with tempfile.TemporaryDirectory(prefix="mifal-daily-") as tmp:
            req = AgentRequest(
                step_dir=Path(tmp), cwd=rt.project.root, role=role, agent_file=agent_file, node_name=node_name,
                system_prompt=system, prompt=project_redactor(rt.project).text(prompt), model=model, tools=tools,
                max_turns=max_turns, timeout_s=timeout_s, max_budget_usd=budget, output_schema=_output_schema(model_cls),
                ticket="daily", effort="low",
            )
            try:
                result = await rt.ports.agents.run(req, lambda _entry: None)  # a daily call's trace is not kept
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one failed call must not stop the daily
                log.exception("daily %s: the call of %s failed", live.id, node_name)
                return _Reply(error=f"The agent failed: {exc}")
        store.add_cost(rt.engine, live.id, result.cost_usd)
        if result.status == "usage_limited":
            rt.usage_limit.hit(result.limit_until)
            live.end_requested = live.end_requested or "usage_limit"
            return _Reply(error=result.error or "Claude's usage limit was reached", limited=True)
        if result.status != "ok":
            timed_out = result.status == "limit" and result.limit == "agent_timeout"
            error = f"Timed out after {timeout_s} s" if timed_out else (
                result.error or f"The agent ended with status {result.status}")
            return _Reply(error=error, timed_out=timed_out)
        rt.usage_limit.ok()
        try:
            return _Reply(data=model_cls.model_validate(result.structured))
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            where = ".".join(str(p) for p in first.get("loc", ()))
            return _Reply(error=f"Invalid answer ({where}): {first.get('msg', 'does not match the schema')}")

    async def _scrum(self, live: _Live, brief: str, model_cls: type[M]) -> _Reply:
        system, meta = prompts.agent_prompt(self.rt, prompts.SCRUM_FILE)
        live.speaking = "Scrum master"
        self._notify(live)
        try:
            return await self._ask(
                role="scrum_master", agent_file=prompts.SCRUM_FILE, node_name="Daily: Scrum master", system=system, prompt=brief,
                model_cls=model_cls, model=(meta.model if meta is not None and meta.model else prompts.MODEL),
                tools=roles.tools_for("scrum_master", meta), max_turns=SCRUM_TURNS, timeout_s=SCRUM_TIMEOUT_S,
                budget=SCRUM_BUDGET_USD, live=live,
            )
        finally:
            live.speaking = None

    def _transcript(self, live: _Live) -> list[DailyEntry]:
        return store.entries_after(self.rt.engine, live.id)

    async def _agent_turn(self, live: _Live, p: DailyParticipant, question: str) -> None:
        """One participant answers from its facts packet. A failure is a transcript entry; the daily goes on."""
        live.speaking = p.node_name
        self._notify(live)
        system, _meta = prompts.agent_prompt(self.rt, p.agent_file)
        seat = p.role == facts.CHALLENGER_ROLE
        brief = prompts.agent_wrapper(p, facts.packet(self.rt, p, live.recap), question, self._transcript(live)[-20:])
        try:
            reply = await self._ask(
                role="reviewer", agent_file=p.agent_file, node_name=f"Daily: {p.node_name}", system=system, prompt=brief,
                model_cls=ChallengerReportOut if seat else AgentReportOut, model=prompts.MODEL, tools=[], max_turns=AGENT_TURNS,  # the packet is all it needs; permission_mode dontAsk denies every unlisted tool
                timeout_s=AGENT_TIMEOUT_S, budget=AGENT_BUDGET_USD, live=live,
            )
        finally:
            live.speaking = None
        common: dict[str, Any] = {"agent": p.agent_file, "ticket": p.ticket}
        if reply.limited:
            self._say(live, "system", "", "Claude's usage limit was reached; the daily stops here")
        elif reply.data is None:
            self._say(
                live, "agent_failed", p.node_name, f"{p.node_name} could not report: {reply.error}", **common,
                data={"key": p.key, "error": reply.error, "timed_out": reply.timed_out},
            )
        else:
            out: AgentReportOut = reply.data
            named = self._named(live, out) if seat else []
            text = out.report.strip()
            if out.blockers.strip():
                text += f"\n\nBlockers: {out.blockers.strip()}"
            if out.next.strip():
                text += f"\n\nNext: {out.next.strip()}"
            if p.in_progress:
                text = f"In progress: {text}"
            self._say(
                live, "agent_report", p.node_name, text, in_progress=p.in_progress, **common,
                data={"key": p.key, "run_seq": p.run_seq, "blockers": out.blockers, "next": out.next,
                      **({"challenges": named} if seat else {})},
            )
        live.waiting_for = [k for k in live.waiting_for if k != p.key]
        self._notify(live)

    def _named(self, live: _Live, out: AgentReportOut) -> list[int]:
        """The ids the Challenger names: only real challenges, at most 3, kept so an answer can touch them."""
        from .. import challenges

        wanted = [n for n in dict.fromkeys(getattr(out, "challenges", []))]
        named: list[int] = []
        for n in wanted:
            try:
                row = challenges.get_challenge(self.rt.engine, n)
            except challenges.ChallengeError:
                continue  # an id the agent made up is not named
            named.append(n)
            live.named_challenges[n] = row.title
            if len(named) == facts.MAX_NAMED:
                break
        return named

    async def _apply_answers(self, live: _Live, answers: list[ChallengeAnswerOut]) -> None:
        """An accept or a dismissal said in the stand-up is applied to the card by code, never by the model: only a
        challenge the Challenger named, only with the toggle on. A refusal is a line of the transcript; the daily goes on."""
        from .. import challenges

        if not answers or not challenges.enabled(self.rt.project.home):
            return
        for a in answers:
            if a.id not in live.named_challenges:
                self._say(live, "system", "", f"Could not apply: #{a.id} was not named by the Challenger in this daily")
                continue
            speaker = self._said_by(live, a)
            if speaker is None:
                self._say(live, "system", "", f"Could not apply: no one said to {a.action} #{a.id}"
                          + (" and why" if a.action == "dismiss" else "") + " (say `accept #N` or `dismiss #N: reason`)",
                          data={"challenge": a.id, "action": a.action, "applied": False})
                continue
            who = f"user:{speaker}"
            try:
                if a.action == "accept":
                    await asyncio.to_thread(self._check_before_accept, a.id)  # a claim that no longer holds is not accepted
                    challenges.accept(self.rt.engine, a.id, self.clock.now(), who)
                else:
                    challenges.dismiss(self.rt.engine, a.id, self.clock.now(), who, a.reason)
            except challenges.ChallengeError as exc:
                self._say(live, "system", "", f"Could not apply: {exc.message}", data={"challenge": a.id, "action": a.action, "applied": False})
                continue
            done = "accepted" if a.action == "accept" else "dismissed"
            self._say(live, "system", "", f"Challenge #{a.id} {done}", data={"challenge": a.id, "action": a.action, "applied": True})

    def _check_before_accept(self, challenge_id: int) -> None:
        """#1447: the cases of a rule's card are computed again before the stand-up accepts it (`ClaimGone` = refused)."""
        from . import challenger_recheck, librarian

        def brain_of():
            env = self.rt._exec_env()  # noqa: SLF001
            repo = librarian.repo_name(env)
            return (librarian.vault_of(env), repo) if repo else None

        challenger_recheck.before_accept(challenger_recheck.Ctx(
            self.rt.engine, self.rt.paths, self.rt.project.home, self.clock.now(), brain_of), challenge_id)

    def _said_by(self, live: _Live, a: ChallengeAnswerOut) -> str | None:
        """Who asked for this answer: a person's message after the Challenger's report that tells mifal to do it (`accept #5`,
        `dismiss #5: reason`). A negation or a question does not count, and the newest message that says the action or its
        refusal for the card decides. None when no one did: a model's word alone changes no card."""
        entries = self._transcript(live)
        start = max((i for i, e in enumerate(entries) if e.kind == "agent_report" and "challenges" in (e.data or {})), default=-1)
        reason = " ".join(a.reason.lower().split())
        for e in reversed(entries[start + 1:]):
            if e.kind != "user":
                continue
            text = " ".join(e.text.lower().replace("\u2019", "'").replace("\u2018", "'").split())
            said = _says(text, a.action, a.id)
            if said is None:
                continue
            if not said:
                return None
            if a.action == "dismiss" and (not reason or reason not in text):
                continue
            return e.speaker or "stand-up"
        return None

    def _resolve(self, live: _Live, key: str) -> DailyParticipant | None:
        want = key.strip().lower()
        for p in live.participants:
            if want in (p.key.lower(), p.node_name.lower(), p.agent_name.lower(), p.agent_file.lower()):
                return p
        return None

    async def _conduct(self, live: _Live) -> None:
        self._set_status(live, "running")
        opening = await self._scrum(live, prompts.opening_brief(live.participants, live.recap), ScrumTurnOut)
        if opening.data is not None:
            self._say(live, "scrum_master", "Scrum master", opening.data.say)
        elif not opening.limited:
            self._say(live, "system", "", f"The scrum master could not open the daily: {opening.error}")
        for p in live.participants:
            live.ended_by = live.ended_by or self._end_reason(live)
            if live.ended_by:
                return
            where = f"#{p.ticket} {p.title}" if p.ticket is not None else "the repository run"
            question = f"{p.node_name}, you are up on {where}. What did you do, what is next, is anything blocking you?"
            self._say(live, "scrum_master", "Scrum master", question, agent=p.agent_file, ticket=p.ticket, data={"to": p.key})
            live.waiting_for = [p.key]
            await self._agent_turn(live, p, question)
        await self._converse(live)

    async def _converse(self, live: _Live) -> None:
        need_turn = True
        while True:
            live.ended_by = live.ended_by or self._end_reason(live)
            if live.ended_by:
                return
            if live.turns >= MAX_TURNS:
                live.ended_by = "max_turns"
                return
            if not (need_turn or live.unanswered):
                await self._idle(live)
                continue
            fresh = live.unanswered > 0
            live.unanswered, live.turns = 0, live.turns + 1
            reply = await self._scrum(
                live, prompts.turn_brief(
                    live.participants, self._transcript(live), live.turns, MAX_TURNS, fresh, live.recap, sorted(live.named_challenges.items()),
                ), ScrumTurnOut,
            )
            if reply.data is None:
                if reply.limited:
                    live.ended_by = "usage_limit"
                else:
                    self._say(live, "system", "", f"The scrum master could not answer: {reply.error}")
                    live.ended_by = "error"
                return
            turn: ScrumTurnOut = reply.data
            await self._apply_answers(live, turn.answers)
            self._say(live, "scrum_master", "Scrum master", turn.say)
            need_turn = False
            asked = [(p, a.question) for a in turn.ask if (p := self._resolve(live, a.agent)) is not None][:3]
            live.waiting_for = [p.key for p, _q in asked]
            for p, question in asked:
                live.ended_by = live.ended_by or self._end_reason(live)
                if live.ended_by:
                    break
                self._say(live, "scrum_master", "Scrum master", question, agent=p.agent_file, ticket=p.ticket, data={"to": p.key})
                await self._agent_turn(live, p, question)
                need_turn = True
            live.waiting_for = []
            if live.ended_by:
                return
            if turn.end and not live.unanswered:
                live.ended_by = "scrum_master"
                return

    async def _idle(self, live: _Live) -> None:
        """Wait for a message, an end, a presence change, or the grace period or the length cap to run out."""
        live.inbox.clear()
        if live.unanswered or self._end_reason(live):
            return
        now = self._ts()
        limit = live.started + MAX_DURATION_S - now
        if live.nobody_since is not None:
            limit = min(limit, live.nobody_since + GRACE_S - now)
        self._notify(live)  # the state frame: nobody speaks, nobody is waited for
        await self.clock.wait(live.inbox, max(0.0, limit))

    async def _summarize(self, live: _Live) -> None:
        self._set_status(live, "summarizing")
        self._say(live, "system", "", "The daily is over. Writing the summary.")
        if self.rt.usage_limit.active():
            self._finish(live, "summary_failed", error="Claude's usage limit is in effect; retry the summary after it resets")
            return
        reply = await self._scrum(live, prompts.summary_brief(live.participants, self._transcript(live), live.recap), ScrumSummaryOut)
        if reply.data is None:
            if reply.limited:
                live.ended_by = live.ended_by or "usage_limit"
            self._finish(live, "summary_failed", error=reply.error or "The summary could not be written")
            return
        out: ScrumSummaryOut = reply.data
        redact = project_redactor(self.rt.project).text
        items = [
            DailyItem(id=f"i{n}", title=redact(it.title), body=redact(it.body), why=redact(it.why))
            for n, it in enumerate(out.action_items[:MAX_ITEMS], 1) if isinstance(it, ActionItemOut)
        ]
        self._finish(
            live, "done", summary=redact(out.summary), error=None,
            items_json=json.dumps([i.model_dump(mode="json") for i in items]),
        )
