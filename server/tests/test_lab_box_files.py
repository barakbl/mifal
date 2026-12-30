"""Files into the Lab's box and results out of it (#1463) without Docker: the tar that goes in (a clean repo copy, redacted past
runs), the hostile tars that may come out, what is stored, and what is left behind. The same paths on a real container are in
test_lab_box_docker.py."""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import io
import json
import os
import subprocess
import sys
import tarfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from lab_helpers import commit, git, make_repo

from mifal import lab_box, lab_box_helper, lab_copy, lab_files
from mifal.config import Project
from mifal.lab_box import BoxError, Done
from mifal.lab_files import RunRef
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.redact import Redactor

TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2
EXPERIMENT = 7


def red() -> Redactor:
    return Redactor(env={})


# ---- tars made by hand ----


def make_tar(members: list[tuple[tarfile.TarInfo, bytes | None]], *, end: bool = True) -> bytes:
    """Headers and data by hand, so that a test can cut the tar anywhere (no padding to a whole record)."""
    raw = b""
    for info, data in members:
        raw += info.tobuf(tarfile.PAX_FORMAT) + (data or b"") + b"\0" * (-len(data or b"") % 512)
    return raw + (b"\0" * 1024 if end else b"")


def reg(name: str, text: bytes | str = b"hello\n") -> tuple[tarfile.TarInfo, bytes]:
    data = text.encode() if isinstance(text, str) else text
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


def odd(name: str, kind: bytes, link: str = "") -> tuple[tarfile.TarInfo, None]:
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, link
    return info, None


def names(result: lab_files.Results) -> list[str]:
    return [n for n, _d in result.files]


def why_of(result: lab_files.Results, path: str) -> str:
    return next(i["why"] for i in result.left_out.items if i["path"] == path)


HOSTILE: dict[str, tuple[tarfile.TarInfo, bytes | None]] = {
    "link.txt": odd("link.txt", tarfile.SYMTYPE, "/etc/passwd"),
    "hard.txt": odd("hard.txt", tarfile.LNKTYPE, "/etc/passwd"),
    "../escape.txt": reg("../escape.txt"),
    "a/../../escape.txt": reg("a/../../escape.txt"),
    "/abs.txt": reg("/abs.txt"),
    "dev.txt": odd("dev.txt", tarfile.CHRTYPE),
    "pipe.txt": odd("pipe.txt", tarfile.FIFOTYPE),
    "block.txt": odd("block.txt", tarfile.BLKTYPE),
    "back\\slash.txt": reg("back\\slash.txt"),
    "ctl\x07.txt": reg("ctl\x07.txt"),
    "empty//part.txt": reg("empty//part.txt"),
    ".env": reg(".env", "A=1\n"),
    "keys/id_rsa": reg("keys/id_rsa"),
    "deploy.pem": reg("deploy.pem"),
    f"{TOKEN}.txt": reg(f"{TOKEN}.txt"),
    "binary.bin": reg("binary.bin", b"\x00\x01\x02 binary"),
    "latin1.txt": reg("latin1.txt", b"caf\xe9\n"),
    "x/" * 11 + "deep.txt": reg("x/" * 11 + "deep.txt"),
    "long" + "n" * 300: reg("long" + "n" * 300),
}


