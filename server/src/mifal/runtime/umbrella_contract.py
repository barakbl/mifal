"""The contract file of an autonomous umbrella, its checks and a simple lock (docs/autonomous-umbrella.md, #1527).

Not the API contract of a ticket (`contract_check.py`): this is `docs/contract/<umbrella>/contract.yaml` in the shared branch.

State is one JSON row in `settings`, `umbrella_contract:<n>`, apart from `umbrella_mode:<n>` (which `integration` saves whole):
the lock (the contract commit, the text and hash of the file and of every test it names), the requests for a change, the
results per commit and the comparison at the start. Every write is one synchronous read-change-save with no `await`."""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import logging
import re
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from sqlmodel import Session

from .. import yamlio
from ..db import SettingRow
from ..schemas.common import MAX_NEW_ISSUE_TITLE
from ..schemas.umbrella_contract import (
    ContractRequest, Lane, NewTicket, Promise, PromiseResult, TestRule, TicketEstimate, UmbrellaContract,
)
from . import contract_runners, integration, lane_units, targeted_tests
from .checks_runner import run_shell
from .where_to_look import _clean, covers

log = logging.getLogger("mifal.runtime")

KEY = "umbrella_contract:"
KINDS = ("new", "stays")
MAX_LOCKED_BYTES = 200_000
KEEP_COMMITS = 20
CHECK_TIMEOUT_S = 900
_TAIL = 3000
CONTRACT_NOTE = "contract_note"
MAX_NEW_TICKETS = 20


def contract_path(umbrella: int) -> str:
    return f"docs/contract/{umbrella}/contract.yaml"


