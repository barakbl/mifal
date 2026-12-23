"""Move what a person still has on an older model to the newest one (issue #1349).

A seed agent file nobody edited moves by itself (`initialize.refreshed_seed_agent_names`). What a person changed stays on
its model until the owner clicks **Move to the newest**: agent files, the nodes of the active workflow versions, the
repo's settings and the global settings. `scan` lists what would change, `apply` changes it. Only the model id changes,
byte for byte: the rest of a file stays as it is. An id that is not an older id of Sonnet or Opus (Fable, a custom model)
is never touched, and a second `apply` finds nothing."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from . import models
from .config import Project
from .home import load_global_settings, save_global_settings
from .schemas import GlobalSettings
from .util import atomic_write
from .workflows import WorkflowStore

log = logging.getLogger(__name__)

#: `model: <id>`, `default_model: "<id>"`, `{..., build_model: <id>, ...}`
_LINE = re.compile(r"""(?P<head>(?:^|(?<=[\s{,]))(?P<key>[a-z_]*model)\s*:\s*["']?)(?P<id>claude-[A-Za-z0-9._-]+)""", re.M)


class MoveItem(BaseModel):
    kind: str  # "agent" | "workflow" | "setting"
    where: str  # what the person sees: a file, a workflow node or a setting
    name: str
    from_: str
    to: str
    family: str


class MovePreview(BaseModel):
    target: str  # "<new Sonnet and Opus>"
    count: int
    items: list[MoveItem]
    summary: str  # "3 agents still use <old model>"


def _rewrite(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(the text with every older id of a movable family replaced, [(key, id before)])."""
    found: list[tuple[str, str]] = []

    def sub(m: re.Match[str]) -> str:
        fam = models.is_older(m.group("id"))
        if fam is None:
            return m.group(0)
        found.append((m.group("key"), m.group("id")))
        return m.group("head") + models.current_id(fam)

    return _LINE.sub(sub, text), found


def _frontmatter_span(text: str) -> tuple[int, int] | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    return (0, end + 4) if end != -1 else None


def _agent_files(project: Project) -> list[Path]:
    return sorted(project.agents_dir.glob("*.md")) if project.agents_dir.is_dir() else []


def _workflow_files(project: Project) -> list[tuple[str, int, Path]]:
    store = WorkflowStore(project)
    out: list[tuple[str, int, Path]] = []
    for meta in store.list():
        if meta.active_version is not None:
            path = store.dir(meta.id) / "versions" / f"v{meta.active_version}.yaml"
            if path.is_file():
                out.append((meta.id, meta.active_version, path))
    return out


def _walk_settings(data: Any, path: str = "") -> list[tuple[str, str, str]]:
    """(dotted path, key, id) of every older model id in a settings tree."""
    out: list[tuple[str, str, str]] = []
    if isinstance(data, dict):
        for k, v in data.items():
            p = f"{path}.{k}" if path else str(k)
            if isinstance(v, str) and k.endswith("model") and models.is_older(v):
                out.append((p, str(k), v))
            else:
                out += _walk_settings(v, p)
    return out


def _set_path(data: dict[str, Any], dotted: str, value: str) -> None:
    node = data
    *parents, last = dotted.split(".")
    for p in parents:
        node = node[p]
    node[last] = value


_SETTING_NAMES = {
    "default_model": "default model", "model": "model", "escalation_model": "escalation model", "review_model": "review model",
}


def _setting_where(prefix: str, dotted: str) -> str:
    parts = dotted.split(".")
    area = f"{parts[0]} " if len(parts) > 1 else ""
    return f"{prefix}: {area}{_SETTING_NAMES.get(parts[-1], parts[-1].replace('_', ' '))}"


def scan(project: Project) -> list[MoveItem]:
    """What is on an older model in this repo (and the global settings). Read-only."""
    items: list[MoveItem] = []
    for path in _agent_files(project):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        span = _frontmatter_span(text)
        if span is None:
            continue
        for _, old in _rewrite(text[: span[1]])[1]:
            fam = models.is_older(old) or ""
            items.append(MoveItem(kind="agent", where=path.name, name=path.stem.removeprefix("agent-"), from_=old, to=models.current_id(fam), family=fam))
    for wid, version, path in _workflow_files(project):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for key, old in _rewrite(text)[1]:
            fam = models.is_older(old) or ""
            items.append(MoveItem(
                kind="workflow", where=f"workflow {wid} v{version}: {key.replace('_', ' ')}", name=wid, from_=old,
                to=models.current_id(fam), family=fam,
            ))
    if project.config_path.is_file():
        try:
            text = project.config_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        for key, old in _rewrite(text)[1]:
            fam = models.is_older(old) or ""
            items.append(MoveItem(
                kind="setting", where=f"This repo: {_SETTING_NAMES.get(key, key.replace('_', ' '))}", name=key, from_=old,
                to=models.current_id(fam), family=fam,
            ))
    if project.home is not None:
        data = load_global_settings(project.home).model_dump(mode="json")
        for dotted, key, old in _walk_settings(data):
            fam = models.is_older(old) or ""
            items.append(MoveItem(
                kind="setting", where=_setting_where("All repos", dotted), name=key, from_=old, to=models.current_id(fam), family=fam,
            ))
    return items


def apply(project: Project) -> list[MoveItem]:
    """Change every item `scan` lists (only the model id) and return what changed; a second call returns []."""
    done: list[MoveItem] = []
    pending = scan(project)
    if not pending:
        return done
    for path in _agent_files(project):
        text = path.read_text(encoding="utf-8")
        span = _frontmatter_span(text)
        if span is None:
            continue
        head, found = _rewrite(text[: span[1]])
        if found:
            atomic_write(path, head + text[span[1]:])
    for _, _, path in _workflow_files(project):
        text = path.read_text(encoding="utf-8")
        new, found = _rewrite(text)
        if found:
            atomic_write(path, new)
    if project.config_path.is_file():
        text = project.config_path.read_text(encoding="utf-8")
        new, found = _rewrite(text)
        if found:
            atomic_write(project.config_path, new)
    if project.home is not None:
        current = load_global_settings(project.home)
        data = current.model_dump(mode="json")
        for dotted, _, old in _walk_settings(data):
            _set_path(data, dotted, models.current_id(models.is_older(old) or ""))
        if data != current.model_dump(mode="json"):
            save_global_settings(project.home, GlobalSettings.model_validate(data))
    done = pending
    return done


def preview(project: Project) -> MovePreview:
    items = scan(project)
    return MovePreview(target=target_text(), count=len(items), items=items, summary=summary(items))


def target_text() -> str:
    return " and ".join(models.label_of(models.current_id(f)) for f in models.MOVABLE)


def summary(items: list[MoveItem]) -> str:
    """"3 agents still use <old model>" (the part of the list that is agents), else "2 settings still use <old model>"."""
    if not items:
        return ""
    labels = sorted({models.label_of(i.from_) for i in items})
    what = {"agent": "agent", "workflow": "workflow node", "setting": "setting"}
    kinds = [k for k in what if any(i.kind == k for i in items)]
    parts = []
    for k in kinds:
        n = sum(1 for i in items if i.kind == k)
        parts.append(f"{n} {what[k]}{'' if n == 1 else 's'}")
    verb = "still uses" if len(items) == 1 else "still use"
    return f"{' and '.join(parts) if len(parts) < 3 else ', '.join(parts[:-1]) + ' and ' + parts[-1]} {verb} {' and '.join(labels)}"
