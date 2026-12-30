"""Building and changing demos in the design studio (docs/design-studio.md).

    build   the approved brief → `options/<k>/v1/`   (the Designer agent, a background job)
    apply   open pins + chat messages (+ a brief edit) → one change request → `v<n+1>`   (a Sonnet job)
    restore copy an old version as a new one (no agent, no cost)
    pins    comments on a version (selector + relative position); chat: a side conversation about a version

The agent never writes into a version: it works in `options/<k>/.build-<job>/` (a copy of the version for a change
request). Only a folder that passes `design_state.validate_demo` is renamed to the next version, so a half-written or
unsafe demo is never listed or served. Build and apply run as background tasks (they take minutes); the web polls.
The job entry carries the cost, counts toward the run budget and is the only record of a failed attempt."""

from __future__ import annotations

import asyncio
import difflib
import json
import logging
import os
import re
import shutil
import math
from collections.abc import Callable, Coroutine
from importlib import resources
from pathlib import Path
from typing import Any, get_args

from .models import OPUS as _M_OPUS, SONNET as _M_SONNET
from .agents import load_agent_meta, parse_frontmatter, strip_frontmatter
from . import design_approvals as da
from . import design_assumptions as das
from . import design_auto_review as aur
from . import design_changes as dc
from . import design_documents as ddoc
from . import design_screens as dsc
from . import design_selfcheck as sc
from . import design_shots as dc_shots
from .config import Project
from . import design_answers as dans
from .design_brief import brief_sha, parse_brief_markdown
from .design_jobtrace import with_progress
from .design_profile import DEMO_CSS, DesignProfileStore
from .design_schemas import collect_schemas
from .design_selector import parse_selector, selector_matches
from .runtime import design_state as ds
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.runindex import now_iso
from .schemas.common import Effort
from .schemas import (
    AddPinRequest, ApplyRequest, Assumption, AssumptionAnswerRequest, BringFrom, ChatElement, ChatMessage, ChatState, DesignOptionState, DesignVersion, DirectionDraft,
    DirectionsProposal, MissingShot, OptionsPlan, OptionsRound, PatchPinRequest, Pin, PlannedOption, RunRecord, StudioJob,
)
from .studio import (
    Studio, StudioBudgetExceeded, StudioError, _parked_step, remaining_usd,
)

log = logging.getLogger("mifal.design_build")

BUILD_HEADER = "# Design build"
CHANGE_HEADER = "# Design change request"
CHAT_HEADER = "# Design chat"
APPLY_MODEL = _M_SONNET
CHAT_MODEL = _M_SONNET
DESIGNER_FILE = "agent-designer.md"
DEFAULT_DESIGNER_MODEL = _M_OPUS
DEFAULT_BUILD_EFFORT = "high"  # the first build decides most of a design
#: the demo agent edits files in its folder and never runs commands
DESIGNER_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep"]
#: (max turns, timeout s, cost cap USD)
BUILD_LIMITS = (40, 1200, 5.0)
APPLY_LIMITS = (30, 900, 2.0)
CHAT_LIMITS = (4, 120, 0.3)
DIRECTIONS_LIMITS = (6, 180, 0.5)
DIRECTIONS_HEADER = "# Design directions"
DIRECTIONS_MODEL = _M_SONNET
#: parallel builds share the budget: each gets at most the build cap and at least this much (for 2 or 3 options)
MIN_BUILD_CAP = 1.0
MAX_OPTIONS = 3
DIRECTIONS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"options": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"}, "direction": {"type": "string"}},
        "required": ["name", "direction"],
    }}},
    "required": ["options"],
}
JOB_KINDS = ("build", "apply")
_DIFF_LINES = 200

#: what the designer assumed about the product's rules (#1414); optional: an answer without it is still accepted
ASSUMPTIONS_SCHEMA: dict[str, Any] = {"type": "array", "items": {
    "type": "object",
    "properties": {"text": {"type": "string"}, "screen": {"type": "string"}, "settles": {"type": "string"}},
    "required": ["text"],
}}

BUILD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"summary": {"type": "string"}, "assumptions": ASSUMPTIONS_SCHEMA, "answers": dans.ANSWERS_SCHEMA},
    "required": ["summary"],
}

APPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "assumptions": ASSUMPTIONS_SCHEMA,
        "answers": dans.ANSWERS_SCHEMA,
        "pins": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"}, "outcome": {"type": "string", "enum": ["applied", "skipped"]},
                "reason": {"type": "string"},
            },
            "required": ["id", "outcome"],
        }},
    },
    "required": ["summary"],
}

_TASKS: set[asyncio.Task[Any]] = set()
#: (ticket, seq, job id) of the jobs this process is running; a `running` job outside it was interrupted
_ACTIVE: set[tuple[str, int, str]] = set()


class DesignError(StudioError):
    reason = "design_error"


class NotFound(DesignError):
    status = 404
    reason = "not_found"


class BriefNotApproved(DesignError):
    reason = "brief_not_approved"


class NoUi(DesignError):
    reason = "no_ui"


class OptionBusy(DesignError):
    reason = "option_busy"


class AlreadyBuilt(DesignError):
    reason = "already_built"


class NotLatest(DesignError):
    reason = "not_latest"


class NothingToApply(DesignError):
    reason = "nothing_to_apply"


class BadPin(DesignError):
    status = 422
    reason = "bad_pin"


class SuggestionAdded(DesignError):
    reason = "suggestion_added"


class PinClosed(DesignError):
    reason = "pin_closed"


class ScreenFrozen(DesignError):
    """The change is about an approved screen: reopen the screen first (#612). On an Apply `screens` lists every approved
    screen the approved changes are about: the page asks to reopen them (#1412)."""

    reason = "screen_frozen"

    def __init__(self, message: str, screens: list[str] | None = None) -> None:
        super().__init__(message)
        self.screens = list(screens or [])


class ScreenUnknown(DesignError):
    """An approved change is not on a known screen while screens are approved: Apply cannot tell whether it touches one."""

    reason = "screen_unknown"


class NotPicked(DesignError):
    reason = "not_picked"


class NotBuilt(DesignError):
    reason = "not_built"


class OptionArchived(DesignError):
    reason = "option_archived"


class BadBringOver(DesignError):
    status = 422
    reason = "bad_bring_over"


class BadDirections(DesignError):
    status = 422
    reason = "bad_directions"


class TooManyOptions(DesignError):
    reason = "too_many_options"


async def drain() -> None:
    """Wait for the background jobs of this process (tests; a clean shutdown)."""
    while _TASKS:
        await asyncio.gather(*list(_TASKS), return_exceptions=True)


