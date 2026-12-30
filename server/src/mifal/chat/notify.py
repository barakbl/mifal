"""Telegram pushes for the attention list (#241, docs/chat.md "Notifications").

`Hub.refresh_attention` hands every rebuilt list to `Notifier.on_attention`: that is the one definition of "an item
appeared / left" (docs/attention.md). What was sent is kept in the home database (`settings` key `chat_attention`),
so a restart sends nothing twice. The buttons call the same runtime methods as the app's buttons."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException

from .. import blind_pick, question_shape
from ..home import home_engine
from ..runtime import web_access as wa_mod
from ..runtime.engine import NotWaiting, WorkflowInactive
from ..runtime.ports import GitHubError
from ..schemas import AnswerReviewRequest, AttentionItem, AttentionList, WebChoice
from ..settings import get_setting, set_setting
from .base import Button, ChatService, IncomingMessage, Reply

if TYPE_CHECKING:
    from ..hub import Hub
    from .core import ChatController

log = logging.getLogger("mifal.chat")

STORE_KEY = "chat_attention"
#: what was sent about the manager's automatic actions: per repo the newest event seen and the causes already told
ACTIONS_KEY = "chat_manager_actions"
NOTES_KEY = "chat_umbrella_notes"
KEEP_CAUSES = 200
#: attention kind -> the ChatSettings switch
SWITCHES = {
    "question": "notify_question", "environment": "notify_environment", "run_failed": "notify_run_failed",
    "merge_failed": "notify_merge_failed", "needs_review": "notify_needs_review",
    "base_red": "notify_base_red", "usage_limit": "notify_usage_limit",
    "more_time": "notify_question",  # #1405: a step that needs more time waits for a person like a question
    "web_access": "notify_question",  # #713: an agent asks for a host: it waits for an answer like a question
    "author_ok": "notify_question",  # #1471: a ticket of another author waits for the owner's OK like a question
    "design_check": "notify_run_failed",  # an umbrella closed without its design check (#1268): the owner decides
    "umbrella_turn": "notify_run_failed",  # an autonomous umbrella is ready for the owner (#1532): as urgent as a stuck one
    "umbrella_stuck": "notify_run_failed",  # a stuck umbrella final stage needs the owner like a failed run
    "challenge": "notify_run_failed",  # a Challenger card (#1208) is a decision for the owner
    "stub": "notify_run_failed",  # an orphaned stub (#651) needs a decision like a failed run
    "brain_recurring": "notify_run_failed",  # "fix the source" (#1041): a decision for the owner, like a manager item
    "net_result": "notify_needs_review",  # #1480: the safety net has a result: a look, not an emergency
    "agents_killed": "notify_run_failed",  # several agents stopped from outside (#1490): the owner should know
    "manager": "notify_run_failed",  # the manager's suggestion replaces the plain item a failed run would push (#411)
}
HOLD_NOTIFY_AFTER_S = 300.0  # a PR held for the owner is pushed once the hold is this old (#1186): a quick clear is no news
BURST_MAX = 5  # more new items than this within BURST_WINDOW_S become one summary message
BURST_WINDOW_S = 60.0
ABSENT_PASSES = 2  # an item must be missing from this many lists in a row before its message is edited
MAX_TRIES = 3  # sends of an item that failed for a chat
KEEP_RESOLVED_S = 14 * 86400
KEEP_MAX = 500
SUMMARY_LINES = 15
MAX_ANSWER = 8000  # AnswerReviewRequest.note
HANDLED = "Nothing to do: this was already handled"
RESOLVED_NOTE = "Handled: this no longer waits for you."
_EMOJI = {"question": "❓", "environment": "🛠", "run_failed": "❌", "merge_failed": "⚠️", "needs_review": "👀", "base_red": "🚦", "usage_limit": "⏸", "manager": "🧭", "brain_recurring": "🔁", "stub": "🪧", "web_access": "🌐", "more_time": "⏳", "umbrella_stuck": "🧱", "umbrella_turn": "🏁", "design_check": "🎨", "challenge": "🤔", "lab": "🧪", "agents_killed": "🛑", "net_result": "🕸", "author_ok": "🙋"}
_LABEL = {"question": "Question", "environment": "Environment problem", "run_failed": "Run failed",
          "merge_failed": "Merge failed", "needs_review": "Needs review", "base_red": "Main is red", "usage_limit": "Claude usage limit", "manager": "Manager", "brain_recurring": "Fix the source", "stub": "Orphaned stub", "web_access": "Web access", "more_time": "More time", "umbrella_stuck": "Umbrella stuck", "umbrella_turn": "Umbrella ready for you", "design_check": "Design check missing", "challenge": "Challenge", "lab": "Lab", "agents_killed": "Agents stopped from outside", "net_result": "Safety net", "author_ok": "Waiting for your OK"}
ENDED_NOTE = "mifal resumed: the Claude usage limit is over."


def _cut(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---- the store -----------------------------------------------------------------------------------


def _load(hub: Hub) -> dict[str, Any]:
    raw = get_setting(home_engine(hub.home), STORE_KEY)
    data = raw if isinstance(raw, dict) else {}
    items = data.get("items")
    return {"items": items if isinstance(items, dict) else {}, "seen_init": bool(data.get("seen_init"))}


def _save(hub: Hub, data: dict[str, Any]) -> None:
    resolved = sorted((k for k, v in data["items"].items() if v.get("state") == "resolved"),
                      key=lambda k: data["items"][k].get("at", 0))
    now = time.time()
    drop = {k for k in resolved if now - data["items"][k].get("at", 0) > KEEP_RESOLVED_S}
    drop |= set(resolved[: max(0, len(data["items"]) - KEEP_MAX)])
    for k in drop:
        del data["items"][k]
    set_setting(home_engine(hub.home), STORE_KEY, data)


def _cause(item: AttentionItem) -> str:
    """The cause of an item: a manager item and the plain item it replaces share it (#782)."""
    from ..runtime.manager.detect import attention_cause_key  # runtime imports chat: import late

    if item.kind in ("manager", "brain_recurring") and item.problem_key:
        return item.problem_key
    return attention_cause_key(item)


def _entry(item: AttentionItem, head: str = "") -> dict[str, Any]:
    return {"repo": item.repo, "issue": item.issue_number, "kind": item.kind, "head": head, "cause": _cause(item),
            "msgs": [], "failed": [],
            "tries": 0, "state": "open", "missing": 0, "at": time.time()}


# ---- the messages --------------------------------------------------------------------------------


def _head(item: AttentionItem) -> str:
    if item.issue_number is None:  # an item of the account, not of a ticket (the usage limit)
        return f"{_EMOJI[item.kind]} {_LABEL[item.kind]}"
    ref = f"#{item.issue_number} " if item.issue_number is not None else ""
    return f"{_EMOJI[item.kind]} {_LABEL[item.kind]} · {ref}{_cut(item.title, 80)}".strip()


def _recommended(q: Any) -> Any:
    """The recommended option of a Planner question (named by id or label), or None."""
    return next((o for o in q.options if q.recommended in (o.id, o.label)), None) if q.recommended else None


def _question_rows(item: AttentionItem, review: Any, all_shown: bool = True) -> tuple[tuple[Button, ...], ...]:
    """Issue #623: the Planner's options as buttons (the recommended one starred). One question: a button per option.
    Several: only "Accept all recommended", and only when every question has a recommendation. A question with the new
    shape (#1474) has no star on its answers (the pick is said last, in the text) and its labels may be 60 characters;
    "Accept all recommended" is left out when some question was not shown (nobody accepts what they did not read)."""
    items = list(getattr(review, "question_items", None) or [])
    if not items or any(not q.options for q in items):
        return ()
    shaped = any(question_shape.is_shaped(q) for q in items)
    rnd = getattr(review, "picks", None)
    if rnd is not None:  # #1473: answer first: the options in the stored order, no star, no "Accept all recommended"
        j = _next_open(items, rnd) if rnd.state == "first" else None
        return tuple(_pick_rows(item, items[j], j, len(items) > 1, rnd.questions[j].not_sure, False)) if j is not None else ()
    rows: list[tuple[Button, ...]] = []
    if len(items) == 1:
        star = lambda o: "" if shaped or _recommended(items[0]) is not o else "⭐ "  # noqa: E731
        rows += [
            (Button(f"{star(o)}{_cut(o.label, question_shape.LABEL_MAX if shaped else 40)}", f"i:{item.id}:q{k}"),)
            for k, o in enumerate(items[0].options)
        ]
    if all_shown and all(_recommended(q) is not None for q in items):
        rows.append((Button("✅ Accept all recommended" if shaped else "⭐ Accept all recommended", f"i:{item.id}:qa"),))
    return tuple(rows)


def _next_open(items: list[Any], rnd: Any) -> int | None:
    """The first question without a first pick (one is asked at a time in Telegram), or None."""
    by = {qp.id: qp for qp in rnd.questions}
    return next((j for j, q in enumerate(items) if (qp := by.get(q.id)) is not None and qp.first is None), None)


def _pick_rows(item: AttentionItem, q: Any, j: int, many: bool, not_sure: bool, reasons: bool) -> list[tuple[Button, ...]]:
    """Question j's options as buttons (the stored order, no star), then "Not sure" until it was used, then its reasons.
    One question: `<k>`, `n`, `r<i>`. Several: `p<j>.<k>`, `n<j>`, `r<j>.<i>`."""
    rows = [(Button(_cut(o.label, question_shape.LABEL_MAX), f"i:{item.id}:q" + (f"p{j}.{k}" if many else f"{k}")),) for k, o in enumerate(q.options)]
    if not not_sure:
        rows.append((Button("🤔 Not sure, show me", f"i:{item.id}:q" + (f"n{j}" if many else "n")),))
    if reasons:
        rows += [(Button(blind_pick.reason_text(r), f"i:{item.id}:q" + (f"r{j}.{i}" if many else f"r{i}")),) for i, r in enumerate(blind_pick.REASONS)]
    return rows


#: the whole Telegram message stays under this (telegram.py splits at 3,072 and puts the buttons on the last part)
MESSAGE_BUDGET = 3000
MANAGER_TEXT_MAX = 900


def _question_block(q: Any, number: int, many: bool, skip: tuple[str, ...]) -> str:
    """One question as text: the parts in order (an old question is its one line)."""
    body = question_shape.lines(q, skip=skip) if question_shape.is_shaped(q) else [q.question.strip()]
    if not many:
        return "\n".join(body)
    return "\n".join([f"{number}. {body[0]}", *(f"   {x}" for x in body[1:])])


def questions_text(items: list[Any], budget: int) -> tuple[str, bool]:
    """The questions for a Telegram message within `budget` characters, and whether every question is shown (#1474).
    Over the limit, every question drops, in this order: Where we are, Why it matters, the change line, What. Answers are
    never dropped or shortened. If it is still too long, as many whole questions as fit, then a line that points to mifal."""
    many = len(items) > 1
    skip: tuple[str, ...] = ()
    blocks: list[str] = []
    for n in range(len(question_shape.DROP_ORDER) + 1):
        skip = question_shape.DROP_ORDER[:n]
        blocks = [_question_block(q, i, many, skip) for i, q in enumerate(items, 1)]
        text = "\n\n".join(blocks)
        if len(text) <= budget:
            return text, True
    shown: list[str] = []
    for k, block in enumerate(blocks):
        more = f"\n\n{len(blocks) - k - 1} more question{'s' if len(blocks) - k - 1 != 1 else ''}: open the run in mifal."
        if len("\n\n".join([*shown, block]) + more) > budget:
            break
        shown.append(block)
    if not shown:  # one question is longer than the whole message: cut it rather than send nothing
        return _cut(blocks[0], budget - 60) + f"\n\n{len(blocks)} question(s): open the run in mifal.", False
    left = len(blocks) - len(shown)
    return "\n\n".join(shown) + f"\n\n{left} more question{'s' if left != 1 else ''}: open the run in mifal.", False


def _web_text(asked: list[Any]) -> str:
    """The web access request: the host and exact URL, who asked and the agent's quoted reason. The reason is the agent's
    own text: it is shown in quotes as its words, never as an instruction."""
    lines = []
    for q in asked:
        who = " / ".join(x for x in (q.role, q.node_name) if x)
        line = f"{q.host}" + (f"\n  {_cut(q.url, 300)}" if q.url and q.url != q.host else "")
        line += f"\n  asked by {who or 'the agent'}" + (" (in the plan)" if q.source == "plan" else "")
        if q.reason:
            line += f"\n  The agent says: “{_cut(q.reason.replace('“', '').replace('”', ''), 200)}”"
        lines.append(line)
    return "An agent asks to read:\n\n" + "\n\n".join(lines)


def _web_rows(item: AttentionItem, asked: list[Any]) -> tuple[tuple[Button, ...], ...]:
    """Allow for this run / Always allow / Deny for every open host; `*.suffix` too when one host has a subdomain."""
    def b(label: str, act: str) -> Button:
        return Button(label, f"i:{item.id}:{act}")

    rows = [(b("✅ Allow for this run", "wr"),), (b("📌 Always allow", "wa"),)]
    pattern = wa_mod.suggest_pattern(asked[0].host) if len(asked) == 1 else None
    if pattern:
        rows.append((b(f"📌 Always {pattern}", "ws"),))
    rows.append((b("🚫 Deny", "wd"),))
    return tuple(rows)


def _buttons(
    item: AttentionItem, pr_url: str | None, review: Any = None, asked: list[Any] | None = None, all_shown: bool = True,
) -> tuple[tuple[Button, ...], ...]:
    def b(label: str, act: str) -> Button:
        return Button(label, f"i:{item.id}:{act}")

    if item.kind in ("usage_limit", "more_time", "agents_killed", "author_ok"):  # more_time (#1405): only a person in mifal answers
        return ()
    if item.kind in ("manager", "brain_recurring"):  # one button per option (the recommended one starred), then Dismiss
        rows = tuple(
            (b(f"{'⭐ ' if o.recommended else ''}{_cut(o.label, 40)}", f"o{o.index}"),) for o in item.options
        )
        more = ((b("⬆️ Send back with Opus", "m"),),) if item.coder_model is not None else ()
        return (*rows, *more, (b("🚫 Dismiss", "d"),))
    if item.kind == "web_access":
        return _web_rows(item, asked or [])
    if item.kind == "question":
        return (*_question_rows(item, review, all_shown), (b("✍️ Answer", "a"),))
    if item.kind == "environment":
        return ((b("🔁 Retry", "r"), b("✍️ Answer", "a")),)
    if item.kind == "run_failed":
        return ((b("🔁 Retry", "r"),),)
    if item.kind == "merge_failed":
        return ((b("🔗 Retry merge", "m"),),)
    if item.kind == "base_red":
        return ((b("🔁 Re-run failed jobs", "b"), b("➡️ Merge anyway", "o")),)
    row = [b("👀 Mark reviewed", "v")]
    if pr_url:
        row.append(Button("🔎 Open PR", url=pr_url))
    return (tuple(row),)


def _epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)).timestamp()


