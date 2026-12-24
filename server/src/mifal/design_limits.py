"""The limits a type declares, as one line for the designer's "Fake data" block (design_schemas.py, #1414).

    Limits: tickets 10 to 60; budget_usd above 0, at most 100; mode one of trial, explore

Python is read with `ast` (the whole class, not the 40 lines the prompt shows): `Field(ge/gt/le/lt/multiple_of/min_length/
max_length)`, the same inside `Annotated[...]`, `Literal[...]`, and an `Enum` class, a `Literal` or an `Annotated` alias or a
number constant of the same file. TypeScript: a union of string literals, or an alias of the same file. SQL `CHECK` and
Prisma stay source text. A file that does not parse gives no limits."""

from __future__ import annotations

import ast
import re

MAX_FIELDS = 12
MAX_VALUES = 12
MAX_LINE = 600
_BOUNDS = ("ge", "gt", "le", "lt", "multiple_of", "min_length", "max_length")
_DEPTH = 3


def _num(node: ast.AST | None, consts: dict[str, float]) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _num(node.operand, consts)
        return -inner if inner is not None else None
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return None


def _show(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else str(n)


def _bounds_text(b: dict[str, float]) -> str:
    parts: list[str] = []
    low = ("ge", b["ge"]) if "ge" in b else ("gt", b["gt"]) if "gt" in b else None
    high = ("le", b["le"]) if "le" in b else ("lt", b["lt"]) if "lt" in b else None
    if low and high and low[0] == "ge" and high[0] == "le":
        parts.append(f"{_show(low[1])} to {_show(high[1])}")
    else:
        if low:
            parts.append(f"{'at least' if low[0] == 'ge' else 'above'} {_show(low[1])}")
        if high:
            parts.append(f"{'at most' if high[0] == 'le' else 'below'} {_show(high[1])}")
    if "multiple_of" in b:
        parts.append(f"multiple of {_show(b['multiple_of'])}")
    lengths = [k for k in ("min_length", "max_length") if k in b]
    if lengths == ["min_length", "max_length"]:
        parts.append(f"length {_show(b['min_length'])} to {_show(b['max_length'])}")
    elif lengths == ["min_length"]:
        parts.append(f"length at least {_show(b['min_length'])}")
    elif lengths == ["max_length"]:
        parts.append(f"length at most {_show(b['max_length'])}")
    return ", ".join(parts)


class _Module:
    """What the module-level names of a Python file stand for."""

    def __init__(self, tree: ast.Module) -> None:
        self.consts: dict[str, float] = {}
        self.aliases: dict[str, ast.expr] = {}
        self.enums: dict[str, list[str]] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                name, value = node.targets[0].id, node.value
                n = _num(value, self.consts)
                if n is not None:
                    self.consts[name] = n
                else:
                    self.aliases[name] = value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                n = _num(node.value, self.consts)
                if n is not None:
                    self.consts[node.target.id] = n
            elif isinstance(node, ast.ClassDef) and any(_base_name(b) in ("Enum", "StrEnum", "IntEnum") for b in node.bases):
                values = [
                    repr_value(s.value.value) for s in node.body
                    if isinstance(s, ast.Assign) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, (str, int))
                ]
                if values:
                    self.enums[node.name] = values

    def collect(self, node: ast.AST | None, bounds: dict[str, float], values: list[str], depth: int = 0) -> None:
        """Bounds and allowed values found in an annotation or a default (`Field(...)`)."""
        if node is None or depth > _DEPTH:
            return
        if isinstance(node, ast.Call) and _base_name(node.func) == "Field":
            for kw in node.keywords:
                if kw.arg in _BOUNDS:
                    n = _num(kw.value, self.consts)
                    if n is not None:
                        bounds.setdefault(kw.arg, n)
            return
        if isinstance(node, ast.Subscript):
            head = _base_name(node.value)
            inner = node.slice
            items = list(inner.elts) if isinstance(inner, ast.Tuple) else [inner]
            if head == "Literal":
                values += [repr_value(i.value) for i in items if isinstance(i, ast.Constant)]
            elif head == "Annotated":
                for i in items:
                    self.collect(i, bounds, values, depth + 1)
            else:  # Optional[X], list[X], …
                for i in items:
                    self.collect(i, bounds, values, depth + 1)
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):  # X | None
            self.collect(node.left, bounds, values, depth + 1)
            self.collect(node.right, bounds, values, depth + 1)
            return
        if isinstance(node, ast.Name):
            if node.id in self.enums:
                values += self.enums[node.id]
            elif node.id in self.aliases:
                self.collect(self.aliases[node.id], bounds, values, depth + 1)


def _base_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def repr_value(v: object) -> str:
    return str(v)


def _field_line(name: str, bounds: dict[str, float], values: list[str]) -> str:
    parts: list[str] = []
    text = _bounds_text(bounds)
    if text:
        parts.append(text)
    uniq = list(dict.fromkeys(values))
    if uniq:
        shown = ", ".join(uniq[:MAX_VALUES]) + (", …" if len(uniq) > MAX_VALUES else "")
        parts.append(f"one of {shown}")
    return f"{name} {', '.join(parts)}" if parts else ""


def join(lines: list[str]) -> str:
    """`Limits: a; b`, or "" when there is none."""
    kept = [ln for ln in lines if ln][:MAX_FIELDS]
    return ("Limits: " + "; ".join(kept))[:MAX_LINE] if kept else ""


def py_limits(text: str) -> dict[str, str]:
    """Class name → its limits line, for the classes of a Python file."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    mod = _Module(tree)
    out: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        lines: list[str] = []
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                bounds: dict[str, float] = {}
                values: list[str] = []
                mod.collect(stmt.annotation, bounds, values)
                mod.collect(stmt.value, bounds, values)
                lines.append(_field_line(stmt.target.id, bounds, values))
        line = join(lines)
        if line:
            out[node.name] = line
    return out


_TS_UNION = re.compile(r"^(?:'[^']*'|\"[^\"]*\")(?:\s*\|\s*(?:'[^']*'|\"[^\"]*\"))*$")
_TS_ALIAS = re.compile(r"^(?:export\s+)?type\s+(\w+)\s*=\s*((?:'[^']*'|\"[^\"]*\")(?:\s*\|\s*(?:'[^']*'|\"[^\"]*\"))*)\s*;?\s*$", re.M)
_TS_FIELD = re.compile(r"^\s*(?:readonly\s+)?(\w+)\??\s*:\s*([^;,{]+?)\s*[;,]?\s*$")


def _ts_values(expr: str) -> list[str]:
    return [m.group(1) or m.group(2) for m in re.finditer(r"'([^']*)'|\"([^\"]*)\"", expr)]


def ts_limits(text: str, block: list[str]) -> str:
    """The limits line of a TypeScript definition: string-literal unions, written in place or as an alias of the file."""
    aliases = {m.group(1): _ts_values(m.group(2)) for m in _TS_ALIAS.finditer(text)}
    lines: list[str] = []
    for ln in block[1:]:
        m = _TS_FIELD.match(ln)
        if m is None:
            continue
        name, expr = m.group(1), m.group(2).strip()
        expr = re.sub(r"\s*\|\s*(?:null|undefined)\b", "", expr)
        values = _ts_values(expr) if _TS_UNION.match(expr) else aliases.get(expr, [])
        if values:
            lines.append(_field_line(name, {}, values))
    return join(lines)
