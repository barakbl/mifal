# Service mode

`mifal service` keeps `mifal serve` running in the background on macOS, as a launchd user agent. It runs
`python -m mifal serve --no-open --home H --host X --port P` **without `--reload`**, so a `git pull` or an editor save
never restarts the server in the middle of a run, and [self-update](self-update.md) works.

The default port is **4995**: מפעל typed on an old Hebrew phone keypad (4 for מ, 9 for פ, 9 for ע, 5 for ל). The dev server (`scripts/dev.sh`) stays on 8765, so both can run side by side.

Other platforms print "not supported yet" and the plain command (`mifal serve --no-open`).

`mifal ui` is a hidden, deprecated alias of `mifal serve` (it prints `mifal ui is now mifal serve` to stderr and behaves the same). Plists written before the rename still run it, and self-update re-execs the same argv, so it stays; `mifal service install` rewrites a plist with `serve`.

## Install

```sh
scripts/install.sh         # builds the web UI and syncs the server in this clone
mifal service install      # writes ~/Library/LaunchAgents/com.mifal.ui.plist and loads it
mifal service status       # running, pid, uptime, URL, version, whether self-update is available
```

`install` uses the home, host and port `mifal serve` would use (`--home`, `--host`, `--port`, else `$MIFAL_HOME` or
`~/.mifal` and the global settings). The agent has `RunAtLoad` (starts at login) and `KeepAlive` (starts again when
it exits). It runs the Python of this clone, so a self-update restart replaces the same process and launchd keeps
tracking it.

launchd starts jobs with a minimal `PATH`. `install` looks for `uv`, `git`, `gh`, `node`, `npm` and `claude` and puts
their folders in the agent's `PATH`. A tool that was not found is named by `install` and `status`; install it and
run `mifal service install` again (it is safe to repeat: the same input gives the same plist).

With the tailscale setting on, the folder of the `tailscale` command install found is in the `PATH` too. The plist always
runs the checkout's `server/.venv` Python (whichever Python ran `install`; `install` prints which one it chose, and falls
back to the running Python only when there is no venv). After a change, `install` kickstarts an agent that launchd loaded
but did not start, waits up to 30 s for `/api/health`, and exits 1 if the server never answers. With tailscale on it also
checks that the server serves the tailnet before it prints the tailnet URL (exit 1 when it does not).

A home other than `~/.mifal` gets its own agent (`com.mifal.ui.<hash of the path>`), so one home maps to one agent.

## Moving from `scripts/dev.sh` to the service

1. Stop `dev.sh` (Ctrl+C). Only one server may serve a home.
2. `scripts/install.sh` (once, or after moving the clone).
3. `mifal service install`.
4. `mifal service status` and open the URL.

Interrupted runs resume as they do after any restart. `scripts/dev.sh` now refuses `~/.mifal` and points here; pass
`--allow-real-home` to use it anyway.

## Moving an existing install to 4995

Nothing moves by itself. Saved global settings keep their port (8765 for older installs), and the plist keeps passing it.
An install with a service plist but settings that were never saved gets the plist's port saved into the global settings
once, on the first CLI call or server start, so the CLI and `mifal doctor` keep finding the server. A fresh home with no
plist gets 4995.

To move: change the port in Settings, then run `mifal service install`. It rewrites the plist from `settings.port` and
restarts the service; the server points `tailscale serve` at its own port.

## Commands

| Command | What it does |
|---|---|
| `install` | Write the plist, load it. Idempotent. |
| `uninstall` | Stop the agent, remove the plist. The home is not touched (the logs stay). |
| `start` / `stop` | Load / unload the agent. |
| `restart` | Restart the server (`launchctl kickstart -k`). |
| `status` | Running or not, pid, uptime, URL, version (short commit), self-update availability, missing tools. |
| `logs` | Tail `<home>/logs/service.log` (`-n 100`, `-f` to follow). |

Exit codes: `status` exits 3 when the agent is not installed or not running. `start`, `stop` and `restart` exit 1
when it is not installed. `install` leaves a running agent alone when the plist is unchanged; when it changed, the
server restarts to apply it (active runs are interrupted and resume).

