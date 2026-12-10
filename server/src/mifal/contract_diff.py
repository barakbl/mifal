"""Breaking changes of a contract fragment against the repo's current API (issue #624).

A fragment is breaking when it removes or changes something that exists in the inventory (`api_inventory`): a route it
removes (`x-mifal-removes`), a field of a known request or response model it leaves out, a new required request field, or
a message it removes. Each one lists the callers found in the repo, so the Planner's `high` risk decision names who is hit."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .schemas import ApiInventory, ApiModel, ContractFragment

CALLER_DIRS = ("web/src", "server/src", "scripts", "plugins")
_SKIP_PARTS = {"node_modules", "__pycache__", "dist", ".venv", "tests", "test", "e2e", "__tests__"}
_TEXT_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".sh", ".md", ".yaml", ".yml", ".json"}
MAX_CALLERS = 15
_BRACES = re.compile(r"\{[^}]*\}")


@dataclass
class Breaking:
    what: str  # one line, `DELETE /api/x is removed`
    target: str  # the route path or message name
    callers: list[str] = field(default_factory=list)


def _norm(path: str) -> str:
    return _BRACES.sub("{}", path)


def _load(fragment: ContractFragment) -> dict[str, Any]:
    try:
        doc = yaml.safe_load(fragment.content)
    except yaml.YAMLError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _resolve(doc: dict[str, Any], node: Any, depth: int = 0) -> Any:
    """`$ref: '#/a/b'` followed inside `doc`; anything else as it is."""
    while isinstance(node, dict) and "$ref" in node and depth < 8:
        ref = node["$ref"]
        if not (isinstance(ref, str) and ref.startswith("#/")):
            return {}
        cur: Any = doc
        for part in ref[2:].split("/"):
            cur = cur.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(cur, dict) else None
        node, depth = cur, depth + 1
    return node


def _props(doc: dict[str, Any], schema: Any) -> tuple[set[str], set[str]] | None:
    """(property names, required names) of an object schema; None when the schema does not list properties."""
    schema = _resolve(doc, schema)
    if not isinstance(schema, dict) or not isinstance(schema.get("properties"), dict):
        return None
    required = schema.get("required")
    return set(schema["properties"]), {r for r in required if isinstance(r, str)} if isinstance(required, list) else set()


def _json_schema(doc: dict[str, Any], holder: Any) -> Any:
    holder = _resolve(doc, holder)
    content = holder.get("content") if isinstance(holder, dict) else None
    if not isinstance(content, dict):
        return None
    media = content.get("application/json") or next(iter(content.values()), None)
    return media.get("schema") if isinstance(media, dict) else None


def _model(inv: ApiInventory, name: str) -> ApiModel | None:
    return next((m for m in inv.models if m.name == name), None)


def _compare(doc: dict[str, Any], inv: ApiInventory, route: Any, op: dict[str, Any], label: str, out: list[Breaking]) -> None:
    resp_model = _model(inv, route.response) if route.response else None
    if resp_model is not None and resp_model.fields:
        for code, resp in (op.get("responses") or {}).items():
            if not str(code).startswith("2"):
                continue
            props = _props(doc, _json_schema(doc, resp))
            if props is None:
                continue
            for f in resp_model.fields:
                if f.name not in props[0]:
                    out.append(Breaking(f"{label}: the response field `{f.name}` is removed", route.path))
    req_model = _model(inv, route.request) if route.request else None
    if req_model is not None:
        props = _props(doc, _json_schema(doc, op.get("requestBody")))
        if props is not None:
            known = {f.name: f for f in req_model.fields}
            for n in sorted(props[1]):
                if n not in known or not known[n].required:
                    out.append(Breaking(f"{label}: the request field `{n}` is new and required", route.path))
            for f in req_model.fields:
                if f.name not in props[0]:
                    out.append(Breaking(f"{label}: the request field `{f.name}` is removed", route.path))


def _removals(doc: dict[str, Any], inv: ApiInventory, out: list[Breaking]) -> None:
    raw = doc.get("x-mifal-removes")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, str):
            continue
        parts = item.split(None, 1)
        if len(parts) == 2 and parts[0].upper() in {"GET", "POST", "PUT", "PATCH", "DELETE", "WEBSOCKET"}:
            method, path = parts[0].upper(), _norm(parts[1])
            hit = next((r for r in inv.routes if r.method == method and _norm(r.path) == path), None)
            if hit is not None:
                out.append(Breaking(f"{method} {hit.path} is removed", hit.path))
        elif item in inv.messages:
            out.append(Breaking(f"the message `{item}` is removed", item))
        elif any(s.path == item for s in inv.streams):
            out.append(Breaking(f"the stream {item} is removed", item))


def breaking_changes(inv: ApiInventory, fragments: list[ContractFragment]) -> list[Breaking]:
    """What the fragments remove or change in the inventory's API (no callers yet)."""
    out: list[Breaking] = []
    for frag in fragments:
        doc = _load(frag)
        _removals(doc, inv, out)
        paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
        for path, ops in paths.items():
            if not isinstance(ops, dict):
                continue
            for method, op in ops.items():
                route = next((r for r in inv.routes if r.method == str(method).upper() and _norm(r.path) == _norm(str(path))), None)
                if route is not None and isinstance(op, dict):
                    _compare(doc, inv, route, op, f"{route.method} {route.path}", out)
        messages = (doc.get("components") or {}).get("messages") if isinstance(doc.get("components"), dict) else None
        for name, msg in (messages or {}).items() if isinstance(messages, dict) else []:
            model = _model(inv, str(name)) or _model(inv, str(name)[:1].upper() + str(name)[1:])
            props = _props(doc, msg.get("payload") if isinstance(msg, dict) else None)
            if model is not None and props is not None:
                out += [Breaking(f"the message `{name}`: the payload property `{f.name}` is removed", str(name))
                        for f in model.fields if f.name not in props[0]]
    seen: set[str] = set()
    return [b for b in out if not (b.what in seen or seen.add(b.what))]


