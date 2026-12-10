"""Check a running app against a contract fragment (issue #624).

`validate(client, docs)` takes an `httpx.AsyncClient` (a real base URL in the step, an ASGI transport in tests). OpenAPI
3.1: every operation is called with the fragment's request example; the status must be one the fragment declares and the
body must match its JSON Schema (and the example's keys, when the response has an example). AsyncAPI 3: a channel whose
address is an HTTP path is an SSE stream: it is read, and each `data:` message must match a message payload schema.
WebSocket and queue channels are listed as not checked. The fragment's own examples must match its schemas too.
Every mismatch is one line, `METHOD /path: reason`."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
import jsonschema

STREAM_MAX_MESSAGES = 20
STREAM_DEADLINE_S = 10.0
REQUEST_DEADLINE_S = 30.0
_METHODS = ("get", "post", "put", "patch", "delete")


@dataclass
class Report:
    mismatches: list[str] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches

    def summary(self) -> str:
        n = len(self.checked)
        if self.mismatches:
            return f"{len(self.mismatches)} mismatch(es) against the contract in {n} check(s)"
        note = f"; not checked: {', '.join(self.not_checked)}" if self.not_checked else ""
        return f"Contract matches ({n} check(s)){note}"


def _ref(doc: dict[str, Any], node: Any) -> Any:
    for _ in range(8):
        if not (isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/")):
            return node
        cur: Any = doc
        for part in node["$ref"][2:].split("/"):
            cur = cur.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(cur, dict) else None
        node = cur
    return node


def _errors(doc: dict[str, Any], schema: Any, instance: Any) -> list[str]:
    """Why `instance` does not match `schema` (`$ref`s into the fragment's `components` resolve)."""
    if not isinstance(schema, dict):
        return []
    full = {**schema, "components": doc.get("components", {})} if "components" in doc else schema
    try:
        validator = jsonschema.Draft202012Validator(full)
        found = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    except jsonschema.SchemaError as exc:
        return [f"the schema is invalid: {exc.message}"]
    except Exception as exc:  # noqa: BLE001  an unresolvable $ref and the like: a fragment mistake, not a crash
        return [f"the schema cannot be applied: {exc}"]
    return [(("/".join(str(p) for p in e.absolute_path) + ": ") if e.absolute_path else "") + e.message[:200] for e in found[:5]]


def _example(doc: dict[str, Any], holder: Any) -> tuple[bool, Any]:
    """(found, value): the first JSON example of a request body or a response."""
    holder = _ref(doc, holder)
    content = holder.get("content") if isinstance(holder, dict) else None
    if not isinstance(content, dict):
        return False, None
    media = _ref(doc, content.get("application/json") or next(iter(content.values()), None))
    if not isinstance(media, dict):
        return False, None
    if "example" in media:
        return True, media["example"]
    examples = media.get("examples")
    if isinstance(examples, dict):
        for ex in examples.values():
            ex = _ref(doc, ex)
            if isinstance(ex, dict) and "value" in ex:
                return True, ex["value"]
    schema = _ref(doc, media.get("schema"))
    if isinstance(schema, dict):
        if "example" in schema:
            return True, schema["example"]
        if isinstance(schema.get("examples"), list) and schema["examples"]:
            return True, schema["examples"][0]
    return False, None


def _schema(doc: dict[str, Any], holder: Any) -> Any:
    holder = _ref(doc, holder)
    content = holder.get("content") if isinstance(holder, dict) else None
    if not isinstance(content, dict):
        return None
    media = _ref(doc, content.get("application/json") or next(iter(content.values()), None))
    return media.get("schema") if isinstance(media, dict) else None


def _param_value(doc: dict[str, Any], p: dict[str, Any]) -> Any:
    if "example" in p:
        return p["example"]
    schema = _ref(doc, p.get("schema")) or {}
    for key in ("example", "default"):
        if key in schema:
            return schema[key]
    if isinstance(schema.get("examples"), list) and schema["examples"]:
        return schema["examples"][0]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]
    return 1 if schema.get("type") in ("integer", "number") else "x"


def _status_ok(code: int, declared: list[str]) -> bool:
    return any(str(code) == d or (len(d) == 3 and d[1:].upper() == "XX" and d[0] == str(code)[0]) or d == "default" for d in declared)


