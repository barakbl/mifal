"""Secret redaction for everything written under `.mifal/runtime/` (docs/phase2.md §3)."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..util import atomic_write

REDACTED = "«redacted»"

_PATTERNS = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bsk-ant-[A-Za-z0-9_-]{10,}",
    r"\bsk-[A-Za-z0-9_-]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}",
    r"\bAIza[0-9A-Za-z_-]{35}",  # Google API keys
    r"\bnpm_[A-Za-z0-9]{36}",  # npm tokens
    r"\bglpat-[A-Za-z0-9_-]{20,}",  # GitLab personal access tokens
)
_STATIC_RE = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.DOTALL)
_SECRET_NAME_RE = re.compile(r"TOKEN|SECRET|KEY|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.IGNORECASE)
_MIN_ENV_VALUE_LEN = 8


#: an allow-listed env value with a secret-looking name is hidden from this length on; any other allowed value from
#: _MIN_ENV_VALUE_LEN (short non-secret values such as `NODE_ENV=test` would otherwise mangle every log line)
_MIN_SECRET_VALUE_LEN = 4


def allowed_values(allowed: Mapping[str, str]) -> list[str]:
    """The values of a repo's allow-listed env vars that redaction hides (docs/repo-knowledge.md §8), longest first."""
    out = {
        v for k, v in allowed.items()
        if len(v) >= _MIN_ENV_VALUE_LEN or (len(v) >= _MIN_SECRET_VALUE_LEN and _SECRET_NAME_RE.search(k))
    }
    return sorted(out, key=len, reverse=True)


_secrets: set[str] = set()
_secrets_re: re.Pattern[str] | None = None


def register_secret(value: str) -> None:
    """Hide `value` (a token read at run time, for example the GitHub token) in every Redactor from now on."""
    global _secrets_re
    if len(value) < _MIN_ENV_VALUE_LEN or value in _secrets:
        return
    _secrets.add(value)
    _secrets_re = re.compile("|".join(re.escape(v) for v in sorted(_secrets, key=len, reverse=True)))


class Redactor:
    """Replaces known secret shapes, the values of secret-looking env vars and `extra_values` with `«redacted»`."""

    def __init__(self, env: Mapping[str, str] | None = None, extra_values: Iterable[str] = ()) -> None:
        source = os.environ if env is None else env
        values = {
            v for k, v in source.items()
            if len(v) >= _MIN_ENV_VALUE_LEN and _SECRET_NAME_RE.search(k)
        }
        values |= {v for v in extra_values if v}
        ordered = sorted(values, key=len, reverse=True)
        self._env_re = re.compile("|".join(re.escape(v) for v in ordered)) if ordered else None

    def text(self, s: str) -> str:
        if not s:
            return s
        if self._env_re is not None:
            s = self._env_re.sub(REDACTED, s)
        if _secrets_re is not None:
            s = _secrets_re.sub(REDACTED, s)
        return _STATIC_RE.sub(REDACTED, s)

    def obj(self, o: Any) -> Any:
        """Deep-redact the string values of dicts and lists (keys are left alone)."""
        if isinstance(o, str):
            return self.text(o)
        if isinstance(o, dict):
            return {k: self.obj(v) for k, v in o.items()}
        if isinstance(o, list):
            return [self.obj(v) for v in o]
        if isinstance(o, tuple):
            return [self.obj(v) for v in o]
        return o

    def write_text(self, path: Path, s: str) -> None:
        atomic_write(path, self.text(s))


@lru_cache(maxsize=1)
def default_redactor() -> Redactor:
    """Process-wide redactor (secret env values captured on first use) for run/step/event files."""
    return Redactor()


_project_cache: dict[str, tuple[tuple[object, ...], Redactor]] = {}


def _stat_key(*paths: Path) -> tuple[object, ...]:
    out: list[object] = []
    for p in paths:
        try:
            st = p.stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def project_redactor(project: Any) -> Redactor:
    """`default_redactor` plus the values of the repo's allow-listed env vars (docs/repo-knowledge.md §8), for every
    file the runtime writes (run.json, step.json, events.jsonl, issue files). Rebuilt when the repo's `.env` or
    config.yaml changes; a broken `.env` or config falls back to the process-wide redactor."""
    root = getattr(project, "root", None)
    if root is None:
        return default_redactor()
    key = _stat_key(root / ".env", project.mifal_dir / "config.yaml")
    hit = _project_cache.get(str(root))
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        from ..envvars import allowed_env

        values = allowed_values(allowed_env(project))
    except Exception:  # noqa: BLE001 - redaction must never stop a write
        values = []
    red = Redactor(extra_values=values) if values else default_redactor()
    _project_cache[str(root)] = (key, red)
    return red
