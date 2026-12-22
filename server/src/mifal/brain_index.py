"""The brain's derived index: `<brain>/.index.db` (SQLite + FTS5), rebuilt from the files after every merge.

The files stay the source of truth: delete the database at any time and `rebuild` brings it back (docs/brain.md §9).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from .brain import (
    HUB_MAX_WORDS, Vault, _repo_of_path, _title_of, is_repo_log, is_retired, is_special, make_note, split_frontmatter,
    split_generated, word_count,
)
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
  verified TEXT, updated TEXT, team INTEGER, summary TEXT, body TEXT, paths TEXT, kind TEXT,
  last_confirmed TEXT, confirmed_commit TEXT, roles TEXT);
CREATE TABLE links(src TEXT, dst TEXT);
CREATE TABLE note_sources(note TEXT, raw_id TEXT);
CREATE VIRTUAL TABLE fts USING fts5(id UNINDEXED, title, body, tokenize='porter unicode61');
PRAGMA user_version = 5;
"""
SCHEMA_VERSION = 5  # bump with the schema: an older `.index.db` is derived data and is rebuilt


def _db(vault: Vault) -> Path:
    return vault.path / DB_NAME


def note_files(vault: Vault) -> list[Path]:
    out = []
    for p in sorted(vault.path.rglob("*.md")):
        rel = p.relative_to(vault.path)
        if rel.parts[0] in _SKIP_DIRS or is_repo_log(rel.as_posix()) or is_retired(rel.as_posix()):
            # a repo's log.md is history, not a note; a retired note stays in git only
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


def paths_of(meta: dict) -> list[str]:
    """The `paths` globs of a note's frontmatter (a string or a list); [] = unscoped."""
    raw = meta.get("paths")
    items = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    return [str(i).strip() for i in items if str(i).strip()]


def roles_of(meta: dict) -> list[str]:
    """The `roles` of a note's frontmatter (a string or a list, lower-cased); [] = every role."""
    raw = meta.get("roles")
    items = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    return [str(i).strip().lower() for i in items if str(i).strip()]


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
                    "INSERT INTO notes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (nid, rel, title, str(meta.get("type") or "note"), json.dumps(repos), json.dumps(sources),
                     str(meta["verified"]) if meta.get("verified") else None,
                     str(meta["updated"]) if meta.get("updated") else None,
                     1 if meta.get("team") is True else 0, _summary(body), body, json.dumps(paths_of(meta)),
                     str(meta.get("kind") or "").strip(), str(meta.get("last_confirmed") or "")[:10],
                     str(meta.get("confirmed_commit") or ""), json.dumps(roles_of(meta))),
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
    if con.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
        con.close()  # an index from before the `paths` column: derived data, rebuilt from the files
        rebuild(vault)
        con = sqlite3.connect(_db(vault))
    con.row_factory = sqlite3.Row
    try:
        has_kind = any(r["name"] == "kind" for r in con.execute("PRAGMA table_info(notes)"))
    except sqlite3.Error:
        has_kind = False
    if not has_kind:  # an index from before notes had a kind
        con.close()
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
            out.append(BrainNote(
                id=r["id"], path=r["path"], title=r["title"], type=r["type"], kind=r["kind"] or "", repos=repos,
                sources=json.loads(r["sources"]), verified=r["verified"], updated=r["updated"], team=bool(r["team"]),
                summary=r["summary"], last_confirmed=r["last_confirmed"] or None,
                confirmed_commit=r["confirmed_commit"] or None, backlinks=n, orphan=False, stale=_is_stale(r["verified"]),
                obsidian_url=vault.obsidian_url(r["path"]),
            ))
        return out
    finally:
        con.close()


def _in_scope(path: str, repo: str) -> bool:
    return path.startswith(f"repos/{repo}/") or path.startswith("topics/") or path == "index.md"


def _fts_query(q: str, any_terms: bool = False) -> str:
    terms = re.findall(r"\w+", q, flags=re.UNICODE)
    return (" OR " if any_terms else " ").join(f'"{t}"' for t in terms)


