# Server logging

mifal writes structured, rotating logs. The webapp shows them under **Logs** in each repo.

## Files

- `<MIFAL_HOME>/logs/<repo-id>.log` has the records that belong to a repo (`mifal.log`, `tvil.log`, ...).
- `<MIFAL_HOME>/logs/server.log` has everything else, including uvicorn's own `uvicorn.error` and `uvicorn.access`.
- Each file rotates at 5 MB and keeps 5 backups (`<name>.log.1` is the newest).

Logs live in the home folder rather than in `<repo>/.mifal/`, so they survive removing or moving a repo.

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

Loggers are shared, so the repo comes from the `mifal.logs.current_repo` context variable. The runtime sets it when a
repo's engine starts (its loops and runs inherit it) and the repo-scoped API dependency sets it for each request.
Records logged outside both go to `server.log`.

## API

- `GET /api/repos/{repo}/logs?level=&q=&limit=` returns `{entries, truncated}`, newest first. `level` is a minimum level,
  `q` a case-insensitive substring and `limit` defaults to 200 (max 1000).
- `GET /api/logs` returns the same for `server.log`.
