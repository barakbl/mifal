"""What the manager learns from the owner's choices (docs/manager.md, "Learning").

Every choice on a manager item (an option, a dismiss, an undo, an edited answer) is written to the brain as a raw entry;
the librarian folds the entries into one note per repo and kind of problem, "How the owner handles <kind>", and the
manager's brief reads that note. After the owner picked the same action for the same kind of problem three times
(30 days, no undo in between) the next item of that kind offers to make the action automatic. The owner clicks it:
the manager never changes a level itself."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from ... import brain
from ...db import ManagerProblemRow
from ...settings import load_manager
from .. import librarian
from ..redact import Redactor, default_redactor
from . import levels, store

if TYPE_CHECKING:
    from ...hub import RepoContext

log = logging.getLogger("mifal.manager")

#: equal picks (same action, same kind of problem) before the offer
PROMOTE_AFTER = 3
#: how far back the picks count
PROMOTE_WINDOW = timedelta(days=30)
#: the folded note, as much as the brief takes
NOTE_CHARS = 1500
CUT = 300

HOW = ("picked", "dismissed", "undone", "edited", "promoted", "discussed")


def note_title(kind: str) -> str:
    return f"How the owner handles {kind}"


def note_path(repo: str, kind: str) -> str:
    return f"repos/{repo}/conventions/how-the-owner-handles-{brain.slug(kind)}.md"


def _cut(text: Any, n: int = CUT) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _env(ctx: RepoContext) -> Any:
    runtime = ctx.runtime
    return runtime._exec_env() if runtime is not None else None  # noqa: SLF001


def record_choice(
    ctx: RepoContext, row: ManagerProblemRow, how: str, *, options: list[dict[str, Any]] | None = None,
    choice: str = "", reason: str = "", redactor: Redactor | None = None,
) -> bool:
    """Write the owner's choice as a raw brain entry and wake the librarian. Never raises: a brain that cannot be
    written must not stop the owner's click. False when nothing was written (no vault, no repo name, an error)."""
    try:
        env = _env(ctx)
        if env is None:
            return False
        repo = librarian.repo_name(env)
        if not repo:
            return False
        vault = librarian.vault_of(env)
        offered = options if options is not None else (_decision_options(ctx, row))
        lines = [
            f"# The owner's choice on a {row.kind} problem ({how})", "",
            f"Fold this into `{note_path(repo, row.kind)}`, titled \"{note_title(row.kind)}\": what the owner usually "
            "picks for this kind of problem and why. Keep the earlier lines of that note. "
            "Give the note `roles: [manager]` in its frontmatter.", "",
            f"- Kind of problem: {row.kind}", f"- Cause: {_cut(row.summary)}", f"- What the owner did: {how}",
            f"- The choice: {_cut(choice) or '-'}",
            "- Options offered: " + ("; ".join(
                f"{o.get('action')} ({_cut(o.get('label'), 80)})" for o in offered if isinstance(o, dict)) or "-"),
        ]
        if reason.strip():
            lines.append(f"- The owner's reason: {_cut(reason)}")
        vault.write_raw(
            "feedback", f"owner choice {row.kind} {how}", "\n".join(lines), repo=repo,
            redactor=redactor or default_redactor(), extra={"origin": "owner"},
        )
        librarian.schedule(env, repo)
        return True
    except Exception as exc:  # noqa: BLE001 - learning is best effort
        log.warning("manager: could not write the owner's choice to the brain: %s", exc)
        return False


def _decision_options(ctx: RepoContext, row: ManagerProblemRow) -> list[dict[str, Any]]:
    event = store.get_event(ctx.engine, row.last_decision_id)
    options = store.data_of(event).get("options") if event is not None else None
    return [o for o in options if isinstance(o, dict)] if isinstance(options, list) else []


def note_text(rt: Any, kind: str) -> str:
    """The folded note "How the owner handles <kind>" of this repo, cut to size; "" when there is none."""
    try:
        env = rt._exec_env()  # noqa: SLF001
        repo = librarian.repo_name(env)
        if not repo:
            return ""
        text = librarian.vault_of(env).read_note(note_path(repo, kind))
    except Exception as exc:  # noqa: BLE001
        log.info("manager: no owner note: %s", exc)
        return ""
    body = brain.split_frontmatter(text)[1] if text else ""
    body = body.strip()
    return body if len(body) <= NOTE_CHARS else body[:NOTE_CHARS] + "…"


