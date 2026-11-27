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
| `GET /whoami` | `{ip}`: the client IP after the trusted proxy rules. mifal calls it every hour and before each verify to keep the "this machine" testers entry current |
| `POST /session` | returns a session for a dedicated **non-admin** smoke user. Needs `Authorization: Bearer <smoke token>` **and** a client IP on the testers list (`401` / `403` otherwise). The admin token does not work here. Every use, allowed or denied, is logged with the IP (never the token) |

## mifal's API (what the UI uses)

`GET /api/toggles` (all services, reachable or not), `PUT /api/toggles/{repo}/{name}`, `GET /api/toggles/{repo}/{name}/history`, `GET|PUT /api/toggles/{repo}/testers`, `POST /api/toggles/{repo}/{name}/cleanup-ticket` (only for a toggle that has been `on` for 14 days or more; the ticket removes the toggle and the old code path). A service that cannot be reached is returned as `reachable: false` and does not fail the list.
