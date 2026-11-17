"""Agent markdown files (`.mifal/agents/*.md`) with YAML frontmatter."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .config import Project
from .schemas import AgentDetail, AgentSummary

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


class InvalidAgentFile(ValueError):
    pass


def parse_frontmatter(text: str) -> dict[str, Any]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    try:
        data = yaml.safe_load(m.group(1))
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
    return AgentDetail(**_summary(path.name, text).model_dump(), content=text)
