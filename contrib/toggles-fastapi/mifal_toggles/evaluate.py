"""`is_on(request, name)`: evaluate a toggle for the caller of a request."""

from __future__ import annotations

from fastapi import Request

from .ip import client_ip
from .models import Tester, Toggle


def is_on(request: Request, name: str) -> bool:
    """`on` -> everyone, `testers` -> only allowlisted IPs, `off` and unknown toggles -> nobody."""
    state = request.app.state.mifal_toggles
    with state.sessionmaker() as db:
        toggle = db.get(Toggle, name)
        if toggle is None or toggle.state == "off":
            return False
        if toggle.state == "on":
            return True
        if toggle.state != "testers":
            return False
        ip = client_ip(request, state.settings.trusted_proxies)
        return bool(ip) and db.get(Tester, ip) is not None
