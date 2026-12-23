"""What the judge decided (docs/brain.md §3, "Auto"): the verdict file and the notes it dropped.

One file, `raw/.verdicts.json` (untracked, like the other raw bookkeeping): a list of rows
`{id, repo, path, title, kind, verdict, code, reason, by, cost_usd, at, sha, change, status, ...}`. A verdict is `let_in`,
`drop` or `ask`; `by` says who decided (`code` or `judge`). A dropped note also keeps its files for 7 days, so
**Let it in anyway** can write them to the merged vault. Rows are kept for 180 days; a failed judge call writes no row.
This module never runs an agent.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import brain, brain_gen
from .brain import BrainError, BrainNotFound, NoteChanged, Vault
from .schemas import BrainDropped
from .util import atomic_write, utc_now_iso

log = logging.getLogger("mifal.brain_judged")

VERDICTS_FILE = ".verdicts.json"  # under raw/
ATTEMPTS_FILE = ".judge-attempts.json"  # under raw/: failed judge calls per note text (not verdicts)
MAX_TRIES = 3  # after this many failed calls for one text the note is left to the owner (`ask`)
DROPPED_DAYS = 7  # a dropped note is listed, and can be let in, this long
ROW_DAYS = 180  # a verdict row is kept this long (the dashboard reads them)
RETIRE_RETRY_DAYS = 30  # a retirement the judge dropped is not proposed again for this long
VERDICTS = ("let_in", "drop", "ask")
DROP_CODES = ("wrong", "trivial", "duplicate", "out_of_date", "other")
MAX_ROWS = 3000


def _path(vault: Vault) -> Path:
    return vault.path / "raw" / VERDICTS_FILE


def _time(value: object) -> datetime:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def load(vault: Vault) -> list[dict[str, Any]]:
    try:
        data = json.loads(_path(vault).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []


def _save(vault: Vault, rows: list[dict[str, Any]], now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    horizon = now - timedelta(days=ROW_DAYS)
    files_horizon = now - timedelta(days=DROPPED_DAYS)
    kept = [r for r in rows if _time(r.get("at")) > horizon][-MAX_ROWS:]
    for r in kept:  # the text of a note is only needed while it can be let in
        if r.get("files") and _time(r.get("at")) <= files_horizon:
            r["files"] = {}
    _path(vault).parent.mkdir(parents=True, exist_ok=True)
    atomic_write(_path(vault), json.dumps(kept))


def note_sha(path: str, change: str, text: str) -> str:
    """What a verdict is about: the note's path, change and pending text. A changed note is judged again."""
    return hashlib.sha1(f"{path}\0{change}\0{text}".encode()).hexdigest()[:16]


def blob(vault: Vault, rel: str) -> str:
    """The blob of `rel` on the merged branch ("" when the note is not there)."""
    return vault.git("rev-parse", "--verify", "-q", f"{brain.MAIN}:{rel}", check=False).strip()


def new_id(path: str, at: str) -> str:
    return "v-" + hashlib.sha1(f"{path}\0{at}".encode()).hexdigest()[:8]


def add(vault: Vault, rows: list[dict[str, Any]], now: datetime | None = None) -> None:
    """Append verdict rows. Nothing is replaced: every verdict stays (the dashboard counts the `ask` ones and their cost);
    `latest` picks the newest row of a note."""
    if not rows:
        return
    with vault.lock:
        _save(vault, [*load(vault), *rows], now)


def latest(vault: Vault, repo: str | None = None) -> dict[str, dict[str, Any]]:
    """The newest row of each note path."""
    out: dict[str, dict[str, Any]] = {}
    for r in sorted(load(vault), key=lambda r: str(r.get("at") or "")):
        if repo is None or r.get("repo") == repo:
            out[str(r.get("path"))] = r
    return out


def row(
    path: str, title: str, kind: str, verdict: str, code: str, reason: str, by: str, cost_usd: float, sha: str,
    change: str, repo: str, at: str | None = None, **extra: Any,
) -> dict[str, Any]:
    stamp = at or utc_now_iso()
    return {
        "id": new_id(path, stamp + verdict), "repo": repo, "path": path, "title": title, "kind": kind, "verdict": verdict,
        "code": code if verdict == "drop" else "", "reason": reason[:300], "by": by, "cost_usd": round(cost_usd, 6),
        "at": stamp, "sha": sha, "change": change, "status": {"let_in": "merged", "drop": "dropped"}.get(verdict, "waiting"),
        **extra,
    }


def reasons(vault: Vault, repo: str) -> dict[str, tuple[str, str]]:
    """{note path: (sha, reason)} of the notes the judge left for the owner (`ask`)."""
    return {
        p: (str(r.get("sha") or ""), str(r.get("reason") or ""))
        for p, r in latest(vault, repo).items() if r.get("verdict") == "ask"
    }


def dropped(vault: Vault, repo: str | None, now: datetime | None = None) -> list[BrainDropped]:
    """The notes the judge dropped in the last 7 days that were not let in since, newest first."""
    horizon = (now or datetime.now(timezone.utc)) - timedelta(days=DROPPED_DAYS)
    out = [
        BrainDropped(
            id=str(r["id"]), path=str(r.get("path") or ""), title=str(r.get("title") or r.get("path") or ""),
            kind=str(r.get("kind") or ""), code=r["code"] if r.get("code") in DROP_CODES else "other",
            reason=str(r.get("reason") or ""), change=r["change"] if r.get("change") in ("added", "modified", "retire") else "added",
            dropped_at=str(r.get("at") or ""),
        )
        for r in load(vault)
        if r.get("verdict") == "drop" and r.get("status") == "dropped" and "id" in r
        and (repo is None or r.get("repo") == repo) and _time(r.get("at")) > horizon
    ]
    out.sort(key=lambda d: d.dropped_at, reverse=True)
    return out


