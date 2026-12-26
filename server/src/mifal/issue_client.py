"""Client side of `mifal issue …`: talk to a running `mifal serve` server, watch a run, format its state.

Standard library only (`urllib`, a hand-written event-stream reader). The formatting is pure: run detail ->
lines (`format_status`), previous run + current run -> lines (`diff_lines`), so it is tested without a server.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, TextIO

from . import cli_json, owner_key, question_shape
from .runtime.states import is_cancelled_or_interrupted, is_finished
from .schemas import PlannerQuestion

#: at most one `--trace` line this often (seconds)
TRACE_INTERVAL_S = 2.0
#: connect/read timeout for plain requests; the event stream has no read timeout beyond the server heartbeat
REQUEST_TIMEOUT_S = 15.0
STREAM_TIMEOUT_S = 60.0  # the server pings every 15 s; silence for this long means the connection is dead


class ServerUnreachable(Exception):
    """The mifal server did not answer (connection refused, dropped, timed out)."""

    def __init__(self, message: str = "", url: str = "") -> None:
        super().__init__(message)
        self.url = url


class ApiError(Exception):
    """The server answered with an error status."""

    def __init__(self, status: int, detail: str, reason: str | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.reason = reason


class RepoSelectionError(Exception):
    """No repo, or more than one, matched. `next` is what to try."""

    next = "mifal repo list"


class NoRepoMatched(RepoSelectionError):
    """No registered repo contains the current folder (exit 4: not found)."""

    path = ""


# -- repo + url -----------------------------------------------------------------------------------


def server_url(port: int, override: str | None = None) -> str:
    return (override or f"http://127.0.0.1:{port}").rstrip("/")


def resolve_repo(repos: list[tuple[str, str]], cwd: Path, explicit: str | None = None) -> str:
    """The repo id: `explicit`, else the one registered repo whose path contains `cwd`. `repos` = (id, path)."""
    if explicit:
        return explicit
    here = cwd.resolve()
    matches: list[str] = []
    for repo_id, path in repos:
        root = Path(path).resolve()
        if here == root or root in here.parents:
            matches.append(repo_id)
    if not matches:
        err = NoRepoMatched(f"no registered repo contains {here}")
        err.path = str(here)
        err.next = f"mifal repo add {here}"
        raise err
    if len(matches) > 1:
        err2 = RepoSelectionError(f"several repos contain {here} ({', '.join(sorted(matches))})")
        err2.next = "pass --repo ID"
        raise err2
    return matches[0]


# -- HTTP -----------------------------------------------------------------------------------------


class Client:
    def __init__(self, base_url: str, repo: str, home: Path | None = None) -> None:
        self.base = base_url.rstrip("/")
        self.repo = repo
        self.home = home  # whose owner key signs the writing calls (default: $MIFAL_HOME or ~/.mifal)

    def _url(self, path: str) -> str:
        return f"{self.base}/api/repos/{urllib.parse.quote(self.repo)}{path}"

    def request(self, method: str, path: str, body: Any = None) -> Any:
        return self._send(method, self._url(path), body)

    def get_global(self, path: str) -> Any:
        """GET a path outside the repo prefix, e.g. `/api/time-report?last=5`."""
        return self._send("GET", f"{self.base}{path}", None)

    def post_global(self, path: str, body: Any = None) -> Any:
        """POST a path outside the repo prefix, e.g. `/api/owner/codes`."""
        return self._send("POST", f"{self.base}{path}", body)

    def _open(self, method: str, url: str, body: Any, accept: str, timeout: float) -> bytes:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", accept)
        if os.environ.get("MIFAL_AGENT") == "1":
            req.add_header("X-Mifal-Agent", "1")  # the server refuses the owner-only routes of the Challenger
        if data is not None:
            req.add_header("Content-Type", "application/json")
        self._sign(req, method, url, data)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise _api_error(exc) from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ServerUnreachable(str(getattr(exc, "reason", exc)), self.base) from exc

    def _sign(self, req: urllib.request.Request, method: str, url: str, data: bytes | None) -> None:
        """Prove that this is the owner on a writing call: sign it with the key of this home (the key itself is never
        sent). Inside a mifal agent the key is never read: the call goes without a proof and the server refuses it."""
        if method.upper() in ("GET", "HEAD", "OPTIONS") or os.environ.get("MIFAL_AGENT") == "1":
            return
        key = owner_key.read_key(owner_key.home_path(self.home))
        if key is None:
            return
        parts = urllib.parse.urlsplit(url)
        target = urllib.parse.unquote(parts.path) + (f"?{parts.query}" if parts.query else "")
        req.add_header(owner_key.SIGNATURE_HEADER, owner_key.sign_request(key, method, target, data or b""))

    def _send(self, method: str, url: str, body: Any) -> Any:
        raw = self._open(method, url, body, "application/json", REQUEST_TIMEOUT_S)
        return json.loads(raw) if raw else None

    def get_bytes(self, path: str, timeout: float) -> bytes:
        """GET a path of the repo and return the body as it is (a file, e.g. a PDF). `timeout` is the wait for the answer, in seconds."""
        return self._open("GET", self._url(path), None, "application/pdf", timeout)

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def post(self, path: str, body: Any = None) -> Any:
        return self.request("POST", path, body if body is not None else {})

    def post_slow(self, path: str, timeout: float, body: Any = None) -> Any:
        """A POST that may take minutes (a rebase that runs the tests before it pushes): `timeout` is the wait, in seconds."""
        raw = self._open("POST", self._url(path), body if body is not None else {}, "application/json", timeout)
        return json.loads(raw) if raw else None

    def latest_run(self, number: int) -> dict[str, Any] | None:
        """The run detail of the issue's newest run (highest seq), or None when it has no run yet."""
        runs = self.get(f"/runs?ticket={number}")
        if not runs:
            return None
        seq = max(int(r["seq"]) for r in runs)
        return self.get(f"/runs/{number}/{seq}")

    def events(self) -> EventStream:
        """Connect to the global event stream (`GET /api/events`) now; the iterator ends when the connection ends. Close it when done."""
        req = urllib.request.Request(f"{self.base}/api/events", headers={"Accept": "text/event-stream"})
        try:
            resp = urllib.request.urlopen(req, timeout=STREAM_TIMEOUT_S)
        except urllib.error.HTTPError as exc:
            raise _api_error(exc) from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ServerUnreachable(str(getattr(exc, "reason", exc)), self.base) from exc
        return EventStream(resp)


