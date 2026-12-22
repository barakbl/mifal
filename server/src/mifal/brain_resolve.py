"""Which brain vault is *the* vault? The running service's (docs/brain.md, section 1).

Service up: the vault it reports in `GET /api/health` wins; a `MIFAL_BRAIN_DIR` that points elsewhere is reported
(`stale_env`), not followed. Service down: `brain.brain_dir` decides ($MIFAL_BRAIN_DIR, the setting, the default), so a
service started with the variable, and tests, keep working."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import brain
from .home import Home, home_dir, load_global_settings

Source = Literal["service", "env", "setting", "default"]


@dataclass(frozen=True)
class Resolved:
    path: Path
    source: Source
    #: the value of $MIFAL_BRAIN_DIR when it points somewhere else than `path` (service up), else None
    stale_env: str | None = None


def _same(a: Path | str, b: Path | str) -> bool:
    return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()


def service_vault(root: Path) -> Path | None:
    """The vault the service of the home `root` reports, None when it does not run (or is an older version).
    Tests replace this function: they never ask a real service."""
    return probe_service_vault(root)


def probe_service_vault(root: Path) -> Path | None:
    from . import doctor

    host, port = doctor._server_target(root)  # noqa: SLF001 - the one place that knows where the service listens
    health = doctor._probe_health(host, port)  # noqa: SLF001
    value = health.get("brain_dir") if health else None
    return Path(value).expanduser() if isinstance(value, str) and value else None


def resolve(home: Home | Path | None = None) -> Resolved:
    root = home.root if isinstance(home, Home) else (home or home_dir())
    setting = ""
    try:
        setting = load_global_settings(Home(root)).brain_dir
    except Exception:  # noqa: BLE001 - no home yet: the env var or the default decides
        pass
    env = os.environ.get(brain.ENV_DIR) or ""
    live = service_vault(root)
    if live is not None:
        return Resolved(live, "service", env if env and not _same(env, live) else None)
    if env:
        return Resolved(Path(env).expanduser(), "env")
    if setting:
        return Resolved(Path(setting).expanduser(), "setting")
    return Resolved(root / "brain", "default")


def stale_note(r: Resolved) -> str | None:
    if r.stale_env is None:
        return None
    return (
        f"MIFAL_BRAIN_DIR={r.stale_env} differs from the service's vault; using {r.path}. "
        "next: remove the MIFAL_BRAIN_DIR line from ~/.claude/settings.json and your shell profile"
    )
