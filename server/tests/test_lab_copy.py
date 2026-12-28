"""The Lab's clean copy (#1387): a repo that holds the start commit and its history and nothing later, removed when the job
ends, and the saved prompt with the old worktree paths replaced."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest
from lab_helpers import commit, git, make_repo

from mifal import lab_copy
from mifal.lab_bench import PoolEntry
from mifal.lab_copy import CopyError, clean_copy, clean_up, replay_prompt


class Source:
    """A repo with a start commit, a later fix (the answer), and every other place git could keep it."""

    def __init__(self, tmp_path: Path) -> None:
        self.repo = make_repo(tmp_path / "real")
        commit(self.repo, {"server/old.py": "old\n"}, "history (#1)")
        self.start = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "gc", "-q")  # packed objects ...
        git(self.repo, "checkout", "-q", "-b", "other")
        self.fix = commit(self.repo, {"server/fix.py": "the answer\n"}, "Fix it (#2)")
        self.blob = git(self.repo, "rev-parse", f"{self.fix}:server/fix.py")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "other", "-m", "Merge (#2)")
        self.merge = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "tag", "fixed", self.merge)
        git(self.repo, "notes", "add", "-m", "note", self.merge)
        (self.repo / "server" / "old.py").write_text("dirty\n")
        git(self.repo, "stash", "push", "-q", "-m", "wip")
        commit(self.repo, {"server/loose.py": "loose\n"}, "loose object after the gc (#3)")  # ... and loose ones
        self.entry = PoolEntry(
            ticket=9, run=1, step_id="02-planner", start_commit=self.start, merge_commit=self.merge, planned_files=(), merged_files=(),
            renames=(), size="1-3", area="server", created_at="x",
        )

    def state(self) -> dict[str, str]:
        """Everything a copy must not change in the real repo."""
        g = self.repo / ".git"
        return {
            "refs": git(self.repo, "for-each-ref"), "worktrees": git(self.repo, "worktree", "list", "--porcelain"),
            "objects": git(self.repo, "cat-file", "--batch-all-objects", "--batch-check"), "index": g.joinpath("index").read_bytes().hex(),
            "head": git(self.repo, "rev-parse", "HEAD"), "stash": git(self.repo, "stash", "list"),
            "config": g.joinpath("config").read_text(), "status": git(self.repo, "status", "--porcelain"),
        }


@pytest.fixture
def src(tmp_path):
    return Source(tmp_path)


def run(coro):
    return asyncio.run(coro)


def test_the_copy_holds_the_start_commit_and_its_history_and_nothing_later(src, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_ALTERNATE_OBJECT_DIRECTORIES", str(src.repo / ".git" / "objects"))  # must not leak into the copy

    async def go():
        async with clean_copy(src.repo, src.entry, base=tmp_path / "copies") as c:
            g = lambda *a, **k: lab_copy.git(c.repo, *a, **k)  # noqa: E731
            assert g("rev-parse", "HEAD").stdout.strip() == src.start
            assert [x for x in g("log", "--format=%s").stdout.split("\n") if x] == ["history (#1)", "base"]
            assert (c.repo / "server" / "old.py").read_text() == "old\n" and not (c.repo / "server" / "fix.py").exists()
            for rev in (src.merge, src.fix, src.blob):  # by id, as a commit or a blob
                assert g("cat-file", "-e", rev, check=False).returncode != 0, rev
            assert g("log", "--all", "--oneline").stdout.count("\n") == 2
            assert g("reflog").stdout.strip() == ""
            listed = g("cat-file", "--batch-all-objects", "--batch-check").stdout
            assert not any(x in listed for x in (src.merge, src.fix, src.blob))
            assert g("rev-parse", "--verify", "--quiet", "fixed", check=False).returncode != 0  # no tag
            assert g("for-each-ref").stdout.count("\n") == 1 and g("remote").stdout.strip() == "" and g("stash", "list").stdout == ""
            assert g("notes", "list").stdout.strip() == ""
            assert not (c.repo / ".git" / "objects" / "info" / "alternates").exists()
            assert g("fsck", "--full", check=False).returncode == 0 and g("status", "--porcelain").stdout == ""
            assert c.step.is_dir() and c.root.joinpath(".mifal-lab-copy.json").is_file()
            mark = json.loads(c.root.joinpath(".mifal-lab-copy.json").read_text())
            assert mark["made_by"] == "mifal-lab" and mark["pid"] == os.getpid() and str(src.repo) not in json.dumps(mark)
            return c.root

    root = run(go())
    assert not root.exists()


def test_making_a_copy_does_not_change_the_real_repo(src, tmp_path):
    before = src.state()

    async def go():
        async with clean_copy(src.repo, src.entry, base=tmp_path / "copies"):
            pass

    run(go())
    assert src.state() == before


def test_the_copy_is_gone_after_a_failure(src, tmp_path):
    seen = []

    async def go():
        async with clean_copy(src.repo, src.entry, base=tmp_path / "copies") as c:
            seen.append(c.root)
            raise RuntimeError("the job failed")

    with pytest.raises(RuntimeError):
        run(go())
    assert seen and not seen[0].exists() and list((tmp_path / "copies").iterdir()) == []


def test_the_copy_is_gone_after_a_cancel_in_the_body(src, tmp_path):
    seen: list[Path] = []

    async def go():
        inside = asyncio.Event()

        async def job():
            async with clean_copy(src.repo, src.entry, base=tmp_path / "copies") as c:
                seen.append(c.root)
                inside.set()
                await asyncio.Event().wait()

        task = asyncio.ensure_future(job())
        await inside.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    assert seen and not seen[0].exists()


def test_the_copy_is_gone_after_a_cancel_while_it_is_being_made(src, tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()
    real = lab_copy._build

    def slow(source, entry, root):
        started.set()
        assert release.wait(30)
        real(source, entry, root)

    monkeypatch.setattr(lab_copy, "_build", slow)

    async def go():
        async def job():
            async with clean_copy(src.repo, src.entry, base=tmp_path / "copies"):
                pytest.fail("the body must not run")

        task = asyncio.ensure_future(job())
        await asyncio.to_thread(started.wait, 30)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    assert list((tmp_path / "copies").iterdir()) == []


def test_a_copy_that_would_show_the_fix_is_refused_and_removed(src, tmp_path):
    bad = PoolEntry(**{**src.entry.__dict__, "start_commit": src.merge})  # the "start" already holds the merge

    async def go():
        async with clean_copy(src.repo, bad, base=tmp_path / "copies"):
            pytest.fail("a copy that holds the merge commit must not be handed out")

    with pytest.raises(CopyError):
        run(go())
    assert list((tmp_path / "copies").iterdir()) == []


def test_a_folder_for_copies_inside_the_real_repo_is_refused(src):
    async def go():
        async with clean_copy(src.repo, src.entry, base=src.repo / "tmp"):
            pass

    with pytest.raises(CopyError, match="inside the repo"):
        run(go())


def _marked(base: Path, name: str, pid: int) -> Path:
    d = base / name
    d.mkdir(parents=True)
    (d / lab_copy.MARK).write_text(json.dumps({"made_by": "mifal-lab", "pid": pid}))
    return d


def test_clean_up_removes_only_marked_folders_of_a_dead_process(tmp_path):
    base = tmp_path / "t"
    dead = subprocess.Popen(["true"])
    dead.wait()
    gone = _marked(base, "mifal-lab-dead", dead.pid)
    alive = _marked(base, "mifal-lab-alive", os.getppid())  # another live process
    unmarked = base / "mifal-lab-unmarked"
    unmarked.mkdir()
    (unmarked / "keep.txt").write_text("mine")
    foreign = _marked(base, "mifal-lab-foreign", dead.pid)
    (foreign / lab_copy.MARK).write_text(json.dumps({"made_by": "someone-else", "pid": dead.pid}))
    elsewhere = _marked(base, "not-the-prefix", dead.pid)
    target = tmp_path / "precious"
    target.mkdir()
    (target / lab_copy.MARK).write_text(json.dumps({"made_by": "mifal-lab", "pid": dead.pid}))
    (base / "mifal-lab-link").symlink_to(target, target_is_directory=True)
    removed = clean_up(base)
    assert removed == [gone] and not gone.exists()
    assert alive.exists() and unmarked.joinpath("keep.txt").exists() and foreign.exists() and elsewhere.exists()
    assert (base / "mifal-lab-link").is_symlink() and target.joinpath(lab_copy.MARK).exists()


def test_clean_up_leaves_a_copy_of_this_process_that_is_live(src, tmp_path):
    base = tmp_path / "copies"
    left_over = _marked(base, "mifal-lab-old", os.getpid())  # ours, but no live copy is registered for it

    async def go():
        async with clean_copy(src.repo, src.entry, base=base) as c:
            assert clean_up(base) == [left_over]
            assert c.root.exists()

    run(go())


# -- the saved prompt ----------------------------------------------------------------------------------------------


def test_the_prompt_keeps_everything_but_the_paths_of_the_old_worktree(tmp_path):
    root = tmp_path / "real"
    copy, step = Path("/tmp/mifal-lab-x/repo"), Path("/tmp/mifal-lab-x/step")
    resolved = root.resolve()
    text = "\n".join([
        f"Work in {root}/.mifal/runtime/9/worktree and `{root}/.mifal/runtime/9/worktree/server/a.py`.",
        f"Resolved: /private{resolved}/.mifal/runtime/9/worktree/web and {resolved}/.mifal/runtime/9/worktree",
        "Relative: .mifal/runtime/9/worktree/server and (.mifal/runtime/9/worktree).",
        "Older root: /Users/old/dev/mifal-1/.mifal/runtime/9/worktree/x",
        "Write the plan to /Users/x/mifal/.mifal/runtime/9/runs/1/steps/02-planner/plan.md.",
        "Another ticket: /Users/x/mifal/.mifal/runtime/90/worktree/b.py and .mifal/runtime/99/worktree",
        "Brain notes: /Users/x/.mifal/brain/repos/a/b.md and [[repos/a/conventions/c]]",
    ])
    out = replay_prompt(text, ticket=9, run=1, step_id="02-planner", project_root=root, copy=copy, step_dir=step)
    assert f"{copy}/server/a.py" in out and f"{copy}/web" in out and "Relative: /tmp/mifal-lab-x/repo/server and (/tmp/mifal-lab-x/repo)." in out
    assert "Older root: /tmp/mifal-lab-x/repo/x" in out and "/tmp/mifal-lab-x/step/plan.md" in out
    assert ".mifal/runtime/9/" not in out and ".mifal/runtime/9/worktree" not in out
    assert "/Users/x/mifal/.mifal/runtime/90/worktree/b.py" in out and ".mifal/runtime/99/worktree" in out  # other tickets stay
    assert "/Users/x/.mifal/brain/repos/a/b.md" in out and "[[repos/a/conventions/c]]" in out


def test_a_prompt_without_the_old_paths_is_unchanged(tmp_path):
    text = "Plan it.\n## Brain briefing\n[[a/b]]\n"
    assert replay_prompt(text, ticket=9, run=1, step_id="02-planner", project_root=tmp_path, copy=tmp_path / "c", step_dir=tmp_path / "s") == text


# -- the clean-up at server start ----------------------------------------------------------------------------------


def test_the_server_cleans_up_left_over_copies_only_while_the_toggle_is_on(monkeypatch):
    from mifal import features, lab
    from mifal.home import Home, home_dir
    from mifal.hub import Hub

    calls: list[int] = []
    monkeypatch.setattr(lab_copy, "clean_up", lambda base=None: calls.append(1) or [])
    hub = Hub(Home(home_dir()), background=False)
    run(hub._clean_lab_copies())
    assert calls == []  # the Lab is off: it does nothing
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
    run(hub._clean_lab_copies())
    assert calls == [1]
    monkeypatch.setattr(lab_copy, "clean_up", lambda base=None: (_ for _ in ()).throw(OSError("disk")))
    run(hub._clean_lab_copies())  # a failure never blocks the start


def test_the_server_also_cleans_the_staging_folders_of_every_registered_repo(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from mifal import features, lab, lab_files
    from mifal.home import Home, home_dir
    from mifal.hub import Hub

    seen: list[Path] = []
    monkeypatch.setattr(lab_copy, "clean_up", lambda base=None: [])
    monkeypatch.setattr(lab_files, "clean_incoming", lambda root: seen.append(root) or [])
    hub = Hub(Home(home_dir()), background=False)
    monkeypatch.setattr(hub, "_rows", lambda: [SimpleNamespace(path=str(tmp_path / "a")), SimpleNamespace(path=str(tmp_path / "b"))])
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
    run(hub._clean_lab_copies())
    assert seen == [tmp_path / "a" / ".mifal" / "runtime", tmp_path / "b" / ".mifal" / "runtime"]


def test_a_project_root_with_a_space_is_replaced_whole(tmp_path):
    root = tmp_path / "My Projects" / "repo"
    copy, step = Path("/tmp/mifal-lab-x/repo"), Path("/tmp/mifal-lab-x/step")
    text = f"Work in {root}/.mifal/runtime/9/worktree/server and write {root}/.mifal/runtime/9/runs/1/steps/02-planner/plan.md."
    out = replay_prompt(text, ticket=9, run=1, step_id="02-planner", project_root=root, copy=copy, step_dir=step)
    assert out == "Work in /tmp/mifal-lab-x/repo/server and write /tmp/mifal-lab-x/step/plan.md."
