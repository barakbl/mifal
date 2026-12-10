"""The repo's current API, read statically (issue #624): routes, streams, message types and conventions.

The Planner reads it before it writes a contract fragment, and `contract_diff` compares a fragment against it. It is a
cheap scan, not an agent run: Python files are parsed with `ast` (FastAPI routers, `StreamingResponse` streams, pydantic
models); when the repo ships a generated OpenAPI (`docs/api/openapi.json` or `openapi.json`) its routes win. The app is
never imported. The result is cached per base commit in `<repo>/.mifal/runtime/api-inventory/<sha>.json`."""

from __future__ import annotations

import ast
import json
import logging
import re
from pathlib import Path

from .schemas import ApiConventions, ApiField, ApiInventory, ApiModel, ApiRoute, ApiStream

log = logging.getLogger("mifal.api_inventory")

CACHE_DIR = ("runtime", "api-inventory")
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", ".mifal", "dist", "build", "__pycache__", "tests", "test", "e2e", "site-packages"}
_MAX_FILES = 2000
_MAX_BYTES = 400_000
_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
_STREAM_CALLS = {"StreamingResponse", "EventSourceResponse"}
_SHIPPED_OPENAPI = ("docs/api/openapi.json", "openapi.json")
_PARAM_RE = re.compile(r"\{([^}:]+)(?::[^}]*)?\}")
_PAGINATION = ("limit", "offset", "cursor", "page", "page_size", "per_page")
_NOT_BODIES = {"Request", "Response", "Session", "Depends", "WebSocket", "StreamingResponse"}


def _py_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).parts
        if any(part in _SKIP_DIRS or part.startswith(".sandbox") for part in rel[:-1]) or rel[-1].startswith("test_"):
            continue
        out.append(p)
        if len(out) >= _MAX_FILES:
            break
    return out


def _const(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _name(node: ast.AST | None) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript):  # list[Model] -> Model
        return _name(node.slice)
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _kw(call: ast.Call, key: str) -> ast.AST | None:
    return next((k.value for k in call.keywords if k.arg == key), None)


class _Scan:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.routes: list[ApiRoute] = []
        self.streams: list[ApiStream] = []
        self.models: dict[str, ApiModel] = {}
        self.messages: list[str] = []
        self.arg_names: set[str] = set()
        self.http_exceptions = 0
        self.depends = 0
        self.auth_hits: set[str] = set()
        self.field_names: list[str] = []

    def file(self, path: Path) -> None:
        try:
            if path.stat().st_size > _MAX_BYTES:
                return
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
        except (OSError, SyntaxError, ValueError, UnicodeDecodeError):
            return
        rel = path.relative_to(self.root).as_posix()
        for token, label in (("HTTPBearer(", "bearer token"), ("OAuth2PasswordBearer(", "OAuth2"), ("APIKeyHeader(", "API key")):
            if token in text:
                self.auth_hits.add(label)
        if re.search(r"middleware\([^)]*\)[\s\S]{0,400}?(?:Host|Origin)", text):
            self.auth_hits.add("Host and Origin checks in middleware")
        self.http_exceptions += text.count("HTTPException(")
        self.depends += text.count("Depends(")
        routers: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and _name(node.value.func) in ("APIRouter", "FastAPI"):
                prefix = _const(_kw(node.value, "prefix")) or ""
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        routers[t.id] = prefix
            elif isinstance(node, ast.ClassDef):
                self._model(node)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._function(node, routers, rel)

    def _model(self, node: ast.ClassDef) -> None:
        bases = {_name(b) for b in node.bases}
        fields: list[ApiField] = []
        for st in node.body:
            if not (isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name)):
                continue
            required = st.value is None
            if isinstance(st.value, ast.Call) and _name(st.value.func) == "Field":
                required = not st.value.args and _kw(st.value, "default") is None and _kw(st.value, "default_factory") is None
            fields.append(ApiField(name=st.target.id, type=ast.unparse(st.annotation), required=required))
            if st.target.id == "type" and node.name.endswith("Event") and "Literal[" in ast.unparse(st.annotation):
                self.messages += [c.value for c in ast.walk(st.annotation) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
        if "BaseModel" in bases or bases & set(self.models):
            self.models[node.name] = ApiModel(name=node.name, fields=fields)
            self.field_names += [f.name for f in fields]

    def _function(self, fn: ast.FunctionDef | ast.AsyncFunctionDef, routers: dict[str, str], rel: str) -> None:
        for deco in fn.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)):
                continue
            attr = deco.func.attr
            if attr not in _METHODS | {"websocket", "api_route"}:
                continue
            sub = _const(deco.args[0]) if deco.args else _const(_kw(deco, "path"))
            owner = deco.func.value.id if isinstance(deco.func.value, ast.Name) else ""
            if sub is None or (owner not in routers and not sub.startswith("/")):
                continue
            full = (routers.get(owner, "") + sub) or "/"
            methods = [attr.upper()]
            if attr == "api_route":
                kw = _kw(deco, "methods")
                methods = [c.value.upper() for c in ast.walk(kw) if isinstance(c, ast.Constant)] if kw is not None else ["GET"]
            params = list(_PARAM_RE.findall(full))
            args = [*fn.args.args, *fn.args.kwonlyargs]
            request = next((n for n in (_name(a.annotation) for a in args) if n and n not in _NOT_BODIES and n[:1].isupper()), "")
            for a in args:
                if a.arg not in params and a.arg not in ("self", "request", "ctx", "session", "response"):
                    self.arg_names.add(a.arg)
            queries = [d for d in [*fn.args.defaults, *fn.args.kw_defaults] if isinstance(d, ast.Call) and _name(d.func) == "Query"]
            if queries:
                params += [a.arg for a in args if a.arg in _PAGINATION]
            response = _name(_kw(deco, "response_model")) or _name(fn.returns)
            response = "" if response in _NOT_BODIES else response
            if attr == "websocket":
                self.streams.append(ApiStream(kind="websocket", path=full, file=rel))
                methods = ["WEBSOCKET"]
            elif any(isinstance(c, ast.Call) and _name(c.func) in _STREAM_CALLS for c in ast.walk(fn)):
                self.streams.append(ApiStream(kind="sse", path=full, file=rel))
            for m in methods:
                self.routes.append(ApiRoute(method=m, path=full, params=params, request=request, response=response, file=rel))


