"""Issue #624: the inventory of a repo's current API and its conventions (routes, streams, messages), cached per sha."""

from __future__ import annotations

from pathlib import Path

from mifal import api_inventory
from mifal.api_inventory import build_inventory, render, scan

SERVER = Path(__file__).resolve().parents[1]

APP = '''\
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/items")


class ItemIn(BaseModel):
    name: str
    note: str = ""


class Item(BaseModel):
    id: int
    name: str
    tags: list[str] = Field(default_factory=list)


class TickEvent(BaseModel):
    type: Literal["tick", "tock"]


@router.get("", response_model=list[Item])
def list_items(limit: int = Query(10), offset: int = Query(0)):
    return []


@router.post("/{item_id}/rename", response_model=Item)
def rename(item_id: int, body: ItemIn):
    raise HTTPException(404, "no such item")


@router.get("/stream")
async def stream():
    return StreamingResponse(iter(()), media_type="text/event-stream")


app = FastAPI()
app.include_router(router)
'''


def make_repo(tmp_path: Path) -> Path:
    (tmp_path / "svc").mkdir(parents=True)
    (tmp_path / "svc" / "app.py").write_text(APP)
    (tmp_path / "svc" / "test_app.py").write_text("from fastapi import APIRouter\nr = APIRouter()\n@r.get('/hidden')\ndef h(): ...\n")
    return tmp_path


def test_scan_finds_routes_streams_models_and_conventions(tmp_path):
    inv = scan(make_repo(tmp_path), "abc1234")
    routes = {(r.method, r.path): r for r in inv.routes}
    assert ("GET", "/api/items") in routes and ("POST", "/api/items/{item_id}/rename") in routes
    assert ("GET", "/hidden") not in routes  # test files are not the API
    assert routes[("POST", "/api/items/{item_id}/rename")].request == "ItemIn"
    assert routes[("POST", "/api/items/{item_id}/rename")].response == "Item"
    assert routes[("POST", "/api/items/{item_id}/rename")].params == ["item_id"]
    assert [(s.kind, s.path) for s in inv.streams] == [("sse", "/api/items/stream")]
    item = next(m for m in inv.models if m.name == "Item")
    assert [(f.name, f.required) for f in item.fields] == [("id", True), ("name", True), ("tags", False)]
    assert inv.messages == ["tick", "tock"]
    assert "detail" in inv.conventions.error_format
    assert "`limit`" in inv.conventions.pagination and "`offset`" in inv.conventions.pagination
    assert inv.conventions.naming.startswith("single-word paths") and "snake_case fields" in inv.conventions.naming


def test_a_shipped_openapi_wins_over_the_code_scan(tmp_path):
    root = make_repo(tmp_path)
    (root / "docs" / "api").mkdir(parents=True)
    (root / "docs" / "api" / "openapi.json").write_text('{"paths": {"/v1/x/{id}": {"get": {}, "post": {}}}}')
    inv = scan(root)
    assert inv.source == "openapi" and [(r.method, r.path) for r in inv.routes] == [("GET", "/v1/x/{id}"), ("POST", "/v1/x/{id}")]


def test_a_repo_without_python_has_an_empty_inventory(tmp_path):
    (tmp_path / "index.js").write_text("console.log(1)\n")
    inv = scan(tmp_path)
    assert inv.routes == [] and inv.streams == [] and inv.messages == []
    assert render(inv) == ""


def test_mifal_own_api_is_found():
    inv = scan(SERVER)
    paths = {(r.method, r.path) for r in inv.routes}
    assert ("GET", "/api/repos") in paths and ("GET", "/api/health") in paths
    assert any(s.kind == "sse" and s.path == "/api/events" for s in inv.streams)
    assert '"detail"' in inv.conventions.error_format
    assert "Host and Origin checks in middleware" in inv.conventions.authentication
    assert "kebab" in inv.conventions.naming
    text = render(inv, cap=3000)
    assert "GET /api/repos" in text and len(text) <= 3100


def test_the_cache_is_reused_for_the_same_sha_and_rebuilt_for_a_new_one(tmp_path, monkeypatch):
    code = make_repo(tmp_path / "code")
    cache = tmp_path / "cache"
    calls: list[str] = []
    real = api_inventory.scan
    monkeypatch.setattr(api_inventory, "scan", lambda root, sha="": calls.append(sha) or real(root, sha))
    first = build_inventory(code, "abc1234", cache)
    assert api_inventory.cache_path(cache, "abc1234").is_file()
    again = build_inventory(code, "abc1234", cache)
    assert calls == ["abc1234"] and again == first
    build_inventory(code, "def5678", cache)
    assert calls == ["abc1234", "def5678"]
    api_inventory.cache_path(cache, "abc1234").write_text("not json")  # a broken cache is rebuilt
    assert build_inventory(code, "abc1234", cache) == first and calls[-1] == "abc1234"


def test_no_sha_means_no_cache(tmp_path):
    code = make_repo(tmp_path / "code")
    build_inventory(code, "", tmp_path / "cache")
    assert not (tmp_path / "cache" / ".mifal").exists()