def find_callers(root: Path, target: str, skip: set[str] | None = None) -> list[str]:
    """Repo-relative files (not tests) that mention `target`: a route path (its `{param}` parts are wildcards) or a name."""
    parts = [p for p in _BRACES.split(target) if p]
    if not parts or all(len(p) < 3 for p in parts):
        return []
    rx = re.compile(".*".join(re.escape(p) for p in parts))
    found: list[str] = []
    for d in CALLER_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            rel = f.relative_to(root).as_posix()
            if (
                not f.is_file() or f.suffix not in _TEXT_SUFFIXES or (skip and rel in skip)
                or any(p in _SKIP_PARTS for p in f.relative_to(root).parts[:-1])
                or ".test." in f.name or f.name.startswith("test_")
            ):
                continue
            try:
                if any(rx.search(line) for line in f.read_text(encoding="utf-8").splitlines()):
                    found.append(rel)
            except (OSError, UnicodeDecodeError):
                continue
            if len(found) >= MAX_CALLERS:
                return sorted(found)
    return sorted(found)


def analyse(root: Path, inv: ApiInventory, fragments: list[ContractFragment]) -> list[Breaking]:
    """`breaking_changes` with each one's callers in the repo. The route's own file is not a caller."""
    out = breaking_changes(inv, fragments)
    own = {r.file for r in inv.routes if r.file}
    for b in out:
        b.callers = find_callers(root, b.target, own)
    return out


def decision_for(items: list[Breaking]) -> tuple[str, str, str]:
    """(title, choice, reason) of the `high` risk decision for the breaking changes `items`."""
    title = "Breaking API change: " + "; ".join(sorted({b.target for b in items}))[:120]
    choice = "; ".join(b.what for b in items)
    callers = sorted({c for b in items for c in b.callers})
    reason = ("Callers in the repo: " + ", ".join(callers)) if callers else "No callers found in the repo (check outside clients)"
    return title, choice, reason
