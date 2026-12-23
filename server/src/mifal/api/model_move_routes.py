"""Move what a person still has on an older Claude model to the newest (issue #1349). The preview is read-only; the
POST changes only the model id, and a second POST changes nothing."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request

from .. import model_move
from ..model_move import MovePreview
from .deps import ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


@router.get("/models/move")
async def get_move(request: Request) -> MovePreview:
    """What still uses an older model: the files and settings the button would change."""
    return await asyncio.to_thread(model_move.preview, ctx_of(request).project)


@router.post("/models/move")
async def post_move(request: Request) -> MovePreview:
    """Change the model line of everything the preview lists. The answer lists what changed (`items`); a second call finds none."""
    project = ctx_of(request).project

    def work() -> MovePreview:
        changed = model_move.apply(project)
        return MovePreview(target=model_move.target_text(), count=len(changed), items=changed, summary=model_move.summary(changed))

    return await asyncio.to_thread(work)