def _any_failed(ctx: RepoContext, decision_ids: list[int]) -> bool:
    """One of the picks (by the decision event they were made on) is `failed` in the suggestion ledger."""
    if not decision_ids:
        return False
    from sqlmodel import Session, col, select

    from ...db import SuggestionRow

    with Session(ctx.engine) as s:
        return s.exec(select(SuggestionRow.id).where(
            col(SuggestionRow.decision_event_id).in_(decision_ids), SuggestionRow.outcome == "failed",
        )).first() is not None


def write_lesson(ctx: RepoContext, kind: str, text: str, redactor: Redactor | None = None) -> bool:
    """The harness review's "Teach this repo": the cases where the recommendations for `kind` missed, as a raw brain
    entry the librarian folds into "How the owner handles <kind>". False when nothing was written."""
    env = _env(ctx)
    if env is None:
        return False
    repo = librarian.repo_name(env)
    if not repo:
        return False
    body = "\n".join([
        f"# The recommendations for {kind} problems missed", "",
        f"Fold this into `{note_path(repo, kind)}`, titled \"{note_title(kind)}\": what the manager recommended and "
        "what worked instead, so the next recommendation for this kind of problem fits. Keep the earlier lines of that note. "
        "Give the note `roles: [manager]` in its frontmatter.",
        "", text,
    ])
    librarian.vault_of(env).write_raw("feedback", f"manager misses {kind}", body, repo=repo, redactor=redactor or default_redactor())
    librarian.schedule(env, repo)
    return True


@dataclass(frozen=True)
class Promotion:
    action: str
    label: str
    kind: str
    count: int

    @property
    def text(self) -> str:
        return f"Always do this automatically for {self.kind}?"


def promotion_for(ctx: RepoContext, row: ManagerProblemRow, options: list[dict[str, Any]] | None = None) -> Promotion | None:
    """The offer for this item: one of its options the owner picked `PROMOTE_AFTER` times for this kind of problem in the
    window, with no undo since, and that is still a plain `suggest` (not `auto`, not `off`, not a risky action)."""
    offered = options if options is not None else _decision_options(ctx, row)
    settings = load_manager(ctx.project)
    events = store.events_of(ctx.engine, kinds=["owner_choice", "action", "undo"])
    by_id = {e.id: e for e in events}
    runtime = ctx.runtime
    now = runtime.manager_clock() if runtime is not None else datetime.now(timezone.utc)
    cutoff = store.stamp(now - PROMOTE_WINDOW)
    last_undo: dict[str, int] = {}  # action -> id of the latest undo of a choice of this kind
    for e in events:
        if e.kind != "undo":
            continue
        data = store.data_of(e)
        target = by_id.get(data.get("of")) if isinstance(data.get("of"), int) else None
        if target is not None and store.data_of(target).get("kind") == row.kind:
            last_undo[str(data.get("action"))] = max(last_undo.get(str(data.get("action")), 0), e.id or 0)
    counts: dict[str, int] = {}
    picks: dict[str, list[int]] = {}  # action -> decision events of the counted picks
    for e in events:
        data = store.data_of(e)
        if e.kind != "owner_choice" or data.get("kind") != row.kind or data.get("dismissed") or data.get("promoted"):
            continue
        name = data.get("action")
        if not isinstance(name, str) or data.get("undone") or e.at < cutoff or (e.id or 0) < last_undo.get(name, 0):
            continue
        counts[name] = counts.get(name, 0) + 1
        if isinstance(data.get("decision"), int):
            picks.setdefault(name, []).append(data["decision"])
    if row.kind == "track_record":
        return None  # (the offers of the track record are not made automatic)
    for option in offered:
        name = str(option.get("action"))
        if counts.get(name, 0) < PROMOTE_AFTER or name in levels.NEVER_AUTO_UNLESS_EXPLICIT:
            continue
        if _any_failed(ctx, picks.get(name, [])):
            continue  # one of the picks did not hold: making it automatic would repeat it
        if row.kind != "environment" and name in ("answer", "draft_answer", "answer_environment_retry"):  # as auto.py
            continue  # auto.maybe_auto never runs these by itself for this kind: the offer would change nothing
        if levels.level_of(settings, name) != "suggest":
            continue
        return Promotion(action=name, label=str(option.get("label") or name), kind=row.kind, count=counts[name])
    return None
