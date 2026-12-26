"""Publish mifal on the tailnet with `tailscale serve` (docs/service.md, "Phone and other devices (Tailscale)").

The server keeps binding 127.0.0.1; `tailscale serve` proxies `https://<name>.ts.net:8443` to it. This module never
runs `funnel` (public internet) and never `serve reset` (the user's other entries). The `tailscale` runner is a
parameter, so the tests fake it.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

HTTPS_PORT = 8443
NAME_ENV = "MIFAL_TAILSCALE_NAME"
IPS_ENV = "MIFAL_TAILSCALE_IPS"
LOGINS_ENV = "MIFAL_TAILSCALE_LOGINS"
LOGIN_HEADER = "Tailscale-User-Login"

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


class TailscaleError(Exception):
    """Tailscale is not ready to serve; the message says what to do."""


def _run(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, timeout=30, check=False)


@dataclass(frozen=True)
class TsNode:
    dns_name: str  # "mac.tail1234.ts.net", lowercase, no trailing dot
    login: str  # the node owner's login, lowercase
    ips: tuple[str, ...] = ()  # this computer's own tailnet addresses (a call from one of them is not a phone)


def url_for(node: TsNode) -> str:
    return f"https://{node.dns_name}:{HTTPS_PORT}"


def allowed_logins(node: TsNode, extra: Sequence[str]) -> list[str]:
    """The node owner, plus the logins listed in the `tailscale_allowed_logins` setting."""
    out = [node.login]
    for login in extra:
        login = login.strip().lower()
        if login and login not in out:
            out.append(login)
    return out


@dataclass
class Tailscale:
    run: Runner = field(default=_run)

    def _call(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        try:
            return self.run(["tailscale", *args])
        except (OSError, subprocess.TimeoutExpired) as exc:
            if isinstance(exc, FileNotFoundError):
                raise TailscaleError(
                    "the `tailscale` command was not found: install Tailscale (https://tailscale.com/download) "
                    "and make sure `tailscale` is on the PATH"
                ) from exc
            raise TailscaleError(f"`tailscale {args[0]}` did not run: {exc}") from exc

    def status(self) -> TsNode:
        """The node's DNS name and owner login; raises when serving would be half-configured."""
        proc = self._call(["status", "--json"])
        try:
            data = json.loads(proc.stdout or "")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            detail = (proc.stderr or proc.stdout or "").strip()
            raise TailscaleError(f"`tailscale status` failed: {detail or 'no output'}. Is Tailscale running and logged in? Run `tailscale up`.")
        if data.get("BackendState") != "Running":
            raise TailscaleError(
                f"Tailscale is not connected (state: {data.get('BackendState') or 'unknown'}): run `tailscale up` and log in"
            )
        me = data.get("Self") or {}
        name = str(me.get("DNSName") or "").rstrip(".").lower()
        if not name:
            raise TailscaleError("this node has no tailnet DNS name: enable MagicDNS in the Tailscale admin console")
        if not data.get("CertDomains"):
            raise TailscaleError(
                "HTTPS certificates are off for this tailnet: enable them in the Tailscale admin console "
                "(DNS page, 'HTTPS Certificates'), then try again"
            )
        user = (data.get("User") or {}).get(str(me.get("UserID"))) or {}
        login = str(user.get("LoginName") or "").strip().lower()
        if not login:
            raise TailscaleError("cannot tell the owner's login from `tailscale status --json`; log in again with `tailscale up`")
        ips = tuple(str(x) for x in (me.get("TailscaleIPs") or []) if x)
        return TsNode(dns_name=name, login=login, ips=ips)

    def serve(self, port: int, secret: str = "") -> None:
        """Only mifal's own entry (https port 8443); other serve entries stay. With `secret` the target carries the path
        `/_ts/<secret>`, which Tailscale joins with each request's path: only requests that came through this entry
        have it, so a Tailscale login header copied by a local program proves nothing (docs/security.md)."""
        target = f"http://127.0.0.1:{port}" + (f"/_ts/{secret}" if secret else "")
        proc = self._call(["serve", "--bg", f"--https={HTTPS_PORT}", target])
        if proc.returncode != 0:
            raise TailscaleError(f"`tailscale serve` failed: {(proc.stderr or proc.stdout).strip() or proc.returncode}")

    def off(self) -> None:
        proc = self._call(["serve", f"--https={HTTPS_PORT}", "off"])
        if proc.returncode != 0:
            raise TailscaleError(f"`tailscale serve off` failed: {(proc.stderr or proc.stdout).strip() or proc.returncode}")

    def serve_status(self) -> str:
        proc = self._call(["serve", "status"])
        return (proc.stdout or proc.stderr or "").strip()

    def is_serving(self, port: int | None = None) -> bool:
        """Whether mifal's own entry exists: the https `HTTPS_PORT` block that proxies to this server's port.

        Without `port`, any entry on the https port counts (used to remove it)."""
        return serves_status(self.serve_status(), port)


def serves_status(status: str, port: int | None = None) -> bool:
    """Parse `tailscale serve status` text for the https `HTTPS_PORT` entry (and its proxy target)."""
    in_block = False
    for raw in status.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not raw[:1].isspace() and not line.startswith("|"):
            head = line.split()[0]
            in_block = head.startswith("https://") and re.search(rf":{HTTPS_PORT}$", head.rstrip("/")) is not None
            if in_block and port is None:
                return True
            continue
        if in_block and port is not None and " proxy " in f" {line} ":
            target = line.split("proxy", 1)[1].strip()
            if re.fullmatch(rf"https?://(127\.0\.0\.1|localhost):{port}(/_ts/[\w-]+)?/?", target):
                return True
    return False
