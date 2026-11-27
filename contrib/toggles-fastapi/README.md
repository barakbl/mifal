# mifal-toggles (FastAPI)

Reference implementation of the mifal feature toggle contract ([docs/toggles.md](../../docs/toggles.md)): the `/__mifal/` router, SQLAlchemy tables, an Alembic migration and an `is_on(request, name)` helper.

## Add it to a service

1. Install: `pip install ./contrib/toggles-fastapi` (or copy `mifal_toggles/` into the service).
2. Create the tables. Copy `alembic/versions/0001_toggles.py` into your migrations (set its `down_revision` to your head) and run `alembic upgrade head`. `alembic downgrade` drops the three tables.
3. Configure through the environment:
   - `MIFAL_ADMIN_TOKEN`: admin token for every `/__mifal/` endpoint except `/session`. Empty means everything is rejected.
   - `MIFAL_SMOKE_TOKEN`: token for `POST /__mifal/session`.
   - `MIFAL_TRUSTED_PROXIES`: CIDRs of your reverse proxies (for example `10.0.0.0/8,127.0.0.1`). Without it the TCP peer is the client IP.
4. Mount it:

```python
from mifal_toggles import Settings, install

def mint_smoke_session() -> dict:
    # sign in the dedicated NON-ADMIN smoke user and return what the client needs (cookie value, JWT, ...)
    return {"user": "smoke", "token": create_token_for("smoke")}

install(app, SessionLocal, Settings.from_env(mint_session=mint_smoke_session))
```

5. Use a toggle in a handler:

```python
from mifal_toggles import is_on

@app.get("/checkout")
def checkout(request: Request):
    if is_on(request, "new-checkout"):
        ...
```

`is_on` is `on` for everyone, `testers` for allowlisted IPs only, `off` and unknown toggles for nobody.

6. Register the service in `.mifal/prod/prod.yaml` (`toggles.base_url`, `admin_token_env`, `smoke_token_env`).

Make sure your proxy sets `X-Forwarded-For` and that the service port is not reachable except through it.

## Tests

`cd server && uv run pytest ../contrib/toggles-fastapi/tests` (needs `sqlalchemy` and `alembic`, both in the server dev group).
