"""The production setup wizard (docs/prod.md): a chat that explores the repo, explains each production setting and
collects the answers; nothing is written until the person applies the summary.

Stateless like `workflow_chat.py`: the client sends the conversation and the current settings. The agent is read-only
and cannot touch `.mifal/prod/` (runtime/agent_sdk.py), so the server writes the files, only in `apply_setup`. Secret
VALUES never go through the chat: only env var NAMES are collected, and the reply is redacted."""

from __future__ import annotations

import logging
import uuid
from typing import Any
from urllib.parse import urlparse

import yaml
from mifal import yamlio
from pydantic import BaseModel, Field, ValidationError

from . import envvars
from . import settings as settings_mod
from .config import Project
from .prod import CONFIG, SCRIPT, SEEDS_DIR, ProdError, ProdService, prod_dir
from .runtime.paths import OUTPUT_MD, PROMPT_MD
from .runtime.ports import AgentRequest, AgentResult, AgentRunner
from .runtime.redact import Redactor, allowed_values
from .runtime.roles import READ_ONLY_TOOLS, _schema_of
from .runtime.trace import TraceWriter
from .schemas import (
    ProdSetupApplyRequest,
    ProdSetupApplyResult,
    ProdSetupChatRequest,
    ProdSetupChatResponse,
    ProdSetupItem,
    ProdSetupSettings,
    RuntimeSettings,
)
from .util import atomic_write

log = logging.getLogger("mifal.prod_setup")

CHAT_MAX_TURNS = 12
CHAT_TIMEOUT_S = 300
CHAT_BUDGET_USD = 0.5
CHAT_TICKET = "prod-setup"
_KEEP_RUNS = 20

SYSTEM_PROMPT = (
    "You are a release engineer helping a person set up PRODUCTION for a repository in mifal. mifal deploys and "
    "verifies production by running a local script, `.mifal/prod/deploy.sh`, configured by `.mifal/prod/prod.yaml`. "
    "The settings are: `url` (the public URL of the production app), `toggles_base` (base URL of the feature-toggle "
    "API, if the app has one), `admin_token_env` and `smoke_token_env` (NAMES of environment variables that hold the "
    "tokens, never the values), `deploy_timeout_s` (seconds before a deploy is killed), `logs` (an optional command "
    "that prints recent production logs), and `env_names` (any other environment variable NAMES deploy.sh needs, "
    "such as a host or SSH target).\n\n"
    "You can read the repository. Explore it first (Dockerfile, compose files, CI workflows, `.env.example`, "
    "framework config, health routes, any feature-toggle API, `docs/`) to work out which of these settings the "
    "project needs and how it is deployed. Never read `.mifal/prod/`.\n\n"
    "Each turn you get the conversation and the settings collected so far. Then:\n"
    "- `items`: the full list of production settings you found a need for. For each: a short stable `key`, a "
    "`label`, `why` it is needed (cite the file you found it in), `how_to` set it up (concrete steps), and `status` "
    "(`needed`, `answered` once the person gave a value, `skipped` when they chose not to).\n"
    "- `reply`: a short friendly message. Explain the next unanswered item and ask ONE question. If the person "
    "answered, acknowledge it. Do not repeat what was already settled.\n"
    "- `settings`: the COMPLETE current values, starting from the ones you were given and adding what the person "
    "answered. Keep values you were not told to change.\n"
    "- `ready`: true only when every needed item is answered or skipped, and the person can review the summary.\n"
    "NEVER ask for, accept or repeat a secret value (token, password, key). If the person pastes one, tell them to "
    "put it in the repo's `.env` file and give only the variable NAME here. Answer only through the structured output."
)


class _Output(BaseModel):
    reply: str
    items: list[ProdSetupItem] = Field(default_factory=list, max_length=30)
    #: validated as `ProdSetupSettings` afterwards; a bad shape keeps the settings the client sent
    settings: dict[str, Any] = Field(default_factory=dict)
    ready: bool = False


OUTPUT_SCHEMA: dict[str, Any] = _schema_of(_Output)


class ProdSetupError(RuntimeError):
    """The agent run failed or returned something unusable."""


class ProdSetupExists(ProdError):
    """`prod.yaml` exists and `overwrite` was not set."""


def build_prompt(req: ProdSetupChatRequest) -> str:
    parts = [
        "# Settings collected so far",
        "```yaml\n" + yamlio.dump(req.settings.model_dump(mode="json"), sort_keys=False).rstrip() + "\n```",
    ]
    if req.messages:
        parts.append("# Conversation")
        parts += [f"{'Person' if m.role == 'user' else 'You'}: {m.content}" for m in req.messages]
    else:
        parts.append("The person just started the wizard: explore the repository, then explain the first setting.")
    return "\n\n".join(parts)


def _redactor(project: Project) -> Redactor:
    try:
        return Redactor(extra_values=allowed_values(envvars.allowed_env(project)))
    except Exception:  # noqa: BLE001
        return Redactor()


