"""#1019: GitHub account access (owners, name check, repo search, create) over a stub transport, and the fake."""

from __future__ import annotations

import pytest

from mifal.github.account import FakeGitHubAccount, GitHubAccount, make_account, parse_github_ref
from mifal.github.transport import _NotFound
from mifal.runtime.ports import GitHubError


class StubTransport:
    def __init__(self, repos=None, orgs=("zeta-org", "acme")):
        self.calls: list[tuple[str, str, object]] = []
        self.repos = repos or []
        self.orgs = orgs

    def request(self, method, path, body=None, paginate=False):
        self.calls.append((method, path, body))
        if path == "user":
            return {"login": "orenk"}
        if path == "user/orgs":
            return [{"login": o} for o in self.orgs]
        if path.startswith("user/repos") and method == "GET":
            return self.repos
        if path.startswith("repos/") and method == "GET":
            slug = path[len("repos/"):]
            for r in self.repos:
                if r["full_name"].lower() == slug.lower():
                    return r
            raise _NotFound(f"GitHub returned HTTP 404 for GET {path}")
        if method == "POST":
            owner = path.split("/")[1] if path.startswith("orgs/") else "orenk"
            return {"name": body["name"], "owner": {"login": owner}, "private": body["private"], "full_name": f"{owner}/{body['name']}"}
        raise AssertionError(path)


def _r(full, pushed, private=False, desc=None):
    owner, name = full.split("/")
    return {"full_name": full, "name": name, "owner": {"login": owner}, "private": private, "pushed_at": pushed, "description": desc}


def test_owners_user_first_then_orgs_sorted():
    acc = GitHubAccount(StubTransport())
    assert acc.owners() == ["orenk", "acme", "zeta-org"]


def test_name_available_is_true_on_404_and_false_when_found():
    acc = GitHubAccount(StubTransport([_r("orenk/taken", "2026-01-01T00:00:00Z")]))
    assert acc.name_available("orenk", "free") is True
    assert acc.name_available("orenk", "Taken") is False


def test_search_orders_by_last_push_and_filters():
    t = StubTransport([
        _r("orenk/old", "2025-01-01T00:00:00Z"), _r("acme/new-tool", "2026-06-01T00:00:00Z", desc="a tool"),
        _r("orenk/mid", "2026-01-01T00:00:00Z"),
    ])
    acc = GitHubAccount(t)
    assert [r.full_name for r in acc.search_repos("")] == ["acme/new-tool", "orenk/mid", "orenk/old"]
    assert [r.full_name for r in acc.search_repos("TOOL")] == ["acme/new-tool"]
    assert acc.search_repos("nothing") == []
    assert acc.search_repos("")[0].pushed_at == "2026-06-01T00:00:00Z"


def test_create_uses_the_user_or_the_org_path_and_never_auto_inits():
    t = StubTransport()
    acc = GitHubAccount(t)
    acc.create_repo("orenk", "mine", True, "d")
    acc.create_repo("acme", "theirs", False)
    posts = [(p, b) for m, p, b in t.calls if m == "POST"]
    assert [p for p, _ in posts] == ["user/repos", "orgs/acme/repos"]
    assert all(b["auto_init"] is False for _, b in posts)
    assert posts[0][1]["private"] is True


def test_fake_account_create_taken_and_fail_next(tmp_path):
    fake = FakeGitHubAccount(tmp_path, user="orenk", orgs=["acme"])
    repo = fake.create_repo("orenk", "x", True)
    assert (tmp_path / "orenk" / "x.git").is_dir() and repo.clone_url.endswith("x.git")
    assert fake.name_available("orenk", "x") is False
    with pytest.raises(GitHubError, match="already exists"):
        fake.create_repo("orenk", "x", True)
    fake.fail_next("owners", "boom")
    with pytest.raises(GitHubError, match="boom"):
        fake.owners()
    assert fake.owners() == ["orenk", "acme"]  # the fault fired once


def test_make_account_follows_the_fake_switch(monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    assert isinstance(make_account(), FakeGitHubAccount)
    monkeypatch.delenv("MIFAL_FAKE")
    monkeypatch.delenv("MIFAL_FAKE_GITHUB", raising=False)
    assert isinstance(make_account(), GitHubAccount)


@pytest.mark.parametrize("text,expected", [
    ("https://github.com/acme/tool", ("acme", "tool")),
    ("https://github.com/acme/tool.git", ("acme", "tool")),
    ("http://www.github.com/acme/tool/", ("acme", "tool")),
    ("github.com/acme/tool/tree/main", ("acme", "tool")),
    ("git@github.com:acme/tool.git", ("acme", "tool")),
    ("ssh://git@github.com/acme/tool.git", ("acme", "tool")),
    ("  acme/tool  ", ("acme", "tool")),
    ("acme/my.tool-2", ("acme", "my.tool-2")),
    ("acme", None), ("", None), ("https://gitlab.com/acme/tool", None), ("a/b/c", None), ("acme/..", None),
])
def test_parse_github_ref(text, expected):
    assert parse_github_ref(text) == expected