async def _openapi(client: httpx.AsyncClient, doc: dict[str, Any], rep: Report) -> None:
    paths = doc.get("paths")
    for path, item in (paths or {}).items() if isinstance(paths, dict) else []:
        item = _ref(doc, item)
        if not isinstance(item, dict):
            continue
        for method in _METHODS:
            op = _ref(doc, item.get(method))
            if not isinstance(op, dict):
                continue
            label = f"{method.upper()} {path}"
            params = [_ref(doc, p) for p in [*(item.get("parameters") or []), *(op.get("parameters") or [])]]
            params = [p for p in params if isinstance(p, dict)]
            url, query = path, {}
            for p in params:
                v = _param_value(doc, p)
                if p.get("in") == "path":
                    url = url.replace("{" + str(p.get("name")) + "}", str(v))
                elif p.get("in") == "query" and (p.get("required") or "example" in p or "example" in (p.get("schema") or {})):
                    query[str(p.get("name"))] = v
            url = re.sub(r"\{[^}]*\}", "1", url)
            body_found, body = _example(doc, op.get("requestBody"))
            if _ref(doc, op.get("requestBody")) and not body_found:
                rep.mismatches.append(f"{label}: the fragment gives no request example")
                continue
            responses = {str(k): _ref(doc, v) for k, v in (op.get("responses") or {}).items()}
            if not responses:
                rep.mismatches.append(f"{label}: the fragment declares no response")
                continue
            for code, resp in responses.items():  # the fragment's own examples must fit its schemas
                found, ex = _example(doc, resp)
                sch = _schema(doc, resp)
                if found and sch is not None:
                    rep.mismatches += [f"{label}: the example of the {code} response does not match its schema ({e})" for e in _errors(doc, sch, ex)]
            rep.checked.append(label)
            try:
                async with asyncio.timeout(REQUEST_DEADLINE_S):
                    res = await client.request(method.upper(), url, params=query or None, json=body if body_found else None)
            except (httpx.HTTPError, TimeoutError) as exc:
                rep.mismatches.append(f"{label}: the request failed ({type(exc).__name__}: {exc})")
                continue
            if not _status_ok(res.status_code, list(responses)):
                rep.mismatches.append(f"{label}: status {res.status_code} is not declared (declared: {', '.join(responses)})")
                continue
            resp = next((v for k, v in responses.items() if k == str(res.status_code) or k == f"{str(res.status_code)[0]}XX"), responses.get("default"))
            sch = _schema(doc, resp)
            if sch is None:
                continue
            try:
                data = res.json()
            except ValueError:
                rep.mismatches.append(f"{label}: the {res.status_code} response is not JSON")
                continue
            rep.mismatches += [f"{label}: the {res.status_code} response does not match the schema ({e})" for e in _errors(doc, sch, data)]
            found, ex = _example(doc, resp)
            if found and isinstance(ex, dict) and isinstance(data, dict) and set(ex) != set(data):
                diff = sorted(set(ex) ^ set(data))
                rep.mismatches.append(f"{label}: the response keys differ from the example's ({', '.join(diff)})")


def _payload_schemas(doc: dict[str, Any], channel: dict[str, Any]) -> list[tuple[str, Any, list[Any]]]:
    """(message name, payload schema, examples) of a channel's messages."""
    out: list[tuple[str, Any, list[Any]]] = []
    for name, msg in (channel.get("messages") or {}).items() if isinstance(channel.get("messages"), dict) else []:
        msg = _ref(doc, msg)
        if isinstance(msg, dict):
            ex = [e.get("payload") for e in msg.get("examples") or [] if isinstance(e, dict) and "payload" in e]
            out.append((str(name), msg.get("payload"), ex))
    return out


async def _asyncapi(client: httpx.AsyncClient, doc: dict[str, Any], rep: Report) -> None:
    channels = doc.get("channels")
    for cname, channel in (channels or {}).items() if isinstance(channels, dict) else []:
        channel = _ref(doc, channel)
        if not isinstance(channel, dict):
            continue
        address = str(channel.get("address") or "")
        label = f"STREAM {address or cname}"
        msgs = _payload_schemas(doc, channel)
        for name, schema, examples in msgs:
            if not examples:
                rep.mismatches.append(f"{label}: the message `{name}` has no example")
            for ex in examples:
                rep.mismatches += [f"{label}: an example of `{name}` does not match its payload schema ({e})" for e in _errors(doc, schema, ex)]
        bindings = channel.get("bindings")
        if not address.startswith("/") or (isinstance(bindings, dict) and "ws" in bindings):
            rep.not_checked.append(f"{address or cname} (WebSocket or queue)")
            continue
        rep.checked.append(label)
        count = 0
        try:
            async with asyncio.timeout(STREAM_DEADLINE_S):
                async with client.stream("GET", re.sub(r"\{[^}]*\}", "1", address), headers={"Accept": "text/event-stream"}) as res:
                    if res.status_code >= 400:
                        rep.mismatches.append(f"{label}: status {res.status_code}")
                        continue
                    async for line in res.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        try:
                            data = json.loads(raw)
                        except ValueError:
                            rep.mismatches.append(f"{label}: a message is not JSON ({raw[:80]})")
                            continue
                        count += 1
                        if msgs and all(_errors(doc, s, data) for _, s, _ in msgs):
                            first = _errors(doc, msgs[0][1], data)
                            rep.mismatches.append(f"{label}: a message does not match any declared payload ({first[0] if first else 'no schema'})")
                        if count >= STREAM_MAX_MESSAGES:
                            break
        except TimeoutError:
            pass  # an endless stream: what arrived in time was checked
        except httpx.HTTPError as exc:
            rep.mismatches.append(f"{label}: the stream failed ({type(exc).__name__}: {exc})")
            continue
        if count == 0:
            rep.mismatches.append(f"{label}: the stream sent no message to check")


async def validate(client: httpx.AsyncClient, docs: list[dict[str, Any]]) -> Report:
    """Check the running app behind `client` against the fragments `docs` (parsed OpenAPI / AsyncAPI documents)."""
    rep = Report()
    for doc in docs:
        if str(doc.get("openapi", "")).startswith("3."):
            await _openapi(client, doc, rep)
        elif str(doc.get("asyncapi", "")).startswith("3."):
            await _asyncapi(client, doc, rep)
        else:
            rep.mismatches.append("a fragment is neither OpenAPI 3.x nor AsyncAPI 3.x")
    return rep
