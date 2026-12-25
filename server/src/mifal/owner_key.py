"""The owner key (docs/security.md): one random key per installation, kept in `<home>/owner.key` (mode 0600).

It proves who passes a gate. The key itself never travels: a browser holds a cookie signed with it, the CLI signs each
writing request, and a one-time code (made by `mifal open`) turns into the cookie. The same file holds a second secret
for the path that `tailscale serve` is given, so a copied `Tailscale-User-Login` header proves nothing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .runtime.redact import register_secret

log = logging.getLogger("mifal.owner_key")

KEY_FILE = "owner.key"
OFF_ENV = "MIFAL_OWNER_KEY"  # "off": no key is asked for (test environments); the UI and `mifal doctor` warn
SIGNATURE_HEADER = "x-mifal-signature"
COOKIE_PREFIX = "mifal_owner_"
CODE_TTL_S = 300
SIGNATURE_WINDOW_S = 60
COOKIE_MAX_AGE_S = 400 * 24 * 3600
TS_PATH_PREFIX = "/_ts/"
_LOCAL = {"localhost", "127.0.0.1", "::1"}


def key_off() -> bool:
    return os.environ.get(OFF_ENV, "").strip().lower() == "off"


def _fix_mode(path: Path) -> bool:
    """Take group/other rights away from the key file. True when they had to be repaired."""
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        os.chmod(path, 0o600)
        return True
    return False


def mode_is_private(path: Path) -> bool:
    return not (stat.S_IMODE(path.stat().st_mode) & 0o077)


def _read(path: Path) -> dict[str, str] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get("key"), str) and isinstance(data.get("ts_secret"), str):
        return {"key": data["key"], "ts_secret": data["ts_secret"]}
    return None


def load_or_create(home: Path) -> tuple[str, str]:
    """(key, tailscale secret) of this home. Created once with `O_EXCL` and mode 0600; wrong rights are repaired."""
    path = home / KEY_FILE
    home.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        if path.exists():
            data = _read(path)
            if data is not None:
                if _fix_mode(path):
                    log.warning("owner.key had open file rights; they are closed now")
                return data["key"], data["ts_secret"]
            raise RuntimeError(f"{path} is not a valid owner key file; delete it and mifal makes a new one")
        payload = json.dumps({"key": secrets.token_hex(32), "ts_secret": secrets.token_urlsafe(24)})
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue  # another process was first: read its file
        with os.fdopen(fd, "w") as f:
            f.write(payload)
        log.info("made a new owner key")
    raise RuntimeError(f"could not create {path}")


def home_path(explicit: Path | None = None) -> Path:
    """The mifal home a client signs for: `explicit`, else `$MIFAL_HOME`, else `~/.mifal` (the same rule as `home.home_dir`,
    without its database imports)."""
    return Path(explicit or os.environ.get("MIFAL_HOME") or "~/.mifal").expanduser().resolve()


def read_key(home: Path) -> str | None:
    """The key of this home for a client that signs (the CLI); None when no key file exists. Never creates one."""
    data = _read(home / KEY_FILE)
    return data["key"] if data else None


def _norm_host(host: str) -> str:
    """"127.0.0.1:4995" and "localhost:4995" are the same address for a one-time code."""
    host = host.strip().lower()
    name = host[1:].split("]", 1)[0] if host.startswith("[") else (host.rsplit(":", 1)[0] if host.count(":") == 1 else host)
    port = host.rsplit(":", 1)[1] if host.count(":") == 1 and not host.startswith("[") else ""
    if name in _LOCAL:
        name = "local"
    return f"{name}:{port}" if port else name


def body_sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _mac(key: str, message: str) -> str:
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def sign_request(key: str, method: str, target: str, body: bytes, *, now: float | None = None, nonce: str | None = None) -> str:
    """The `X-Mifal-Signature` value: v1.<time>.<nonce>.<hmac>. `target` is the decoded path plus `?query`."""
    ts = str(int(now if now is not None else time.time()))
    nonce = nonce or secrets.token_hex(8)
    return f"v1.{ts}.{nonce}.{_mac(key, _signed_text(method, target, ts, nonce, body))}"


def _signed_text(method: str, target: str, ts: str, nonce: str, body: bytes) -> str:
    return "\n".join(["v1", method.upper(), target, ts, nonce, body_sha(body)])


@dataclass
class OwnerKey:
    key: str
    ts_secret: str
    enabled: bool = True
    _codes: dict[str, tuple[str, float]] = field(default_factory=dict)  # sha of code -> (host, expires)
    _nonces: dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def open(cls, home: Path) -> "OwnerKey":
        if key_off():
            return cls("", "", enabled=False)
        key, ts_secret = load_or_create(home)
        register_secret(key)
        register_secret(ts_secret)
        return cls(key, ts_secret)

    @property
    def key_id(self) -> str:
        return hashlib.sha256(self.key.encode()).hexdigest()[:8] if self.key else "off"

    @property
    def cookie_name(self) -> str:
        return COOKIE_PREFIX + self.key_id

    # -- cookie ---------------------------------------------------------------------------------
    def make_cookie(self, *, now: float | None = None) -> str:
        expires = int((now if now is not None else time.time()) + COOKIE_MAX_AGE_S)
        return f"v1.{expires}.{_mac(self.key, f'cookie|{expires}')}"

    def cookie_valid(self, value: str | None, *, now: float | None = None) -> bool:
        parts = (value or "").split(".")
        if len(parts) != 3 or parts[0] != "v1" or not parts[1].isdigit():
            return False
        if int(parts[1]) < (now if now is not None else time.time()):
            return False
        return hmac.compare_digest(parts[2], _mac(self.key, f"cookie|{parts[1]}"))

    # -- signature ------------------------------------------------------------------------------
    def signature_valid(self, value: str, method: str, target: str, body: bytes, *, now: float | None = None) -> bool:
        parts = value.split(".")
        if len(parts) != 4 or parts[0] != "v1" or not parts[1].isdigit():
            return False
        now = now if now is not None else time.time()
        if abs(now - int(parts[1])) > SIGNATURE_WINDOW_S:
            return False
        if not hmac.compare_digest(parts[3], _mac(self.key, _signed_text(method, target, parts[1], parts[2], body))):
            return False
        with self._lock:  # a nonce counts once
            self._nonces = {n: t for n, t in self._nonces.items() if t > now}
            if parts[2] in self._nonces:
                return False
            self._nonces[parts[2]] = now + 2 * SIGNATURE_WINDOW_S
        return True

    # -- one-time codes -------------------------------------------------------------------------
    def make_code(self, host: str, *, now: float | None = None) -> tuple[str, float]:
        now = now if now is not None else time.time()
        code = secrets.token_urlsafe(12)
        with self._lock:
            self._codes = {h: v for h, v in self._codes.items() if v[1] > now}
            self._codes[hashlib.sha256(code.encode()).hexdigest()] = (_norm_host(host), now + CODE_TTL_S)
        return code, now + CODE_TTL_S

    def use_code(self, code: str, host: str, *, now: float | None = None) -> str:
        """"ok", "invalid" (unknown, used or expired) or "wrong_host". A code made for another address is not spent."""
        now = now if now is not None else time.time()
        digest = hashlib.sha256(code.encode()).hexdigest()
        with self._lock:
            entry = self._codes.get(digest)
            if entry is None or entry[1] <= now:
                self._codes.pop(digest, None)
                return "invalid"
            if entry[0] != _norm_host(host):
                return "wrong_host"
            del self._codes[digest]
        return "ok"

    # -- tailscale path -------------------------------------------------------------------------
    def ts_prefix(self) -> str:
        return TS_PATH_PREFIX + self.ts_secret

    def ts_secret_matches(self, candidate: str) -> bool:
        return bool(self.ts_secret) and hmac.compare_digest(candidate, self.ts_secret)