def search(
    vault: Vault, q: str, repo: str | None = None, limit: int = 10, any_terms: bool = False,
) -> list[BrainSearchHit]:
    """Full-text search of merged notes. With `repo`: only that repo's folder and `topics/`; never the generated `index.md`.
    `any_terms` matches notes with any of the words (ranked by bm25) instead of all of them."""
    query = _fts_query(q, any_terms)
    if not query:
        return []
    sql = (
        "SELECT n.id, n.path, n.title, n.type, snippet(fts, 2, '[', ']', '…', 12) AS snip, bm25(fts) AS score "
        "FROM fts JOIN notes n ON n.id = fts.id WHERE fts MATCH ? AND n.path != 'index.md'"  # the index is generated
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


_EVIDENCE_LINE_RE = re.compile(r"^\**Evidence:?\**:?\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_CODE_ITEM_RE = re.compile(r"^(?P<path>[\w@+./-]+\.\w+)(?::\s*(?P<rest>.+))?$")


def evidence_of(meta: dict, body: str) -> list[str]:
    """The evidence items of a note: the frontmatter `evidence` list, else the `Evidence:` line of its body."""
    raw = meta.get("evidence")
    if isinstance(raw, list):
        return [" ".join(str(i).split()) for i in raw if str(i).strip()]
    m = _EVIDENCE_LINE_RE.search(body)
    if m is None:
        return []
    return [p.strip().strip("`").strip() for p in m.group(1).split(";") if p.strip()]


def _code_items(items: list[str]) -> list[tuple[str, str, str]]:
    """The items that cite code: (item, path, symbol or ""). `path:line` and `path: name` (a line number is only a
    hint: lines move, so only the file is checked for it). Commands and run ids cannot be re-checked later."""
    out: list[tuple[str, str, str]] = []
    for item in items:
        m = _CODE_ITEM_RE.match(item)
        if m is None or "/" not in m["path"] and "." not in m["path"]:
            continue
        rest = (m["rest"] or "").strip()
        symbol = "" if not rest or re.fullmatch(r"\d+(-\d+)?", rest) else rest
        if symbol and not re.fullmatch(r"[A-Za-z_][\w.]*", symbol):
            continue
        out.append((item, m["path"], symbol))
    return out


_SYMBOL_CACHE: dict[tuple[str, str, str, str], bool] = {}


def main_branch(repo_root: Path) -> str | None:
    """The repo's main branch: origin's HEAD, else main, master, HEAD (None when it is no git repo)."""
    from .runtime.learning_gate import _git

    head = _git(repo_root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    candidates = ([head.strip()] if head and head.strip() else []) + ["main", "master", "HEAD"]
    for c in candidates:
        if _git(repo_root, "rev-parse", "--verify", "-q", c) is not None:
            return c
    return None


def _gone_checker(repo_root: Path):
    """`gone(path, symbol)` for the repo's main branch (None when it has none): is the cited file, or the symbol in
    it, missing? One rev-parse and one ls-tree for the checker; a symbol's file is read once per commit (cached), so
    the page's lint stays cheap while main has not moved."""
    from .runtime.learning_gate import _git, file_at

    rev = main_branch(repo_root)
    if rev is None:
        return None
    sha = (_git(repo_root, "rev-parse", rev) or "").strip()
    listing = _git(repo_root, "ls-tree", "-r", "--name-only", sha) if sha else None
    files = set(listing.splitlines()) if listing is not None else None

    def gone(path: str, symbol: str) -> bool:
        if files is not None and path not in files:
            return True
        if not symbol:
            return files is None and file_at(repo_root, rev, path) is None
        key = (str(repo_root), sha, path, symbol)
        if sha and key in _SYMBOL_CACHE:
            return _SYMBOL_CACHE[key]
        text = file_at(repo_root, rev, path)
        result = text is None or symbol not in text
        if sha:
            if len(_SYMBOL_CACHE) > 5000:
                _SYMBOL_CACHE.clear()
            _SYMBOL_CACHE[key] = result
        return result

    return gone


def note_evidence_ok(text: str, repo_root: Path | None) -> bool:
    """Does a note's evidence check out (the bar of an automatic merge)? It has evidence, at least one item backs a
    claim (`learning_gate.supports`) and every cited file or symbol is still on the repo's main branch."""
    from .runtime.learning_gate import supports

    if repo_root is None:
        return False
    meta, body = split_frontmatter(text)
    items = evidence_of(meta, body)
    if not items or not any(supports(i) for i in items):
        return False
    gone = _gone_checker(repo_root)
    if gone is None:
        return False
    return not any(gone(path, symbol) for _item, path, symbol in _code_items(items))


def verify_evidence(vault: Vault, repo_root: Path, repo: str, bump: bool = False) -> list[str]:
    """Check the evidence of every note of `repo` against the repo's main branch (docs/brain.md §7).

    A cited file or symbol that is gone is reported as "<path> cites missing code: <item>". A note whose cited code
    all still exists gets `verified` set to today when `bump` (the 90-day stale flag means "nothing confirmed this")."""
    gone = _gone_checker(repo_root)
    if gone is None:
        return []

    today = date.today().isoformat()
    problems: list[str] = []
    bumped = False
    for p in note_files(vault):
        rel = p.relative_to(vault.path).as_posix()
        if not rel.startswith(f"repos/{repo}/") or is_special(rel):
            continue
        meta, body = split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        code = _code_items(evidence_of(meta, body))
        if not code:
            continue
        missing = [item for item, path, symbol in code if gone(path, symbol)]
        problems.extend(f"{rel} cites missing code: {item}" for item in missing)
        if not missing and bump and str(meta.get("verified") or "")[:10] != today:
            meta["verified"] = today
            vault.write_main(rel, make_note(meta, body), f"Verified {rel}: its evidence still holds")
            bumped = True
    if bumped:
        rebuild(vault)
    return problems


_KIND_PATH_RE = re.compile(r"^repos/[^/]+/[^/]+/(gotchas|conventions|decisions)/[^/]+\.md$")


def notes_without_kind(vault: Vault, repo: str) -> list[BrainNote]:
    """The classifiable notes of `repo` (gotchas, conventions, decisions) that have no `kind` yet."""
    return [n for n in list_notes(vault, repo) if not n.kind and _KIND_PATH_RE.match(n.path)]


def scope_problems(problems: list[str], repo: str | None) -> list[str]:
    """The problems that belong to `repo`: its own notes, `topics/`, and the vault-wide ones (index.md, the layout).
    A problem about a note of another repo is that repo's to show."""
    if not repo:
        return problems
    return [p for p in problems if not p.startswith("repos/") or p.startswith(f"repos/{repo}/")]


def lint(vault: Vault, repo_root: Path | None = None, repo: str | None = None, bump: bool = False) -> list[str]:
    """Problems found in the merged vault: index.md links to a missing note, broken links, links into another repo's
    folder, an over-long hub (its hand-written part).

    With `repo_root` and `repo` (toggle `mifal-153-brain-evidence`) also notes of `repo` that cite code gone from the
    repo's main branch ("cites missing code"); `bump` sets `verified` on the notes whose evidence still holds."""
    problems: list[str] = []
    gated = repo_root is not None and bool(repo)
    cites = verify_evidence(vault, repo_root, repo, bump) if repo_root is not None and repo else []
    con = _connect(vault)
    try:
        notes = {r["id"]: r for r in con.execute("SELECT * FROM notes")}
        index_text = vault.read_note("index.md")
        index_links = {t.strip().removesuffix(".md") for t in links_in(index_text)}
        stems = {nid.rsplit("/", 1)[-1] for nid in notes}
        special = {"index", "log", "BRAIN"}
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
        for row in con.execute("SELECT src, dst FROM links WHERE dst NOT LIKE '?%' AND src NOT IN ('index','log','BRAIN')"):
            mine, theirs = _repo_of_path(notes[row["src"]]["path"]), _repo_of_path(notes[row["dst"]]["path"])
            if mine and theirs and mine != theirs:
                problems.append(
                    f"{notes[row['src']]['path']} links into another repo's folder: [[{row['dst']}]] "
                    "(link only notes of the same repo or topics/)"
                )
        for nid, r in notes.items():
            if r["path"] not in _SPECIAL and not _in_layout(r["path"]):
                problems.append(
                    f"{r['path']} is outside the vault layout: agents never read it. Move it under "
                    "repos/<owner>/<name>/{gotchas,conventions,decisions}/ or topics/"
                )
            if r["path"].endswith("/_hub.md") and word_count(split_generated(r["body"])[0]) > HUB_MAX_WORDS + 50:
                problems.append(f"{r['path']} is over the {HUB_MAX_WORDS}-word briefing cap")
            if gated and not (r["kind"] or "").strip() and _KIND_PATH_RE.match(r["path"]):
                problems.append(f"{r['path']} has no kind (decision, convention, architecture, environment, flaky-test or test-howto)")
            if _is_stale(r["verified"]):
                problems.append(f"{r['path']} was last verified {r['verified']} (stale)")
    finally:
        con.close()
    return scope_problems(problems + cites, repo)


MENU_MAX_LINES = 80
MENU_MAX_CHARS = 8000
_MENU_ORDER = ("gotchas", "decisions", "conventions", "topics")

_STOPWORDS = frozenset(
    "the a an and or of to in on at is are was were be been it its this that for with from by as not no error "
    "failed failure fail line file files test tests tail output self true false none".split()
)
_FAILURE_TOKENS = 8
_FAILURE_NOTE_CAP = 1500


def _tokens(text: str) -> set[str]:
    """Distinctive lowercase words (3+ letters, no digits-only, no stopwords) of a text."""
    return {t for t in re.findall(r"[a-z][a-z0-9_]{2,}", text.lower()) if t not in _STOPWORDS}


def _menu_rank(path: str) -> int:
    parts = path.split("/")
    if parts[0] == "topics":
        return _MENU_ORDER.index("topics")
    folder = parts[3] if len(parts) > 4 and parts[0] == "repos" else ""
    return _MENU_ORDER.index(folder) if folder in _MENU_ORDER[:3] else len(_MENU_ORDER)


def note_menu(vault: Vault, repo: str, relevance_text: str = "") -> str:
    """One line per merged note of `repo` and `topics/`: `- [[id]] (type): summary`; the id IS the path relative to the vault, without `.md`.

    Most relevant to `relevance_text` (the issue text and the changed or planned files) first, then gotchas,
    decisions, conventions and topics, then by path. Never the hub, `how-to-run`, another repo's notes or `raw/`.
    Capped at MENU_MAX_LINES lines and MENU_MAX_CHARS characters, ending with "…and N more". "" when empty."""
    try:
        notes = list_notes(vault, repo)
    except (sqlite3.Error, OSError):
        return ""
    keep = [
        n for n in notes
        if _in_scope(n.path, repo) and n.path != "index.md"
        and Path(n.path).name not in ("_hub.md", "how-to-run.md")
    ]
    wanted = _tokens(relevance_text)

    def score(n: BrainNote) -> int:
        if not wanted:
            return 0
        return len(wanted & _tokens(f"{n.title} {n.summary} {Path(n.path).stem.replace('-', ' ')}"))

    keep.sort(key=lambda n: (-score(n), _menu_rank(n.path), n.path))
    lines: list[str] = []
    used = 0
    for n in keep:
        summary = " ".join((n.summary or n.title).split())[:60]
        line = f"- [[{n.id}]] ({n.type}): {summary}"
        if len(lines) >= MENU_MAX_LINES - 1 or used + len(line) + 1 > MENU_MAX_CHARS - 120:
            break
        lines.append(line)
        used += len(line) + 1
    if len(lines) < len(keep):
        lines.append(f"…and {len(keep) - len(lines)} more: search with the command above")
    return "\n".join(lines)


def failure_notes(
    vault: Vault, repo: str, command: str, tail: str, limit: int = 3, cap: int = _FAILURE_NOTE_CAP,
) -> list[tuple[str, str]]:
    """The notes that best match a failed command and the last lines of its output: [(note id, body capped)].

    The query is the command's words plus the most frequent distinctive words of the last 20 output lines, any of
    them matching. [] when nothing matches or there is no index. Never the hub, `how-to-run` or the index."""
    lines = [ln for ln in tail.splitlines() if ln.strip()][-20:]
    counts: dict[str, int] = {}
    for tok in re.findall(r"[a-z][a-z0-9_]{2,}", " ".join(lines).lower()):
        if tok not in _STOPWORDS:
            counts[tok] = counts.get(tok, 0) + 1
    err = sorted(counts, key=lambda t: (-counts[t], t))[:_FAILURE_TOKENS]
    words = sorted(_tokens(command))[:_FAILURE_TOKENS] + err
    if not words:
        return []
    try:
        hits = search(vault, " ".join(dict.fromkeys(words)), repo, limit=limit * 3, any_terms=True)
    except (sqlite3.Error, OSError):
        return []
    out: list[tuple[str, str]] = []
    for hit in hits:
        if hit.path == "index.md" or Path(hit.path).name in ("_hub.md", "how-to-run.md"):
            continue
        try:
            body = vault.read_note(hit.path)
        except OSError:
            continue
        body = re.sub(r"\A---\n.*?\n---\n", "", body, count=1, flags=re.DOTALL).strip()
        if not body:
            continue
        # a hit must share at least two distinct query words with the note, so common words alone don't match
        if len(set(words) & _tokens(body)) < 2:
            continue
        out.append((hit.id, body[:cap] + ("…" if len(body) > cap else "")))
        if len(out) >= limit:
            break
    return out


_TEST_ID_RE = re.compile(r"(?:[\w./-]+\.py)?::(\w+(?:::\w+)*)|\b(test_\w+)")
_ERROR_LINE_RE = re.compile(r"\b\w*(?:Error|Exception)\b|\bassert\b|\bFAILED\b|\bnot found\b", re.IGNORECASE)


def failure_query(tail: str) -> tuple[list[str], list[str]]:
    """What a failed check names, from the last 20 lines of its output (never the command): (test names, error lines).
    Test names are the pytest `file::test_x` ids and `test_x` words, in order of first appearance."""
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()][-20:]
    tests: list[str] = []
    errors: list[str] = []
    for ln in lines:
        for m in _TEST_ID_RE.finditer(ln):
            name = (m.group(1) or m.group(2)).split("::")[-1]
            if name not in tests:
                tests.append(name)
        if _ERROR_LINE_RE.search(ln) and ln not in errors:
            errors.append(ln[:200])
    return tests, errors


def pack_candidates(vault: Vault, repo: str) -> list[dict]:
    """The notes a step's brain pack may pick from: merged notes of `repo` and `topics/` as
    {id, path, type, title, body, paths, roles}. Never the hub, `how-to-run` or the index. [] without an index."""
    try:
        con = _connect(vault)
    except (sqlite3.Error, OSError):
        return []
    try:
        rows = con.execute("SELECT id, path, type, title, body, paths, roles FROM notes ORDER BY path").fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return [
        {"id": r["id"], "path": r["path"], "type": r["type"], "title": r["title"], "body": (r["body"] or "").strip(),
         "paths": json.loads(r["paths"] or "[]"), "roles": json.loads(r["roles"] or "[]")}
        for r in rows
        if _in_scope(r["path"], repo) and r["path"] != "index.md"
        and Path(r["path"]).name not in ("_hub.md", "how-to-run.md") and (r["body"] or "").strip()
    ]


def list_links(vault: Vault, ids: set[str]) -> list[tuple[str, str]]:
    """The links written in the notes `ids`: (src, dst), dst `?target` when broken or ambiguous."""
    con = _connect(vault)
    try:
        rows = con.execute("SELECT src, dst FROM links ORDER BY src, dst").fetchall()
    finally:
        con.close()
    return [(r[0], r[1]) for r in rows if r[0] in ids]
