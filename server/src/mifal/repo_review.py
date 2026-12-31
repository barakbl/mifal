"""Review what a new repo would commit (#1019): the files, with secret and over-100 MB flags, and adding them to
`.gitignore`. Only paths and a short reason leave this module, never a secret's value. Nothing is deleted or moved.
"""

from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .schemas import IgnoreResult, ReviewFile, ReviewResult
from .vcs import git_safe

BIG_BYTES = 100 * 1024 * 1024  # GitHub refuses a file over 100 MiB
SNIFF_MAX_BYTES = 256 * 1024
FILES_MAX = 2000
GIT_TIMEOUT_S = 60

#: (glob on the file name, reason); `.env.example` and friends are templates, not secrets
_NAME_RULES: tuple[tuple[str, str], ...] = (
    (".env", "environment file"), (".env.*", "environment file"), ("*.env", "environment file"),
    ("*.pem", "key file"), ("*.key", "key file"), ("*.p12", "key file"), ("*.pfx", "key file"),
    ("*.keystore", "key file"), ("*.jks", "key file"),
    ("id_rsa", "private key"), ("id_rsa.*", "private key"), ("id_dsa", "private key"), ("id_ecdsa", "private key"),
    ("id_ed25519", "private key"), ("*.ppk", "private key"),
    ("credentials", "credentials file"), ("credentials.*", "credentials file"), ("*.credentials", "credentials file"),
    ("secrets.*", "secrets file"), ("secret.*", "secrets file"), (".npmrc", "package registry login"),
    (".pypirc", "package registry login"), (".netrc", "login file"), ("*.tfvars", "Terraform variables"),
    ("service-account*.json", "service account key"),
)
_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
_CONTENT_RULES: tuple[tuple[re.Pattern[bytes], str], ...] = (
    (re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key in the text"),
    (re.compile(rb"\bAKIA[0-9A-Z]{16}\b"), "AWS access key in the text"),
    (re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{30,}"), "GitHub token in the text"),
    (re.compile(rb"\bsk-[A-Za-z0-9_-]{24,}"), "API key in the text"),
    (re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "Slack token in the text"),
)


class ReviewError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _git(args: list[str], cwd: Path, git_dir: Path | None = None) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    cmd = ["git"]
    if git_dir is not None:
        cmd += [f"--git-dir={git_dir}", f"--work-tree={cwd}"]
    try:
        out = git_safe.run(
            [*cmd, *args], cwd=cwd, env=env, capture_output=True, timeout=GIT_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReviewError(f"git could not list the files: {type(exc).__name__}") from None
    if out.returncode != 0:
        raise ReviewError("git could not list the files in this folder")
    return out.stdout.decode("utf-8", "replace")


def list_files(folder: Path) -> list[str]:
    """Relative paths git would add: tracked + untracked not ignored. Works before `git init` (a scratch git dir)."""
    args = ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    if (folder / ".git").exists():
        out = _git(args, folder)
    else:
        with tempfile.TemporaryDirectory(prefix="mifal-review-") as tmp:
            gd = Path(tmp) / "g"
            subprocess.run(["git", "init", "-q", "--bare", str(gd)], check=True, capture_output=True, timeout=GIT_TIMEOUT_S)
            out = _git(args, folder, gd)
    return sorted({p for p in out.split("\0") if p})


def _has_head(folder: Path) -> bool:
    try:
        _git(["rev-parse", "--verify", "-q", "HEAD"], folder)
    except ReviewError:
        return False
    return True


def _lfs(folder: Path, paths: list[str]) -> set[str]:
    """The paths whose git attribute `filter` is `lfs`: GitHub takes those, they are pointer files in the commit."""
    if not paths or not (folder / ".git").exists():
        return set()
    out = _git(["check-attr", "-z", "filter", "--", *paths], folder).split("\0")
    return {out[i] for i in range(0, len(out) - 2, 3) if out[i + 2] == "lfs"}


def big_files(folder: Path) -> list[tuple[str, int]]:
    """(path, bytes) of the files the next commit would add that are over `BIG_BYTES`, the biggest first. Without a HEAD
    that is every file git would add; with one, the untracked files and the changed tracked ones. Git LFS files are left
    out: GitHub takes them (#1570)."""
    if not folder.is_dir():
        raise ReviewError("That folder does not exist yet, so there is nothing to review")
    if not (folder / ".git").exists() or not _has_head(folder):
        names = list_files(folder)
    else:
        untracked = _git(["ls-files", "-z", "--others", "--exclude-standard"], folder).split("\0")
        changed = _git(["diff", "--name-only", "-z", "HEAD"], folder).split("\0")
        names = sorted({n for n in (*untracked, *changed) if n})
    found: list[tuple[str, int]] = []
    for rel in names:
        p = folder / rel
        try:
            st = p.lstat()
        except OSError:
            continue  # tracked but gone
        if p.is_file() and not p.is_symlink() and st.st_size > BIG_BYTES:
            found.append((rel, st.st_size))
    lfs = _lfs(folder, [rel for rel, _ in found])
    return sorted(((rel, size) for rel, size in found if rel not in lfs), key=lambda f: (-f[1], f[0]))


def unstage_ignored_big(folder: Path) -> None:
    """A folder without a first commit: a big file that an earlier try staged and that `.gitignore` names now stays out of
    the commit (`.gitignore` does not work on a staged file). The file stays on disk."""
    if not (folder / ".git").exists() or _has_head(folder):
        return
    staged = [n for n in _git(["ls-files", "-z", "--cached"], folder).split("\0") if n]
    big = []
    for rel in staged:
        try:
            if (folder / rel).lstat().st_size > BIG_BYTES:
                big.append(rel)
        except OSError:
            continue
    for rel in big:
        try:
            ignored = git_safe.run(
                ["git", "check-ignore", "-q", "--no-index", "--", rel], cwd=folder, capture_output=True, timeout=GIT_TIMEOUT_S,
                check=False, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            ).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            raise ReviewError("git could not check the ignored files") from None
        if ignored:
            _git(["rm", "--cached", "-q", "--ignore-unmatch", "--", rel], folder)


def _name_reason(rel: str) -> str | None:
    name = Path(rel).name.lower()
    if name.endswith(_TEMPLATE_SUFFIXES):
        return None
    for pat, reason in _NAME_RULES:
        if fnmatch.fnmatchcase(name, pat):
            return reason
    return None


def _content_reason(path: Path, size: int) -> str | None:
    if size == 0 or size > SNIFF_MAX_BYTES:
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:2048]:
        return None
    for pat, reason in _CONTENT_RULES:
        if pat.search(data):
            return reason
    return None


def review(folder: Path, visibility: str) -> ReviewResult:
    if not folder.is_dir():
        raise ReviewError("That folder does not exist yet, so there is nothing to review")
    out: list[ReviewFile] = []
    for rel in list_files(folder):
        p = folder / rel
        try:
            st = p.lstat()
        except OSError:
            continue  # tracked but gone
        if not p.is_file() or p.is_symlink():
            continue
        reason = _name_reason(rel) or _content_reason(p, st.st_size)
        out.append(ReviewFile(path=rel, size=st.st_size, secret=reason is not None, reason=reason, big=st.st_size > BIG_BYTES))
    secrets = sum(1 for f in out if f.secret)
    bigs = sum(1 for f in out if f.big)
    out.sort(key=lambda f: (not (f.secret or f.big), f.path))
    warning = "none" if not (secrets or bigs) else ("strong" if visibility == "public" and secrets else "normal")
    return ReviewResult(
        folder=str(folder), visibility="public" if visibility == "public" else "private", files=out[:FILES_MAX],
        secret_count=secrets, big_count=bigs, warning=warning, total=len(out), truncated=len(out) > FILES_MAX,
    )


def _ignore_line(rel: str) -> str:
    esc = re.sub(r"([\\\[\]*?!#])", r"\\\1", rel)
    return "/" + esc.lstrip("/")


def add_to_gitignore(folder: Path, paths: list[str]) -> IgnoreResult:
    """Append `/<path>` lines for `paths` to `<folder>/.gitignore` (created when missing). Idempotent; files stay."""
    root = folder.resolve()
    clean: list[str] = []
    for raw in paths:
        rel = raw.strip().replace("\\", "/").lstrip("/")
        if not rel or "\n" in rel or "\r" in rel or "\0" in rel or ".." in Path(rel).parts:
            raise ReviewError("That path can't be added to .gitignore")
        if root not in (root / rel).resolve().parents:
            raise ReviewError("That path is outside the folder")
        clean.append(rel)
    target = root / ".gitignore"
    try:
        text = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeDecodeError):
        raise ReviewError("The .gitignore in this folder can't be read") from None
    have = {line.strip() for line in text.splitlines()}
    added: list[str] = []
    already: list[str] = []
    lines: list[str] = []
    for rel in dict.fromkeys(clean):
        line = _ignore_line(rel)
        if line in have or rel in have:
            already.append(rel)
        else:
            lines.append(line)
            added.append(rel)
            have.add(line)
    if lines:
        sep = "" if not text or text.endswith("\n") else "\n"
        try:
            target.write_text(text + sep + "\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            raise ReviewError("The .gitignore in this folder can't be written") from None
    return IgnoreResult(added=added, already=already)
