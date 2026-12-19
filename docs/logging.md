# Server logging

mifal writes structured, rotating logs. The webapp shows them under **Logs** in each repo.

## Files

- `<MIFAL_HOME>/logs/<repo-id>.log` has the records that belong to a repo (`mifal.log`, `tvil.log`, ...).
- `<MIFAL_HOME>/logs/server.log` has everything else, including `uvicorn.error` and the `uvicorn.access` lines of
  requests that aren't for one repo.
- Access lines are kept short: a `GET` that ended 2xx or 3xx has no line (the UI polls, and those lines were 93% of
  the bytes). Every write (`POST`, `PUT`, `PATCH`, `DELETE`), every 4xx and 5xx and every request slower than
  1 second (`logs.ACCESS_SLOW_S`) is kept, with its duration (`... 200 (1234 ms)`). The `/api/events` stream is
  long-lived by design and is never "slow". The rule is `logs.AccessFilter`; the app's timing middleware sets the
  duration.
- Each file rotates at 5 MB and keeps 5 backups (`<name>.log.1` is the newest).

Logs live in the home folder rather than in `<repo>/.mifal/`, so they survive removing or moving a repo.

## Event loop watchdog (#1118)

The server's lifespan runs a heartbeat task on the event loop (a beat every 0.5 s) and a small `mifal-loop-watchdog`
thread. When no beat came for 1 second or more, the loop is blocked (sync work in an `async def` path, which stalls
every request while `GET /api/health` may still answer from its thread). The thread then logs one `WARNING` to
`server.log` (logger `mifal.loop_watchdog`): how long the loop has been blocked so far and the loop thread's stack
(`sys._current_frames()`), which names the blocking function. A worker thread that holds the GIL (for example pure-Python
work in `asyncio.to_thread`) stalls the loop too, so the warning then lists the other threads that are running Python:
each as `Thread <name> (id <id>)` with its last 15 frames, after the loop stack. Threads parked in a known wait (their
innermost frame is `threading.py` `wait`, `queue.py` `get`, `selectors.py` `select`, or the thread pool's `_worker`
waiting for work) are left out. At most 20 threads are shown, and a line gives how many were left out (waiting or over
the cap). It logs again only after the loop has recovered. The thread stops with the lifespan. `GET /api/health` has `loop_lag_max_ms`: the worst lag in the last 5 minutes.

## Schema

One JSON object per line (UTF-8):

| key | type | meaning |
|---|---|---|
| `ts` | string | ISO-8601 UTC, millisecond precision |
| `level` | string | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `logger` | string | logger name, for example `mifal.runtime.engine` |
| `message` | string | the formatted message |
| `repo` | string or null | repo id, or null for the server log |
| `exc` | string, optional | traceback, when an exception was logged |

## Attribution

Loggers are shared, so a record's repo is resolved in this order:

1. an explicit `extra={"repo": id}` (the hub's per-repo lines use this);
2. the `mifal.logs.current_repo` context variable. The runtime sets it for its whole start (reindex, recovery, the
   startup line) and its loops and runs inherit it; the repo-scoped API dependency sets it for each request;
3. for a `uvicorn.access` line, the repo in the request path (`/api/repos/<id>/…`).

Records with none of these go to `server.log`.

## What a repo's log contains

- the runtime's own lines: start, recovery, sync and scheduler warnings and errors;
- one line per run event (logger `mifal.run`): `#<ticket> run <seq>: <type>: <message>`, at `WARNING` for `error` and
  `limit.hit` and `INFO` otherwise. The message is redacted like `events.jsonl`, which stays the full record of a run;
- the hub's per-repo lines (migrations, profile checks, fetch failures);
- the API requests for that repo.

## API

- `GET /api/repos/{repo}/logs?level=&q=&limit=` returns `{entries, truncated}`, newest first. `level` is a minimum level,
  `q` a case-insensitive substring and `limit` defaults to 200 (max 1000).
- `GET /api/logs` returns the same for `server.log`.

## Entry IDs and references

Every server-log line, run event (`events.jsonl`) and agent trace entry (`trace.jsonl`) carries an `id`: the first
12 hex characters of the sha256 of its kind, place and content, so the same entry always has the same ID and nothing
extra is stored. A reference is `kind:id` with kind `log`, `ev` or `tr`. Chat logs and GitHub comments are not covered.
Lines written before IDs existed have no `id` and still load.

- **Links.** Entries carry `refs` (a list of references). A `tool_result` trace entry points at its `tool_use`
  (`tr:`); a `step.finished` event points at the last entry of the step's trace; the log line made for a run event
  points at that event (`ev:`).
- **Lookup.** `GET /api/repos/{repo}/entries/{kind:id}` returns `{ref, kind, id, entry, where}` (`where` says which
  log file, or which ticket/run/step and line); 400 for a malformed reference, 404 when absent. The Logs endpoints
  take `?id=` to show one line and the lines that reference it.
- **UI.** The Logs page shows each line's ID and refs (click to filter by it, `?id=` in the URL). The trace view shows
  each entry's `tr:<id>` (click to copy) and opens `#tr-<id>` scrolled to and highlighting that entry.

## Evidence

Every brief tells the agent to state claims as `claim — evidence: <source>`, where a source is `path:line`,
`` `command` → result `` or a `tr:`/`ev:`/`log:` reference. A reviewer's `Finding` has an `evidence` list with the same
sources, shown in the findings feed and the verdict view. The format is prompt-enforced, not validated.
