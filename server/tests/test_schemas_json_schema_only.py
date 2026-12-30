"""Issue #1349: Claude 5.6 answers 400 to a schema with a keyword that is not JSON Schema (`discriminator`, `nullable`,
`example`, `x-*`). Walk every schema mifal sends as `output_format` and every pydantic model it is built from."""

from __future__ import annotations

import importlib
import pkgutil
from typing import Any

import jsonschema
import pytest
from pydantic import BaseModel

import mifal
from mifal.runtime import roles

KEYWORDS = {
    "$schema", "$id", "$ref", "$defs", "$comment", "$anchor", "type", "enum", "const", "properties", "required",
    "additionalProperties", "patternProperties", "propertyNames", "items", "prefixItems", "minItems", "maxItems",
    "uniqueItems", "contains", "minContains", "maxContains", "minLength", "maxLength", "pattern", "format", "minimum",
    "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minProperties", "maxProperties", "anyOf", "oneOf",
    "allOf", "not", "if", "then", "else", "dependentRequired", "dependentSchemas", "title", "description", "default",
    "examples", "deprecated", "readOnly", "writeOnly",
}
MAPS = ("properties", "patternProperties", "$defs", "dependentSchemas")
LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
SINGLE = ("items", "additionalProperties", "propertyNames", "contains", "not", "if", "then", "else")


def bad_keywords(node: Any, path: str = "$") -> list[str]:
    out: list[str] = []
    if not isinstance(node, dict):
        return out
    for key, value in node.items():
        if key not in KEYWORDS:
            out.append(f"{path}.{key}")
        elif key in MAPS and isinstance(value, dict):
            for name, sub in value.items():
                out += bad_keywords(sub, f"{path}.{key}.{name}")
        elif key in LISTS and isinstance(value, list):
            for i, sub in enumerate(value):
                out += bad_keywords(sub, f"{path}.{key}[{i}]")
        elif key in SINGLE:
            out += bad_keywords(value, f"{path}.{key}")
    return out


def _modules():
    for info in pkgutil.walk_packages(mifal.__path__, "mifal."):
        if ".tests" in info.name:
            continue
        try:
            yield importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 - a module that cannot be imported here sends no schema
            continue


def _sent_schemas() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for mod in _modules():
        for name, value in vars(mod).items():
            if "SCHEMA" in name.upper() and isinstance(value, dict) and ("type" in value or "properties" in value):
                found[f"{mod.__name__}.{name}"] = value
            elif name in ("_schema", "output_schema", "_output_schema", "_retro_schema") and callable(value):
                try:
                    schema = value()
                except TypeError:
                    continue
                if isinstance(schema, dict):
                    found[f"{mod.__name__}.{name}()"] = schema
    return found


def _models() -> dict[str, dict[str, Any]]:
    """Every pydantic output model of the project, as `roles._schema_of` turns it into a schema."""
    found: dict[str, dict[str, Any]] = {}
    for mod in _modules():
        for name, value in vars(mod).items():
            if isinstance(value, type) and issubclass(value, BaseModel) and value.__module__ == mod.__name__:
                try:
                    found[f"{mod.__name__}.{name}"] = roles._schema_of(value)
                except Exception:  # noqa: BLE001 - a model with no JSON schema is not sent
                    continue
    return found


def test_the_walker_catches_what_is_not_json_schema():
    assert bad_keywords({"type": "object", "properties": {"a": {"type": "string", "nullable": True}}}) == ["$.properties.a.nullable"]
    assert bad_keywords({"oneOf": [{"type": "x", "x-foo": 1}], "discriminator": {"propertyName": "k"}}) == [
        "$.oneOf[0].x-foo", "$.discriminator",
    ]
    # a property that happens to be called like a bad keyword is a name, not a keyword
    assert bad_keywords({"properties": {"example": {"type": "string"}}}) == []


def test_there_are_schemas_to_walk():
    assert len(_sent_schemas()) >= 20 and "mifal.runtime.roles.VERDICT_SCHEMA" in _sent_schemas()


