"""Issue #624: a running app is checked against a contract fragment: REST (OpenAPI 3.1) and one SSE stream (AsyncAPI 3)."""

from __future__ import annotations

import asyncio
import functools
import json

import httpx
import yaml
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from mifal.runtime.agent_fake import fake_contracts
from mifal.runtime.contract_check import validate


def sync(fn):
    """Run an async test to completion (the suite has no async plugin)."""
    @functools.wraps(fn)
    def wrapper() -> None:
        asyncio.run(fn())

    return wrapper


def docs(marker: str) -> list[dict]:
    return [yaml.safe_load(f["content"]) for f in fake_contracts(marker)]


def make_app(items: dict | None = None, ticks: list | None = None, status: int = 200) -> FastAPI:
    app = FastAPI()
    body = items if items is not None else {"items": [{"id": 1, "name": "one"}]}

    @app.get("/fake/items")
    def get_items():
        from fastapi.responses import JSONResponse

        return JSONResponse(body, status_code=status)

    @app.get("/fake/stream")
    async def stream():
        async def gen():
            for t in ticks if ticks is not None else [{"n": 1}, {"n": 2}]:
                yield f"data: {json.dumps(t)}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    return app


async def check(app: FastAPI, marker: str):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as client:
        return await validate(client, docs(marker))


@sync
async def test_a_matching_app_passes_rest_and_sse():
    rep = await check(make_app(), "[fake:contract] [fake:contract-sse]")
    assert rep.ok, rep.mismatches
    assert rep.checked == ["GET /fake/items", "STREAM /fake/stream"]
    assert "Contract matches (2 check(s))" in rep.summary()


@sync
async def test_a_wrong_field_type_fails_with_the_route_and_the_reason():
    rep = await check(make_app(items={"items": [{"id": "one", "name": "one"}]}), "[fake:contract]")
    assert not rep.ok
    assert rep.mismatches[0].startswith("GET /fake/items: the 200 response does not match the schema")
    assert "items/0/id" in rep.mismatches[0]


@sync
async def test_a_missing_key_against_the_example_and_an_undeclared_status_fail():
    rep = await check(make_app(items={"items": [], "extra": 1}), "[fake:contract]")
    assert rep.mismatches == ["GET /fake/items: the response keys differ from the example's (extra)"]
    rep = await check(make_app(items={"detail": "boom"}, status=500), "[fake:contract]")
    assert rep.mismatches == ["GET /fake/items: status 500 is not declared (declared: 200)"]


@sync
async def test_a_missing_route_fails():
    rep = await check(FastAPI(), "[fake:contract]")
    assert rep.mismatches == ["GET /fake/items: status 404 is not declared (declared: 200)"]


@sync
async def test_a_stream_message_that_does_not_match_fails():
    rep = await check(make_app(ticks=[{"n": 1}, {"n": "two"}]), "[fake:contract-sse]")
    assert len(rep.mismatches) == 1 and rep.mismatches[0].startswith("STREAM /fake/stream: a message does not match any declared payload")
    rep = await check(make_app(ticks=[]), "[fake:contract-sse]")
    assert rep.mismatches == ["STREAM /fake/stream: the stream sent no message to check"]


@sync
async def test_the_fragments_own_examples_must_fit_its_schemas_and_post_needs_an_example():
    bad_sse = docs("[fake:contract-sse]")[0]
    bad_sse["components"]["messages"]["tick"]["examples"] = [{"payload": {"n": "x"}}]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://app") as client:
        rep = await validate(client, [bad_sse])
    assert any("an example of `tick` does not match its payload schema" in m for m in rep.mismatches)
    post = {"openapi": "3.1.0", "paths": {"/fake/items": {"post": {
        "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
        "responses": {"201": {"description": "made"}}}}}}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://app") as client:
        rep = await validate(client, [post, {"title": "neither"}])
    assert rep.mismatches == ["POST /fake/items: the fragment gives no request example",
                              "a fragment is neither OpenAPI 3.x nor AsyncAPI 3.x"]


@sync
async def test_websocket_and_queue_channels_are_not_checked():
    d = docs("[fake:contract-sse]")[0]
    d["channels"]["queue"] = {"address": "orders.created", "messages": {"tick": {"$ref": "#/components/messages/tick"}}}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://app") as client:
        rep = await validate(client, [d])
    assert rep.ok and rep.not_checked == ["orders.created (WebSocket or queue)"]
    assert "not checked: orders.created" in rep.summary()