def retirement_dropped(vault: Vault, old_path: str, now: datetime | None = None) -> bool:
    """Did the judge drop a retirement of `old_path` lately (so it is not proposed, and paid for, every day)?"""
    horizon = (now or datetime.now(timezone.utc)) - timedelta(days=RETIRE_RETRY_DAYS)
    return any(
        r.get("verdict") == "drop" and r.get("change") == "retire" and r.get("old_path") == old_path
        and _time(r.get("at")) > horizon
        for r in load(vault)
    )


def retirement_kept_by_owner(vault: Vault, old_path: str, now: datetime | None = None) -> bool:
    """Did the owner press **Remove** on the retirement of `old_path` lately (so the judge never retires it unasked)?"""
    horizon = (now or datetime.now(timezone.utc)) - timedelta(days=RETIRE_RETRY_DAYS)
    return any(
        r.get("by") == "owner" and r.get("change") == "retire" and r.get("old_path") == old_path and _time(r.get("at")) > horizon
        for r in load(vault)
    )


def record_owner_kept(vault: Vault, repo: str, retired_path: str, old_path: str, title: str, kind: str, reason: str) -> None:
    """The owner removed a retirement that merged without approval: a `drop` row, status `overruled`, so the retirement is
    not proposed again soon (`retirement_dropped`) and is not listed under the dropped notes."""
    r = row(
        retired_path, title, kind, "drop", "other", reason or "You kept this note.", "owner", 0.0, "", "retire", repo,
        old_path=old_path,
    )
    r["status"] = "overruled"
    add(vault, [r])


def attempts_path(vault: Vault) -> Path:
    return vault.path / "raw" / ATTEMPTS_FILE


def failed_attempt(vault: Vault, shas: list[str], now: datetime | None = None) -> dict[str, int]:
    """Count one failed judge call (an error, a timeout, a budget, an answer without that note) for each note text in
    `shas`: {sha: failures so far}. Kept apart from the verdict rows (a failure is not a verdict) and for 30 days."""
    now = now or datetime.now(timezone.utc)
    with vault.lock:
        try:
            data = json.loads(attempts_path(vault).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        horizon = now - timedelta(days=30)
        data = {k: v for k, v in data.items() if isinstance(v, dict) and _time(v.get("at")) > horizon}
        out: dict[str, int] = {}
        for sha in shas:
            n = int(data.get(sha, {}).get("n", 0)) + 1
            data[sha] = {"n": n, "at": now.isoformat(timespec="seconds")}
            out[sha] = n
        attempts_path(vault).parent.mkdir(parents=True, exist_ok=True)
        atomic_write(attempts_path(vault), json.dumps(dict(list(data.items())[-MAX_ROWS:])))
        return out


def let_in(vault: Vault, repo: str, row_id: str, now: datetime | None = None) -> None:
    """**Let it in anyway**: write a note the judge dropped to the merged vault. Raises BrainNotFound (no such dropped
    note, or it is older than 7 days), NoteChanged (main changed that note since) or BrainError (the pending notes
    also change it)."""
    now = now or datetime.now(timezone.utc)
    with vault.lock:
        brain._guard(vault.path)  # noqa: SLF001
        rows = load(vault)
        rec = next((
            r for r in rows
            if r.get("id") == row_id and r.get("repo") == repo and r.get("verdict") == "drop" and r.get("status") == "dropped"
            and _time(r.get("at")) > now - timedelta(days=DROPPED_DAYS)
        ), None)
        if rec is None:
            raise BrainNotFound(f"{row_id} is not in the list of notes the judge dropped")
        files: dict[str, str | None] = rec.get("files") or {}
        base: dict[str, str] = rec.get("base") or {}
        if not files:
            raise BrainError("the dropped note is no longer stored; ask the librarian to write it again")
        vault._ensure_main()  # noqa: SLF001
        for rel in files:
            if vault.has_pending() and vault.git(
                "diff", "--name-only", "--no-renames", f"{brain.MAIN}...{brain.PENDING}", "--", rel, check=False,
            ).strip():
                raise BrainError(f"the pending notes also change {rel}; approve or reject them first")
            if blob(vault, rel) != base.get(rel, ""):
                raise NoteChanged(f"{rec.get('title') or row_id} changed after the judge dropped it; edit it by hand")
        before = vault.git("rev-parse", brain.MAIN).strip()
        for rel, text in files.items():
            if text is None:
                vault.git("rm", "-q", "-f", "--", rel)
                continue
            target = vault.path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            vault.git("add", "--", rel)
        vault._commit_all(f"Let in {rec.get('title') or row_id} (the judge had dropped it)")  # noqa: SLF001
        brain_gen.regenerate(vault, [repo])
        path = str(rec["path"])
        change = str(rec.get("change") or "added")
        records = vault._auto_records()  # noqa: SLF001
        records.append({
            "id": rec.get("note_id") or path[:-3], "path": path, "title": rec.get("title"), "kind": rec.get("kind"),
            "repo": repo, "change": change, "merged_at": now.isoformat(timespec="seconds"), "before_sha": before,
            "blob": vault.git("rev-parse", f"{brain.MAIN}:{path}", check=False).strip(),
            **({"old_path": rec.get("old_path")} if change == "retire" else {}),
        })
        atomic_write(vault._auto_path(), json.dumps(records))  # noqa: SLF001
        rec["status"] = "overruled"
        rec["overruled_at"] = utc_now_iso()
        rec["files"] = {}
        _save(vault, rows, now)
        if rec.get("refusal_id"):
            vault.mark_overruled(str(rec["refusal_id"]))
        vault.unrefuse([str(s) for s in rec.get("sources") or []])