def _is_hold_problem(hub: Hub, item: AttentionItem) -> bool:
    """The manager's item is for a PR held for the owner. Blocking (reads the repo's DB): call it off the event loop."""
    from ..runtime.manager import store  # runtime imports chat: import late

    if not item.problem_key:
        return False
    try:
        row = store.get_problem(hub.get(item.repo).engine, item.problem_key)
    except Exception:  # noqa: BLE001 - unknown: push as before
        log.info("chat: could not read the manager problem of an attention item")
        return False
    return row is not None and row.kind in store.HOLD_KINDS


def build_message(hub: Hub, item: AttentionItem) -> Reply:
    """The message of one item. Blocking (reads run.json): call it off the event loop."""
    record = None
    pr_url: str | None = None
    try:
        ctx = hub.get(item.repo)
        if ctx.runtime is not None and item.issue_number is not None and item.run_seq is not None:
            record = ctx.runtime.index.load(str(item.issue_number), item.run_seq)
    except Exception:  # noqa: BLE001 - the list's own summary is enough
        log.info("chat: could not read the run of an attention item")
    lines = [_head(item), item.repo_name]
    body = item.summary
    step = None
    if record is not None:
        step = next((s for s in record.steps if s.id == record.waiting_step), None)
    review = blind_pick.redact_review(step.review, True) if step is not None else None  # #1473: the owner's own surface
    asked = [q for q in record.web_requests if q.status == "open"] if record is not None else []
    all_shown = True
    shaped = [q for q in (review.question_items if review is not None and item.kind == "question" else item.questions)
              if question_shape.is_shaped(q)]
    if item.kind == "question" and review is not None:
        if shaped:  # #1474: the parts in order, within the length of one message
            head_len = len("\n".join(lines)) + 4
            body, all_shown = questions_text(list(review.question_items), MESSAGE_BUDGET - head_len)
        elif review.questions:
            body = "\n".join(f"{i}. {q}" for i, q in enumerate(review.questions, 1))
        else:
            body = review.instructions or review.change_md or body
    elif item.kind == "web_access" and record is not None:
        body = _web_text(asked)
    elif item.kind == "environment" and review is not None and review.diagnosis_md:
        body = review.diagnosis_md
    elif item.kind == "run_failed" and record is not None:
        failed = next((s for s in reversed(record.steps) if s.status == "failed"), None)
        reason = record.error.message if record.error is not None else ""
        body = (f"Failed at: {failed.node_name}\n" if failed is not None else "") + (reason or item.summary)
    elif item.kind in ("manager", "brain_recurring"):
        body = "\n".join([
            item.summary, "",
            *(f"{o.index + 1}. {'⭐ ' if o.recommended else ''}{o.label}" + (f": {o.why}" if o.why else "")
              for o in item.options),
            *(["", item.forecast] if item.forecast else []),
        ])
        if shaped:  # #1474: the questions first, then the manager's text cut short
            head_len = len("\n".join(lines)) + 4
            asking, _ = questions_text(list(item.questions), MESSAGE_BUDGET - head_len - MANAGER_TEXT_MAX - 2)
            body = asking + "\n\n" + _cut(body, MANAGER_TEXT_MAX)
    elif item.kind == "needs_review":
        risk = record.risk.level if record is not None and record.risk is not None else "unknown"
        pr = record.pr if record is not None else None
        pr_url = pr.url if pr is not None else None
        title = record.issue.title if record is not None and record.issue is not None else item.title
        body = f"{item.summary}\n\nPR: {title}\nRisk: {risk}" + (f"\nPR #{pr.number}" if pr is not None else "")
    lines += ["", body if shaped else _cut(body, 3000)]
    return Reply("\n".join(lines) if shaped else _cut("\n".join(lines), 3500), _buttons(item, pr_url, review, asked, all_shown))