def _spawn(coro: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _sha(text: str) -> str:
    return brief_sha(text)


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _vnum(version: str) -> int:
    return int(version[1:])


def _cut(label: str) -> bool:
    """True when `slug` had to cut the name at its length limit."""
    short = re.sub(r"\s*\([^()]*\)\s*$", "", label).strip() or label
    return len(re.sub(r"[^a-z0-9]+", "-", short.lower().strip()).strip("-")) > 40


class DesignBuilder:
    def __init__(self, studio: Studio) -> None:
        self.studio = studio
        self.project: Project = studio.project

    # -- context ---------------------------------------------------------------------------------

    def _design(self, record: RunRecord) -> Path:
        return self.studio.paths.design_dir(record.ticket, record.seq)

    def _record(self, number: int) -> RunRecord:
        return self.studio.latest(number)

    @staticmethod
    def _check_option(option: str) -> None:
        if ds.version_dir(Path("."), option, "v1") is None:
            raise NotFound("no such option")

    def _version_dir(self, design: Path, option: str, version: str) -> Path:
        base = ds.version_dir(design, option, version)
        if base is None or not base.is_dir() or base.is_symlink():
            raise NotFound(f"no version {option}/{version}")
        return base

    def _versions(self, design: Path, option: str) -> list[str]:
        return next((o["versions"] for o in ds.list_options(design) if o["id"] == option), [])  # type: ignore[return-value]

    def _meta(self, design: Path) -> dict[str, dict[str, dict[str, Any]]]:
        return ds.read_json(design / ds.VERSIONS_JSON, {})

    def _brief_text(self, design: Path) -> str:
        try:
            return (design / ds.BRIEF_MD).read_text(encoding="utf-8")
        except OSError:
            return ""

    # -- jobs that are running or interrupted --------------------------------------------------------

    def _sweep(self, record: RunRecord) -> RunRecord:
        """A running demo job this process does not run was interrupted (a restart): free its budget hold."""
        stale = [
            j for j in record.studio_jobs
            if j.option is not None and (record.ticket, record.seq, j.id) not in _ACTIVE
            # a job in its self-check or screenshots has status "succeeded" but is not over (#663)
            and (j.status == "running" or (j.kind in JOB_KINDS and j.phase in ("working", "selfcheck", "screenshots") and j.status != "failed"))
        ]
        for job in stale:
            self.studio.fail_job(int(record.ticket), record.seq, job.id, "interrupted: mifal stopped while the job ran")
        return self.studio.index.load(record.ticket, record.seq) if stale else record

    def _running(self, record: RunRecord, option: str) -> StudioJob | None:
        """The job of this option that is not over: running, or finished its agent and still in the self-check (#663)."""
        job = next(
            (
                j for j in record.studio_jobs
                if j.option == option and j.kind in JOB_KINDS
                and (j.status == "running" or (j.phase not in ("done", "failed") and (record.ticket, record.seq, j.id) in _ACTIVE))
            ), None,
        )
        return with_progress([job], self.studio.paths.design_dir(record.ticket, record.seq))[0] if job is not None else None

    def _finishing(self, record: RunRecord, option: str) -> bool:
        """True while a job of the option is running or still ends (its self-check, its version being written): the job
        can say `succeeded` before the version exists, so the in-process set counts too."""
        if self._running(record, option) is not None:
            return True
        return any(
            j.option == option and j.kind in JOB_KINDS and (record.ticket, record.seq, j.id) in _ACTIVE
            for j in record.studio_jobs
        )

    def _check_free(self, record: RunRecord, option: str) -> None:
        if self._running(record, option) is not None:
            raise OptionBusy("a job is already running for this option")
        if self._finishing(record, option):
            raise OptionBusy(f"a build of option {option} is still finishing")

    def _last_failed(self, record: RunRecord, option: str) -> StudioJob | None:
        last = next((j for j in reversed(record.studio_jobs) if j.option == option and j.kind in JOB_KINDS), None)
        return last if last is not None and last.status == "failed" else None

    # -- state -------------------------------------------------------------------------------------

    def _unreached(self, design: Path, option: str, version: str) -> dict[str, Any]:
        """What the screenshot pass could not reach in this version (#664): the box over the demo and the finish gate
        read the same answer; an override or an approved screen takes a state off the list."""
        snap = ds.brief_snapshot_file(design, option, version)
        text = snap.read_text(encoding="utf-8") if snap is not None and snap.is_file() else self._brief_text(design)
        found = dc_shots.unreached(dc_shots.read_index(design, option, version), dc_shots.plan_shots(parse_brief_markdown(text)))
        if found is None:
            return {"unreached": [], "shots_checked": False}
        overrides = ds.read_json(design / ds.SHOT_OVERRIDES_JSON, {}).get(option, {})
        overrides = overrides if isinstance(overrides, dict) else {}
        frozen = da.frozen_screens(design, option)
        return {"shots_checked": True, "unreached": [
            MissingShot(screen=i.screen, state=i.state, why=why[:120]) for i, why in found
            if f"{i.screen}::{i.state}" not in overrides and i.screen not in frozen
        ]}

    def state(self, number: int, option: str) -> DesignOptionState:
        record = self._sweep(self._record(number))
        design = self._design(record)
        self._check_option(option)
        versions = self._versions(design, option)
        meta = self._meta(design).get(option, {})
        out: list[DesignVersion] = []
        for v in versions:
            m = meta.get(v, {})
            out.append(DesignVersion(
                id=v, kind=m.get("kind", "build"), from_version=m.get("from"), job=m.get("job"),
                cost_usd=float(m.get("cost_usd", 0.0)), summary=str(m.get("summary", "")),
                created_at=str(m.get("created_at", "")), **self._unreached(design, option, v),
            ))
        changed = False
        pending = approved = 0
        if versions:
            changed = self._brief_diff(design, option, versions[-1], approved_only=True) != ""
            mine = dc.items(design, option)
            pending = sum(1 for c in mine if c.get("source") == "chat" and c.get("status") == "proposed")
            approved = sum(1 for c in mine if c.get("status") == "approved")
        plan = self._plan(design)
        info = _planned(plan, option)
        current = _current(plan)
        return DesignOptionState(
            id=option, name=info[1].get("name", "") if info else "", direction=info[1].get("direction", "") if info else "",
            round=int(info[0]["n"]) if info else 0, archived=info is None or info[0] is not current,
            picked=plan.get("picked") == option and info is not None and info[0] is current, versions=out, building=self._running(record, option), finishing=self._finishing(record, option), failed=self._last_failed(record, option),
            brief_changed=changed, pending_messages=pending, approved=approved,
            assumptions=[Assumption(**a) for a in das.items(design, option)],
        )

    # -- the agent ----------------------------------------------------------------------------------

    def _designer(self) -> tuple[str | None, str, str, list[str]]:
        """(agent file, system prompt, model, tools) of the Designer: the repo's editable copy, else the packaged seed."""
        meta = load_agent_meta(self.project, DESIGNER_FILE)
        if meta is not None:
            body, model, tools, file = meta.body, meta.model, meta.tools, DESIGNER_FILE
        else:
            text = (resources.files("mifal") / "seeds" / "agents" / DESIGNER_FILE).read_text(encoding="utf-8")
            body, model, tools, file = strip_frontmatter(text).strip(), parse_frontmatter(text).get("model"), None, None
        tools = [t for t in (tools or DESIGNER_TOOLS) if not t.startswith("Bash")]  # the demo agent never runs commands
        return file, body, (model if isinstance(model, str) and model else DEFAULT_DESIGNER_MODEL), tools or list(DESIGNER_TOOLS)

    def _designer_effort(self) -> str | None:
        """The `effort:` line of the Designer file (the repo's copy, else the seed), None when absent or invalid."""
        meta = load_agent_meta(self.project, DESIGNER_FILE)
        if meta is not None:
            return meta.effort
        text = (resources.files("mifal") / "seeds" / "agents" / DESIGNER_FILE).read_text(encoding="utf-8")
        effort = parse_frontmatter(text).get("effort")
        return effort if effort in get_args(Effort) else None

    def _job_model_effort(self, record: RunRecord, kind: str, file_model: str | None) -> tuple[str, str | None]:
        """Model and effort of a build / apply job: the studio step's field, then the Designer file (build), then the default."""
        step = self.studio.studio_settings(record)
        if kind == "build":
            model = (step.build_model if step else None) or file_model or DEFAULT_DESIGNER_MODEL
            effort = (step.build_effort if step else None) or self._designer_effort() or DEFAULT_BUILD_EFFORT
            return model, effort
        return (step.apply_model if step else None) or APPLY_MODEL, (step.apply_effort if step else None) or None

    # -- design profile and fake data ---------------------------------------------------------------------

    def _stage_css(self, stage: Path) -> None:
        """The profile's CSS goes into the working folder as `design-profile.css` (a change request gets the refreshed one)."""
        stage.mkdir(parents=True, exist_ok=True)
        (stage / DEMO_CSS).write_text(DesignProfileStore(self.project).css_text(), encoding="utf-8")

    def _documents(self, number: int, brief_md: str) -> ddoc.Documents:
        """The repo documents the brief or the design issue names (design_documents.py); never raises."""
        try:
            return ddoc.collect(self.project, brief_md, self.studio._issue_body(number))
        except Exception:  # noqa: BLE001 - a job never fails for its documents; the prompt then names none
            log.exception("design: the documents of #%s could not be collected", number)
            return ddoc.Documents()

    def _design_context(self, brief_md: str) -> tuple[list[str], list[Path], str]:
        """The prompt blocks for the look and the fake data, the folders the Designer may read besides its own, and the
        fingerprint of the profile used."""
        store = DesignProfileStore(self.project)
        meta = store._meta()
        shots = store.screenshot_paths()
        lines = [
            "## Design profile", "",
            f"This is how the real app looks{'' if store.exists() else ' (no profile was made for this repo: a neutral look)'}. "
            f"Link `{DEMO_CSS}` (it is in your working folder) before your own stylesheet and use its `var(--…)` tokens, fonts, "
            "radius and spacing. Do not invent colours or fonts; your own CSS only adds layout.", "",
            store.profile_text(), "",
        ]
        if shots:
            lines += ["Look at these screenshots of the real app (Read them) and match them:", ""] + [f"- {p}" for p in shots] + [""]
        brief = parse_brief_markdown(brief_md)
        data_shown = "\n".join(brief.data_shown)
        extra = "\n".join(f"{s.name} {s.purpose}" for s in brief.screens) + "\n" + "\n".join(brief.goals)
        schemas = collect_schemas(self.project, data_shown, extra)
        lines += [
            "## Fake data", "",
            "Fill the demo with realistic fake records shaped by the repo's own types. Rules:", "",
            "- Use the real type and field names, enums, id formats and date formats. Never copy real or production data, "
            "secrets, or the emails and names of real people.",
            "- 5 to 25 realistic records, in one place (`data.js`).",
            "- Edge cases for the states in the brief, each reachable from the state switcher: an empty list, one record with a "
            "very long text (300+ characters, one word without spaces), many items (50 or more, or paged), optional fields "
            "missing or null, and an error payload.", "",
        ]
        lines += [
            "## Buttons and links", "",
            "Give every button and link that does something a `data-action=\"<verb>\"` attribute (and a `data-screen` for one "
            "that goes to another screen). mifal reads the flow map of the demo from them; the walk also finds plain buttons, "
            "but the names make the map readable.", "",
        ]
        if schemas.text:
            lines += [
                "Types and schemas found in the repo that match the brief's data section"
                f"{' (more exist: only the closest are shown)' if schemas.truncated else ''}:", "", schemas.text, "",
            ]
        else:
            lines += ["No matching types were found: look for them in the repo with Grep and Read before inventing a shape.", ""]
        return lines, ([store.shots_dir] if shots else []), str(meta.get("fingerprint", ""))

    # -- build ----------------------------------------------------------------------------------------

    # -- the options plan --------------------------------------------------------------------------------

    def _plan(self, design: Path) -> dict[str, Any]:
        """`options.json`, or one made from the options on disk (a design built before several options existed)."""
        data = ds.read_json(design / ds.OPTIONS_JSON, {})
        rounds = [r for r in data.get("rounds", []) if isinstance(r, dict) and isinstance(r.get("options"), list)]
        if rounds:
            picked = data.get("picked")
            return {"rounds": rounds, "picked": picked if isinstance(picked, str) else None}
        on_disk = [str(o["id"]) for o in ds.list_options(design)]
        if not on_disk:
            return {"rounds": [], "picked": None}
        first = self._meta(design).get(on_disk[0], {})
        sha = next((str(m.get("brief_sha", "")) for m in first.values() if isinstance(m, dict)), "")
        return {
            "rounds": [{"n": 1, "brief_sha": sha, "options": [{"id": i, "name": "", "direction": ""} for i in on_disk]}],
            "picked": on_disk[0] if len(on_disk) == 1 else None,
        }

    def _write_plan(self, design: Path, plan: dict[str, Any]) -> None:
        ds.write_json(design / ds.OPTIONS_JSON, {"rounds": plan["rounds"], "picked": plan.get("picked")})

    def plan_state(self, number: int) -> OptionsPlan:
        record = self._sweep(self._record(number))
        design = self._design(record)
        plan = self._plan(design)
        rounds = [
            OptionsRound(
                n=int(r["n"]), brief_sha=str(r.get("brief_sha", "")),
                options=[PlannedOption(
                    id=str(o["id"]), name=str(o.get("name", "")), direction=str(o.get("direction", "")), round=int(r["n"]),
                ) for o in r["options"]],
            )
            for r in plan["rounds"]
        ]
        cur = _current(plan)
        approved = bool(self.studio._meta(design).get("approved"))
        changed = bool(cur and approved and cur.get("brief_sha") and cur["brief_sha"] != _sha(self._brief_text(design)))
        picked = plan.get("picked")
        if cur is None or picked not in [o["id"] for o in cur["options"]]:
            picked = None
        return OptionsPlan(
            rounds=rounds, current=int(cur["n"]) if cur else 0, picked=picked, brief_changed=changed,
            build_cap_usd=BUILD_LIMITS[2],
        )

    def _require_editable(self, design: Path, option: str) -> None:
        """Changes (apply, restore, pins) go to the picked option when the round has several; never to an earlier round."""
        plan = self._plan(design)
        cur = _current(plan)
        if cur is None:
            return
        ids = [o["id"] for o in cur["options"]]
        if option not in ids:
            raise OptionArchived("this option is from an earlier round: it can be viewed, not changed")
        if len(ids) > 1 and plan.get("picked") != option:
            raise NotPicked("pick this option to change it")

    def pick(self, number: int, option: str) -> OptionsPlan:
        record = self._sweep(self._record(number))
        _parked_step(record)
        design = self._design(record)
        self._check_option(option)
        plan = self._plan(design)
        cur = _current(plan)
        if cur is None or option not in [o["id"] for o in cur["options"]]:
            if _planned(plan, option) is not None:
                raise OptionArchived("this option is from an earlier round")
            raise NotFound("no such option")
        if not self._versions(design, option):
            raise NotBuilt("this option has no demo yet")
        plan["picked"] = option
        self._write_plan(design, plan)
        self.studio.sync_answers(number, option)
        aur.shots_if_none(self, record, option, self._versions(design, option)[-1])  # no model, no cost
        self.studio.bus.run(record.ticket, record.seq)
        return self.plan_state(number)

    def _validate_bring(self, design: Path, option: str, bring: BringFrom | None) -> BringFrom | None:
        """A bring-over names another built option of the active round (and a version of it, the latest by default)."""
        if bring is None:
            return None
        cur = _current(self._plan(design))
        if bring.option == option or cur is None or bring.option not in [o["id"] for o in cur["options"]]:
            raise BadBringOver("an idea can only come from another option of this round")
        versions = self._versions(design, bring.option)
        if not versions:
            raise BadBringOver(f"option {bring.option} has no demo yet")
        version = bring.version or versions[-1]
        if version not in versions:
            raise BadBringOver(f"option {bring.option} has no version {version}")
        return BringFrom(option=bring.option, version=version)

    def _check_drafts(self, drafts: list[DirectionDraft]) -> None:
        """The directions must be distinct (names and sentences) and, for several options, all written."""
        names = [_norm(d.name) for d in drafts]
        if not all(names) or len(set(names)) != len(names):
            raise BadDirections("every option needs its own name")
        texts = [_norm(d.direction) for d in drafts]
        if len(drafts) > 1 and not all(texts):
            raise BadDirections("every option needs a direction")
        filled = [t for t in texts if t]
        if len(set(filled)) != len(filled):
            raise BadDirections("the directions must differ from each other")

    async def propose_directions(self, number: int, count: int) -> DirectionsProposal:
        """A short read-only job suggests `count` distinct directions (a name and a sentence each) for the brief."""
        record = self._sweep(self._record(number))
        _parked_step(record)
        brief = self.studio._brief_state(record)
        if not brief.has_ui:
            raise NoUi("the brief says this feature has no UI: there is nothing to build")
        if not brief.approved:
            raise BriefNotApproved("approve the brief before choosing directions")
        design = self._design(record)
        prompt = "\n".join([
            DIRECTIONS_HEADER, "",
            f"Propose {count} directions for the demo of this feature. They must differ in layout and interaction model "
            "(for example a dense table, cards with a drawer, a step wizard), so the person can compare real alternatives. "
            "Give each a short `name` and one sentence `direction`.", "",
            "## Brief (approved)", "", brief.markdown.strip(), "",
            "## Answer", "", f"Reply with the structured result: exactly {count} options, each with `name` and `direction`.",
        ])
        turns, timeout, cap = DIRECTIONS_LIMITS
        job, jdir = self.studio.begin_job(
            number, kind="directions", prompt=prompt, system_prompt="", model=DIRECTIONS_MODEL, max_budget_usd=cap,
        )
        key = (record.ticket, record.seq, job.id)
        _ACTIVE.add(key)
        try:
            done, result = await self.studio.execute_job(
                number, record.seq, job, jdir, role="researcher", agent_file=None, cwd=design, tools=list(READ_ONLY_TOOLS),
                system_prompt="", prompt=prompt, max_turns=turns, timeout_s=timeout, effort="low", output_schema=DIRECTIONS_SCHEMA,
            )
        finally:
            _ACTIVE.discard(key)
        structured = result.structured if result is not None and isinstance(result.structured, dict) else {}
        red = project_redactor(self.project)
        drafts = [
            DirectionDraft(name=red.text(str(o["name"]).strip())[:60], direction=red.text(str(o.get("direction", "")).strip())[:600])
            for o in structured.get("options", []) if isinstance(o, dict) and str(o.get("name", "")).strip()
        ]
        if done.status != "succeeded" or len(drafts) < count:
            raise DesignError(f"could not propose directions: {done.error or 'the answer had too few options'}")
        return DirectionsProposal(options=drafts[:count])

    # -- build ----------------------------------------------------------------------------------------

    def _begin_build(
        self, number: int, record: RunRecord, option: str, round_options: list[dict[str, Any]], cap: float,
    ) -> tuple[StudioJob, Callable[[], None]]:
        """Record the build job of one option (holding its cap now) and return the job and a function that starts it."""
        design = self._design(record)
        brief = self.studio._brief_state(record)
        file, body, file_model, tools = self._designer()
        model, effort = self._job_model_effort(record, "build", file_model)
        version = "v1"
        context, read_dirs, fingerprint = self._design_context(brief.markdown)
        documents = self._documents(number, brief.markdown)
        lines = [
            BUILD_HEADER, "",
            f"Option {option}, version {version}. Your working folder holds only `{DEMO_CSS}`: write the whole demo there "
            "(`index.html` is the entry point).", "",
        ]
        me = next((o for o in round_options if o["id"] == option), None)
        if me is not None and (me.get("name") or me.get("direction")):
            others = [str(o.get("name") or o["id"]) for o in round_options if o["id"] != option]
            lines += [
                "## Direction", "",
                f"Option {option.upper()} of {len(round_options)}: {me.get('name', '')}. Direction: {me.get('direction', '')}",
                *([f"Other options explore: {', '.join(others)}."] if others else []),
                "Follow your direction clearly; do not copy the others.", "",
            ]
        lines += [
            "## Brief (approved)", "", brief.markdown.strip(), "",
            *context,
            *ddoc.prompt_lines(documents, ds.DOCS_FOLDER),
            *dans.prompt_lines(brief.markdown),
            "## Rules", "",
            "- Standalone HTML/CSS/JS; scripts in .js files only (no inline scripts); no network.",
            "- Every screen and every state in the brief is reachable, through a small state switcher (mark it "
            "`data-mifal-scaffold`: it is hidden in the screenshots); mark the screens and states with "
            "`data-screen=\"<name>\"` and `data-state=\"<name>\"`.",
            *self._names_rule(parse_brief_markdown(brief.markdown)),
            "- The demo reads `location.hash` (`#screen=<name>&state=<name>`, names lower-cased with every run of other "
            "characters turned into `-`) to show that screen and state at once, and follows `prefers-color-scheme`: "
            "mifal takes its screenshots through those links. Also honour `html[data-theme=\"dark\"]` and "
            "`html[data-theme=\"light\"]` (the same colours as the media query): the full screen view switches the theme with that "
            "attribute.",
            "- Fake data in `data.js`, shaped as above. Use the design kit from `/api/design-kit/kit.js` and `/api/design-kit/icons.js`.",
            "", "## Answer", "",
            "Reply with the structured result: a short `summary` of what you built and `assumptions`.", *das.ANSWER_LINES,
            *dans.answer_lines(brief.markdown),
        ]
        prompt = "\n".join(lines)
        turns, timeout, _ = BUILD_LIMITS
        job, jdir = self.studio.begin_job(
            number, kind="build", prompt=prompt, system_prompt=body, model=model, max_budget_usd=cap, option=option, version=version,
            effort=effort,
        )
        stage = ds.staging_dir(design, option, job.id)
        text = brief.markdown
        asked = dans.to_ask(text)

        def finish(done: StudioJob, result: Any) -> None:
            structured = result.structured if result is not None and isinstance(result.structured, dict) else {}
            summary = str(structured.get("summary") or "").strip() or _first_line(result.text if result else "")
            self._finalize(
                number, option, version, stage, done, kind="build", from_version=None, brief_text=text, summary=summary,
                profile=fingerprint, assumptions=structured.get("assumptions"), designer_answers=structured.get("answers"), asked=asked,
            )

        async def check(done: StudioJob, result: Any) -> Any:
            return await sc.run(
                self, number, record, done, jdir, stage, option=option, version=version, before=None, brief_text=text,
                result=result, agent_file=file, body=body, tools=tools, read_dirs=read_dirs,
            )

        def start() -> None:
            _ACTIVE.add((record.ticket, record.seq, job.id))
            stage.mkdir(parents=True, exist_ok=True)
            self._stage_css(stage)
            ddoc.write(documents, ds.docs_dir(stage))
            _spawn(self._job_task(
                number, record, job, jdir, stage, file, body, prompt, tools, turns, timeout, BUILD_SCHEMA, finish, read_dirs, check, effort,
            ))

        return job, start

    @staticmethod
    def _names_rule(brief: Any) -> list[str]:
        """The exact `data-screen` / `data-state` values: the name without a trailing `( ... )` explanation, as a slug."""
        out: list[str] = []
        for scr in brief.screens:
            states = ", ".join(f"`{dc_shots.slug(st)}`" + (" (cut: use exactly this value, never the long form)" if _cut(st) else "") for st in scr.states)
            out.append(f"  - screen “{scr.name}”: `data-screen=\"{dc_shots.slug(scr.name)}\"`" + (" (cut: use exactly this value, never the long form)" if _cut(scr.name) else "") + (f"; `data-state` values: {states}" if states else ""))
        if not out:
            return []
        return ["- Use exactly these names (never the long label of the brief):", *out]

    def _check_buildable(self, number: int) -> tuple[RunRecord, Path]:
        record = self._sweep(self._record(number))
        _parked_step(record)
        brief = self.studio._brief_state(record)
        if not brief.has_ui:
            raise NoUi("the brief says this feature has no UI: there is nothing to build")
        if not brief.approved:
            raise BriefNotApproved("approve the brief before building a demo")
        return record, self._design(record)

    def build(self, number: int, option: str) -> StudioJob:
        """Build the first version of one option of the active round (a retry of a failed one, or the first and only
        option of a design with no plan). Returns the running job; the demo appears when it ends."""
        record, design = self._check_buildable(number)
        plan = self._plan(design)
        cur = _current(plan)
        if cur is None:
            if option != "a":
                raise NotFound("this option cannot be built")
            brief_sha = _sha(self._brief_text(design))
            plan = {"rounds": [{"n": 1, "brief_sha": brief_sha, "options": [{"id": "a", "name": "", "direction": ""}]}], "picked": None}
            cur = plan["rounds"][0]
            fresh = True
        else:
            fresh = False
            if option not in [o["id"] for o in cur["options"]]:
                if _planned(plan, option) is not None:
                    raise OptionArchived("this option is from an earlier round")
                raise NotFound("this option cannot be built")
        self._check_free(record, option)
        if self._versions(design, option):
            raise AlreadyBuilt("this option is already built: ask for changes instead")
        job, start = self._begin_build(number, record, option, cur["options"], BUILD_LIMITS[2])
        if fresh:
            self._write_plan(design, plan)
        start()
        return job

    def start_options(self, number: int, drafts: list[DirectionDraft], rebuild: bool = False) -> list[StudioJob]:
        """Start one build job per option, in parallel, each with its direction. The cap of every job is held back from
        the budget before any of them starts; a rebuild adds a new round and keeps the earlier ones in history."""
        if not 1 <= len(drafts) <= MAX_OPTIONS:
            raise BadDirections(f"choose 1 to {MAX_OPTIONS} options")
        record, design = self._check_buildable(number)
        plan = self._plan(design)
        if rebuild:
            if not plan["rounds"]:
                raise NotBuilt("there is nothing to rebuild yet")
        elif plan["rounds"] or any(o["versions"] for o in ds.list_options(design)):
            raise AlreadyBuilt("the options are already planned: rebuild them from the brief instead")
        if any(j.option is not None and j.kind in JOB_KINDS and (j.status == "running" or (record.ticket, record.seq, j.id) in _ACTIVE) for j in record.studio_jobs):
            raise OptionBusy("a job is still running: wait for it to end")
        self._check_drafts(drafts)
        planned_ids = [str(o["id"]) for r in plan["rounds"] for o in r["options"]]
        try:
            ids = ds.next_option_ids(design, len(drafts), planned_ids)
        except ValueError as exc:
            raise TooManyOptions(str(exc)) from exc
        n = len(drafts)
        per_cap = math.floor(min(BUILD_LIMITS[2], remaining_usd(record) / n) * 100) / 100
        if n >= 2 and per_cap < MIN_BUILD_CAP:
            raise StudioBudgetExceeded(
                f"the budget left is too low for {n} options (each needs at least ${MIN_BUILD_CAP:.2f}): raise it or build fewer"
            )
        round_options = [{"id": i, "name": d.name.strip(), "direction": d.direction.strip()} for i, d in zip(ids, drafts, strict=True)]
        started: list[tuple[StudioJob, Callable[[], None]]] = []
        try:
            for i in ids:
                started.append(self._begin_build(number, record, i, round_options, per_cap))
        except BaseException:
            for job, _ in started:
                self.studio.fail_job(number, record.seq, job.id, "not started: another option of the same round could not start")
            raise
        plan["rounds"].append({"n": len(plan["rounds"]) + 1, "brief_sha": _sha(self._brief_text(design)), "options": round_options})
        plan["picked"] = None
        self._write_plan(design, plan)
        for _, start in started:
            start()
        return [job for job, _ in started]

    # -- apply ------------------------------------------------------------------------------------

    def _approved(self, design: Path, option: str) -> list[dict[str, Any]]:
        """What Apply sends: the approved changes of the option's list (nothing else: not a proposed finding, not a chat
        message that was never approved)."""
        return [c for c in dc.items(design, option) if c.get("status") == "approved"]

    def _brief_diff(self, design: Path, option: str, version: str, approved_only: bool) -> str:
        """The unified diff of the brief the version was made from against the approved brief now ("" when same)."""
        meta = self.studio._meta(design)
        if approved_only and not meta.get("approved"):
            return ""
        snap = ds.brief_snapshot_file(design, option, version)
        if snap is None or not snap.is_file():
            return ""
        old = snap.read_text(encoding="utf-8")
        new = self._brief_text(design)
        if _sha(old) == _sha(new):
            return ""
        lines = list(difflib.unified_diff(
            old.splitlines(), new.splitlines(), f"brief at {version}", "brief now", lineterm="", n=1,
        ))
        return "\n".join(lines[:_DIFF_LINES])

    def apply(self, number: int, option: str, req: ApplyRequest) -> StudioJob:
        """Turn the approved changes (and a note, or a brief edit) into one change request: a new version."""
        record = self._sweep(self._record(number))
        _parked_step(record)
        design = self._design(record)
        self._check_option(option)
        self._require_editable(design, option)
        versions = self._versions(design, option)
        if not versions:
            raise NotFound("nothing is built yet")
        latest = versions[-1]
        if req.version != latest:
            raise NotLatest(f"the latest version is {latest}: reload the page")
        self._check_free(record, option)
        pins = self._approved(design, option)
        refs: dict[str, str] = {}  # option → the version of it that is copied to `_ref/<option>/`
        for item in pins:
            src = item.get("bring_from")
            if isinstance(src, dict) and src.get("option") and src.get("version"):
                refs.setdefault(str(src["option"]), str(src["version"]))
        for src_option, src_version in refs.items():  # still there? (a bring-over was validated when it was written)
            self._version_dir(design, src_option, src_version)
        approved_screens = da.approved(design, option)
        for item in pins:
            if approved_screens and dsc.is_unknown(item):
                raise ScreenUnknown(f"{item['id']} is not on a known screen: choose its screen first")
        about: dict[str, str] = {}  # approved screen → the first change about it
        for item in pins:
            hit = da.screen_key(set(approved_screens), str(item.get("screen", "")))
            if hit is not None:
                about.setdefault(hit, str(item["id"]))
        agreed = {da.screen_key(set(about), r) for r in req.reopen} - {None}
        asked = [name for name in about if name not in agreed]
        if asked:
            first = asked[0]
            raise ScreenFrozen(f"{about[first]} is about {first}, which is approved: reopen the screen first", asked)
        if about and any(k[:3] == (record.ticket, record.seq, option) for k in da.SHOTS_ACTIVE):
            raise OptionBusy("the screenshots are being taken: try again in a moment")
        # what the prompt forbids never holds a screen that a change below asks to change: those are reopened
        frozen = {name: entry for name, entry in approved_screens.items() if name not in about}
        diff = self._brief_diff(design, option, latest, approved_only=True)
        note = req.note.strip()
        if not (pins or diff or note):
            raise NothingToApply("no change is approved: approve one on the changes list (or add a note)")
        red = project_redactor(self.project)
        version = ds.next_version(design, option)
        lines = [
            CHANGE_HEADER, "",
            f"Option {option}: change {latest} into {version}. Your working folder is a copy of {latest}: edit it in place. "
            "Change only what is asked below and keep everything else as it is.", "",
        ]
        info = _planned(self._plan(design), option)
        if info is not None and (info[1].get("name") or info[1].get("direction")):
            lines += [f"This option's direction: {info[1].get('name', '')}. {info[1].get('direction', '')}".strip(), ""]
        if pins:
            lines += [
                "## Approved changes", "",
                "Each one was approved by the person. Where it has a selector, it is a comment on that spot of the demo.", "",
            ]
            for p in pins:
                where = " · ".join(x for x in (p.get("screen"), p.get("state"), ds.viewport_prompt(str(p.get("viewport") or ""))) if x)
                spot = (
                    f" · selector: `{p['selector']}` · at {round(float(p.get('rx', 0.5)) * 100)}% / {round(float(p.get('ry', 0.5)) * 100)}%"
                    if p.get("source") != "chat" else ""
                )
                lines.append(
                    f"- id: {p['id']} · from: {p.get('source', 'you')}" + (f" · on: {red.text(str(where))}" if where else "") + spot
                    + f" · comment: {json.dumps(red.text(str(p.get('text', ''))), ensure_ascii=False)}"
                    + (f" · suggested fix: {json.dumps(red.text(str(p['fix'])), ensure_ascii=False)}" if p.get("fix") else "")
                    + _bring_note(p, refs)
                )
            lines.append("")
        if frozen:
            lines += [
                "## Do not change", "",
                "These screens are approved: leave them exactly as they are (their markup, styles and data). A shared "
                "style or script you touch must not change how they look:", *[f"- {name}" for name in frozen], "",
            ]
        if note:
            lines += ["## Note", "", red.text(note), ""]
        if diff:
            lines += ["## Brief changes", "", "The approved brief changed since this version was made:", "", "```diff", diff, "```", ""]
        context, read_dirs, fingerprint = self._design_context(self._brief_text(design))
        documents = self._documents(number, self._brief_text(design))
        names = self._names_rule(parse_brief_markdown(self._brief_text(design)))
        if names:
            lines += ["## Names", "", "The shooter finds screens and states by these exact `data-screen` / `data-state` values:", *names, ""]
        lines += [
            *context,
            *ddoc.prompt_lines(documents, ds.DOCS_FOLDER),
            *das.prompt_lines(das.items(design, option)),
            *dans.prompt_lines(self._brief_text(design)),
            f"Your folder has the current `{DEMO_CSS}` of the repo's design profile: keep using its tokens, and use the "
            "fake-data rules above for any data you add or change.", "",
            "## Answer", "",
            "Reply with the structured result: a short `summary` of what you changed and, for every change id above, "
            "`outcome` applied (you did it) or skipped (you did not, with the `reason`).",
            *das.ANSWER_LINES,
            *dans.answer_lines(self._brief_text(design)),
        ]
        prompt = "\n".join(lines)
        asked = dans.to_ask(self._brief_text(design))
        file, body, _, tools = self._designer()
        model, effort = self._job_model_effort(record, "apply", None)
        turns, timeout, cap = APPLY_LIMITS
        job, jdir = self.studio.begin_job(
            number, kind="apply", prompt=prompt, system_prompt=body, model=model, max_budget_usd=cap, option=option, version=version,
            effort=effort,
        )
        _ACTIVE.add((record.ticket, record.seq, job.id))
        for name in about:  # only now: a job that was refused (the budget) reopens nothing
            da.reopen(design, option, name, reason="reopened to apply changes")
        self.studio.set_applying(number, record.seq, job.id, len(pins))
        job = job.model_copy(update={"applying": len(pins)})
        stage = ds.staging_dir(design, option, job.id)
        ds.copy_tree(self._version_dir(design, option, latest), stage)
        self._stage_css(stage)
        ddoc.write(documents, ds.docs_dir(stage))
        for src_option, src_version in refs.items():
            ds.copy_tree(self._version_dir(design, src_option, src_version), ds.ref_dir(stage, src_option))
        # An unapproved brief edit was not sent to the agent: keep the old snapshot so re-approving still offers its diff.
        snap = ds.brief_snapshot_file(design, option, latest)
        text = snap.read_text(encoding="utf-8") if not diff and snap is not None and snap.is_file() else self._brief_text(design)
        pin_ids = [p["id"] for p in pins]

        def finish(done: StudioJob, result: Any) -> None:
            structured = result.structured if result is not None and isinstance(result.structured, dict) else {}
            outcomes = {
                str(o.get("id")): (str(o.get("outcome")), str(o.get("reason") or ""), bool(o.get("unverified")))
                for o in structured.get("pins", []) if isinstance(o, dict)
            }
            summary = str(structured.get("summary") or _first_line(result.text if result else ""))
            self._finalize(
                number, option, version, stage, done, kind="apply", from_version=latest, brief_text=text, summary=summary,
                outcomes=outcomes, pin_ids=pin_ids, profile=fingerprint, assumptions=structured.get("assumptions"),
                designer_answers=structured.get("answers"), asked=asked,
            )

        async def check(done: StudioJob, result: Any) -> Any:
            return await sc.run(
                self, number, record, done, jdir, stage, option=option, version=version, before=latest, brief_text=text,
                result=result, agent_file=file, body=body, tools=tools, read_dirs=read_dirs,
            )

        _spawn(self._job_task(
            number, record, job, jdir, stage, file, body, prompt, tools, turns, timeout, APPLY_SCHEMA, finish, read_dirs, check, effort,
        ))
        return job

    async def _job_task(
        self, number: int, record: RunRecord, job: StudioJob, jdir: Path, stage: Path, file: str | None, body: str,
        prompt: str, tools: list[str], turns: int, timeout: int, schema: dict[str, Any] | None, finish: Any,
        read_dirs: list[Path] | None = None, selfcheck: Callable[[StudioJob, Any], Coroutine[Any, Any, Any]] | None = None,
        effort: str | None = None,
    ) -> None:
        key = (record.ticket, record.seq, job.id)
        try:
            try:
                done, result = await self.studio.execute_job(
                    number, record.seq, job, jdir, role="coder", agent_file=file, cwd=stage, tools=tools,
                    system_prompt=body, prompt=prompt, max_turns=turns, timeout_s=timeout, effort=effort, output_schema=schema,
                    read_dirs=read_dirs or (),
                )
            except Exception:  # noqa: BLE001 - the job entry already says failed (execute_job finished it); keep the trace
                log.exception("design: job %s of #%s failed", job.id, number)
                return
            if done.status != "succeeded":
                return
            try:
                ds.strip_reference_dirs(stage)  # read-only references (`_ref`, `_docs`), never part of a version
                reason = ds.validate_demo(stage)
                if reason is None and selfcheck is not None:  # #612: one correction pass on the rendered screens
                    result = await selfcheck(done, result)
                    done = next((j for j in self.studio.latest(number).studio_jobs if j.id == job.id), done)  # its cost counts
                    ds.strip_reference_dirs(stage)
                    reason = ds.validate_demo(stage)
                if reason is None:
                    finish(done, result)
                    self.studio.set_phase(number, record.seq, job.id, "done")
                else:
                    self.studio.fail_job(number, record.seq, job.id, f"the demo was not accepted: {reason}")
            except Exception as exc:  # noqa: BLE001 - never leave a job `succeeded` without a version
                log.exception("design: job %s of #%s could not be finished", job.id, number)
                self.studio.fail_job(number, record.seq, job.id, f"{type(exc).__name__}: {exc}")
        finally:
            shutil.rmtree(stage, ignore_errors=True)
            _ACTIVE.discard(key)
            self._after_job(record, key)

    # -- a finished job becomes a version --------------------------------------------------------------

    def _finalize(
        self, number: int, option: str, version: str, stage: Path, job: StudioJob, *, kind: str, from_version: str | None,
        brief_text: str, summary: str, outcomes: dict[str, tuple[str, str, bool]] | None = None,
        pin_ids: list[str] | None = None, profile: str = "", assumptions: Any = None,
        designer_answers: Any = None, asked: list[tuple[str, str]] | None = None,
    ) -> None:
        record = self._record(number)
        _parked_step(record)  # a closed design keeps no new version
        design = self._design(record)
        target = ds.version_dir(design, option, version)
        if target is None or target.exists():
            raise DesignError(f"{option}/{version} already exists")
        os.replace(stage, target)
        brief = parse_brief_markdown(brief_text)
        self._write_meta(design, option, version, {
            "kind": kind, "from": from_version, "job": job.id, "cost_usd": job.cost_usd, "summary": summary[:2000],
            "brief_sha": _sha(brief_text), "created_at": now_iso(),
            "profile_fingerprint": profile,
        })
        self._write_snapshot(design, option, version, brief_text)
        picked = False
        try:  # a guess that cannot be stored never loses the version
            das.add(design, option, version, assumptions, brief_text, project_redactor(self.project))
        except Exception:  # noqa: BLE001
            log.exception("design: the assumptions of %s/%s could not be stored", option, version)
        try:  # the designer's answers to the skipped questions (#1501): a build replaces an option's, an Apply adds to them
            if asked:
                found = dans.parse(designer_answers, asked, project_redactor(self.project))
                dans.store(design, option, found, replace=kind == "build")
        except Exception:  # noqa: BLE001
            log.exception("design: the designer's answers of %s/%s could not be stored", option, version)
        try:  # #1573: the version keeps its own copy, for a restore
            dans.keep(design, option, version)
        except Exception:  # noqa: BLE001
            log.exception("design: the designer's answers of %s/%s could not be kept with the version", option, version)
        if kind == "build":
            plan = self._plan(design)
            cur = _current(plan)
            if cur is not None and [o["id"] for o in cur["options"]] == [option]:
                plan["picked"] = option  # a round of one option needs no pick
                self._write_plan(design, plan)
            picked = plan.get("picked") == option
        try:
            self.studio.sync_answers(number, self.studio.picked_option(design) or "")
        except Exception:  # noqa: BLE001 - the answers catch up on the next pick
            log.exception("design: the designer's answers of %s/%s could not be written to the brief", option, version)
        if from_version is not None:
            self._settle_changes(design, option, version, target, outcomes or {}, set(pin_ids or []))
        if da.approved(design, option):  # #612: retake the approved screens' shots and compare (an Apply, or a rebuild)
            done_items = [c for c in dc.items(design, option) if c.get("applied_in") == version]
            what = "; ".join(f"{c['id']} {' '.join(str(c.get('text', '')).split())[:60]}" for c in done_items[:5]) or ("the change request" if kind == "apply" else "a rebuild")
            da.shots_begin((record.ticket, record.seq, option, version))  # the gate says so at once
            _spawn(self._retake(record, design, option, version, brief, what))
        elif picked:  # the picked option (or the only one of its round) is ready to approve: take its shots
            aur.shots_if_none(self, record, option, version)
        if kind == "apply":  # the automatic review starts when the job is over (design_auto_review.py)
            aur.DUE[(record.ticket, record.seq, job.id)] = (option, version)
        self.studio.bus.run(record.ticket, record.seq)

    async def _retake(self, record: RunRecord, design: Path, option: str, version: str, brief: Any, what: str) -> None:
        """After an Apply: retake the approved screens' shots on the new version and reopen the ones that changed."""
        try:
            await da.retake_and_compare((record.ticket, record.seq, option, version), design, option, version, brief, what)
        except Exception:  # noqa: BLE001 - the approvals stay as they were; the person can retake the shots
            log.exception("design: comparing the approved screens of %s/%s failed", option, version)
        finally:
            da.shots_end((record.ticket, record.seq, option, version))
            if (record.ticket, record.seq, option, version) in aur.AFTER_SHOTS:
                aur.AFTER_SHOTS.discard((record.ticket, record.seq, option, version))
                aur.start_if_on(self, record, option, version)
            self.studio.bus.run(record.ticket, record.seq)

    def _after_job(self, record: RunRecord, key: tuple[str, int, str]) -> None:
        """The job is over: an Apply's automatic review starts now, or after the retake of the approved screens."""
        due = aur.DUE.pop(key, None)
        if due is None:
            return
        shots = (record.ticket, record.seq, *due)
        if shots in da.SHOTS_ACTIVE:
            aur.AFTER_SHOTS.add(shots)
        else:
            aur.start_if_on(self, record, *due)
            # with the review off, over budget or refused, the shots are still taken; a review that started has them
            aur.shots_if_none(self, record, *due)

    def _write_meta(self, design: Path, option: str, version: str, meta: dict[str, Any]) -> None:
        data = self._meta(design)
        data.setdefault(option, {})[version] = meta
        ds.write_json(design / ds.VERSIONS_JSON, data)

    def _write_snapshot(self, design: Path, option: str, version: str, text: str) -> None:
        snap = ds.brief_snapshot_file(design, option, version)
        if snap is not None:
            snap.parent.mkdir(parents=True, exist_ok=True)
            snap.write_text(text, encoding="utf-8")

    def _settle_changes(
        self, design: Path, option: str, new: str, target: Path, outcomes: dict[str, tuple[str, str, bool]], sent: set[str],
    ) -> None:
        """The changes that were sent: done by the agent → `applied` (in the new version); skipped and the target is still
        there → stay `approved` for the next apply; the target is gone → `rejected` with the reason. The list is the
        option's, so nothing is copied to the new version."""
        data = dc.read(design)
        htmls = [p.read_text(encoding="utf-8", errors="replace") for p in sorted(target.rglob("*.html"))]
        for c in data.get(option, []):
            if c.get("status") != "approved" or c.get("id") not in sent:
                continue
            outcome, reason, unverified = outcomes.get(c["id"], ("skipped", "", False))
            if c["id"] not in outcomes and not c.get("reason"):  # never reported: say so, or it is resent silently
                c["reason"] = "the designer did not report this change; it stays approved for the next apply"
            if outcome == "applied":
                c["status"], c["applied_in"], c["unverified"] = "applied", new, unverified
                c["reason"] = reason or (f"applied in {new}, not verified in a screenshot" if unverified else f"applied in {new}")
            elif c.get("source") != "chat" and not any(selector_matches(h, str(c.get("selector", "body"))) for h in htmls):
                c["status"], c["reason"] = "rejected", f"the target no longer exists in {new}"
        dc.write(design, data)

    # -- restore -----------------------------------------------------------------------------------

    def restore(self, number: int, option: str, version: str) -> DesignVersion:
        """Copy an old version as the newest one (the old one stays). No agent, no cost."""
        record = self._sweep(self._record(number))
        _parked_step(record)
        design = self._design(record)
        self._check_option(option)
        self._require_editable(design, option)
        source = self._version_dir(design, option, version)
        self._check_free(record, option)
        new = ds.next_version(design, option)
        target = ds.version_dir(design, option, new)
        assert target is not None
        stage = design / "options" / option / f".build-restore-{new}"
        shutil.rmtree(stage, ignore_errors=True)
        try:
            ds.copy_tree(source, stage)
            os.replace(stage, target)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        # #1573: the designer's answers of that version come back (the owner's answers and corrections stay). A version made
        # before the copies existed has none: the brief keeps the current ones, and the summary says so.
        summary = f"Restored from {version}"
        brought = dans.bring_back(design, option, version)
        if brought:
            if self.studio.picked_option(design) == option:
                self.studio.sync_answers(number, option)  # rewrites the brief and its snapshots: read the snapshot after it
            dans.keep(design, option, new)
        elif dans.for_option(design, option):
            summary += f". No designer answers were stored for {version}: the brief keeps the current ones."
        snap = ds.brief_snapshot_file(design, option, version)
        brief_text = snap.read_text(encoding="utf-8") if snap is not None and snap.is_file() else self._brief_text(design)
        self._write_meta(design, option, new, {
            "kind": "restore", "from": version, "job": None, "cost_usd": 0.0, "summary": summary,
            "brief_sha": _sha(brief_text), "created_at": now_iso(),
        })
        self._write_snapshot(design, option, new, brief_text)
        if da.approved(design, option):  # #612: the restored version may not look like the approved screens
            da.shots_begin((record.ticket, record.seq, option, new))
            _spawn(self._retake(record, design, option, new, parse_brief_markdown(brief_text), f"restored from {version}"))
        else:
            aur.shots_if_none(self, record, option, new)
        self.studio.bus.run(record.ticket, record.seq)
        return next(v for v in self.state(number, option).versions if v.id == new)

    # -- pins ---------------------------------------------------------------------------------------

    def list_pins(self, number: int, option: str, version: str) -> list[Pin]:
        """The option's changes list (`version` only checks that the version exists: the list is the option's)."""
        design = self._design(self._record(number))
        self._version_dir(design, option, version)
        return [Pin(**p) for p in dc.items(design, option)]

    def add_pin(self, number: int, option: str, version: str, req: AddPinRequest) -> Pin:
        """Your own Request change starts `approved` (you asked for it); a chat suggestion you add starts `proposed`."""
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        self._version_dir(design, option, version)
        self._require_editable(design, option)
        if not (req.source == "chat" and not req.selector) and parse_selector(req.selector) is None:
            raise BadPin("that selector is not one the pin script writes")
        bring = self._validate_bring(design, option, req.bring_from)
        data = dc.read(design)
        chat_file = ds.chat_file(design, option, version)
        messages = self._read_chat(design, option, version)
        suggestion: dict[str, Any] | None = None
        if req.from_suggestion is not None:
            ref = req.from_suggestion
            message = next((m for m in messages if m.get("id") == ref.message and m.get("role") == "assistant"), None)
            sugg = message.get("suggestions") if message else None
            if not isinstance(sugg, list) or ref.index >= len(sugg) or not isinstance(sugg[ref.index], dict):
                raise NotFound("no such suggestion")
            suggestion = sugg[ref.index]
            if suggestion.get("added"):
                raise SuggestionAdded("that suggestion is already on the changes list")
        chat = req.source == "chat"
        pin = Pin(
            id=f"p{dc.next_number(data)}", selector=req.selector, rx=req.rx, ry=req.ry, status="proposed" if chat else "approved",
            source="chat" if chat else "you", text=project_redactor(self.project).text(req.text.strip()), created_at=now_iso(),
            bring_from=bring, version=version, screen=req.screen, state=req.state, viewport=req.viewport,
        )
        data.setdefault(option, []).append(pin.model_dump())
        dc.write(design, data)
        if suggestion is not None and chat_file is not None:
            suggestion["added"] = pin.id
            ds.write_json(chat_file, messages)
        return pin

    def answer_assumption(self, number: int, option: str, assumption_id: str, req: AssumptionAnswerRequest) -> Assumption:
        """The owner confirms an assumption of the designer, corrects it (the correction becomes an approved change that
        the next Apply sends) or takes a confirmation back (#1414)."""
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        self._check_option(option)
        data = das.read(design)
        item = next((a for a in data.get(option, []) if a.get("id") == assumption_id), None)
        if item is None:
            raise NotFound("no such assumption")
        self._require_editable(design, option)
        status = item.get("status", "open")
        if status == "corrected":
            raise PinClosed(f"{assumption_id} was corrected: its change is on the changes list")
        if req.answer == "right":
            if status != "open":
                raise PinClosed(f"{assumption_id} is already confirmed")
            item["status"], item["answered_at"] = "right", now_iso()
        elif req.answer == "reopen":
            if status != "right":
                raise PinClosed(f"{assumption_id} is not confirmed")
            item["status"], item["answered_at"] = "open", ""
        else:
            correction = " ".join(req.correction.split())
            if not correction:
                raise BadPin("say what is right instead")
            hit = da.screen_key(set(da.approved(design, option)), str(item.get("screen", ""))) if item.get("screen") else None
            if hit is not None:
                raise ScreenFrozen(f"{assumption_id} is about {hit}, which is approved: reopen the screen first")
            red = project_redactor(self.project)
            changes = dc.read(design)
            versions = self._versions(design, option)
            pin = Pin(
                id=f"p{dc.next_number(changes)}", selector="body", status="approved", source="you", created_at=now_iso(),
                text=red.text(f"The designer assumed: {item['text']} This is wrong. What is right: {correction}"),
                version=versions[-1] if versions else "", screen=str(item.get("screen", "")),
            )
            changes.setdefault(option, []).append(pin.model_dump())
            dc.write(design, changes)
            item["status"], item["correction"], item["pin"], item["answered_at"] = "corrected", red.text(correction), pin.id, now_iso()
        das.write(design, data)
        self.studio.bus.run(record.ticket, record.seq)
        return Assumption(**item)

    def patch_pin(self, number: int, option: str, version: str, pin_id: str, req: PatchPinRequest) -> Pin:
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        self._version_dir(design, option, version)
        data = dc.read(design)
        pin = next((p for p in data.get(option, []) if p.get("id") == pin_id), None)
        if pin is None:
            raise NotFound("no such pin")
        reopen = pin["status"] == "applied" and pin.get("unverified") and req.status == "approved"  # "Verify / Apply again"
        if pin["status"] in ("applied", "rejected") and not reopen:
            raise PinClosed(f"a change that is {pin['status']} cannot be changed")
        if req.status is not None and pin.get("source", "you") not in ("you", "chat", "tester"):
            raise BadPin("a review finding is decided with approve, reject or carry")
        if req.status is not None:
            pin["status"] = req.status
        if reopen:
            pin["unverified"], pin["applied_in"], pin["reason"] = False, None, ""
        if req.text is not None:
            pin["text"] = project_redactor(self.project).text(req.text.strip())
        if req.screen is not None:
            if req.screen not in dsc.known_names(design, option):
                raise BadPin(f"{req.screen or 'nothing'} is not a screen of the brief")
            if req.screen != pin.get("screen"):
                pin["screen"], pin["state"] = req.screen, ""
        dc.write(design, data)
        return Pin(**pin)

    # -- chat -----------------------------------------------------------------------------------------

    def _read_chat(self, design: Path, option: str, version: str) -> list[dict[str, Any]]:
        file = ds.chat_file(design, option, version)
        return [m for m in ds.read_json(file, []) if isinstance(m, dict)] if file is not None else []

    def get_chat(self, number: int, option: str, version: str) -> ChatState:
        design = self._design(self._record(number))
        self._version_dir(design, option, version)
        return ChatState(messages=[ChatMessage(**m) for m in self._read_chat(design, option, version)])

    def _element_shot(self, design: Path, option: str, version: str, el: ChatElement) -> Path | None:
        """The existing screenshot of the element's screen, state, viewport and theme (one that reached it), if any."""
        for shot in dc_shots.read_index(design, option, version).get("shots", []):
            if not isinstance(shot, dict) or not shot.get("reached", True):
                continue
            if (shot.get("screen"), shot.get("state", ""), shot.get("viewport"), shot.get("theme")) == (el.screen, el.state, el.viewport, el.theme):
                return ds.shot_file(design, option, version, el.viewport, el.theme, Path(str(shot.get("file", ""))).name)
        return None

    async def send_chat(
        self, number: int, option: str, version: str, text: str, bring_from: BringFrom | None = None, element: ChatElement | None = None,
    ) -> ChatState:
        """Store the person's message, then a read-only job answers about that version. At the budget cap the message is
        kept and the answer skipped (`paused`). A message about an element hands the agent the matching screenshot's path.
        The answer may carry suggestions: nothing joins the changes list until the person adds one."""
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        vdir = self._version_dir(design, option, version)
        bring = self._validate_bring(design, option, bring_from)
        if element is not None and parse_selector(element.selector) is None:
            raise BadPin("that selector is not one the pin script writes")
        file = ds.chat_file(design, option, version)
        assert file is not None
        messages = self._read_chat(design, option, version)
        message: dict[str, Any] = {"id": f"m{len(messages) + 1}", "role": "user", "text": project_redactor(self.project).text(text.strip()), "at": now_iso()}
        if bring is not None:
            message["bring_from"] = bring.model_dump()
        redact = project_redactor(self.project)
        about = ""
        shot: Path | None = None
        if element is not None:
            message["element"] = {**element.model_dump(), "text": redact.text(element.text), "label": redact.text(element.label)}
            shot = self._element_shot(design, option, version, element)
            about = (
                f"\nThe person points at this element: selector `{element.selector}`, text \"{message['element']['text']}\", label "
                f"\"{message['element']['label']}\", screen \"{element.screen}\", state \"{element.state}\", viewport {ds.viewport_prompt(element.viewport)}, "
                f"theme {element.theme}."
            )
            if shot is not None:
                about += f" Read this screenshot of it first: {shot.resolve()}"
        messages.append(message)
        ds.write_json(file, messages)
        convo = "\n".join(f"{'Person' if m['role'] == 'user' else 'You'}: {m['text']}" for m in messages[-12:])
        prompt = "\n".join([
            CHAT_HEADER, "",
            f"The person is looking at option {option}, version {version} of a demo. Your working folder is that version's files. "
            "Answer briefly and concretely about this demo. Do not change files: changes are made when the person presses "
            "\"Apply changes\". Put your answer in `answer`. Only when the person asks for a change or you see one that is called for, "
            "also list it in `suggestions` (at most 5): each one sentence with the screen and state it is about, and a selector "
            f"when it is about one element. Otherwise leave `suggestions` empty.{about}", "", "## Conversation", "", convo,
        ])
        turns, timeout, cap = CHAT_LIMITS
        try:
            job, jdir = self.studio.begin_job(
                number, kind="chat", prompt=prompt, system_prompt="", model=CHAT_MODEL, max_budget_usd=cap, option=option, version=version,
            )
        except StudioBudgetExceeded:
            return ChatState(messages=[ChatMessage(**m) for m in messages], paused=True)
        key = (record.ticket, record.seq, job.id)
        _ACTIVE.add(key)
        try:
            done, result = await self.studio.execute_job(
                number, record.seq, job, jdir, role="researcher", agent_file=None, cwd=vdir, tools=list(READ_ONLY_TOOLS),
                system_prompt="", prompt=prompt, max_turns=turns, timeout_s=timeout, effort="low", output_schema=CHAT_SCHEMA,
                read_dirs=[shot.parent] if shot is not None else None,
            )
        finally:
            _ACTIVE.discard(key)
        answer, suggestions = _chat_reply(result if done.status == "succeeded" else None)
        reply = redact.text(answer) or f"I could not answer: {done.error or 'the job failed'}"
        messages = self._read_chat(design, option, version)  # fresh: an apply may have marked messages meanwhile
        reply_msg: dict[str, Any] = {"id": f"m{len(messages) + 1}", "role": "assistant", "text": reply[:8000], "at": now_iso()}
        checked = [
            {**s, "text": redact.text(s["text"])[:1000]} for s in suggestions
            if s["text"] and (not s.get("selector") or parse_selector(s["selector"]) is not None)
        ][:5]
        if checked:
            reply_msg["suggestions"] = checked
        messages.append(reply_msg)
        ds.write_json(file, messages)
        return ChatState(messages=[ChatMessage(**m) for m in messages])


CHAT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"}, "screen": {"type": "string"}, "state": {"type": "string"}, "selector": {"type": "string"},
                },
                "required": ["text", "screen", "state"],
            },
        },
    },
    "required": ["answer"],
}