def tree_of(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_a_hostile_member_is_left_out_with_a_reason_and_the_good_files_around_it_are_kept(name: str) -> None:
    result = lab_files.read_results(make_tar([reg("first.txt"), HOSTILE[name], reg("last.txt")]), red())
    assert names(result) == ["first.txt", "last.txt"], name
    assert len(result.left_out.items) == 1 and result.left_out.items[0]["why"], name
    assert result.broken == ""


def test_a_file_with_a_token_comes_out_without_it() -> None:
    result = lab_files.read_results(make_tar([reg("report.md", f"the key is {TOKEN} ok\n")]), red())
    assert names(result) == ["report.md"]
    assert TOKEN not in result.files[0][1].decode() and "«redacted»" in result.files[0][1].decode()


def test_a_token_in_a_name_is_not_listed_either() -> None:
    result = lab_files.read_results(make_tar([HOSTILE[f"{TOKEN}.txt"]]), red())
    assert result.files == [] and TOKEN not in json.dumps(result.left_out.items)


def sparse_header(name: str, claimed: int) -> bytes:
    """A 512-byte GNU header of type `S` (a sparse file) that claims `claimed` bytes, with a valid checksum."""
    block = bytearray(tarfile.TarInfo(name).tobuf(tarfile.GNU_FORMAT)[:512])
    block[156:157] = tarfile.GNUTYPE_SPARSE
    block[124:136] = b"%011o\0" % claimed
    block[148:156] = b" " * 8
    block[148:156] = b"%06o\0 " % sum(block)
    return bytes(block)


def test_a_sparse_member_that_claims_ten_gigabytes_is_never_read() -> None:
    tar = make_tar([reg("first.txt")], end=False) + sparse_header("sparse.txt", 10 * 1024**3) + b"\0" * 1024
    result = lab_files.read_results(tar, red())
    assert "first.txt" in names(result) and "sparse.txt" not in names(result)
    assert why_of(result, "sparse.txt") == "not a regular file" or result.broken


def test_a_member_that_claims_more_than_the_tar_holds_ends_the_reading_and_keeps_what_came_before() -> None:
    info = tarfile.TarInfo("huge.txt")
    info.size = 10 * 1024**3
    head = make_tar([reg("first.txt")], end=False) + info.tobuf(tarfile.PAX_FORMAT) + b"x" * 100
    result = lab_files.read_results(head, red())
    assert names(result) == ["first.txt"] and result.broken and why_of(result, "huge.txt") == "cut off"


def test_a_file_over_the_byte_limit_is_left_out_and_smaller_ones_after_it_are_taken() -> None:
    tar = make_tar([reg("a.txt", "x" * 400), reg("big.txt", "y" * 900), reg("b.txt", "z" * 300), reg("c.txt", "w" * 301)])
    result = lab_files.read_results(tar, red(), max_bytes=1000)
    assert names(result) == ["a.txt", "b.txt"]
    assert {i["path"] for i in result.left_out.items} == {"big.txt", "c.txt"}
    assert sum(len(d) for _n, d in result.files) <= 1000


def test_a_single_file_over_the_limit_is_left_out_before_it_is_read() -> None:
    result = lab_files.read_results(make_tar([reg("big.txt", "y" * 5000), reg("ok.txt")]), red(), max_bytes=1000)
    assert names(result) == ["ok.txt"] and "MB" in why_of(result, "big.txt")


def test_too_many_files_keep_the_first_200_and_list_the_rest() -> None:
    result = lab_files.read_results(make_tar([reg(f"f{i:03}.txt", "x") for i in range(201)]), red())
    assert len(result.files) == 200 and names(result)[-1] == "f199.txt"
    assert result.left_out.items == [{"path": "f200.txt", "why": "over 200 files"}]


def test_the_listing_of_what_was_left_out_is_bounded() -> None:
    tar = make_tar([reg(f"b{i}.bin", b"\0") for i in range(lab_files.LEFT_OUT_NAMES + 5)])
    result = lab_files.read_results(tar, red())
    assert len(result.left_out.items) == lab_files.LEFT_OUT_NAMES and result.left_out.more == 5


def test_names_that_differ_only_in_case_or_form_clash() -> None:
    cases = [
        [reg("A.txt"), reg("a.txt")], [reg("same.txt"), reg("same.txt")], [reg("caf\u00e9.txt"), reg("cafe\u0301.txt")],
        [reg("d/x.txt"), reg("D/y.txt"), reg("d")], [reg("d"), reg("d/x.txt")], [reg("d/x.txt"), reg("D")],
    ]
    for members in cases:
        result = lab_files.read_results(make_tar(members), red())
        assert len(result.files) < len(members) and any("clashes" in i["why"] for i in result.left_out.items), [m[0].name for m in members]


def test_a_tar_that_is_cut_off_keeps_the_files_before_the_break() -> None:
    whole = make_tar([reg("a.txt", "a" * 2000), reg("b.txt", "b" * 2000)])
    result = lab_files.read_results(whole[: 512 + 2048 + 512 + 600], red())
    assert names(result) == ["a.txt"] and result.broken


def test_a_compressed_tar_and_nonsense_are_refused_whole() -> None:
    gz = gzip.compress(make_tar([reg("a.txt")]))
    for data in (gz, b"not a tar at all" * 100, b""):
        result = lab_files.read_results(data, red())
        assert result.files == [] and result.broken, data[:8]


def test_folders_in_a_tar_are_not_stored_and_an_empty_tar_is_fine() -> None:
    folder = tarfile.TarInfo("sub")
    folder.type = tarfile.DIRTYPE
    result = lab_files.read_results(make_tar([(folder, None), reg("sub/a.txt")]), red())
    assert names(result) == ["sub/a.txt"]
    assert lab_files.read_results(make_tar([]), red()).files == []


# ---- storing ----


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "real")


@pytest.fixture
def project(repo: Path) -> Project:
    (repo / ".mifal").mkdir(exist_ok=True)
    return Project(root=repo, config={})


def stored(project: Project, tar: bytes) -> Path:
    paths = RuntimePaths(project)
    return lab_files.store(paths, EXPERIMENT, lab_files.read_results(tar, red()))


