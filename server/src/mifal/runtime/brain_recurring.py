"""A fact that keeps coming back is a bug in its source (docs/brain.md, "Fix the source").

When a note or candidate was restated or confirmed `THRESHOLD` times within `WINDOW_DAYS` (the `restated` and `confirmed`
events of `raw/.learning-events.jsonl`), the cause is rarely missing knowledge: an instruction, a doc or the environment
keeps teaching agents the wrong thing. mifal then raises one item in the Inbox ("Agents keep re-learning <title>"):
the fact, each restatement with its run, and the likely source (a CLAUDE.md or doc line, a script, an environment
variable) found by searching the repo for the command in the evidence. The owner opens a ticket (shown in full first) or
dismisses it. The item is a manager item of the track record (kind `track_record`, attention kind `brain_recurring`);
its key carries a hash of the note's text, so a Dismiss holds until the text changes and nothing is raised twice.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import brain
from ..brain import Vault
from ..settings import load_manager, load_repo_settings, load_settings
from . import learning_gate
from .redact import default_redactor
from .manager import detect, track

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.brain_recurring")

THRESHOLD = 3
WINDOW_DAYS = 30
KIND = "brain_recurring"  # the attention kind, and `detail.track_record` of the manager problem
SEARCH_FILES = ("CLAUDE.md", "AGENTS.md")
SEARCH_DIRS = ("docs", "scripts", ".mifal/agents", ".mifal/checks")
#: where in a repo a copy of mifal's own seed files lives (the agent prompts and checks), or mifal ships them
SEED_PREFIXES = (".mifal/agents/", ".mifal/checks/", "seed/", "plugins/")
_MAX_FILE_BYTES = 200_000
_ENV_RE = re.compile(r"\b[A-Z][A-Z0-9_]{2,}=[^\s`'\"]+")
_TICK_RE = re.compile(r"`([^`\n]{6,200})`")
_REASON = "`{}` restated or confirmed {} times in {} days"


@dataclass(frozen=True)
class Sighting:
    at: str
    run: str  # "<ticket>/<seq>"; "" for a confirmation (the event names no run)
    kind: str  # restated | confirmed


@dataclass(frozen=True)
class Source:
    """Where the wrong fact most likely comes from. `path` is "" for an environment variable the search did not find."""

    kind: str  # claude_md | doc | script | prompt | environment
    path: str
    line: int
    text: str
    needle: str

    @property
    def where(self) -> str:
        return f"{self.path}:{self.line}" if self.path else f"the environment variable `{self.needle}`"

    @property
    def is_seed(self) -> bool:
        """Mifal's own file (a seed prompt or check, a shipped plugin) or an environment variable the agent gets."""
        return self.kind == "environment" or self.path.startswith(SEED_PREFIXES)


@dataclass
class Recurring:
    ref: str  # the note id (`repos/<repo>/...`), or `title:<slug>` for a candidate
    title: str
    body: str
    evidence: list[str]
    sightings: list[Sighting]
    text_hash: str
    note: bool = False
    source: Source | None = field(default=None)

    @property
    def key(self) -> str:
        return f"brain_recurring:{self.ref}:{self.text_hash[:12]}"