def _prune(root: Any) -> None:
    runs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    for old in runs[:-_KEEP_RUNS]:
        for f in sorted(old.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
        old.rmdir()


def _clean_item(item: ProdSetupItem, red: Redactor) -> ProdSetupItem:
    return item.model_copy(update={
        "label": red.text(item.label), "why": red.text(item.why), "how_to": red.text(item.how_to),
    })


async def run_prod_setup_chat(
    project: Project, settings: RuntimeSettings, agents: AgentRunner, req: ProdSetupChatRequest
) -> ProdSetupChatResponse:
    """One agent call. Raises `ProdSetupError` when the agent fails or its output does not validate."""
    root = project.root / ".mifal" / "runtime" / CHAT_TICKET
    run_dir = root / uuid.uuid4().hex[:12]
    run_dir.mkdir(parents=True, exist_ok=True)
    red = _redactor(project)
    prompt = build_prompt(req)
    red.write_text(run_dir / PROMPT_MD, SYSTEM_PROMPT + "\n\n---\n\n" + prompt)
    writer = TraceWriter(run_dir, red)
    try:
        areq = AgentRequest(
            step_dir=run_dir, cwd=project.root, role="planner", agent_file=None, node_name="Production setup",
            system_prompt=SYSTEM_PROMPT, prompt=prompt, model=settings.default_model, tools=list(READ_ONLY_TOOLS),
            max_turns=CHAT_MAX_TURNS, timeout_s=CHAT_TIMEOUT_S, max_budget_usd=CHAT_BUDGET_USD,
            output_schema=OUTPUT_SCHEMA, effort="low", ticket=CHAT_TICKET,
        )
        result: AgentResult = await agents.run(areq, writer.sink)
    finally:
        writer.close()
    try:
        _prune(root)
    except OSError as exc:  # housekeeping only
        log.info("prod setup: cannot prune old runs: %s", exc)
    if result.status != "ok":
        raise ProdSetupError(result.error or f"The planner ended with status {result.status}")
    try:
        out = _Output.model_validate(result.structured or {})
    except ValidationError as exc:
        raise ProdSetupError("The planner returned an answer that could not be read") from exc
    red.write_text(run_dir / OUTPUT_MD, out.reply)
    try:
        proposed = ProdSetupSettings.model_validate(out.settings)
    except ValidationError:
        log.info("prod setup: dropping settings that do not validate")
        proposed = req.settings
    proposed = _redact_settings(proposed, red)
    return ProdSetupChatResponse(
        reply=red.text(out.reply).strip() or "Let's set up production.",
        items=[_clean_item(i, red) for i in out.items], settings=proposed, ready=out.ready,
    )


def _redact_settings(s: ProdSetupSettings, red: Redactor) -> ProdSetupSettings:
    return s.model_copy(update={
        "url": red.text(s.url), "toggles_base": red.text(s.toggles_base),
        "logs": red.text(s.logs) if s.logs else s.logs,
    })


def _check_url(name: str, value: str, required: bool) -> None:
    if not value:
        if required:
            raise ProdError(f"{name} is required")
        return
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ProdError(f"{name} must be an http(s) URL")


def env_names_of(s: ProdSetupSettings) -> list[str]:
    return list(dict.fromkeys([*(n for n in (s.admin_token_env, s.smoke_token_env) if n), *s.env_names]))


def apply_setup(project: Project, req: ProdSetupApplyRequest) -> ProdSetupApplyResult:
    """Write the confirmed settings: `prod.yaml` (unknown keys kept), the env names into `env_allow`, and a
    `deploy.sh` copied from the example when there is none (an existing one is never touched). Raises `ProdError`
    (`ProdSetupExists` when `prod.yaml` exists and `overwrite` is false)."""
    s = req.settings
    _check_url("url", s.url, required=True)
    _check_url("toggles_base", s.toggles_base, required=False)
    red = _redactor(project)
    for name, value in (("url", s.url), ("toggles_base", s.toggles_base), ("logs", s.logs or "")):
        if value and red.text(value) != value:
            raise ProdError(f"{name} contains a secret value: keep secrets in .env and use the variable name")
    for name in env_names_of(s):
        if red.text(name) != name:
            raise ProdError("a variable name looks like a secret value: give the NAME, keep the value in .env")
    repo = settings_mod.load_repo_settings(project)
    merged = list(dict.fromkeys([*repo.env_allow, *env_names_of(s)]))
    if len(merged) > 50:
        raise ProdError("env_allow would exceed 50 names")
    d = prod_dir(project)
    path = d / CONFIG
    data: dict[str, Any] = {}
    if path.is_file():
        if not req.overwrite:
            raise ProdSetupExists(f"{CONFIG} already exists")
        try:
            loaded = yamlio.load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ProdError(f"{CONFIG} could not be read: {exc}") from exc
        if isinstance(loaded, dict):
            data = loaded
    values: dict[str, Any] = {
        "url": s.url, "toggles_base": s.toggles_base, "admin_token_env": s.admin_token_env,
        "smoke_token_env": s.smoke_token_env, "deploy_timeout_s": s.deploy_timeout_s, "logs": s.logs,
    }
    for key, value in values.items():
        if value in (None, ""):
            data.pop(key, None)
        else:
            data[key] = value
    d.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    script = d / SCRIPT
    if s.write_deploy_script and not script.exists():
        atomic_write(script, (SEEDS_DIR / "deploy.sh.example").read_text(encoding="utf-8"))
        script.chmod(0o755)
        written.append(f".mifal/prod/{SCRIPT}")
    atomic_write(path, yamlio.dump(data, sort_keys=False, allow_unicode=True))
    written.append(f".mifal/prod/{CONFIG}")
    if merged != repo.env_allow:
        settings_mod.save_repo_settings(project, repo.model_copy(update={"env_allow": merged}))
    ProdService(project)._ensure_excluded()
    return ProdSetupApplyResult(written=written, env_allow=merged)