@pytest.mark.parametrize("where", ["constants", "models"])
def test_every_schema_mifal_sends_is_json_schema(where):
    schemas = _sent_schemas() if where == "constants" else _models()
    offenders = {k: bad_keywords(v) for k, v in schemas.items() if bad_keywords(v)}
    assert not offenders, f"keywords that are not JSON Schema (Claude 5.6 answers 400): {offenders}"
    for name, schema in schemas.items():
        try:
            jsonschema.Draft202012Validator.check_schema(schema)
        except jsonschema.SchemaError as e:
            raise AssertionError(f"{name} is not a valid JSON Schema: {e.message}") from e


def missing_fields(raw: dict[str, Any], sent: Any, path: str = "$") -> list[str]:
    """The field names of the model's own schema `raw` that are not in the schema that was `sent` (#1580: `_simplify` took
    a field called `title` for a label). `raw` is walked through `$ref`, `properties`, `items`, `anyOf`, `oneOf` and
    `additionalProperties`; `sent` has those refs inlined."""
    defs = raw.get("$defs", {})

    def walk(r: Any, s: Any, where: str) -> list[str]:
        if not isinstance(r, dict):
            return []
        if "$ref" in r:
            return walk(defs.get(r["$ref"].rsplit("/", 1)[-1], {}), s, where)
        if not isinstance(s, dict):
            return [f"{where} (the schema has no object here)"]
        out: list[str] = []
        for name, sub in (r.get("properties") or {}).items():
            got = (s.get("properties") or {}).get(name)
            out += [f"{where}.{name}"] if got is None else walk(sub, got, f"{where}.{name}")
        for key in ("anyOf", "oneOf"):
            for i, sub in enumerate(r.get(key) or []):
                options = s.get(key) or []
                out += walk(sub, options[i], f"{where}.{key}[{i}]") if i < len(options) else [f"{where}.{key}[{i}]"]
        for key in ("items", "additionalProperties"):
            if key == "additionalProperties" and "propertyNames" in r:
                continue  # a dict keyed by an enum: `_simplify` turns it into one property per key, on purpose
            if isinstance(r.get(key), dict):
                out += walk(r[key], s.get(key), f"{where}.{key}")
        return out

    return walk({k: v for k, v in raw.items() if k != "$defs"}, sent, path)


class Inner(BaseModel):
    title: str = ""
    default: str = ""


class Labelled(BaseModel):
    title: str = ""
    default: int = 0
    nullable: bool = False
    inner: list[Inner] = []


def test_a_field_called_like_a_label_stays_in_the_schema():
    raw = Labelled.model_json_schema()
    assert missing_fields(raw, roles._schema_of(Labelled)) == []
    assert missing_fields(raw, {"type": "object", "properties": {"inner": {"type": "array", "items": {"type": "object"}}}}) != []
    props = roles._schema_of(Labelled)["properties"]
    assert set(props) == {"title", "default", "nullable", "inner"} and "title" not in props["title"]
    assert set(props["inner"]["items"]["properties"]) == {"title", "default"}


def test_every_model_given_to_schema_of_keeps_every_one_of_its_fields():
    models = {
        f"{mod.__name__}.{name}": value
        for mod in _modules() for name, value in vars(mod).items()
        if isinstance(value, type) and issubclass(value, BaseModel) and value.__module__ == mod.__name__
    }
    missing: dict[str, list[str]] = {}
    checked = 0
    for name, model in models.items():
        try:
            raw = model.model_json_schema()
            sent = roles._schema_of(model)
        except Exception:  # noqa: BLE001 - a model with no JSON schema is not sent
            continue
        checked += 1
        if found := missing_fields(raw, sent):
            missing[name] = found
    assert checked >= 50 and not missing, f"fields that the schema lost: {missing}"


def test_the_planner_schema_keeps_the_title_of_a_decision():
    item = roles.planner_schema(["code", "ask"], 3)["properties"]["decisions"]["items"]
    assert "title" in item["properties"] and "title" in item["required"]
