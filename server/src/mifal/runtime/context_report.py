"""What an agent step was given (#714, docs/context.md): prompt sections, hidden session context, context per turn.

Pure functions plus two small file readers. The brief builders record sections while they assemble the prompt (never by
parsing the markdown); the SDK runner hands over what the session loaded; `build` joins both with the step's trace."""

from __future__ import annotations

import json
import math
import statistics
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..schemas.context import (
    ContextReport,
    ContextWarning,
    HiddenItem,
    ContextOrigin,
    PromptSection,
    RepoContextStats,
    RoleContextStats,
    SectionHistory,
    SectionPoint,
    ToolWeight,
    TurnContext,
)
from .paths import CONTEXT_JSON

#: tokens are estimated from characters at one fixed rate (a tokenizer would be exact but is not available offline)
CHARS_PER_TOKEN = 3.5
ESTIMATE_LABEL = f"chars/{CHARS_PER_TOKEN:g}"
DEFAULT_WARN_PROMPT_TOKENS = 20_000
#: a section is flagged when it is more than this many times its median for the role
GROWTH_FACTOR = 2.0
#: fewer earlier steps than this and a "median" is just noise
MIN_HISTORY = 3
HISTORY_DAYS = 30
#: a drop of the context size by more than this between two turns is a compaction
COMPACTION_DROP = 0.4
TOP_TOOLS = 5

#: skills the Claude Code preset ships with: they come with the SDK, not from the owner
_BUILTIN_SKILLS = frozenset({
    "update-config", "keybindings-help", "simplify", "fewer-permission-prompts", "loop", "schedule", "claude-api",
    "init", "security-review", "code-review", "review", "run", "plugin-authoring", "workflow-authoring", "debug",
    "batch", "verify", "compact", "clear", "help", "model", "cost", "context", "config", "mcp", "memory",
})
_MIFAL_PLUGINS = ("mifal-brain",)


def estimate_tokens(chars: int) -> int:
    return math.ceil(max(chars, 0) / CHARS_PER_TOKEN)


# ---- prompt sections -----------------------------------------------------------------------------


def section(
    sections: list[PromptSection], id: str, title: str, source: str, text: str, *, cut: bool = False,
) -> str:
    """Record `text` as one section of the prompt and return it unchanged (an empty text records nothing)."""
    if text:
        sections.append(PromptSection(
            id=id, title=title, source=source, chars=len(text), tokens=estimate_tokens(len(text)), cut=cut,
        ))
    return text


def reconcile(sections: list[PromptSection], total_chars: int) -> list[PromptSection]:
    """The sections as they add up to exactly `total_chars`: the join strings (and a retry note) become one
    "separators" section; when the prompt was cut after its sections were recorded, the biggest ones shrink."""
    out = [s.model_copy() for s in sections]
    diff = total_chars - sum(s.chars for s in out)
    if diff > 0:
        out.append(PromptSection(id="separators", title="Separators and notes", source="runtime", chars=diff))
    while diff < 0 and out:
        biggest = max(out, key=lambda s: s.chars)
        take = min(-diff, biggest.chars)
        if take == 0:
            break
        biggest.chars -= take
        biggest.cut = True
        diff += take
    for s in out:
        s.tokens = estimate_tokens(s.chars)
    return [s for s in out if s.chars > 0]


# ---- hidden context -------------------------------------------------------------------------------


def _under(path: str, root: Path | None) -> bool:
    if not path or root is None:
        return False
    try:
        return Path(path).resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def _plugin_origin(name: str, path: str, repo_root: Path | None, mifal_dir: Path | None) -> ContextOrigin:
    if _under(path, mifal_dir) or name.split("@")[0] in _MIFAL_PLUGINS:
        return "mifal"
    if _under(path, repo_root):
        return "repo"
    return "personal"


def _is_connector(name: str) -> bool:
    low = name.lower()
    return low.startswith("claude.ai") or "claude_ai" in low or low.startswith("claude ai")


def _exists(root: Path | None, *rels: str) -> bool:
    return root is not None and any((root / r).exists() for r in rels)


