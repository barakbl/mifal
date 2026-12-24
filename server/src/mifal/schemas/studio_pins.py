"""Schemas: the changes list of a design run (pins), the chat and the apply requests."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import FindingSeverity
from .studio import BringFrom

#: The changes list (#610): `proposed` nobody decided yet; `approved` goes into the next Apply (the only status that
#: does); `applied` a version made it; `rejected` turned down with a reason (written into the brief as `Decided:`);
#: `carried` not now: it goes into the dev tickets (not rejected: the dev reviewers may raise it)
PinStatus = Literal["proposed", "approved", "applied", "rejected", "carried"]
#: who raised it: `you` (Request change / pin), `chat` (a suggestion you added), `ui` / `ux` (review findings), `brief` (a brief edit), `tester` (a loaded review)
PinSource = Literal["you", "chat", "ui", "ux", "brief", "tester"]


class Pin(BaseModel):
    """One item of the changes list (`Change` in the docs): a request change, a chat suggestion, a review finding."""

    id: str
    #: a CSS selector of the tiny subset the pin script writes (`#id`, `tag.class`, `tag:nth-of-type(n)`, joined by ` > `)
    selector: str = "body"
    #: where inside the target's box (0..1)
    rx: float = Field(0.5, ge=0, le=1)
    ry: float = Field(0.5, ge=0, le=1)
    #: the full text (never cut)
    text: str = ""
    status: PinStatus = "approved"
    #: why it was rejected / carried, or "raised again after v2"
    reason: str = ""
    created_at: str = ""
    source: PinSource = "you"
    severity: FindingSeverity | None = None
    #: where the change is about (a finding names them; "" for a pin on the page)
    screen: str = ""
    state: str = ""
    #: an open change whose `screen` matches no screen of the brief (or two): computed when the list is read, never stored
    screen_unknown: bool = False
    viewport: str = ""
    theme: str = ""
    #: the review (`r1`) a finding came from, and what the reviewer suggested
    review: str | None = None
    fix: str = ""
    #: the version it was raised on, and the one that applied it
    version: str = ""
    applied_in: str | None = None
    #: the designer said it applied the change but mifal could not verify it in an after-shot (`reason` says why)
    unverified: bool = False
    #: how many times a later review raised the same thing again (the merge step), and their wording
    bumps: int = 0
    notes: list[str] = Field(default_factory=list)
    bring_from: BringFrom | None = None


class SuggestionRef(BaseModel):
    message: str = Field(min_length=1, max_length=20)
    index: int = Field(ge=0, le=20)


class AddPinRequest(BaseModel):
    #: empty only for a chat suggestion that points at no element (it gets no marker on the demo)
    selector: str = Field("", max_length=300)
    rx: float = Field(0.5, ge=0, le=1)
    ry: float = Field(0.5, ge=0, le=1)
    text: str = Field("", max_length=1000)
    bring_from: BringFrom | None = None
    #: where it is about; `chat` makes a `proposed` item from a chat suggestion (the click on Add to changes)
    source: Literal["you", "chat"] = "you"
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)
    #: `iphone-closed` / `iphone-open` (#1377): the sizes of a foldable iPhone, picked in the focus view
    viewport: Literal["", "360", "iphone-closed", "iphone-open", "desktop"] = ""
    #: the chat message and suggestion this item came from: a suggestion is added once
    from_suggestion: SuggestionRef | None = None


class PatchPinRequest(BaseModel):
    #: `proposed` holds a change back from Apply, `approved` puts it in (a rejection is a decision, with a reason)
    status: Literal["approved", "proposed"] | None = None
    text: str | None = Field(None, max_length=1000)
    #: the screen of the change, chosen from the brief's own names (the way out of "Not on a known screen")
    screen: str | None = Field(None, max_length=200)


class ChatElement(BaseModel):
    """The element the person asked about in the focus view (selector, text and label, where, how it looked)."""

    selector: str = Field(min_length=1, max_length=300)
    text: str = Field("", max_length=200)
    label: str = Field("", max_length=80)
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)
    viewport: Literal["360", "iphone-closed", "iphone-open", "desktop"] = "desktop"
    theme: Literal["light", "dark"] = "light"


class ChatSuggestion(BaseModel):
    """A change the chat agent proposes: shown as one editable line with "Add to changes"; nothing is added without the click."""

    text: str = Field(max_length=1000)
    screen: str = ""
    state: str = ""
    selector: str | None = None
    #: the id of the item the click made (None: not added yet)
    added: str | None = None


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    at: str = ""
    #: the version that applied this message
    applied_in: str | None = None
    bring_from: BringFrom | None = None
    element: ChatElement | None = None
    suggestions: list[ChatSuggestion] = Field(default_factory=list)


class SendChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    bring_from: BringFrom | None = None
    element: ChatElement | None = None


class ChatState(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)
    #: the budget ran out: the message is kept, the reply was skipped
    paused: bool = False


class ApplyRequest(BaseModel):
    #: the version the changes are for: it must be the latest (otherwise the page is out of date)
    version: str = Field(pattern=r"^v[1-9][0-9]{0,3}$")
    note: str = Field("", max_length=2000)
    #: approved screens the person agreed to reopen so that changes about them can be applied (#1412)
    reopen: list[str] = Field(default_factory=list, max_length=200)


class RestoreRequest(BaseModel):
    version: str = Field(pattern=r"^v[1-9][0-9]{0,3}$")
