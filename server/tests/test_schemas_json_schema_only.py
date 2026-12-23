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