def _chat_reply(result: Any) -> tuple[str, list[dict[str, Any]]]:
    """(answer, suggestions) of a chat job: the structured result, or the plain text when there is none."""
    if result is None:
        return "", []
    data = getattr(result, "structured", None)
    if not isinstance(data, dict) or not isinstance(data.get("answer"), str):
        return (result.text or "").strip(), []
    out: list[dict[str, Any]] = []
    for item in data.get("suggestions") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            sel = item.get("selector")
            out.append({
                "text": item["text"].strip(), "screen": str(item.get("screen") or "")[:200], "state": str(item.get("state") or "")[:200],
                "selector": sel if isinstance(sel, str) and sel.strip() else None, "added": None,
            })
    return data["answer"].strip(), out


def _current(plan: dict[str, Any]) -> dict[str, Any] | None:
    return plan["rounds"][-1] if plan["rounds"] else None


def _planned(plan: dict[str, Any], option: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(round, option entry) of the latest round that holds the option."""
    for r in reversed(plan["rounds"]):
        for o in r["options"]:
            if o["id"] == option:
                return r, o
    return None


def _bring_note(item: dict[str, Any], refs: dict[str, str]) -> str:
    src = item.get("bring_from")
    if not isinstance(src, dict) or str(src.get("option")) not in refs:
        return ""
    o = str(src["option"])
    return f" · bring over an idea from option {o} ({refs[o]}): a copy of its files is in `_ref/{o}/` (read only)"


def _first_line(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:300]
