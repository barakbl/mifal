"""Write items of the old Knowledge inbox (`.mifal/knowledge/items/`) the way the removed store did."""

from __future__ import annotations

import json

from mifal.config import Project


def write_item(
    project: Project, item_id: str, title: str, body: str, *, status: str = "pending", destination: str = "memory",
) -> None:
    folder = project.mifal_dir / "knowledge" / "items"
    folder.mkdir(parents=True, exist_ok=True)
    data = {
        "schema_version": 1, "id": item_id, "kind": "learning", "title": title, "body_md": body,
        "suggested_destination": destination, "destination": destination, "section": None, "memory_type": "project",
        "name": "x", "description": "", "status": status, "created_at": "2026-11-22T10:00:00+00:00",
    }
    (folder / f"{item_id}.json").write_text(json.dumps(data), encoding="utf-8")