def test_nothing_hostile_is_written_outside_the_experiments_folder(project: Project, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    members = [reg("good.txt"), *HOSTILE.values(), reg("sub/good2.txt", f"t {TOKEN}")]
    before = tree_of(project.root)
    results = stored(project, make_tar(members))
    lab = RuntimePaths(project).lab_dir(EXPERIMENT)
    assert results == lab / "results"
    assert tree_of(outside) == set()
    added = tree_of(project.root) - before
    inside = str(lab.relative_to(project.root))
    assert all(inside.startswith(p) or p.startswith(inside) for p in added)  # a parent of the experiment folder, or something in it
    assert sorted(p.relative_to(results / "files").as_posix() for p in (results / "files").rglob("*") if p.is_file()) == ["good.txt", "sub/good2.txt"]
    assert TOKEN not in (results / "files" / "sub" / "good2.txt").read_text()
    manifest = json.loads((results / "manifest.json").read_text())
    assert [f["path"] for f in manifest["files"]] == ["good.txt", "sub/good2.txt"] and manifest["left_out"]
    assert TOKEN not in json.dumps(manifest)
    assert not any(p.name.startswith(".incoming") for p in lab.iterdir())
    for p in results.rglob("*"):
        assert not p.is_symlink() and (p.stat().st_mode & 0o077) == 0


def test_a_second_collection_replaces_the_first(project: Project) -> None:
    stored(project, make_tar([reg("one.txt"), reg("two.txt")]))
    folder = stored(project, make_tar([reg("three.txt")]))
    assert [p.name for p in (folder / "files").iterdir()] == ["three.txt"]
    assert not [p for p in folder.parent.iterdir() if p.name.startswith(".incoming")]


def test_a_results_folder_that_is_a_link_is_replaced_never_followed(project: Project, tmp_path: Path) -> None:
    lab = RuntimePaths(project).lab_dir(EXPERIMENT)
    lab.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (lab / "results").symlink_to(outside)
    stored(project, make_tar([reg("a.txt")]))
    assert list(outside.iterdir()) == [] and not (lab / "results").is_symlink()


def test_an_experiment_folder_that_is_a_link_is_refused(project: Project, tmp_path: Path) -> None:
    paths = RuntimePaths(project)
    (paths.root / "_lab").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    paths.lab_dir(EXPERIMENT).symlink_to(outside)
    with pytest.raises(BoxError) as caught:
        stored(project, make_tar([reg("a.txt")]))
    assert caught.value.what and caught.value.next
    assert list(outside.iterdir()) == []


def test_a_failure_while_storing_leaves_no_staging_folder_and_keeps_the_earlier_results(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    first = stored(project, make_tar([reg("old.txt")]))
    real_write = lab_files._write_new

    def boom(path: Path, data: bytes) -> None:
        if path.name == "manifest.json":
            raise OSError("disk trouble")
        real_write(path, data)

    monkeypatch.setattr(lab_files, "_write_new", boom)
    with pytest.raises(OSError, match="disk trouble"):
        stored(project, make_tar([reg("new.txt")]))
    assert [p.name for p in (first / "files").iterdir()] == ["old.txt"]
    assert [p.name for p in first.parent.iterdir()] == ["results"]


def test_a_second_move_that_fails_puts_the_earlier_results_back_complete(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    first = stored(project, make_tar([reg("old.txt"), reg("sub/old2.txt")]))
    manifest = (first / "manifest.json").read_text()
    real_rename = os.rename

    def rename(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(dst).name == "results" and Path(src).name.startswith(".incoming") and not str(src).endswith("-old"):
            raise OSError("no room for the new folder")  # the move of the new folder; the earlier one is already aside
        real_rename(src, dst)

    monkeypatch.setattr(lab_files.os, "rename", rename)
    with pytest.raises(OSError, match="no room"):
        stored(project, make_tar([reg("new.txt")]))
    monkeypatch.undo()
    assert sorted(p.relative_to(first / "files").as_posix() for p in (first / "files").rglob("*") if p.is_file()) == ["old.txt", "sub/old2.txt"]
    assert (first / "manifest.json").read_text() == manifest
    assert [p.name for p in first.parent.iterdir()] == ["results"]  # no staging and no "-old" folder left


def test_a_stop_between_the_two_moves_is_repaired_at_the_next_start(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = RuntimePaths(project)
    lab = paths.lab_dir(EXPERIMENT)
    old, staging = lab / ".incoming-111-aaa-old", lab / ".incoming-111-aaa"
    for folder, name in ((old, "old.txt"), (staging, "new.txt")):
        (folder / "files").mkdir(parents=True)
        (folder / "files" / name).write_text(name)
        (folder / "manifest.json").write_text("{}")
    monkeypatch.setattr(lab_files, "pid_alive", lambda pid: False)
    removed = lab_files.clean_incoming(paths.root)
    assert [p.name for p in removed] == [".incoming-111-aaa"]  # the earlier results were put back, not removed
    assert sorted(p.name for p in lab.iterdir()) == ["results"]
    assert [p.name for p in (lab / "results" / "files").iterdir()] == ["old.txt"]
    assert (lab / "results" / "manifest.json").is_file()


def test_the_newest_earlier_results_come_back_and_older_ones_and_leftovers_go(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = RuntimePaths(project)
    lab = paths.lab_dir(EXPERIMENT)
    for i, name in enumerate(("a", "b")):
        folder = lab / f".incoming-111-{name}-old"
        (folder / "files").mkdir(parents=True)
        (folder / "files" / f"{name}.txt").write_text(name)
        os.utime(folder, (1_000_000 + i, 1_000_000 + i))
    monkeypatch.setattr(lab_files, "pid_alive", lambda pid: False)
    removed = lab_files.clean_incoming(paths.root)
    assert [p.name for p in removed] == [".incoming-111-a-old"]
    assert [p.name for p in (lab / "results" / "files").iterdir()] == ["b.txt"]


def test_earlier_results_that_are_still_there_are_not_replaced_by_a_leftover(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = RuntimePaths(project)
    lab = paths.lab_dir(EXPERIMENT)
    for name, text in (("results", "kept"), (".incoming-111-a-old", "leftover")):
        (lab / name / "files").mkdir(parents=True)
        (lab / name / "files" / "x.txt").write_text(text)
    monkeypatch.setattr(lab_files, "pid_alive", lambda pid: False)
    assert [p.name for p in lab_files.clean_incoming(paths.root)] == [".incoming-111-a-old"]
    assert (lab / "results" / "files" / "x.txt").read_text() == "kept"


def test_clean_incoming_removes_a_dead_process_folder_and_keeps_a_live_one(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = RuntimePaths(project)
    lab = paths.lab_dir(EXPERIMENT)
    dead, other, mine, plain = lab / ".incoming-111-aaa", lab / ".incoming-222-bbb", lab / f".incoming-{os.getpid()}-ccc", lab / "results"
    for d in (dead, other, mine, plain):
        (d / "files").mkdir(parents=True)
        (d / "files" / "x").write_text("x")
    (paths.root / "_lab" / "x").mkdir()
    (paths.root / "_lab" / "x" / ".incoming-111-zzz").mkdir()  # not an experiment folder
    link = lab / ".incoming-111-link"
    link.symlink_to(project.root)
    monkeypatch.setattr(lab_files, "pid_alive", lambda pid: pid == 222)
    removed = lab_files.clean_incoming(paths.root)
    assert sorted(p.name for p in removed) == [".incoming-111-aaa", f".incoming-{os.getpid()}-ccc"]
    assert other.exists() and plain.exists() and link.is_symlink() and (paths.root / "_lab" / "x" / ".incoming-111-zzz").exists()


def test_clean_incoming_keeps_the_staging_folder_of_a_live_collection(project: Project) -> None:
    paths = RuntimePaths(project)
    lab = paths.lab_dir(EXPERIMENT)
    lab.mkdir(parents=True)
    live = lab / f".incoming-{os.getpid()}-live"
    live.mkdir()
    with lab_files._live_lock:
        lab_files._live_incoming.add(live)
    try:
        assert lab_files.clean_incoming(paths.root) == [] and live.exists()
    finally:
        with lab_files._live_lock:
            lab_files._live_incoming.discard(live)


# ---- the helper in the box: `pack` on a stand-in /work/out ----


def pack(work: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[bytes, dict[str, Any]]:
    out, err = io.BytesIO(), io.StringIO()
    monkeypatch.setattr(lab_box_helper, "WORK", str(work))
    monkeypatch.setattr(sys, "stdout", type("S", (), {"buffer": out, "flush": lambda self: None})())
    monkeypatch.setattr(sys, "stderr", err)
    lab_box_helper.op_pack({})
    return out.getvalue(), json.loads(err.getvalue().strip().splitlines()[-1])


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    out = tmp_path / "work" / "out"
    out.mkdir(parents=True)
    return out


def test_pack_takes_regular_files_and_lists_links_pipes_and_deep_folders(out_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (out_dir / "report.md").write_text("report\n")
    (out_dir / "z").mkdir()
    (out_dir / "z" / "inner.txt").write_text("inner\n")
    (out_dir / "link").symlink_to("/etc/passwd")
    (out_dir / "dirlink").symlink_to(tmp_path)
    os.mkfifo(out_dir / "pipe")
    deep = out_dir
    for i in range(12):
        deep = deep / f"d{i}"
    deep.mkdir(parents=True)
    (deep / "deep.txt").write_text("deep")
    data, said = pack(out_dir.parent, monkeypatch)
    assert sorted(m.name for m in tarfile.open(fileobj=io.BytesIO(data)).getmembers()) == ["report.md", "z/inner.txt"]
    assert {i["path"] for i in said["left_out"]} >= {"link", "dirlink", "pipe"} and any("deeper" in i["why"] for i in said["left_out"])


def test_pack_puts_the_files_of_the_top_folder_first(out_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (out_dir / "a").mkdir()
    (out_dir / "a" / "first-by-name.txt").write_text("x")
    (out_dir / "zzz.txt").write_text("x")
    data, _ = pack(out_dir.parent, monkeypatch)
    assert [m.name for m in tarfile.open(fileobj=io.BytesIO(data)).getmembers()] == ["zzz.txt", "a/first-by-name.txt"]


def test_pack_keeps_to_its_limits(out_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(205):
        (out_dir / f"f{i:03}.txt").write_text("x")
    big = out_dir / "sparse.bin"
    with open(big, "wb") as fh:
        fh.truncate(10 * 1024**3 if os.statvfs(out_dir).f_bavail > 0 else 1)  # a sparse file: no real disk is used
    data, said = pack(out_dir.parent, monkeypatch)
    members = tarfile.open(fileobj=io.BytesIO(data)).getmembers()
    assert len(members) == 200 and "sparse.bin" not in [m.name for m in members]
    assert sum(1 for i in said["left_out"] if i["why"] == "over 200 files") == 5
    assert any(i["path"] == "sparse.bin" and "MB" in i["why"] for i in said["left_out"])


def test_pack_stops_at_the_byte_limit_and_takes_the_smaller_files_after(out_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_box_helper, "PACK_BYTES", 1024 * 1024)
    (out_dir / "a.txt").write_bytes(b"a" * 700_000)
    (out_dir / "b.txt").write_bytes(b"b" * 700_000)
    (out_dir / "c.txt").write_bytes(b"c" * 100)
    data, said = pack(out_dir.parent, monkeypatch)
    assert [m.name for m in tarfile.open(fileobj=io.BytesIO(data)).getmembers()] == ["a.txt", "c.txt"]
    assert [i["path"] for i in said["left_out"]] == ["b.txt"]


def test_pack_refuses_an_out_that_is_a_link_or_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(ValueError, match="does not exist"):
        pack(work, monkeypatch)
    (tmp_path / "elsewhere").mkdir()
    (work / "out").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="not a folder"):
        pack(work, monkeypatch)


def test_the_helper_answers_pack_with_a_tar_only_and_never_a_json_line(out_dir: Path, tmp_path: Path) -> None:
    (out_dir / "a.txt").write_text("a\n")
    source = lab_box.helper_source().replace('WORK = "/work"', f"WORK = {str(out_dir.parent)!r}")
    done = subprocess.run([sys.executable, "-I", "-c", source], input=json.dumps({"op": "pack"}).encode(), capture_output=True, check=False)
    assert done.returncode == 0, done.stderr
    assert [m.name for m in tarfile.open(fileobj=io.BytesIO(done.stdout)).getmembers()] == ["a.txt"]
    missing = subprocess.run([sys.executable, "-I", "-c", source.replace(str(out_dir.parent), str(tmp_path / "nothing"))], input=json.dumps({"op": "pack"}).encode(), capture_output=True, check=False)
    assert missing.returncode == 1 and missing.stdout == b"" and b"does not exist" in missing.stderr


def test_what_the_helper_says_it_left_out_is_untrusted_text(project: Project) -> None:
    said = json.dumps({"left_out": [{"path": f"{TOKEN}\x1b[31m" + "p" * 500, "why": "a link"}, {"path": 5}, "x"], "more": 3}).encode()
    items, more = lab_files._helper_list(b"warning\n" + said + b"\n", red())
    assert more == 3 and len(items) == 1 and TOKEN not in items[0]["path"] and len(items[0]["path"]) <= 200 and "\x1b" not in items[0]["path"]
    unread, _more = lab_files._helper_list(b"nothing useful\n", red())
    assert len(unread) == 1 and "could not be read" in unread[0]["why"]
    assert lab_files._helper_list(b"", red()) == ([], 0)
    assert lab_files._helper_list(json.dumps({"more": True}).encode(), red()) == ([], 0)


# ---- going in, on a stand-in box ----


class FakeBox:
    def __init__(self) -> None:
        self.tar: bytes | None = None
        self.closed = False
        self.fail: BaseException | None = None
        self.entered = asyncio.Event()
        self.hang = False
        self.copies_at_put: list[Path] = []
        self.base: Path | None = None
        self.out: Done = Done(0, b"", b'{"left_out": [], "more": 0}\n')
        self.ended: list[bool] = []

    async def put(self, tar: Path) -> None:
        self.entered.set()
        if self.base is not None:
            self.copies_at_put = [p for p in self.base.iterdir() if p.name.startswith(lab_copy.PREFIX)]
        if self.hang:
            await asyncio.Event().wait()
        if self.fail is not None:
            raise self.fail
        self.tar = Path(tar).read_bytes()

    async def take(self, end: bool = True) -> Done:
        self.ended.append(end)
        return self.out


@pytest.fixture
def fake_box(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeBox:
    box = FakeBox()
    box.base = tmp_path / "copies"

    async def ok() -> str:
        return "Docker test"

    @contextlib.asynccontextmanager
    async def opened(experiment: str, say: Any = None, check: bool = True) -> AsyncIterator[FakeBox]:
        try:
            yield box
        finally:
            box.closed = True

    monkeypatch.setattr(lab_box, "require_docker", ok)
    monkeypatch.setattr(lab_box.Box, "open", staticmethod(opened))
    return box


class Past:
    """A repo with a start commit, a later commit, and a past run of ticket 9."""

    def __init__(self, repo: Path) -> None:
        commit(repo, {"server/a.py": "a = 1\n"}, "start (#1)")
        self.start = git(repo, "rev-parse", "HEAD")
        self.later = commit(repo, {"server/answer.py": "the answer\n"}, "Fix it (#2)")
        git(repo, "reset", "-q", "--hard", self.start)  # the later commit now lives only as an object
        git(repo, "branch", "later", self.later)
        runs = repo / ".mifal" / "runtime" / "9"
        run = runs / "runs" / "1"
        (run / "steps" / "02-planner").mkdir(parents=True)
        (run / "run.json").write_text('{"status": "done"}\n')
        (run / "steps" / "02-planner" / "output.md").write_text(f"the plan, key {TOKEN}\n")
        (run / "steps" / "02-planner" / "shot.png").write_bytes(b"\x89PNG\0\0")
        (run / ".env").write_text("SECRET=1\n")
        (run / "link").symlink_to("/etc/passwd")
        os.mkfifo(run / "pipe")
        (runs / "worktree").mkdir()
        (runs / "worktree" / "checkout.txt").write_text("a worktree file")


@pytest.fixture
def past(repo: Path, project: Project) -> Past:
    return Past(repo)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def fill(project: Project, past: Past, base: Path, *, runs: tuple[RunRef, ...] = (RunRef(9, 1),), commit_: str | None = None) -> tuple[dict[str, Any], lab_files.Filled]:
    async with lab_files.open_box(project, EXPERIMENT, commit_ if commit_ is not None else past.start, runs, base=base) as filled:
        # the copy on the host is already gone while the box is alive
        assert [p for p in base.iterdir() if p.name.startswith(lab_copy.PREFIX)] == []
        return {}, filled


def unpack(tar: bytes, where: Path) -> Path:
    where.mkdir()
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(where, filter="data")
    return where


def test_a_repo_copy_and_a_past_run_go_in_and_nothing_of_a_later_ticket(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    base = tmp_path / "copies"
    _, filled = run(fill(project, past, base))
    assert fake_box.tar is not None and fake_box.closed
    assert len(fake_box.copies_at_put) == 1  # the copy is on the host while the files go in, and gone before `open_box` yields
    members = {m.name: m for m in tarfile.open(fileobj=io.BytesIO(fake_box.tar)).getmembers()}
    assert {"repo", "repo/server/a.py", "repo/.git", "out", "runs/9/1/run.json", "runs/9/1/steps/02-planner/output.md"} <= set(members)
    assert all(m.uid == 1000 and m.gid == 1000 for m in members.values()) and members["out"].isdir()
    root = unpack(fake_box.tar, tmp_path / "box")
    copy = root / "repo"
    assert git(copy, "rev-parse", "HEAD") == past.start and git(copy, "status", "--porcelain") == ""
    assert subprocess.run(["git", "-C", str(copy), "cat-file", "-e", past.later], check=False).returncode != 0  # no later commit
    assert git(copy, "remote") == "" and "later" not in git(copy, "branch", "--all")
    plan = (root / "runs/9/1/steps/02-planner/output.md").read_text()
    assert TOKEN not in plan and "«redacted»" in plan and plan.startswith("the plan, key ")
    assert not any(n.startswith("runs/9/worktree") or "checkout.txt" in n for n in members)
    left = {i["path"]: i["why"] for i in filled.left_out}
    assert left == {
        "runs/9/1/.env": "a secret file", "runs/9/1/link": "a link", "runs/9/1/pipe": "not a regular file",
        "runs/9/1/steps/02-planner/shot.png": "not text",
    }
    inputs = json.loads((RuntimePaths(project).lab_dir(EXPERIMENT) / "inputs.json").read_text())
    assert inputs["commit"] == past.start and inputs["runs"] == [{"ticket": 9, "run": 1, "files": 2}] and inputs["left_out"] == filled.left_out
    assert TOKEN not in json.dumps(inputs)
    assert [p.name for p in base.iterdir()] == []


def test_a_name_for_a_commit_is_resolved_and_a_bad_one_is_refused(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    _, filled = run(fill(project, past, tmp_path / "copies", runs=(), commit_="HEAD"))
    assert filled.commit == past.start
    for bad in ("0" * 40, "nope", "--output=/tmp/x", "", "a b"):
        with pytest.raises(BoxError) as caught:
            run(fill(project, past, tmp_path / "copies", runs=(), commit_=bad))
        assert caught.value.what and caught.value.next, bad


def test_a_run_that_is_not_there_is_refused_before_any_copy(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    for ref in (RunRef(9, 2), RunRef(8, 1), RunRef(0, 1), RunRef(9, 0)):
        with pytest.raises(BoxError) as caught:
            run(fill(project, past, tmp_path / "copies", runs=(ref,)))
        assert "not there" in caught.value.what and caught.value.next
    assert fake_box.tar is None and not (tmp_path / "copies").exists()


def test_a_repo_that_is_too_big_says_both_numbers_and_never_makes_a_box(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_box, "WORK_BYTES", lab_box.WORK_RESERVE_BYTES + 1024 * 1024)  # room for 1 MB

    async def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no box may be made for a copy that does not fit")

    monkeypatch.setattr(lab_box.Box, "open", staticmethod(never))
    # a repo whose copy needs a few MB
    for i in range(3):
        commit(project.root, {f"data{i}.txt": os.urandom(400_000).hex()}, f"data {i}")
    head = git(project.root, "rev-parse", "HEAD")
    with pytest.raises(BoxError) as caught:
        run(fill(project, past, tmp_path / "copies", runs=(), commit_=head))
    assert "needs " in caught.value.what and "has room for 1 MB" in caught.value.what and caught.value.next
    assert [p.name for p in (tmp_path / "copies").iterdir()] == []


def test_a_copy_that_fills_the_box_in_spite_of_the_estimate_is_the_same_kind_of_error(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    fake_box.fail = lab_box.NoSpace()
    with pytest.raises(BoxError) as caught:
        run(fill(project, past, tmp_path / "copies"))
    assert "did not fit" in caught.value.what and "room for" in caught.value.what and caught.value.next
    assert fake_box.closed and [p.name for p in (tmp_path / "copies").iterdir()] == []


def test_docker_missing_and_not_running_say_so_before_any_copy_is_made(project: Project, past: Past, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[Any] = []
    monkeypatch.setattr(lab_copy, "clean_copy", lambda *a, **k: made.append(a))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(lab_box.DockerMissing) as missing:
        run(fill(project, past, tmp_path / "copies"))
    assert missing.value.what == "Docker is not installed" and missing.value.next == lab_box.NEXT_INSTALL

    async def not_running() -> tuple[str, str]:
        return "not_running", "cannot connect"

    monkeypatch.setattr(lab_box, "docker_path", lambda: "/usr/bin/docker")
    monkeypatch.setattr(lab_box, "status", not_running)
    with pytest.raises(lab_box.DockerNotRunning) as stopped:
        run(fill(project, past, tmp_path / "copies"))
    assert stopped.value.what == "Docker is not running" and stopped.value.next == lab_box.NEXT_START
    assert made == [] and not (tmp_path / "copies").exists()


def test_no_copy_and_no_box_is_left_after_a_failed_put(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    fake_box.fail = BoxError("the files could not be put in the box: boom", "mifal doctor")
    with pytest.raises(BoxError, match="boom"):
        run(fill(project, past, tmp_path / "copies"))
    assert fake_box.closed and [p.name for p in (tmp_path / "copies").iterdir()] == []


def test_no_copy_and_no_box_is_left_after_a_failure_in_the_body(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    async def go() -> None:
        async with lab_files.open_box(project, EXPERIMENT, past.start, (), base=tmp_path / "copies"):
            raise RuntimeError("the agent broke")

    with pytest.raises(RuntimeError, match="agent broke"):
        run(go())
    assert fake_box.closed and [p.name for p in (tmp_path / "copies").iterdir()] == []


def test_no_copy_and_no_box_is_left_after_a_stop_while_the_files_go_in(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path) -> None:
    fake_box.hang = True

    async def go() -> None:
        task = asyncio.ensure_future(fill(project, past, tmp_path / "copies"))
        await fake_box.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    assert fake_box.closed and [p.name for p in (tmp_path / "copies").iterdir()] == []


def test_a_copy_left_by_a_killed_mifal_is_removed_at_the_next_start(project: Project, past: Past, fake_box: FakeBox, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "copies"
    left = base / f"{lab_copy.PREFIX}old"
    left.mkdir(parents=True)
    (left / lab_copy.MARK).write_text(json.dumps({"made_by": lab_copy.MADE_BY, "pid": 99999999}))
    (left / "in.tar").write_bytes(b"x")
    staging = RuntimePaths(project).lab_dir(EXPERIMENT) / ".incoming-99999999-dead"
    staging.mkdir(parents=True)
    other = base / "somebody-elses"
    other.mkdir()
    monkeypatch.setattr(lab_copy, "pid_alive", lambda pid: False)
    monkeypatch.setattr(lab_files, "pid_alive", lambda pid: False)
    run(fill(project, past, base, runs=()))
    assert not left.exists() and not staging.exists() and other.exists()


# ---- going out ----


def test_collect_reads_checks_and_stores_what_the_box_gives(project: Project, fake_box: FakeBox) -> None:
    members = [reg("report.md", f"found {TOKEN}\n"), HOSTILE["link.txt"], HOSTILE["../escape.txt"], reg("notes/a.txt")]
    fake_box.out = Done(0, make_tar(members), json.dumps({"left_out": [{"path": "pipe", "why": "not a regular file"}], "more": 0}).encode())
    got = run(lab_files.collect(project, EXPERIMENT, fake_box))  # type: ignore[arg-type]
    assert got.files == ["report.md", "notes/a.txt"] and got.folder == RuntimePaths(project).lab_dir(EXPERIMENT) / "results"
    assert {i["path"] for i in got.left_out} == {"pipe", "link.txt", "../escape.txt"}
    assert TOKEN not in (got.folder / "files" / "report.md").read_text()
    assert not (project.root / ".mifal" / "runtime" / "escape.txt").exists() and not (got.folder / "escape.txt").exists()


def test_a_snapshot_collects_without_ending_anything_and_the_stored_files_go_back_under_out(project: Project, fake_box: FakeBox, tmp_path: Path) -> None:
    fake_box.out = Done(0, make_tar([reg("report.md", "one\n"), reg("drafts/1.yaml", "two\n"), HOSTILE["link.txt"]]), b'{"left_out": [], "more": 0}\n')
    run(lab_files.collect(project, EXPERIMENT, fake_box, end=False))  # type: ignore[arg-type]
    run(lab_files.collect(project, EXPERIMENT, fake_box))  # type: ignore[arg-type]
    assert fake_box.ended == [False, True]
    assert lab_files.stored_files(project, EXPERIMENT) == {"report.md": "one\n", "drafts/1.yaml": "two\n"}
    tar = tmp_path / "out.tar"
    assert lab_files.restore_tar(project, EXPERIMENT, tar) == 2
    with tarfile.open(tar) as tf:
        members = {m.name: (tf.extractfile(m).read() if m.isfile() and tf.extractfile(m) else None) for m in tf}  # type: ignore[union-attr]
    assert members == {"out": None, "out/report.md": b"one\n", "out/drafts": None, "out/drafts/1.yaml": b"two\n"}
    assert all(m.uid == lab_files.OWNER for m in tarfile.open(tar))  # the box's tool user owns them


def test_nothing_stored_means_nothing_to_restore_and_no_file(project: Project, tmp_path: Path) -> None:
    assert lab_files.stored_files(project, EXPERIMENT) == {}
    assert lab_files.restore_tar(project, EXPERIMENT, tmp_path / "out.tar") == 0 and not (tmp_path / "out.tar").exists()


def test_a_link_in_the_stored_results_is_never_read(project: Project, tmp_path: Path) -> None:
    folder = RuntimePaths(project).lab_dir(EXPERIMENT) / "results" / "files"
    folder.mkdir(parents=True)
    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    (folder / "ok.txt").write_text("fine\n")
    (folder / "link.txt").symlink_to(secret)
    assert lab_files.stored_files(project, EXPERIMENT) == {"ok.txt": "fine\n"}


def test_a_collection_that_is_stopped_leaves_no_staging_folder(project: Project, fake_box: FakeBox, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_box.out = Done(0, make_tar([reg("a.txt")]), b"")
    real = lab_files.store

    def failing(*args: Any, **kwargs: Any) -> Path:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(lab_files, "store", failing)
    with pytest.raises(BoxError) as caught:
        run(lab_files.collect(project, EXPERIMENT, fake_box))  # type: ignore[arg-type]
    assert "disk" in caught.value.what and caught.value.next
    monkeypatch.setattr(lab_files, "store", real)
    lab = RuntimePaths(project).lab_dir(EXPERIMENT)
    assert not lab.exists() or not [p for p in lab.iterdir() if p.name.startswith(".incoming")]


def test_what_lab_copy_made_for_a_pool_entry_still_needs_its_merge_commit_check(past: Past, project: Project, tmp_path: Path) -> None:
    async def go(entry: lab_copy.At) -> str:
        async with lab_copy.clean_copy(project.root, entry, base=tmp_path / "c") as c:
            return git(c.repo, "branch", "--show-current")

    assert run(go(lab_copy.At(start_commit=past.start))) == "explore"
    assert run(go(lab_copy.At(start_commit=past.start, ticket=5))) == "mifal/issue-5"
    with pytest.raises(lab_copy.CopyError, match="merge commit"):  # a later commit named as the one that must be unknown, and it is known
        run(go(lab_copy.At(start_commit=past.later, merge_commit=past.start)))


def test_a_long_non_ascii_list_from_the_helper_is_read_whole() -> None:
    names = [{"path": "\u05d0" * 200, "why": "a link"} for _ in range(300)]
    line = json.dumps({"left_out": names, "more": 0}).encode()
    assert len(line) > 64 * 1024 and lab_box.PACK_ERR_BYTES > 5000 * 200 * 12
    items, more = lab_files._helper_list(line + b"\n", red())
    assert len(items) == 300 and more == 0