def summary_reply(items: list[AttentionItem]) -> Reply:
    lines = [f"📬 {len(items)} items need you", ""]
    for i in items[:SUMMARY_LINES]:
        ref = f"#{i.issue_number} " if i.issue_number is not None else ""
        lines.append(f"{ref}{_cut(i.title, 60)} - {_LABEL[i.kind].lower()}")
    if len(items) > SUMMARY_LINES:
        lines.append(f"... and {len(items) - SUMMARY_LINES} more")
    lines += ["", "Send /status to see them."]
    return Reply("\n".join(lines))


# ---- pushing -------------------------------------------------------------------------------------


class Notifier:
    def __init__(self, hub: Hub, clock: Callable[[], float] = time.monotonic, now: Callable[[], float] = time.time) -> None:
        self.hub = hub
        self._clock = clock
        self._now = now  # wall clock (epoch seconds): the age of a hold is read from the item's `since`
        self._lock = asyncio.Lock()
        self._recent: deque[float] = deque()  # when new items were detected (the burst window)

    async def on_attention(
        self, lst: AttentionList, services: dict[str, ChatService], allowed: Callable[[str], frozenset[str]],
        switches: dict[str, bool],
    ) -> None:
        """One pass over a freshly built list. Never raises for a chat that fails."""
        if not services:
            return
        async with self._lock:
            data = _load(self.hub)
            current = {i.id: i for i in lst.items if i.kind in SWITCHES}
            if not data["seen_init"]:  # first start with this feature: what waits now is not news
                for item in current.values():
                    data["items"][item.id] = {**_entry(item), "state": "open"}
                data["seen_init"] = True
                _save(self.hub, data)
                return
            targets = [(n, c) for n in services for c in sorted(allowed(n))]
            await self._resolve(data, current, services)
            if targets:
                await self._retry_failed(data, current, services, targets)
                told = {e["cause"] for e in data["items"].values() if e.get("cause")}  # sent or handled, any state
                new = []
                for i in current.values():
                    if i.id in data["items"] or not switches.get(i.kind):
                        continue
                    if await self._too_fresh(i):  # not recorded: a later pass sends it once the hold is old enough
                        continue
                    cause = _cause(i)
                    if cause in told:  # the same cause under another item (manager <-> plain): one push
                        data["items"][i.id] = {**_entry(i), "state": "open"}
                        continue
                    told.add(cause)
                    new.append(i)
                await self._send_new(data, new, services, targets)
            _save(self.hub, data)

    async def _too_fresh(self, item: AttentionItem) -> bool:
        """A PR held for the owner (the plain item or the manager's item for it) younger than `HOLD_NOTIFY_AFTER_S`."""
        if item.kind == "manager":
            if not await self.hub._io(_is_hold_problem, self.hub, item):  # noqa: SLF001
                return False
        elif item.kind != "needs_review":
            return False
        since = _epoch(item.since)
        return since is not None and self._now() - since < HOLD_NOTIFY_AFTER_S

    async def on_manager_actions(
        self, services: dict[str, ChatService], allowed: Callable[[str], frozenset[str]], switches: dict[str, bool],
    ) -> None:
        """One message for every action the board manager did by itself (docs/manager.md, "Visibility"), with an Undo
        button when it can be taken back. An event is told once (the newest one seen is kept per repo, so a restart
        sends nothing twice); a second automatic action of the same kind on the same cause is not told again. What
        already happened when a repo was first seen is not news. Never raises for a chat that fails."""
        if not services:
            return
        async with self._lock:
            engine = home_engine(self.hub.home)
            raw = get_setting(engine, ACTIONS_KEY)
            data: dict[str, Any] = raw if isinstance(raw, dict) else {}
            repos: dict[str, Any] = data.get("repos") if isinstance(data.get("repos"), dict) else {}
            targets = [(n, c) for n in services for c in sorted(allowed(n))]
            changed = False
            for ctx in self.hub.contexts():
                known = repos.get(ctx.id)
                since = int(known.get("mark") or 0) if isinstance(known, dict) else 0
                try:
                    events = await self.hub._io(_auto_actions, ctx.engine, since)  # noqa: SLF001
                except Exception:  # noqa: BLE001 - a repo without the manager's tables is skipped
                    log.exception("chat: could not read the manager's actions of repo %s", ctx.id)
                    continue
                state = repos.get(ctx.id)
                if not isinstance(state, dict):
                    repos[ctx.id] = {"mark": max((e.id or 0 for e in events), default=0), "causes": []}
                    changed = True
                    continue
                mark = int(state.get("mark") or 0)
                causes: list[str] = list(state.get("causes") or [])
                for e in (e for e in events if (e.id or 0) > mark):
                    cause = f"{e.problem_key}|{_event_data(e).get('action')}"
                    state["mark"], changed = e.id or 0, True
                    if cause in causes or not switches.get("manager") or not targets:
                        continue
                    causes.append(cause)
                    await self._deliver({"msgs": [], "failed": []}, _action_reply(ctx.id, e), services, targets)
                state["causes"] = causes[-KEEP_CAUSES:]
            if changed:
                data["repos"] = repos
                set_setting(engine, ACTIONS_KEY, data)

    async def on_umbrella_notes(
        self, services: dict[str, ChatService], allowed: Callable[[str], frozenset[str]], switches: dict[str, bool],
    ) -> None:
        """#1529: the notes an autonomous umbrella leaves in its money row (the start message, the 80% message), each told
        once. The ids sent are kept in the home settings, so a restart sends nothing twice. It follows the same switch as a
        stuck umbrella. Never raises for a chat that fails."""
        if not services:
            return
        from ..runtime import umbrella_money

        async with self._lock:
            engine = home_engine(self.hub.home)
            raw = get_setting(engine, NOTES_KEY)
            sent: list[str] = [str(x) for x in raw] if isinstance(raw, list) else []
            targets = [(n, c) for n in services for c in sorted(allowed(n))]
            changed = False
            for ctx in self.hub.contexts():
                try:
                    found = await self.hub._io(  # noqa: SLF001
                        lambda e=ctx.engine: [(n, umbrella_money.read(e, n).get("notes", [])) for n in umbrella_money.umbrellas_with_notes(e)])
                except Exception:  # noqa: BLE001 - a repo without the tables is skipped
                    log.exception("chat: could not read the umbrella notes of repo %s", ctx.id)
                    continue
                for number, notes in found:
                    for note in notes:
                        key = f"{ctx.id}|{number}|{note.get('id')}"
                        if key in sent:
                            continue
                        if not switches.get("umbrella_stuck") or not targets:
                            continue
                        sent.append(key)
                        changed = True
                        await self._deliver({"msgs": [], "failed": []}, Reply(f"💵 Umbrella #{number}: {_cut(str(note.get('text') or ''), 300)}"), services, targets)
            if changed:
                set_setting(engine, NOTES_KEY, sent[-KEEP_CAUSES * 5:])

    async def _resolve(self, data: dict[str, Any], current: dict[str, AttentionItem],
                       services: dict[str, ChatService]) -> None:
        for item_id, e in data["items"].items():
            if e.get("state") != "open":
                continue
            if item_id in current:
                e["missing"] = 0
                continue
            e["missing"] = e.get("missing", 0) + 1
            if e["missing"] < ABSENT_PASSES:
                continue
            e["state"], e["at"] = "resolved", time.time()
            if e.get("kind") == "usage_limit":  # the limit is over: a message of its own (an edit does not notify)
                await self._send_ended(e, services)
                continue
            for name, chat_id, mid in e.get("msgs", []):
                svc = services.get(name)
                if svc is None or not mid:
                    continue
                try:
                    await svc.edit_notification(chat_id, mid, f"{e.get('head', '')}\n\n{RESOLVED_NOTE}".strip())
                except Exception as exc:  # noqa: BLE001 - the message keeps its buttons; a press says "handled"
                    log.warning("chat %s: could not edit a message: %s", name, type(exc).__name__)

    async def _send_ended(self, e: dict[str, Any], services: dict[str, ChatService]) -> None:
        """The end of a Claude usage limit: one message to the chats that got the start message."""
        for name, chat_id, _mid in e.get("msgs", []):
            svc = services.get(name)
            if svc is None:
                continue
            try:
                await svc.send_notification(chat_id, Reply(f"▶️ {ENDED_NOTE}"))
            except Exception as exc:  # noqa: BLE001 - one unreachable chat must not stop the others
                log.warning("chat %s: could not notify %s: %s", name, chat_id, type(exc).__name__)

    async def _deliver(self, e: dict[str, Any], reply: Reply, services: dict[str, ChatService],
                       chats: list[tuple[str, str]]) -> None:
        failed: list[list[str]] = []
        for name, chat_id in chats:
            svc = services.get(name)
            if svc is None:
                continue
            try:
                mid = await svc.send_notification(chat_id, reply)
            except Exception as exc:  # noqa: BLE001 - one unreachable chat must not stop the others
                log.warning("chat %s: could not notify %s: %s", name, chat_id, type(exc).__name__)
                failed.append([name, chat_id])
                continue
            e["msgs"].append([name, chat_id, mid or ""])
        e["failed"] = failed
        e["tries"] = e.get("tries", 0) + (1 if failed else 0)

    async def _send_new(self, data: dict[str, Any], new: list[AttentionItem], services: dict[str, ChatService],
                        targets: list[tuple[str, str]]) -> None:
        if not new:
            return
        now = self._clock()
        while self._recent and now - self._recent[0] >= BURST_WINDOW_S:
            self._recent.popleft()
        burst = len(self._recent) + len(new) > BURST_MAX
        self._recent.extend([now] * len(new))
        if burst:
            e: dict[str, Any] = {"msgs": [], "failed": []}
            await self._deliver(e, summary_reply(new), services, targets)
            for item in new:
                data["items"][item.id] = _entry(item)  # sent as part of the summary: no message of its own
            return
        for item in new:
            reply = await self.hub._io(build_message, self.hub, item)  # noqa: SLF001
            e = _entry(item, reply.text.split("\n", 1)[0])
            await self._deliver(e, reply, services, targets)
            data["items"][item.id] = e

    async def _retry_failed(self, data: dict[str, Any], current: dict[str, AttentionItem],
                            services: dict[str, ChatService], targets: list[tuple[str, str]]) -> None:
        for item_id, e in data["items"].items():
            item = current.get(item_id)
            if item is None or e.get("state") != "open" or not e.get("failed") or e.get("tries", 0) >= MAX_TRIES:
                continue
            chats = [(n, c) for n, c in map(tuple, e["failed"]) if (n, c) in targets]
            if not chats:
                continue
            reply = await self.hub._io(build_message, self.hub, item)  # noqa: SLF001
            await self._deliver(e, reply, services, chats)


