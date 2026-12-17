"""GitHub account access that is not bound to one repo (#1019): who can own a new repo, is a name free, search my
repos, create one. It goes through the same transport as `GhCliGitHub` (`select_transport`), so a token or `gh` login
is all it needs. `FakeGitHubAccount` is the offline twin (`--fake`, tests): its repos are bare git repos on disk, so a
push and a clone really work.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..runtime.ports import GitHubError
from .transport import _NotFound, select_transport

_SEARCH_PAGES_MAX = 300  # repos looked at per search


@dataclass
class AccountRepo:
    owner: str
    name: str
    private: bool = False
    description: str | None = None
    pushed_at: str | None = None
    #: where `git clone` / `git push` reach it (https URL; a local path for the fake)
    clone_url: str = ""

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


class GitHubAccountPort(Protocol):
    def user(self) -> str: ...
    def owners(self) -> list[str]: ...
    def name_available(self, owner: str, name: str) -> bool: ...
    def search_repos(self, query: str) -> list[AccountRepo]: ...
    def get_repo(self, owner: str, name: str) -> AccountRepo | None: ...
    def create_repo(self, owner: str, name: str, private: bool, description: str = "") -> AccountRepo: ...


def _repo(d: dict[str, Any]) -> AccountRepo:
    owner = (d.get("owner") or {}).get("login") or str(d.get("full_name", "/")).split("/")[0]
    return AccountRepo(
        owner=owner, name=d["name"], private=bool(d.get("private")), description=d.get("description"),
        pushed_at=d.get("pushed_at"), clone_url=d.get("clone_url") or f"https://github.com/{owner}/{d['name']}.git",
    )


def _by_push(repos: list[AccountRepo]) -> list[AccountRepo]:
    return sorted(repos, key=lambda r: (r.pushed_at or "", r.full_name.lower()), reverse=True)


def _matches(r: AccountRepo, query: str) -> bool:
    q = query.strip().lower()
    return not q or q in r.full_name.lower() or q in (r.description or "").lower()


class GitHubAccount:
    """The real thing. `transport` is anything with `request(method, path, body, paginate)`."""

    def __init__(self, transport: Any | None = None) -> None:
        self._transport = transport
        self._user: str | None = None

    @property
    def transport(self) -> Any:
        if self._transport is None:
            self._transport = select_transport()
        return self._transport

    def user(self) -> str:
        if self._user is None:
            data = self.transport.request("GET", "user")
            self._user = str(data["login"])
        return self._user

    def owners(self) -> list[str]:
        orgs = self.transport.request("GET", "user/orgs", paginate=True) or []
        return [self.user(), *sorted((o["login"] for o in orgs), key=str.lower)]

    def name_available(self, owner: str, name: str) -> bool:
        return self.get_repo(owner, name) is None

    def get_repo(self, owner: str, name: str) -> AccountRepo | None:
        try:
            return _repo(self.transport.request("GET", f"repos/{owner}/{name}"))
        except _NotFound:
            return None

    def search_repos(self, query: str) -> list[AccountRepo]:
        data = self.transport.request(
            "GET", "user/repos?sort=pushed&per_page=100&affiliation=owner,collaborator,organization_member",
            paginate=True,
        ) or []
        repos = [_repo(d) for d in data[:_SEARCH_PAGES_MAX]]
        return _by_push([r for r in repos if _matches(r, query)])

    def create_repo(self, owner: str, name: str, private: bool, description: str = "") -> AccountRepo:
        body = {"name": name, "private": private, "description": description, "auto_init": False}
        path = "user/repos" if owner.lower() == self.user().lower() else f"orgs/{owner}/repos"
        return _repo(self.transport.request("POST", path, body))


class FakeGitHubAccount:
    """Offline account. Repos live as bare git repos under `root`; `fail_next(op)` makes the next `op` raise."""

    def __init__(self, root: Path | None = None, user: str = "fake-user", orgs: list[str] | None = None,
                 repos: list[AccountRepo] | None = None) -> None:
        self._owned_tmp: tempfile.TemporaryDirectory[str] | None = None
        if root is None:
            self._owned_tmp = tempfile.TemporaryDirectory(prefix="mifal-fake-gh-")
            root = Path(self._owned_tmp.name)
        self.root = root
        self._user = user
        self._orgs = list(orgs or [])
        self._repos: dict[str, AccountRepo] = {r.full_name.lower(): r for r in repos or []}
        self._faults: dict[str, str] = {}
        self._lock = threading.Lock()
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def fail_next(self, op: str, message: str = "GitHub is not reachable") -> None:
        self._faults[op] = message

    def _enter(self, op: str, *args: Any) -> None:
        with self._lock:
            self.calls.append((op, args))
            msg = self._faults.pop(op, None)
        if msg is not None:
            raise GitHubError(msg)

    def add_repo(self, owner: str, name: str, *, private: bool = False, pushed_at: str | None = None,
                 description: str | None = None, bare: bool = True) -> AccountRepo:
        """Seed a repo (a test helper); `bare` makes it cloneable."""
        path = self.root / owner / f"{name}.git"
        if bare and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(path)], check=True)
        r = AccountRepo(owner, name, private, description, pushed_at, str(path))
        with self._lock:
            self._repos[r.full_name.lower()] = r
        return r

    def user(self) -> str:
        return self._user

    def owners(self) -> list[str]:
        self._enter("owners")
        return [self._user, *self._orgs]

    def name_available(self, owner: str, name: str) -> bool:
        self._enter("name_available", owner, name)
        return f"{owner}/{name}".lower() not in self._repos

    def get_repo(self, owner: str, name: str) -> AccountRepo | None:
        self._enter("get_repo", owner, name)
        return self._repos.get(f"{owner}/{name}".lower())

    def search_repos(self, query: str) -> list[AccountRepo]:
        self._enter("search_repos", query)
        return _by_push([r for r in list(self._repos.values()) if _matches(r, query)])

    def create_repo(self, owner: str, name: str, private: bool, description: str = "") -> AccountRepo:
        self._enter("create_repo", owner, name, private)
        if owner.lower() not in {o.lower() for o in [self._user, *self._orgs]}:
            raise GitHubError(f"GitHub returned HTTP 404 for POST orgs/{owner}/repos: Not Found")
        if f"{owner}/{name}".lower() in self._repos:
            raise GitHubError("GitHub returned HTTP 422: name already exists on this account")
        return self.add_repo(owner, name, private=private, description=description or None)


_FAKE_ENVS = ("MIFAL_FAKE", "MIFAL_FAKE_GITHUB")


def make_account() -> GitHubAccountPort:
    """The fake under `MIFAL_FAKE=1` / `MIFAL_FAKE_GITHUB`, else the real account."""
    if os.environ.get("MIFAL_FAKE") == "1" or os.environ.get("MIFAL_FAKE_GITHUB"):
        return FakeGitHubAccount()
    return GitHubAccount()


_REF_PATTERNS = (
    re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/.*)?$", re.I),
    re.compile(r"^git@github\.com:([\w.-]+)/([\w.-]+?)(?:\.git)?$", re.I),
    re.compile(r"^ssh://git@github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.I),
    re.compile(r"^([\w.-]+)/([\w.-]+?)(?:\.git)?$"),
)


def parse_github_ref(text: str) -> tuple[str, str] | None:
    """`(owner, name)` from a pasted GitHub URL (https, ssh) or `owner/name`; None when it is neither."""
    t = text.strip().rstrip("/")
    for pat in _REF_PATTERNS:
        m = pat.match(t)
        if m and m.group(2) not in {".", ".."}:
            return m.group(1), m.group(2)
    return None
