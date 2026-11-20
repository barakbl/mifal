"""Workflow templates (`seeds/templates/<type>.yaml`): the starting graph of a workflow type."""

from __future__ import annotations

from importlib import resources

import yaml

from .schemas import WorkflowGraph


def template_ids() -> list[str]:
    """Type ids that have a packaged template."""
    root = resources.files("mifal") / "seeds" / "templates"
    return sorted(i.name[: -len(".yaml")] for i in root.iterdir() if i.is_file() and i.name.endswith(".yaml"))


def has_template(type_id: str) -> bool:
    return type_id in template_ids()


def load_template(type_id: str, check_ids: dict[str, int]) -> WorkflowGraph | None:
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