# ---- the manager's automatic actions ---------------------------------------------------------------


def _event_data(event: Any) -> dict[str, Any]:
    from ..runtime.manager import store

    return store.data_of(event)


def _auto_actions(engine: Any, since_id: int = 0) -> list[Any]:
    """The `action` events the manager did by itself after `since_id`, oldest first. Blocking: call it off the event
    loop."""
    from ..runtime.manager import store

    return [e for e in store.events_of(engine, kinds=["action"], since_id=since_id) if store.data_of(e).get("auto") is True]


def _action_reply(repo: str, event: Any) -> Reply:
    undo = _event_data(event).get("undo")
    buttons: tuple[tuple[Button, ...], ...] = ()
    if isinstance(undo, dict) and undo.get("undoable"):
        buttons = ((Button("↩️ Undo", f"mu:{repo}:{event.id}"),),)
    return Reply(f"🧭 {_cut(event.text, 300)}", buttons)


async def handle_manager_undo(ctl: ChatController, args: list[str]) -> Reply:
    """`mu:<repo>:<event id>`: Undo of an automatic action. The same call as the app's Undo."""
    from ..runtime.manager import apply

    try:
        ctx = ctl.hub.get(args[0])
        message = await apply.undo_event(ctx, int(args[1]))
    except (IndexError, ValueError):
        return Reply(HANDLED)
    except apply.ApplyError as exc:
        return Reply(f"Not done: {exc.message}")
    return Reply(f"↩️ {message}")


