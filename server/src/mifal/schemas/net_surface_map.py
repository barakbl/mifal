"""Surface map models (docs/safety-net.md, "Following a net"): every surface item with what covers it."""

from __future__ import annotations

from pydantic import BaseModel

from .net import SurfaceKind, SurfaceStatus
from .net_loop import Mutant


class SurfaceDetail(BaseModel):
    id: str
    kind: SurfaceKind
    name: str
    area: str
    status: SurfaceStatus
    scenarios: list[str] = []  # the scenario files that tag the item
    reach: list[str] = []  # the code files the loop knows its scenarios reach (from the mutants)
    survivors: list[Mutant] = []  # mutants that lived although a scenario of the item reaches the line


class SurfaceMap(BaseModel):
    items: list[SurfaceDetail] = []
