"""The brain's derived index: `<brain>/.index.db` (SQLite + FTS5), rebuilt from the files after every merge.

The files stay the source of truth: delete the database at any time and `rebuild` brings it back (docs/brain.md §9).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from .brain import HUB_MAX_WORDS, Vault, _title_of, split_frontmatter, word_count
from .schemas import BrainNote, BrainSearchHit

DB_NAME = ".index.db"
STALE_DAYS = 90
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
_CODE_RE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)  # fenced blocks and inline code spans


def links_in(text: str) -> list[str]:
    """Wikilink targets of a note, ignoring code: "`[[link]]`" documents the syntax (index.md's own header does)."""
    return _LINK_RE.findall(_CODE_RE.sub("", text))
_SKIP_DIRS = {".git", ".pending", "raw"}
_SPECIAL = {"index.md", "log.md", "BRAIN.md"}

_SCHEMA = """
CREATE TABLE notes(id TEXT PRIMARY KEY, path TEXT, title TEXT, type TEXT, repos TEXT, sources TEXT,
  verified TEXT, updated TEXT, team INTEGER, summary TEXT, body TEXT);
CREATE TABLE links(src TEXT, dst TEXT);
CREATE TABLE note_sources(note TEXT, raw_id TEXT);
CREATE VIRTUAL TABLE fts USING fts5(id UNINDEXED, title, body, tokenize='porter unicode61');
"""


def _db(vault: Vault) -> Path:
    return vault.path / DB_NAME


def note_files(vault: Vault) -> list[Path]:
    out = []
    for p in sorted(vault.path.rglob("*.md")):
        rel = p.relative_to(vault.path)
        if rel.parts[0] in _SKIP_DIRS:
            continue
        out.append(p)
    return out


def _summary(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line[:200]
    return ""


def _scope(nid: str) -> str:
    """The folder a note's bare links resolve in first: `repos/<owner>/<name>/` for repo notes, else ""."""
    parts = nid.split("/")
    return "/".join(parts[:3]) + "/" if len(parts) > 3 and parts[0] == "repos" else ""


def _resolve(target: str, ids: set[str], by_stem: dict[str, list[str]], src: str = "") -> str | None:
    """A wikilink target → note id, or None (broken or ambiguous).

    An exact path id always wins. Otherwise the file stem: unique in the vault, or else the one note with that stem in
    the linking note's own repo folder (eifo and mifal both have `_hub` and `how-to-run`). Several candidates and none
    in the linking note's folder = ambiguous."""
    t = target.strip().removesuffix(".md")
    if t in ids:
        return t
    candidates = by_stem.get(t.rsplit("/", 1)[-1], [])
    if len(candidates) == 1:
        return candidates[0]
    scope = _scope(src)
    local = [c for c in candidates if scope and c.startswith(scope)]
    return local[0] if len(local) == 1 else None


def rebuild(vault: Vault) -> None:
    """Rebuild `.index.db` from the merged vault files."""
    from .brain import _guard

    with vault.lock:
        _guard(vault.path)
        path = _db(vault)
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(str(path) + suffix).unlink(missing_ok=True)
        files = note_files(vault)
        ids = {p.relative_to(vault.path).with_suffix("").as_posix(): p for p in files}
        by_stem: dict[str, list[str]] = {}
        for nid in ids:
            by_stem.setdefault(nid.rsplit("/", 1)[-1], []).append(nid)
        con = sqlite3.connect(path)
        try:
            con.executescript(_SCHEMA)
            for nid, p in ids.items():
                meta, body = split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
                rel = p.relative_to(vault.path).as_posix()
                sources = [str(s) for s in (meta.get("sources") or [])] if isinstance(meta.get("sources"), list) else []
                repos = [str(s) for s in (meta.get("repos") or [])] if isinstance(meta.get("repos"), list) else []
                title = _title_of(body, rel)
                con.execute(
                    "INSERT INTO notes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (nid, rel, title, str(meta.get("type") or "note"), json.dumps(repos), json.dumps(sources),
                     str(meta["verified"]) if meta.get("verified") else None,
                     str(meta["updated"]) if meta.get("updated") else None,
                     1 if meta.get("team") is True else 0, _summary(body), body),
                )
                con.execute("INSERT INTO fts(id, title, body) VALUES(?,?,?)", (nid, title, body))
                con.executemany("INSERT INTO note_sources VALUES(?,?)", [(nid, s) for s in sources])
                for target in set(links_in(body)):
                    dst = _resolve(target, set(ids), by_stem, nid)
                    if dst is None:
                        dst = f"?{target.strip()}"  # broken or ambiguous link, kept for lint
                    con.execute("INSERT INTO links VALUES(?,?)", (nid, dst))
            con.commit()
        finally:
            con.close()


def _connect(vault: Vault) -> sqlite3.Connection:
    if not _db(vault).exists():
        rebuild(vault)
    con = sqlite3.connect(_db(vault))
    con.row_factory = sqlite3.Row
    return con


def _is_stale(verified: str | None) -> bool:
    if not verified:
        return False
    try:
        return date.fromisoformat(verified[:10]) < date.today() - timedelta(days=STALE_DAYS)
    except ValueError:
        return False


def list_notes(vault: Vault, repo: str | None = None) -> list[BrainNote]:
    """Merged notes from the index, with backlink counts and stale / orphan flags."""
    con = _connect(vault)
    try:
        back = {r[0]: r[1] for r in con.execute("SELECT dst, COUNT(DISTINCT src) FROM links WHERE src NOT IN ('index','log','BRAIN') GROUP BY dst")}
        out: list[BrainNote] = []
        for r in con.execute("SELECT * FROM notes ORDER BY path"):
            repos = json.loads(r["repos"])
            if repo is not None and repo not in repos and not r["path"].startswith(f"repos/{repo}/"):
                continue
            n = back.get(r["id"], 0)
            special = r["path"] in _SPECIAL or r["path"].endswith("/_hub.md")
            out.append(BrainNote(
                id=r["id"], path=r["path"], title=r["title"], type=r["type"], repos=repos,
                sources=json.loads(r["sources"]), verified=r["verified"], updated=r["updated"], team=bool(r["team"]),
                summary=r["summary"], backlinks=n, orphan=(n == 0 and not special), stale=_is_stale(r["verified"]),
                obsidian_url=vault.obsidian_url(r["path"]),
            ))
        return out
    finally:
        con.close()


def _in_scope(path: str, repo: str) -> bool:
    return path.startswith(f"repos/{repo}/") or path.startswith("topics/") or path == "index.md"


def _fts_query(q: str) -> str:
    terms = re.findall(r"\w+", q, flags=re.UNICODE)
    return " ".join(f'"{t}"' for t in terms)


def search(vault: Vault, q: str, repo: str | None = None, limit: int = 10) -> list[BrainSearchHit]:
    """Full-text search of merged notes. With `repo`: only that repo's folder, `topics/` and `index.md`."""
    query = _fts_query(q)
    if not query:
        return []
    sql = (
        "SELECT n.id, n.path, n.title, n.type, snippet(fts, 2, '[', ']', '…', 12) AS snip, bm25(fts) AS score "
        "FROM fts JOIN notes n ON n.id = fts.id WHERE fts MATCH ?"
    )
    params: list[object] = [query]
    if repo is not None:
        # the scope is applied before LIMIT, so notes of other repos can't crowd out in-scope hits
        # (prefix compare, not LIKE: a repo name may contain LIKE wildcards such as `_`)
        prefix = f"repos/{repo}/"
        sql += " AND (substr(n.path, 1, ?) = ? OR substr(n.path, 1, 7) = 'topics/' OR n.path = 'index.md')"
        params += [len(prefix), prefix]
    sql += " ORDER BY score LIMIT ?"
    params.append(limit)
    con = _connect(vault)
    try:
        rows = con.execute(sql, params).fetchall()
    finally:
        con.close()
    return [
        BrainSearchHit(id=r["id"], path=r["path"], title=r["title"], type=r["type"], snippet=r["snip"], score=-r["score"])
        for r in rows if repo is None or _in_scope(r["path"], repo)
    ]


def sources_of(vault: Vault, note_id: str) -> list[str]:
    con = _connect(vault)
    try:
        return [r[0] for r in con.execute("SELECT raw_id FROM note_sources WHERE note = ?", (note_id,))]
    finally:
        con.close()


def _in_layout(path: str) -> bool:
    """`repos/<owner>/<name>/...` or `topics/...`: the folders agents read (Vault.read_scope)."""
    parts = path.split("/")
    return (parts[0] == "repos" and len(parts) >= 4) or (parts[0] == "topics" and len(parts) >= 2)


def lint(vault: Vault) -> list[str]:
    """Problems found in the merged vault: index.md mismatches, broken links, orphans, an over-long hub."""
    problems: list[str] = []
    con = _connect(vault)
    try:
        notes = {r["id"]: r for r in con.execute("SELECT * FROM notes")}
        index_text = vault.read_note("index.md")
        index_links = {t.strip().removesuffix(".md") for t in links_in(index_text)}
        stems = {nid.rsplit("/", 1)[-1] for nid in notes}
        special = {"index", "log", "BRAIN"}
        for nid, r in notes.items():
            if r["path"] in _SPECIAL:
                continue
            if nid not in index_links and nid.rsplit("/", 1)[-1] not in index_links:
                problems.append(f"{r['path']} is not listed in index.md")
        for t in sorted(index_links):
            if t not in notes and t.rsplit("/", 1)[-1] not in stems and t not in special:
                problems.append(f"index.md links to a missing note: [[{t}]]")
        stem_count: dict[str, int] = {}
        for nid in notes:
            stem_count[nid.rsplit("/", 1)[-1]] = stem_count.get(nid.rsplit("/", 1)[-1], 0) + 1
        for row in con.execute("SELECT src, dst FROM links WHERE dst LIKE '?%' AND src != 'log'"):  # log.md is history
            target = row["dst"][1:]
            if stem_count.get(target.removesuffix(".md").rsplit("/", 1)[-1], 0) > 1:
                problems.append(
                    f"{notes[row['src']]['path']} has an ambiguous link: [[{target}]] "
                    "(several notes have that name: link the full path, e.g. [[repos/<owner>/<name>/<note>]])"
                )
            else:
                problems.append(f"{notes[row['src']]['path']} has a broken link: [[{target}]]")
        back = {r[0] for r in con.execute("SELECT dst FROM links WHERE src NOT IN ('index','log','BRAIN')")}
        for nid, r in notes.items():
            if r["path"] not in _SPECIAL and not _in_layout(r["path"]):
                problems.append(
                    f"{r['path']} is outside the vault layout: agents never read it. Move it under "
                    "repos/<owner>/<name>/{gotchas,conventions,decisions}/ or topics/"
                )
            if nid not in back and r["path"] not in _SPECIAL and not r["path"].endswith("/_hub.md"):
                problems.append(f"{r['path']} has no backlinks (orphan)")
            if r["path"].endswith("/_hub.md") and word_count(r["body"]) > HUB_MAX_WORDS + 50:
                problems.append(f"{r['path']} is over the {HUB_MAX_WORDS}-word briefing cap")
            if _is_stale(r["verified"]):
                problems.append(f"{r['path']} was last verified {r['verified']} (stale)")
    finally:
        con.close()
    return problems


MENU_MAX_LINES = 60
MENU_MAX_CHARS = 3000
_MENU_ORDER = ("gotchas", "decisions", "conventions", "topics")


def _menu_rank(path: str) -> int:
    parts = path.split("/")
    if parts[0] == "topics":
        return _MENU_ORDER.index("topics")
    folder = parts[3] if len(parts) > 4 and parts[0] == "repos" else ""
    return _MENU_ORDER.index(folder) if folder in _MENU_ORDER[:3] else len(_MENU_ORDER)


def note_menu(vault: Vault, repo: str) -> str:
    """One line per merged note of `repo` and `topics/`: `- [[id]] (type): summary · <absolute path>`.

    Gotchas first, then decisions, conventions and topics. Never the hub, `how-to-run`, another repo's notes or
    `raw/`. Capped at MENU_MAX_LINES lines and MENU_MAX_CHARS characters, ending with "…and N more". "" when empty."""
    try:
        notes = list_notes(vault, repo)
    except (sqlite3.Error, OSError):
        return ""
    keep = [
        n for n in notes
        if _in_scope(n.path, repo) and n.path != "index.md"
        and Path(n.path).name not in ("_hub.md", "how-to-run.md")
    ]
    keep.sort(key=lambda n: (_menu_rank(n.path), n.path))
    lines: list[str] = []
    used = 0
    for n in keep:
        summary = " ".join((n.summary or n.title).split())[:80]
        line = f"- [[{n.id}]] ({n.type}): {summary} · {vault.path / n.path}"
        if len(lines) >= MENU_MAX_LINES - 1 or used + len(line) + 1 > MENU_MAX_CHARS - 120:
            break
        lines.append(line)
        used += len(line) + 1
    if len(lines) < len(keep):
        lines.append(f"…and {len(keep) - len(lines)} more: search with the command above")
    return "\n".join(lines)
