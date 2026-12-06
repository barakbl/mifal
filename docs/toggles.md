# Feature toggles (contract)

mifal manages the feature toggles of every service that has a prod. Each service implements the small HTTP contract below under `/__mifal/`. mifal reads `.mifal/prod/prod.yaml` in the repo (format owned by the prod-verify epic, #114/#116), proxies to the service and shows all toggles on the global **Toggles** screen. A FastAPI reference implementation is in `contrib/toggles-fastapi/`.

## prod.yaml fields mifal reads

```yaml
toggles:
  base_url: https://app.example.com   # the service; the contract lives at <base_url>/__mifal/
  admin_token_env: MIFAL_TOGGLES_APP_ADMIN_TOKEN   # name of the env var that holds the admin token
  smoke_token_env: MIFAL_TOGGLES_APP_SMOKE_TOKEN   # optional: used by verify to open a smoke session
```

Only env var **names** are stored, and a name must start with `MIFAL_TOGGLES_` (the file is repo-controlled, so mifal never reads other variables such as its own API keys for it). mifal resolves the value from the repo's `.env`, then its own environment. Tokens never reach the browser, API responses or logs.

## Toggle model

| field | type | notes |
|---|---|---|
| `name` | string | `[A-Za-z0-9][A-Za-z0-9_.-]{0,99}`, unique |
| `description` | string | |
| `state` | `off` \| `testers` \| `on` | default `off` |
| `ticket`, `pr` | int or null | the issue and PR that introduced the toggle |
| `created_at`, `changed_at` | ISO 8601 UTC | |
| `changed_by` | string | the actor of the last change |

Each change is kept as a history entry: `{at, by, from_state, to_state, description}` (`from_state` is null for the creation).

## Evaluation

- `on`: on for everyone.
- `testers`: on only for clients whose IP is on the testers allowlist.
- `off`: on for nobody.
- A toggle that does not exist evaluates as **off**.

The client IP is the TCP peer, unless the peer is a trusted proxy. For a trusted peer the service walks `X-Forwarded-For` from the right and uses the first hop that is not itself trusted (a header sent by an untrusted peer is ignored, since the client controls it). Trusted proxies are configured on the service (`MIFAL_TRUSTED_PROXIES`, comma separated CIDRs).

## Endpoints

Base path `/__mifal`. Every endpoint except `POST /session` requires `Authorization: Bearer <admin token>`. Errors: `401` bad or missing token, `403` IP not allowed, `404` unknown toggle, `422` invalid body. A service with no admin token configured rejects everything (fail closed).

| endpoint | purpose |
|---|---|
| `GET /toggles` | list all toggles (model above) |
| `PUT /toggles/{name}` | upsert. Body `{state?, description?, ticket?, pr?}`. Creates the toggle as `off`. Optional header `X-Mifal-Actor` becomes `changed_by`. Appends a history entry when the state or description changes. Returns the toggle |
| `GET /toggles/{name}/history` | history entries, newest first |
| `GET /testers` | the IP allowlist: `[{ip, label}]` |
| `PUT /testers` | replace the list. Body `{testers: [{ip, label}]}`. `422` for an invalid IP |
| `GET /whoami` | `{ip}`: the client IP after the trusted proxy rules. mifal calls it every hour, on the first toggles list and from the Testers panel button (`POST /api/toggles/{repo}/testers/machine`) to keep the "this machine" testers entry current |
| `POST /session` | returns a session for a dedicated **non-admin** smoke user. Needs `Authorization: Bearer <smoke token>` **and** a client IP on the testers list (`401` / `403` otherwise). The admin token does not work here. Every use, allowed or denied, is logged with the IP (never the token) |

## mifal's API (what the UI uses)

`GET /api/toggles` (all services, reachable or not), `PUT /api/toggles/{repo}/{name}`, `GET /api/toggles/{repo}/{name}/history`, `GET|PUT /api/toggles/{repo}/testers`, `POST /api/toggles/{repo}/{name}/cleanup-ticket` (only for a toggle that has been `on` for 14 days or more; the ticket removes the toggle and the old code path). A service that cannot be reached is returned as `reachable: false` and does not fail the list.

`GET /api/repos/{repo}/prod/toggles-setup` (the card's state), `POST .../toggles-setup` (the **Add feature toggle support** button), `POST .../toggles-setup/check` (**Check again**) and `POST .../toggles-setup/reveal` (`{which: "admin" | "smoke"}`: the one-click token copy, `Cache-Control: no-store`, refused once the service is connected). See the next section.

## Adding toggle support to a service

A service has toggles only when it hosts the `/__mifal/` contract. The **Feature toggles** card in the repo's **Production** section (Settings) gets it there and tracks the work until mifal can talk to the service in prod. Its state is worked out from what mifal can see each time. There is no stored "done" flag.

| State | What mifal sees |
|---|---|
| **Not set up** | no `toggles` in `prod.yaml` and no setup ticket. The card shows the button. |
| **Ticket open #N** | the setup ticket is open. The card shows its run state and links to it. |
| **Merged, waiting for deploy** | the ticket closed with a merged PR, but no ok deploy in the release log (or verify run of the ticket) has that commit yet. |
| **Deployed, cannot connect** | the commit is live, but the check fails: `401` (the admin token is not set in prod), `404` (the router is not mounted), or unreachable. The card shows the reason and what to do. |
| **Connected** | `GET /__mifal/whoami` and `GET /__mifal/toggles` pass with the admin token. The service shows on the Toggles page and the card shows the toggle count. |

A repo whose service already answers shows **Connected** straight away.

**The button** (only in Not set up) looks at the repo read-only (`pyproject.toml` / `requirements*.txt`, also under `server/`, `backend/`, `api/`): FastAPI + SQLAlchemy uses the reference module `contrib/toggles-fastapi/`; any other stack implements the contract from this page in its own language. It then:

1. opens **one** setup ticket on the repo's default workflow, in **Ready**, with the marker `<!-- mifal:toggle-setup -->` and the label `mifal:toggle:no` (the setup is not behind a toggle). The criteria: the router mounted, the three tables through the repo's migrations, `is_on(request, name)` exported, a non-admin smoke user and `mint_session`, `MIFAL_ADMIN_TOKEN` / `MIFAL_SMOKE_TOKEN` / `MIFAL_TRUSTED_PROXIES` read from the environment and added to the deploy config with no values, a public `GET /api/features` that returns the names that are on for the caller (same IP rules) plus a small web helper if there is a frontend, tests that check every endpoint and error code, and docs;
2. generates two random tokens into the repo's `.env` as `MIFAL_TOGGLES_<REPO>_ADMIN_TOKEN` and `MIFAL_TOGGLES_<REPO>_SMOKE_TOKEN` (mode 600, never rotated by a second click) and adds the names to `env_allow`. The tokens never go in the ticket, an API answer, a log or GitHub, except the copy action;
3. fills `toggles:` in `prod.yaml` (`base_url` defaults to the prod `url`, plus the two env var names).

The card then shows the prod step: set `MIFAL_ADMIN_TOKEN` and `MIFAL_SMOKE_TOKEN` in prod's environment (each has a copy button that fetches the value on click and never shows it), and set `MIFAL_TRUSTED_PROXIES`. Setting them is yours: mifal does not touch prod's environment. Clicking twice, or with a setup ticket open, opens no second ticket.

**The planner rule.** While a repo is in any state before **Connected**, the planner gives its tickets **no toggle**, whatever the ticket form says. The plan says why ("feature toggles are being set up in #N"). It uses the same override as the ticket form's **No**, and nothing waits. The Coder brief no longer tells a feature ticket to add the contract.

**Checks.** The check runs on **Check again**, after every verify run, and hourly with the `whoami` refresh. The result is cached for a minute.

## mifal's own toggles

mifal has no prod, so its own features cannot sit behind a service's `/__mifal/` contract. They use the **same model**
(name, description, state, ticket, PR, history, the 14-day cleanup ticket), backed by the hub database instead.

- **Store.** `mifal_toggles` (`name`, `description`, `state`, `ticket`, `pr`, `created_at`, `changed_at`, `changed_by`) and
  `mifal_toggle_history` (`name`, `at`, `by`, `from_state`, `to_state`, `description`) in `~/.mifal/mifal.db`. `state` is `off` or
  `on`: mifal is one machine, so there is no `testers`. An unknown name evaluates **off**.
- **Registry.** `server/src/mifal/features.py` declares every toggle in `FEATURES`:
  `Feature("mifal-156-followups-grouped", "Follow-ups grouped by ticket, ...", ticket=156, pr=162)`. When a home database is
  opened, a declared toggle that is missing is created **Off** (history "created from features.py"), and the ticket, PR and an
  empty description are refreshed from the code; a state is never touched. A toggle in the table that is no longer declared
  shows as **Removed from code** and can be deleted (`DELETE /api/features/{name}`, 409 while it is still declared).
- **Helpers.**
  - Server: `features.is_on(name, home=None) -> bool`. It is cached per home and refreshed on every change made in the same process (a single-process assumption: a change by another process, such as a second CLI, shows after a restart); `home` defaults to
    `$MIFAL_HOME` / `~/.mifal`, and code that has one passes it (`features.is_on("mifal-139-skill-buttons", home)`).
  - Web: `useFeature(name): boolean | null` (`web/src/features/toggles/useFeature.ts`): `null` while loading, `false` when
    off, unknown or unreadable. It reads `GET /api/features` through one shared query, which a `features` server event
    invalidates when a toggle changes. The old path is the default, so treat `null` like `false`.
- **API** (the new routes, not a reserved repo id on `/api/toggles`): `GET /api/features` → `{toggles, new}` (each toggle is a
  `ToggleView` plus `declared` and `cleanup`), `PUT /api/features/{name}` (`state` `off|on` and/or `description`; `testers` is a
  422), `GET /api/features/{name}/history`, `DELETE /api/features/{name}`, `POST /api/features/seen` and
  `POST /api/features/{name}/cleanup-ticket` (409 before 14 days On; the ticket opens in the registered repo whose folder is
  mifal's own checkout, or the `repo` of the request body).
- **Toggles page.** The first section, **mifal (this server)**, is always there, even when no service has a prod. It has the
  same table, switch (Off / On), history drawer and "Create cleanup ticket" action as a service, with each toggle's description,
  ticket and PR links and its age. A change applies at once, without the confirmation a live service asks for.
- **New features.** A declared toggle created since the Toggles page was last opened puts a dot on the "Toggles" nav item and is
  listed under **New** in the section; opening the page marks them seen. Where a feature replaces a page, that page shows a
  dismissible one-line notice while the feature is off ("Grouped Follow-ups is available. Turn it on", linking to the toggle).
- **Migration.** The first seven toggles were `GlobalSettings` booleans (`skill_buttons`, `telegram_skills`, `skill_updates`,
  `brain_evidence`, `followups_grouped`, `followups_chat`, `umbrellas`). On first start `features.migrate_settings` moves each
  key to its toggle with its current value, records the history entry "migrated from the setting `<key>`", and removes the key
  from the stored settings (no key left means nothing to do, so it is idempotent). Settings files that still carry the keys load
  without error. `features.downgrade_settings` is the reverse for a rollback to a build that still reads the settings: it writes
  every toggle's state back as the boolean (the next start migrates it again, the setting being the newer value). To run it by hand:
  `cd server && uv run python -c "from mifal.home import open_home, home_engine; from mifal.features import downgrade_settings; print(downgrade_settings(home_engine(open_home())))"`.
- **Cleanup.** After 14 days On, **Create cleanup ticket** opens a mifal ticket that removes the toggle and its old code path.
  Remove the `Feature` line from `FEATURES` in that ticket, then delete the leftover toggle from the page.
- **Agents.** For mifal's own repo the Coder's brief says: declare the toggle in `features.py` with its ticket, use
  `features.is_on("<name>")` / `useFeature("<name>")`, keep the old path as the default, and skip `smoke/tickets/<n>.spec.ts`
  (no prod). The reviewer checks the same. The repo counts as mifal's own when it has `server/src/mifal/features.py`.

## How agents use toggles

- **Planner.** The structured plan has `toggle: {name, reason} | null`. A change to what users see or do gets a toggle named `<repo>-<ticket>-<slug>`; fixes, refactors and infra changes get `null`. The plan also has `migration` (true or false) and a one-line `migration_reason`.
- **Ticket form override.** The "New ticket" dialog has **Behind a toggle**: Auto (the planner decides), Yes or No. Yes and No are stored as the issue label `mifal:toggle:yes` / `mifal:toggle:no`, and after planning the runtime forces the plan to match: No clears `toggle`, Yes fills in a name from the ticket when the planner gave none.
- **Coder.** When the plan has a toggle, the Coder's brief says: put the new path behind `is_on(request, "<name>")` with the old path as the default; use the repo's toggle helper (adding the contract to a repo is the setup ticket's job, see "Adding toggle support to a service"); register the toggle so the service creates it Off on deploy; write `smoke/tickets/<n>.spec.ts` for the new feature with the smoke fixtures (`docs/smoke.md`). Without a toggle in the plan the brief has no such section.
- **Code review.** The reviewer's brief checks that the toggle is used where planned, that the old path is still the default, and that the ticket's smoke test exists. A miss is a `blocking` finding.
- **Until connected.** No toggle is planned for a repo whose toggle service is not connected (see above).
- **Cleanup.** Turning the toggle on for good, and removing it and the old path, is a separate cleanup ticket (see above). When `smoke/tickets/<ticket>.spec.ts` exists on the default branch, the cleanup ticket has a Smoke test section: move the spec into `smoke/flows/<slug>.spec.ts` as a lasting flow, rewritten for the toggle-free path (no `toggle` checks, no skips for Off), or delete it if an existing flow already covers the feature, and remove the ticket spec. When the toggle has no ticket number, the section says to search `smoke/tickets/` for specs that use the toggle name. The cleanup run's reviewer checks it. The Toggles page lists orphan ticket specs (toggle gone, or On for more than 14 days).
