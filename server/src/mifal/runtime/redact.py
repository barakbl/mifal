"""Secret redaction for everything written under `.mifal/runtime/` (docs/phase2.md §3)."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from collections.abc import Mapping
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


class Redactor:
    """Replaces known secret shapes and the values of secret-looking env vars with `«redacted»`."""

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        source = os.environ if env is None else env
        values = {
            v for k, v in source.items()
            if len(v) >= _MIN_ENV_VALUE_LEN and _SECRET_NAME_RE.search(k)
        }
        ordered = sorted(values, key=len, reverse=True)
        self._env_re = re.compile("|".join(re.escape(v) for v in ordered)) if ordered else None

    def text(self, s: str) -> str:
        if not s:
            return s
        if self._env_re is not None:
            s = self._env_re.sub(REDACTED, s)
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
