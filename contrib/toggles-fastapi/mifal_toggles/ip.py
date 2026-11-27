"""Client IP resolution behind trusted proxies."""

from __future__ import annotations

import ipaddress

from fastapi import Request

from .settings import Network


def _parse(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def _trusted(ip: str, networks: list[Network]) -> bool:
    addr = _parse(ip)
    return addr is not None and any(addr in n for n in networks)


def client_ip(request: Request, trusted_proxies: list[Network]) -> str:
    """The peer address, unless the peer is a trusted proxy: then walk `X-Forwarded-For` from the right and
    return the first hop that is not itself trusted. A header from an untrusted peer is ignored (spoofable)."""
    peer = request.client.host if request.client else ""
    if not peer or not _trusted(peer, trusted_proxies):
        return str(_parse(peer) or peer)  # normalized like the stored testers
    hops = [h.strip() for h in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if h.strip()]
    for hop in reversed(hops):
        if _parse(hop) is None:
            return peer  # garbage in the chain: do not guess
        if not _trusted(hop, trusted_proxies):
            return str(_parse(hop))
    return str(_parse(hops[0])) if hops else peer