class EventStream:
    """The parsed events of one open response. `close()` ends the connection at once (a generator that never started cannot)."""

    def __init__(self, resp: Any) -> None:
        self._resp = resp

    def __iter__(self) -> Iterator[dict[str, Any]]:
        try:
            yield from parse_sse(iter(self._resp.readline, b""))
        except (OSError, ValueError) as exc:  # reset / timeout / closed mid-read
            raise ServerUnreachable(str(exc)) from exc

    def close(self) -> None:
        self._resp.close()


def _api_error(exc: urllib.error.HTTPError) -> ApiError:
    detail, reason = exc.reason or f"HTTP {exc.code}", None
    try:
        body = json.loads(exc.read() or b"{}")
        if isinstance(body, dict):
            raw = body.get("detail")
            detail = raw if isinstance(raw, str) else (json.dumps(raw) if raw is not None else detail)
            reason = body.get("reason")
    except (ValueError, OSError):
        pass
    return ApiError(exc.code, str(detail), reason)


def parse_sse(lines: Iterator[bytes]) -> Iterator[dict[str, Any]]:
    """Decode `data:` frames (JSON objects) from raw event-stream lines; comments and bad frames are skipped."""
    data: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line == "":  # end of a frame
            if data:
                try:
                    event = json.loads("\n".join(data))
                except ValueError:
                    event = None
                if isinstance(event, dict):
                    yield event
            data = []
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        # ": ping" comments and other fields are ignored


# -- formatting (pure) ----------------------------------------------------------------------------


def _record(detail: dict[str, Any]) -> dict[str, Any]:
    return detail["record"] if "record" in detail else detail


def _one_line(text: str, limit: int = 160) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _label(rec: dict[str, Any]) -> str:
    return f"run #{rec['ticket']}/{rec['seq']}"


def _step_name(step: dict[str, Any]) -> str:
    name = step.get("node_name")
    return f"{step['id']} ({name})" if name else step["id"]


def _waiting_step(rec: dict[str, Any]) -> dict[str, Any] | None:
    wanted = rec.get("waiting_step")
    steps = rec.get("steps") or []
    if wanted:
        for s in steps:
            if s.get("id") == wanted:
                return s
    for s in reversed(steps):
        if s.get("status") == "waiting" and s.get("review"):
            return s
    return None


