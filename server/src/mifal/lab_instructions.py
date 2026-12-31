"""The Planner's instructions as a side of a Trial (#1461, docs/lab.md "Blocks").

A side names the text of the Planner's instructions: the agent file of today, the agent file at a commit, or a text the user gives
(the CLI and the page read a file; the server never reads a path it is given). `pin` turns what a side says into
`{instructions, source, ref, text}` when a draft is written, so the text is stored with the plan and `plan_hash` covers it: a later
edit of the agent file changes nothing."""

from __future__ import annotations

import hashlib
import re
import subprocess
from typing import Any

from . import lab, lab_blocks
from .agents import load_agent_meta, strip_frontmatter
from .config import Project
from .vcs import git_safe

AGENT_FILE = "agent-planner.md"
FIELD = "planner_instructions"
MAX_BYTES = 32 * 1024
_SHA = re.compile(r"[0-9a-f]{7,40}")
_NAME = re.compile(r"[^\w .@+()/-]")


def _bad(what: str, next_: str) -> lab.LabError:
    return lab.refusal(422, what, next_)


def _short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def _checked(text: str, name: str) -> str:
    text = text.strip()
    if not text:
        raise _bad(f"the instructions of side {name} are empty", "give a text with the Planner's instructions")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise _bad(f"the instructions of side {name} are longer than {MAX_BYTES // 1024} KB", "shorten the text")
    return text


def _today(project: Project, name: str) -> dict[str, Any]:
    meta = load_agent_meta(project, AGENT_FILE)
    if meta is None:
        raise _bad(f"the Planner's agent file {AGENT_FILE} is missing", "mifal agents list")
    text = _checked(meta.body, name)
    return {"instructions": f"today ({_short(text)})", "source": "today", "ref": "", "text": text}


def _commit(project: Project, sha: str, name: str) -> dict[str, Any]:
    if not _SHA.fullmatch(sha):
        raise _bad(f"change.{name} names a commit that is not one: {sha!r}", "use commit:<7 to 40 hex digits>")
    rel = project.agents_dir.relative_to(project.root).as_posix()
    try:
        p = git_safe.run(
            ["git", "-C", str(project.root), "show", f"{sha}:{rel}/{AGENT_FILE}"],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise _bad(f"git cannot read commit {sha}: {exc}", "check that git works in the repo") from exc
    if p.returncode != 0:
        raise _bad(f"commit {sha} has no {AGENT_FILE} (or is not a commit of this repo)", "use a commit that holds .mifal/agents/agent-planner.md")
    text = _checked(strip_frontmatter(p.stdout), name)
    return {"instructions": f"commit {sha[:7]}", "source": "commit", "ref": sha, "text": text}


def _given(value: dict[str, Any], name: str) -> dict[str, Any]:
    if "file" in value:
        raise _bad("the server does not read a file path", "send the text and its name: {text, name}; the CLI and the page read the file")
    text = value.get("text")
    if not isinstance(text, str):
        raise _bad(f"change.{name} needs a text", "give {text, name}, today, or commit:<sha>")
    text = _checked(strip_frontmatter(text), name)
    label = value.get("name") or value.get("instructions") or "text"
    label = _NAME.sub("", str(label)).strip()[:60] or "text"
    return {"instructions": f"file {label} ({_short(text)})", "source": "file", "ref": label, "text": text}


def side(project: Project, value: Any, name: str) -> dict[str, Any]:
    """One side as the settings that are stored. A 422 `lab.LabError` for a text that is empty or too long, an unknown commit, a path."""
    if isinstance(value, str):
        word = value.strip()
        if word == "today":
            return _today(project, name)
        if word.startswith("commit:"):
            return _commit(project, word.removeprefix("commit:").strip(), name)
        raise _bad(f"change.{name} must be today, commit:<sha> or {{text, name}}, not {word!r}", "use one of those forms")
    if isinstance(value, dict):
        source = value.get("source")
        if value.get("commit"):
            return _commit(project, str(value["commit"]).strip(), name)
        if source == "today":  # a stored side given back: it is read again
            return _today(project, name)
        if source == "commit" and value.get("ref"):
            return _commit(project, str(value["ref"]).strip(), name)
        return _given(value, name)
    raise _bad(f"change.{name} must be today, commit:<sha> or {{text, name}}", "use one of those forms")


def pin(project: Project, change: dict[str, Any] | None) -> dict[str, Any] | None:
    """The change with the texts of its sides stored in it. Any other change goes through as it is."""
    if not isinstance(change, dict) or change.get("field") != FIELD:
        return change
    return {**change, "a": side(project, change.get("a"), "a"), "b": side(project, change.get("b"), "b")}


def pinned(project: Project) -> Any:
    """The `pin` callable the routes pass to `lab.create` and `lab.edit`."""
    return lambda change: pin(project, change)


def is_instructions(block: lab_blocks.Change | None) -> bool:
    return block is not None and block.id == FIELD
