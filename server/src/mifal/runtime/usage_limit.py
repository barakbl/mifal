"""The account's Claude usage limit (#398, docs/workflows.md "The Claude usage limit").

When an agent call is refused with the 5-hour (or any other) usage limit, nothing is wrong with the run: it is paused
(`waiting`, reason `usage_limit`) and resumed one minute after the limit resets. The limit belongs to the account,
so one `UsageLimit` is shared by every repo of a hub (like `RunSlots`): while it is in effect no new agent step
starts anywhere. Single event loop only; the clock is injectable (tests).

`parse_reset` reads the reset time out of the message ("resets 7:20pm (Asia/Jerusalem)" is the next 19:20 in that
time zone); `is_usage_limit` recognises the message. Both are pure."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: the run resumes this long after the reset time
RESUME_DELAY_S = 60.0
#: with no time to read: the first wait, doubled on each following hit, up to the cap
FIRST_WAIT_S = 30 * 60.0
MAX_WAIT_S = 2 * 3600.0
#: a limit that hits again right after a resume does not make the engine try again sooner than this
MIN_RESUME_GAP_S = 10 * 60.0

WAIT_REASON = "usage_limit"

# Only the account's Claude limit. A bare "rate limit" / "usage limit" is not enough: a tool or GitHub error echoed
# in the agent's text would pause every repo.
_LIMIT_RE = re.compile(
    r"hit your\b.{0,40}\blimit|5-hour limit|claude(?: ai)? usage limit|reached your\b.{0,40}\busage limit",
    re.IGNORECASE | re.DOTALL,
)
_RESETS_RE = re.compile(
    r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)?(?!\w|\s*(?:hours?|hrs?|minutes?|mins?|seconds?|h|m)\b)(?:\s*\(([A-Za-z_]+(?:/[A-Za-z_+\-0-9]+)*)\))?", re.IGNORECASE,
)


def is_usage_limit(text: str | None, http_status: int | None = None) -> bool:
    """The agent error is the account's Claude usage limit: HTTP 429, or the "hit your … limit" text."""
    if http_status == 429:
        return True
    return bool(text) and (_LIMIT_RE.search(text or "") is not None or "(HTTP 429)" in (text or ""))


def parse_reset(text: str | None, now: datetime, default_tz: tzinfo | None = None) -> datetime | None:
    """The next wall-clock time named by "resets 7:20pm (Asia/Jerusalem)" as an aware datetime, or None when the
    text names none. `now` is aware; a time already past today rolls over to tomorrow. Without a named time zone
    `default_tz` (else the machine's) applies."""
    if not text:
        return None
    m = _RESETS_RE.search(text)
    if m is None:
        return None
    hour, minute, mer, zone = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower(), m.group(4)
    if not (mer or m.group(2) or zone):
        return None  # a bare number ("resets 5 hours") is no clock time
    if mer:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if mer == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    tz: tzinfo | None = default_tz
    if zone:
        try:
            tz = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            tz = default_tz
    tz = tz or now.astimezone().tzinfo or timezone.utc
    local = now.astimezone(tz)
    at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if at <= local:
        at = (local.replace(tzinfo=None) + timedelta(days=1)).replace(hour=hour, minute=minute).replace(tzinfo=tz)
    return at


def clock_text(when: datetime) -> str:
    """`HH:MM` in the machine's time zone, for the step summary, the banner and the messages."""
    return when.astimezone().strftime("%H:%M")


class UsageLimit:
    """The hub-wide state of the limit: when it ends, how often it hit, and the window's start."""

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        #: resume time (reset + 1 minute) of the window in effect, None when there is none
        self.until: datetime | None = None
        #: when the window began (the start notification was sent for it)
        self.since: datetime | None = None
        #: hits without a time to read since the last good agent call (the back-off step)
        self._blind_hits = 0
        self.last_resume: datetime | None = None
        self._subs: list[Callable[[], None]] = []

    def now(self) -> datetime:
        return self._clock()

    def active(self) -> bool:
        """A limit is in effect: no agent step starts."""
        return self.until is not None and self.now() < self.until

    def due(self) -> bool:
        """The window is over (reset time + 1 minute passed) and `end` has not been called yet."""
        return self.until is not None and self.now() >= self.until

    def hit(self, reset: datetime | None = None) -> datetime:
        """An agent call was refused. `reset` is the parsed reset time (None: none to read). Returns when to resume."""
        now = self.now()
        if reset is None and self.active():
            reset = now  # a call that was already running reports the same window: reuse it, no back-off step
        elif reset is None:
            wait = min(FIRST_WAIT_S * 2 ** self._blind_hits, MAX_WAIT_S)
            self._blind_hits += 1
            reset = now + timedelta(seconds=wait - RESUME_DELAY_S)
        else:
            reset = max(reset, now)
        until = reset + timedelta(seconds=RESUME_DELAY_S)
        if self.last_resume is not None:
            until = max(until, self.last_resume + timedelta(seconds=MIN_RESUME_GAP_S))
        if self.until is not None and self.until > until:
            until = self.until  # calls that were already running when the window began report the same limit
        if self.until is None or self.now() >= self.until:
            self.since = now
        self.until = until
        self._notify()
        return until

    def ok(self) -> None:
        """An agent call went through: the no-time back-off starts over."""
        self._blind_hits = 0

    def end(self) -> bool:
        """The window is over: the first caller gets True (it resumes the runs and sends the end notification)."""
        if not self.due():
            return False
        self.last_resume = self.now()
        self.until = None
        self._notify()
        return True

    def subscribe(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._subs.append(cb)

        def unsubscribe() -> None:
            if cb in self._subs:
                self._subs.remove(cb)

        return unsubscribe

    def _notify(self) -> None:
        for cb in list(self._subs):
            cb()