def review_lines(step: dict[str, Any], indent: str = "  ") -> list[str]:
    """What a waiting User review asks: kind, instructions, the numbered questions."""
    review = step.get("review") or {}
    kind = review.get("kind", "?")
    lines = [f"{indent}review: {kind}"]
    if review.get("instructions"):
        lines.append(f"{indent}instructions: {_one_line(review['instructions'], 400)}")
    if review.get("source_step"):
        lines.append(f"{indent}source step: {review['source_step']}")
    if kind == "environment":
        if review.get("env_needed"):
            lines.append(f"{indent}env needed: {', '.join(review['env_needed'])}")
        if review.get("diagnosis_md"):
            lines.append(f"{indent}diagnosis: {_one_line(review['diagnosis_md'], 400)}")
    if kind == "no_change":  # #1243: the findings the Coder left as they were, and its own reason
        for x in review.get("reasons") or []:
            lines.append(f"{indent}finding: {_one_line(x, 400)}")
        if review.get("coder_says"):
            lines.append(f"{indent}the Coder says: {_one_line(review['coder_says'], 400)}")
        lines.append(f"{indent}answers: accept (needs --note), again, ticket_changed, stop")
    if kind == "text_changed":  # #1471: the ticket of another author changed after the owner's OK
        if review.get("change_md"):
            lines.append(f"{indent}what changed: {_one_line(review['change_md'], 400)}")
        lines.append(f"{indent}answers: new, old, stop (only the owner, in mifal; refused inside a mifal agent)")
    items = review.get("question_items") or []
    picks = review.get("picks") or None
    if picks and picks.get("state") != "sent" and review.get("questions"):  # #1473: answer first
        lines.append(f"{indent}answer first: no pick is shown. mifal issue pick N (your own pick first), then mifal issue answer N -a ...")
    for i, q in enumerate(review.get("questions") or [], 1):
        shaped = _shaped_question(items[i - 1]) if i - 1 < len(items) else None
        if shaped is None:
            lines.append(f"{indent}{i}. {_one_line(q, 400)}")
            continue
        body = question_shape.lines(shaped)  # #1474: the parts in their order, under the number
        lines.append(f"{indent}{i}. {body[0]}")
        lines.extend(f"{indent}   {x}" for x in body[1:])
        lines.append(f"{indent}   (answer with one of the labels, or in your own words)")
    return lines


def _shaped_question(item: Any) -> PlannerQuestion | None:
    """The question of a review's `question_items` entry when it has the new shape, else None (shown as before)."""
    try:
        q = PlannerQuestion.model_validate(item)
    except ValueError:
        return None
    return q if question_shape.is_shaped(q) else None


def _error_text(err: dict[str, Any] | None) -> str:
    if not err:
        return ""
    msg = _one_line(err.get("message") or "")
    return f"{err.get('reason', 'error')}: {msg}" if msg else str(err.get("reason", "error"))


def format_status(detail: dict[str, Any]) -> list[str]:
    """`mifal issue status`: the run, its steps and, when waiting, the review it waits at."""
    rec = _record(detail)
    issue = rec.get("issue") or {}
    head = f"{_label(rec)}: {rec['status']}"
    if issue.get("title"):
        head += f" - {issue['title']}"
    lines = [head]
    if rec.get("workflow_id"):
        lines.append(f"workflow: {rec['workflow_id']} v{rec.get('workflow_version') or '?'}")
    if rec.get("pr"):
        lines.append(f"PR: {rec['pr']['url']}")
    if rec.get("error"):
        lines.append(f"error: {_error_text(rec['error'])}")
    steps = rec.get("steps") or []
    if steps:
        lines.append("steps:")
    for s in steps:
        extra = ""
        if s["status"] == "failed" and s.get("error"):
            extra = f" - {_error_text(s['error'])}"
        elif s.get("summary") and s["status"] != "waiting":
            extra = f" - {_one_line(s['summary'], 100)}"
        lines.append(f"  {_step_name(s)}: {s['status']}{extra}")
    if rec["status"] == "waiting":
        waiting = _waiting_step(rec)
        if waiting is not None:
            lines.append(f"waiting at {_step_name(waiting)}")
            lines.extend(review_lines(waiting))
        else:
            lines.append("waiting")
    return lines