class ContractError(Exception):
    """The contract file is wrong: one line per mistake, each with the line and what to write."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors


# ------------------------------------------------------------------ reading the file


def split_check(check: str) -> tuple[str, str | None]:
    """`path::name` -> (path, name)."""
    path, _, name = check.partition("::")
    return path, name or None


def _bad_path(path: str) -> bool:
    return not path or path.startswith(("/", "-")) or ".." in PurePosixPath(path).parts or "\\" in path


def parse(text: str, name: str = "contract.yaml") -> UmbrellaContract:
    """The contract from its text. Raises `ContractError` with every mistake found, each naming its line."""
    try:
        data, lines = yamlio.load_lines(text)
    except yamlio.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" line {mark.line + 1}" if mark is not None else ""
        raise ContractError([f"{name}{where}: not valid YAML ({getattr(exc, 'problem', None) or exc}). Fix the indentation or quotes"]) from exc
    errors: list[str] = []

    def at(obj: Any, key: str | None = None) -> str:
        n = lines.get(id(key)) if key is not None and id(key) in lines else lines.get(id(obj), 1)
        return f"{name} line {n}"

    if not isinstance(data, dict) or not isinstance(data.get("promises"), list) or not data["promises"]:
        raise ContractError([f"{name} line 1: no promises. Start the file with `promises:` and a list of promises"])
    promises: list[Promise] = []
    seen: set[str] = set()
    for item in data["promises"]:
        where = at(item)
        if not isinstance(item, dict):
            errors.append(f"{where}: a promise must be a mapping with id, text, kind, check and tickets")
            continue
        pid = item.get("id")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"{where}: the promise has no id. Write `id: C1`")
            continue
        if pid in seen:
            errors.append(f"{where}: the id {pid} is used twice. Give each promise its own id")
        seen.add(pid)
        text_v, kind, check, tickets = item.get("text"), item.get("kind"), item.get("check"), item.get("tickets", [])
        ok = True
        if not isinstance(text_v, str) or not text_v.strip():
            errors.append(f"{where}: {pid} has no text. Write what must be true in `text:`")
            ok = False
        if kind not in KINDS:
            errors.append(f'{where}: {pid} kind is "{kind}". Write kind: new or kind: stays')
            ok = False
        if not isinstance(check, str) or not check.strip():
            errors.append(f"{where}: {pid} has no check. Write `check: <path of a test>` or `check: \"person: what to look at\"`")
            ok = False
        elif check.startswith("person:"):
            if not check.removeprefix("person:").strip():
                errors.append(f"{where}: {pid} says `person:` and not what to look at. Write what the owner should do")
                ok = False
        elif _bad_path(split_check(check)[0]):
            errors.append(f"{where}: {pid} check `{check}` is not a path inside the repo. Write a relative path like server/tests/test_x.py")
            ok = False
        if not isinstance(tickets, list) or any(not isinstance(t, int) or isinstance(t, bool) or t <= 0 for t in tickets):
            errors.append(f"{where}: {pid} tickets must be a list of issue numbers like [72, 73]")
            ok = False
        dropped = item.get("dropped", False)
        if not isinstance(dropped, bool):
            errors.append(f"{where}: {pid} dropped must be true or false")
            ok = False
        if ok:
            promises.append(Promise(
                id=pid, text=text_v.strip(), kind=kind, check=check.strip(), tickets=list(tickets), line=lines.get(id(item), 0),
                dropped=dropped,
            ))
    rules: list[TestRule] = []
    raw_rules = data.get("tests", [])
    if not isinstance(raw_rules, list):
        errors.append(f"{at(raw_rules)}: tests must be a list of rows with paths and run")
        raw_rules = []
    for row in raw_rules:
        paths = row.get("paths") if isinstance(row, dict) else None
        run = row.get("run") if isinstance(row, dict) else None
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths) or not isinstance(run, str) or not run.strip():
            errors.append(f'{at(row)}: a row of tests needs `paths: ["server/**"]` and `run: "<command>"`')
            continue
        rules.append(TestRule(paths=paths, run=run.strip()))
    new_tickets = _parse_new_tickets(data.get("new_tickets", []), seen, errors, at, lines)
    estimates = _parse_estimates(data.get("estimates", []), errors, at, lines)
    raw_new = data.get("new_tickets")
    lanes = _parse_lanes(data.get("lanes", []), [r.get("key") for r in raw_new if isinstance(r, dict)] if isinstance(raw_new, list) else [], errors, at, lines)
    built = _parse_built(data.get("built", []), errors, at)
    if errors:
        raise ContractError(errors)
    return UmbrellaContract(promises=promises, tests=rules, new_tickets=new_tickets, estimates=estimates, lanes=lanes, built=built)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _parse_new_tickets(raw: Any, promise_ids: set[str], errors: list[str], at: Callable[..., str], lines: dict[int, int]) -> list[NewTicket]:
    """The `new_tickets:` rows (#1529): at most 20, each with a key, a title, a text, and optional blockers, promises, an estimate."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        errors.append(f"{at(raw)}: new_tickets must be a list of rows with key, title and text")
        return []
    if len(raw) > MAX_NEW_TICKETS:
        errors.append(f"{at(raw)}: {len(raw)} new tickets, at most {MAX_NEW_TICKETS}. Join some of them")
    out: list[NewTicket] = []
    keys: set[str] = set()
    for item in raw[:MAX_NEW_TICKETS]:
        where = at(item)
        if not isinstance(item, dict):
            errors.append(f"{where}: a new ticket must be a mapping with key, title and text")
            continue
        key, title, text = item.get("key"), item.get("title"), item.get("text")
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{where}: the new ticket has no key. Write `key: T1`")
            continue
        if key in keys:
            errors.append(f"{where}: the key {key} is used twice. Give each new ticket its own key")
        keys.add(key)
        if not isinstance(title, str) or not title.strip():
            errors.append(f"{where}: {key} has no title. Write `title:`")
            continue
        if len(" ".join(title.split())) > MAX_NEW_ISSUE_TITLE:
            errors.append(f"{where}: the title of {key} is over {MAX_NEW_ISSUE_TITLE} characters. Shorten it")
            continue
        if not isinstance(text, str) or not text.strip():
            errors.append(f"{where}: {key} has no text. Write what the ticket must do in `text:`")
            continue
        blocked = item.get("blocked_by", [])
        proms = item.get("promises", [])
        if not isinstance(blocked, list) or any(isinstance(b, bool) or not isinstance(b, (str, int)) for b in blocked):
            errors.append(f"{where}: {key} blocked_by must be a list of keys or issue numbers like [T1, 72]")
            continue
        if not isinstance(proms, list) or any(not isinstance(x, str) for x in proms):
            errors.append(f"{where}: {key} promises must be a list of promise ids like [C1]")
            continue
        for pid in proms:
            if pid not in promise_ids:
                errors.append(f"{where}: {key} names the promise {pid}, which is not in the file. Name one of its promises")
        usd, why = item.get("estimate_usd"), item.get("why", "")
        if usd is not None and (not _is_number(usd) or usd <= 0 or not isinstance(why, str) or not why.strip()):
            errors.append(f"{where}: {key} estimate_usd must be a number above 0, with `why:` saying where it comes from")
            continue
        out.append(NewTicket(
            key=key.strip(), title=" ".join(title.split()), text=text.strip(), blocked_by=list(blocked), promises=list(proms),
            estimate_usd=float(usd) if usd is not None else None, why=why.strip() if isinstance(why, str) else "",
            line=lines.get(id(item), 0),
        ))
    mine = {t.key: t for t in out}
    for t in out:
        for b in t.blocked_by:
            if isinstance(b, str) and b not in mine and b not in keys:
                errors.append(f"contract.yaml line {t.line}: {t.key} is blocked by {b}, which is not a new ticket. Use a key from new_tickets or an issue number")
            elif b == t.key:
                errors.append(f"contract.yaml line {t.line}: {t.key} cannot block itself")
    if _cycle(out):
        errors.append(f"contract.yaml line {raw and lines.get(id(raw[0]), 1) or 1}: the blocked_by links of new_tickets form a cycle. Remove one")
    return out


def _cycle(tickets: list[NewTicket]) -> bool:
    edges = {t.key: {b for b in t.blocked_by if isinstance(b, str) and b != t.key} for t in tickets}
    state: dict[str, int] = {}

    def visit(k: str) -> bool:
        if state.get(k) == 2:
            return False
        if state.get(k) == 1:
            return True
        state[k] = 1
        if any(visit(n) for n in edges.get(k, ())):
            return True
        state[k] = 2
        return False

    return any(visit(k) for k in edges)


def _parse_estimates(raw: Any, errors: list[str], at: Callable[..., str], lines: dict[int, int]) -> list[TicketEstimate]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        errors.append(f"{at(raw)}: estimates must be a list of rows with ticket, usd and why")
        return []
    out: list[TicketEstimate] = []
    for item in raw:
        t = item.get("ticket") if isinstance(item, dict) else None
        usd = item.get("usd") if isinstance(item, dict) else None
        why = item.get("why") if isinstance(item, dict) else None
        if isinstance(t, bool) or not isinstance(t, int) or t <= 0 or not _is_number(usd) or usd <= 0 or not isinstance(why, str) or not why.strip():
            errors.append(f"{at(item)}: an estimate needs `ticket: <number>`, `usd: <above 0>` and `why: <reason>`")
            continue
        out.append(TicketEstimate(ticket=t, usd=float(usd), why=why.strip(), line=lines.get(id(item), 0)))
    return out


def _parse_built(raw: Any, errors: list[str], at: Callable[..., str]) -> list[str]:
    """`built:` (#1581): files a build makes, relative paths or globs. Only read and checked."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or any(not isinstance(p, str) or _bad_path(p.strip()) for p in raw):
        errors.append(f'{at(raw)}: built must be a list of relative paths or globs like ["web/dist/**"]')
        return []
    return [p.strip() for p in raw]


def _fixed_start(pattern: str) -> str:
    """The literal start of a pattern (#1581): the text before the first `*` or `?`; a plain path counts as itself or a folder
    (`path/`); a glob without a slash matches by file name anywhere, so its start is empty."""
    p = _clean(pattern)
    cut = [i for i in (p.find("*"), p.find("?")) if i >= 0]
    if cut:
        return "" if "/" not in p else p[:min(cut)]
    return p.rstrip("/") + "/"


def _clash(a: str, b: str) -> bool:
    x, y = _fixed_start(a), _fixed_start(b)
    return x.startswith(y) or y.startswith(x)


def _reach(edges: dict[str, set[str]], start: str) -> set[str]:
    seen: set[str] = set()
    todo = list(edges.get(start, ()))
    while todo:
        k = todo.pop()
        if k not in seen:
            seen.add(k)
            todo += edges.get(k, ())
    return seen


def _is_id(v: Any) -> bool:
    return (isinstance(v, str) and bool(v.strip())) or (isinstance(v, int) and not isinstance(v, bool) and v > 0)


def _parse_lanes(raw: Any, ticket_keys: list[Any], errors: list[str], at: Callable[..., str], lines: dict[int, int]) -> list[Lane]:
    """The `lanes:` rows (#1581): groups of tickets that change the same files. Checks that need only the file; the numbers of
    the umbrella's tickets are checked by `check_rules`."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        errors.append(f"{at(raw)}: lanes must be a list of rows with key, title, owns and steps")
        return []
    new_keys = {k for k in ticket_keys if isinstance(k, str)}
    out: list[Lane] = []
    seen: set[str] = set()
    for item in raw:
        where = at(item)
        if not isinstance(item, dict):
            errors.append(f"{where}: a lane must be a mapping with key, title, owns and steps")
            continue
        key, title = item.get("key"), item.get("title")
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{where}: the lane has no key. Write `key: L1`")
            continue
        key = key.strip()
        if key in seen:
            errors.append(f"{where}: the lane key {key} is used twice. Give each lane its own key")
            continue
        seen.add(key)
        if key in new_keys:
            errors.append(f"{where}: the lane key {key} is also a key of new_tickets. Give the lane another key")
            continue
        if not isinstance(title, str) or not title.strip():
            errors.append(f"{where}: lane {key} has no title. Write `title:`")
            continue
        if len(" ".join(title.split())) > MAX_NEW_ISSUE_TITLE:
            errors.append(f"{where}: the title of lane {key} is over {MAX_NEW_ISSUE_TITLE} characters. Shorten it")
            continue
        owns, steps, blocked = item.get("owns"), item.get("steps"), item.get("blocked_by", [])
        if not isinstance(owns, list) or not owns:
            errors.append(f'{where}: lane {key} has no owns. Write `owns: ["web/src/post/**"]`, the files the lane may change')
            continue
        if any(not isinstance(p, str) or _bad_path(_clean(p)) for p in owns):
            errors.append(f"{where}: lane {key} owns must be relative paths or globs, without `..`")
            continue
        if not isinstance(steps, list) or not steps:
            errors.append(f"{where}: lane {key} has no steps. Write `steps: [T1, 72]`, keys of new_tickets or issue numbers")
            continue
        if any(not _is_id(s) for s in steps):
            errors.append(f"{where}: lane {key} steps must be keys of new_tickets or issue numbers like [T1, 72]")
            continue
        if blocked is None:
            blocked = []
        if not isinstance(blocked, list) or any(not _is_id(b) for b in blocked):
            errors.append(f"{where}: lane {key} blocked_by must be a list of lane keys, keys of new_tickets or issue numbers")
            continue
        helpers = item.get("helpers", [])
        if helpers is None:
            helpers = []
        if not isinstance(helpers, list) or any(not isinstance(h, str) or not h.strip() for h in helpers):
            errors.append(f'{where}: lane {key} helpers must be a list of texts like ["web/src/lib/date.ts (ticket H1)"]')
            continue
        out.append(Lane(key=key, title=" ".join(title.split()), owns=[p.strip() for p in owns], steps=list(steps),
                        blocked_by=list(blocked), helpers=[" ".join(h.split()) for h in helpers], line=lines.get(id(item), 0)))
    _lane_links(out, new_keys, errors)
    return out


def _lane_links(lanes: list[Lane], new_keys: set[str], errors: list[str]) -> None:
    """Steps, blockers, cycles and clashing files of parsed lanes."""
    owner: dict[str | int, str] = {}
    keys = {ln.key for ln in lanes}
    for ln in lanes:
        for s in ln.steps:
            if isinstance(s, str) and s not in new_keys:
                errors.append(f"contract.yaml line {ln.line}: lane {ln.key} has the step {s}, which is not a key of new_tickets. Use a key from new_tickets or an issue number")
            elif s in owner:
                errors.append(f"contract.yaml line {ln.line}: the step {s} is in lane {owner[s]} and in lane {ln.key}. A ticket is in one lane only")
            else:
                owner[s] = ln.key
    edges: dict[str, set[str]] = {ln.key: set() for ln in lanes}
    for ln in lanes:
        for b in ln.blocked_by:
            if b == ln.key:
                errors.append(f"contract.yaml line {ln.line}: lane {ln.key} cannot block itself")
            elif isinstance(b, str) and b in keys:
                edges[ln.key].add(b)
            elif isinstance(b, str) and b not in new_keys:
                errors.append(f"contract.yaml line {ln.line}: lane {ln.key} is blocked by {b}, which is not a lane or a key of new_tickets. Use a lane key, a key from new_tickets or an issue number")
            elif b in owner:
                errors.append(f"contract.yaml line {ln.line}: lane {ln.key} is blocked by {b}, which is a step of lane {owner[b]}. Block it by the lane {owner[b]}")
    waits = {k: _reach(edges, k) for k in edges}
    for ln in lanes:
        if ln.key in waits[ln.key]:
            errors.append(f"contract.yaml line {ln.line}: lane {ln.key} waits for itself through blocked_by. Remove one link of the cycle")
    for i, a in enumerate(lanes):
        for b in lanes[i + 1:]:
            if b.key in waits[a.key] or a.key in waits[b.key]:
                continue
            pair = next(((x, y) for x in a.owns for y in b.owns if _clash(x, y)), None)
            if pair:
                errors.append(f"contract.yaml line {b.line}: lanes {a.key} and {b.key} own the same files (`{pair[0]}` and `{pair[1]}`) and neither waits for the other. "
                              f"Add one to the other's blocked_by, or change owns")


def test_files(contract: UmbrellaContract) -> list[str]:
    """The test files the promises name, once each, in order."""
    out: list[str] = []
    for p in contract.promises:
        if not p.check.startswith("person:") and (f := split_check(p.check)[0]) not in out:
            out.append(f)
    return out


# ------------------------------------------------------------------ the rules by code


def check_rules(contract: UmbrellaContract, ticket_numbers: list[int]) -> list[str]:
    """Every promise has a ticket, and every ticket it names is a ticket of this umbrella. [] when both hold."""
    errors: list[str] = []
    covered = {pid for t in contract.new_tickets for pid in t.promises}
    for p in contract.promises:
        if not p.tickets and p.id not in covered:
            errors.append(f"contract.yaml line {p.line}: {p.id} has no ticket. Write `tickets: [<number>]` with the ticket that makes it true, "
                          "or add it to the `promises:` of a row of `new_tickets:`")
        for t in p.tickets:
            if t not in ticket_numbers:
                errors.append(f"contract.yaml line {p.line}: {p.id} names #{t}, which is not a ticket of this umbrella. Name one of "
                              + (", ".join(f"#{n}" for n in sorted(ticket_numbers)) or "its tickets"))
    for t in contract.new_tickets:
        for b in t.blocked_by:
            if isinstance(b, int) and b not in ticket_numbers:
                errors.append(f"contract.yaml line {t.line}: {t.key} is blocked by #{b}, which is not a ticket of this umbrella")
    for ln in contract.lanes:
        for s in ln.steps:
            if isinstance(s, int) and s not in ticket_numbers:
                errors.append(f"contract.yaml line {ln.line}: lane {ln.key} has the step #{s}, which is not a ticket of this umbrella")
        for b in ln.blocked_by:
            if isinstance(b, int) and b not in ticket_numbers:
                errors.append(f"contract.yaml line {ln.line}: lane {ln.key} is blocked by #{b}, which is not a ticket of this umbrella")
    for u in lane_units.cycles(contract):  # #1582: a lane waits for a ticket that waits for one of its own steps
        errors.append(f"contract.yaml line {u.line}: lane {u.key} waits for itself: a ticket it waits for (or one of its steps waits for) "
                      "is blocked by a step of the same lane. Change a blocked_by")
    for e in contract.estimates:
        if e.ticket not in ticket_numbers:
            errors.append(f"contract.yaml line {e.line}: the estimate names #{e.ticket}, which is not a ticket of this umbrella")
    return errors


# ------------------------------------------------------------------ running one check


_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
_PM = re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(\S+)")


def _go_module(root: Path, path: str) -> tuple[str, str] | None:
    """(the folder of the nearest `go.mod` above the file, relative to `root`; the package of the file, `./dir` or `.`)."""
    parent = PurePosixPath(path).parent
    for d in [parent, *parent.parents]:
        if (root / d / "go.mod").is_file():
            rel = PurePosixPath(path).parent.relative_to(d)
            mod = "" if str(d) == "." else str(d)
            return mod, "." if str(rel) == "." else f"./{rel}"
    return None


def _script_of(root: Path, cwd: str, seg: str) -> str:
    """The `package.json` script an `npm run x` / `npm test` segment runs ("" when it is none)."""
    m = _PM.match(seg)
    if m is None:
        return ""
    try:
        data = json.loads((root / cwd / "package.json").read_text(encoding="utf-8"))
        script = data["scripts"][m.group(1)]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return script if isinstance(script, str) else ""


def _is_playwright(root: Path, cwd: str, seg: str) -> bool:
    return bool(re.search(r"\bplaywright\s+test\b", seg) or re.search(r"\bplaywright\s+test\b", _script_of(root, cwd, seg)))


def _is_build(root: Path, cwd: str, seg: str) -> bool:
    return not (contract_runners.is_go_test(seg) or _is_playwright(root, cwd, seg) or targeted_tests._runner(seg))  # noqa: SLF001


def _leaf_list(base: str) -> list[tuple[str, str, tuple[str, ...]]]:
    """[(cwd, command, prefix)] of the commands a test command runs in a row."""
    leaves = _leaves(base)
    if not leaves:
        return []
    out = []
    for prefix, seg in leaves:
        cwd, cmd = contract_runners.cwd_and_command(prefix, seg)
        out.append((cwd, cmd, prefix))
    return out


def _playwright_kind(root: Path | None, path: str) -> str:
    """`import` when the file imports `@playwright/test` (only Playwright can run it); `guess` when it only sits in an `e2e`
    folder and names no other runner (Playwright first, then vitest or jest, whose globals need no import); else `no`."""
    text = ""
    if root is not None:
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
    if "@playwright/test" in text:
        return "import"
    if "e2e" in PurePosixPath(path).parts and not re.search(r"vitest|@jest|from ['\"]jest['\"]", text):
        return "guess"
    return "no"


def _go_commands(row_bases: list[tuple[str, bool]], check: str, root: Path) -> tuple[list[targeted_tests.ShellCommand], list[targeted_tests.ShellCommand]]:
    path, name = split_check(check)
    found = _go_module(root, path)
    if found is None:
        return [], []
    mod, package = found
    try:
        names = [name] if name else contract_runners.go_tests((root / path).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return [], []
    if not names:
        return [], []
    for base, is_row in row_bases:
        leaves = _leaf_list(base)
        for i, (_p, seg) in enumerate(_leaves(base) or []):
            prefix = leaves[i][2]
            if not contract_runners.is_go_test(seg):
                continue
            keep = [p for p in prefix if not re.match(r"^cd\s", p)]
            cmd = contract_runners.go_command(seg, names, package)
            if cmd is None:
                continue
            cmd = " && ".join([*keep, cmd])
            builds = [targeted_tests.ShellCommand(c, s) for c, s, _ in leaves[:i] if is_row and _is_build(root, c, s)]
            return builds, [targeted_tests.ShellCommand(mod, cmd)]
    return [], []


def _playwright_commands(row_bases: list[tuple[str, bool]], check: str, root: Path) -> tuple[list[targeted_tests.ShellCommand], list[targeted_tests.ShellCommand]]:
    path, name = split_check(check)
    for base, is_row in row_bases:
        leaves = _leaf_list(base)
        for i, (cwd, seg, _prefix) in enumerate(leaves):
            if not _is_playwright(root, cwd, seg):
                continue
            if cwd and not path.startswith(cwd + "/"):
                continue
            local = path[len(cwd) + 1:] if cwd else path
            titles: list[str] = []
            if name:
                try:
                    titles = contract_runners.playwright_titles((root / path).read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    titles = []
            builds = [targeted_tests.ShellCommand(c, s) for c, s, _ in leaves[:i] if is_row and _is_build(root, c, s)]
            return builds, [targeted_tests.ShellCommand(cwd, contract_runners.playwright_command(seg, local, name, titles))]
    return [], []


def _command_for(
    contract: UmbrellaContract, check: str, base_test_command: str | None, root: Path | None = None,
) -> tuple[list[targeted_tests.ShellCommand], list[targeted_tests.ShellCommand]]:
    """(the builds, the commands) that run one check. The bases are the matching `tests:` rows, then the repo's test command;
    the runner is chosen by the file: `.py` pytest, `_test.go` go test, a script file vitest, jest or Playwright. A build
    (the parts before the test command in a `tests:` row of Go or Playwright) runs once per commit, not once per promise."""
    path, name = split_check(check)
    row_bases = [(r.run, True) for r in contract.tests if covers(r.paths, path)]
    if base_test_command:
        row_bases.append((base_test_command, False))
    if path.endswith("_test.go"):
        return _go_commands(row_bases, check, root) if root is not None else ([], [])
    if path.endswith(_JS_SUFFIXES):
        kind = _playwright_kind(root, path)
        pw_first = kind != "no"
        if pw_first and root is not None:
            found = _playwright_commands(row_bases, check, root)
            if kind == "import" or found[1]:
                return found  # a vitest or jest script can't run a Playwright file
        for base, _ in row_bases:
            cmds = targeted_tests.build_commands(base, [path])
            cmds = [c for c in cmds if root is None or not _is_playwright(root, c.cwd, c.base or c.command)]
            if cmds:
                if name:
                    cmds = [targeted_tests.ShellCommand(c.cwd, f"{c.command} {contract_runners.js_name_option(name)}") for c in cmds]
                return [], cmds
        if not pw_first and root is not None:
            return _playwright_commands(row_bases, check, root)
        return [], []
    for base, _ in row_bases:
        cmds = targeted_tests.build_node_commands(base, [check]) if name else targeted_tests.build_commands(base, [path])
        if cmds:
            return [], cmds
    return [], []


_SKIPPED = re.compile(r"\b\d+ (skipped|deselected|xfailed)\b")
_PASSED = re.compile(r"\b\d+ passed\b")
_NO_FILES = re.compile(r"no test files found|no tests found", re.I)


def classify(
    command: str, code: int | None, output: str, *, timed_out: bool = False, error: str | None = None,
    expect: str | None = None, playwright: bool = False,
) -> PromiseResult:
    """What a finished check says about its promise. Only a clean run is `met`; a check that could not run is never `met`."""
    tail = output[-_TAIL:]
    if timed_out:
        return PromiseResult(state="not_checked", reason="the check timed out")
    if code is None:
        return PromiseResult(state="not_checked", reason=f"the check could not start: {error or 'unknown error'}")
    pytest = bool(re.search(r"\bpytest\b", command))
    if not pytest and contract_runners.is_go_test(command):
        state, reason = contract_runners.classify_go(code, output, tail, expect)
        return PromiseResult(state=state, reason=reason)  # type: ignore[arg-type]
    if code == 0:
        if _NO_FILES.search(output):
            return PromiseResult(state="not_checked", reason="the runner found no test file")
        if _SKIPPED.search(output) and not _PASSED.search(output):
            return PromiseResult(state="not_checked", reason="every test was skipped, none passed")
        return PromiseResult(state="met")
    if code in (126, 127):
        return PromiseResult(state="not_checked", reason=f"the command could not run (exit {code}): {tail[-300:]}")
    if _NO_FILES.search(output) and not pytest:
        return PromiseResult(state="not_checked", reason="the runner found no test file")
    if pytest:
        if code == 1:
            return PromiseResult(state="not_met", reason=tail)
        if code == 2 and re.search(r"error collecting|errors? during collection|Interrupted: \d+ errors?", output, re.I):
            return PromiseResult(state="not_met", reason=tail)
        return PromiseResult(state="not_checked", reason=f"pytest ended with exit {code}, which is not a test result: {tail[-300:]}")
    if code == 1:
        if (playwright or re.search(r"\bplaywright\b", command)) and contract_runners.playwright_not_checked(output):
            return PromiseResult(state="not_checked", reason=f"Playwright could not run (a missing browser or a web server that did not start): {tail[-300:]}")
        return PromiseResult(state="not_met", reason=tail)
    return PromiseResult(state="not_checked", reason=f"the runner ended with exit {code}: {tail[-300:]}")


async def run_check(
    promise: Promise, contract: UmbrellaContract, root: Path, env: dict[str, str], base_test_command: str | None,
    timeout_s: int = CHECK_TIMEOUT_S, builds: dict[tuple[str, str], PromiseResult] | None = None,
) -> PromiseResult:
    """The result of one promise, in the tree `root`. Nothing is run for a `person` promise. `builds` remembers the builds
    that ran before a Go or Playwright test (one dict per commit): each runs once, not once per promise."""
    if promise.check.startswith("person:"):
        return PromiseResult(state="person", reason=promise.check.removeprefix("person:").strip())
    path = split_check(promise.check)[0]
    if not (root / path).is_file():
        return PromiseResult(state="not_checked", reason=f"the test file {path} is not in the branch")
    pre, cmds = _command_for(contract, promise.check, base_test_command, root)
    if not cmds:
        return PromiseResult(state="not_checked", reason="no test command is known that can run this file")
    memo = builds if builds is not None else {}
    for b in pre:
        key = (b.cwd, b.command)
        if key not in memo:
            res = await run_shell(b.command, cwd=root / b.cwd if b.cwd else root, env=env, timeout_s=timeout_s)
            ok = res.exit_code == 0 and not res.timed_out and not res.error
            memo[key] = PromiseResult(state="met") if ok else PromiseResult(
                state="not_checked", reason=f"the build before the test failed: {(res.error or res.output)[-300:]}")
        if memo[key].state != "met":
            return memo[key]
    last = PromiseResult(state="met")
    for c in cmds:
        res = await run_shell(c.command, cwd=root / c.cwd if c.cwd else root, env=env, timeout_s=timeout_s)
        last = classify(
            c.command, res.exit_code, res.output, timed_out=res.timed_out, error=res.error,
            expect=split_check(promise.check)[1], playwright=_is_playwright(root, c.cwd, c.command))
        if last.state != "met":
            return last
    return last


_EXAMPLES = (
    (".go", '- {paths: ["go/**"], run: "cd go && go test ./..."}'),
    (".py", '- {paths: ["tests/**"], run: "pytest"}'),
    ("", '- {paths: ["web/e2e/**"], run: "cd web && npx playwright test"}'),
)


def check_checks(contract: UmbrellaContract, root: Path, base: str | None) -> list[str]:
    """The contract ticket's two rules about checks: every check has a command that can run it, and no two promises have the
    same check. One line each, with the line and what to write. Only the contract ticket's tests step calls this (not
    `check_rules`, which also runs on a locked contract: a new error there would block an umbrella that nobody can mend)."""
    errors: list[str] = []
    seen: dict[str, str] = {}
    for p in contract.promises:
        if p.dropped or p.check.startswith("person:"):
            continue
        path, name = split_check(p.check)
        if not (root / path).is_file():
            continue  # `_contract_start_errors` names a missing file
        if p.check in seen:
            errors.append(f"contract.yaml line {p.line}: {p.id} has the same check as {seen[p.check]}. Write `{path}::<test name>` so each promise has its own test")
            continue
        seen[p.check] = p.id
        if path.endswith("_test.go"):
            try:
                names = contract_runners.go_tests((root / path).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if not names or (name and name.split("/")[0] not in names):
                errors.append(f"contract.yaml line {p.line}: {p.id}: {path} has no `func {name.split('/')[0] if name else 'Test…'}(`. "
                              "Name a test function of the file")
                continue
        if _command_for(contract, p.check, base, root)[1]:
            continue
        if path.endswith("_test.go"):
            bases = [r.run for r in contract.tests if covers(r.paths, path)] + ([base] if base else [])
            broken = next((seg for b in bases for _c, seg in (_leaves(b) or [(None, b)]) if contract_runners.is_go_test(seg)
                           and contract_runners.go_open_bracket(seg)), None)
            if broken:
                errors.append(
                    f"contract.yaml line {p.line}: {p.id}: the `go test` command `{broken}` can't be taken apart to run `{p.check}` "
                    "(a bracket opens before `go test` and closes after it). Write it without the bracket, for example "
                    "`cd go && go test ./...`")
                continue
        example = next(e for ext, e in _EXAMPLES if path.endswith(ext))
        errors.append(
            f"contract.yaml line {p.line}: {p.id}: no command can run `{p.check}`. Add a row to `tests:` that runs it, for example "
            f"`{example}`. mifal can run pytest, vitest, jest, `go test` and Playwright; a test in any other language needs a test in one "
            "of these, or `check: \"person: ...\"`")
    return errors


# ------------------------------------------------------------------ the stored state


def read(engine: Any, umbrella: int) -> dict[str, Any]:
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
    try:
        data = json.loads(row.value_json) if row is not None else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def update(engine: Any, umbrella: int, fn: Callable[[dict[str, Any]], Any]) -> Any:
    """Read, change and save in one go. `fn` is synchronous: nothing awaits between the read and the save."""
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY}{umbrella}")
        try:
            data = json.loads(row.value_json) if row is not None else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        out = fn(data)
        s.merge(SettingRow(key=f"{KEY}{umbrella}", value_json=json.dumps(data)))
        s.commit()
    return out


def umbrella_for(engine: Any, ticket: int) -> int | None:
    """The autonomous umbrella `ticket` belongs to (a sub-ticket), else None: then nothing here applies."""
    parent = integration.umbrella_of_sub(engine, ticket)
    if parent is None:
        return None
    return parent if integration.state(engine, parent).get("autonomous") is True else None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _linked(root: Path, rel: str) -> bool:
    """True when `rel` or a folder above it, under `root`, is a symlink, or the path leaves `root`. Such a path is never read
    through or written through (a Coder could point it at a file outside the worktree)."""
    p = root
    for part in PurePosixPath(rel).parts:
        p = p / part
        if p.is_symlink():
            return True
    try:
        return not p.resolve().is_relative_to(root.resolve())
    except OSError:
        return True


def _disk(root: Path, rel: str) -> str | None:
    """The text of `rel`, or None when it is missing or reached through a symlink (it then counts as changed)."""
    if _linked(root, rel):
        return None
    try:
        return (root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _write(root: Path, rel: str, text: str) -> None:
    """Write `rel` as a regular file: a symlink at it, or on the way to it, is removed first (the link, never its target)."""
    p = root
    for part in PurePosixPath(rel).parts[:-1]:
        p = p / part
        if p.is_symlink():
            p.unlink()
    target = root / rel
    if target.is_symlink():
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.parent.resolve().is_relative_to(root.resolve()):
        raise ContractError([f"{rel} is outside the worktree"])
    target.write_text(text, encoding="utf-8")


def contract_of(data: dict[str, Any]) -> UmbrellaContract | None:
    """The locked contract. The numbers of the tickets mifal opened (`data["opened"]`, key -> number) are added to the `tickets`
    of the promises their rows name: the file is not rewritten, and every reader sees the same contract (#1529)."""
    lock = data.get("lock")
    if not (isinstance(lock, dict) and "contract" in lock):
        return None
    contract = UmbrellaContract.model_validate(lock["contract"])
    contract.promises = [p for p in contract.promises if not p.dropped]  # #1532: a promise the owner dropped is checked by nobody
    fixes = data.get("fix_tickets")  # #1532: the tickets the gate opened for a promise
    if isinstance(fixes, dict):
        for number, pids in fixes.items():
            for p in contract.promises:
                if isinstance(pids, list) and p.id in pids and int(number) not in p.tickets:
                    p.tickets.append(int(number))
    opened = data.get("opened")
    if isinstance(opened, dict) and opened:
        for nt in contract.new_tickets:
            number = opened.get(nt.key)
            if isinstance(number, int):
                for p in contract.promises:
                    if p.id in nt.promises and number not in p.tickets:
                        p.tickets.append(number)
    _lane_tickets(contract, data)
    return contract


def _lane_tickets(contract: UmbrellaContract, data: dict[str, Any]) -> None:
    """#1582: a step of a lane has no ticket of its own. A promise that names an existing step, or a new row that is a step,
    names the lane's ticket instead (once it is opened), so that every reader of `tickets` follows the lane."""
    opened, saved = data.get("opened"), data.get("lanes")
    if not (isinstance(opened, dict) and isinstance(saved, dict)):
        return
    rows = {r.key: r for r in contract.new_tickets}
    for ln in contract.lanes:
        number, taken = opened.get(ln.key), saved.get(ln.key)
        if not isinstance(number, int) or not isinstance(taken, list):
            continue
        covered = {pid for s in taken if isinstance(s, str) and s in rows for pid in rows[s].promises}
        for p in contract.promises:
            kept = [t for t in p.tickets if t not in taken]
            if (len(kept) != len(p.tickets) or p.id in covered) and number not in kept:
                kept.append(number)
            p.tickets = kept


# ------------------------------------------------------------------ the lock


def ensure_lock(engine: Any, index: Any, git: Any, umbrella: int, worktree: Path) -> bool:
    """Take the lock once the contract ticket is in the shared branch: the commit, the contract, and the text and hash of
    the file and of every test it names. True when there is a lock afterwards. A contract that can't be read leaves no
    lock (the contract ticket's own tests step reports why); it is tried again at the next call."""
    st = integration.state(engine, umbrella)
    if read(engine, umbrella).get("lock"):
        return True
    ticket, branch = st.get("contract_ticket"), str(st.get("branch") or integration.branch_name(umbrella))
    if not isinstance(ticket, int) or git is None or not integration.merged_into_branch(index, ticket, branch):
        return False
    try:
        commit = git.rev_parse(f"origin/{branch}", worktree)
        text = git.show_file(f"origin/{branch}", contract_path(umbrella), worktree)
        if text is None:
            return False
        contract = parse(text)
        files: dict[str, dict[str, str]] = {}
        for rel in [contract_path(umbrella), *test_files(contract)]:
            body = text if rel == contract_path(umbrella) else git.show_file(f"origin/{branch}", rel, worktree)
            if body is not None and len(body) <= MAX_LOCKED_BYTES:
                files[rel] = {"hash": _sha(body), "text": body}
    except Exception as exc:  # noqa: BLE001 - a broken contract or git must not stop a commit
        log.info("umbrella %s: the contract is not locked yet: %s", umbrella, exc)
        return False
    update(engine, umbrella, lambda d: d.setdefault("lock", {"commit": commit, "contract": contract.model_dump(mode="json"), "files": files}))
    return True


def put_back(engine: Any, index: Any, git: Any, ticket: int, worktree: Path, base_ref: str | None = None) -> list[str]:
    """Before a commit of a work ticket: a locked file that is changed, deleted or renamed gets its original text back.
    Returns the paths put back (empty without a lock or flag). The lock holds the accepted text of a change, so an accepted
    change is not undone. `base_ref` is not used: a locked file always goes back to the lock's text, also when the base
    branch changed it (a known gap, see docs/autonomous-umbrella.md)."""
    umbrella = umbrella_for(engine, ticket)
    if umbrella is None or not ensure_lock(engine, index, git, umbrella, worktree):
        return []
    files = read(engine, umbrella).get("lock", {}).get("files", {})
    back: list[str] = []
    for rel, info in files.items():
        now = _disk(worktree, rel)
        if now is not None and _sha(now) == info["hash"]:
            continue
        _write(worktree, rel, info["text"])
        back.append(rel)
    return back


def put_built_back(engine: Any, index: Any, git: Any, ticket: int, worktree: Path) -> list[str]:
    """#1585: before a commit of a lane or a work ticket, the files that match the contract's `built:` go back to what the
    shared branch has (`MERGE_HEAD` while a merge is open, else the merge base with the shared branch), so a build is never
    committed twice: the gate builds once. A no-op without an umbrella, a lock or `built`. Returns the paths put back."""
    umbrella = umbrella_for(engine, ticket)
    if umbrella is None or git is None or not ensure_lock(engine, index, git, umbrella, worktree):
        return []
    row = read(engine, umbrella)
    built = [str(p) for p in (row.get("lock", {}).get("contract", {}) or {}).get("built", []) if isinstance(p, str)]
    if not built:
        return []
    branch = str(integration.state(engine, umbrella).get("branch") or integration.branch_name(umbrella))
    ref = git.rev_parse("MERGE_HEAD", worktree) if git.merging(worktree) else git.merge_base("HEAD", f"origin/{branch}", worktree)
    return git.restore_paths(worktree, ref, built)


def _base_text(git: Any, base_ref: str | None, rel: str, worktree: Path) -> str | None:
    if git is None or not base_ref:
        return None
    try:
        return git.show_file(base_ref, rel, worktree)
    except Exception:  # noqa: BLE001 - no base text: the file counts as changed
        return None


def proposals(engine: Any, ticket: int, changes: list[Any], worktree: Path, git: Any = None, base_ref: str | None = None,
              ) -> list[tuple[Any, dict[str, str]]]:
    """For the asks of a Coder's handover: the Coder's version of the tests each promise names, read before `put_back`. A
    file the Coder did not change (it equals the lock, or the ticket's base) is not sent: the ask is the text only."""
    umbrella = umbrella_for(engine, ticket)
    contract = contract_of(read(engine, umbrella)) if umbrella is not None else None
    out: list[tuple[Any, dict[str, str]]] = []
    if contract is None:
        return out
    for ch in changes:
        promise = next((p for p in contract.promises if p.id == ch.promise), None)
        mine: dict[str, str] = {}
        if promise is not None and not promise.check.startswith("person:"):
            rel = split_check(promise.check)[0]
            t = _disk(worktree, rel)
            locked = read(engine, umbrella).get("lock", {}).get("files", {}).get(rel)
            if t is not None and not (locked and locked["text"] == t) and t != _base_text(git, base_ref, rel, worktree):
                mine[rel] = t
        out.append((ch, mine))
    return out


# ------------------------------------------------------------------ requests for a change


MAX_DIFF_CHARS = 6000


def _diff_text(locked: dict[str, Any], files: dict[str, str]) -> str:
    """The unified diff of each proposed test against its locked text."""
    out: list[str] = []
    for rel, body in files.items():
        old = locked.get(rel, {}).get("text", "")
        out += difflib.unified_diff(old.splitlines(), body.splitlines(), f"locked/{rel}", f"proposed/{rel}", lineterm="", n=2)
    return "\n".join(out)


def add_requests(engine: Any, ticket: int, asks: list[tuple[Any, dict[str, str]]]) -> list[str]:
    """Store what a Coder asked for. Returns a line for each ask that was not taken (unknown promise, repeated refusal)."""
    umbrella = umbrella_for(engine, ticket)
    if umbrella is None:
        return []
    notes: list[str] = []

    def go(d: dict[str, Any]) -> None:
        contract = contract_of(d)
        reqs = [ContractRequest.model_validate(r) for r in d.get("requests", [])]
        for ch, files in asks:
            promise = next((p for p in contract.promises if p.id == ch.promise), None) if contract else None
            if promise is None:
                notes.append(f"{ch.promise} is not a promise of the contract")
                continue
            if any(r.ticket == ticket and r.promise == ch.promise and r.state == "refused" and r.new_text == ch.new_text and r.why == ch.why for r in reqs):
                notes.append(f"{ch.promise}: the same ask was refused already")
                continue
            reqs = [r for r in reqs if not (r.ticket == ticket and r.promise == ch.promise and r.state == "waiting")]
            if len(_diff_text(d["lock"]["files"], files)) > MAX_DIFF_CHARS:
                notes.append(f"{ch.promise}: the changed tests are too long to show the flight inspector; only the new text is asked")
                files = {}
            seen = {rel: d["lock"]["files"][rel]["hash"] for rel in files if rel in d["lock"]["files"]}
            reqs.append(ContractRequest(
                id=uuid.uuid4().hex[:8], ticket=ticket, promise=ch.promise, new_text=ch.new_text, why=ch.why,
                old_text=promise.text, files=files, seen=seen))
        d["requests"] = [r.model_dump(mode="json") for r in reqs]

    update(engine, umbrella, go)
    return notes


def brief_section(engine: Any, ticket: int) -> str:
    """The Coder's brief in a ticket of an autonomous umbrella: its promises, the files mifal keeps as locked, and how to ask for
    a change ("" when no contract applies, so other briefs stay as they are)."""
    contract, _ = _contract_and_red(engine, ticket, None)
    umbrella = umbrella_for(engine, ticket)
    if contract is None or umbrella is None:
        return ""
    own = [p for p in contract.promises if ticket in p.tickets]
    files = sorted(read(engine, umbrella).get("lock", {}).get("files", {}))
    lines = ["## The contract of this umbrella", "",
             "This ticket is part of an autonomous umbrella. mifal checks its promises itself and puts the contract file and the "
             "tests it names back to their locked text before every commit: do not edit, delete or rename them."]
    lines += ["", "Promises of this ticket (their checks run in your tests step):"] + [f"- {p.id} ({p.kind}): {p.text} | check: {p.check}" for p in own] if own else []
    lines += ["", "Locked files: " + ", ".join(f"`{f}`" for f in files)] if files else []
    lines += ["", "Which tests a change needs (from the contract, `tests:`):"] + [f"- `{', '.join(r.paths)}`: `{r.run}`" for r in contract.tests] if contract.tests else []
    lines += ["", "If a promise is wrong or can't be met as written, do not change its test. Ask for a change in your handover and go on "
              "(the flight inspector decides): add `\"contract_changes\": [{\"promise\": \"<id>\", \"new_text\": \"<the promise as it should read>\", "
              "\"why\": \"<why>\"}]` to the block. Never ask only to make a check pass."]
    return "\n".join(lines)


REVIEW_QUESTIONS = (
    "## The contract ticket: three questions",
    "",
    "This ticket writes the contract of an autonomous umbrella. Besides your usual review, answer these three, each as a finding "
    "when the answer is yes:",
    "",
    "1. **What is missing?** A goal, a ticket or a part of the goal that no promise and no ticket covers.",
    "2. **What can't really be checked?** A promise whose check can't tell done from not done (it needs a person, a real service, "
    "a model, or it tests only that a file exists).",
    "3. **What could be met without doing the work?** A promise whose check would pass if the ticket did nothing, or only the "
    "easy part (an empty function, a skipped test, a check that is green today).",
)


def reviewer_section(engine: Any, ticket: int) -> str:
    """The reviewers' brief in the contract ticket of an autonomous umbrella: the three questions ("" in any other ticket)."""
    parent = integration.parent_of(engine, ticket)
    if parent is None:
        return final_review_section(engine, ticket)  # #1585: the umbrella's own final review
    st = integration.state(engine, parent)
    if st.get("mode") != integration.INTEGRATED or st.get("autonomous") is not True or st.get("contract_ticket") != ticket:
        return ""
    return "\n".join(REVIEW_QUESTIONS + LANE_QUESTIONS)


LANE_QUESTIONS = (
    "",
    "### Lanes (#1585)",
    "",
    "Also check how the contract groups the work, each as a finding when the answer is yes:",
    "",
    "- Two tickets change the same files but are not in one lane (a lane's `owns` lists its files).",
    "- Two or more lanes need the same helper (dates, pictures, an API client) and it is not a small ticket of its own that "
    "those lanes are `blocked_by` and name in `helpers`.",
    "- A lane is clearly over 1,000 changed lines.",
    "- A source file is listed in `built` (only files a build makes belong there), or a dependency lockfile (it is never built output).",
)


def final_review_section(engine: Any, umbrella: int) -> str:
    """#1585: for the final review of an autonomous umbrella with lanes: each lane with its files, and the question about copies."""
    st = integration.state(engine, umbrella)
    if st.get("mode") != integration.INTEGRATED or st.get("autonomous") is not True:
        return ""
    lanes = (read(engine, umbrella).get("lock", {}).get("contract", {}) or {}).get("lanes", [])
    if not lanes:
        return ""
    lines = ["## Lanes: did two lanes build the same thing twice?", "",
             "The work was built in lanes, each in its own ticket. Look for a function, component, query or helper that two lanes "
             "wrote twice. A copy is a finding with `file` set and severity `blocking`: it becomes a fix ticket that joins them.", ""]
    for ln in lanes:
        owns = ", ".join(f"`{p}`" for p in ln.get("owns", []))
        lines.append(f"- {ln.get('key')}: {ln.get('title')} (owns {owns})")
    return "\n".join(lines)


def requests_of(engine: Any, umbrella: int, state: str | None = None) -> list[ContractRequest]:
    out = [ContractRequest.model_validate(r) for r in read(engine, umbrella).get("requests", [])]
    return [r for r in out if state is None or r.state == state]


def waiting_for(engine: Any, ticket: int) -> set[str]:
    """The promises with a request of this ticket that waits for the decision."""
    umbrella = umbrella_for(engine, ticket)
    return {r.promise for r in requests_of(engine, umbrella, "waiting") if r.ticket == ticket} if umbrella is not None else set()


def request_section(engine: Any, umbrella: int) -> str:
    """The text of the waiting requests for the flight inspector's prompt, built from the stored rows ("" when none)."""
    waiting = requests_of(engine, umbrella, "waiting")
    if not waiting:
        return ""
    lines = ["## Contract change requests",
             "A Coder asks to change a promise. Accept only when the old text is wrong or can't be met as written, and the new text "
             "still says what the owner wants. Never accept a change that only makes a check pass. Answer each in `contract_decisions`.", ""]
    locked = read(engine, umbrella).get("lock", {}).get("files", {})
    for r in waiting:
        lines += [f"### Request {r.id}: #{r.ticket} on {r.promise}", f"Old text: {r.old_text}", f"New text: {r.new_text}", f"Why: {r.why}",
                  f"Tests it sends: {', '.join(r.files) or 'none'}"]
        if r.files:
            lines += ["Change of the tests (accept only when it keeps what the promise checks):", "```diff", _diff_text(locked, r.files), "```"]
        lines.append("")
    return "\n".join(lines)


def settle(engine: Any, umbrella: int, decisions: list[Any], asked: set[str] | None = None) -> list[ContractRequest]:
    """Record the inspector's answers. A request of the prompt (`asked`; all waiting ones when None) with no answer is
    refused: the contract stays. A request that came in after the prompt was built keeps waiting. Returns what was decided."""
    answers = {d.request: d for d in decisions}
    done: list[ContractRequest] = []

    def go(d: dict[str, Any]) -> None:
        reqs = [ContractRequest.model_validate(r) for r in d.get("requests", [])]
        lock_files = d.get("lock", {}).get("files", {})
        for r in reqs:
            if r.state != "waiting" or (asked is not None and r.id not in asked):
                continue
            a = answers.get(r.id)
            if a is None:
                r.state, r.reason = "refused", "the flight inspector gave no answer"
            elif not a.accept:
                r.state, r.reason = "refused", a.why or "refused"
            elif any(rel in lock_files and lock_files[rel]["hash"] != h for rel, h in r.seen.items()):
                r.state, r.reason = "refused", "the test changed in the contract since the request"
            else:
                r.state, r.reason = "accepted", a.why or "accepted"
            done.append(r.model_copy())
        d["requests"] = [r.model_dump(mode="json") for r in reqs]

    update(engine, umbrella, go)
    return done


def replace_text(yaml_text: str, promise_id: str, new_text: str) -> str:
    """The contract text with only the `text` value of one promise replaced (comments and layout stay). Raises
    `ContractError` when the result is not the same contract but for that text."""
    before = parse(yaml_text)
    promise = next((p for p in before.promises if p.id == promise_id), None)
    if promise is None:
        raise ContractError([f"{promise_id} is not a promise of the contract"])
    lines = yaml_text.splitlines(keepends=True)
    start = promise.line - 1
    for i in range(start, len(lines)):
        if i > start and re.match(r"\s*-\s", lines[i]) and lines[i].lstrip().startswith("- id:"):
            break
        m = re.match(r"^(\s*(?:-\s+)?text:\s*)(.*?)(\s+#.*)?(\r?\n)?$", lines[i])
        if m:
            lines[i] = f"{m.group(1)}{json.dumps(new_text, ensure_ascii=False)}{m.group(3) or ''}{m.group(4) or ''}"
            break
    else:
        raise ContractError([f"{promise_id}: could not find its text line"])
    out = "".join(lines)
    after = parse(out)
    expect = before.model_copy(deep=True)
    for p in expect.promises:
        if p.id == promise_id:
            p.text = new_text.strip()
    strip = lambda c: [(p.id, p.text, p.kind, p.check, p.tickets) for p in c.promises]  # noqa: E731
    if strip(after) != strip(expect) or after.tests != before.tests:
        raise ContractError([f"{promise_id}: the new text would change more than the text; the file was left alone"])
    return out


_WRITE_LOCKS: dict[int, asyncio.Lock] = {}


async def write_accepted(rt: Any, umbrella: int, branch: str) -> list[str]:
    """Write each accepted request that is not written: the new text in the contract, the proposed tests, one commit, a push,
    the new lock and a line in the log. A request that can't be written now stays and is tried again at the next pass.
    One write at a time per umbrella. Returns the log lines."""
    async with _WRITE_LOCKS.setdefault(umbrella, asyncio.Lock()):
        return await _write_accepted(rt, umbrella, branch)


async def _write_accepted(rt: Any, umbrella: int, branch: str) -> list[str]:
    from .. import autonomous  # late: it imports the runtime

    pending = [r for r in requests_of(rt.engine, umbrella, "accepted") if not r.written]
    if not pending:
        return []
    lines: list[str] = []
    worktree = rt.paths.worktree(str(umbrella))
    await integration.refresh_worktree(rt, umbrella, branch)
    path = contract_path(umbrella)
    old_lock = read(rt.engine, umbrella).get("lock", {})
    old_files = old_lock.get("files", {})
    text = _disk(worktree, path)
    if text is None:
        raise ContractError([f"{path} is missing or a link in the umbrella worktree"])
    changed: dict[str, str | None] = {}
    written: list[ContractRequest] = []
    for r in pending:
        try:
            text = replace_text(text, r.promise, r.new_text)
        except ContractError as exc:
            _mark(rt.engine, umbrella, r.id, written=True, state="refused", reason=f"could not be written: {exc.errors[0]}")
            autonomous.log_event(rt, umbrella, "contract", f"Change of {r.promise} from #{r.ticket} could not be written: {exc.errors[0]}", ticket=r.ticket)
            continue
        written.append(r)
        changed.update(r.files)
    if not written:
        return []
    done = {r.id for r in written}
    before = {r.id: {rel: old_files[rel]["text"] for rel in r.files if rel in old_files} for r in written}  # to bring the old promise back (#1532)

    def mark(d: dict[str, Any]) -> None:
        for r in d.get("requests", []):
            if r["id"] in done and r["state"] == "accepted":
                r["written"] = True
                r["old_files"] = before[r["id"]]

    await commit_contract(rt, umbrella, branch, text, changed, f"Contract of #{umbrella}: " + ", ".join(f"{r.promise} (#{r.ticket})" for r in written), mark)
    for r in written:
        line = f"Change of {r.promise} from #{r.ticket} accepted. Old text: {r.old_text!r}. New text: {r.new_text!r}. Why: {r.why}. Decision: {r.reason}"
        autonomous.log_event(rt, umbrella, "contract", line, ticket=r.ticket)
        lines.append(line)
    return lines


async def commit_contract(
    rt: Any, umbrella: int, branch: str, text: str, files: dict[str, str | None], message: str, also: Callable[[dict[str, Any]], Any] | None = None,
) -> str:
    """Write the contract file and `files` (path -> new text; None deletes the file) into the umbrella worktree, commit, push,
    and take the new lock in one save (`also` changes the stored row in the same save). Returns the commit. A push that fails
    leaves the worktree as the branch is, and raises."""
    git = rt.ports.git
    worktree = rt.paths.worktree(str(umbrella))
    path = contract_path(umbrella)
    old_lock = read(rt.engine, umbrella).get("lock", {})
    for rel, body in files.items():
        if body is None:
            if not _linked(worktree, rel):
                (worktree / rel).unlink(missing_ok=True)
        else:
            _write(worktree, rel, body)
    _write(worktree, path, text)
    contract = parse(text)
    try:
        async with rt.git("writing the contract change"):
            await asyncio.to_thread(git.commit_all, worktree, message)
            sha = await asyncio.to_thread(git.rev_parse, "HEAD", worktree)
            await asyncio.to_thread(git.push, worktree, branch, False)  # the last step that can fail; also when the commit is there from a push that failed
    except Exception:
        # the next pass writes it again from the branch as it is, not on top of a commit that was never pushed. The fetch and the
        # reset are tried apart: a fetch that fails (the remote is down) must not leave the unpushed commit in the worktree (#1571)
        try:
            async with rt.git("resetting the umbrella worktree"):
                try:
                    await asyncio.to_thread(git.fetch, branch)
                except Exception:  # noqa: BLE001
                    log.warning("umbrella %s: could not fetch after a failed push", umbrella, exc_info=True)
                await asyncio.to_thread(git.reset_hard, worktree, f"origin/{branch}")
        except Exception:  # noqa: BLE001
            log.warning("umbrella %s: could not reset the worktree after a failed push", umbrella, exc_info=True)
        raise
    locked = dict(old_lock.get("files", {}))
    for rel in [path, *files]:
        body = _disk(worktree, rel)
        if body is not None:
            locked[rel] = {"hash": _sha(body), "text": body}
        else:
            locked.pop(rel, None)

    def go(d: dict[str, Any]) -> None:
        d["lock"] = {"commit": sha, "contract": contract.model_dump(mode="json"), "files": locked}
        if also is not None:
            also(d)

    update(rt.engine, umbrella, go)
    return sha


def _mark(engine: Any, umbrella: int, rid: str, **fields: Any) -> None:
    def go(d: dict[str, Any]) -> None:
        for r in d.get("requests", []):
            if r["id"] == rid:
                r.update(fields)

    update(engine, umbrella, go)


# ------------------------------------------------------------------ running all checks, and the comparison


def results_of(engine: Any, umbrella: int, commit: str) -> dict[str, PromiseResult] | None:
    """The results stored for exactly this commit; a result of another commit is never returned."""
    got = read(engine, umbrella).get("results", {}).get(commit)
    return {k: PromiseResult.model_validate(v) for k, v in got.items()} if isinstance(got, dict) else None


def store_results(engine: Any, umbrella: int, commit: str, results: dict[str, PromiseResult]) -> None:
    def go(d: dict[str, Any]) -> None:
        all_ = d.setdefault("results", {})
        all_[commit] = {k: v.model_dump(mode="json") for k, v in results.items()}
        for old in list(all_)[:-KEEP_COMMITS]:
            del all_[old]

    update(engine, umbrella, go)


async def run_contract(
    rt: Any, umbrella: int, contract: UmbrellaContract, root: Path, commit: str, *, store: bool = True,
) -> dict[str, PromiseResult]:
    """Every promise's check once, in `root` (a tree at `commit`); the results are stored for that commit only (not with
    `store=False`: the contract ticket's own tests step asks before there is a lock)."""
    from ..explorer import run_install
    from ..profile import load_profile
    from . import port_blocks
    from .check_slots import check_env
    from .executor import load_allowed_env

    prof = load_profile(rt.project)
    cmd = prof.commands.get("test") if prof is not None else None
    base = cmd.command if cmd is not None and cmd.command.strip() else None
    env = check_env(dict(load_allowed_env(rt.project)), check_slots=1)
    results: dict[str, PromiseResult] = {}
    builds: dict[tuple[str, str], PromiseResult] = {}
    install_failed = ""
    if prof is not None and prof.install is not None and prof.install.command.strip() and any(not p.check.startswith("person:") for p in contract.promises):
        code, output, error = await run_install(prof.install.command.strip(), root, env, CHECK_TIMEOUT_S)
        if code != 0 or error:
            install_failed = f"the install command failed: {error or output[-300:]}"
    async with port_blocks.held(rt.project.home, f"contract #{umbrella} checks") as ports:
        env = {**env, **ports.env}
        for p in contract.promises:
            if install_failed and not p.check.startswith("person:"):
                results[p.id] = PromiseResult(state="not_checked", reason=install_failed)
            else:
                results[p.id] = await run_check(p, contract, root, env, base, builds=builds)
    if store:
        store_results(rt.engine, umbrella, commit, results)
    return results


def compare(contract: UmbrellaContract, results: dict[str, PromiseResult]) -> dict[str, list[str]]:
    """The start comparison: `new` promises that are already green, `stays` promises that are red, and what could not be checked."""
    out: dict[str, list[str]] = {"new_but_met": [], "stays_but_red": [], "not_checked": [], "person": []}
    for p in contract.promises:
        r = results.get(p.id)
        if r is None:
            continue
        if p.kind == "new" and r.state == "met":
            out["new_but_met"].append(p.id)
        elif p.kind == "stays" and r.state == "not_met":
            out["stays_but_red"].append(p.id)
        elif r.state == "not_checked":
            out["not_checked"].append(p.id)
        elif r.state == "person":
            out["person"].append(p.id)
    return out


def _report_no_lock(rt: Any, git: Any, umbrella: int, branch: str, worktree: Path) -> None:
    """The contract ticket is merged but there is no lock: when the file is missing or does not parse, that is not going to
    mend by itself, so say it once (log row and `blocked`, which the Inbox shows). A git error is a silent retry."""
    st = integration.state(rt.engine, umbrella)
    ticket = st.get("contract_ticket")
    if not isinstance(ticket, int) or not integration.merged_into_branch(rt.index, ticket, branch):
        return
    try:
        text = git.show_file(f"origin/{branch}", contract_path(umbrella), worktree)
    except Exception as exc:  # noqa: BLE001 - a git error is tried again at the next pass
        log.info("umbrella %s: could not read the contract: %s", umbrella, exc)
        return
    if text is None:
        errors = [f"the shared branch has no {contract_path(umbrella)}"]
    else:
        try:
            parse(text)
            return
        except Exception as exc:  # noqa: BLE001 - the parse errors are the reason
            errors = [f"the contract does not parse: {exc}"]
    from . import umbrella_tickets  # late: it imports this module

    umbrella_tickets._blocked(rt, umbrella, errors)  # noqa: SLF001


async def on_pass(rt: Any, umbrella: int, branch: str) -> None:
    """Called at every pass of the umbrella's flow: take the lock, write accepted changes, and once, compare."""
    from .. import autonomous  # late: it imports the runtime

    git = rt.ports.git
    worktree = rt.paths.worktree(str(umbrella))
    if git is None or not worktree.is_dir():
        return
    if not await asyncio.to_thread(ensure_lock, rt.engine, rt.index, git, umbrella, worktree):
        await asyncio.to_thread(_report_no_lock, rt, git, umbrella, branch, worktree)
        return
    await write_accepted(rt, umbrella, branch)
    from . import umbrella_tickets  # late: it imports this module

    try:
        await umbrella_tickets.open_missing(rt, umbrella)  # #1529: the tickets the contract says are missing
    except Exception:  # noqa: BLE001 - tried again at the next pass; the comparison below must not wait for it
        log.warning("umbrella %s: could not open the missing tickets", umbrella, exc_info=True)
    data = read(rt.engine, umbrella)
    if data.get("start"):
        return
    contract, commit = contract_of(data), data["lock"]["commit"]
    if contract is None:
        return
    await integration.refresh_worktree(rt, umbrella, branch)
    async with rt.git("preparing the contract checks"):
        await asyncio.to_thread(git.ensure_detached_worktree, rt.paths.root / "contract" / str(umbrella), commit)
    root = rt.paths.root / "contract" / str(umbrella)
    try:
        results = await run_contract(rt, umbrella, contract, root, commit)
    finally:
        try:
            async with rt.git("removing the contract worktree"):
                await asyncio.to_thread(git.remove_worktree, root)
        except Exception:  # noqa: BLE001
            log.warning("could not remove %s", root, exc_info=True)
    found = compare(contract, results)
    update(rt.engine, umbrella, lambda d: d.__setitem__("start", {"commit": commit, **found}))
    for pid in found["new_but_met"]:
        autonomous.log_event(rt, umbrella, "contract", f"{pid} is new but its check is already green at the start")
    for pid in found["stays_but_red"]:
        autonomous.log_event(rt, umbrella, "contract", f"{pid} should stay true but its check is red at the start")
    for pid in found["not_checked"]:
        autonomous.log_event(rt, umbrella, "contract", f"{pid} could not be checked: {results[pid].reason[:200]}")


# ------------------------------------------------------------------ a work ticket's tests step


def _contract_and_red(engine: Any, ticket: int, worktree: Path | None) -> tuple[UmbrellaContract | None, set[str]]:
    """The contract of the ticket's umbrella and the `stays` promises red at the start. The contract ticket itself has no lock
    yet: its contract is read from its worktree (when given)."""
    umbrella = umbrella_for(engine, ticket)
    if umbrella is None:
        return None, set()
    data = read(engine, umbrella)
    contract = contract_of(data)
    if contract is None and worktree is not None and integration.state(engine, umbrella).get("contract_ticket") == ticket:
        text = _disk(worktree, contract_path(umbrella))
        try:
            contract = parse(text) if text is not None else None
        except ContractError:
            contract = None
    return contract, set(data.get("start", {}).get("stays_but_red", []))


def split(engine: Any, ticket: int, merged: Callable[[int], bool], worktree: Path | None = None) -> tuple[list[Promise], list[Promise]] | None:
    """(the ticket's own promises, the promises left out of its tests) or None when no contract applies. Left out: the `new`
    promises of other tickets (red until those are done) and `stays` promises that were red at the start. In the contract
    ticket (no lock yet) every `new` promise is left out."""
    contract, red = _contract_and_red(engine, ticket, worktree)
    if contract is None:
        return None
    own = [p for p in contract.promises if ticket in p.tickets]
    left = [p for p in contract.promises if ticket not in p.tickets and (p.kind == "new" or p.id in red) and not p.check.startswith("person:")]
    return own, left


def left_out_of(engine: Any, ticket: int, worktree: Path | None = None) -> list[Promise]:
    """The promises left out of this ticket's tests (see `split`); [] without a contract or flag."""
    got = split(engine, ticket, lambda n: True, worktree)
    return got[1] if got is not None else []


def runner_flags(engine: Any, ticket: int, worktree: Path | None = None) -> tuple[list[str], list[str]]:
    """(`--ignore` paths, `--deselect` ids) for pytest. A file only left-out promises name is ignored, so it is never imported
    (a test of code that is not written yet fails at collection, and one error stops the whole run). A file that another
    promise (the ticket's own, or one that stays green) uses is only deselected."""
    contract, _ = _contract_and_red(engine, ticket, worktree)
    left = left_out_of(engine, ticket, worktree)
    if contract is None or not left:
        return [], []
    left_ids = {p.id for p in left}
    kept_files = {split_check(p.check)[0] for p in contract.promises if p.id not in left_ids and not p.check.startswith("person:")}
    ignore, deselect = set(), set()
    for c in left_out(left):
        f = split_check(c)[0]
        if f in kept_files:
            deselect.add(c)
        else:
            ignore.add(f)
    return sorted(ignore), sorted(deselect)


def skip_options(ignore: list[str], deselect: list[str]) -> str:
    """The pytest options that leave out `runner_flags`: each path also without its leading folders (pytest's rootdir may
    be inside the repo)."""
    def forms(path: str) -> list[str]:
        parts = path.split("/")
        return ["/".join(parts[i:]) for i in range(len(parts))]

    import shlex  # noqa: PLC0415

    return " ".join([f"--ignore {shlex.quote(v)}" for c in ignore for v in forms(c)]
                    + [f"--deselect {shlex.quote(v)}" for c in deselect for v in forms(c)])


def go_skip(engine: Any, ticket: int, worktree: Path | None = None) -> str:
    """The `-skip` pattern (for `GOFLAGS`) that leaves out the Go tests of the left-out promises ("" when none). A promise of a
    whole file gives the test names in that file, minus those a kept promise names; a file a kept promise runs whole is not
    left out at all. Go has no package filter, so the skip goes by name."""
    contract, _ = _contract_and_red(engine, ticket, worktree)
    left = left_out_of(engine, ticket, worktree)
    if contract is None or not left:
        return ""
    left_ids = {p.id for p in left}
    kept = [split_check(p.check) for p in contract.promises if p.id not in left_ids and not p.check.startswith("person:")]
    names: list[str] = []
    for c in left_out(left):
        f, n = split_check(c)
        if not f.endswith("_test.go") or any(kf == f and kn is None for kf, kn in kept):
            continue
        if n:
            found = [n]
        else:
            try:
                found = contract_runners.go_tests((worktree / f).read_text(encoding="utf-8", errors="replace")) if worktree is not None else []
            except OSError:
                found = []
        mine = {kn.split("/")[0] for kf, kn in kept if kf == f and kn}
        names += [x for x in found if "/" in x or x not in mine]
    return contract_runners.go_pattern(names) if names else ""


def left_out(left: list[Promise]) -> list[str]:
    """The checks (file or `file::name`) the tests of a work ticket leave out, for `--deselect`."""
    return sorted({p.check for p in left})


def _left_files(left: list[Promise]) -> list[tuple[str, str]]:
    """(file, test name or "") of every left-out check."""
    out = []
    for c in left_out(left):
        f, _, n = c.partition("::")
        out.append((f, n))
    return out


def _mangled(path: str) -> str:
    """How `junit.nodeid` writes the classname `src/a.test.ts` of a vitest report: `src/a/test/ts.py`."""
    return "/".join(path.split(".")) + ".py"


def _dotted(path: str) -> str:
    """How pytest names a file it could not collect in a JUnit report: `tests/test_x.py` -> `tests.test_x`."""
    return path.removesuffix(".py").replace("/", ".")


def _same_dotted(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def collection_error_of(failed_id: str, left: list[Promise]) -> bool:
    """The id is a file of a left-out promise that could not be collected (`tests.test_x`): pytest stops at the first
    collection error, so no other test ran in that report."""
    return "::" not in failed_id and " > " not in failed_id and any(_same_dotted(failed_id, _dotted(f)) for f, _ in _left_files(left))


def drop_left_out(failed: list[str], left: list[Promise]) -> list[str]:
    """The failed test ids without those of the left-out promises. A failed id is relative to the folder the runner started
    in, a promise's path to the repo: one is the end of the other. Also the forms a JUnit report gives: a vitest classname
    `src/a.test.ts` read as `src/a/test/ts.py::name`, and the dotted module of a collection error (`tests.test_x`)."""
    def same_file(a: str, b: str) -> bool:
        return a == b or a.endswith("/" + b) or b.endswith("/" + a)

    def is_left(f: str) -> bool:
        if "::" in f:
            ffile, _, fname = f.partition("::")
        elif " > " in f:
            ffile, _, fname = f.partition(" > ")
        else:
            return any(_same_dotted(f, _dotted(cfile)) for cfile, _ in _left_files(left))  # a collection error
        for cfile, cname in _left_files(left):
            if same_file(ffile, cfile) or same_file(ffile, _mangled(cfile)):
                if not cname or fname == cname or fname.startswith(cname + "[") \
                        or fname.endswith(("::" + cname, " > " + cname)):
                    return True
        return False

    return [f for f in failed if not is_left(f)]


def split_and(command: str) -> list[str] | None:
    """A test command cut at its top-level `&&` (outside quotes and brackets); None when it has a top-level `||`, `;` or a
    new line: then the segments are not all run in a row and nothing can be said about one of them."""
    segs, cur, depth, quote, i = [], [], 0, "", 0
    while i < len(command):
        ch = command[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(command):
                cur.append(command[i + 1])
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
            cur.append(ch)
        elif ch in "({":
            depth += 1
            cur.append(ch)
        elif ch in ")}":
            depth -= 1
            cur.append(ch)
        elif depth == 0 and command.startswith("&&", i):
            segs.append("".join(cur).strip())
            cur = []
            i += 1
        elif depth == 0 and (ch in ";\n" or command.startswith("||", i)):
            return None
        else:
            cur.append(ch)
        i += 1
    segs.append("".join(cur).strip())
    return [s for s in segs if s]


def _subshell_inner(seg: str) -> str | None:
    """The inside of a whole-segment subshell `( ... )`, else None (also for `((`, which is arithmetic)."""
    if not seg.startswith("(") or seg.startswith("(("):
        return None
    depth, quote = 0, ""
    for i, ch in enumerate(seg):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return seg[1:i].strip() if i == len(seg) - 1 else None
    return None


def _is_prefix(seg: str) -> bool:
    return seg.split(None, 1)[0] in ("cd", "export", "source", ".")


def _leaves(command: str, prefix: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], str]] | None:
    """The commands a test command runs in a row, each with the `cd` / `export` prefixes in force for it. A subshell is looked
    into, its prefixes scoped to it. None when the top level cannot be read (`||`, `;`, a new line)."""
    segs = split_and(command)
    if segs is None:
        return None
    out: list[tuple[tuple[str, ...], str]] = []
    for seg in segs:
        inner = _subshell_inner(seg)
        if inner is not None:
            sub = _leaves(inner, prefix)
            if sub is None:  # `;` or `||` inside: it runs as one unit, as before
                out.append((prefix, seg))
            else:
                out += sub
        elif _is_prefix(seg):
            prefix = (*prefix, seg)
        else:
            out.append((prefix, seg))
    return out


def chained(command: str) -> bool:
    """The test command runs more than one command in a row (`a && b`), or can't be read as such (`||`, `;`): when the first
    fails the rest never ran, so a failure of the first is never turned into a pass. A lone subshell `(cd x && a)` is one
    command; `(cd x && a && b)` is two."""
    segs = split_and(command)
    if segs is None:
        return True
    if len(segs) == 1 and _subshell_inner(segs[0]) is not None:
        leaves = _leaves(command)
        return leaves is None or len(leaves) > 1
    return len(segs) > 1


async def kept_failures(failed: list[str], output: str, chain: str | None, left: list[Promise], cwd: Path,
                        env: dict[str, str], timeout_s: int) -> tuple[list[str], bool]:
    """The one rule for a red test command in a ticket whose Run tests leaves out other tickets' contract tests, shared by the
    executor's tests step and the merge stage: (the failed ids that are not left out, the failure can't be read). Red only on
    left-out tests (nothing kept, not broken) is no failure of this ticket. A chained command (`chain`) runs its segments
    one by one, because a red first one hides the rest; an unreadable segment is broken."""
    kept = drop_left_out(failed, left)
    broken = "error during collection" in output or "Interrupted" in output
    if not kept and not broken and chain is not None:
        ok, ids = await run_segments(chain, cwd, env, timeout_s)
        if ok:
            kept = drop_left_out(ids, left)
        else:
            broken = True
    return kept, broken


async def run_segments(command: str, cwd: Path, env: dict[str, str], timeout_s: int) -> tuple[bool, list[str]]:
    """Run each top-level `&&` segment of a test command on its own, so a red first segment does not hide the rest.
    (True, the failing test ids of every red segment), or (False, []) when one cannot be read: no test named in its output,
    a timeout, a collection error. Then the failure is the ticket's."""
    from . import junit  # late: not needed by the reader

    leaves = _leaves(command)  # `cd web`, `export X=1` prefix each later command, scoped to their subshell
    if not leaves:
        return False, []
    ids: list[str] = []
    for prefix, seg in leaves:
        res = await run_shell(" && ".join([*prefix, seg]), cwd=cwd, env=env, timeout_s=timeout_s)
        if res.exit_code == 0:
            continue
        found = junit.parse_log(res.output)
        if res.timed_out or res.error or not found or "error during collection" in res.output or "Interrupted" in res.output:
            return False, []
        ids += found
    return True, ids
