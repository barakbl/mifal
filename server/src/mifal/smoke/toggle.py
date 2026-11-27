"""Set a feature toggle for a pass and always put it back."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import httpx

from .api_checks import Auth
from .config import ProdConfig
from .http import ProdClient

log = logging.getLogger(__name__)


class ToggleError(RuntimeError):
    pass


_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_toggle_name(name: str) -> str:
    if not _NAME_RE.match(name) or name in (".", ".."):
        raise ToggleError(f"invalid toggle name {name!r}: use letters, digits, '.', '_' and '-' only")
    return name


class ToggleClient:
    def __init__(self, client: ProdClient, cfg: ProdConfig, auth: Auth) -> None:
        self.client, self.cfg, self.auth = client, cfg, auth

    def _path(self, name: str) -> str:
        return self.cfg.toggle_path.format(name=name)

    def get(self, name: str) -> str:
        try:
            resp = self.client.request("GET", self._path(name), headers=self.auth.headers("api_token"))
            if resp.status_code != 200:
                raise ToggleError(f"GET toggle {name!r} returned {resp.status_code}")
            state = resp.json().get("state")
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            raise ToggleError(f"cannot read toggle {name!r}: {type(e).__name__}: {e}") from e
        if not isinstance(state, str):
            raise ToggleError(f"toggle {name!r} has no state")
        return state

    def set(self, name: str, state: str) -> None:
        try:
            resp = self.client.request(
                "PUT", self._path(name), headers=self.auth.headers("api_token"), json={"state": state}
            )
        except httpx.HTTPError as e:
            raise ToggleError(f"cannot set toggle {name!r} to {state!r}: {type(e).__name__}: {e}") from e
        if resp.status_code >= 300:
            raise ToggleError(f"setting toggle {name!r} to {state!r} returned {resp.status_code}")


@contextmanager
def toggle_session(tc: ToggleClient, name: str, restore_errors: list[str]) -> Iterator[Callable[[str], None]]:
    """Yields `set_state(state)`; on exit (also on an exception or Ctrl-C) puts the toggle back to what it was.

    A failed restore is appended to `restore_errors` (and logged) and never replaces the original exception.
    """
    previous = tc.get(name)

    def set_state(state: str) -> None:
        if tc.get(name) != state:
            tc.set(name, state)

    try:
        yield set_state
    finally:
        try:
            if tc.get(name) != previous:
                tc.set(name, previous)
        except Exception as e:  # noqa: BLE001 - reported loudly, must not mask the run result
            msg = f"COULD NOT RESTORE toggle {name!r} to {previous!r}: set it by hand ({e})"
            log.error(msg)
            restore_errors.append(msg)
