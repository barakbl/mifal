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
import hashlib
import json
import logging
import os
import shutil
from collections.abc import Coroutine
from importlib import resources
from pathlib import Path
from typing import Any

from .agents import load_agent_meta, parse_frontmatter, strip_frontmatter
from .config import Project
from .design_brief import parse_brief_markdown
from .design_profile import DEMO_CSS, DesignProfileStore
from .design_schemas import collect_schemas
from .design_selector import parse_selector, selector_matches
from .runtime import design_state as ds
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.runindex import now_iso
from .schemas import (
    AddPinRequest, ApplyRequest, ChatMessage, ChatState, DesignOptionState, DesignVersion, PatchPinRequest, Pin,
    RunRecord, StudioJob,
)
from .studio import (
    Studio, StudioBudgetExceeded, StudioError, _parked_step,
)

log = logging.getLogger("mifal.design_build")

#: this ticket builds one option; the id stays generic for the ones that come later
BUILDABLE_OPTIONS = ("a",)
BUILD_HEADER = "# Design build"
CHANGE_HEADER = "# Design change request"
CHAT_HEADER = "# Design chat"
APPLY_MODEL = "claude-sonnet-5-5"
CHAT_MODEL = "claude-sonnet-5-5"
DESIGNER_FILE = "agent-designer.md"
DEFAULT_DESIGNER_MODEL = "claude-opus-5-5"
#: the demo agent edits files in its folder and never runs commands
DESIGNER_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep"]
#: (max turns, timeout s, cost cap USD)
BUILD_LIMITS = (40, 1200, 5.0)
APPLY_LIMITS = (30, 900, 2.0)
CHAT_LIMITS = (4, 120, 0.3)
JOB_KINDS = ("build", "apply")
_DIFF_LINES = 200

APPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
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


class PinClosed(DesignError):
    reason = "pin_closed"


async def drain() -> None:
    """Wait for the background jobs of this process (tests; a clean shutdown)."""
    while _TASKS:
        await asyncio.gather(*list(_TASKS), return_exceptions=True)


