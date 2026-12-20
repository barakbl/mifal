"""#1206: who is acting. An entry point (the web route, a control request, the manager, the inspector, the sync pass, the
stacker) says `with acting(kind, actor): ...`; the engine stamps `started_by` / `cancelled_by` on the run record from it.
Nothing set means the field stays empty: the record never guesses."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, NamedTuple, get_args

from ..schemas.run_origin import ActorAction, ActorKind, RunActor


class Origin(NamedTuple):
    kind: ActorKind
    actor: str
    action: ActorAction | None = None  # None: the engine method knows the action (retry, resume, cancel, ...)


ORIGIN: ContextVar[Origin | None] = ContextVar("run_origin", default=None)


@contextmanager
def acting(kind: ActorKind, actor: str, action: ActorAction | None = None) -> Iterator[None]:
    token = ORIGIN.set(Origin(kind, actor, action))
    try:
        yield
    finally:
        ORIGIN.reset(token)


def actor_for(default_action: ActorAction) -> RunActor | None:
    """The actor of the running context, with `default_action` unless the entry point named the action; None when no
    entry point said who is acting."""
    origin = ORIGIN.get()
    if origin is None:
        return None
    return RunActor(kind=origin.kind, actor=origin.actor, action=origin.action or default_action)


def with_origin(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """`payload` for a control request file with the running origin in it (an engine in another process takes the
    request and acts as it); unchanged when no entry point said who is acting."""
    current = ORIGIN.get()
    if current is None:
        return payload
    mark = {"kind": current.kind, "actor": current.actor, **({"action": current.action} if current.action else {})}
    return {**(payload or {}), "origin": mark}


@contextmanager
def acting_from_payload(payload: Any) -> Iterator[None]:
    """The origin a request carried (`as_payload`); an unreadable one is ignored."""
    data = (payload or {}).get("origin") if isinstance(payload, dict) else None
    if (
        isinstance(data, dict) and data.get("kind") in get_args(ActorKind) and isinstance(data.get("actor"), str)
        and data.get("action") in (None, *get_args(ActorAction))
    ):
        with acting(data["kind"], data["actor"], data.get("action")):
            yield
    else:
        yield
