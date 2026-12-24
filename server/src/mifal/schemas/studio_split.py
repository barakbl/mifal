"""Schemas: the split of a design into dev tickets (screens, flows, proposal, finish)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .spec import Requirement
from .studio_finish import FinishPr, Restated


class SplitScreen(BaseModel):
    screen: str = Field(max_length=200)
    state: str = Field("", max_length=200)


FlowKind = Literal["navigate", "open", "back", "queue"]


class FlowEnd(BaseModel):
    #: the name of a screen of the brief (the demo's own slug when the brief has no such screen); "" = any screen
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)


class FlowElement(BaseModel):
    selector: str = Field("", max_length=300)
    label: str = Field("", max_length=200)


class FlowFrom(FlowEnd):
    element: FlowElement = Field(default_factory=FlowElement)


class Flow(BaseModel):
    """One transition of the demo (`flows.json`): clicking `from.element` on `from` leads to `to`."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(min_length=1, max_length=32)
    from_: FlowFrom = Field(alias="from")
    to: FlowEnd
    kind: FlowKind = "navigate"
    #: the scan could not be sure (no browser walk, an unknown screen, a global element): the owner confirms it
    ambiguous: bool = False
    note: str = Field("", max_length=300)


class SplitDraft(BaseModel):
    """One proposed ticket. The editor edits `title` and `body`; the server builds the first body from the brief."""

    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=60000)
    #: the keys of the drafts that must finish first
    blocked_by: list[str] = Field(default_factory=list, max_length=20)
    #: the screens and states it covers (for the screenshot list of the body). The one-ticket fallback lists every
    #: screen x state of the brief, so the cap is generous (a 45-state brief failed Finish with a 500 at 30)
    screens: list[SplitScreen] = Field(default_factory=list, max_length=200)
    #: the repo's default development workflow, until the person picks another
    workflow: str | None = None
    start: bool = False
    #: the ids of the transitions of `flows.json` this ticket wires (every transition belongs to exactly one ticket)
    flows: list[str] = Field(default_factory=list, max_length=200)
    #: the ids of the requirements of `spec.json` this ticket owns (every requirement belongs to exactly one ticket)
    requirements: list[str] = Field(default_factory=list, max_length=1000)
    #: owns requirements but no screen (a store, a runner, an agent, an API): the screen and layout checks skip it
    backend: bool = False


class NotRequirement(BaseModel):
    """#1303: a line of the brief the split marked "not a requirement", with its reason. The owner sees it in the Finish
    dialog and can undo it (put `id` back into the `requirements` of the ticket `owner`)."""

    id: str
    text: str = ""
    reason: str = ""
    #: the key of the ticket that would own it again
    owner: str = ""


class SplitProposal(BaseModel):
    """`POST /issues/{n}/design/split/propose`: the tickets mifal proposes from the brief and the demo."""

    tickets: list[SplitDraft]
    umbrella_title: str = ""
    #: `docs/design/<issue>-<slug>/`
    design_path: str
    has_ui: bool = True
    #: the files the docs PR would add (relative to `design_path`)
    files: list[str] = Field(default_factory=list)
    #: the proposal is the deterministic one-ticket fallback (the agent failed or the budget is used up)
    fallback: bool = False
    paused: bool = False
    workflows: list[str] = Field(default_factory=list)
    default_workflow: str | None = None
    #: the workflows among `workflows` whose active version has no Spec review (#940)
    no_spec_review: list[str] = Field(default_factory=list)
    #: the flow map of the demo (empty for a design of one screen) and why it may be incomplete
    flows: list[Flow] = Field(default_factory=list)
    flows_note: str = ""
    #: every item of the brief as a requirement (`spec.json`), each owned by one ticket (`SplitDraft.requirements`)
    requirements: list[Requirement] = Field(default_factory=list)
    #: #1303: screen -> what its Layout leaves out or gets wrong against the facts of the demo (`layout.json`); Finish refuses
    #: while one is open, unless the owner writes a reason for the screen
    layout_problems: dict[str, list[str]] = Field(default_factory=dict)
    #: lines of the brief the split marked "not a requirement" (#1303): shown with their reason; undo = own it again
    not_requirements: list[NotRequirement] = Field(default_factory=list)
    #: what the owner should look at ("R7 has no clear owner", an oversize ticket, a line marked not a requirement)
    warnings: list[str] = Field(default_factory=list)
    #: #1416: what mifal repaired by itself and layout checks that never block ("3 joined states split", "2 states had no
    #: ticket: added to T5"); shown folded
    notes: list[str] = Field(default_factory=list)
    #: #1416: a hash of the brief and the review's changes when the list was started: Finish refuses the list once they differ
    fingerprint: str = ""
    #: criteria that restate a finding the design review decided (#1155): Finish refuses while one is open
    restated: list[Restated] = Field(default_factory=list)
    #: the option and version the proposal was made for (set when it is saved as `split.json`)
    option: str = ""
    version: str | None = None


class FinishTicket(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=60000)
    blocked_by: list[str] = Field(default_factory=list, max_length=20)
    workflow: str | None = None
    start: bool = False
    flows: list[str] = Field(default_factory=list, max_length=200)
    requirements: list[str] = Field(default_factory=list, max_length=1000)
    backend: bool = False


class FinishRequest(BaseModel):
    option: str = Field("a", max_length=32)
    #: the version the person looked at; refused (`not_latest`) when a newer one exists
    version: str | None = Field(None, max_length=8)
    tickets: list[FinishTicket] = Field(min_length=1, max_length=20)  # = design_finish.MAX_TICKETS
    umbrella_title: str | None = Field(None, max_length=200)
    #: open the docs PR (the no-UI path offers it: the brief is kept only when asked)
    docs_pr: bool = True
    #: screen name -> why its Layout may differ from what the demo shows (#1303); the check passes for that screen
    layout_overrides: dict[str, str] = Field(default_factory=dict, max_length=200)
    #: `SplitProposal.fingerprint` of the list on screen; a different one now = the design changed after the list was made
    fingerprint: str | None = Field(None, max_length=128)


class FinishResultItem(BaseModel):
    key: str
    number: int | None = None
    url: str = ""
    started: bool = False
    error: str | None = None
    warning: str | None = None


class FinishResult(BaseModel):
    pr: FinishPr | None = None
    items: list[FinishResultItem] = Field(default_factory=list)
    umbrella: FinishPr | None = None
    umbrella_error: str | None = None
    notes_written: int = 0
    #: the design run ended (every ticket exists and the PR, when asked for, is open)
    closed: bool = False
    errors: list[str] = Field(default_factory=list)


BlockerKind = Literal["split", "state", "flow", "owner", "scope", "criteria", "layout", "facts", "restated", "screenshots"]


class SplitBlocker(BaseModel):
    """One thing that stops Finish, as `POST /issues/{n}/design/split/check` lists it. `suggest` is the key of the ticket the
    requirement should go to (mifal's own advice where there is one clear answer), else empty."""

    kind: BlockerKind
    message: str
    ticket: str = ""
    requirement: str = ""
    flow: str = ""
    screen: str = ""
    criterion: str = ""
    suggest: str = ""


class SplitCheck(BaseModel):
    """What Finish would refuse for these tickets, without running it (read only)."""

    stale: bool = False
    blockers: list[SplitBlocker] = Field(default_factory=list)
    restated: list[Restated] = Field(default_factory=list)
