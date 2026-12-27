"""Web access requests (#713): the broker one agent step asks for hosts through, and the rules for answering.

The guard hook (`agent_sdk.make_pre_tool_use_hook`) calls `WebBroker.ask` when a call names a host that is not allowed
yet. The request is saved in `run.json` (so attention, Telegram and the UI see it) and the call is held for
`web_access.hold_minutes`. An answer in time lets the call go on (allow) or refuses it (deny). With no answer the call is
refused as "waiting" and the executor parks the run (`pending()`); an answer then applies to the saved request
(`apply_choices`, no live broker needed) and the step resumes."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from ..schemas import RunRecord, WebChoice, WebHostRequest
from . import web_access as wa

Decision = Literal["allow", "deny", "park"]
#: how a hold waits for the answer (`asyncio.wait_for`); tests swap it for a fake clock
hold_wait: Callable[[Awaitable[Any], float], Awaitable[Any]] = asyncio.wait_for


class WebAnswerError(ValueError):
    """An answer that cannot be applied (unknown host, bad pattern)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def request_id(host: str, seq: int) -> str:
    return hashlib.sha1(f"{host}:{seq}".encode()).hexdigest()[:10]


def open_requests(record: RunRecord) -> list[WebHostRequest]:
    return [q for q in record.web_requests if q.status == "open"]


def add_request(
    record: RunRecord, host: str, *, url: str = "", tool: str = "", role: str = "", step_id: str | None = None,
    node_id: str | None = None, node_name: str = "", reason: str = "", source: Literal["hook", "plan"] = "hook",
) -> WebHostRequest:
    """The open request for `host` (made now when there is none yet). One per host and run."""
    for q in record.web_requests:
        if q.host == host and q.status == "open":
            return q
    q = WebHostRequest(
        id=request_id(host, len(record.web_requests)), host=host, url=url, tool=tool, role=role, step_id=step_id,
        node_id=node_id, node_name=node_name, reason=reason, source=source, pattern=wa.suggest_pattern(host),
        created_at=_now(),
    )
    record.web_requests.append(q)
    return q


def validate_choices(record: RunRecord, choices: list[WebChoice]) -> None:
    """`WebAnswerError` unless every choice names an open request and a pattern is `*.` plus a suffix of its host."""
    asked = {q.host for q in open_requests(record)}
    for c in choices:
        if c.host not in asked:
            raise WebAnswerError(f"No open request for {c.host}")
        if c.host.startswith("*."):
            raise WebAnswerError("A host must be a concrete host, not a wildcard")
        if c.choice == "always" and c.pattern and not wa.valid_pattern(c.host, c.pattern):
            raise WebAnswerError("Pattern must be *. plus a suffix of the host")


def apply_choices(
    record: RunRecord, choices: list[WebChoice], *, config_path: Path | None, ticket: str,
) -> list[WebHostRequest]:
    """Apply the owner's answers to the run: `run` allows the host for this run (`web_hosts`), `always` also writes it
    (or its `*.suffix`) to `web_access.domains`, `deny` refuses it for the rest of the run. Returns the requests answered.
    A host nobody asked about is an error, so a stale screen cannot allow something new."""
    asked = {q.host: q for q in open_requests(record)}
    validate_choices(record, choices)
    done: list[WebHostRequest] = []
    for c in choices:
        q = asked[c.host]
        now = _now()
        q.answered_at = now
        if c.choice == "deny":
            q.status = "denied"
            if c.host not in record.web_denied:
                record.web_denied.append(c.host)
        else:
            entry = c.pattern.lower() if c.choice == "always" and c.pattern else c.host
            if c.choice == "always":
                if config_path is None:
                    raise WebAnswerError("The repo's config.yaml is not known")
                wa.add_always(config_path, entry, ticket, now)
                q.status = "allowed_always"
            else:
                q.status = "allowed_run"
            if entry not in record.web_hosts:
                record.web_hosts.append(entry)
            if c.host in record.web_denied:
                record.web_denied.remove(c.host)
        done.append(q)
    return done


def held_ms(record: RunRecord, step_id: str, now: datetime | None = None) -> int:
    """Milliseconds the step's agent calls were held for an answer: not idle time (stuck-step rule)."""
    total = record.web_held_ms.get(step_id, 0)
    now = now or datetime.now(timezone.utc)
    for q in open_requests(record):
        if q.step_id == step_id and q.source == "hook":
            try:
                total += int((now - datetime.fromisoformat(q.created_at)).total_seconds() * 1000)
            except ValueError:
                pass
    return max(total, 0)


