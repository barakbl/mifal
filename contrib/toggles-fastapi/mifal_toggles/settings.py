"""Configuration of the toggles router (tokens, trusted proxies, the smoke session minter)."""

from __future__ import annotations

import ipaddress
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_networks(raw: str) -> list[Network]:
    """`10.0.0.0/8, 127.0.0.1` -> networks (a bare address is a /32 or /128)."""
    return [ipaddress.ip_network(p.strip(), strict=False) for p in raw.split(",") if p.strip()]


def default_session() -> dict[str, Any]:
    """A placeholder session; a real service passes a minter that signs in its dedicated non-admin smoke user."""
    return {"user": "mifal-smoke", "token": secrets.token_urlsafe(32)}


@dataclass
class Settings:
    admin_token: str = ""
    smoke_token: str = ""
    trusted_proxies: list[Network] = field(default_factory=list)
    #: called on every allowed POST /session; returns the JSON body (a session for the smoke user, never an admin)
    mint_session: Callable[[], dict[str, Any]] = default_session
    prefix: str = "/__mifal"

    @classmethod
    def from_env(cls, mint_session: Callable[[], dict[str, Any]] = default_session) -> Settings:
        return cls(
            admin_token=os.environ.get("MIFAL_ADMIN_TOKEN", ""),
            smoke_token=os.environ.get("MIFAL_SMOKE_TOKEN", ""),
            trusted_proxies=parse_networks(os.environ.get("MIFAL_TRUSTED_PROXIES", "")),
            mint_session=mint_session,
        )
