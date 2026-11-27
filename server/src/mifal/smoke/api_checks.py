"""Run `smoke/api.yaml` checks."""

from __future__ import annotations

import time

import httpx

from .config import ProdConfig
from .http import ProdClient
from .jsonpath import MISSING, lookup
from .models import CheckResult, SmokeCheck


class Auth:
    """Lazily creates the session once; `api_token` is a bearer header."""

    def __init__(self, client: ProdClient, cfg: ProdConfig) -> None:
        self.client, self.cfg = client, cfg
        self.token = cfg.token()
        self._session: str | None = None  # None = not tried, "ok" / error text

    def headers(self, mode: str) -> dict[str, str]:
        if mode == "none":
            return {}
        if not self.token:
            raise RuntimeError(f"auth {mode!r} needs a smoke token: set {self.cfg.smoke_token_env} or smoke_token in prod.yaml")
        return {"Authorization": f"Bearer {self.token}"}

    def ensure_session(self) -> None:
        if self._session is None:
            try:
                resp = self.client.request("POST", self.cfg.session_path, headers=self.headers("api_token"), session=True)
                if resp.status_code >= 300:
                    self._session = f"POST {self.cfg.session_path} returned {resp.status_code}"
                elif not len(self.client.cookies):
                    self._session = f"POST {self.cfg.session_path} set no session cookie"
                else:
                    self._session = "ok"
            except (httpx.HTTPError, RuntimeError) as e:
                self._session = f"session request failed: {type(e).__name__}: {e}"
        if self._session != "ok":
            raise RuntimeError(self._session)


def run_check(check: SmokeCheck, client: ProdClient, auth: Auth) -> CheckResult:
    res = CheckResult(kind="api", name=check.label(), status="pass")
    started = time.monotonic()
    try:
        if check.auth == "session":
            auth.ensure_session()
        headers = auth.headers("api_token") if check.auth == "api_token" else {}
        resp = client.request(
            check.method.upper(), check.path, headers=headers, json=check.body, session=check.auth == "session"
        )
        ms = int((time.monotonic() - started) * 1000)
        problems: list[str] = []
        if check.status == 0:
            if not 200 <= resp.status_code < 400:
                problems.append(f"status {resp.status_code}, expected 2xx or 3xx")
        elif resp.status_code != check.status:
            problems.append(f"status {resp.status_code}, expected {check.status}")
        if check.json_keys or check.json_paths:
            try:
                data = resp.json()
            except ValueError:
                data, _ = None, problems.append("body is not JSON")
            if data is not None:
                for k in check.json_keys:
                    if lookup(data, k) is MISSING:
                        problems.append(f"missing JSON key {k}")
                for k, want in check.json_paths.items():
                    got = lookup(data, k)
                    if got is MISSING:
                        problems.append(f"missing JSON path {k}")
                    elif got != want:
                        problems.append(f"{k} is {got!r}, expected {want!r}")
        if check.max_latency_ms is not None and ms > check.max_latency_ms:
            problems.append(f"took {ms} ms, max {check.max_latency_ms} ms")
        if problems:
            res.status, res.error = "fail", "; ".join(problems)
    except httpx.TimeoutException as e:
        res.status, res.error = "timeout", f"timed out: {type(e).__name__}"
    except Exception as e:  # noqa: BLE001 - a check reports any failure as its own error
        res.status, res.error = "error", f"{type(e).__name__}: {e}"
    res.duration_ms = int((time.monotonic() - started) * 1000)
    return res


def run_checks(checks: list[SmokeCheck], client: ProdClient, auth: Auth) -> list[CheckResult]:
    return [run_check(c, client, auth) for c in checks]
