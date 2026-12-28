"""Safety net models (docs/safety-net.md): the `net:` config block, the survey and the net view."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SurfaceKind = Literal["http_route", "cli_command", "web_page", "web_action", "tui_key", "file_or_db_write", "outside_call"]
SurfaceStatus = Literal["covered", "weak", "missing"]
NetScope = Literal["repo", "paths", "area"]
NetState = Literal["surveying", "ready", "failed", "approved", "closed"]
ServiceStrategy = Literal["repo_fake_mode", "record_replay_proxy", "hand_written_fake"]


class NetTargets(BaseModel):
    surface: float = Field(100, ge=0, le=100)
    reach: float = Field(90, ge=0, le=100)
    mutation: float = Field(80, ge=0, le=100)


class NetConfig(BaseModel):
    """The `net:` block of `.mifal/config.yaml` (R40); every key is optional."""

    model_config = ConfigDict(extra="ignore")

    folder: str = "e2e/net"
    targets: NetTargets = NetTargets()
    plateau_rounds: int = Field(2, ge=1, le=20)
    plateau_gain: float = Field(1.0, ge=0, le=100)
    budget_usd: float = Field(50.0, gt=0)
    cap: int = Field(3, ge=1, le=64)
    harness_command: str = "npx playwright test"
    allowed_differences: list[str] = []


class SurfaceItem(BaseModel):
    id: str
    kind: SurfaceKind
    name: str
    area: str = ""
    status: SurfaceStatus = "missing"


class OutsideService(BaseModel):
    name: str
    strategy: ServiceStrategy


class HarnessPlan(BaseModel):
    action: Literal["reuse", "build"]
    folder: str
    note: str = ""


class LanguageGauges(BaseModel):
    language: str
    reach_available: bool
    mutation_available: bool
    tool: str = ""


class Survey(BaseModel):
    summary: str = ""
    languages: list[LanguageGauges] = []
    surfaces: list[SurfaceItem] = []
    counts: dict[str, int] = {}
    outside_services: list[OutsideService] = []
    harness: HarnessPlan | None = None
    targets: NetTargets = NetTargets()
    plateau_rounds: int = 2
    budget_usd: float = 50.0
    allowed_differences: list[str] = []
    reason: str = ""


class NetView(BaseModel):
    issue: int
    state: NetState
    scope: NetScope
    paths: list[str] = []
    area: str = ""
    harness_issue: int | None = None
    survey: Survey | None = None
    #: "Check new routes in": folders the Safety net check judges new surfaces in; empty = the whole repo
    check_folders: list[str] = []


class StartNetRequest(BaseModel):
    scope: NetScope
    paths: list[str] = []
    area: str = ""
    #: an existing issue that becomes the umbrella (the `safety-net` label, a board move); None opens a new one
    issue: int | None = Field(None, ge=1)


class ApproveNetRequest(BaseModel):
    targets: NetTargets | None = None
    plateau_rounds: int | None = Field(None, ge=1, le=20)
    budget_usd: float | None = Field(None, gt=0)
    allowed_differences: list[str] | None = None
    check_folders: list[str] | None = None


class NetSettingsRequest(BaseModel):
    check_folders: list[str]