def classify(
    kind: str, name: str, *, source: str = "", path: str = "", repo_root: Path | None = None,
    home: Path | None = None, mifal_dir: Path | None = None, plugin_origins: dict[str, ContextOrigin] | None = None,
) -> ContextOrigin:
    """Where a thing the session loaded came from: the repo, mifal, or the owner's own setup (`personal`).

    Personal = a claude.ai connector, anything from `~/.claude`, a plugin or skill that is neither the repo's nor mifal's."""
    if _is_connector(name):
        return "personal"
    plugin_origins = plugin_origins or {}
    if kind == "plugin":
        return _plugin_origin(name, path, repo_root, mifal_dir)
    if kind == "mcp_server":
        if source in ("user", "local"):
            return "personal"
        if source == "project":
            return "repo"
        if source in ("sdk", "plugin"):
            return "mifal"
        return "repo" if repo_root is not None and _exists(repo_root, ".mcp.json") else "mifal"
    if kind == "tool":
        if name.startswith("mcp__"):
            server = name.split("__")[1] if name.count("__") >= 2 else ""
            return plugin_origins.get(server) or "repo"
        return "mifal"
    if kind in ("skill", "command", "agent"):
        prefix = name.split(":", 1)[0] if ":" in name else ""
        if prefix and prefix in plugin_origins:
            return plugin_origins[prefix]
        if name.endswith("(MCP)"):
            return "personal"
        bare = name.rsplit(":", 1)[-1]
        sub = {"skill": ("skills",), "command": ("commands", "skills"), "agent": ("agents",)}[kind]
        if repo_root is not None and any(
            _exists(repo_root / ".claude", f"{d}/{bare}", f"{d}/{bare}.md") for d in sub
        ):
            return "repo"
        if home is not None and any(_exists(home / ".claude", f"{d}/{bare}", f"{d}/{bare}.md") for d in sub):
            return "personal"
        if bare in _BUILTIN_SKILLS:
            return "mifal"
        return "mifal" if kind == "command" else "personal"
    return "mifal"


def _names(value: Any) -> list[str]:
    out: list[str] = []
    for v in value if isinstance(value, list) else []:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict) and isinstance(v.get("name"), str):
            out.append(v["name"])
    return out


def hidden_from_session(
    session: dict[str, Any] | None, *, repo_root: Path | None = None, home: Path | None = None,
    mifal_dir: Path | None = None,
) -> tuple[list[HiddenItem], dict[str, Any]]:
    """The hidden-context items of what the session reported (the `init` message and the `commands_changed` ones),
    plus the facts worth a line of their own (`model`, `tool_count`)."""
    session = session or {}
    init = session.get("init") or {}
    items: list[HiddenItem] = []
    plugin_origins: dict[str, ContextOrigin] = {}
    kw = {"repo_root": repo_root, "home": home, "mifal_dir": mifal_dir}

    for p in init.get("plugins") or []:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str):
            continue
        origin = classify("plugin", p["name"], path=str(p.get("path") or ""), **kw)
        plugin_origins[p["name"]] = origin
        items.append(HiddenItem(kind="plugin", name=p["name"], origin=origin, detail=str(p.get("path") or "")))
    servers: list[str] = []
    for s in init.get("mcp_servers") or []:
        name = s.get("name") if isinstance(s, dict) else s
        if not isinstance(name, str):
            continue
        source = str(s.get("source") or "") if isinstance(s, dict) else ""
        origin = classify("mcp_server", name, source=source, **kw)
        servers.append(name)
        plugin_origins.setdefault(name.replace(" ", "_").replace(".", "_"), origin)
        status = str(s.get("status") or "") if isinstance(s, dict) else ""
        items.append(HiddenItem(kind="mcp_server", name=name, origin=origin, detail=", ".join(x for x in (source, status) if x)))
    tools = _names(init.get("tools"))
    for t in tools:
        items.append(HiddenItem(kind="tool", name=t, origin=classify("tool", t, plugin_origins=plugin_origins, **kw)))
    skills = _names(init.get("skills"))
    for sk in skills:
        items.append(HiddenItem(kind="skill", name=sk, origin=classify("skill", sk, plugin_origins=plugin_origins, **kw)))
    commands = _names(init.get("slash_commands"))
    for n in session.get("commands_changed") or []:
        commands += _names_of_changed(n)
    seen: set[str] = set(skills)
    for c in commands:
        if c in seen:
            continue
        seen.add(c)
        origin = classify("command", c, plugin_origins=plugin_origins, **kw)
        if origin != "mifal":  # the built-in commands (/compact, /clear …) are not worth a line each
            items.append(HiddenItem(kind="command", name=c, origin=origin))
    for a in _names(init.get("agents")):
        items.append(HiddenItem(kind="agent", name=a, origin=classify("agent", a, plugin_origins=plugin_origins, **kw)))
    if repo_root is not None:
        for rel in ("CLAUDE.md", ".claude/CLAUDE.md", ".claude/settings.json", ".claude/settings.local.json", "AGENTS.md"):
            if (repo_root / rel).is_file():
                items.append(HiddenItem(kind="file", name=rel, origin="repo"))
    facts = {"model": init.get("model"), "tool_count": len(tools)}
    return items, facts


