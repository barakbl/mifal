"""The documents of the repo that a design job may read (docs/design-studio.md, "Documents of the product", #1414).

A brief or a design issue often says "use the API of docs/lab.md and docs/api/x/openapi.yaml". The designer works in a
folder that holds only the demo, so it never saw those files and guessed their rules (limits, allowed steps, reasons, names
of states). `collect` finds the files the texts name and reads them from the **committed tree** (`git ls-tree` and
`git cat-file` on HEAD), so an untracked file, a link that leads outside, a path outside the repo or a file under `.mifal/`
cannot get in. `write` copies them read-only into a folder; `prompt_lines` says what is there and what was left out.

Only document types are copied: `.md .mdx .rst .txt .adoc .yaml .yml .json`, 200 KB per file, 600 KB in all, 12 files.
Everything a text names and mifal does not copy is listed with the reason: the prompt never hides a missing file."""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .config import Project
from .runtime.agent_sdk import is_secret_name
from .runtime.redact import project_redactor
from .vcs import git_safe

log = logging.getLogger("mifal.design_documents")

DOC_EXTENSIONS = (".md", ".mdx", ".rst", ".txt", ".adoc", ".yaml", ".yml", ".json")
MAX_FILE_BYTES = 200 * 1024
MAX_TOTAL_BYTES = 600 * 1024
MAX_FILES = 12
#: names a text may mention: more are not looked at (a brief that lists dozens of file names)
MAX_CANDIDATES = 40
MAX_LEFT_OUT = 20
GIT_TIMEOUT_S = 20
HEADING = "## Documents of the product"

_URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://\S+|\bwww\.\S+|\b[\w.+-]+@[\w-]+\.[\w.-]+")
_TOKEN = re.compile(r"[A-Za-z0-9_@~./-]+")
_EXT = re.compile(r"\.([A-Za-z0-9]{1,6})$")


@dataclass
class Document:
    path: str
    text: str
    size: int


@dataclass
class LeftOut:
    path: str
    reason: str


@dataclass
class Documents:
    files: list[Document] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)
    #: how many named files were neither copied nor listed in `left_out` (names past MAX_CANDIDATES, left-outs past MAX_LEFT_OUT)
    not_listed: int = 0

    @property
    def paths(self) -> list[str]:
        return [d.path for d in self.files]


def named_paths(*texts: str) -> list[str]:
    """The path-like names in the texts, in order, once each. Links are dropped first; `#anchor`, `:line` and the
    punctuation around a name are not part of it. A name needs an extension (and, when it is not a document type, a folder)."""
    out: list[str] = []
    for text in texts:
        for token in _TOKEN.findall(_URL.sub(" ", text or "")):
            name = token.rstrip(".,;-").lstrip(",;-")
            if name.startswith("./"):
                name = name[2:]
            m = _EXT.search(name)
            if m is None or name.endswith("/"):
                continue
            ext = "." + m.group(1).lower()
            rooted = name.startswith(("/", "~"))
            if ext not in DOC_EXTENSIONS and (rooted or "/" not in name):
                continue  # `1.2.3`, `example.com`, `e.g.`, `/api/kit.js`: not a file of the repo
            if name not in out:
                out.append(name)
    return out


