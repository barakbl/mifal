"""Load `prod.yaml` and the repo's `smoke/` folder (docs/smoke.md)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from collections.abc import Collection

import yaml
from mifal import yamlio
from pydantic import BaseModel, Field, ValidationError

from .models import SmokeCheck

MINIMAL_WARNING = "no smoke/ folder: only the default check (GET / is 2xx or 3xx) ran, so coverage is minimal"
DEFAULT_CHECK = SmokeCheck(name="default: GET /", path="/", status=0)  # status 0 = any 2xx/3xx


class SmokeConfigError(ValueError):
    pass


class ProdConfig(BaseModel):
    """`prod.yaml` (#114/#115 contract): where the service lives and how to reach its toggle and session endpoints."""

    url: str
    smoke_token: str | None = None
    smoke_token_env: str = "MIFAL_SMOKE_TOKEN"
    session_path: str = "/__mifal/session"
    toggle_path: str = "/__mifal/toggles/{name}"
    timeout_s: float = Field(default=15.0, gt=0)
    flow_timeout_s: float = Field(default=300.0, gt=0)
    test_timeout_s: float = Field(default=30.0, gt=0)
    #: extra variables to read `smoke_token_env` from before mifal's own environment (a verify run passes the repo's
    #: `env_allow` values); never read from or written to the file
    env: dict[str, str] = Field(default_factory=dict, exclude=True)

    def token(self) -> str | None:
        return self.smoke_token or self.env.get(self.smoke_token_env) or os.environ.get(self.smoke_token_env) or None


def load_prod(repo_root: Path) -> ProdConfig:
    for p in (repo_root / ".mifal" / "prod" / "prod.yaml", repo_root / ".mifal" / "prod.yaml", repo_root / "prod.yaml"):
        if p.is_file():
            try:
                raw = yamlio.load(p.read_text()) or {}
                # `.mifal/prod/prod.yaml` (docs/prod.md) writes null for what it does not set: take the defaults
                cfg = ProdConfig.model_validate({k: v for k, v in raw.items() if v is not None} if isinstance(raw, dict) else raw)
            except (yaml.YAMLError, ValidationError) as e:
                raise SmokeConfigError(f"{p}: {e}") from e
            if not re.match(r"^https?://[^/\s]+", cfg.url):
                raise SmokeConfigError(f"{p}: url must be an http(s) URL, got {cfg.url!r}")
            cfg.url = cfg.url.rstrip("/")
            return cfg
    raise SmokeConfigError(f"no prod.yaml in {repo_root} (looked in .mifal/prod/prod.yaml, .mifal/prod.yaml and prod.yaml)")


@dataclass
class SmokeSuite:
    checks: list[SmokeCheck] = field(default_factory=list)
    flows: list[Path] = field(default_factory=list)
    ticket_spec: Path | None = None
    warnings: list[str] = field(default_factory=list)


def load_suite(repo_root: Path, ticket: str | None = None, suites: Collection[str] | None = None) -> SmokeSuite:
    """`suites` (any of "api", "flows", "ticket"; empty or None = all) narrows what runs."""
    suite = _load_suite(repo_root, ticket)
    if suites:
        if "api" not in suites:
            suite.checks = []
        if "flows" not in suites:
            suite.flows = []
        if "ticket" not in suites:
            suite.ticket_spec = None
        if not suite.checks and not suite.flows and suite.ticket_spec is None:
            return SmokeSuite(checks=[DEFAULT_CHECK], warnings=[*suite.warnings, f"suites {sorted(suites)} matched nothing: only the default check ran"])
    return suite


def _load_suite(repo_root: Path, ticket: str | None = None) -> SmokeSuite:
    smoke = repo_root / "smoke"
    if not smoke.is_dir():
        return SmokeSuite(checks=[DEFAULT_CHECK], warnings=[MINIMAL_WARNING])
    suite = SmokeSuite()
    api = smoke / "api.yaml"
    if api.is_file():
        try:
            raw = yamlio.load(api.read_text()) or []
            if isinstance(raw, dict):
                raw = raw.get("checks", [])
            suite.checks = [SmokeCheck.model_validate(c) for c in raw]
        except (yaml.YAMLError, ValidationError, TypeError) as e:
            raise SmokeConfigError(f"{api}: {e}") from e
    flows = smoke / "flows"
    if flows.is_dir():
        suite.flows = sorted(flows.glob("*.spec.ts"))
    if ticket is not None:
        if not re.fullmatch(r"[0-9A-Za-z_-]+", ticket):
            raise SmokeConfigError(f"invalid ticket {ticket!r}")
        spec = smoke / "tickets" / f"{ticket}.spec.ts"
        if spec.is_file():
            suite.ticket_spec = spec
        else:
            suite.warnings.append(f"no smoke/tickets/{ticket}.spec.ts: the ticket has no extra smoke test")
    if not suite.checks and not suite.flows and suite.ticket_spec is None:
        return SmokeSuite(checks=[DEFAULT_CHECK], warnings=[MINIMAL_WARNING, *suite.warnings])
    return suite
