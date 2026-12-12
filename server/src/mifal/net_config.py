"""The `net:` block of `.mifal/config.yaml` (R40), read like `contract:` (runtime/contract_node.py)."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from .schemas import NetConfig


class NetConfigError(ValueError):
    """The `net:` block has a value that cannot be used."""


def parse_net_config(raw: Any) -> NetConfig:
    """Defaults for a missing block; unknown keys are ignored; a bad value is a `NetConfigError` naming the key."""
    if raw is None:
        return NetConfig()
    if not isinstance(raw, dict):
        raise NetConfigError("`net:` in .mifal/config.yaml must be a mapping")
    try:
        return NetConfig.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        key = ".".join(str(p) for p in first["loc"])
        raise NetConfigError(f"`net.{key}` in .mifal/config.yaml: {first['msg']}") from exc


def load_net_config(config: dict[str, Any]) -> NetConfig:
    return parse_net_config(config.get("net"))
