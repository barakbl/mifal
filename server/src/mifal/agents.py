"""Agent markdown files (`.mifal/agents/*.md`) with YAML frontmatter."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

import yaml
from mifal import yamlio

from .config import Project
from .schemas import AgentDetail, AgentRole, AgentSummary, Effort

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


class InvalidAgentFile(ValueError):
    pass


def parse_frontmatter(text: str) -> dict[str, Any]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    try:
        data = yamlio.load(m.group(1))
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def name_from_filename(file: str) -> str:
    stem = Path(file).stem
    if stem.startswith("agent-"):
        stem = stem[len("agent-"):]
    words = [w for w in re.split(r"[-_\s]+", stem) if w]
    return " ".join(w.capitalize() for w in words) or stem


def _str_or_none(v: Any) -> str | None:
    return str(v).strip() if v not in (None, "") else None


def _summary(file: str, text: str) -> AgentSummary:
    fm = parse_frontmatter(text)
    return AgentSummary(
        file=file,
        name=_str_or_none(fm.get("name")) or name_from_filename(file),
        description=_str_or_none(fm.get("description")) or "",
        model=_str_or_none(fm.get("model")),
        role=_str_or_none(fm.get("role")),
    )


def list_agents(project: Project) -> list[AgentSummary]:
    if not project.agents_dir.is_dir():
        return []
    out: list[AgentSummary] = []
    for p in sorted(project.agents_dir.glob("*.md")):
        if p.is_file() and not p.name.startswith("."):
            out.append(_summary(p.name, p.read_text(encoding="utf-8", errors="replace")))
    return out


def safe_agent_path(project: Project, file: str) -> Path:
    """Resolve `file` inside the agents dir; reject anything else."""
    if (
        not file
        or "/" in file
        or "\\" in file
        or "\x00" in file
        or file.startswith(".")
        or not file.endswith(".md")
    ):
        raise InvalidAgentFile(f"invalid agent file name: {file!r}")
    base = project.agents_dir.resolve()
    path = (base / file).resolve()
    if path.parent != base:
        raise InvalidAgentFile(f"invalid agent file name: {file!r}")
    return path


def get_agent(project: Project, file: str) -> AgentDetail | None:
    path = safe_agent_path(project, file)
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    return AgentDetail(**_summary(path.name, text).model_dump(), content=text, newer_builtin=_edited_builtin(path.name, text))


def _edited_builtin(file: str, text: str) -> bool:
    """True when a built-in agent of this file name exists and the file is neither the current seed nor an unedited earlier one."""
    from .initialize import OLD_AGENT_SEED_HASHES, _seed_files

    current = dict(_seed_files("agents")).get(file)
    if current is None:
        return False
    h = hashlib.sha256(text.encode()).hexdigest()
    return h != hashlib.sha256(current.encode()).hexdigest() and h not in OLD_AGENT_SEED_HASHES.get(file, frozenset())


def strip_frontmatter(text: str) -> str:
    """The markdown body without its leading `---` frontmatter block."""
    m = _FRONTMATTER_RE.match(text)
    return text[m.end():] if m else text


@dataclass
class AgentMeta:
    """What the runtime needs from an agent file (docs/phase2.md §6)."""

    file: str
    name: str
    role: AgentRole | None
    tools: list[str] | None
    max_turns: int | None
    timeout_s: int | None
    model: str | None
    body: str  # markdown without frontmatter
    effort: Effort | None = None


def _positive_int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def _tools(v: Any) -> list[str] | None:
    if isinstance(v, str):
        v = [t.strip() for t in v.split(",")]
    if not isinstance(v, list):
        return None
    tools = [str(t).strip() for t in v if str(t).strip()]
    return tools or None


def load_agent_meta(project: Project, file: str) -> AgentMeta | None:
    """Parse `.mifal/agents/<file>`; None when the file does not exist. Invalid frontmatter values are ignored."""
    path = safe_agent_path(project, file)
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    fm = parse_frontmatter(text)
    role = _str_or_none(fm.get("role"))
    effort = _str_or_none(fm.get("effort"))
    return AgentMeta(
        file=path.name,
        name=_str_or_none(fm.get("name")) or name_from_filename(path.name),
        role=role if role in get_args(AgentRole) else None,  # type: ignore[arg-type]
        tools=_tools(fm.get("tools")),
        max_turns=_positive_int(fm.get("max_turns")),
        timeout_s=_positive_int(fm.get("timeout_s")),
        model=_str_or_none(fm.get("model")),
        body=strip_frontmatter(text).strip(),
        effort=effort if effort in get_args(Effort) else None,  # type: ignore[arg-type]
    )
