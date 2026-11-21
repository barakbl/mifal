"""Workflow templates (`seeds/templates/<type>.yaml`): the starting graph of a workflow type."""

from __future__ import annotations

from importlib import resources

import yaml

from .config import Project
from .schemas import WorkflowGraph, WorkflowTemplateInfo


def template_ids() -> list[str]:
    """Type ids that have a packaged template."""
    root = resources.files("mifal") / "seeds" / "templates"
    return sorted(i.name[: -len(".yaml")] for i in root.iterdir() if i.is_file() and i.name.endswith(".yaml"))


def has_template(type_id: str) -> bool:
    return type_id in template_ids()


def load_template(type_id: str, check_ids: dict[str, int], template_id: str | None = None) -> WorkflowGraph | None:
    """The type's template graph, `check: <path>` resolved through `check_ids` (path -> id); None when the type has
    no template."""
    if not has_template(type_id):
        return None
    text = (resources.files("mifal") / "seeds" / "templates" / f"{type_id}.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    for node in data.get("nodes", []):
        if node.get("type") == "check":
            ref = node.pop("check", None)
            node["check_id"] = check_ids.get(ref) if ref else None
    return WorkflowGraph.model_validate(data)


# ---- phase 5 (docs/research-review.md §1) — STUBS: S2 implements (folder per type, many templates) -------


def list_templates(type_id: str | None = None) -> list[WorkflowTemplateInfo]:
    raise NotImplementedError


def template_count(type_id: str) -> int:
    raise NotImplementedError


class UnknownTemplate(LookupError):
    def __init__(self, type_id: str, template_id: str) -> None:
        super().__init__(f"workflow type {type_id!r} has no template {template_id!r}")
        self.type_id = type_id
        self.template_id = template_id


def ensure_template_files(project: Project, graph: WorkflowGraph) -> list[str]:
    """Write the seed agent files `graph` references that are missing from .mifal/agents (never overwrites)."""
    raise NotImplementedError