# ---- the buttons ---------------------------------------------------------------------------------


def _pending_key(msg: IncomingMessage) -> str:
    return f"chat_answer:{msg.service}:{msg.user_id}"


def get_pending(hub: Hub, msg: IncomingMessage) -> dict[str, Any] | None:
    raw = get_setting(home_engine(hub.home), _pending_key(msg))
    return raw if isinstance(raw, dict) and raw.get("id") else None


def clear_pending(hub: Hub, msg: IncomingMessage) -> None:
    engine = home_engine(hub.home)
    if get_setting(engine, _pending_key(msg)):
        set_setting(engine, _pending_key(msg), None)


def _find(hub: Hub, item_id: str) -> tuple[dict[str, Any], AttentionItem] | None:
    """The stored entry and the item, only while the item still waits."""
    entry = _load(hub)["items"].get(item_id)
    if entry is None or entry.get("state") != "open":
        return None
    item = next((i for i in hub.attention(entry["repo"]).items if i.id == item_id), None)
    return (entry, item) if item is not None else None


def _titled(item: AttentionItem, text: str) -> Reply:
    return Reply(f"#{item.issue_number} {_cut(item.title, 80)}\n\n{text}")


async def _with_buttons(hub: Hub, item: AttentionItem, text: str) -> Reply:
    """`_titled`, with the item's own buttons: the tap edits the notification in place, so it must keep them."""
    built = await hub._io(build_message, hub, item)  # noqa: SLF001
    return Reply(_titled(item, text).text, built.buttons)


