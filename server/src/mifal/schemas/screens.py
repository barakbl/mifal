"""The screens list of a design option (docs/design-studio.md, "Approving a screen")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .studio_review import ShotsStatus

ScreenStatusName = Literal["not reviewed", "has open items", "approved", "not needed"]


class ScreenStateShots(BaseModel):
    """One state of a screen: its thumbnails (the shot files, `<viewport>-<theme>/<file>`) and its override, if any."""

    state: str = ""
    #: the shot file of this state in light theme at 360 px and desktop (None: not taken); under `shots/<option>/<version>/`
    file: str = ""
    reached: bool = True
    override: str = ""


class ScreenStatus(BaseModel):
    screen: str
    status: ScreenStatusName = "not reviewed"
    #: why: "changed by v3: …" after a reopen, the override reasons of a `not needed` screen, "" otherwise
    reason: str = ""
    #: the version the approval is on (approved screens) and the version whose shots `states` show
    version: str = ""
    states: list[ScreenStateShots] = Field(default_factory=list)
    open_items: int = 0
    #: how many of the open changes the owner approved and that are not applied yet (#1413)
    approved_items: int = 0
    #: the review badge: `reviewed` (findings), `clean` (nothing found), `changed` (an Apply touched it after its last review)
    review: Literal["reviewed", "changed", "clean"] | None = None
    reviewed_in: str = ""


class DroppedChanges(BaseModel):
    """The newest approval that dropped changes and was not undone (#1413): `Undo` gives them back."""

    batch: str
    count: int
    screens: list[str] = Field(default_factory=list)


class ScreensState(BaseModel):
    screens: list[ScreenStatus] = Field(default_factory=list)
    dropped: DroppedChanges | None = None
    #: the version whose thumbnails are listed (the latest, or the approved one for an approved screen: `version` of it)
    version: str = ""
    #: the screenshots of the newest version: `running` while any version of the option is being shot, `none` when there
    #: are none (never taken, or a restart interrupted the pass), `failed` / `unavailable` with `shots_error`
    shots_status: ShotsStatus = "none"
    shots_error: str = ""
    #: any review of the option ended normally (the Approve step advises a review when none did)
    reviewed: bool = False
    #: a review of the newest version is running; `review_error` is why its newest review failed ("" otherwise)
    review_running: bool = False
    review_error: str = ""


class ScreenRequest(BaseModel):
    """`POST .../options/{option}/screens/approve` and `.../reopen`."""

    screen: str = Field(min_length=1, max_length=200)
    #: approve only: reject the screen's open changes with the reason "approved as is" instead of refusing
    leave_out_open: bool = False
    #: approve only: the ids of the open changes (proposed and approved) the owner saw in the list and drops. They must be
    #: exactly the screen's open changes, else the server answers 409 (#1413)
    drop: list[str] | None = None
    #: approve only: the same ids, carried to the build tickets instead of dropped
    carry: list[str] | None = None
    #: approve only: one id for the screens approved together, so one Undo gives them all back
    batch: str = Field(default="", max_length=64)


class UndoDropRequest(BaseModel):
    """`POST .../options/{option}/screens/undo-drop`."""

    batch: str = Field(min_length=1, max_length=64)