### What `KeepAlive` means for `stop`

With `KeepAlive`, launchd starts the server again whenever it exits, so `kill <pid>` just restarts it.
`mifal service stop` unloads the agent (`launchctl bootout`), which is the way to stop it; `mifal service start`
loads it again. After a reboot or login the agent loads by itself (`RunAtLoad`) unless you uninstalled it.

## One server per home

`mifal serve` writes `<home>/server.json` (`pid`, `started_at`, `how`, `host`, `port`) and removes it on a clean exit.
If a live process already owns the home, a second `mifal serve` exits, and `mifal service install|start` says who
(pid and how it was started: `service`, `manual` or `dev --reload`) and does nothing. A file left by a crashed
process is ignored.

## Phone and other devices (Tailscale)

`mifal serve --tailscale` (or `mifal service install --tailscale`) publishes mifal on your tailnet with `tailscale serve`:
`https://<name>.ts.net:8443` is proxied to the server, which keeps binding `127.0.0.1`. The flag turns on the global
setting `tailscale_serve`, so the launchd service keeps it after restarts and self-updates.

- **What is exposed:** the whole UI and API, which can start agents and push code. Only through your tailnet.
- **Who can reach it:** a request under the `ts.net` name is served only when the `Tailscale-User-Login` header (set by
  `tailscale serve`, which strips a copy sent by the client) names an allowed login: the node's owner, plus any in the
  global setting `tailscale_allowed_logins` (add one with `mifal tailscale allow <login>`, remove with `disallow`; a
  restart applies it; the setting is kept in the home database). Anyone else gets 403 and should ask the mifal
  owner. The check does not rely on the Host header: any request carrying `Tailscale-User-Login` or `X-Forwarded-*`
  headers is treated as tailnet traffic, whatever Host it names (tagged devices have no login and are refused).
  Your tailnet ACLs apply on top. Requests on
  `localhost` / `127.0.0.1` behave as before.
- **Why serve and not funnel:** funnel puts the name on the public internet. mifal never runs it.
- **Port 8443** keeps 443 free for your other serve entries. mifal only touches its own entry (never `serve reset`).
- **Needs:** the `tailscale` CLI, a logged-in node, and HTTPS certificates enabled for the tailnet (admin console, DNS
  page). Otherwise the command fails with what to do, and nothing is served. `--tailscale` with `--host 0.0.0.0` is refused.
- `mifal tailscale status` shows the URL, the serve config and the allowed logins; the URL is also in
  `mifal service status` and `mifal doctor`.
- **Not ready at boot:** with the setting on (not the flag), a missing or logged-out Tailscale only prints a warning;
  mifal still starts on loopback, without the tailnet name. `mifal serve --tailscale` typed by hand fails instead, and
  saves the setting only after the checks pass.
- **Turn off:** `mifal tailscale off` removes the serve entry and the setting (and says so when there is none);
  run `mifal service restart` afterwards.

### The owner key and the tailnet (#1471)

Writing calls that pass a gate need the owner key (`docs/security.md`). On the tailnet that proof is your checked Tailscale
login **and** the request must have come through mifal's own entry: `mifal serve` registers `tailscale serve` with the
target `http://127.0.0.1:<port>/_ts/<secret>`; the secret is in `owner.key`, and `mifal tailscale status` hides it. An
entry made by an older mifal is replaced at the next start. Until then a phone can read but gets 401 on a gate.

## Logs

stdout and stderr go to `<home>/logs/service.log`: `mifal service logs -f`. The file is not rotated and grows
without limit; truncate it (`: > <home>/logs/service.log`) when it gets big.

If `status` says "blocked by pid N", another server (for example `dev.sh`) owns the home, so the agent's server exits
at once and launchd keeps retrying. `mifal service logs` shows the refusal. Stop the other server.

## Uninstall

`mifal service uninstall`. Repos, runs, settings and logs in the home stay.