def _naming(paths: list[str], fields: list[str]) -> str:
    segs = [s for p in paths for s in p.split("/") if s and not s.startswith("{")]
    kebab, snake = sum("-" in s for s in segs), sum("_" in s for s in segs)
    path_style = "kebab-case paths" if kebab >= snake and kebab else "snake_case paths" if snake else "single-word paths"
    snake_f, camel_f = sum("_" in f for f in fields), sum(bool(re.search(r"[a-z][A-Z]", f)) for f in fields)
    return f"{path_style}, {'camelCase' if camel_f > snake_f else 'snake_case'} fields"


def _from_openapi(root: Path) -> list[ApiRoute] | None:
    for rel in _SHIPPED_OPENAPI:
        f = root / rel
        if not f.is_file():
            continue
        try:
            paths = json.loads(f.read_text(encoding="utf-8"))["paths"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if isinstance(paths, dict):
            return [
                ApiRoute(method=m.upper(), path=p, params=_PARAM_RE.findall(p), file=rel)
                for p, ops in paths.items() if isinstance(ops, dict) for m in ops if m in _METHODS
            ]
    return None


def scan(root: Path, base_sha: str = "") -> ApiInventory:
    """The inventory of the Python code under `root` (and the repo's shipped OpenAPI, when it has one)."""
    s = _Scan(root)
    for f in _py_files(root):
        s.file(f)
    shipped = _from_openapi(root)
    routes = shipped if shipped else s.routes
    pag = sorted(a for a in s.arg_names if a in _PAGINATION)
    auth = sorted(s.auth_hits) + (["FastAPI dependencies"] if s.depends else [])
    conv = ApiConventions(
        error_format='JSON `{"detail": <message>}` from HTTPException' if s.http_exceptions else "",
        naming=_naming([r.path for r in routes], s.field_names) if routes else "",
        pagination=("query params " + ", ".join(f"`{p}`" for p in pag)) if pag else ("none found" if routes else ""),
        authentication=", ".join(auth) if auth else ("none found" if routes else ""),
    )
    return ApiInventory(
        base_sha=base_sha, source="openapi" if shipped else "code", routes=sorted(routes, key=lambda r: (r.path, r.method)),
        streams=s.streams, messages=sorted(set(s.messages)), models=list(s.models.values()), conventions=conv,
    )


def cache_path(root: Path, base_sha: str) -> Path:
    return root.joinpath(".mifal", *CACHE_DIR, f"{base_sha}.json")


def build_inventory(root: Path, base_sha: str = "", cache_root: Path | None = None) -> ApiInventory:
    """The inventory at `base_sha`, read from the cache (under `cache_root`, default `root`) when it was built before."""
    cache = cache_path(cache_root or root, base_sha) if re.fullmatch(r"[0-9a-f]{7,64}", base_sha or "") else None
    if cache is not None and cache.is_file():
        try:
            return ApiInventory.model_validate_json(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("api inventory cache %s is unreadable; rebuilding", cache)
    inv = scan(root, base_sha)
    if cache is not None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(inv.model_dump_json(indent=1), encoding="utf-8")
        except OSError as exc:
            log.warning("api inventory cache %s not written: %s", cache, exc)
    return inv


def render(inv: ApiInventory, cap: int = 6000) -> str:
    """The inventory as Markdown for the Planner's brief, cut to about `cap` characters. "" when the repo has no API."""
    if not inv.routes and not inv.streams and not inv.messages:
        return ""
    c = inv.conventions
    lines = [
        "Conventions:",
        f"- Errors: {c.error_format or 'not found'}",
        f"- Naming: {c.naming or 'not found'}",
        f"- Pagination: {c.pagination or 'not found'}",
        f"- Authentication: {c.authentication or 'not found'}",
        "", f"Routes ({len(inv.routes)}):",
    ]
    lines += [
        f"- `{r.method} {r.path}`" + (f" (request {r.request})" if r.request else "") + (f" -> {r.response}" if r.response else "")
        for r in inv.routes
    ]
    if inv.streams:
        lines += ["", "Streams:", *[f"- `{s.kind}` `{s.path}`" for s in inv.streams]]
    if inv.messages:
        lines += ["", "Message types: " + ", ".join(f"`{m}`" for m in inv.messages)]
    out = "\n".join(lines)
    return out if len(out) <= cap else out[: cap - 20].rsplit("\n", 1)[0] + "\n- ... (cut)"
