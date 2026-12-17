"""#1019 (R22-R26): what a new repo would commit, secret and big-file flags, adding to .gitignore."""

from __future__ import annotations

import subprocess

import pytest

from mifal import repo_review
from mifal.repo_review import ReviewError, add_to_gitignore, review


def _by_path(result):
    return {f.path: f for f in result.files}


def test_clean_folder_has_no_flags_and_no_git_needed(tmp_path):
    (tmp_path / "README.md").write_text("# hi\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("print(1)\n")
    r = review(tmp_path, "private")
    assert sorted(_by_path(r)) == ["README.md", "src/a.py"]
    assert (r.secret_count, r.big_count, r.warning, r.total, r.truncated) == (0, 0, "none", 2, False)
    assert not (tmp_path / ".git").exists()  # reviewing leaves no trace


def test_flags_secret_files_by_name_and_by_content_without_leaking_the_value(tmp_path):
    (tmp_path / ".env").write_text("TOKEN=abc\n")
    (tmp_path / ".env.example").write_text("TOKEN=\n")  # a template is not a secret
    (tmp_path / "deploy.pem").write_text("x")
    (tmp_path / "notes.txt").write_text("key AKIAABCDEFGHIJKLMNOP here\n")
    (tmp_path / "ok.txt").write_text("nothing\n")
    r = review(tmp_path, "private")
    files = _by_path(r)
    assert {p for p, f in files.items() if f.secret} == {".env", "deploy.pem", "notes.txt"}
    assert files["notes.txt"].reason == "AWS access key in the text"
    assert r.secret_count == 3 and r.warning == "normal"
    assert "AKIAABCDEFGHIJKLMNOP" not in r.model_dump_json()
    assert [f.path for f in r.files[:3]] == [".env", "deploy.pem", "notes.txt"]  # flagged first


def test_big_file_is_flagged(tmp_path, monkeypatch):
    monkeypatch.setattr(repo_review, "BIG_BYTES", 1000)
    (tmp_path / "blob.bin").write_bytes(b"\0" * 2000)
    (tmp_path / "small.bin").write_bytes(b"\0" * 10)
    r = review(tmp_path, "private")
    assert _by_path(r)["blob.bin"].big and not _by_path(r)["small.bin"].big
    assert r.big_count == 1 and r.warning == "normal"


def test_real_sparse_file_over_100_mb_is_flagged(tmp_path):
    with open(tmp_path / "huge.bin", "wb") as f:
        f.truncate(101 * 1024 * 1024)
    assert _by_path(review(tmp_path, "private"))["huge.bin"].big


def test_gitignore_removes_files_from_the_list_and_is_idempotent(tmp_path):
    (tmp_path / ".env").write_text("TOKEN=abc")
    (tmp_path / "a.txt").write_text("a")
    first = add_to_gitignore(tmp_path, [".env"])
    assert first.added == [".env"] and first.already == []
    assert (tmp_path / ".env").read_text() == "TOKEN=abc"  # the file stays
    again = add_to_gitignore(tmp_path, [".env"])
    assert again.added == [] and again.already == [".env"]
    assert (tmp_path / ".gitignore").read_text().count("/.env") == 1
    r = review(tmp_path, "private")
    assert ".env" not in _by_path(r) and r.secret_count == 0 and r.warning == "none"


def test_gitignore_keeps_existing_lines_and_adds_a_missing_newline(tmp_path):
    (tmp_path / ".gitignore").write_text("node_modules")
    add_to_gitignore(tmp_path, ["sub/key.pem"])
    assert (tmp_path / ".gitignore").read_text() == "node_modules\n/sub/key.pem\n"


def test_public_repo_with_a_secret_gets_the_strong_warning(tmp_path):
    (tmp_path / "id_rsa").write_text("x")
    assert review(tmp_path, "public").warning == "strong"
    assert review(tmp_path, "private").warning == "normal"
    (tmp_path / "id_rsa").unlink()
    assert review(tmp_path, "public").warning == "none"


def test_existing_git_repo_honours_gitignore_and_lists_tracked_files(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("build/\n")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "out.bin").write_text("x")
    (tmp_path / "src.py").write_text("x")
    assert sorted(_by_path(review(tmp_path, "private"))) == [".gitignore", "src.py"]


@pytest.mark.parametrize("bad", ["../x", "a/../../x", "", "a\nb"])
def test_gitignore_refuses_odd_paths(tmp_path, bad):
    with pytest.raises(ReviewError):
        add_to_gitignore(tmp_path, [bad])


def test_review_of_a_missing_folder_is_an_error(tmp_path):
    with pytest.raises(ReviewError):
        review(tmp_path / "nope", "private")
