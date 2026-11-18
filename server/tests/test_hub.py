from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from mifal.hub import (
    Hub, RepoConflictError, RepoInvalid, RepoNotFound, RepoUnavailable, complete_path, inspect_path, suggest_repo_id,
)
from mifal.home import dispose_home_engines, get_last_repo, open_home, save_global_settings
from mifal.schemas import AddRepoRequest, GlobalSettings, UpdateRepoRequest


def mk_repo(root: Path, remote: str | None = "git@github.com:o/r.git") -> Path:
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if remote:
        subprocess.run(["git", "-C", str(root), "remote", "add", "origin", remote], check=True)
    return root.resolve()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    yield open_home()
    dispose_home_engines()


def make_hub(home, **kw) -> Hub:
    kw.setdefault("start_runtime", False)
    return Hub(home, **kw)


def add(hub, path, **kw):
    return asyncio.run(hub.add(AddRepoRequest(path=str(path), explore=False, **kw)))


def test_suggest_repo_id():
    assert suggest_repo_id("My Repo!", set()) == "my-repo"
    assert suggest_repo_id("bblog", {"bblog", "bblog-2"}) == "bblog-3"
    assert suggest_repo_id("###", set()) == "repo"
    assert len(suggest_repo_id("x" * 80, set())) <= 40


def test_inspect_and_complete(tmp_path, home):
    repo = mk_repo(tmp_path / "dev" / "Blog")
    (repo / "sub").mkdir()
    (tmp_path / "dev" / "plain").mkdir()
    (tmp_path / "dev" / ".hidden").mkdir()
    i = inspect_path(str(repo))
    assert i.is_git and i.github == "o/r" and i.git_root == str(repo) and i.error is None
    assert i.suggested_id == "blog" and i.suggested_name == "Blog" and not i.has_mifal
    sub = inspect_path(str(repo / "sub"))
    assert sub.git_root == str(repo) and str(repo) in (sub.error or "")
    assert "not a git" in (inspect_path(str(tmp_path / "dev" / "plain")).error or "")
    assert inspect_path(str(tmp_path / "nope")).exists is False
    c = complete_path(str(tmp_path / "dev") + "/")
    assert [e.name for e in c.entries] == ["Blog", "plain"] and c.entries[0].is_git
    assert [e.name for e in complete_path(str(tmp_path / "dev" / "b")).entries] == ["Blog"]
    assert [e.name for e in complete_path(str(tmp_path / "dev" / ".h")).entries] == [".hidden"]
    assert complete_path(str(tmp_path / "nothing" / "x")).entries == []


def test_add_list_duplicates(tmp_path, home):
    a = mk_repo(tmp_path / "a")
    b = mk_repo(tmp_path / "b", "https://github.com/O/R.git")
    c = mk_repo(tmp_path / "c", None)
    hub = make_hub(home)
    res = add(hub, a)
    assert res.repo.id == "a" and res.repo.github == "o/r" and (a / ".mifal" / "factories").is_dir()
    with pytest.raises(RepoConflictError) as e:
        add(hub, a)
    assert e.value.reason == "path" and e.value.repo_id == "a"
    with pytest.raises(RepoConflictError) as e:
        add(hub, b)
    assert e.value.reason == "github"
    with pytest.raises(RepoInvalid):
        add(hub, tmp_path)
    (a / "sub").mkdir()
    with pytest.raises(RepoInvalid) as e2:
        add(hub, a / "sub")
    assert str(a) in str(e2.value)
    r = add(hub, c, id="other", name="Other")
    assert r.repo.position == 1 and r.repo.name == "Other" and r.repo.github is None
    with pytest.raises(RepoConflictError):
        add(hub, mk_repo(tmp_path / "d", None), id="a")
    assert hub.ids() == ["a", "other"]
    assert [x.id for x in hub.summaries().repos] == ["a", "other"]


def test_never_started_hub_and_only(tmp_path, home):
    a = mk_repo(tmp_path / "a")
    add(make_hub(home), a)
    hub = make_hub(home, only=set())
    assert hub.ids() == []
    r = add(hub, mk_repo(tmp_path / "b", None))
    assert hub.ids() == ["b"] and hub.get("b").id == "b"
    fresh = make_hub(home)
    assert fresh.summary("a").state == "ok" and fresh.state("a") == ("ok", None)
    shutil.rmtree(a)
    assert fresh.state("a")[0] == "missing"
    assert fresh.summaries().repos[0].state == "missing"
    with pytest.raises(RepoUnavailable):
        fresh.get("a")
    with pytest.raises(RepoNotFound):
        fresh.get("zzz")
    asyncio.run(fresh.update("a", UpdateRepoRequest(name="Renamed")))
    asyncio.run(fresh.remove("a"))
    assert fresh.ids() == ["b"] and r.repo.id == "b"