class WebBroker:
    """One step's side of web access. `record` is the run's record (read through `get_record`), `save` persists it."""

    def __init__(
        self, get_record: Callable[[], RunRecord], save: Callable[[], None], event: Callable[..., None], base: wa.WebAccess,
        *, role: str, step_id: str | None, node_id: str | None, node_name: str, config_path: Path | None,
        never_ask: Callable[[str], None] | None = None,
    ) -> None:
        self._get, self._save, self._event, self.base = get_record, save, event, base
        self.never_ask = never_ask  # an autonomous umbrella: a host that is not allowed is denied at once (called with the host)
        self.role, self.step_id, self.node_id, self.node_name = role, step_id, node_id, node_name
        self.config_path = config_path
        self._futures: dict[str, asyncio.Future[bool]] = {}
        self.parked: list[str] = []  # hosts whose hold ran out: the step ends and the run waits for them
        self._closed = False

    # ---- the policy the hook checks ----------------------------------------------------------

    def current(self) -> wa.WebAccess:
        """The repo's policy plus the hosts allowed for this run so far."""
        return self.base.with_hosts(list(self._get().web_hosts))

    def denied(self, host: str) -> bool:
        return host in self._get().web_denied

    @property
    def hold_s(self) -> float:
        return self.base.hold_minutes * 60.0

    # ---- asking ------------------------------------------------------------------------------

    async def ask(self, host: str, url: str, tool: str, reason: str) -> Decision:
        """Hold the call for the owner's answer: `allow` (the host is now allowed), `deny`, or `park` (no answer in time)."""
        record = self._get()
        if host in record.web_denied:
            return "deny"
        if self.parked or self._closed:  # the step is ending already: note the host, do not hold again
            add_request(
                record, host, url=url, tool=tool, role=self.role, step_id=self.step_id, node_id=self.node_id,
                node_name=self.node_name, reason=reason,
            )
            if host not in self.parked:
                self.parked.append(host)
            self._save()
            return "park"
        if self.never_ask is not None:  # docs/autonomous-umbrella.md: no new websites, and nobody is asked
            add_request(
                record, host, url=url, tool=tool, role=self.role, step_id=self.step_id, node_id=self.node_id,
                node_name=self.node_name, reason=reason,
            )
            apply_choices(record, [WebChoice(host=host, choice="deny")], config_path=self.config_path, ticket="")
            self._event("info", f"{self.node_name} asked to read {host}: denied, no one is asked", kind="web.denied", host=host, step=self.step_id)
            self._save()
            self.never_ask(host)
            return "deny"
        before = len(open_requests(record))
        q = add_request(
            record, host, url=url, tool=tool, role=self.role, step_id=self.step_id, node_id=self.node_id,
            node_name=self.node_name, reason=reason,
        )
        if q.step_id != self.step_id:  # asked up front by the plan: the call now holds it
            q.step_id, q.node_id, q.node_name, q.role, q.url, q.tool = self.step_id, self.node_id, self.node_name, self.role, url, tool
            q.reason = q.reason or reason
        if len(open_requests(record)) != before or q.source == "plan":
            self._event("info", f"{self.node_name} asks to read {host}", kind="web.request", host=host, url=url, step=self.step_id)
        self._save()
        fut = self._futures.get(host)
        if fut is None:
            fut = asyncio.get_running_loop().create_future()
            self._futures[host] = fut
        started = datetime.now(timezone.utc)
        try:
            await hold_wait(asyncio.shield(fut), self.hold_s)
        except TimeoutError:
            pass
        finally:
            ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
            record.web_held_ms[self.step_id or ""] = record.web_held_ms.get(self.step_id or "", 0) + ms
        if host in record.web_denied or q.status == "denied":
            return "deny"
        if q.status in ("allowed_run", "allowed_always") or self.base.with_hosts(record.web_hosts).host_allowed(host):
            return "allow"
        self.parked.append(host)  # no answer in time
        self._event("info", f"No answer for {host} in time; the step ends and the run waits", kind="web.parked", host=host, step=self.step_id)
        self._save()
        return "park"

    def answer(self, choices: list[WebChoice], ticket: str) -> list[WebHostRequest]:
        """Apply the owner's answers to a live hold and let the held calls go on."""
        done = apply_choices(self._get(), choices, config_path=self.config_path, ticket=ticket)
        self._save()
        self.release(done)
        return done

    def release(self, done: list[WebHostRequest]) -> None:
        """Wake the calls held for these (now answered) requests."""
        for q in done:
            fut = self._futures.pop(q.host, None)
            if fut is not None and not fut.done():
                fut.set_result(q.status != "denied")

    def pending(self) -> list[WebHostRequest]:
        """Open requests of this step whose hold ran out: the run parks on them."""
        return [q for q in open_requests(self._get()) if q.host in self.parked]

    def close(self) -> None:
        """Stop every hold (the step ended): no future is left for the loop to complain about."""
        self._closed = True
        for fut in self._futures.values():
            if not fut.done():
                fut.cancel()
        self._futures.clear()


def render_park_md(requests: list[WebHostRequest]) -> str:
    """The output of the "Web access" step: the hosts waiting for the owner (the reasons are the agent's own words)."""
    from .roles import web_host_lines

    return "# Web access\n\nThe step stopped because the agent needs to read:\n\n" + "\n".join(web_host_lines(requests)) + "\n"
