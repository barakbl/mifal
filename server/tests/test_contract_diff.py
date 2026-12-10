"""Issue #624: breaking changes of a contract fragment against the repo's current API, with the callers listed."""

from __future__ import annotations

from pathlib import Path

import yaml

from mifal.api_inventory import scan
from mifal.contract_diff import analyse, breaking_changes, decision_for, find_callers
from mifal.runtime.agent_fake import fake_contracts
from mifal.schemas import ContractFragment

from test_api_inventory import make_repo


def frag(doc: dict, fmt: str = "openapi") -> ContractFragment:
    return ContractFragment(format=fmt, slug="x", content=yaml.safe_dump(doc))  # type: ignore[arg-type]


def response(props: dict, required: list[str] | None = None) -> dict:
    return {"200": {"description": "ok", "content": {"application/json": {"schema": {
        "type": "object", "required": required or [], "properties": props}}}}}


def op(responses: dict, body: dict | None = None) -> dict:
    out: dict = {"responses": responses}
    if body is not None:
        out["requestBody"] = {"content": {"application/json": {"schema": {
            "type": "object", "required": body.get("required", []), "properties": body["properties"]}}}}
    return out


def doc(paths: dict, **extra) -> dict:
    return {"openapi": "3.1.0", "info": {"title": "t", "version": "1"}, "paths": paths, **extra}


def inventory(tmp_path):
    return scan(make_repo(tmp_path))


def test_a_purely_additive_fragment_is_not_breaking(tmp_path):
    inv = inventory(tmp_path)
    new_route = doc({"/api/items/count": {"get": op(response({"n": {"type": "integer"}}))}})
    same = doc({"/api/items/{item_id}/rename": {"post": op(
        response({"id": {}, "name": {}, "tags": {}, "extra": {}}), {"properties": {"name": {}, "note": {}, "more": {}}, "required": ["name"]})}})
    assert breaking_changes(inv, [frag(new_route), frag(same)]) == []


def test_a_removed_response_field_is_breaking(tmp_path):
    inv = inventory(tmp_path)
    d = doc({"/api/items/{id}/rename": {"post": op(response({"id": {}, "name": {}}))}})  # `tags` is gone
    got = breaking_changes(inv, [frag(d)])
    assert [b.what for b in got] == ["POST /api/items/{item_id}/rename: the response field `tags` is removed"]


def test_a_new_required_request_field_and_a_removed_one_are_breaking(tmp_path):
    inv = inventory(tmp_path)
    d = doc({"/api/items/{item_id}/rename": {"post": op(
        response({"id": {}, "name": {}, "tags": {}}), {"properties": {"name": {}, "color": {}}, "required": ["name", "color"]})}})
    whats = [b.what for b in breaking_changes(inv, [frag(d)])]
    assert "POST /api/items/{item_id}/rename: the request field `color` is new and required" in whats
    assert "POST /api/items/{item_id}/rename: the request field `note` is removed" in whats


def test_x_mifal_removes_a_route_a_stream_and_a_message(tmp_path):
    inv = inventory(tmp_path)
    d = doc({}, **{"x-mifal-removes": ["GET /api/items", "/api/items/stream", "tick", "GET /api/nothing", 7]})
    assert [b.what for b in breaking_changes(inv, [frag(d)])] == [
        "GET /api/items is removed", "the stream /api/items/stream is removed", "the message `tick` is removed"]


def test_an_asyncapi_message_that_loses_a_payload_property_is_breaking(tmp_path):
    inv = inventory(tmp_path)
    inv.models.append(type(inv.models[0])(name="tick", fields=[type(inv.models[0].fields[0])(name="n"), type(inv.models[0].fields[0])(name="at")]))
    d = {"asyncapi": "3.0.0", "channels": {}, "components": {"messages": {"tick": {"payload": {"type": "object", "properties": {"n": {}}}}}}}
    assert [b.what for b in breaking_changes(inv, [frag(d, "asyncapi")])] == ["the message `tick`: the payload property `at` is removed"]


def test_callers_are_listed_and_tests_and_the_route_file_are_not(tmp_path):
    root = make_repo(tmp_path)
    (root / "web" / "src").mkdir(parents=True)
    (root / "web" / "src" / "api.ts").write_text("fetch(`/api/items/${id}/rename`)\n")
    (root / "web" / "src" / "api.test.ts").write_text("fetch('/api/items/1/rename')\n")
    (root / "scripts").mkdir()
    (root / "scripts" / "sync.sh").write_text("curl -X POST localhost/api/items/7/rename\n")
    assert find_callers(root, "/api/items/{item_id}/rename") == ["scripts/sync.sh", "web/src/api.ts"]
    inv = scan(root)
    d = doc({}, **{"x-mifal-removes": ["POST /api/items/{id}/rename"]})
    got = analyse(root, inv, [frag(d)])
    assert [b.callers for b in got] == [["scripts/sync.sh", "web/src/api.ts"]]
    title, choice, reason = decision_for(got)
    assert title.startswith("Breaking API change: /api/items/{item_id}/rename") and "removed" in choice
    assert "scripts/sync.sh" in reason and "web/src/api.ts" in reason


def test_the_fake_breaking_fragment_breaks_mifal_own_api():
    inv = scan(Path(__file__).resolve().parents[1])
    frags = [ContractFragment.model_validate(f) for f in fake_contracts("[fake:contract-breaking]")]
    got = breaking_changes(inv, frags)
    assert any(b.what == "DELETE /api/repos/{repo} is removed" for b in got)