async def handle_callback(ctl: ChatController, msg: IncomingMessage, kind: str, args: list[str]) -> Reply:
    """`i:<id>:<act>` (a button of a notification), `iy:<id>` (send the confirmed answer), `in:<id>` (cancel)."""
    hub = ctl.hub
    item_id = args[0] if args else ""
    found = await hub._io(_find, hub, item_id)  # noqa: SLF001
    if found is None:
        if kind != "i":
            clear_pending(hub, msg)
        return Reply(HANDLED)
    _, item = found
    if kind == "in":
        clear_pending(hub, msg)
        return await _with_buttons(hub, item, "Cancelled: nothing was sent. This still waits for you.")
    if kind == "iy":
        return await _send_answer(ctl, msg, item)
    act = args[1] if len(args) > 1 else ""
    if act == "a" and item.kind in ("question", "environment"):
        engine = home_engine(hub.home)
        set_setting(engine, _pending_key(msg), {"id": item.id, "text": None})
        return await _with_buttons(hub, item, "Send your answer as your next message. Send /menu to cancel.")
    ctx = hub.get(item.repo)
    if item.kind in ("manager", "brain_recurring"):
        return _titled(item, await _manager_act(ctx, item, act, f"telegram:{msg.user_id}"))
    if item.kind == "base_red":
        return Reply(await _base_red_act(ctx, act))
    number = item.issue_number
    if number is None:
        return Reply(HANDLED)
    try:
        if act.startswith("q") and item.kind == "question":
            done = await _answer_by_button(hub, ctx, item, number, act[1:])
            return done if isinstance(done, Reply) else _titled(item, done)
        if act in ("wr", "wa", "ws", "wd") and item.kind == "web_access":
            return _titled(item, await _web_answer(hub, ctx, item, number, act))
        if act == "r" and item.kind == "run_failed":
            return _titled(item, await ctl._retry_in(ctx, number, "resume"))  # noqa: SLF001
        if act == "r" and item.kind == "environment":
            return _titled(item, await _answer(ctx, number, AnswerReviewRequest()))
        if act == "m" and item.kind == "merge_failed":
            return _titled(item, await ctl._merge_in(ctx, number, item.workflow))  # noqa: SLF001
        if act == "v" and item.kind == "needs_review":
            return _titled(item, await ctl._reviewed_in(ctx, number))  # noqa: SLF001
    except (HTTPException, WorkflowInactive) as exc:
        return _titled(item, f"Not done: {getattr(exc, 'detail', None) or exc}")
    return Reply(HANDLED)


async def _web_answer(hub: Hub, ctx: Any, item: AttentionItem, number: int, act: str) -> str:
    """A web access button (#713): the choice applies to every host still open. They are read again now, so a stale
    button never answers a host that was not on the screen it was sent with (the item id changes with the hosts)."""
    if ctx.runtime is None or item.run_seq is None:
        return "Not done: the run is not available."
    try:
        record = await hub._io(ctx.runtime.index.load, str(number), item.run_seq)  # noqa: SLF001
    except Exception:  # noqa: BLE001 - say so rather than guess
        return "Not done: could not read the request."
    asked = [q for q in record.web_requests if q.status == "open"]
    if not asked:
        return HANDLED
    choices = []
    for q in asked:
        if act == "wd":
            choices.append(WebChoice(host=q.host, choice="deny"))
        elif act == "wr":
            choices.append(WebChoice(host=q.host, choice="run"))
        else:  # wa: the host itself, ws: its *.suffix
            choices.append(WebChoice(host=q.host, choice="always", pattern=wa_mod.suggest_pattern(q.host) if act == "ws" else None))
    try:
        await ctx.runtime.answer_web_access(number, choices)
    except NotWaiting:
        return HANDLED
    except ValueError as exc:
        return f"Not done: {exc}"
    except LookupError as exc:
        return f"Not done: {exc or f'#{number} was not found'}"
    return {"wr": "Allowed for this run.", "wa": "Always allowed for this repo.", "ws": "Always allowed for this repo.", "wd": "Denied."}[act]


def _picks_reply(item: AttentionItem, review: Any, head: str = "") -> Reply:
    """#1473: the second message: every voice's pick, mifal's one try, and equal rows "Keep mine" / "Switch" (one per other voice)."""
    text = "\n".join([*([head] if head else []), "mifal's picks:", *blind_pick.compare_lines(review)])
    rows = [Button("Keep mine", f"i:{item.id}:qk")]
    for who, name in blind_pick.switch_targets(review):
        rows.append(Button(f"Switch to {name}" if len(blind_pick.switch_targets(review)) > 1 else "Switch", f"i:{item.id}:qs{who[0]}"))
    return Reply(_cut(text, MESSAGE_BUDGET), tuple((b,) for b in rows))


async def _picks_failed(hub: Hub, ctx: Any, item: AttentionItem, number: int, exc: Exception) -> str | Reply:
    """A tap or typed answer of an answer round that could not be written (#1570): it always gets a reply. A round that is
    `sent` while the run still waits (the answer never reached it) has one button, "Send again"; otherwise the item keeps
    its own buttons."""
    if isinstance(exc, LookupError):  # NotWaiting too: it was answered, or the run moved on
        return Reply(HANDLED)
    if isinstance(exc, (blind_pick.PickError, ValueError)):
        text = f"Not done: {exc}"
    else:
        log.warning("answer round of #%s could not be written: %s", number, exc)
        text = f"Not sent: {exc}"
    try:
        sent = ctx.runtime.picks_review(number)[1].review.picks.state == "sent"
    except (NotWaiting, LookupError):
        return _titled(item, text)
    if sent:
        return Reply(_titled(item, f"{text}\nThe answer is saved but the run did not get it.").text, ((Button("Send again", f"i:{item.id}:qk"),),))
    return await _with_buttons(hub, item, text)


