"""The path guard of the publish workflow (docs/publish.md): a deterministic check, no model.

It reads the diff of the branch against its base and lists every reason the PR may not merge by itself: a changed path
outside `<dir>/<target>/`, a symlink or submodule, an extension that is not static web content, a file over 5 MB, a
change over 50 MB, or a secret. The `publish-guard.sh` check, the `publish-stage.sh` check and the merge stage all
call `check_diff`, so a PR edited by hand is refused the same way at every step.

`python -m mifal.publish_guard` prints the check JSON (the format of `seeds/checks/release.sh`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .runtime.redact import _STATIC_RE
from .vcs import git_safe

ALLOWED_EXTENSIONS = frozenset(
    {"html", "css", "js", "mjs", "json", "svg", "png", "jpg", "jpeg", "webp", "gif", "woff2", "md", "txt"})
#: the extensions that are text: the secret scan reads these
TEXT_EXTENSIONS = frozenset({"html", "css", "js", "mjs", "json", "svg", "md", "txt"})
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
#: `API_TOKEN=abcdef123` style lines (an .env pasted into a page); the repo's token patterns come from the redactor
_ENV_LINE_RE = re.compile(r"^[ \t]*[A-Z][A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|API_KEY|PRIVATE_KEY)[A-Z0-9_]*[ \t]*=[ \t]*\S{8,}",
                          re.MULTILINE)
MAX_REPORTED = 20


class GuardError(RuntimeError):
    """Git could not answer: the guard cannot say the change is safe."""


def _git(worktree: Path, *args: str) -> bytes:
    try:
        proc = git_safe.run(["git", "-C", str(worktree), *args], capture_output=True, timeout=120,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GuardError(f"git {args[0]} failed: {exc}") from exc
    if proc.returncode != 0:
        raise GuardError(f"git {args[0]} failed: {proc.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return proc.stdout


def changes(worktree: Path, base_ref: str, head: str = "HEAD") -> list[tuple[str, str, str, str]]:
    """[(status, new mode, new blob sha, path)] of the branch against its merge base with `base_ref`."""
    raw = _git(worktree, "diff", "--raw", "--no-renames", "--no-abbrev", "-z", f"{base_ref}...{head}").split(b"\0")
    out: list[tuple[str, str, str, str]] = []
    i = 0
    while i + 1 < len(raw) and raw[i].startswith(b":"):
        meta = raw[i][1:].decode().split()  # old mode, new mode, old sha, new sha, status
        out.append((meta[4][0], meta[1], meta[3], raw[i + 1].decode("utf-8", "surrogateescape")))
        i += 2
    return out


def _batch(worktree: Path, mode: str, shas: list[str]) -> bytes:
    """`git cat-file --batch-check` / `--batch` for `shas`, one process for all of them."""
    if not shas:
        return b""
    try:
        proc = git_safe.run(["git", "-C", str(worktree), "cat-file", mode], input=("\n".join(shas) + "\n").encode(),
                              capture_output=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GuardError(f"git cat-file failed: {exc}") from exc
    if proc.returncode != 0:
        raise GuardError(f"git cat-file failed: {proc.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return proc.stdout


def _sizes(worktree: Path, shas: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in _batch(worktree, "--batch-check", shas).decode().splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[1] != "blob":
            raise GuardError(f"git cat-file could not size {line!r}")
        out[parts[0]] = int(parts[2])
    return out


def _texts(worktree: Path, shas: list[str]) -> dict[str, str]:
    """The content of the blobs (each already known to be small)."""
    data, out, i = _batch(worktree, "--batch", shas), {}, 0
    while i < len(data):
        end = data.index(b"\n", i)
        sha, _kind, size = data[i:end].decode().split()
        out[sha] = data[end + 1:end + 1 + int(size)].decode("utf-8", "replace")
        i = end + 1 + int(size) + 1
    return out


def check_diff(worktree: Path, base_ref: str, dir: str, target: str, head: str = "HEAD") -> list[str]:
    """The reasons the change may not merge (empty = it may). Raises GuardError when git cannot answer."""
    prefix = f"{dir.strip('/')}/{target.strip('/')}/"
    found: list[str] = []
    files: list[tuple[str, str, str]] = []  # (path, extension, blob sha) of what is added or changed under the target
    for status, mode, sha, path in changes(worktree, base_ref, head):
        if not path.startswith(prefix) or ".." in path.split("/"):
            found.append(f"{path}: outside {prefix}")
        elif status == "D":  # a removal inside the target is the unpublish itself
            continue
        elif mode == "120000":
            found.append(f"{path}: is a symlink")
        elif mode == "160000":
            found.append(f"{path}: is a submodule")
        else:
            ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
            if ext in ALLOWED_EXTENSIONS:
                files.append((path, ext, sha))
            else:
                found.append(f"{path}: the extension {('.' + ext) if ext else '(none)'} is not allowed")
    sizes = _sizes(worktree, sorted({sha for _, _, sha in files}))
    total = 0
    scan: list[tuple[str, str]] = []
    for path, ext, sha in files:
        total += sizes[sha]
        if sizes[sha] > MAX_FILE_BYTES:
            found.append(f"{path}: {sizes[sha] / 1048576:.1f} MB is over the {MAX_FILE_BYTES // 1048576} MB file limit")
        elif ext in TEXT_EXTENSIONS:
            scan.append((path, sha))
    texts = _texts(worktree, sorted({sha for _, sha in scan}))
    for path, sha in scan:
        if _STATIC_RE.search(texts[sha]) or _ENV_LINE_RE.search(texts[sha]):
            found.append(f"{path}: looks like it contains a secret")
    if total > MAX_TOTAL_BYTES:
        found.append(f"the change is {total / 1048576:.1f} MB, over the {MAX_TOTAL_BYTES // 1048576} MB limit")
    return found


def result(violations: list[str], prefix: str) -> dict[str, object]:
    """The check JSON for `violations`."""
    if violations:
        shown = violations[:MAX_REPORTED]
        more = f" (and {len(violations) - len(shown)} more)" if len(violations) > len(shown) else ""
        return {"status": "fail", "category": "code", "summary": f"The change is not safe to publish: {shown[0]}{more}",
                "details": {"violations": shown, "allowed_prefix": prefix}}
    return {"status": "pass", "summary": f"Every changed path is under {prefix} and passes the file rules",
            "details": {"allowed_prefix": prefix}}


def main(argv: list[str]) -> int:
    """`python -m mifal.publish_guard`: the guard for the issue in $MIFAL_TICKET, in $MIFAL_WORKTREE."""
    from . import publish

    try:
        rec = publish.record_for_issue(Path(os.environ["MIFAL_PROJECT"]), os.environ["MIFAL_TICKET"])
        worktree = Path(os.environ["MIFAL_WORKTREE"])
    except KeyError as exc:
        print(json.dumps({"status": "fail", "category": "environment", "summary": f"{exc.args[0]} is not set"}))
        return 0
    if rec is None:
        print(json.dumps({"status": "fail", "category": "environment",
                          "summary": f"No publish record for issue #{os.environ['MIFAL_TICKET']}"}))
        return 0
    prefix = f"{rec.dir}/{rec.target}/"
    try:
        print(json.dumps(result(check_diff(worktree, f"origin/{rec.base}", rec.dir, rec.target), prefix)))
    except GuardError as exc:
        print(json.dumps({"status": "fail", "category": "environment", "summary": str(exc)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
