"""Global workflow types (docs/workflows.md §3): built-ins, create/patch/delete, in-use guard, events."""

from __future__ import annotations

from api_helpers import R
from conftest import wf_body

T = "/api/workflow-types"
OPS = {"name": "Ops", "icon": "wrench", "color": "teal"}


def by_id(client) -> dict[str, dict]:
    return {t["id"]: t for t in client.get(T).json()}


def test_builtins_are_listed_first(client):
    items = client.get(T).json()
    assert [t["id"] for t in items[:2]] == ["dev", "input"]
    dev, inp = items[0], items[1]
    assert (dev["name"], dev["icon"], dev["color"], dev["builtin"], dev["has_template"]) == (
        "Development", "code", "blue", True, True
    )
    assert (inp["icon"], inp["color"], inp["builtin"], inp["has_template"]) == ("gauge", "amber", True, True)


def test_create_slugs_the_id_from_the_name(client):
    r = client.post(T, json={"name": "Ops & Infra!", **{k: v for k, v in OPS.items() if k != "name"}})
    assert r.status_code == 201
    t = r.json()
    assert t["id"] == "ops-infra" and t["builtin"] is False and t["has_template"] is False
    assert by_id(client)["ops-infra"]["name"] == "Ops & Infra!"


def test_create_with_explicit_id_and_conflicts(client):
    assert client.post(T, json={**OPS, "id": "ops"}).status_code == 201
    assert client.post(T, json={**OPS, "id": "ops"}).status_code == 409
    assert client.post(T, json={**OPS, "id": "dev"}).status_code == 409
    assert client.post(T, json=OPS).status_code == 409  # slug "ops" again


def test_create_validation_422(client):
    assert client.post(T, json={**OPS, "icon": "not-an-icon"}).status_code == 422
    assert client.post(T, json={**OPS, "color": "chartreuse"}).status_code == 422
    assert client.post(T, json={**OPS, "name": ""}).status_code == 422
    assert client.post(T, json={**OPS, "name": "x" * 41}).status_code == 422
    assert client.post(T, json={**OPS, "id": "Bad Id"}).status_code == 422
    assert client.post(T, json={"name": "!!!", "icon": "code", "color": "blue"}).status_code in (201, 422)


def test_builtins_are_editable_but_locked(client):
    r = client.patch(f"{T}/dev", json={"name": "Dev", "icon": "rocket", "color": "violet"})
    assert r.status_code == 200
    assert (r.json()["name"], r.json()["icon"], r.json()["color"], r.json()["builtin"]) == ("Dev", "rocket", "violet", True)
    assert by_id(client)["dev"]["name"] == "Dev"
    r = client.delete(f"{T}/dev")
    assert r.status_code == 409 and r.json()["reason"] == "type_builtin"
    assert client.delete(f"{T}/input").status_code == 409
    assert "dev" in by_id(client)


def test_patch_custom_type_partial(client):
    client.post(T, json={**OPS, "id": "ops"})
    r = client.patch(f"{T}/ops", json={"color": "red"})
    assert r.status_code == 200
    assert (r.json()["name"], r.json()["icon"], r.json()["color"]) == ("Ops", "wrench", "red")
    assert client.patch(f"{T}/ops", json={"icon": "nope"}).status_code == 422
    assert client.patch(f"{T}/nope", json={"name": "x"}).status_code == 404


def test_delete_unused_custom_type(client):
    client.post(T, json={**OPS, "id": "ops"})
    assert client.delete(f"{T}/ops").status_code == 204
    assert "ops" not in by_id(client)
    assert client.delete(f"{T}/ops").status_code == 404


def test_delete_in_use_is_409_with_used_by(client):
    client.post(T, json={**OPS, "id": "ops"})
    assert client.post(f"{R}/workflows", json={**wf_body("o"), "type": "ops"}).status_code == 201
    r = client.delete(f"{T}/ops")
    assert r.status_code == 409
    body = r.json()
    assert body["reason"] == "type_in_use" and body["used_by"] == [{"repo": "test", "workflow": "o"}]
    assert "ops" in by_id(client)
    # moving the workflow to another type frees it
    assert client.patch(f"{R}/workflows/o", json={"type": "dev"}).status_code == 200
    assert client.delete(f"{T}/ops").status_code == 204


def test_type_changes_publish_a_global_types_event(client):
    bus = client.app.state.hub.bus
    q = bus.subscribe()
    try:
        client.post(T, json={**OPS, "id": "ops"})
        client.patch(f"{T}/ops", json={"name": "Operations"})
        client.delete(f"{T}/ops")
        got = []
        while not q.empty():
            got.append(q.get_nowait())
    finally:
        bus.unsubscribe(q)
    assert [e for e in got if e.get("type") == "types"] == [{"type": "types"}] * 3