def state_lines(detail: dict[str, Any], *, header: str = "state") -> list[str]:
    """What `watch` prints on start and after a reconnect: one summary line (+ the wait, if waiting)."""
    rec = _record(detail)
    steps = rec.get("steps") or []
    current = [s for s in steps if s["status"] == "running"]
    done = sum(1 for s in steps if s["status"] == "succeeded")
    if is_finished(rec["status"]):
        return final_lines(rec)
    bits = [f"{header}: {_label(rec)} {rec['status']}"]
    if current:
        bits.append("at " + ", ".join(_step_name(s) for s in current))
    if steps:
        bits.append(f"{done}/{len(steps)} steps done")
    lines = [" · ".join(bits)]
    if rec.get("pr"):
        lines.append(f"PR opened: {rec['pr']['url']}")
    if rec["status"] == "waiting":
        lines.extend(wait_lines(rec))
    return lines


def wait_lines(rec: dict[str, Any]) -> list[str]:
    waiting = _waiting_step(rec)
    if waiting is None:
        return [f"{_label(rec)} waiting"]
    review = waiting.get("review") or {}
    lines = [f"{_label(rec)} waiting at {_step_name(waiting)} (review: {review.get('kind', '?')})"]
    rest = review_lines(waiting)[1:]  # the kind is on the first line
    lines.extend(rest)
    return lines


def final_lines(rec: dict[str, Any]) -> list[str]:
    status = rec["status"]
    line = f"{_label(rec)} {status}"
    if status != "succeeded" and rec.get("error"):
        line += f": {_error_text(rec['error'])}"
    out = [line]
    if rec.get("pr"):
        out.append(f"PR: {rec['pr']['url']}")
    return out


def diff_lines(prev: dict[str, Any] | None, cur: dict[str, Any]) -> list[str]:
    """The meaningful changes from `prev` to `cur` (both run records or run details), one short line each.

    `prev` is None or another run (a retry's new seq): then nothing is diffed; the caller prints the state.
    """
    c = _record(cur)
    p = _record(prev) if prev is not None else None
    if p is None or p["seq"] != c["seq"] or p["ticket"] != c["ticket"]:
        return []
    lines: list[str] = []
    before = {s["id"]: s["status"] for s in p.get("steps") or []}
    for s in c.get("steps") or []:
        old, new = before.get(s["id"]), s["status"]
        if old == new:
            continue
        name = _step_name(s)
        if new == "running":
            lines.append(f"step {name} started")
        elif new == "succeeded":
            lines.append(f"step {name} passed")
        elif new == "failed":
            err = _error_text(s.get("error"))
            lines.append(f"step {name} failed" + (f": {err}" if err else ""))
        elif is_cancelled_or_interrupted(new):
            lines.append(f"step {name} {new}")
    if c["status"] == "waiting" and (p["status"] != "waiting" or p.get("waiting_step") != c.get("waiting_step")):
        lines.extend(wait_lines(c))
    elif c["status"] == "interrupted" and p["status"] != "interrupted":
        lines.append(f"{_label(c)} interrupted (`mifal issue retry` starts it again)")
    if c.get("pr") and not p.get("pr"):
        lines.append(f"PR opened: {c['pr']['url']}")
    if is_finished(c["status"]) and p["status"] != c["status"]:
        lines.extend(final_lines(c))
    return lines


def tool_summary(entry: dict[str, Any]) -> str | None:
    """A one-line summary of a trace entry that is a tool call, else None."""
    if entry.get("kind") != "tool_use":
        return None
    tool = entry.get("tool") or "tool"
    inp = entry.get("input") or {}
    for key in ("command", "file_path", "path", "pattern", "url", "description"):
        if inp.get(key):
            return f"tool: {tool} {_one_line(str(inp[key]), 100)}"
    return f"tool: {tool}"


# -- watch ----------------------------------------------------------------------------------------


def exit_code_for(status: str) -> int:
    return 0 if status == "succeeded" else 1