async def _answer_by_picks(hub: Hub, ctx: Any, item: AttentionItem, number: int, which: str, record: Any, step: Any) -> str | Reply:
    """The buttons of a question with an answer round: `<k>` first pick (option k in the shown order), `n` not sure, `r<k>` the
    reason of "not sure", `k` keep mine, `s<m|a>` switch to mifal or the assistant. In a round that is `sent` while the run
    still waits, `k` sends the stored answer again and an option button sends that option as the final pick (#1570)."""
    review = blind_pick.redact_review(step.review, True)
    rnd = review.picks
    items = list(review.question_items)
    many = len(items) > 1
    body: dict[str, Any] = {"round": rnd.round}
    kind, j, k = _parse_pick_token(which)
    try:
        if kind in ("n", "r") and rnd.state == "first" and j < len(items):
            qid = rnd.questions[j].id
            q = next((x for x in items if x.id == qid), None)
            if q is None or (kind == "r" and not 0 <= k < len(blind_pick.REASONS)):
                return "Not done: that option is no longer offered."
            body.update(question=qid, reason=blind_pick.REASONS[k] if kind == "r" else None)
            done = await ctx.runtime.answer_picks(number, "reveal", body, source="telegram")
            fresh = blind_pick.redact_review(done, True)
            q = next(x for x in fresh.question_items if x.id == qid)
            text = question_shape.pick_line(q) or "mifal has no pick for this question."
            head = f"Question {j + 1} of {len(items)}: " if many else ""
            return Reply(f"{head}{text}\nNow pick your answer.", (*_pick_rows(item, q, j, many, True, kind == "n"), _answer_row(item)))
        if kind == "p" and rnd.state == "first" and j < len(items) and k < len(items[j].options):
            body["picks"] = [{"question": rnd.questions[j].id, "option": items[j].options[k].id}]
            done = await ctx.runtime.answer_picks(number, "first", body, source="telegram")
        elif kind == "p" and rnd.state == "sent" and j < len(items) and k < len(items[j].options):
            body["picks"] = [{"question": rnd.questions[j].id, "option": items[j].options[k].id}]
            await ctx.runtime.answer_picks(number, "final", body, source="telegram")
            return "Sent your final answers."
        elif which in ("k", "sm", "sa") and rnd.state == "compare":
            body["picks"] = [{"question": q, "option": o, "text": t} for q, o, t in blind_pick.final_for(review, {"k": None, "sm": "mifal", "sa": "assistant"}[which])]
            await ctx.runtime.answer_picks(number, "final", body, source="telegram")
            return "Sent your final answers."
        elif which == "k" and rnd.state == "sent":
            body["picks"] = []  # the stored final picks
            await ctx.runtime.answer_picks(number, "final", body, source="telegram")
            return "Sent your final answers."
        else:
            return "Not done: that option is no longer offered."
    except Exception as exc:  # noqa: BLE001 - a tap always gets a reply
        return await _picks_failed(hub, ctx, item, number, exc)
    return _picks_tail(item, done)


def _parse_pick_token(which: str) -> tuple[str, int, int]:
    """A button token of an answer round -> (kind, question index, option or reason index); kind `x` when it is none of them."""
    try:
        if which == "n":
            return "n", 0, 0
        if which.isdigit():
            return "p", 0, int(which)
        head, rest = which[:1], which[1:]
        if head == "n" and rest.isdigit():
            return "n", int(rest), 0
        if head == "r" and rest.isdigit():
            return "r", 0, int(rest)
        if head in ("p", "r") and "." in rest:
            a, b = rest.split(".", 1)
            return head, int(a), int(b)
    except ValueError:
        pass
    return "x", 0, 0


def _answer_row(item: AttentionItem) -> tuple[Button, ...]:
    """The owner can always answer a later question in their own words (the typed reply needs this button's pending state)."""
    return (Button("✍️ Answer", f"i:{item.id}:a"),)


def _picks_tail(item: AttentionItem, review: Any) -> str | Reply:
    """After a first pick (`review` is the round as it ended): the next question without one, else "sent" when nobody
    differed, else the second message with the picks."""
    after = blind_pick.redact_review(review, True)
    if after.picks.state == "sent":
        return "Sent your answers: mifal picked the same."
    items = list(after.question_items)
    j = _next_open(items, after.picks) if after.picks.state == "first" else None
    if j is not None:
        text, _ = questions_text([items[j]], MESSAGE_BUDGET)
        rows = _pick_rows(item, items[j], j, len(items) > 1, after.picks.questions[j].not_sure, False)
        return Reply(f"Question {j + 1} of {len(items)}:\n{text}", (*rows, _answer_row(item)))
    return _picks_reply(item, after)


async def _answer_text_by_picks(hub: Hub, ctx: Any, item: AttentionItem, number: int, text: str) -> str | Reply | None:
    """A typed answer to a question with an answer round: the owner's own words are the first pick (the final one at the
    second screen), shown with mifal's pick like a button. None: this question has no round, answer it the old way."""
    if item.run_seq is None or ctx.runtime is None:
        return None
    try:
        record = await hub._io(ctx.runtime.index.load, str(number), item.run_seq)  # noqa: SLF001
    except Exception:  # noqa: BLE001 - without the run, the old path says what is wrong
        return None
    step = next((s for s in record.steps if s.id == record.waiting_step), None)
    if step is None or step.review is None or step.review.picks is None or step.review.picks.state == "sent":
        return None
    review = blind_pick.redact_review(step.review, True)
    rnd = review.picks
    items = list(review.question_items)
    j = _next_open(items, rnd) if rnd.state == "first" else None
    if j is None and len(items) != 1:  # the second screen of several questions: each is kept or switched with the buttons
        return "Use the buttons for the second screen, or answer in mifal" + (f": {item.link}" if item.link else ".")
    op = "final" if rnd.state == "compare" else "first"
    body = {"round": rnd.round, "picks": [{"question": items[0 if j is None else j].id, "text": text}]}
    try:
        done = await ctx.runtime.answer_picks(number, op, body, source="telegram")
    except Exception as exc:  # noqa: BLE001 - a typed answer always gets a reply
        return await _picks_failed(hub, ctx, item, number, exc)
    return "Sent your final answers." if op == "final" else _picks_tail(item, done)


