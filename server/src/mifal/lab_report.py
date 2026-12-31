"""What code makes of the files an Explore left (#1464, docs/lab.md "Explore"): the report, the drafts of Trials and the list of what
the agent was missing. No box, no model and no clock here: only the stored files go in, so every rule is a plain function.

The agent's words are data. The first line of the report is always the fixed one; each number must name the file it comes from, and
the file (read from the host's own copy, never from the box) must hold it; a number that is not there is marked, not hidden. A draft
that breaks a rule of a plan is kept as text with the reason; nothing here ever changes a limit."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import lab, lab_instructions, yamlio
from .config import Project
from .lab_files import RunRef, bad_name
from .runtime.paths import RuntimePaths
from .runtime.redact import Redactor
from .vcs import git_safe

FIRST_LINE = "This is exploration. Nothing here is proven."
NOT_FOUND = "[not found in the files]"
FROM_AGENT = "[from a file the agent wrote]"
NOT_WRITTEN = "not written by the agent"
NO_REPORT = "The agent wrote no report."
REPORT = "report.md"
PATCH = "changes.patch"
MAX_DRAFTS = 3
MAX_NEEDS = 20
MAX_REPORT_CHARS = 200_000  # the report is checked up to here; the rest is cut, and the report says so
MAX_NUMBERS = 2000  # numbers checked in one report; a number past it is marked, not skipped
MAX_FILES = 50  # distinct files one report may cite
NEED_CHARS = 200
SECTIONS = (
    ("What it tried", r"tried"), ("What it saw", r"saw"), ("What failed", r"fail"), ("What it did not try", r"did not try|not tried"),
)
NEED_HEADING = re.compile(r"^#{1,6}\s*i need\b", re.I)
_HEADING = re.compile(r"^#{1,6}\s")
_FENCE = re.compile(r"^\s*(```|~~~)")
_CODE = re.compile(r"`[^`\n]*`")
_CITE = re.compile(r"\[([^\[\]\s]+)\]")
_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_UNIT = r"(?:ms|secs?|min|mins|hrs?|[smhxk]|[KMG]B|[kmg]b)"
#: a number, with a short unit after it (`300s`, `4x`, `12KB`): only the digits are checked, the mark goes after the unit
_NUMBER = re.compile(rf"(?<![\w.#/:-])(\d[\d,]*(?:\.\d+)?)(%?)(?:{_UNIT})?(?![\w/])")
_TOKEN = re.compile(rf"(?<![\w.])\d[\d,]*(?:\.\d+)?(?={_UNIT}?(?![\w]|\.\d))")
_PATH_TAIL = re.compile(r"(?::\d+(?:-\d+)?|#L\d+(?:-L?\d+)?)$")
_DRAFT = re.compile(r"^drafts/([^/]+)\.ya?ml$")


@dataclass
class Draft:
    ok: bool
    text: str
    reason: str = ""

    def view(self, made: int | None = None) -> dict[str, Any]:
        return {"ok": self.ok, "text": self.text, "reason": self.reason, "id": made}


@dataclass
class Checked:
    """The outcome of an Explore from its files."""

    report: str
    needs: list[str] = field(default_factory=list)
    drafts: list[Draft] = field(default_factory=list)
    patch: dict[str, Any] | None = None
    marked: int = 0  # numbers marked "not found in the files"


# -- the report ----------------------------------------------------------------------------------------------------


def _path_of(cite: str) -> str | None:
    """The file a `[...]` names, or None when it is not a path (a word in brackets)."""
    path = _PATH_TAIL.sub("", cite.strip())
    if "/" not in path and "." not in path:
        return None
    return path


Reader = Callable[[str], "tuple[str, bool] | None"]
Cache = dict[str, "tuple[frozenset[str], bool] | None"]


def tokens_of(text: str) -> frozenset[str]:
    """Every number a file holds as a whole token, without its commas (`1,234` is `1234`); the parts of a comma list count too."""
    found: set[str] = set()
    for m in _TOKEN.finditer(text):
        raw = m.group(0).rstrip(",")
        found.add(raw.replace(",", ""))
        if "," in raw:
            found.update(part for part in raw.split(",") if part)
    return frozenset(found)


def _holds(tokens: frozenset[str], number: str) -> bool:
    """The file holds this number as a whole token (`1,234` and `1234` are the same)."""
    return number.rstrip(",").replace(",", "") in tokens


class _Budget:
    """The work one report may cost: how many numbers are checked and how many distinct files are read."""

    def __init__(self) -> None:
        self.numbers = 0


def _check_line(line: str, read: Reader, cache: Cache, budget: _Budget) -> tuple[str, int]:
    """One line of the report with every number checked. A number with no named file, or that its files do not hold, gets
    `[not found in the files]`; one found only in a file the agent wrote gets `[from a file the agent wrote]`."""
    cited: list[str] = []
    for m in _CITE.finditer(line):
        path = _path_of(m.group(1))
        if path is not None:
            cited.append(path)
    body = _MARK.sub("", line, count=1)
    marker_at = len(line) - len(body)
    spans = [m.span() for m in _CODE.finditer(line)] + [m.span() for m in _CITE.finditer(line)]
    pieces: list[str] = []
    last, marked = 0, 0
    for m in _NUMBER.finditer(line):
        start, end = m.span()
        if start < marker_at or any(a <= start < b for a, b in spans):
            continue
        budget.numbers += 1
        found = _where(m.group(1), cited, read, cache) if budget.numbers <= MAX_NUMBERS else "none"
        if found == "original":
            continue
        pieces.append(line[last:end])
        last = end
        pieces.append(f" {NOT_FOUND}" if found == "none" else f" {FROM_AGENT}")
        marked += found == "none"
    pieces.append(line[last:])
    return "".join(pieces), marked


def _where(number: str, cited: list[str], read: Reader, cache: Cache) -> str:
    """`original` (a file of the repo or of a past run holds it), `agent` (only a file the agent wrote does) or `none`. Each cited file
    is read and tokenised once; past `MAX_FILES` distinct files a file is not read."""
    agent = False
    for path in cited:
        if path not in cache:
            got = read(path) if len(cache) < MAX_FILES else None
            cache[path] = (tokens_of(got[0]), got[1]) if got is not None else None
        got_tokens = cache[path]
        if got_tokens is None or not _holds(got_tokens[0], number):
            continue
        if got_tokens[1]:
            return "original"
        agent = True
    return "agent" if agent else "none"


def check_text(text: str, read: Reader) -> tuple[str, int]:
    """The report with each number checked (not in a heading, a code block or a code span)."""
    out: list[str] = []
    cache: Cache = {}
    budget = _Budget()
    fenced, marked = False, 0
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            out.append(line)
        elif fenced or _HEADING.match(line):
            out.append(line)
        else:
            new, n = _check_line(line, read, cache, budget)
            out.append(new)
            marked += n
    return "\n".join(out), marked


def _has_section(text: str, word: str) -> bool:
    return any(_HEADING.match(line) and re.search(word, line, re.I) for line in text.splitlines())


def section_lines(text: str, heading: re.Pattern[str]) -> list[str]:
    """The lines under the first heading that matches, up to the next heading."""
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        if heading.match(line.strip()):
            inside = True
        elif inside and _HEADING.match(line):
            break
        elif inside:
            out.append(line)
    return out


def needs_of(text: str) -> list[str]:
    """What the agent said it was missing: the list under `## I need`. Plain text only, short."""
    found = []
    for line in section_lines(text, NEED_HEADING):
        m = _MARK.match(line)
        item = " ".join(_MARK.sub("", line, count=1).split()) if m else ""
        if item and item.lower() not in ("nothing", "none", "nothing.", "none."):
            found.append(item[:NEED_CHARS])
    return found[:MAX_NEEDS]


def build_report(raw: str | None, read: Reader, files: list[str]) -> tuple[str, int]:
    """The report as the owner sees it: the fixed first line, then the agent's text with each number checked, and a note under
    each section it did not write. No report: the fixed line, a sentence and the files it left."""
    if raw is None or not raw.strip():
        lines = [FIRST_LINE, "", NO_REPORT]
        if files:
            lines += ["", "Files it left:", *[f"- {f}" for f in files[:50]]]
        return "\n".join(lines) + "\n", 0
    body = raw.strip()
    first, _, rest = body.partition("\n")
    if first.strip() == FIRST_LINE:
        body = rest.strip()
    cut = len(body) > MAX_REPORT_CHARS
    checked, marked = check_text(body[:MAX_REPORT_CHARS], read)
    if cut:
        checked += f"\n\n[The report is longer than {MAX_REPORT_CHARS // 1000} KB; the rest is in report.md and was not checked.]"
    parts = [FIRST_LINE, "", checked]
    for title, word in SECTIONS:
        if not _has_section(body, word):
            parts += ["", f"## {title}", "", NOT_WRITTEN]
    return "\n".join(parts).rstrip() + "\n", marked


# -- the drafts ------------------------------------------------------------------------------------------------------


def check_draft(text: str, project: Project, repo: str, explore_id: int) -> Draft:
    """One draft file. It is a Trial (never an Explore), its source is this Explore whatever the file says, and it passes every rule of
    a plan (the catalog's blocks, the budget). A draft that fails is kept as the agent wrote it, with the reason."""
    try:
        return _check_draft(text, project, repo, explore_id)
    except Exception as exc:  # noqa: BLE001 - whatever a strange file makes the loader or the rules raise, it is kept as text with the reason
        return Draft(False, text, f"it could not be checked: {(str(exc) or type(exc).__name__).splitlines()[0][:200]}")


def _check_draft(text: str, project: Project, repo: str, explore_id: int) -> Draft:
    try:
        data = yamlio.load(text)
    except yamlio.YAMLError as exc:
        return Draft(False, text, f"it is not valid YAML: {str(exc).splitlines()[0] if str(exc) else 'unreadable'}")
    if not isinstance(data, dict):
        return Draft(False, text, "it must be one object of fields, as `mifal lab new --template` shows")
    if data.get("mode", "trial") != "trial":
        return Draft(False, text, "a draft is a Trial; an Explore is started by the owner")
    body = {**data, "mode": "trial", "source": f"explore:{explore_id}"}
    try:
        if body.get("change"):
            body["change"] = lab_instructions.pin(project, body["change"])
        lab.check_plan(repo, body)
    except lab.LabError as exc:
        return Draft(False, text, " ".join(exc.message.removeprefix("error: ").split()))
    return Draft(True, yamlio.dump(body))  # the checked plan, with the texts a side names pinned in it: it is what becomes the draft


def drafts_of(files: dict[str, str], project: Project, repo: str, explore_id: int) -> tuple[list[Draft], int]:
    """(the first three drafts in name order, how many more there were)."""
    names = sorted(n for n in files if _DRAFT.match(n))
    return [check_draft(files[n], project, repo, explore_id) for n in names[:MAX_DRAFTS]], max(0, len(names) - MAX_DRAFTS)


# -- the files an Explore can cite ---------------------------------------------------------------------------------------


class Sources:
    """Reads the originals a report may cite, on the host: a file of a past run that went into the box (`runs/T/R/...`, redacted as
    it was when it went in), a file of the repo at the commit (`repo/...`, from git) and, apart, a file the agent wrote (`out/...`). The
    box is never asked."""

    def __init__(self, project: Project, commit: str, runs: list[RunRef], redactor: Redactor, out: dict[str, str]) -> None:
        self.project, self.commit, self.runs, self.redactor, self.out = project, commit, set(runs), redactor, out
        self.paths = RuntimePaths(project)

    def __call__(self, path: str) -> tuple[str, bool] | None:
        """(text, is_original) or None when the file is not there or may not be read."""
        if bad_name(path, self.redactor) is not None:
            return None
        head, _, rest = path.partition("/")
        if head == "out":
            text = self.out.get(rest)
            return (text, False) if text is not None else None
        if head == "repo" and rest:
            return self._repo(rest)
        if head == "runs":
            return self._run(rest)
        return None

    def _repo(self, rel: str) -> tuple[str, bool] | None:
        try:
            done = git_safe.run(
                ["git", "-C", str(self.project.root), "show", f"{self.commit}:{rel}"], capture_output=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0 or b"\0" in done.stdout:
            return None
        return self.redactor.text(done.stdout[:2_000_000].decode("utf-8", "replace")), True

    def _run(self, rest: str) -> tuple[str, bool] | None:
        parts = rest.split("/", 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            return None
        ref = RunRef(int(parts[0]), int(parts[1]))
        if ref not in self.runs:
            return None
        base = self.paths.run_dir(str(ref.ticket), ref.run)
        target = base / parts[2]
        try:
            if target.is_symlink() or not target.is_file() or base.resolve() not in target.resolve().parents:
                return None
            if any(p.is_symlink() for p in target.relative_to(base).parents if p != Path(".")):
                return None
            data = target.read_bytes()[:2_000_000]
        except (OSError, ValueError):
            return None
        if b"\0" in data:
            return None
        return self.redactor.text(data.decode("utf-8", "replace")), True


def patch_info(files: dict[str, str], folder: Path | None) -> dict[str, Any] | None:
    """The patch the agent's work made (code made the file): its path and its number of lines; None when there is none."""
    text = files.get(PATCH)
    if not text or not text.strip():
        return None
    return {"path": str(folder / PATCH) if folder is not None else PATCH, "lines": len(text.splitlines())}


def check(
    files: dict[str, str], read: Reader, project: Project, repo: str, explore_id: int, folder: Path | None = None,
) -> Checked:
    """Everything the owner is shown, from the stored files."""
    report, marked = build_report(files.get(REPORT), read, sorted(n for n in files if n != PATCH))
    raw = files.get(REPORT) or ""
    drafts, over = drafts_of(files, project, repo, explore_id)
    if over:
        report = report.rstrip() + f"\n\nThe agent wrote {over} more {'draft' if over == 1 else 'drafts'}; only the first {MAX_DRAFTS} are kept.\n"
    return Checked(report=report, needs=needs_of(raw), drafts=drafts, patch=patch_info(files, folder), marked=marked)