def watch(
    client: Client,
    number: int,
    out: TextIO,
    *,
    trace: bool = False,
    json_lines: bool = False,
    backoff: tuple[float, ...] = (1.0, 2.0, 5.0, 10.0),
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    """Print one line per meaningful change of the issue's run until it reaches a final status.

    Returns 0 for `succeeded`, 1 for `failed`/`cancelled`, 4 when the server answers 404. Reconnects (with backoff) when the server or the
    stream drops, and follows a retry to the issue's new run.

    `json_lines`: one JSON object per line instead of text, `{schema, event: "update", ticket, seq, status, at, message}` for
    each change and a last `{schema, event: "end", ticket, seq, status, at}` (docs/cli.md).
    """
    ticket = str(number)

    def now() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def emit(lines: list[str], rec: dict[str, Any] | None = None) -> None:
        rec = rec if rec is not None else prev
        for line in lines:
            if json_lines:
                obj = {"schema": cli_json.SCHEMA, "event": "update", "ticket": ticket, "seq": rec["seq"] if rec else None, "status": rec["status"] if rec else None, "at": now(), "message": line}
                out.write(json.dumps(obj, ensure_ascii=False) + "\n")
            else:
                out.write(line + "\n")
        out.flush()

    def finish(rec: dict[str, Any]) -> int:
        if json_lines:
            obj = {"schema": cli_json.SCHEMA, "event": "end", "ticket": ticket, "seq": rec["seq"], "status": rec["status"], "at": now()}
            out.write(json.dumps(obj, ensure_ascii=False) + "\n")
            out.flush()
        return exit_code_for(rec["status"])

    def fail(code: int, message: str) -> int:
        if json_lines:
            name = "not_found" if code == 4 else "refused"
            out.write(json.dumps(cli_json.error_object(name, message, "mifal repo list" if code == 4 else "mifal issue status " + ticket), ensure_ascii=False) + "\n")
            out.flush()
        else:
            emit([f"error: {message}"])
        return code

    prev: dict[str, Any] | None = None
    announced_down = False
    failures = 0
    first = True
    while True:
        try:
            # subscribe first, then read the state, so no change falls in between
            with contextlib.closing(client.events()) as events:
                detail = client.latest_run(number)
                announced_down, failures = False, 0
                header = "state" if first else "reconnected"
                first = False
                if detail is None:
                    emit([f"state: issue #{number} has no run yet"], None)
                    prev = None
                else:
                    rec = _record(detail)
                    if prev is not None and (prev["seq"], prev["ticket"]) != (rec["seq"], rec["ticket"]):
                        emit([f"new run: {_label(rec)} (a retry)"], rec)
                        emit(state_lines(detail, header="state")[1:], rec)
                    else:
                        emit(state_lines(detail, header=header), rec)
                    prev = rec
                    if is_finished(rec["status"]):
                        return finish(rec)
                offsets: dict[str, int] = {}
                last_trace = -TRACE_INTERVAL_S
                for event in events:
                    if event.get("repo") not in (None, client.repo) or str(event.get("ticket", ticket)) != ticket:
                        continue
                    kind = event.get("type")
                    if kind in ("run", "step"):
                        detail = client.latest_run(number)
                        if detail is None:
                            continue
                        rec = _record(detail)
                        if prev is None or (prev["seq"], prev["ticket"]) != (rec["seq"], rec["ticket"]):
                            if prev is not None:
                                emit([f"new run: {_label(rec)} (a retry)"], rec)
                            emit(state_lines(detail, header="state")[1:] if prev is not None else state_lines(detail), rec)
                        else:
                            emit(diff_lines(prev, rec), rec)
                        prev = rec
                        if is_finished(rec["status"]):
                            return finish(rec)
                    elif kind == "trace" and trace and prev is not None and "step" in event:
                        now = clock()
                        if now - last_trace < TRACE_INTERVAL_S or event.get("agent") is not None:
                            continue
                        step, seq = event["step"], event.get("seq", prev["seq"])
                        if seq != prev["seq"]:
                            continue
                        start = offsets.get(step, max(int(event.get("offset", 0)) - 1, 0))
                        page = client.get(f"/runs/{ticket}/{seq}/steps/{step}/trace?offset={start}")
                        offsets[step] = int(page.get("next_offset", start))
                        summaries = [s for s in map(tool_summary, page.get("entries") or []) if s]
                        if summaries:
                            last_trace = now
                            emit([summaries[-1]])
                raise ServerUnreachable("event stream ended")
        except (ServerUnreachable, ApiError) as exc:
            if isinstance(exc, ApiError) and exc.status in (400, 401, 403, 404):
                return fail(4 if exc.status == 404 else 1, str(exc.detail))
            if not announced_down:
                notice = f"mifal server unreachable ({exc}); retrying (is `mifal serve` running?)"
                if json_lines:  # stdout holds JSON only: a warning goes to stderr
                    print(notice, file=sys.stderr, flush=True)
                else:
                    emit([notice])
                announced_down = True
            sleep(backoff[min(failures, len(backoff) - 1)])
            failures += 1
