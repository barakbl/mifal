"""Schemas: the attention list (#238, docs/attention.md)."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from .decisions import PlannerQuestion
from .model_override import ModelEffort

AttentionKind = Literal[
    "question", "environment", "merge_failed", "run_failed", "needs_review", "brain", "prod", "setup", "base_red", "usage_limit",
    "manager", "stub", "web_access", "umbrella_stuck", "umbrella_turn", "brain_recurring", "challenge", "design_check",
    "more_time",  # #1405: a long step asks for more time (the run page or the Attention page answers)
    "challenger_action",  # #1217: the Challenger did something itself; Undo is the action
    "tip_compare",  # #1309: the effort comparison has enough runs in each hard group
    "author_ok",  # #1471: a start label stands on another author's ticket: it waits for the owner's OK
    "lab",  # #1424: an experiment waits for approval, or has a verdict and no decision
    "net_result",  # #1480: the safety net stopped (targets met, no more progress, budget used) or cannot be measured
    "agents_killed",  # #1490: several agents were stopped from outside within 10 seconds: one card for all
]
AttentionAction = Literal[
    "answer", "fix_environment", "retry_merge", "retry_run", "mark_reviewed", "approve_brain", "fix_deploy", "fix_setup",
    "rerun_base",  # base_red: Telegram also offers "Merge anyway"
    "open_board",  # base_red (#383): the ticket "main is red" is on the board
    "check_machine",  # environment (#615): the flaky-test guard tripped; Settings has the doctor
    "wait",
    "more_time",  # more_time (#1405): 1 more hour / 2 more hours / Stop here
    "manager_apply",  # manager (#411): the item's own options are the buttons
    "allow_host",  # web_access (#713): Allow for this run / Always allow / Deny
    "stub_orphaned",  # stub (#651): its waited-on ticket closed without merging; the options are the buttons
    "review_challenge",  # challenge (#1208): a Challenger card waits for the owner
    "undo_challenger_action",  # challenger_action (#1217): the notice carries Undo
    "review_experiment",  # lab (#1424): an experiment waits for approval: opens its approval
    "read_verdict",  # lab (#1424): an experiment ended and waits for a decision: opens its result
    "verify_repo",  # setup (#1488): a part has code but no tests or checks: the button starts a `verify` explore
]


class AttentionOption(BaseModel):
    """One button of a `manager` item: the manager's suggestion (index into its decision's options)."""

    index: int
    label: str
    why: str = ""
    action: str
    recommended: bool = False
    good: list[str] = Field(default_factory=list)  # (#1034) what it gets right, what it costs, what could bite later
    bad: list[str] = Field(default_factory=list)
    ugly: list[str] = Field(default_factory=list)
    draft: str | None = None  # the answer text of an `answer` option: "Write my own" starts from it
    note: str | None = None  # the note of a `send_back` option: the review card's note box starts from it
    unable: str | None = None  # why this option cannot fix the cause (the manager kept it, marked, and does not recommend it)


class AttentionPromotion(BaseModel):
    """`manager` items: the owner picked this action for this kind of problem often enough to offer to make it automatic."""

    action: str
    label: str
    kind: str
    count: int
    text: str


class AttentionChallenger(BaseModel):
    """#1203: what the Inbox needs to draw a Challenger item without a second request (`kind` challenge or challenger_action)."""

    #: `your_call` a proven card, `owner` a card about the owner, `did_not_work` a change to take back, `retired_note` a note it retired, `requests` a look that asks for a web page or budget (#1264)
    look: Literal["your_call", "owner", "did_not_work", "retired_note", "requests", "fact_check_approval"]
    challenge_id: int | None = None
    #: the own-action event of a `retired_note`: what `POST /challenges/actions/{id}/undo` takes
    action_id: int | None = None
    target: str = ""
    title: str = ""  # the card's question, or the retired note's title
    claim: str = ""
    evidence_level: int = 1
    evidence_count: int = 0
    cost_amount: float | None = None
    cost_unit: str = ""
    cases: list[str] = Field(default_factory=list)  # tickets of an owner card's cases ("1102")
    case_count: int = 0  # its cases in the last 30 days
    why: str = ""  # a retired note: the reason
    undo_until: str | None = None  # a retired note: when its notice leaves the Inbox
    request_count: int = 0  # `requests`: how many requests of the card wait for an answer


class AttentionLab(BaseModel):
    """#1424: what the Inbox needs to draw a `lab` item without a Lab request."""

    experiment_id: int
    question: str = ""
    budget_usd: float | None = None
    spent_usd: float = 0.0
    verdict: Literal["clear", "leaning", "no_difference_seen", "worse", "not_proven"] | None = None
    result: dict | None = None
    change: dict | None = None
    min_difference: float | None = None
    #: #1460: the unit and the direction of the main measure ({id, name, unit, direction}); None reads as file match
    measure: dict | None = None


class AttentionItem(BaseModel):
    """One thing that waits for the owner. The shape is shared by the inbox, the tab title and Telegram: keep it stable."""

    #: stable while the cause lasts; a new cause (a new question, a new head) is a new id
    id: str
    kind: AttentionKind
    repo: str
    repo_name: str
    workflow: str | None = None
    issue_number: int | None = None
    title: str = ""
    run_seq: int | None = None
    #: when it started to need the owner (None when unknown)
    since: str | None = None
    summary: str
    action: AttentionAction
    #: the route in the app
    link: str
    #: `manager` items: the buttons, and the problem they belong to
    options: list[AttentionOption] = Field(default_factory=list)
    problem_key: str | None = None
    promotion: AttentionPromotion | None = None
    #: `manager` items: the recommended option's forecast, one line ("Expect within 20 min: the PR's checks start")
    forecast: str | None = None
    #: `manager` items: why the run is stuck (the decision's `cause`), and what the owner usually picks for this kind
    #: (computed from the ledger, only for runs that wait at a review, only with 3 or more earlier items)
    cause: str | None = None
    usual_choice: str | None = None
    #: `manager` items at a "not done" review: the stronger model a send-back to the Coder is preset with (#1066; set only
    #: when it is stronger than the current one; Telegram offers "Send back with Opus")
    coder_model: ModelEffort | None = None
    #: `challenge` and `challenger_action` items (#1203)
    challenger: AttentionChallenger | None = None
    #: `lab` items (#1424)
    lab: AttentionLab | None = None
    #: #1474: the questions a run waits with (a `question` item, and the `manager` item that replaces it); else empty
    questions: list[PlannerQuestion] = Field(default_factory=list)


class AttentionCounts(BaseModel):
    total: int = 0
    by_kind: dict[str, int] = Field(default_factory=dict)
    by_repo: dict[str, int] = Field(default_factory=dict)


class AttentionList(BaseModel):
    items: list[AttentionItem] = Field(default_factory=list)
    counts: AttentionCounts = Field(default_factory=AttentionCounts)
