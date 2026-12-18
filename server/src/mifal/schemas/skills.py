"""Schemas: skills."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import Effort, MODEL_PATTERN, REPO_ID_PATTERN


SKILL_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"


SKILL_ICON_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"  # a lucide icon name


SKILL_LABEL_MAX = 20


#: ceiling on a skill's per-turn budget (the runner caps there too)
MAX_SKILL_BUDGET_USD = 5.0


SkillSourceKind = Literal["github", "local", "hub", "builtin"]


SkillDoes = Literal["asks questions", "edits files", "runs scripts", "uses the network", "reads the repo"]


SKILL_DOES: tuple[str, ...] = ("asks questions", "edits files", "runs scripts", "uses the network", "reads the repo")


class SkillVersionView(BaseModel):
    version: int
    pin: str  # the commit sha (github) or the content hash (local)
    imported_at: str
    #: the version chats run (the enable review was saved for it) / the newest or rolled-back-to version
    approved: bool = False
    current: bool = False


class SkillView(BaseModel):
    id: str
    name: str
    source_kind: SkillSourceKind
    #: github: `repo`, `path`, `ref`; local: `path`; built-in: empty
    source: dict[str, str] = Field(default_factory=dict)
    label: str
    icon: str
    purpose: str = ""
    when_to_use: str = ""
    does: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    model: str | None = None
    effort: Effort | None = None
    budget_usd: float = 0.5
    allowed_tools: list[str] = Field(default_factory=list)
    priority: int = 0
    builtin: bool = False
    current_version: int = 0
    pin: str | None = None
    #: on in at least one place (a rule with state on)
    active: bool = False
    #: the enable review: when, and for which version, `allowed_tools` was approved (null = never)
    approved_at: str | None = None
    approved_version: int | None = None
    created_at: str
    updated_at: str


class SkillFile(BaseModel):
    path: str
    size: int


class SkillDetail(SkillView):
    files: list[SkillFile] = Field(default_factory=list)
    skill_md: str = ""
    versions: list[SkillVersionView] = Field(default_factory=list)


class SkillSource(BaseModel):
    """Where to import from. github: a `url`, or `repo` (owner/repo) with `path` and `ref`. local: this machine. hub: skills-hub.ai (the picks are skill slugs)."""

    kind: Literal["github", "local", "hub"]
    url: str | None = Field(None, max_length=500)
    repo: str | None = Field(None, max_length=200)
    path: str = Field("", max_length=500)
    ref: str | None = Field(None, max_length=200)


class SkillCandidate(BaseModel):
    #: github: the skill folder path in the repo; local: the folder relative to the Claude home (`skills/foo`)
    path: str
    name: str
    description: str = ""
    already_imported: str | None = None  # the skill id when this folder was imported before
    origin: str = ""  # local: "user" or the plugin name


class SkillImportPreview(BaseModel):
    candidates: list[SkillCandidate]
    ref: str | None = None
    sha: str | None = None
    notes: list[str] = Field(default_factory=list)


class SkillHubResult(BaseModel):
    slug: str
    name: str
    description: str = ""
    version: str = ""
    author: str = ""
    source_name: str = ""
    installs: int = 0


class SkillHubSearchResponse(BaseModel):
    results: list[SkillHubResult]
    has_more: bool = False


class SkillImportRequest(BaseModel):
    source: SkillSource
    picks: list[str] = Field(min_length=1, max_length=50)


class SkillImportFailure(BaseModel):
    path: str
    error: str


class SkillImportResult(BaseModel):
    imported: list[SkillView] = Field(default_factory=list)
    unchanged: list[SkillView] = Field(default_factory=list)  # same pin as the stored version: nothing to do
    failed: list[SkillImportFailure] = Field(default_factory=list)


class UpdateSkillRequest(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=SKILL_LABEL_MAX)
    icon: str | None = Field(None, max_length=40, pattern=SKILL_ICON_PATTERN)
    purpose: str | None = Field(None, max_length=600)
    when_to_use: str | None = Field(None, max_length=600)
    does: list[SkillDoes] | None = Field(None, max_length=5)
    risks: list[Annotated[str, Field(min_length=1, max_length=160)]] | None = Field(None, max_length=20)
    priority: int | None = Field(None, ge=-1000, le=1000)
    model: str | None = Field(None, pattern=MODEL_PATTERN)
    effort: Effort | None = None
    budget_usd: float | None = Field(None, gt=0, le=MAX_SKILL_BUDGET_USD)
    #: fields explicitly sent as null clear `model` / `effort`
    model_config = ConfigDict(extra="forbid")


class CheckSkillUpdatesRequest(BaseModel):
    """`POST /skills/updates/check`: the skills to check; none = all of them."""

    ids: list[Annotated[str, Field(pattern=SKILL_ID_PATTERN)]] | None = Field(None, max_length=200)
    model_config = ConfigDict(extra="forbid")


class SkillUpdateStatus(BaseModel):
    skill_id: str
    #: unsupported = a built-in skill (nothing to fetch)
    status: Literal["up_to_date", "available", "error", "unsupported"]
    latest_pin: str | None = None
    error: str | None = None


class SkillFileDiff(BaseModel):
    path: str
    status: Literal["added", "removed", "changed"]
    binary: bool = False
    #: the text of the old and the new file (None when added, removed or binary); cut at 200 KB
    old: str | None = None
    new: str | None = None
    truncated: bool = False


class SkillUpdatePreview(BaseModel):
    skill_id: str
    from_version: int
    pin: str  # the source's new pin: send it back to apply exactly this update
    files: list[SkillFileDiff]
    #: the fresh agent summary of the new files; `new_risks` = flags that the current version does not have
    purpose: str = ""
    when_to_use: str = ""
    does: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    new_risks: list[str] = Field(default_factory=list)


class ApplySkillUpdateRequest(BaseModel):
    pin: str = Field(min_length=1, max_length=200)
    model_config = ConfigDict(extra="forbid")


class RollbackSkillRequest(BaseModel):
    version: int = Field(ge=1)
    model_config = ConfigDict(extra="forbid")


class SkillUsageBucket(BaseModel):
    key: str  # a repo id or a chat type
    uses: int
    cost_usd: float


class SkillUsageItem(BaseModel):
    skill_id: str
    label: str
    uses: int = 0
    last_used: str | None = None
    cost_usd: float = 0.0
    #: total cost / uses; None with no uses
    avg_cost_usd: float | None = None
    tokens: int = 0
    by_repo: list[SkillUsageBucket] = Field(default_factory=list)
    by_chat_type: list[SkillUsageBucket] = Field(default_factory=list)


class SkillUsageReport(BaseModel):
    days: int
    since: str
    uses: int = 0
    cost_usd: float = 0.0
    skills: list[SkillUsageItem] = Field(default_factory=list)


SKILL_CHAT_TYPES: tuple[str, ...] = ("run", "ticket", "workflow", "telegram", "followups")


#: the fixed list of extra tools a skill can ask for; ReadRepo = read-only access to the repo; ReadBrain = the repo's brain notes and search
SKILL_EXTRA_TOOLS: tuple[str, ...] = ("WebSearch", "WebFetch", "ReadRepo", "ReadBrain")


SkillScope = Literal["global", "repo", "chat"]


SkillChatType = Literal["run", "ticket", "workflow", "telegram", "followups"]


SkillExtraTool = Literal["WebSearch", "WebFetch", "ReadRepo", "ReadBrain"]


SkillRuleState = Literal["on", "off"]


class SkillRule(BaseModel):
    scope: SkillScope
    repo: str | None = Field(None, pattern=REPO_ID_PATTERN)
    chat_type: SkillChatType | None = None
    state: SkillRuleState
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _shape(self) -> "SkillRule":
        if self.scope == "global" and self.repo:
            raise ValueError("a global rule has no repo")  # a chat type narrows it to that chat type everywhere
        if self.scope == "repo" and (not self.repo or self.chat_type):
            raise ValueError("a repo rule needs a repo and no chat type")
        if self.scope == "chat" and (not self.repo or not self.chat_type):
            raise ValueError("a chat rule needs a repo and a chat type")
        return self


class SkillRuleEntry(SkillRule):
    skill_id: str


class PutSkillRulesRequest(BaseModel):
    rules: list[SkillRule] = Field(max_length=500)
    model_config = ConfigDict(extra="forbid")


class ApproveSkillRequest(BaseModel):
    allowed_tools: list[SkillExtraTool] = Field(max_length=len(SKILL_EXTRA_TOOLS))
    version: int
    model_config = ConfigDict(extra="forbid")


class ActiveSkill(BaseModel):
    skill: SkillView
    rule: SkillRule  # the rule that decided it
