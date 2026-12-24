"""The automatic review after an Apply, the per-design settings and the per-screen review badge (docs/design-studio.md,
"Refine and the automatic review").

An Apply that ends starts a review of its new version unless the design turned that off. A build, a restore or an off
switch never reviews. The review is only a convenience: it is skipped, with a log line, when something else holds the
option (a job, the budget), and it never fails the Apply. The Finish gate does not look at it.

The screenshots are not a convenience of the review: a pick, a restore and every Apply take them (`shots_if_none`, no
model, no budget) when the newest version has none, so the Approve step has something to approve from. A review that
starts meanwhile waits for that pass instead of taking them again.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import design_approvals as da
from . import design_changes as dc
from . import design_screens as dsc
from .runtime import design_state as ds
from .schemas import DesignSettings, ScreenStatus
from .studio import StudioError

if TYPE_CHECKING:
    from .design_build import DesignBuilder
    from .runtime.runindex import RunRecord

log = logging.getLogger(__name__)

#: (ticket, run seq, job id) of an Apply → (option, version): an auto review waits for the job to be over
DUE: dict[tuple[str, int, str], tuple[str, str]] = {}
#: (ticket, run seq, option, version) whose auto review waits for the screenshot retake of the approved screens
AFTER_SHOTS: set[tuple[str, int, str, str]] = set()


def read_settings(design: Path) -> DesignSettings:
    data = ds.read_json(design / ds.SETTINGS_JSON, {})
    return DesignSettings(auto_review=bool(data.get("auto_review", True)))


def write_settings(design: Path, settings: DesignSettings) -> None:
    ds.write_json(design / ds.SETTINGS_JSON, settings.model_dump())


def start_if_on(builder: DesignBuilder, record: RunRecord, option: str, version: str) -> None:
    """Start the review of `version` when the design wants it. Never raises: a review that cannot start is only logged."""
    from .design_review import DesignReview  # review imports build: import it late

    try:
        if not read_settings(builder._design(record)).auto_review:
            return
        DesignReview(builder).start(int(record.ticket), option, version)
    except StudioError as exc:  # a job, the screenshots, the budget or a closed design: the person can review by hand
        log.info("design: no automatic review of %s/%s: %s", option, version, exc)
    except Exception:  # noqa: BLE001 - an Apply that landed must not fail because its review could not start
        log.exception("design: the automatic review of %s/%s could not start", option, version)


def shots_if_none(builder: DesignBuilder, record: RunRecord, option: str, version: str) -> None:
    """Take the screenshots of `version` in the background when it has none. Never raises: a pick, a restore or an Apply
    must not fail because the shots could not start (the Approve step offers Take screenshots)."""
    from .design_review import DesignReview  # review imports build: import it late

    try:
        DesignReview(builder).ensure_shots(record, option, version)
    except Exception:  # noqa: BLE001 - see above
        log.exception("design: the screenshots of %s/%s could not start", option, version)


def _no(version: str) -> int:
    return int(version[1:]) if version[1:].isdigit() else 0


def badges(design: Path, option: str, screens: list[ScreenStatus]) -> None:
    """Fill `review` and `reviewed_in` of each screen from the option's done reviews (the newest review that covered it).
    `changed`: an applied change touched the screen in a version after that review."""
    rounds: list[tuple[int, dict[str, Any]]] = []
    for f in (design / "reviews").glob(f"{option}-v*.json"):
        for r in ds.read_json(f, []):
            if isinstance(r, dict) and r.get("status") == "done" and not r.get("nothing_changed"):
                rid = str(r.get("id", ""))
                rounds.append((int(rid[1:]) if rid[1:].isdigit() else 0, r))
    rounds.sort(key=lambda t: t[0])
    items = dc.items(design, option)
    for s in screens:
        last = next((r for _, r in reversed(rounds) if da.screen_key(set(r.get("scope") or []), s.screen) is not None), None)
        if last is None:
            continue
        version = str(last.get("version", ""))
        found = any(
            c.get("source") in ("ui", "ux") and c.get("review") == last.get("id")
            and (da.screen_key({s.screen}, str(c.get("screen", ""))) is not None or dsc.is_unknown(c))  # not on a known screen: open for every screen
            for c in items
        )
        touched = any(
            c.get("status") == "applied" and _no(str(c.get("applied_in", ""))) > _no(version)
            and da.screen_key({s.screen}, str(c.get("screen", ""))) is not None
            for c in items
        )
        s.review = "changed" if touched else "reviewed" if found else "clean"
        s.reviewed_in = version