def _names_of_changed(data: Any) -> list[str]:
    """Command names in a `commands_changed` payload (its exact shape is the CLI's; read every list that holds names)."""
    if isinstance(data, dict):
        out: list[str] = []
        for v in data.values():
            out += _names(v)
        return out
    return _names(data)


# ---- trace --------------------------------------------------------------------------------------


def read_trace_entries(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
    except OSError:
        pass
    return out


def _tool_label(tool: str | None, tool_input: Any) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description"):
        v = tool_input.get(key)
        if isinstance(v, str) and v:
            return v[:160]
    return ""


def trace_stats(entries: list[dict[str, Any]]) -> tuple[list[TurnContext], list[ToolWeight]]:
    """Per-turn usage and the tool results by weight, from trace entries (`data.usage` and `data.tokens`)."""
    turns: list[TurnContext] = []
    labels: dict[str, str] = {}
    weights: list[ToolWeight] = []
    for e in entries:
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("kind") == "tool_use" and e.get("tool_use_id"):
            labels[e["tool_use_id"]] = _tool_label(e.get("tool"), e.get("input"))
        usage = data.get("usage") if e.get("kind") != "result" else None
        if isinstance(usage, dict) and "context" in data:
            turns.append(TurnContext(
                turn=len(turns) + 1, input=int(usage.get("input") or 0), cache_read=int(usage.get("cache_read") or 0),
                cache_write=int(usage.get("cache_write") or 0), output=int(usage.get("output") or 0),
                context=int(data.get("context") or 0), compaction=bool(data.get("compaction")), seq=e.get("seq"),
            ))
        if e.get("kind") == "tool_result" and isinstance(data.get("tokens"), int):
            weights.append(ToolWeight(
                tool=str(e.get("tool") or "tool"), label=labels.get(e.get("tool_use_id") or "", ""),
                tokens=data["tokens"], seq=e.get("seq"), tool_use_id=e.get("tool_use_id"), entry_id=e.get("id"),
            ))
    weights.sort(key=lambda w: -w.tokens)
    return turns, weights[:TOP_TOOLS]


# ---- the report ---------------------------------------------------------------------------------


def build(
    sections: list[PromptSection], session: dict[str, Any] | None, trace: list[dict[str, Any]], *,
    total_chars: int, role: str = "", node_name: str = "", model: str | None = None, created_at: str = "",
    repo_root: Path | None = None, home: Path | None = None, mifal_dir: Path | None = None,
) -> ContextReport:
    secs = reconcile(sections, total_chars)
    hidden, facts = hidden_from_session(session, repo_root=repo_root, home=home, mifal_dir=mifal_dir)
    turns, heaviest = trace_stats(trace)
    prompt_tokens = sum(s.tokens for s in secs)
    first = turns[0].context if turns else None
    return ContextReport(
        created_at=created_at, role=role, node_name=node_name, estimate=ESTIMATE_LABEL, prompt_chars=total_chars,
        prompt_tokens=prompt_tokens, first_turn_tokens=first,
        overhead_tokens=max(first - prompt_tokens, 0) if first is not None else None,
        model=facts.get("model") or model, tool_count=int(facts.get("tool_count") or 0), sections=secs, hidden=hidden,
        turns=turns, heaviest=heaviest,
        start_tokens=first if first is not None else prompt_tokens,
        peak_tokens=max((t.context for t in turns), default=prompt_tokens),
    )


# ---- warnings -----------------------------------------------------------------------------------


def warnings(
    report: ContextReport, history: list[ContextReport], warn_prompt_tokens: int = DEFAULT_WARN_PROMPT_TOKENS,
) -> list[ContextWarning]:
    """Tuning hints, never attention items: a big starting prompt, a section over 2x its median, a personal setup.

    `history` = the earlier reports of the same role in the last 30 days (at least `MIN_HISTORY` to compare a section)."""
    out: list[ContextWarning] = []
    if report.prompt_tokens > warn_prompt_tokens:
        out.append(ContextWarning(
            code="prompt_large",
            message=f"The starting prompt is about {report.prompt_tokens:,} tokens (over the {warn_prompt_tokens:,} limit)",
        ))
    for s in report.sections:
        past = [h_s.tokens for h in history for h_s in h.sections if h_s.id == s.id]
        if len(past) < MIN_HISTORY:
            continue
        median = statistics.median(past)
        if median > 0 and s.tokens > GROWTH_FACTOR * median:
            out.append(ContextWarning(
                code="section_growth", section=s.id,
                message=f"{s.title} is about {s.tokens:,} tokens, more than {GROWTH_FACTOR:g}x its {HISTORY_DAYS}-day "
                        f"median of {int(median):,} for this role",
            ))
    personal = sorted({h.name for h in report.hidden if h.origin == "personal" and h.kind != "tool"})
    n_personal = sum(1 for h in report.hidden if h.origin == "personal")
    if n_personal:
        shown = ", ".join(personal[:3]) + (f" and {len(personal) - 3} more" if len(personal) > 3 else "")
        out.append(ContextWarning(
            code="personal_setup", message=f"The owner's personal Claude setup was loaded ({n_personal} items: {shown})",
        ))
    return out


# ---- history (step folders of the repo) ----------------------------------------------------------

_CACHE: dict[str, tuple[float, ContextReport | None]] = {}
#: steps that end together scan in worker threads (#1328): the dict is only touched under this lock, files are read outside it
_CACHE_LOCK = threading.Lock()


def _load(path: Path) -> tuple[float, ContextReport | None]:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return 0.0, None
    key = str(path)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None and hit[0] == mtime:
        return hit
    try:
        report: ContextReport | None = ContextReport.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = None
    with _CACHE_LOCK:
        _CACHE[key] = (mtime, report)
    return mtime, report


def scan(runtime_root: Path, *, now: datetime, days: int = HISTORY_DAYS, role: str | None = None,
         exclude: Path | None = None) -> list[ContextReport]:
    """Every `context.json` of the repo written in the last `days` days (oldest first), optionally of one role."""
    since = (now - timedelta(days=days)).timestamp()
    found: list[tuple[float, ContextReport]] = []
    paths = list(runtime_root.glob(f"*/runs/*/steps/*/{CONTEXT_JSON}"))
    if role is None and exclude is None:  # a full scan: drop cache entries of reports no longer on disk
        live = {str(p) for p in paths}
        with _CACHE_LOCK:
            for key in [k for k in _CACHE if k not in live and k.startswith(str(runtime_root))]:
                del _CACHE[key]
    for path in paths:
        if exclude is not None and path == exclude:
            continue
        mtime, rep = _load(path)
        if rep is None or mtime < since or (role is not None and rep.role != role):
            continue
        found.append((mtime, rep))
    found.sort(key=lambda x: x[0])
    return [r for _, r in found]


def repo_stats(reports: list[ContextReport], warn_prompt_tokens: int = DEFAULT_WARN_PROMPT_TOKENS) -> RepoContextStats:
    by_role: dict[str, list[ContextReport]] = {}
    for r in reports:
        by_role.setdefault(r.role or "agent", []).append(r)
    roles = [
        RoleContextStats(
            role=role, steps=len(rs), median_start=int(statistics.median(r.start_tokens for r in rs)),
            median_peak=int(statistics.median(r.peak_tokens for r in rs)),
        )
        for role, rs in sorted(by_role.items())
    ]
    sections: list[SectionHistory] = []
    for role, rs in sorted(by_role.items()):
        ids: dict[str, str] = {}
        for r in rs:
            for s in r.sections:
                ids.setdefault(s.id, s.title)
        for sid, title in ids.items():
            per_day: dict[str, list[int]] = {}
            for r in rs:
                tokens = [s.tokens for s in r.sections if s.id == sid]
                if tokens and r.created_at:
                    per_day.setdefault(r.created_at[:10], []).append(tokens[0])
            values = [t for v in per_day.values() for t in v]
            if not values:
                continue
            sections.append(SectionHistory(
                role=role, id=sid, title=title, median=int(statistics.median(values)),
                points=[SectionPoint(day=d, tokens=int(statistics.median(v))) for d, v in sorted(per_day.items())],
            ))
    return RepoContextStats(days=HISTORY_DAYS, warn_prompt_tokens=warn_prompt_tokens, roles=roles, sections=sections)


def now_utc() -> datetime:
    return datetime.fromtimestamp(time.time(), timezone.utc)


def warn_threshold(project: Any) -> int:
    """`context.warn_prompt_tokens` of the repo's config.yaml (default 20000)."""
    from ..config import load_project

    try:
        raw = (load_project(project.root, project.home).config.get("context") or {}).get("warn_prompt_tokens")
    except (OSError, ValueError, AttributeError):
        return DEFAULT_WARN_PROMPT_TOKENS
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else DEFAULT_WARN_PROMPT_TOKENS


def mifal_plugins_dir() -> Path:
    return Path(__file__).resolve().parents[4] / "plugins"