def _spawn(coro: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def _vnum(version: str) -> int:
    return int(version[1:])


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
            if j.status == "running" and j.option is not None and (record.ticket, record.seq, j.id) not in _ACTIVE
        ]
        for job in stale:
            self.studio.fail_job(int(record.ticket), record.seq, job.id, "interrupted: mifal stopped while the job ran")
        return self.studio.index.load(record.ticket, record.seq) if stale else record

    def _running(self, record: RunRecord, option: str) -> StudioJob | None:
        return next(
            (j for j in record.studio_jobs if j.option == option and j.kind in JOB_KINDS and j.status == "running"), None,
        )

    def _last_failed(self, record: RunRecord, option: str) -> StudioJob | None:
        last = next((j for j in reversed(record.studio_jobs) if j.option == option and j.kind in JOB_KINDS), None)
        return last if last is not None and last.status == "failed" else None

    # -- state -------------------------------------------------------------------------------------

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
                warnings=[str(w) for w in m.get("warnings", [])], created_at=str(m.get("created_at", "")),
            ))
        changed = False
        pending = 0
        if versions:
            changed = self._brief_diff(design, option, versions[-1], approved_only=True) != ""
            pending = len(self._pending_messages(design, option, versions[-1]))
        return DesignOptionState(
            id=option, versions=out, building=self._running(record, option), failed=self._last_failed(record, option),
            brief_changed=changed, pending_messages=pending,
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

    # -- design profile and fake data ---------------------------------------------------------------------

    def _stage_css(self, stage: Path) -> None:
        """The profile's CSS goes into the working folder as `design-profile.css` (a change request gets the refreshed one)."""
        stage.mkdir(parents=True, exist_ok=True)
        (stage / DEMO_CSS).write_text(DesignProfileStore(self.project).css_text(), encoding="utf-8")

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
        if schemas.text:
            lines += [
                "Types and schemas found in the repo that match the brief's data section"
                f"{' (more exist: only the closest are shown)' if schemas.truncated else ''}:", "", schemas.text, "",
            ]
        else:
            lines += ["No matching types were found: look for them in the repo with Grep and Read before inventing a shape.", ""]
        return lines, ([store.shots_dir] if shots else []), str(meta.get("fingerprint", ""))

    # -- build ----------------------------------------------------------------------------------------

    def build(self, number: int, option: str) -> StudioJob:
        """Start the build of the first version. Returns the running job; the demo appears when it ends."""
        if option not in BUILDABLE_OPTIONS:
            raise NotFound("this option cannot be built")
        record = self._sweep(self._record(number))
        _parked_step(record)
        design = self._design(record)
        brief = self.studio._brief_state(record)
        if not brief.has_ui:
            raise NoUi("the brief says this feature has no UI: there is nothing to build")
        if not brief.approved:
            raise BriefNotApproved("approve the brief before building a demo")
        if self._running(record, option) is not None:
            raise OptionBusy("a job is already running for this option")
        if self._versions(design, option):
            raise AlreadyBuilt("this option is already built: ask for changes instead")
        file, body, model, tools = self._designer()
        version = "v1"
        context, read_dirs, fingerprint = self._design_context(brief.markdown)
        prompt = "\n".join([
            BUILD_HEADER, "",
            f"Option {option}, version {version}. Your working folder holds only `{DEMO_CSS}`: write the whole demo there "
            "(`index.html` is the entry point).", "",
            "## Brief (approved)", "", brief.markdown.strip(), "",
            *context,
            "## Rules", "",
            "- Standalone HTML/CSS/JS; scripts in .js files only (no inline scripts); no network.",
            "- Every screen and every state in the brief is reachable, through a small state switcher; mark them with "
            "`data-screen=\"<name>\"` and `data-state=\"<name>\"`.",
            "- The demo reads `location.hash` (`#screen=<name>&state=<name>`, names lower-cased with every run of other "
            "characters turned into `-`) to show that screen and state at once, and follows `prefers-color-scheme`: "
            "mifal takes its screenshots through those links.",
            "- Fake data in `data.js`, shaped as above. Use the design kit from `/api/design-kit/kit.js` and `/api/design-kit/icons.js`.",
        ])
        turns, timeout, cap = BUILD_LIMITS
        job, jdir = self.studio.begin_job(
            number, kind="build", prompt=prompt, system_prompt=body, model=model, max_budget_usd=cap, option=option, version=version,
        )
        _ACTIVE.add((record.ticket, record.seq, job.id))
        stage = ds.staging_dir(design, option, job.id)
        stage.mkdir(parents=True, exist_ok=True)
        self._stage_css(stage)
        text = brief.markdown

        def finish(done: StudioJob, result: Any) -> None:
            self._finalize(number, option, version, stage, done, kind="build", from_version=None, brief_text=text, summary=_first_line(result.text if result else ""), profile=fingerprint)

        _spawn(self._job_task(
            number, record, job, jdir, stage, file, body, prompt, tools, turns, timeout, None, finish, read_dirs,
        ))
        return job

    # -- apply ------------------------------------------------------------------------------------

    def _open_pins(self, design: Path, option: str, version: str) -> list[dict[str, Any]]:
        pins = ds.read_json(design / ds.PINS_JSON, {}).get(option, {}).get(version, [])
        return [p for p in pins if isinstance(p, dict) and p.get("status") == "open"]

    def _pending_messages(self, design: Path, option: str, version: str) -> list[dict[str, Any]]:
        return [m for m in self._read_chat(design, option, version) if m.get("role") == "user" and not m.get("applied_in")]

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
        """Turn the open pins, the unapplied chat messages and a brief edit into one change request: a new version."""
        record = self._sweep(self._record(number))
        _parked_step(record)
        design = self._design(record)
        self._check_option(option)
        versions = self._versions(design, option)
        if not versions:
            raise NotFound("nothing is built yet")
        latest = versions[-1]
        if req.version != latest:
            raise NotLatest(f"the latest version is {latest}: reload the page")
        if self._running(record, option) is not None:
            raise OptionBusy("a job is already running for this option")
        pins = self._open_pins(design, option, latest)
        messages = self._pending_messages(design, option, latest)
        diff = self._brief_diff(design, option, latest, approved_only=True)
        note = req.note.strip()
        if not (pins or messages or diff or note):
            raise NothingToApply("there are no open pins, chat messages or brief changes to apply")
        red = project_redactor(self.project)
        version = ds.next_version(design, option)
        lines = [
            CHANGE_HEADER, "",
            f"Option {option}: change {latest} into {version}. Your working folder is a copy of {latest}: edit it in place. "
            "Change only what is asked below and keep everything else as it is.", "",
        ]
        if pins:
            lines += ["## Open pins", "", "Each pin is a comment on one spot of the demo (selector and position inside that element).", ""]
            for p in pins:
                lines.append(
                    f"- id: {p['id']} · selector: `{p['selector']}` · at {round(float(p['rx']) * 100)}% / {round(float(p['ry']) * 100)}%"
                    f" · comment: {json.dumps(red.text(str(p.get('text', ''))), ensure_ascii=False)}"
                    + (f" · suggested fix: {json.dumps(red.text(str(p['fix'])), ensure_ascii=False)}" if p.get("fix") else "")
                )
            lines.append("")
        if messages:
            lines += ["## Chat messages", ""] + [f"- {json.dumps(red.text(str(m['text'])), ensure_ascii=False)}" for m in messages] + [""]
        if note:
            lines += ["## Note", "", red.text(note), ""]
        if diff:
            lines += ["## Brief changes", "", "The approved brief changed since this version was made:", "", "```diff", diff, "```", ""]
        context, read_dirs, fingerprint = self._design_context(self._brief_text(design))
        lines += [
            *context,
            f"Your folder has the current `{DEMO_CSS}` of the repo's design profile: keep using its tokens, and use the "
            "fake-data rules above for any data you add or change.", "",
            "## Answer", "",
            "Reply with the structured result: a short `summary` of what you changed and, for every pin id above, "
            "`outcome` applied (you did it) or skipped (you did not, with the `reason`).",
        ]
        prompt = "\n".join(lines)
        file, body, _, tools = self._designer()
        turns, timeout, cap = APPLY_LIMITS
        job, jdir = self.studio.begin_job(
            number, kind="apply", prompt=prompt, system_prompt=body, model=APPLY_MODEL, max_budget_usd=cap, option=option, version=version,
        )
        _ACTIVE.add((record.ticket, record.seq, job.id))
        stage = ds.staging_dir(design, option, job.id)
        ds.copy_tree(self._version_dir(design, option, latest), stage)
        self._stage_css(stage)
        # An unapproved brief edit was not sent to the agent: keep the old snapshot so re-approving still offers its diff.
        snap = ds.brief_snapshot_file(design, option, latest)
        text = snap.read_text(encoding="utf-8") if not diff and snap is not None and snap.is_file() else self._brief_text(design)
        pin_ids = [p["id"] for p in pins]

        def finish(done: StudioJob, result: Any) -> None:
            structured = result.structured if result is not None and isinstance(result.structured, dict) else {}
            outcomes = {
                str(o.get("id")): (str(o.get("outcome")), str(o.get("reason") or ""))
                for o in structured.get("pins", []) if isinstance(o, dict)
            }
            summary = str(structured.get("summary") or _first_line(result.text if result else ""))
            self._finalize(
                number, option, version, stage, done, kind="apply", from_version=latest, brief_text=text, summary=summary,
                outcomes=outcomes, pin_ids=pin_ids, message_ids=[m["id"] for m in messages], profile=fingerprint,
            )

        _spawn(self._job_task(
            number, record, job, jdir, stage, file, body, prompt, tools, turns, timeout, APPLY_SCHEMA, finish, read_dirs,
        ))
        return job

    async def _job_task(
        self, number: int, record: RunRecord, job: StudioJob, jdir: Path, stage: Path, file: str | None, body: str,
        prompt: str, tools: list[str], turns: int, timeout: int, schema: dict[str, Any] | None, finish: Any,
        read_dirs: list[Path] | None = None,
    ) -> None:
        key = (record.ticket, record.seq, job.id)
        try:
            try:
                done, result = await self.studio.execute_job(
                    number, record.seq, job, jdir, role="coder", agent_file=file, cwd=stage, tools=tools,
                    system_prompt=body, prompt=prompt, max_turns=turns, timeout_s=timeout, effort=None, output_schema=schema,
                    read_dirs=read_dirs or (),
                )
            except Exception:  # noqa: BLE001 - the job entry already says failed (execute_job finished it); keep the trace
                log.exception("design: job %s of #%s failed", job.id, number)
                return
            if done.status != "succeeded":
                return
            try:
                reason = ds.validate_demo(stage)
                if reason is None:
                    finish(done, result)
                else:
                    self.studio.fail_job(number, record.seq, job.id, f"the demo was not accepted: {reason}")
            except Exception as exc:  # noqa: BLE001 - never leave a job `succeeded` without a version
                log.exception("design: job %s of #%s could not be finished", job.id, number)
                self.studio.fail_job(number, record.seq, job.id, f"{type(exc).__name__}: {exc}")
        finally:
            shutil.rmtree(stage, ignore_errors=True)
            _ACTIVE.discard(key)

    # -- a finished job becomes a version --------------------------------------------------------------

    def _finalize(
        self, number: int, option: str, version: str, stage: Path, job: StudioJob, *, kind: str, from_version: str | None,
        brief_text: str, summary: str, outcomes: dict[str, tuple[str, str]] | None = None,
        pin_ids: list[str] | None = None, message_ids: list[str] | None = None, profile: str = "",
    ) -> None:
        record = self._record(number)
        _parked_step(record)  # a closed design keeps no new version
        design = self._design(record)
        target = ds.version_dir(design, option, version)
        if target is None or target.exists():
            raise DesignError(f"{option}/{version} already exists")
        os.replace(stage, target)
        brief = parse_brief_markdown(brief_text)
        screens, states = ds.marked_names(target)
        warnings: list[str] = []
        for s in brief.screens:
            if s.name.lower().strip() not in screens:
                warnings.append(f"Screen “{s.name}” is not marked in the demo")
            warnings += [
                f"State “{st}” of “{s.name}” is not marked in the demo" for st in s.states if st.lower().strip() not in states
            ]
        self._write_meta(design, option, version, {
            "kind": kind, "from": from_version, "job": job.id, "cost_usd": job.cost_usd, "summary": summary[:2000],
            "warnings": warnings[:50], "brief_sha": _sha(brief_text), "created_at": now_iso(),
            "profile_fingerprint": profile,
        })
        self._write_snapshot(design, option, version, brief_text)
        if from_version is not None:
            self._carry_pins(design, option, from_version, version, target, outcomes or {}, set(pin_ids or []))
            self._mark_messages(design, option, from_version, version, set(message_ids or []))
        self.studio.bus.run(record.ticket, record.seq)

    def _write_meta(self, design: Path, option: str, version: str, meta: dict[str, Any]) -> None:
        data = self._meta(design)
        data.setdefault(option, {})[version] = meta
        ds.write_json(design / ds.VERSIONS_JSON, data)

    def _write_snapshot(self, design: Path, option: str, version: str, text: str) -> None:
        snap = ds.brief_snapshot_file(design, option, version)
        if snap is not None:
            snap.parent.mkdir(parents=True, exist_ok=True)
            snap.write_text(text, encoding="utf-8")

    def _carry_pins(
        self, design: Path, option: str, old: str, new: str, target: Path, outcomes: dict[str, tuple[str, str]],
        sent: set[str],
    ) -> None:
        """Pins that were sent: applied by the agent → `applied`; skipped and the target is still there → copied to the
        new version (still open); the target is gone → `lost` with the reason."""
        data = ds.read_json(design / ds.PINS_JSON, {})
        mine = data.setdefault(option, {})
        old_pins = mine.get(old, [])
        htmls = [p.read_text(encoding="utf-8", errors="replace") for p in sorted(target.rglob("*.html"))]
        next_n = _next_pin_number(data)
        carried: list[dict[str, Any]] = []
        for pin in old_pins:
            if pin.get("status") != "open" or pin.get("id") not in sent:
                continue
            outcome, reason = outcomes.get(pin["id"], ("skipped", ""))
            if outcome == "applied":
                pin["status"], pin["reason"] = "applied", reason or f"applied in {new}"
            elif any(selector_matches(h, str(pin["selector"])) for h in htmls):
                carried.append({**pin, "id": f"p{next_n}", "status": "open", "reason": "", "carried_from": f"{old}/{pin['id']}"})
                next_n += 1
            else:
                pin["status"], pin["reason"] = "lost", f"the target no longer exists in {new}"
        mine[new] = carried
        ds.write_json(design / ds.PINS_JSON, data)

    def _mark_messages(self, design: Path, option: str, old: str, new: str, ids: set[str]) -> None:
        file = ds.chat_file(design, option, old)
        if file is None:
            return
        messages = self._read_chat(design, option, old)
        for m in messages:
            if m.get("id") in ids:
                m["applied_in"] = new
        ds.write_json(file, messages)

    # -- restore -----------------------------------------------------------------------------------

    def restore(self, number: int, option: str, version: str) -> DesignVersion:
        """Copy an old version as the newest one (the old one stays). No agent, no cost."""
        record = self._sweep(self._record(number))
        _parked_step(record)
        design = self._design(record)
        self._check_option(option)
        source = self._version_dir(design, option, version)
        if self._running(record, option) is not None:
            raise OptionBusy("a job is already running for this option")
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
        src_meta = self._meta(design).get(option, {}).get(version, {})
        snap = ds.brief_snapshot_file(design, option, version)
        brief_text = snap.read_text(encoding="utf-8") if snap is not None and snap.is_file() else self._brief_text(design)
        self._write_meta(design, option, new, {
            "kind": "restore", "from": version, "job": None, "cost_usd": 0.0, "summary": f"Restored from {version}",
            "warnings": src_meta.get("warnings", []), "brief_sha": _sha(brief_text), "created_at": now_iso(),
        })
        self._write_snapshot(design, option, new, brief_text)
        data = ds.read_json(design / ds.PINS_JSON, {})
        data.setdefault(option, {}).setdefault(new, [])
        ds.write_json(design / ds.PINS_JSON, data)
        self.studio.bus.run(record.ticket, record.seq)
        return next(v for v in self.state(number, option).versions if v.id == new)

    # -- pins ---------------------------------------------------------------------------------------

    def list_pins(self, number: int, option: str, version: str) -> list[Pin]:
        design = self._design(self._record(number))
        self._version_dir(design, option, version)
        return [Pin(**p) for p in ds.read_json(design / ds.PINS_JSON, {}).get(option, {}).get(version, [])]

    def add_pin(self, number: int, option: str, version: str, req: AddPinRequest) -> Pin:
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        self._version_dir(design, option, version)
        if parse_selector(req.selector) is None:
            raise BadPin("that selector is not one the pin script writes")
        data = ds.read_json(design / ds.PINS_JSON, {})
        pin = Pin(
            id=f"p{_next_pin_number(data)}", selector=req.selector, rx=req.rx, ry=req.ry,
            text=project_redactor(self.project).text(req.text.strip()), created_at=now_iso(),
        )
        data.setdefault(option, {}).setdefault(version, []).append(pin.model_dump())
        ds.write_json(design / ds.PINS_JSON, data)
        return pin

    def patch_pin(self, number: int, option: str, version: str, pin_id: str, req: PatchPinRequest) -> Pin:
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        self._version_dir(design, option, version)
        data = ds.read_json(design / ds.PINS_JSON, {})
        pin = next((p for p in data.get(option, {}).get(version, []) if p.get("id") == pin_id), None)
        if pin is None:
            raise NotFound("no such pin")
        if pin["status"] in ("applied", "lost", "dismissed"):
            raise PinClosed(f"a pin that is {pin['status']} cannot be changed")
        if req.status is not None and pin.get("source", "user") != "user":
            raise BadPin("a review finding is decided with accept or dismiss")
        if req.status is not None:
            pin["status"] = req.status
        if req.text is not None:
            pin["text"] = project_redactor(self.project).text(req.text.strip())
        ds.write_json(design / ds.PINS_JSON, data)
        return Pin(**pin)

    # -- chat -----------------------------------------------------------------------------------------

    def _read_chat(self, design: Path, option: str, version: str) -> list[dict[str, Any]]:
        file = ds.chat_file(design, option, version)
        return [m for m in ds.read_json(file, []) if isinstance(m, dict)] if file is not None else []

    def get_chat(self, number: int, option: str, version: str) -> ChatState:
        design = self._design(self._record(number))
        self._version_dir(design, option, version)
        return ChatState(messages=[ChatMessage(**m) for m in self._read_chat(design, option, version)])

    async def send_chat(self, number: int, option: str, version: str, text: str) -> ChatState:
        """Store the person's message, then a read-only job answers about that version. At the budget cap the message is
        kept and the answer skipped (`paused`)."""
        record = self._record(number)
        _parked_step(record)
        design = self._design(record)
        vdir = self._version_dir(design, option, version)
        file = ds.chat_file(design, option, version)
        assert file is not None
        messages = self._read_chat(design, option, version)
        messages.append({"id": f"m{len(messages) + 1}", "role": "user", "text": project_redactor(self.project).text(text.strip()), "at": now_iso()})
        ds.write_json(file, messages)
        convo = "\n".join(f"{'Person' if m['role'] == 'user' else 'You'}: {m['text']}" for m in messages[-12:])
        prompt = "\n".join([
            CHAT_HEADER, "",
            f"The person is looking at option {option}, version {version} of a demo. Your working folder is that version's files. "
            "Answer briefly and concretely about this demo. Do not change files: changes are made when the person presses "
            "\"Apply changes\".", "", "## Conversation", "", convo,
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
                system_prompt="", prompt=prompt, max_turns=turns, timeout_s=timeout, effort="low",
            )
        finally:
            _ACTIVE.discard(key)
        reply = (result.text if result is not None else "").strip() if done.status == "succeeded" else ""
        reply = project_redactor(self.project).text(reply) or f"I could not answer: {done.error or 'the job failed'}"
        messages = self._read_chat(design, option, version)  # fresh: an apply may have marked messages meanwhile
        messages.append({"id": f"m{len(messages) + 1}", "role": "assistant", "text": reply[:8000], "at": now_iso()})
        ds.write_json(file, messages)
        return ChatState(messages=[ChatMessage(**m) for m in messages])


def _next_pin_number(data: dict[str, Any]) -> int:
    top = 0
    for versions in data.values():
        for pins in versions.values():
            for p in pins:
                pid = str(p.get("id", ""))
                if pid[1:].isdigit():
                    top = max(top, int(pid[1:]))
    return top + 1


def _first_line(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:300]