def test_health_missing_and_revive(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        assert hub.get("a")
        moved = tmp_path / "moved"
        a.rename(moved)
        await hub.check_health()
        assert hub.state("a")[0] == "missing" and hub.contexts() == []
        with pytest.raises(RepoUnavailable):
            hub.get("a")
        moved.rename(a)
        await hub.check_health()
        assert hub.state("a") == ("ok", None) and hub.get("a")
        shutil.rmtree(a / ".git")
        await hub.check_health()
        assert hub.state("a")[0] == "not_git"
        await hub.stop()

    asyncio.run(main())


def test_update_rename_relocate_reorder(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        b = mk_repo(tmp_path / "b", "git@github.com:o/b.git")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.add(AddRepoRequest(path=str(b), explore=False))
        await hub.start()
        hub.set_last_repo("a")
        s = await hub.update("a", UpdateRepoRequest(id="alpha", name="Alpha"))
        assert s.id == "alpha" and s.name == "Alpha" and hub.get("alpha").name == "Alpha"
        assert get_last_repo(home) == "alpha" and hub.ids() == ["alpha", "b"]
        with pytest.raises(RepoConflictError) as e:
            await hub.update("alpha", UpdateRepoRequest(id="b"))
        assert e.value.reason == "id"
        with pytest.raises(ValueError):
            UpdateRepoRequest(id="Bad_Id")
        await hub.update("b", UpdateRepoRequest(position=0))
        assert hub.ids() == ["b", "alpha"]
        assert [r.position for r in hub.summaries().repos] == [0, 1]
        # relocate: same remote ok, different remote rejected, taken path conflicts
        new = tmp_path / "a2"
        shutil.copytree(a, new)
        out = await hub.update("alpha", UpdateRepoRequest(path=str(new)))
        assert out.path == str(new.resolve()) and hub.get("alpha").project.root == new.resolve()
        other = mk_repo(tmp_path / "x", "git@github.com:z/z.git")
        with pytest.raises(RepoInvalid):
            await hub.update("alpha", UpdateRepoRequest(path=str(other)))
        with pytest.raises(RepoConflictError):
            await hub.update("alpha", UpdateRepoRequest(path=str(b)))
        await hub.stop()

    asyncio.run(main())


def test_remove_and_last_repo(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        with pytest.raises(RepoNotFound):
            hub.set_last_repo("nope")
        hub.set_last_repo("a")
        assert hub.summaries().last_repo == "a"
        await hub.remove("a")
        assert hub.ids() == [] and get_last_repo(home) is None and (a / ".mifal").is_dir()
        with pytest.raises(RepoNotFound):
            await hub.remove("a")
        await hub.stop()

    asyncio.run(main())


def test_summary_counts_and_runs_active(tmp_path, home):
    from mifal.db import IssueRow, RunRow
    from sqlmodel import Session

    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        ctx = hub.get("a")
        with Session(ctx.engine) as s:
            for n, labels in [(1, "[]"), (2, '["mifal:ready"]'), (3, "[]"), (4, "[]"), (5, "[]"), (6, "[]")]:
                s.add(IssueRow(number=n, labels_json=labels))
            s.add(RunRow(ticket="3", seq=1, kind="issue", status="running", issue_number=3))
            s.add(RunRow(ticket="4", seq=1, kind="issue", status="failed", issue_number=4))
            s.add(RunRow(ticket="5", seq=1, kind="issue", status="succeeded", issue_number=5, pr_number=9))
            s.add(RunRow(ticket="6", seq=1, kind="issue", status="succeeded", issue_number=6))
            s.commit()
        c = hub.summary("a").counts
        assert (c.backlog, c.ready, c.running, c.failed, c.in_review, c.done) == (1, 1, 1, 1, 1, 0 + 1)
        assert hub.summaries().max_concurrent_total == GlobalSettings().max_concurrent_total
        save_global_settings(home, GlobalSettings(max_concurrent_total=2))
        assert hub.summaries().max_concurrent_total == 2
        with Session(ctx.engine) as s:
            s.add(RunRow(ticket="7", seq=1, kind="issue", status="queued", issue_number=7))
            s.commit()
        with pytest.raises(RepoConflictError) as e:
            await hub.remove("a")
        assert e.value.reason == "runs_active"
        await hub.stop()

    asyncio.run(main())
