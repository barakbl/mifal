from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mifal_toggles import Base, Settings, install, is_on  # noqa: E402

ADMIN = "admin-token-0123456789"
SMOKE = "smoke-token-0123456789"
PROXY = "10.0.0.1"


def make_app(trusted: str = "10.0.0.0/8") -> tuple[FastAPI, sessionmaker]:
    from mifal_toggles.settings import parse_networks

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sm = sessionmaker(engine, expire_on_commit=False)
    app = FastAPI()
    install(app, sm, Settings(admin_token=ADMIN, smoke_token=SMOKE, trusted_proxies=parse_networks(trusted)))

    @app.get("/feature/{name}")
    def feature(name: str, request: Request) -> dict:
        return {"on": is_on(request, name)}

    return app, sm


@pytest.fixture
def app_sm():
    return make_app()


def client(app: FastAPI, peer: str = "203.0.113.9") -> TestClient:
    return TestClient(app, client=(peer, 50000))


@pytest.fixture
def api(app_sm):
    return client(app_sm[0])


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {ADMIN}"}
