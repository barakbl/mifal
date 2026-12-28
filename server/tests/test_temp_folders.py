"""The mifal-* folders of the temp folder (#1482): old and unused ones go, everything else stays."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mifal import lab_copy
from mifal.runtime import leftovers, temp_folders

DAY = 86400.0
NOW = 2_000_000_000.0


@pytest.fixture
def temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "tmp"
    base.mkdir()
    monkeypatch.setattr(temp_folders, "read_open", lambda: [])  # nothing is open anywhere
    monkeypatch.setattr(temp_folders, "read_commands", lambda: [])
    return base


def folder(base: Path, name: str, age_days: float, files: tuple[str, ...] = ("a.txt", "sub/b.txt")) -> Path:
    path = base / name
    for f in files:
        (path / f).parent.mkdir(parents=True, exist_ok=True)
        (path / f).write_text("x")
    stamp = NOW - age_days * DAY
    for p in [*path.rglob("*"), path]:
        os.utime(p, (stamp, stamp), follow_symlinks=False)
    return path


def sweep(base: Path, **kw) -> list[str]:
    return sorted(p.name for p in temp_folders.sweep(now=NOW, temp=base, **kw))


def test_an_old_unused_folder_goes_and_a_new_one_stays(temp: Path) -> None:
    folder(temp, "mifal-phone-old", 4)
    folder(temp, "mifal-phone-new", 1)
    folder(temp, "other-old", 40)  # not a mifal folder
    assert sweep(temp) == ["mifal-phone-old"]
    assert sorted(p.name for p in temp.iterdir()) == ["mifal-phone-new", "other-old"]


def test_a_folder_a_program_uses_stays(temp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    held, cwd, named, free = (folder(temp, f"mifal-{n}", 9) for n in ("held", "cwd", "named", "free"))
    monkeypatch.setattr(temp_folders, "read_open", lambda: [str(held / "a.txt"), str(cwd)])  # an open file, a working folder
    monkeypatch.setattr(temp_folders, "read_commands", lambda: [f"node {named}/server.js"])
    assert sweep(temp) == ["mifal-free"]
    assert held.exists() and cwd.exists() and named.exists() and not free.exists()


def test_nothing_goes_when_the_open_files_cannot_be_read(temp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = folder(temp, "mifal-old", 9)
    monkeypatch.setattr(temp_folders, "read_open", lambda: None)
    assert sweep(temp) == [] and old.exists()
    monkeypatch.setattr(temp_folders, "read_open", lambda: [])
    monkeypatch.setattr(temp_folders, "read_commands", lambda: None)
    assert sweep(temp) == [] and old.exists()


def test_a_link_is_never_followed_or_removed(temp: Path, tmp_path: Path) -> None:
    elsewhere = folder(tmp_path, "precious", 30)
    link = temp / "mifal-link"
    link.symlink_to(elsewhere, target_is_directory=True)
    os.utime(link, (NOW - 30 * DAY,) * 2, follow_symlinks=False)
    assert sweep(temp) == []
    assert link.is_symlink() and (elsewhere / "a.txt").exists()


def test_a_link_inside_an_old_folder_is_removed_but_its_target_is_not_followed(temp: Path, tmp_path: Path) -> None:
    elsewhere = folder(tmp_path, "precious", 0)
    old = folder(temp, "mifal-old", 9)
    (old / "to-elsewhere").symlink_to(elsewhere, target_is_directory=True)
    os.utime(old / "to-elsewhere", (NOW - 9 * DAY,) * 2, follow_symlinks=False)
    assert sweep(temp) == ["mifal-old"]
    assert not old.exists() and (elsewhere / "a.txt").exists() and (elsewhere / "sub" / "b.txt").exists()


def test_a_folder_with_a_young_child_is_not_old(temp: Path) -> None:
    f = folder(temp, "mifal-busy", 9)
    os.utime(f / "a.txt", (NOW - DAY,) * 2)  # something in it changed yesterday
    assert sweep(temp) == [] and f.exists()


def test_the_home_a_repo_and_a_lab_copy_stay(temp: Path) -> None:
    home = folder(temp, "mifal-home", 30)
    repo = folder(temp, "mifal-repo", 30)
    inside = folder(temp, "mifal-parent", 30, ("proj/.mifal/config.yaml",))
    copy = folder(temp, "mifal-lab", 30)
    (copy / lab_copy.MARK).write_text("{}")
    gone = folder(temp, "mifal-gone", 30)
    assert sweep(temp, keep=[home, repo, inside / "proj"]) == ["mifal-gone"]
    assert all(p.exists() for p in (home, repo, inside, copy)) and not gone.exists()


def test_work_that_ended_goes_before_it_is_old(temp: Path) -> None:
    """The mark file names the process that made the folder: gone means the work is over, however young the folder."""
    over, mine = folder(temp, "mifal-over", 0), folder(temp, "mifal-mine", 0)
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    (over / temp_folders.MARK_FILE).write_text(json.dumps({"owner_pid": done.pid, "owner_start": 5}))
    temp_folders.mark(mine)  # this process owns it
    assert sweep(temp) == ["mifal-over"] and mine.exists()


def test_the_folders_of_stopped_programs_go_with_the_same_guards(temp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scratch, used, other = (folder(temp, f"mifal-{n}", 0) for n in ("design-check-abc", "phone-def", "x"))
    foreign = folder(temp, "not-ours", 0)
    monkeypatch.setattr(temp_folders, "read_commands", lambda: [f"node {used}/server.js"])  # another program still uses one
    commands = [f"node {scratch}/e2e/server.js --port 1", f"python {used}/app.py", f"sleep 1 {foreign}/x", "ls /nowhere/mifal-nothing"]
    removed = temp_folders.remove_named(commands, temp=temp)
    assert [p.name for p in removed] == ["mifal-design-check-abc"]
    assert used.exists() and other.exists() and foreign.exists() and not scratch.exists()


def test_the_keep_list_holds_every_registered_repo_and_is_none_when_the_registry_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mifal import doctor

    monkeypatch.setattr(doctor, "registered_roots", lambda home: [tmp_path / "a", tmp_path / "b"])
    keep = temp_folders.keep_list(tmp_path / "a", tmp_path / "home")
    assert keep is not None and {tmp_path / "a", tmp_path / "b", tmp_path / "home"} <= set(keep)
    monkeypatch.setattr(doctor, "registered_roots", lambda home: [])  # unreadable or empty: any doubt keeps the folders
    assert temp_folders.keep_list(tmp_path / "a", tmp_path / "home") is None


def test_a_second_registered_repo_in_a_mifal_folder_is_never_removed(temp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal import doctor

    other = folder(temp, "mifal-other-repo", 30)
    (other / "proj").mkdir()
    gone = folder(temp, "mifal-gone", 30)
    monkeypatch.setattr(doctor, "registered_roots", lambda home: [other / "proj"])
    keep = temp_folders.keep_list(temp / "elsewhere", temp / "home")
    assert keep is not None
    assert sweep(temp, keep=keep) == ["mifal-gone"]
    assert other.exists() and not gone.exists()


def test_a_marked_scratch_folder_records_its_owner(tmp_path: Path) -> None:
    temp_folders.mark(tmp_path)
    data = json.loads((tmp_path / temp_folders.MARK_FILE).read_text())
    assert data["owner_pid"] == os.getpid() and data["owner_start"] == leftovers.read_starts([os.getpid()])[os.getpid()]


def test_the_real_reader_sees_an_open_file_and_a_working_folder(tmp_path: Path) -> None:
    """`lsof` on macOS, `/proc` on Linux: a file this process holds open is among the paths in use."""
    held = tmp_path / "held.txt"
    with held.open("w"):
        paths = temp_folders._open_paths()
    assert paths is not None and str(held.resolve()) in paths
