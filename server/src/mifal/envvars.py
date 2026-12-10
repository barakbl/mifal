"""Per-repo env allow-list: names from the main checkout's .env passed to agents and checks (docs/repo-knowledge.md §8)."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable

from .config import Project
from .schemas import ENV_NAME_PATTERN, EnvCandidate, EnvVarNote
from .settings import load_repo_settings

log = logging.getLogger("mifal.env")

_NAME_RE = re.compile(ENV_NAME_PATTERN)
_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\", "$": "$"}


def _unescape(raw: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw) and raw[i + 1] in _ESCAPES:
            out.append(_ESCAPES[raw[i + 1]])
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _parse_value(rest: str) -> str | None:
    rest = rest.strip()
    if not rest:
        return ""
    quote = rest[0]
    if quote in ("'", '"'):
        i = 1
        while i < len(rest):
            if rest[i] == "\\" and quote == '"':
                i += 2
                continue
            if rest[i] == quote:
                body = rest[1:i]
                return _unescape(body) if quote == '"' else body
            i += 1
        return None  # unterminated quote: malformed
    m = re.search(r"\s#", rest)  # a `#` counts as a comment only after whitespace
    return (rest[: m.start()] if m else rest).strip()


def parse_dotenv(text: str) -> dict[str, str]:
    """KEY=VALUE lines; `export KEY=…`; single/double quotes stripped (double: \\n \\" escapes); `#` comments (a `#`
    inside quotes or not preceded by whitespace stays); blank and malformed lines skipped. Last one wins."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = _LINE_RE.match(line)
        if m is None:
            continue
        value = _parse_value(m.group(2))
        if value is not None:
            out[m.group(1)] = value
    return out


def _read_dotenv(project: Project) -> dict[str, str]:
    try:
        return parse_dotenv((project.root / ".env").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def resolve_value(project: Project, name: str) -> str | None:
    """The value of env var `name`: the repo's `.env` first, then os.environ. Not limited to `env_allow` (for mifal's
    own use, e.g. a service token); callers must never return it to a client."""
    if not _NAME_RE.match(name):
        return None
    value = _read_dotenv(project).get(name)
    return value if value is not None else os.environ.get(name)


def allowed_names(project: Project) -> list[str]:
    return [n for n in load_repo_settings(project).env_allow if _NAME_RE.match(n)]


def allowed_env(project: Project, extra_names: Iterable[str] = ()) -> dict[str, str]:
    """{name: value} for the repo's `env_allow` names (plus `extra_names`, e.g. a sandbox's own): the main checkout's
    `.env` first, then os.environ."""
    names = list(dict.fromkeys([*allowed_names(project), *(n for n in extra_names if _NAME_RE.match(n))]))
    if not names:
        return {}
    dotenv = _read_dotenv(project)
    out: dict[str, str] = {}
    for name in names:
        if name in dotenv:
            out[name] = dotenv[name]
        elif name in os.environ:
            out[name] = os.environ[name]
    return out


def _profile_notes(project: Project) -> list[EnvVarNote]:
    from . import profile as profile_mod

    try:
        p = profile_mod.load_profile(project)
    except Exception:  # noqa: BLE001 - a broken profile must not break the settings page
        log.exception("could not read the repo profile")
        return []
    return list(p.env) if p is not None else []


def env_candidates(project: Project) -> list[EnvCandidate]:
    """Names from .env ∪ profile env notes ∪ allowed names (sorted; values never included)."""
    dotenv = _read_dotenv(project)
    notes = {n.name: n for n in _profile_notes(project)}
    allowed = set(allowed_names(project))
    names = sorted(set(dotenv) | set(notes) | allowed)
    out: list[EnvCandidate] = []
    for name in names:
        if not _NAME_RE.match(name):
            continue
        note = notes.get(name)
        out.append(EnvCandidate(
            name=name, in_dotenv=name in dotenv, in_environ=name in os.environ, allowed=name in allowed,
            suggested=note is not None, purpose=note.purpose if note else "", secret=note.secret if note else False,
        ))
    return out


def set_missing(project: Project, values: dict[str, str]) -> list[str]:
    """Append `NAME=value` lines to the repo's `.env` for the names it does not set yet (an existing value is never
    changed). Written atomically, mode 600. Returns the names that were added."""
    from .util import atomic_write

    path = project.root / ".env"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    have = parse_dotenv(text)
    added = [n for n in values if n not in have and _NAME_RE.match(n)]
    if not added:
        return []
    if text and not text.endswith("\n"):
        text += "\n"
    text += "".join(f"{n}={values[n]}\n" for n in added)
    atomic_write(path, text)
    path.chmod(0o600)
    return added
