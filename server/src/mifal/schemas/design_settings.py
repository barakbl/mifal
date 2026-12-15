"""The studio's per-design settings (docs/design-studio.md, "Refine and the automatic review")."""

from __future__ import annotations

from pydantic import BaseModel


class DesignSettings(BaseModel):
    """`GET/PUT .../design/settings`. The review runs by itself after each Apply; Finish never needs it either way."""

    auto_review: bool = True


class DesignSettingsPatch(BaseModel):
    auto_review: bool | None = None
