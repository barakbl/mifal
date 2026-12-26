"""Schemas: prod."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from .chat import DraftChatMessage
from .common import ENV_NAME_PATTERN, ProdVerifyMode
from .runs import PrRef
from .sandbox import SandboxView


PROD_SHA_PATTERN = r"^[0-9a-f]{7,40}$"


PROD_RELEASE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"


class ProdConfig(BaseModel):
    """`.mifal/prod/prod.yaml`."""

    model_config = ConfigDict(extra="ignore")
    url: str = ""
    toggles_base: str = ""
    admin_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    smoke_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    deploy_timeout_s: int = Field(default=600, ge=1, le=7200)
    logs: str | None = None  # optional command that prints recent production logs
    #: no longer read after #636 (sandboxes live in `.mifal/sandbox/<name>/`); kept so the migration can read them
    sandbox_start: str | None = None
    sandbox_url: str | None = None  # default `http://127.0.0.1:<port>`
    sandbox_ready_timeout_s: int = Field(default=60, ge=1, le=900)


class ProdResult(BaseModel):
    """The one JSON object `deploy.sh` prints on stdout."""

    model_config = ConfigDict(extra="ignore")
    status: Literal["ok", "failed"]
    release: str = ""
    url: str = ""
    db_revision: str = ""
    summary: str = ""
    logs_hint: str | None = None


class ProdRelease(BaseModel):
    """One entry of the per-repo release log (`.mifal/runtime/prod/releases.json`)."""

    at: str
    action: Literal["deploy", "rollback", "restore", "dry_run", "toggle"]
    release: str
    sha: str | None = None
    db_revision: str = ""
    result: Literal["ok", "failed"]
    summary: str = ""
    ticket: str | None = None
    run: int | None = None
    #: the sandbox the commit went through first and how it ended (passed | without_sandbox | deployed_anyway)
    sandbox: str | None = None
    sandbox_result: str | None = None


TogglesSetupStateName = Literal["not_set_up", "ticket_open", "waiting_deploy", "cannot_connect", "connected"]


class TogglesSetupTicket(BaseModel):
    """The setup ticket of the Feature toggles card (issue #180)."""

    number: int
    url: str = ""
    state: Literal["open", "closed"] = "open"
    run_status: str | None = None
    run_current: list[str] = Field(default_factory=list)
    pr: PrRef | None = None


class TogglesSetupView(BaseModel):
    """`GET /prod/toggles-setup`: worked out from what mifal can see each time. Never carries a token value."""

    state: TogglesSetupStateName
    stack: Literal["fastapi-sqlalchemy", "other"] = "other"
    ticket: TogglesSetupTicket | None = None
    reason: str = ""
    hint: str = ""
    toggle_count: int | None = None
    admin_env: str = ""
    smoke_env: str = ""
    #: the variables to set in prod's environment, and what each one is
    prod_env_names: list[str] = Field(default_factory=list)
    checked_at: str | None = None


class SmokeLastRun(BaseModel):
    """The newest smoke result of the Smoke tests card: a verify run's smoke step, or a manual run."""

    id: str  # "181/3" for a verify run (ticket/seq), the timestamp id of a manual run
    source: Literal["verify", "manual"]
    at: str
    ok: bool
    passed: int = 0
    failed: int = 0
    total: int = 0
    ticket: str | None = None
    seq: int | None = None
    step: str | None = None


class SmokeRunning(BaseModel):
    id: str
    started_at: str


class SmokeCardView(BaseModel):
    """`GET /prod/smoke`: read from the default branch every time (issue #181, docs/smoke.md "Getting a suite")."""

    state: Literal["none", "suite", "invalid"]
    ref: str = ""
    checks: int = 0
    flows: int = 0
    tickets: int = 0
    error: str = ""
    prod_url_set: bool = False
    prod_configured: bool = False
    setup_ticket: TogglesSetupTicket | None = None
    running: SmokeRunning | None = None
    last_run: SmokeLastRun | None = None
    #: why "Run smoke now" is refused at the moment (a deploy, or an open verify run); None when it is not
    blocked_reason: Literal["deploying", "verify_open"] | None = None


class SmokeRunView(BaseModel):
    """`GET /prod/smoke/runs/{id}` (a manual run) and the answer of `POST /prod/smoke/run`."""

    id: str
    state: Literal["running", "done", "error", "interrupted"]
    started_at: str
    finished_at: str | None = None
    error: str = ""
    report: dict[str, Any] | None = None  # the SmokeReport (smoke.json)


class TogglesSetupRevealRequest(BaseModel):
    which: Literal["admin", "smoke"]


class TogglesSetupReveal(BaseModel):
    """The one copy action: a token value, no-store."""

    name: str
    value: str


class ProdStatus(BaseModel):
    prod: Literal["none", "configured"]
    #: why `prod` is "none" / what is wrong with the setup
    problems: list[str] = Field(default_factory=list)
    url: str | None = None
    setup_steps: list[str] = Field(default_factory=list)
    current: ProdResult | None = None
    history: list[ProdRelease] = Field(default_factory=list)


class ProdSetupItem(BaseModel):
    """One production setting the wizard found a need for, with how to set it up."""

    key: str = Field(max_length=64)
    label: str = Field(max_length=200)
    why: str = Field("", max_length=1000)
    how_to: str = Field("", max_length=4000)
    status: Literal["needed", "answered", "skipped"] = "needed"


class ProdSetupSettings(BaseModel):
    """The proposed production settings: the `prod.yaml` fields plus env var NAMES (never values)."""

    model_config = ConfigDict(extra="ignore")
    url: str = Field("", max_length=500)
    toggles_base: str = Field("", max_length=500)
    admin_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    smoke_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    deploy_timeout_s: int = Field(default=600, ge=1, le=7200)
    logs: str | None = Field(default=None, max_length=1000)
    env_names: list[Annotated[str, Field(pattern=ENV_NAME_PATTERN)]] = Field(default_factory=list, max_length=50)
    write_deploy_script: bool = True  # copy deploy.sh.example when there is no deploy.sh


class ProdSetupChatRequest(BaseModel):
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    settings: ProdSetupSettings = Field(default_factory=ProdSetupSettings)


class ProdSetupChatResponse(BaseModel):
    reply: str
    items: list[ProdSetupItem] = Field(default_factory=list)
    settings: ProdSetupSettings = Field(default_factory=ProdSetupSettings)
    ready: bool = False  # the agent has what it needs: show the summary


class ProdSetupApplyRequest(BaseModel):
    settings: ProdSetupSettings
    overwrite: bool = False  # replace the values of an existing prod.yaml


class ProdSetupApplyResult(BaseModel):
    written: list[str] = Field(default_factory=list)
    env_allow: list[str] = Field(default_factory=list)


class ProdDryRunRequest(BaseModel):
    sha: str = Field(..., pattern=PROD_SHA_PATTERN)


class ProdRestoreRequest(BaseModel):
    release: str = Field(..., pattern=PROD_RELEASE_PATTERN)
    confirm: str  # must equal `release`


class ProdActionResult(BaseModel):
    result: ProdResult
    entry: ProdRelease


class ProdVerifyModeBody(BaseModel):
    """`PUT /workflows/{id}/prod-verify`: the board's Prod verify autonomy."""

    mode: ProdVerifyMode


class ProdVerifySettings(BaseModel):
    mode: ProdVerifyMode = "off"
    #: the workflow has a Prod verify node, and the repo has `.mifal/prod/`
    available: bool = False
    paused: bool = False


# -- Deploy manager (docs/prod.md "Deploy manager") ---------------------------------------------


class DeployCommit(BaseModel):
    """One of the latest commits on the default branch."""

    sha: str
    subject: str
    at: str = ""
    ticket: int | None = None
    pr: int | None = None
    in_prod: bool = False
    verified: bool = False


class DeployTicket(BaseModel):
    number: int
    title: str = ""
    sha: str = ""
    umbrella: bool = False
    parent: int | None = None
    toggle_names: list[str] = Field(default_factory=list)


class DeployToggle(BaseModel):
    name: str
    state: str
    ticket: int | None = None
    in_release: bool = False


class DeployWarning(BaseModel):
    kind: Literal["unverified", "partial_umbrella", "toggle_on", "high_risk", "not_newer", "toggles_unavailable"]
    text: str


DeployRiskLevel = Literal["low", "medium", "high"]


class DeployRisk(BaseModel):
    """Why one commit is risky, and (when there is one) how to lower the risk."""

    sha: str
    why: str
    mitigation: str = ""
    level: DeployRiskLevel = "medium"
    source: Literal["rule", "run", "agent"] = "rule"


class DeploySummary(BaseModel):
    features: list[str] = Field(default_factory=list)
    fixes: list[str] = Field(default_factory=list)


class DeployedCommit(BaseModel):
    """A commit that was deployed (a row of the `deployments` table): history, never selectable."""

    sha: str
    subject: str = ""
    at: str = ""
    source: Literal["baseline", "deploy", "rollback", "external", "manual"] = "deploy"
    release: str = ""
    job: str = ""
    commits: int = 0  # how many commits that deployment shipped


class DeployLostCommit(BaseModel):
    sha: str
    subject: str = ""


class DeployLiveCheck(BaseModel):
    """How the commit relates to what is live (docs/prod.md, "Never older over newer"): both commits and what would be lost."""

    relation: Literal["newer", "contained", "diverged", "unknown"] = "unknown"
    live_sha: str | None = None
    live_release: str = ""
    reason: str = ""
    #: live commits the picked commit does not contain (newest first)
    lost: list[DeployLostCommit] = Field(default_factory=list)


class DeployRelease(BaseModel):
    """What shipping one commit puts in prod (everything on the default branch after what is live, up to it)."""

    commit: DeployCommit
    commits: list[DeployCommit] = Field(default_factory=list)
    tickets: list[DeployTicket] = Field(default_factory=list)
    toggles: list[DeployToggle] = Field(default_factory=list)
    toggles_available: bool = False
    warnings: list[DeployWarning] = Field(default_factory=list)
    verified: bool = False
    last_deployed: DeployedCommit | None = None
    summary: DeploySummary = Field(default_factory=DeploySummary)
    risks: list[DeployRisk] = Field(default_factory=list)
    overall_risk: DeployRiskLevel = "low"
    live_check: DeployLiveCheck = Field(default_factory=DeployLiveCheck)


class DeployJob(BaseModel):
    """A verify or deploy started from the Deploy manager (`.mifal/runtime/deploy-manager/<id>/`)."""

    id: str
    kind: Literal["verify", "deploy"]
    state: Literal["running", "passed", "failed", "interrupted"]
    phase: str = ""  # what it is doing now: waiting | sandbox | smoke | deploy | post_smoke
    sandbox_name: str = ""  # a verify: the sandbox it ran in
    sha: str
    started_at: str
    finished_at: str | None = None
    summary: str = ""
    log: str = ""
    smoke: dict[str, Any] | None = None  # the smoke report (verify, or after the deploy)
    smoke_ok: bool | None = None
    release: str = ""
    rollback_suggested: bool = False
    rollback_to: str | None = None
    rolled_back: bool = False


class DeployManagerView(BaseModel):
    configured: bool
    problems: list[str] = Field(default_factory=list)
    settings_link: str = ""
    sandbox_configured: bool = False  # at least one sandbox exists
    sandboxes: list[SandboxView] = Field(default_factory=list)
    default_sandbox: str = ""
    deploys_paused: bool = False
    base: str = ""
    in_prod_sha: str | None = None
    #: the last deployed commit (history only) and the deployments before it, newest first
    last_deployed: DeployedCommit | None = None
    deployments: list[DeployedCommit] = Field(default_factory=list)
    #: the commits newer than `last_deployed`, newest first: the only ones that can be picked
    commits: list[DeployCommit] = Field(default_factory=list)
    more: bool = False  # older pending commits exist that are not listed (more than the list limit)
    job: DeployJob | None = None  # the running job, else the latest one
    locked: bool = False  # a verify/deploy/prod action is running: nothing else can start


class DeployStartRequest(BaseModel):
    sha: str = Field(pattern=PROD_SHA_PATTERN)
    #: commits the person switched off on the deployment page (kept with the deployment; the range is still shipped)
    exclude: list[Annotated[str, Field(pattern=PROD_SHA_PATTERN)]] = Field(default_factory=list, max_length=200)
    #: a deploy of a commit that was not verified needs the person to type "yes"
    confirm: str = Field("", max_length=50)
    #: the live version is unknown or on another line of history: a second "yes", apart from the sandbox warning's
    confirm_live: str = Field("", max_length=50)
    #: a verify: the sandbox to use ("" = the default one)
    sandbox: str = Field("", max_length=40)


DeployAgentTask = Literal["summary", "risk", "diff", "rollback", "monitor"]


class DeployAgentRequest(BaseModel):
    sha: str = Field(pattern=PROD_SHA_PATTERN)
    task: DeployAgentTask
    exclude: list[Annotated[str, Field(pattern=PROD_SHA_PATTERN)]] = Field(default_factory=list, max_length=200)


class DeployFile(BaseModel):
    path: str
    added: int = 0
    deleted: int = 0


class DeployAgentResult(BaseModel):
    """The deployment-agent's answer to one task. Only the fields of that task are filled."""

    task: DeployAgentTask
    reply: str = ""
    summary: DeploySummary | None = None
    risks: list[DeployRisk] = Field(default_factory=list)
    overall_risk: DeployRiskLevel | None = None
    rollback_gaps: list[str] = Field(default_factory=list)
    monitor: list[str] = Field(default_factory=list)
    files: list[DeployFile] = Field(default_factory=list)
    patch: str = ""
    truncated: bool = False


class DeployChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class DeployChatRequest(BaseModel):
    sha: str = Field(pattern=PROD_SHA_PATTERN)
    messages: list[DeployChatMessage] = Field(min_length=1, max_length=30)
    exclude: list[Annotated[str, Field(pattern=PROD_SHA_PATTERN)]] = Field(default_factory=list, max_length=200)


class DeployChatResponse(BaseModel):
    reply: str


class DeployRollbackRequest(BaseModel):
    job: str
    confirm: str
