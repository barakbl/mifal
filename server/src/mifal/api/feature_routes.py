"""mifal's own feature toggles (docs/toggles.md, "mifal's own toggles"): `GET /api/features` and the set / history /
cleanup-ticket / delete / seen routes. The same model as a service's toggles, backed by the home database."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field

from .. import features
from .. import toggles as tg
from ..hub import RepoContext
from ..schemas import CreateIssueRequest
from .deps import get_hub
from .workflow_routes import create_ticket

router = APIRouter(prefix="/api/features")

NameParam = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")]


class FeatureView(tg.ToggleView):
    #: False: the code no longer declares it ("removed from code"); it can be deleted
    declared: bool = True
    #: On for 14 days or more: a cleanup ticket can be opened
    cleanup: bool = False


class FeaturesView(BaseModel):
    toggles: list[FeatureView]
    #: declared toggles created since the Toggles page was last opened
    new: list[str] = []


class SetFeatureRequest(BaseModel):
    state: features.FeatureState | None = None
    description: str | None = Field(default=None, max_length=2000)


class CleanupRequest(BaseModel):
    #: the repo to open the ticket in; default: the registered repo that is mifal's own checkout
    repo: str | None = Field(default=None, max_length=200)


class CleanupTicket(BaseModel):
    number: int
    url: str


def _view(row: features.FeatureRow) -> FeatureView:
    return FeatureView(
        name=row.name, description=row.description, state=row.state, ticket=row.ticket, pr=row.pr,
        created_at=row.created_at, changed_at=row.changed_at, changed_by=row.changed_by,
        declared=row.declared, cleanup=features.cleanup_age_ok(row),
    )


def _publish(request: Request) -> None:
    get_hub(request).bus.features()


def _snapshot(request: Request) -> FeaturesView:
    home = get_hub(request).home
    return FeaturesView(toggles=[_view(r) for r in features.list_features(home)], new=features.new_features(home))


@router.get("")
def list_features(request: Request) -> FeaturesView:
    return _snapshot(request)


# `seen` is registered before `{name}` so it wins; a toggle can't be addressed by that name.
@router.post("/seen")
def mark_seen(request: Request) -> FeaturesView:
    """The Toggles page was opened: nothing is new any more."""
    features.mark_seen(get_hub(request).home)
    _publish(request)
    return _snapshot(request)


@router.put("/{name}")
def set_feature(name: NameParam, body: SetFeatureRequest, request: Request) -> FeatureView:
    if body.state is None and body.description is None:
        raise HTTPException(422, "give a state or a description")
    try:
        row = features.set_feature(get_hub(request).home, name, body.state, body.description)
    except features.FeatureNotFound as exc:
        raise HTTPException(404, f"no toggle {name!r}") from exc
    _publish(request)
    return _view(row)


@router.get("/{name}/history")
def feature_history(name: NameParam, request: Request) -> list[tg.HistoryEntry]:
    try:
        rows = features.history(get_hub(request).home, name)
    except features.FeatureNotFound as exc:
        raise HTTPException(404, f"no toggle {name!r}") from exc
    return [
        tg.HistoryEntry(at=r.at, by=r.by, from_state=r.from_state, to_state=r.to_state, description=r.description)  # type: ignore[arg-type]
        for r in rows
    ]


@router.delete("/{name}", status_code=204)
def delete_feature(name: NameParam, request: Request) -> None:
    """Only a toggle the code no longer declares."""
    try:
        features.delete_feature(get_hub(request).home, name)
    except features.FeatureNotFound as exc:
        raise HTTPException(404, f"no toggle {name!r}") from exc
    except features.FeatureDeclared as exc:
        raise HTTPException(409, str(exc)) from exc
    _publish(request)


def _own_repo(request: Request, repo: str | None) -> RepoContext:
    hub = get_hub(request)
    if repo:
        return hub.get(repo)
    checkout = Path(features.__file__).resolve().parents[3]
    for ctx in hub.contexts():
        if ctx.project.root.resolve() == checkout:
            return ctx
    raise HTTPException(409, "mifal's own repo is not registered; register it or pass `repo`")


@router.post("/{name}/cleanup-ticket")
async def cleanup_ticket(name: NameParam, request: Request, body: CleanupRequest | None = None) -> CleanupTicket:
    """Opens the issue that removes a toggle (and its old code path) once it has been On for 14 days."""
    try:
        row = features.get_feature(get_hub(request).home, name)
    except features.FeatureNotFound as exc:
        raise HTTPException(404, f"no toggle {name!r}") from exc
    if not features.cleanup_age_ok(row):
        raise HTTPException(409, f"a cleanup ticket needs the toggle On for {tg.CLEANUP_AFTER_DAYS} days or more")
    ctx = _own_repo(request, body.repo if body else None)
    title, text = tg.cleanup_ticket_text(_view(row))
    created = await create_ticket(ctx, CreateIssueRequest(title=title, body=text))
    return CleanupTicket(number=created.number, url=created.url)
