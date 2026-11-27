"""A fake toggle service: the FastAPI reference module (contrib/toggles-fastapi) on a SQLite file.

Used by the server tests (served on a real socket in a thread) and by the Playwright e2e run:
`python tests/fake_toggle_service.py <port> <db-file>` seeds a few toggles and serves them until killed."""

from __future__ import annotations

import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONTRIB = Path(__file__).resolve().parents[2] / "contrib" / "toggles-fastapi"
if str(CONTRIB) not in sys.path:
    sys.path.insert(0, str(CONTRIB))

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from mifal_toggles import Base, Settings, Toggle, install  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

ADMIN_TOKEN = "fake-admin-token-0123456789abcdef"
SMOKE_TOKEN = "fake-smoke-token-0123456789abcdef"


def build_app(db_file: Path | str, seed: bool = True) -> FastAPI:
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sm = sessionmaker(engine, expire_on_commit=False)
    if seed:
        now = datetime.now(timezone.utc)
        with sm() as db:
            if db.get(Toggle, "new-checkout") is None:
                db.add(Toggle(name="new-checkout", description="Redesigned checkout", state="off", ticket=7, pr=8,
                              created_at=now - timedelta(days=3), changed_at=now - timedelta(days=3), changed_by="seed"))
                db.add(Toggle(name="dark-mode", description="Dark mode everywhere", state="on", ticket=3, pr=4,
                              created_at=now - timedelta(days=40), changed_at=now - timedelta(days=20), changed_by="seed"))
                db.commit()
    app = FastAPI()
    install(app, sm, Settings(admin_token=ADMIN_TOKEN, smoke_token=SMOKE_TOKEN))
    return app


class Served:
    """The app on 127.0.0.1:<port> in a background thread (context manager)."""

    def __init__(self, app: FastAPI, port: int = 0) -> None:
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> "Served":
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)
        assert self.server.started, "the fake toggle service did not start"
        return self

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}"

    def __exit__(self, *exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


if __name__ == "__main__":
    uvicorn.run(build_app(sys.argv[2]), host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