def _git(root: Path, *args: str) -> bytes | None:
    try:
        done = git_safe.run(
            ["git", "-C", str(root), *args], capture_output=True, timeout=GIT_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("design documents: git %s failed: %s", args[0], exc)
        return None
    return done.stdout if done.returncode == 0 else None


def _plain(name: str) -> tuple[str | None, str]:
    """(the path relative to the repo, "") or (None, why it cannot be one)."""
    if name.startswith(("/", "~")):
        return None, "outside the repo"
    parts = PurePosixPath(name).parts
    if any(p == ".." for p in parts):
        return None, "outside the repo"
    parts = tuple(p for p in parts if p != ".")
    if not parts:
        return None, "not in the repo"
    if parts[0] == ".mifal":
        return None, "mifal's own folder"
    return "/".join(parts), ""


def _on_disk(root: Path, rel: str) -> bool:
    try:
        return (root / rel).exists()
    except OSError:
        return False


def _kb(n: int) -> str:
    return f"{max(1, round(n / 1024))} KB"


def collect(project: Project, *texts: str) -> Documents:
    """The documents the texts name, read from HEAD; what is not copied is in `left_out` with the reason."""
    docs = Documents()
    names = named_paths(*texts)
    if not names:
        return docs
    docs.not_listed = max(0, len(names) - MAX_CANDIDATES)
    names = names[:MAX_CANDIDATES]
    root = project.root
    pending: list[str] = []
    for name in names:
        rel, why = _plain(name)
        ext = "." + (_EXT.search(name).group(1).lower() if _EXT.search(name) else "")  # type: ignore[union-attr]
        if rel is None:
            docs.left_out.append(LeftOut(name, why))
        elif ext not in DOC_EXTENSIONS:
            docs.left_out.append(LeftOut(rel, "not a document"))
        elif is_secret_name(rel.rsplit("/", 1)[-1]):
            docs.left_out.append(LeftOut(rel, "may hold secrets"))
        elif rel not in pending:
            pending.append(rel)
    if not pending:
        _cap_left_out(docs)
        return docs
    listing = _git(root, "ls-tree", "-z", "-l", "HEAD", "--", *pending)
    if listing is None:
        docs.left_out += [LeftOut(rel, "git could not be read") for rel in pending]
        _cap_left_out(docs)
        return docs
    tree: dict[str, tuple[str, str, str, int]] = {}  # path → (mode, type, sha, size)
    for entry in listing.split(b"\0"):
        head, _, path = entry.partition(b"\t")
        fields = head.decode("utf-8", "replace").split()
        if len(fields) >= 3 and path:
            size = int(fields[3]) if len(fields) > 3 and fields[3].isdigit() else 0
            tree[path.decode("utf-8", "replace")] = (fields[0], fields[1], fields[2], size)
    red = project_redactor(project)
    total = 0
    for rel in pending:
        hit = tree.get(rel)
        if hit is None:
            docs.left_out.append(LeftOut(rel, "not committed to git" if _on_disk(root, rel) else "not in the repo"))
            continue
        mode, kind, sha, size = hit
        if mode == "120000":
            docs.left_out.append(LeftOut(rel, "a link"))
        elif kind != "blob":
            docs.left_out.append(LeftOut(rel, "not a file"))
        elif size > MAX_FILE_BYTES:
            docs.left_out.append(LeftOut(rel, f"too big ({_kb(size)}, the limit is {_kb(MAX_FILE_BYTES)})"))
        elif len(docs.files) >= MAX_FILES or total + size > MAX_TOTAL_BYTES:
            docs.left_out.append(LeftOut(rel, "over the total limit"))
        else:
            raw = _git(root, "cat-file", "blob", sha)
            if raw is None:
                docs.left_out.append(LeftOut(rel, "git could not be read"))
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = None  # type: ignore[assignment]
            if text is None or "\0" in text:
                docs.left_out.append(LeftOut(rel, "not text"))
                continue
            total += len(raw)
            docs.files.append(Document(rel, red.text(text), len(raw)))
    _cap_left_out(docs)
    return docs


def _cap_left_out(docs: Documents) -> None:
    docs.not_listed += max(0, len(docs.left_out) - MAX_LEFT_OUT)
    docs.left_out = docs.left_out[:MAX_LEFT_OUT]


def write(docs: Documents, folder: Path) -> None:
    """The files, read-only, under `folder` (made when there are any)."""
    for d in docs.files:
        target = folder / d.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.chmod(0o644)
        target.write_text(d.text, encoding="utf-8")
        target.chmod(0o444)


def prompt_lines(docs: Documents, base: str, *, for_review: bool = False) -> list[str]:
    """The prompt block: where the files are (`base`, a folder as the job sees it), what is left out and why, and the
    rules for using them. With no names at all the block says there are none."""
    lines = [HEADING, ""]
    if not docs.files and not docs.left_out and not docs.not_listed:
        return [
            *lines, "The brief and the design issue name no file of the repo. Where a rule of the product matters (a limit, an "
            "allowed step, a reason, the name of a state) and you cannot see it in the brief, do not invent it: list it as an "
            "assumption.", "",
        ]
    if docs.files:
        lines += [
            f"These files of the repo (as committed) are copied read-only to `{base}`. Read every one before you "
            + ("judge a screen." if for_review else "write a screen."), "",
            *[f"- `{base}/{d.path}` ({_kb(d.size)})" for d in docs.files], "",
            "They decide the limits, the allowed steps, the reasons and the names of states of the product. "
            + ("" if for_review else "Where the brief and a document differ, follow the brief and list the difference as an assumption. ")
            + "Never guess what a left-out file says.", "",
        ]
    if docs.left_out:
        lines += [
            "Named by the brief or the issue, and NOT copied (do not assume what they say"
            + ("" if for_review else ": list each rule you took from them as an assumption") + "):", "",
            *[f"- `{x.path}`: {x.reason}" for x in docs.left_out], "",
        ]
    if docs.not_listed:
        lines += [
            f"{docs.not_listed} more named file{'s were' if docs.not_listed != 1 else ' was'} not looked at or listed: "
            "assume nothing about them.", "",
        ]
    return lines