def _norm_title(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", title.lower()).split())


def _events(vault: Vault) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        lines = (vault.path / "raw" / learning_gate.EVENTS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()  # noqa: S324 - a change detector, not a secret


def _evidence_of(body: str, meta: dict[str, Any]) -> list[str]:
    ev = [str(e) for e in meta.get("evidence") or [] if isinstance(e, str)]
    for line in body.splitlines():
        if line.lower().startswith("evidence:"):
            ev.append(line.split(":", 1)[1].strip())
    return ev


def recurring(vault: Vault, repo: str, now: datetime) -> list[Recurring]:
    """The notes and candidates of `repo` with at least THRESHOLD distinct sightings in the last WINDOW_DAYS days.
    A restatement counts once per run; a confirmation (no run on the event) once per event."""
    cutoff = now - timedelta(days=WINDOW_DAYS)
    groups: dict[str, dict[str, Any]] = {}
    for e in _events(vault):
        if e.get("kind") not in ("restated", "confirmed") or e.get("repo") != repo:
            continue
        when = learning_gate._when(str(e.get("ts") or ""))  # noqa: SLF001
        if when is None or when < cutoff or when > now:
            continue
        title = str(e.get("title") or "")
        note = e.get("note") if isinstance(e.get("note"), str) else ""
        ref = note or f"title:{_norm_title(title).replace(' ', '-')[:80]}"
        g = groups.setdefault(ref, {"title": title, "note": bool(note), "seen": {}})
        run = str(e.get("run") or "")
        distinct = run or f"{e.get('ts')}|{_norm_title(title)}"
        g["seen"].setdefault((e["kind"], distinct), Sighting(str(e.get("ts") or ""), run, str(e["kind"])))
    out: list[Recurring] = []
    candidates: list[dict[str, Any]] | None = None
    for ref, g in sorted(groups.items()):
        seen = sorted(g["seen"].values(), key=lambda s: s.at)
        if len({(s.run or s.at) for s in seen}) < THRESHOLD:
            continue
        title, body, evidence = g["title"], "", []
        if g["note"]:
            meta, text = brain.split_frontmatter(vault.read_note(f"{ref}.md"))
            if not text.strip():
                continue  # the note is gone: nothing to fix the source of
            title = str(meta.get("title") or title)
            body, evidence = text.strip(), _evidence_of(text, meta)
        else:
            if candidates is None:
                candidates = learning_gate.load_candidates(vault)
            cand = next((c for c in candidates if _norm_title(str(c.get("title") or "")) == _norm_title(title)), None)
            if cand is not None:
                body, evidence = str(cand.get("body_md") or ""), [str(x) for x in cand.get("evidence") or []]
        out.append(Recurring(ref, title, body, evidence, seen, _sha(body or title), bool(g["note"])))
    return out


# ---- the likely source ---------------------------------------------------------------------------------


def _needles(r: Recurring) -> list[str]:
    """What to look for in the repo: environment assignments first (`PYTHONPATH=tests`), then whole commands."""
    text = "\n".join([r.title, r.body, *r.evidence])
    envs = list(dict.fromkeys(_ENV_RE.findall(text)))
    cmds = [c.strip() for c in _TICK_RE.findall(text) if " " in c.strip() or "/" in c or "=" in c]
    return list(dict.fromkeys([*envs, *cmds]))


def _files(root: Path) -> list[Path]:
    out = [root / n for n in SEARCH_FILES]
    for d in SEARCH_DIRS:
        base = root / d
        if base.is_dir():
            out += sorted(p for p in base.rglob("*") if p.is_file())
    return [p for p in out if p.is_file()]


def _kind_of(rel: str) -> str:
    if rel in SEARCH_FILES:
        return "claude_md"
    if rel.startswith(".mifal/agents/"):
        return "prompt"
    return "script" if rel.startswith(("scripts/", ".mifal/checks/")) else "doc"


def find_source(root: Path, r: Recurring) -> Source | None:
    """The first line of CLAUDE.md, a doc, a script or a prompt that holds a command or variable of the evidence.
    Needles are tried in order, files in the order CLAUDE.md, docs, scripts; an environment variable that no file holds
    is reported as the environment."""
    needles = _needles(r)
    files = _files(root)
    for needle in needles:
        for path in files:
            try:
                if path.stat().st_size > _MAX_FILE_BYTES:
                    continue
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            for n, line in enumerate(lines, 1):
                if needle in line:
                    rel = path.relative_to(root).as_posix()
                    return Source(_kind_of(rel), rel, n, line.strip(), needle)
    env = next((n for n in needles if _ENV_RE.fullmatch(n)), None)
    return Source("environment", "", 0, "", env.split("=")[0]) if env else None


# ---- the item ------------------------------------------------------------------------------------------


def _sighting_line(s: Sighting) -> str:
    what = f"run {s.run}" if s.run else "confirmed (no run named)"
    return f"- {s.at[:10]}, {s.kind}: {what}"


def ticket_text(r: Recurring) -> tuple[str, str]:
    """(title, body) of the ticket "Agents keep re-learning <title>": the fact, each sighting, the likely source."""
    src = r.source
    parts = [
        f"Agents keep learning the same fact again: {_REASON.format(r.title, len(r.sightings), WINDOW_DAYS)}. "
        "A fact that comes back is usually a bug in where agents read it: an instruction, a doc, a script or the "
        "environment. Fix that, rather than store the symptom again.", "",
        "## The fact", "", r.body or r.title, "",
        "## Each sighting", "", *(_sighting_line(s) for s in r.sightings), "",
        "## Likely source", "",
    ]
    if src is None:
        parts.append("The evidence points at no CLAUDE.md or doc line, script or environment variable: read the runs above.")
    elif src.path:
        parts += [f"`{src.where}`:", "", f"> {src.text}", "", f"It holds `{src.needle}`, which the evidence names."]
    else:
        parts.append(f"{src.where} (no file of the repo holds it): check what the agent environment sets.")
    parts += ["", "## What to do", "",
              "Change the source so that it no longer teaches the wrong thing, then retire the note from the brain."]
    body = default_redactor().text("\n".join(parts))
    return f"Fix the source: agents keep re-learning {r.title}"[:200], body[:20000]


def raise_items(rt: Runtime, now: datetime) -> int:
    """Raise the item of every recurring note or candidate of this repo that has none yet (a settled item, a Dismiss
    included, keeps its key; a changed note text makes a new key). Never raises."""
    from .manager import store

    settings = load_settings(rt.project)
    repo = load_repo_settings(rt.project).repo or _origin(rt.project)
    if not repo:
        return 0
    vault = Vault(brain.brain_dir(settings.brain_dir))
    if not (vault.path / "raw").is_dir():
        return 0
    raised = 0
    manager = load_manager(rt.project)
    own = track.is_mifal_repo(rt.project)
    for r in recurring(vault, repo, now):
        if store.get_problem(rt.engine, r.key) is not None:
            continue
        r.source = find_source(rt.project.root, r)
        title, body = ticket_text(r)
        options: list[dict[str, Any]] = [{
            "action": "open_ticket", "params": {"title": title, "body": body}, "label": "Open a ticket",
            "why": "Opens this ticket on the repo's board. Read it above first: nothing is created before your click.",
        }]
        if r.source is not None and r.source.is_seed and manager.report_misses and not own:
            options.append({
                "action": "report_mifal", "params": {"title": title, "body": body}, "label": "Report to mifal",
                "why": "The source is one of mifal's own files. Opens this redacted issue on mifal's public repo; "
                       "nothing is sent before your click.",
            })
        summary = f"Agents keep re-learning {r.title}"
        problem = detect.Problem(
            key=r.key, kind=track.KIND, ticket=None, summary=summary,
            detail={"track_record": KIND, "ref": r.ref, "sightings": len(r.sightings),
                    "source": r.source.where if r.source else ""},
        )
        analysis = (
            f"{_REASON.format(r.title, len(r.sightings), WINDOW_DAYS)}.\n\n" + "\n".join(_sighting_line(s) for s in r.sightings)
            + f"\n\n---\nThe ticket that \"Open a ticket\" would create:\n\n# {title}\n\n{body}"
        )
        track._raise_item(rt, problem, track._decision(analysis, options, track_record_kind=KIND), now, summary)  # noqa: SLF001
        raised += 1
    if raised:
        rt.bus.attention()
    return raised


def _origin(project: Any) -> str | None:
    from ..vcs.git import GitCli

    return GitCli(project.root).origin_repo()