async def _answer_by_button(hub: Hub, ctx: Any, item: AttentionItem, number: int, which: str) -> str | Reply:
    """A question button (issue #623): `<k>` is option k of the only question, `a` accepts every recommended option.
    The options are read from the waiting step again, so a stale button never sends a different answer."""
    if ctx.runtime is None or item.run_seq is None:
        return "Not done: the run is not available."
    try:
        record = await hub._io(ctx.runtime.index.load, str(number), item.run_seq)  # noqa: SLF001
    except Exception:  # noqa: BLE001 - say so rather than guess an answer
        return "Not done: could not read the question."
    step = next((s for s in record.steps if s.id == record.waiting_step), None)
    if step is not None and step.review is not None and step.review.picks is not None:
        return await _answer_by_picks(hub, ctx, item, number, which, record, step)
    items = list(step.review.question_items or []) if step is not None and step.review is not None else []
    if not items:
        return "Not done: this question is no longer waiting."
    if which == "a":
        picks = [_recommended(q) for q in items]
    elif which.isdigit() and len(items) == 1 and int(which) < len(items[0].options):
        picks = [items[0].options[int(which)]]
    else:
        return "Not done: that option is no longer offered."
    if any(o is None for o in picks):
        return "Not done: a question has no recommended option. Answer it in the app."
    return await _answer(ctx, number, AnswerReviewRequest(answers=[o.label for o in picks]))


async def _manager_act(ctx: Any, item: AttentionItem, act: str, person: str | None = None) -> str:
    """The buttons of a manager item: `o<n>` applies option n, `d` dismisses. The same calls as the app's buttons."""
    from ..runtime.manager import apply

    try:
        if act.startswith("o") and act[1:].isdigit() and item.problem_key:
            return await apply.apply_option(ctx, item.problem_key, int(act[1:]), source="telegram", person=person)
        if act == "d" and item.problem_key:
            return apply.dismiss(ctx, item.problem_key, source="telegram", person=person)
        if act == "m" and item.coder_model is not None and item.issue_number is not None:
            # #1066: the same answer as the app's "send back to the Coder" with the preset model
            return await _answer(ctx, item.issue_number, AnswerReviewRequest(
                answers=["coder"], model=item.coder_model.model, effort=item.coder_model.effort,  # type: ignore[arg-type]
            ))
    except apply.ApplyError as exc:
        return f"Not done: {exc.message}"
    return HANDLED


async def _base_red_act(ctx: Any, act: str) -> str:
    """The two buttons of a red `main`: the same calls as the board's "Re-run failed jobs" and "Merge anyway"."""
    from .. import base_health

    github = ctx.runtime.ports.github if ctx.runtime is not None else None
    if github is None:
        return f"{ctx.id}: not connected to GitHub."
    try:
        if act == "b":
            health = await asyncio.to_thread(base_health.rerun_now, github, ctx.engine)
            ctx.bus.board()
            return f"Re-running the failed jobs of main at {health.short_sha}."
        if act == "o":
            health = await asyncio.to_thread(base_health.read, github)
            await asyncio.to_thread(base_health.override, ctx.engine, health.sha)
            ctx.bus.board()
            return f"Merging goes on although main is red at {health.short_sha}."
    except base_health.NotRed as exc:
        return f"Not done: {exc}"
    except GitHubError as exc:
        return f"Not done: GitHub: {exc}"
    return HANDLED


async def _answer(ctx: Any, number: int, req: AnswerReviewRequest) -> str:
    """The app's answer call, with its refusals in words."""
    if ctx.runtime is None:
        return f"{ctx.id}: the runtime is disabled."
    try:
        await ctx.runtime.answer_review(number, req)
    except NotWaiting:
        return HANDLED
    except ValueError as exc:
        return f"Not done: {exc}"
    except GitHubError as exc:
        return f"Not done: GitHub: {exc}"
    except LookupError as exc:
        return f"Not done: {exc or f'#{number} was not found'}"
    return "Sent. The run continues."


async def take_text(ctl: ChatController, msg: IncomingMessage, pending: dict[str, Any], text: str) -> Reply:
    """The message after "Answer": show what will be sent and ask first."""
    hub = ctl.hub
    found = await hub._io(_find, hub, pending["id"])  # noqa: SLF001
    if found is None:
        clear_pending(hub, msg)
        return Reply(HANDLED)
    _, item = found
    if len(text) > MAX_ANSWER:  # the pending state stays: send a shorter one
        return _titled(item, f"That is too long ({len(text)} characters, at most {MAX_ANSWER}). Send a shorter answer.")
    set_setting(home_engine(hub.home), _pending_key(msg), {"id": item.id, "text": text})
    questions = await _question_count(hub, hub.get(item.repo), item)
    what = "the answer to the question" if item.kind == "question" and questions <= 1 else "a note for the run"
    return Reply(
        f"Send this as {what} on #{item.issue_number} {_cut(item.title, 80)}?\n\n{text}",
        ((Button("✅ Send", f"iy:{item.id}"), Button("Cancel", f"in:{item.id}")),), plain=False,
    )


async def _question_count(hub: Hub, ctx: Any, item: AttentionItem) -> int:
    """How many questions the waiting step asks (0 for an environment problem)."""
    number = item.issue_number
    if item.kind != "question" or ctx.runtime is None or item.run_seq is None or number is None:
        return 0
    try:
        record = await hub._io(ctx.runtime.index.load, str(number), item.run_seq)  # noqa: SLF001
        step = next((s for s in record.steps if s.id == record.waiting_step), None)
        return len(step.review.questions) if step is not None and step.review is not None else 0
    except Exception:  # noqa: BLE001 - without the run, treat it as a single question
        return 1


async def _send_answer(ctl: ChatController, msg: IncomingMessage, item: AttentionItem) -> Reply:
    hub = ctl.hub
    pending = get_pending(hub, msg)
    if pending is None or pending.get("id") != item.id or not isinstance(pending.get("text"), str):
        return _titled(item, "There is no answer to send. Tap Answer, then send your answer.")
    clear_pending(hub, msg)
    text: str = pending["text"]
    ctx = hub.get(item.repo)
    number = item.issue_number
    if number is None:
        return Reply(HANDLED)
    questions = await _question_count(hub, ctx, item)
    if item.kind == "question":  # #1473: with an answer round, a typed answer is the first pick, not a one-step answer
        by_picks = await _answer_text_by_picks(hub, ctx, item, number, text)
        if by_picks is not None:
            return by_picks if isinstance(by_picks, Reply) else _titled(item, by_picks)
    # one question: its answer; several (or an environment problem): the note
    req = AnswerReviewRequest(answers=[text]) if item.kind == "question" and questions <= 1 else AnswerReviewRequest(note=text)
    try:
        return _titled(item, await _answer(ctx, number, req))
    except HTTPException as exc:
        return _titled(item, f"Not done: {exc.detail}")
