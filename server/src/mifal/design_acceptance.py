"""Design acceptance (docs/workflows.md, "Design acceptance"): the check of a design umbrella's *result* before it closes.

Each ticket of a design is checked against its own ticket; the clicks between the screens and the look of the whole fall
between them (issue #533: umbrella #506 closed with a wizard nobody could reach). When the last sub-ticket of a design
umbrella is closed, `runtime/umbrella.py::_maybe_close` calls `decide` instead of closing:

    tests     the repo's own e2e specs that write to `MIFAL_SPEC_SHOTS_DIR` run in the worktree, on ports and in a home of
              their own (`design_spec_run.py`: nothing of the running mifal reaches them); their shots are paired with the
              design's. A repo that sets `acceptance_command` and `acceptance_url` is also walked: every transition of
              `docs/design/<ref>/flows.json` is tried in the app (`WALKER`; tests swap it). Flows nobody walked are
              listed as not walked
    review    a vision reviewer compares each pair (groups of at most 40 images) and answers with findings,
              `blocking` | `should_fix` | `nice_to_have` (`REVIEWER`); a design screen without a built shot is `should_fix`,
              a failed spec file `blocking`
    pass      every walked flow reached and no blocking finding: the umbrella closes, its comment links the screenshots
    fail      one fix ticket (broken flows, blocking findings, both screenshots) is claimed for the umbrella's board and
              added as a sub-issue; the umbrella stays open, and when that ticket closes the check runs again

The design and the app are read from `origin/<base>` on GitHub, never from the working copy (issue #1058): the base branch
is fetched, the design folder is found on that commit with `git ls-tree`, and the walk, the shots and the review run in a
throwaway worktree at it, removed afterwards.

A check that could not run is `unavailable` with its reason and output tail, and one Inbox item (`attention.py`). `recheck`
runs it again on an open or a closed umbrella. The state lives in the setting `design_acceptance:<umbrella>`. The owner can accept the umbrella as it is, with a reason."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlmodel import Session

from .models import SONNET as _M_SONNET
from .db import IssueRow, SettingRow
from .design_brief import parse_brief_markdown
from .design_flows import FLOWS_JSON, flow_title
from .design_layout_checks import SIZES as LAYOUT_CHECK_SIZES, Collector, check_page, describe as describe_check
from .design_shots import PAGE_TIMEOUT_MS, ChromiumMissing, ShotItem, launched_browser, plan_shots
from .runtime.design_wiring import load_map
from .runtime import design_state as ds
from .runtime.runindex import append_event
from .runtime import leftovers, proc_group, spec_review, temp_folders, wall, wall_scope
from . import design_spec_run, tree_env
from .schemas.studio import Flow
from .workflows import claim_label

if TYPE_CHECKING:
    from .runtime.engine import Runtime
    from .runtime.ports import GhSubIssue, GitHub

#: all layout checks of one walk together (seconds); the walk's own deadline is `acceptance_timeout_s`
LAYOUT_CHECKS_BUDGET_S = 120.0

log = logging.getLogger("mifal.design_acceptance")

ACCEPTANCE_MARKER = "<!-- mifal:design-acceptance -->"
FIX_TITLE = "Fix design acceptance of #{n}"
SEVERITIES = ("blocking", "should_fix", "nice_to_have")
#: a check that failed on its own (not a verdict) is tried again on a later sync this many times
MAX_ERRORS = 3
REVIEW_MODEL = _M_SONNET
REVIEW_TURNS = 40
MAX_FINDINGS = 30
#: layout findings of the built app (#1377) come after the model's findings, with a cap of their own
MAX_LAYOUT_FINDINGS = 15
APP_START_TIMEOUT_S = 90.0
#: seconds the app gets to end after SIGTERM before its process group is killed
TEARDOWN_GRACE_S = 10.0

# states
RUNNING, FAILED, PASSED, ACCEPTED, UNAVAILABLE, ERROR, EXHAUSTED, BLOCKED = (
    "running", "failed", "passed", "accepted", "unavailable", "error", "exhausted", "blocked",
)
CLOSEABLE = frozenset({PASSED, ACCEPTED, UNAVAILABLE})
#: PASSED / UNAVAILABLE belong to the sub-tickets they were made for: a changed set of them is checked again
SIGNED = frozenset({PASSED, UNAVAILABLE})
#: images of a design and of its built shots one reviewer call gets at most (`spec_review.MAX_IMAGES`: 20 pairs)
GROUP_MAX = spec_review.MAX_IMAGES


@dataclass
class FlowResult:
    flow_id: str
    title: str
    reached: bool
    note: str = ""


@dataclass
class Finding:
    severity: str
    screen: str
    state: str
    text: str
    shot_app: str = ""
    shot_design: str = ""


@dataclass
class Walk:
    """What the walker saw. `unavailable` = no app to start or no browser: the check cannot be made."""

    status: str = "ok"  # ok | unavailable
    note: str = ""
    #: the last lines of what the app's start printed, for the comment
    tail: str = ""
    flows: list[FlowResult] = field(default_factory=list)
    #: `{screen, state, viewport, theme, file, reached}`; `file` is relative to the walk's folder
    shots: list[dict[str, Any]] = field(default_factory=list)
    #: `off-center` / `overlap` / `popup-outside` findings of the built app (#1377): `{rule, screen, state, size, element, detail}`
    checks: list[dict[str, str]] = field(default_factory=list)


@dataclass
class Ctx:
    flows: list[Flow]
    items: list[ShotItem]
    out: Path
    design: Path
    command: str
    url: str
    cwd: Path


Walker = Callable[[Ctx], Awaitable[Walk]]
#: (runtime, pairs, design folder, folder of the app's shots, max cost) -> findings. A pair is `{screen, state, viewport,
#: theme, app: Path, design: Path, file}`; `file` is the app's file relative to the shots folder. One call: at most `GROUP_MAX` images.
Reviewer = Callable[["Runtime", list[dict[str, Any]], Path, Path, float], Awaitable[list[Finding]]]
WALKER: Walker | None = None
REVIEWER: Reviewer | None = None
#: the time limit of the walk; tests swap it for a function that times out at once (no real clock)
WAIT_FOR = asyncio.wait_for
#: (repo root, umbrella) of the checks running in this process; a `running` state outside it is the leftover of a restart
_ACTIVE: set[tuple[str, int]] = set()


# -- the design of an umbrella -----------------------------------------------------------------------------------

SCREENSHOTS_INDEX = Path("screenshots") / "index.json"
_MARKER_RE = re.compile(r"^Design: #(\d+)\s*$", re.M)
NOT_CHECKED_MARKER = "<!-- mifal:design-acceptance-skipped -->"


def design_number_of(body: str) -> int | None:
    """N for an umbrella whose body says `Design: #N`; None for any other body."""
    m = _MARKER_RE.search(body or "")
    return int(m.group(1)) if m else None


@dataclass
class DesignSource:
    """What a check reads: `origin/<base>` at `sha` (None when it could not be read, `error` says why) and the design
    folder found on it (None when there is none)."""

    base: str
    sha: str | None = None
    ref: str | None = None
    error: str = ""

    @property
    def where(self) -> str:
        return f"origin/{self.base}" + (f" at {self.sha[:8]}" if self.sha else "")


def design_ref_on(git: Any, sha: str, number: int) -> str | None:
    """`12-saved-filters` for the first `docs/design/12-*` folder at `sha` with `flows.json` or `screenshots/index.json`
    (a one-screen design has no flows, but its states are still compared); None when there is none."""
    wanted = {FLOWS_JSON, SCREENSHOTS_INDEX.as_posix()}
    found: set[str] = set()
    prefix = f"docs/design/{number}-"
    for path in git.list_files(sha, "docs/design"):
        if not path.startswith(prefix):
            continue
        folder, _, rest = path[len("docs/design/"):].partition("/")
        if rest in wanted:
            found.add(folder)
    return sorted(found)[0] if found else None


async def resolve_source(rt: Runtime, body: str) -> DesignSource | None:
    """Fetch the base branch and find the design of a `Design: #N` umbrella on `origin/<base>`; None for any other umbrella
    (it closes as before). The working copy is not read. A failed fetch is logged and the local `origin/<base>` is used."""
    from .settings import load_settings

    number = design_number_of(body)
    if number is None:
        return None
    git = rt.ports.git
    base = load_settings(rt.project).base_branch
    if base is None:
        gh = rt.ports.github
        try:
            base = (await asyncio.to_thread(gh.repo)).default_branch if gh is not None else "main"
        except Exception:  # noqa: BLE001 - the default name is the fallback
            log.warning("could not read the default branch; using main", exc_info=True)
            base = "main"
    source = DesignSource(base)
    if git is None:
        source.error = "no git"
        return source
    try:
        async with rt.git("design acceptance"):
            try:
                await asyncio.to_thread(git.fetch, base)
            except Exception:  # noqa: BLE001 - not fatal: origin/<base> may be there from an earlier fetch
                log.warning("could not fetch %s for the design acceptance of #%s", base, number, exc_info=True)
            source.sha = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
            source.ref = await asyncio.to_thread(design_ref_on, git, source.sha, number)
    except Exception as exc:  # noqa: BLE001 - unreadable: the umbrella is not checked, and the comment says why
        source.error = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("could not read origin/%s for the design acceptance of #%s", base, number, exc_info=True)
    return source


def unchecked_reason(source: DesignSource | None, body: str, enabled: bool) -> str | None:
    """Why a `Design: #N` umbrella is not checked, or None when it is checked (or is no design umbrella)."""
    number = design_number_of(body)
    if number is None:
        return None
    if not enabled:
        return "design acceptance is off in the settings"
    if source is not None and source.ref is None:
        if source.sha is None:
            return f"could not read `origin/{source.base}` ({source.error or 'unknown error'})"
        return f"there is no `docs/design/{number}-*` folder with screenshots or flows on {source.where}"
    return None


async def _say_not_checked(rt: Runtime, gh: GitHub, number: int, reason: str) -> None:
    """One comment on the umbrella saying why it closes unchecked (a failure is logged: it never blocks the close)."""
    try:
        detail = await asyncio.to_thread(gh.get_issue, number)
        if any(NOT_CHECKED_MARKER in (getattr(c, "body", c) or "") for c in (detail.comments or [])):
            return
        await asyncio.to_thread(
            gh.create_comment, number,
            f"{NOT_CHECKED_MARKER}\nThe design of this umbrella was not checked against the result: {reason}. It closes without it.",
        )
    except Exception:  # noqa: BLE001 - a courtesy
        log.warning("could not comment that umbrella #%s was not checked", number, exc_info=True)


def _key(number: int) -> str:
    return f"design_acceptance:{number}"


def state(rt: Runtime, number: int) -> dict[str, Any] | None:
    with Session(rt.engine) as s:
        row = s.get(SettingRow, _key(number))
        if row is None:
            return None
        try:
            data = json.loads(row.value_json)
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def _save(rt: Runtime, number: int, data: dict[str, Any]) -> None:
    with Session(rt.engine) as s:
        s.merge(SettingRow(key=_key(number), value_json=json.dumps(data)))
        s.commit()


SHOT_SUFFIXES = (".png", ".jpg", ".webp")
MAX_SHOT_FILES = 80


def screenshot_dir(rt: Runtime, number: int) -> Path | None:
    """The folder of the last round's screenshots (derived from the round, never from the stored text)."""
    data = state(rt, number)
    round_no = data.get("round") if data else None
    if not isinstance(round_no, int) or isinstance(round_no, bool):
        return None
    return _out_dir(rt, number, round_no).resolve()


def screenshot_files(rt: Runtime, number: int) -> list[str]:
    """The screenshots of the last round, as paths under its folder (png and jpg only, a bounded list)."""
    base = screenshot_dir(rt, number)
    if base is None or not base.is_dir():
        return []
    found = (p for p in sorted(base.rglob("*")) if p.suffix in SHOT_SUFFIXES and p.is_file() and p.resolve().is_relative_to(base))
    return [p.relative_to(base).as_posix() for _, p in zip(range(MAX_SHOT_FILES), found)]


def screenshot_path(rt: Runtime, number: int, name: str) -> Path | None:
    """One screenshot file of the last round, or None for anything outside its folder (or not a png / jpg)."""
    base = screenshot_dir(rt, number)
    if base is None:
        return None
    path = (base / name).resolve()
    if not path.is_relative_to(base) or path.suffix not in SHOT_SUFFIXES or not path.is_file():
        return None
    return path


def accept_hint(number: int) -> str:
    return f"accept it as it is with `mifal issue accept-design {number} --reason \"...\"`"


def _out_dir(rt: Runtime, number: int, round_no: int) -> Path:
    return rt.project.root / ".mifal" / "runtime" / "acceptance" / str(number) / str(round_no)


# -- the gate ----------------------------------------------------------------------------------------------------

async def decide(rt: Runtime, gh: GitHub, umbrella: Any, subs: list[GhSubIssue]) -> bool:
    """Called when every sub-ticket of the umbrella is closed: True = close it now. For a design umbrella the first
    call starts the acceptance check and returns False; so does every call while it runs, after it failed (its fix
    ticket is a sub-issue, so this is reached again only once that ticket is closed, and then the check runs again)."""
    from .settings import load_settings

    settings = load_settings(rt.project)
    number = umbrella.number
    source = await resolve_source(rt, umbrella.body) if settings.design_acceptance else None
    if source is None and design_number_of(umbrella.body) is None:
        return True
    ref = source.ref if source is not None else None
    if ref is None or not settings.design_acceptance:
        reason = unchecked_reason(source, umbrella.body, settings.design_acceptance)
        if reason is not None:
            await _say_not_checked(rt, gh, number, reason)
        return True
    from .runtime.umbrella import _signature

    sig = _signature(subs)
    st = state(rt, number) or {}
    status = st.get("status")
    if status in SIGNED and st.get("sig") != sig:
        st, status = {}, None  # sub-tickets came or changed since the verdict: it is no verdict for them
    if status in CLOSEABLE:
        return True
    if status in (EXHAUSTED, BLOCKED):
        return False
    if status == RUNNING and (str(rt.project.root), number) in _ACTIVE:
        return False
    if status == ERROR and int(st.get("errors", 0)) >= MAX_ERRORS:
        return False
    if status == FAILED:
        fix = st.get("fix_ticket")
        if fix is not None and not st.get("linked"):  # the ticket was made but not linked: link it, do not make another
            try:
                await asyncio.to_thread(gh.add_sub_issue, number, fix)
                st = {**st, "linked": True}
                _save(rt, number, st)
            except Exception:  # noqa: BLE001 - tried again on the next sync
                log.warning("could not link fix ticket #%s under umbrella #%s", fix, number, exc_info=True)
            return False
        if fix is not None and not any(s.number == fix and s.state == "closed" for s in subs):
            return False  # the fix ticket is not a sub-issue (yet) or still open: wait for it
        if int(st.get("round", 1)) >= settings.acceptance_max_rounds:
            _save(rt, number, {**st, "status": EXHAUSTED})
            await asyncio.to_thread(
                gh.create_comment, number,
                f"{ACCEPTANCE_MARKER}\nThe design acceptance of this umbrella failed {st.get('round')} time(s). It stays open: fix "
                f"what is left by hand, or {accept_hint(number)}.",
            )
            return False
    round_no = int(st.get("round", 0)) + (1 if status == FAILED else 0) or 1
    _save(rt, number, {**st, "status": RUNNING, "round": round_no, "ref": ref, "base": source.base, "sha": source.sha, "sig": sig})
    _ACTIVE.add((str(rt.project.root), number))
    rt._spawn_side_job(_run_guarded(rt, gh, umbrella, source, round_no))
    return False


async def _run_guarded(rt: Runtime, gh: GitHub, umbrella: Any, source: DesignSource, round_no: int) -> None:
    key = (str(rt.project.root), umbrella.number)
    try:
        await run(rt, gh, umbrella, source, round_no)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - a failed check must never lose the umbrella: it stays open, tried again
        log.warning("design acceptance of #%s failed", umbrella.number, exc_info=True)
        st = state(rt, umbrella.number) or {}
        errors = int(st.get("errors", 0)) + 1
        error = (str(exc) if isinstance(exc, wall_scope.WallRefused) else f"{type(exc).__name__}: {exc}")[:500]
        _save(rt, umbrella.number, {**st, "status": ERROR, "round": round_no, "errors": errors, "error": error})
        if errors == MAX_ERRORS:  # the last try: say once why the umbrella stays open
            try:
                await asyncio.to_thread(
                    gh.create_comment, umbrella.number,
                    f"{ACCEPTANCE_MARKER}\nThe design acceptance failed {errors} times and is not tried again. Last error: "
                    f"`{error}`\nThe umbrella stays open: fix the cause, or {accept_hint(umbrella.number)}.",
                )
            except Exception:  # noqa: BLE001 - the state says it; the comment is a courtesy
                log.warning("could not comment the failed acceptance on #%s", umbrella.number, exc_info=True)
    finally:
        _ACTIVE.discard(key)


def _accepted(rt: Runtime, number: int) -> bool:
    """The owner accepted the design as it is (maybe while a check ran): a check result must not overwrite that."""
    return (state(rt, number) or {}).get("status") == ACCEPTED


def _tell_report(rt: Runtime, number: int, line: str) -> None:
    """#1472: a `report` wall counted tries in the check: one info event on the umbrella's latest run."""
    run = rt.index.latest_for_issue(number)
    if run is not None:
        append_event(rt.paths, run.ticket, run.seq, "info", line)
    else:
        log.warning("design check of #%s: %s", number, line)


async def run(rt: Runtime, gh: GitHub, umbrella: Any, source: DesignSource, round_no: int) -> None:
    """One check, in a throwaway worktree at `origin/<base>` (removed afterwards, whatever happens)."""
    git = rt.ports.git
    if git is None or source.sha is None or source.ref is None:
        raise RuntimeError("no design source to check")
    wt = _out_dir(rt, umbrella.number, round_no).parent / f"worktree-{round_no}"
    try:
        await asyncio.to_thread(git.ensure_detached_worktree, wt, source.sha)
        # #1482: every program of the check carries a mark, and a cancel or a timeout ends all of them
        # #1472: the repo's tests, app and browser run inside the repo's wall; `on` and it cannot start: WallRefused
        async with wall_scope.around_runtime(
            rt, f"design-check-{umbrella.number}-{round_no}",
            on_report=lambda line: _tell_report(rt, umbrella.number, f"Design check, round {round_no}: {line}"),
        ), proc_group.work(
            f"design-check/{umbrella.number}", round_no, "design-check", rt.project.root, rt.project.home,
        ):
            await _check(rt, gh, umbrella, source, round_no, wt)
    finally:
        try:
            await asyncio.to_thread(git.remove_worktree, wt)
        except Exception:  # noqa: BLE001 - a leftover is cleared by the next round; it must not hide the result
            log.warning("could not remove the design acceptance worktree %s", wt, exc_info=True)


async def _unavailable(
    rt: Runtime, gh: GitHub, umbrella: Any, source: DesignSource, round_no: int, reason: str, output_tail: str = "",
    *, inbox: bool, closed: bool,
) -> None:
    """The check could not run: the state says why, the comment holds the reason and the last lines of the output, and
    (`inbox`) the Inbox gets one item for it. The umbrella closes without the check, as before (not when it is closed)."""
    number = umbrella.number
    sig = (state(rt, number) or {}).get("sig")
    _save(rt, number, {
        "status": UNAVAILABLE, "round": round_no, "ref": source.ref, "base": source.base, "sha": source.sha, "note": reason,
        "output_tail": output_tail, "inbox": inbox, "sig": sig,
    })
    lines = [
        ACCEPTANCE_MARKER,
        f"The design acceptance could not run ({reason}); " + ("it is not run again by itself." if closed else "the umbrella closes without it."),
    ]
    if output_tail:
        lines += ["", "Last lines of the output:", "", "```", output_tail.replace("```", "'''"), "```"]
    if inbox:
        lines += ["", f"Run it again with `mifal issue check-design {number}` once the cause is fixed."]
    await asyncio.to_thread(gh.create_comment, number, "\n".join(lines))
    if not closed:
        await _close_now(rt, gh, umbrella)


def _owned(items: list[ShotItem]) -> list[dict[str, str]]:
    return [{"screen": i.screen, "state": i.state} for i in items]


def spec_pairs(
    design_root: Path, built: list[dict[str, Any]], out: Path, items: list[ShotItem],
) -> tuple[list[dict[str, Any]], list[Finding]]:
    """The design's shots paired with the tests' own by the rule of the Spec review (`pair_shots_report`), only the
    screens of this design; and a `should_fix` finding per design screen and state that has no built shot."""
    design, _note = spec_review.design_shots(design_root)
    rows, _ = spec_review.pair_shots_report(design, built, cap=10**9, owned=_owned(items) or None)
    pairs: list[dict[str, Any]] = []
    absent: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        if r["design"] is None:
            continue  # a built shot of no screen of this design
        if r["built"] is None:
            absent.setdefault((r["screen"], r["state"]), []).append(f"{r['viewport']} {r['theme']}")
            continue
        pairs.append({
            "screen": r["screen"], "state": r["state"], "viewport": r["viewport"], "theme": r["theme"],
            "app": Path(r["built"]), "design": Path(r["design"]), "file": Path(r["built"]).relative_to(out).as_posix(),
        })
    missing = [
        Finding("should_fix", screen, state, f"no built screenshot for this screen of the design ({', '.join(sorted(sizes))})")
        for (screen, state), sizes in absent.items()
    ]
    return pairs, missing


def walk_pairs(walk: Walk, design: Path, out: Path) -> list[dict[str, Any]]:
    return [
        {"screen": s["screen"], "state": s["state"], "viewport": s["viewport"], "theme": s["theme"], "app": a, "design": d, "file": s["file"]}
        for s, a, d in _pairs(walk, design, out)
    ]


async def _review(
    rt: Runtime, pairs: list[dict[str, Any]], design: Path, out: Path, max_cost: float, *, always: bool = False,
) -> list[Finding]:
    """The pairs go to the reviewer in groups of at most `GROUP_MAX` images; the cost limit is shared by the groups.
    `always`: the reviewer is called once even with no pair (a walk reached screens whose files are not there)."""
    per = max(1, GROUP_MAX // 2)
    groups = [pairs[i:i + per] for i in range(0, len(pairs), per)] or ([[]] if always else [])
    reviewer = REVIEWER or _agent_reviewer
    found: list[Finding] = []
    for group in groups:
        found += await reviewer(rt, group, design, out, max_cost / len(groups))
    return found


async def _check(rt: Runtime, gh: GitHub, umbrella: Any, source: DesignSource, round_no: int, root: Path) -> None:
    """Run the repo's screenshot tests (and its walk, when it sets one), review, then pass (a comment; the next sync
    closes the umbrella) or fail (the fix ticket). `root` is the worktree at `origin/<base>`: the working copy is not read."""
    from .settings import load_settings

    ref = source.ref or ""
    settings = load_settings(rt.project)
    number = umbrella.number
    closed = getattr(umbrella, "state", "open") == "closed"
    design = root / "docs" / "design" / ref
    flows = load_map(root, ref)
    brief_file = design / "brief.md"
    brief = parse_brief_markdown(brief_file.read_text(encoding="utf-8")) if brief_file.is_file() else None
    items = plan_shots(brief) if brief is not None else []
    out = _out_dir(rt, number, round_no)
    out.mkdir(parents=True, exist_ok=True)
    command, url = settings.acceptance_command, settings.acceptance_url
    walking = bool(command and url)
    specs = await asyncio.to_thread(design_spec_run.find_specs, root)
    if not specs and not walking:
        await _unavailable(
            rt, gh, umbrella, source, round_no,
            "the repo has no screenshot tests (e2e specs that write to `MIFAL_SPEC_SHOTS_DIR`) and sets no `acceptance_command` and `acceptance_url`",
            inbox=False, closed=closed,
        )
        return
    spec_run: design_spec_run.SpecRun | None = None
    if specs:
        spec_run = await asyncio.to_thread(
            design_spec_run.run_specs, root, specs, out / spec_review.SHOTS_DIR, settings.acceptance_timeout_s,
        )
        if _accepted(rt, number):
            return
        if spec_run.state != "ran":
            await _unavailable(rt, gh, umbrella, source, round_no, spec_run.reason, spec_run.output_tail, inbox=True, closed=closed)
            return
    walk = Walk()
    if walking:
        ctx = Ctx(flows, items, out, design, command, url, root)
        walker = WALKER or _playwright_walker
        try:
            walk = await WAIT_FOR(walker(ctx), settings.acceptance_timeout_s)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise RuntimeError(f"the walk took longer than {settings.acceptance_timeout_s} s") from exc
        except ChromiumMissing as exc:  # the umbrella is not let go unchecked: the owner installs it or accepts as is
            if _accepted(rt, number):
                return
            _save(rt, number, {"status": BLOCKED, "round": round_no, "ref": ref, "base": source.base, "sha": source.sha, "note": str(exc)})
            await asyncio.to_thread(
                gh.create_comment, number,
                f"{ACCEPTANCE_MARKER}\nThe design acceptance needs Chromium and cannot run ({exc}). The umbrella stays open: "
                f"install it (`playwright install chromium`), or {accept_hint(number)}.",
            )
            return
        if _accepted(rt, number):
            return
        if walk.status == "unavailable":
            await _unavailable(rt, gh, umbrella, source, round_no, walk.note or "no app to walk", walk.tail, inbox=True, closed=closed)
            return
    missing: list[Finding] = []
    failed_specs: list[str] = []
    if spec_run is not None:
        pairs, missing = spec_pairs(design, spec_review.built_shots(out), out, items)
        failed_specs = spec_run.failed_specs
        compared = len(pairs)
    else:
        pairs = walk_pairs(walk, design, out)
        compared = len(walk.shots)
    reached = spec_run is None and any(s.get("reached") for s in walk.shots)
    try:
        findings = await _review(rt, pairs, design, out, settings.acceptance_max_cost_usd, always=reached)
    except SawNothing as exc:  # #1303: "saw nothing" is "could not run", never "passed"
        if not _accepted(rt, number):
            await _unavailable(rt, gh, umbrella, source, round_no, str(exc), inbox=True, closed=closed)
        return
    findings = [f for f in findings if f.severity in SEVERITIES][:MAX_FINDINGS]
    failing = [Finding("blocking", f, "", "this screenshot test failed in the worktree at the base branch (see the spec run's output)") for f in failed_specs]
    layout = [
        Finding("should_fix", c.get("screen", ""), c.get("state", ""), f"Layout check, {describe_check(c)}")
        for c in walk.checks[:MAX_LAYOUT_FINDINGS]
    ]
    findings = [*failing, *findings, *layout, *missing]
    if _accepted(rt, number):  # accepted as is while the tests, the walk and the review ran
        return
    not_walked = [] if walking else [flow_title(f) for f in flows]
    broken = [f for f in walk.flows if not f.reached]
    blocking = [f for f in findings if f.severity == "blocking"]
    st_now = state(rt, number) or {}
    data: dict[str, Any] = {
        "round": round_no, "ref": ref, "base": source.base, "sha": source.sha, "screenshots": str(out),
        "flows": [asdict(f) for f in walk.flows], "findings": [asdict(f) for f in findings], "not_walked": not_walked,
        "failed_specs": failed_specs, "compared": compared,
    }
    sig = st_now.get("sig")
    if not broken and not blocking:
        _save(rt, number, {**data, "status": PASSED, "sig": sig})
        await asyncio.to_thread(
            gh.create_comment, number,
            passed_comment(rt, number, walk, findings, out, source, compared=compared, walked=walking, not_walked=not_walked),
        )
        if not closed:
            await _close_now(rt, gh, umbrella)
        return
    prior = st_now.get("prior_fix")
    if prior is not None and await _fix_is_open(gh, prior):  # a second request must not make a second ticket
        _save(rt, number, {**data, "status": FAILED, "fix_ticket": prior, "linked": True, "sig": sig})
        return
    fix, linked = await _open_fix_ticket(rt, gh, umbrella, ref, broken, blocking, out, design, data, source, missing, not_walked)
    if not fix:  # accepted as is meanwhile: nothing is saved
        return
    _save(rt, number, {**data, "status": FAILED, "fix_ticket": fix, "linked": linked, "sig": sig})


async def _fix_is_open(gh: GitHub, number: Any) -> bool:
    try:
        detail = await asyncio.to_thread(gh.get_issue, int(number))
    except Exception:  # noqa: BLE001 - not readable: a new ticket is better than none
        log.warning("could not read fix ticket #%s", number, exc_info=True)
        return False
    return detail.state == "open"


async def _close_now(rt: Runtime, gh: GitHub, umbrella: Any) -> None:
    """The check let the umbrella go: close it through the same code as a plain umbrella (summary comment, state)."""
    from .runtime import umbrella as umbrella_mod

    subs = await asyncio.to_thread(gh.list_sub_issues, umbrella.number)
    await umbrella_mod._maybe_close(rt, gh, umbrella, subs)


# -- the verdict -------------------------------------------------------------------------------------------------

def _link(rt: Runtime, path: Path) -> str:
    """A screenshot as the comment names it: its path in the repo (the design's own shots: on origin, see `_design_link`)."""
    try:
        return f"`{path.relative_to(rt.project.root)}`"
    except ValueError:
        return f"`{path}`"


def _design_link(source: DesignSource | None, ref: str, name: str) -> str:
    """A design shot on `origin/<base>` (the worktree it was read in is gone by the time anyone reads the comment)."""
    where = f" on {source.where}" if source is not None else ""
    return f"`docs/design/{ref}/{name}`{where}"


def passed_comment(
    rt: Runtime, number: int, walk: Walk, findings: list[Finding], out: Path, source: DesignSource | None = None,
    *, compared: int | None = None, walked: bool = True, not_walked: list[str] | None = None,
) -> str:
    compared = len(walk.shots) if compared is None else compared
    shots = f"{compared} screenshot(s) were compared with the design."
    if not walked:
        head = f"The screenshots of the repo's own tests were compared with the design's: {compared} pair(s)." if compared else "No screenshot was compared with the design."
    elif walk.flows:
        head = f"All {len(walk.flows)} transition(s) of the flow map were reached" + (f" and {shots}" if compared else ".")
    else:
        head = f"No flow map: only the {shots}"
    lines = [ACCEPTANCE_MARKER, f"### Design acceptance of #{number}: passed", "", head, "", f"Screenshots (files on the machine that runs mifal): {_link(rt, out)}", ""]
    if source is not None:
        lines[-1:] = [f"The design and the app were read on {source.where}.", ""]
    lines += [f"- ✓ {f.title}" for f in walk.flows]
    lines += _not_walked_lines(not_walked or [])
    rest = [f for f in findings if f.severity != "blocking"]
    if rest:
        lines += ["", "Not blocking:"]
        lines += [f"- {f.severity}: {f.screen} {f.state}: {f.text}".replace("  ", " ") for f in rest]
    return "\n".join(lines) + "\n"


def _not_walked_lines(titles: list[str]) -> list[str]:
    """The flows nobody clicked through: the repo sets no `acceptance_command`, so they are listed, never counted as passed."""
    if not titles:
        return []
    return ["", "Flows not walked (this repo sets no `acceptance_command` and `acceptance_url`; they are neither passed nor broken):"] + [f"- not walked: {t}" for t in titles]


def fix_body(
    rt: Runtime, umbrella: int, ref: str, broken: list[FlowResult], blocking: list[Finding], out: Path, design: Path,
    source: DesignSource | None = None, missing: list[Finding] | None = None, not_walked: list[str] | None = None,
) -> str:
    lines = [
        f"<!-- mifal:design {ref} -->", f"The design acceptance of umbrella #{umbrella} found what the tickets, one by one, missed. "
        "Fix every item below; the umbrella closes when the acceptance check passes again.", "",
    ]
    if broken:
        lines += ["## Flows that are broken", ""]
        for f in broken:
            lines.append(f"- {f.title} <!-- mifal:flow {f.flow_id} --> " + (f"({f.note})" if f.note else "(the `to` screen was not reached)"))
        lines.append("")
    if blocking:
        lines += ["## Blocking findings", ""]
        for f in blocking:
            where = " / ".join(x for x in (f.screen, f.state) if x)
            lines.append(f"- **{where or 'App'}**: {f.text}")
            if f.shot_app:
                lines.append(f"  - app: {_link(rt, out / f.shot_app)}")
            if f.shot_design:
                lines.append(f"  - design: {_design_link(source, ref, f.shot_design)}")
        lines.append("")
    if missing:
        lines += ["## Design screens without a built screenshot (should fix)", ""]
        lines += [f"- {' / '.join(x for x in (f.screen, f.state) if x)}: {f.text}" for f in missing]
        lines.append("")
    lines += _not_walked_lines(not_walked or [])
    return "\n".join(lines)


async def _open_fix_ticket(
    rt: Runtime, gh: GitHub, umbrella: Any, ref: str, broken: list[FlowResult], blocking: list[Finding],
    out: Path, design: Path, data: dict[str, Any], source: DesignSource | None = None,
    missing: list[Finding] | None = None, not_walked: list[str] | None = None,
) -> tuple[int, bool]:
    """Make the fix ticket; (its number, whether it is linked as a sub-issue), or `(0, False)` when the design was
    accepted as it is meanwhile (no ticket, no save). Once it exists nothing here raises: a retry
    of the whole check would make a second ticket. The state is saved at once, and `decide` links a ticket that is loose."""
    number = umbrella.number
    if _accepted(rt, number):
        return 0, False
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
        workflow = row.workflow_id if row is not None else None
    labels = [claim_label(workflow)] if workflow else []
    body = fix_body(rt, number, ref, broken, blocking, out, design, source, missing, not_walked)
    issue = await asyncio.to_thread(gh.create_issue, FIX_TITLE.format(n=number), body, labels)
    if _accepted(rt, number):  # accepted while the ticket was made: do not leave it open on a closed umbrella
        try:
            await asyncio.to_thread(gh.close_issue, issue.number, None, "not_planned")
        except Exception:  # noqa: BLE001 - nothing is saved either way; the owner can close it
            log.warning("could not close fix ticket #%s of accepted umbrella #%s", issue.number, number, exc_info=True)
        return 0, False
    _save(rt, number, {**data, "status": FAILED, "fix_ticket": issue.number, "linked": False})
    linked = False
    try:
        await asyncio.to_thread(gh.add_sub_issue, number, issue.number)
        linked = True
    except Exception:  # noqa: BLE001 - the umbrella must not close while its fix ticket is loose; decide links it on the next sync
        log.warning("could not link fix ticket #%s under umbrella #%s", issue.number, number, exc_info=True)
    if workflow:  # on the umbrella's board (its Backlog), not left to Triage
        try:
            await rt.claim_issue(issue.number, workflow)
        except Exception as exc:  # noqa: BLE001 - the ticket exists and carries the label; the next sync places it
            log.warning("could not claim fix ticket #%s for %s: %s", issue.number, workflow, exc)
    try:
        await asyncio.to_thread(
            gh.create_comment, number,
            f"{ACCEPTANCE_MARKER}\n### Design acceptance of #{number}: failed\n\n{len(broken)} broken flow(s), "
            f"{len(blocking)} blocking finding(s)"
            + (f", {len(missing)} design screen(s) without a built screenshot" if missing else "")
            + f". The fix ticket is #{issue.number}; the umbrella stays open until the check passes."
            + "\n" + "\n".join(_not_walked_lines(not_walked or [])),
        )
    except Exception:  # noqa: BLE001 - a courtesy; the ticket and the state exist
        log.warning("could not comment the failed acceptance on #%s", number, exc_info=True)
    return issue.number, linked


# -- accept as is ------------------------------------------------------------------------------------------------

async def accept_as_is(rt: Runtime, gh: GitHub, number: int, reason: str) -> None:
    """The owner takes the umbrella as it is: the reason is kept and posted, and the umbrella closes. `ValueError`
    when there is no reason or the issue is not a design umbrella."""
    reason = " ".join(reason.split())
    if not reason:
        raise ValueError("a reason is required to accept the design as it is")
    detail = await asyncio.to_thread(gh.get_issue, number)
    if design_number_of(detail.body) is None:
        raise ValueError(f"#{number} is not a design umbrella")
    st = state(rt, number) or {}
    _save(rt, number, {**st, "status": ACCEPTED, "reason": reason})
    await asyncio.to_thread(
        gh.create_comment, number, f"{ACCEPTANCE_MARKER}\nThe design is accepted as it is. Reason: {reason}",
    )
    await asyncio.to_thread(gh.close_issue, number, None, "completed")
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
        if row is not None:
            row.tracking = False
            row.state = "closed"
            s.add(row)
        s.commit()
    rt.bus.board()


# -- run it again ------------------------------------------------------------------------------------------------

def next_round(rt: Runtime, number: int) -> int:
    return int((state(rt, number) or {}).get("round", 0)) + 1


async def recheck(rt: Runtime, gh: GitHub, number: int) -> int:
    """Run the check of a design umbrella again, open or closed (a closed one is not opened again). It makes its own
    round (not limited by `acceptance_max_rounds`); a failed check makes one fix ticket (the open one of the last round
    is reused). Returns the round. `ValueError` when it is not a design umbrella, the check is off, the design is not
    on `origin/<base>`, or a check of it is running."""
    from .settings import load_settings

    detail = await asyncio.to_thread(gh.get_issue, number)
    if design_number_of(detail.body) is None:
        raise ValueError(f"#{number} is not a design umbrella")
    if not load_settings(rt.project).design_acceptance:
        raise ValueError("design acceptance is off in the settings")
    key = (str(rt.project.root), number)
    if key in _ACTIVE:
        raise ValueError(f"the design check of #{number} is already running")
    source = await resolve_source(rt, detail.body)
    if source is None or source.ref is None:
        raise ValueError(unchecked_reason(source, detail.body, True) or f"#{number} has no design on the base branch")
    if key in _ACTIVE:  # a second request came in while the base was fetched
        raise ValueError(f"the design check of #{number} is already running")
    st = state(rt, number) or {}
    round_no = next_round(rt, number)
    prior = st.get("fix_ticket") if st.get("status") == FAILED else st.get("prior_fix")
    _save(rt, number, {
        "status": RUNNING, "round": round_no, "ref": source.ref, "base": source.base, "sha": source.sha, "sig": st.get("sig"),
        **({"prior_fix": prior} if prior is not None else {}),
    })
    _ACTIVE.add(key)
    rt._spawn_side_job(_run_guarded(rt, gh, detail, source, round_no))
    return round_no


# -- the real walker ---------------------------------------------------------------------------------------------

_WHERE_JS = """() => {
  const norm = (x) => String(x || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const pages = [...document.querySelectorAll('[data-screen]')].filter((e) => {
    const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
  return [...new Set(pages.map((e) => norm(e.getAttribute('data-screen'))))];
}"""


def _slug(name: str) -> str:
    from .design_shots import slug

    return slug(name)


def _wait_up(url: str, deadline_s: float) -> bool:
    import time

    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=3):  # noqa: S310 - the repo's own setting, local app
                return True
        except Exception:  # noqa: BLE001 - not up yet
            time.sleep(0.5)
    return False


def _wrong_code(url: str, env: dict[str, str]) -> str:
    """The app answers on `/api/health` with the folder and commit of its code (#1485): "" when they are the expected
    ones, or when the app does not say (another repo's app, an older tree: the probe of `tree_env` covered it); else the reason."""
    want, want_commit = env.get("PHONE_AUDIT_EXPECT_CODE"), env.get("PHONE_AUDIT_EXPECT_COMMIT")
    if not want:
        return ""
    base = urllib.parse.urlparse(url)
    try:
        with urllib.request.urlopen(f"{base.scheme}://{base.netloc}/api/health", timeout=5) as resp:  # noqa: S310 - the local app
            health = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001 - not a mifal app: nothing to compare
        return ""
    if not isinstance(health, dict) or not health.get("code_dir"):
        return ""
    code, commit = str(health["code_dir"]), health.get("code_commit")
    if Path(code).resolve() != Path(want).resolve() or (want_commit and commit and commit != want_commit):
        return f"the started app runs the server code of {code} ({commit or 'no commit'}), not of {want} ({want_commit or 'no commit'})"
    return ""


async def _playwright_walker(ctx: Ctx) -> Walk:
    """Start the app on fake data (`acceptance_command`), open each `from` screen at its hash (`#screen=..&state=..`, the
    demo's convention), activate the element, and look for the `to` screen (`[data-screen]`)."""
    if not ctx.command or not ctx.url:
        return Walk(status="unavailable", note="no `acceptance_command` / `acceptance_url` is set for this repo")
    port = urllib.parse.urlparse(ctx.url).port
    if port in design_spec_run.service_ports():  # the app of the check must never be (or reach) the running mifal
        return Walk(status="unavailable", note=f"`acceptance_url` ({ctx.url}) is the address of the running mifal; the check does not start")
    scratch = Path(tempfile.mkdtemp(prefix="mifal-design-walk-"))
    temp_folders.mark(scratch)
    job = uuid.uuid4().hex[:12]
    try:
        env = await asyncio.to_thread(design_spec_run.isolated_env, scratch, tree=Path(ctx.cwd))  # builds a venv, may sync: off the loop
        home = scratch / "home"  # a home of its own: never the registry of the running service
        home.mkdir()
        env["MIFAL_HOME"] = str(home)
        env[leftovers.JOB_VAR] = job
        if (w := proc_group.current()) is not None:  # after `isolated_env`: it dropped every MIFAL_* of the service
            env.update(w.env)
        log_file = (scratch / "app.log").open("wb")
    except OSError as exc:
        shutil.rmtree(scratch, ignore_errors=True)
        return Walk(status="unavailable", note=f"no isolated app could be made: {exc}")
    except tree_env.TreeEnvError as exc:
        shutil.rmtree(scratch, ignore_errors=True)
        return Walk(status="unavailable", note=f"the app's server code is not the tree's: {exc}")
    except BaseException:  # cancelled (timeout) while the environment was built: leave no scratch behind
        shutil.rmtree(scratch, ignore_errors=True)
        raise
    try:
        # #1472: the app of the repo runs inside the repo's wall (its scratch home is in the temp folder: open)
        proc = await asyncio.create_subprocess_exec(
            *wall.wrapped(["/bin/sh", "-c", ctx.command]), cwd=ctx.cwd, env=env, stdin=asyncio.subprocess.DEVNULL, stdout=log_file, stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        log_file.close()
        shutil.rmtree(scratch, ignore_errors=True)
        return Walk(status="unavailable", note=f"the app could not start: {exc}")
    try:
        if not await asyncio.to_thread(_wait_up, ctx.url, APP_START_TIMEOUT_S):
            log_file.flush()
            output = (scratch / "app.log").read_text(encoding="utf-8", errors="replace")
            return Walk(status="unavailable", note=f"the app did not answer at {ctx.url}", tail=design_spec_run.tail(output))
        wrong = await asyncio.to_thread(_wrong_code, ctx.url, env)
        if wrong:
            return Walk(status="unavailable", note=wrong)
        return await _walk_app(ctx)
    finally:
        # SIGTERM for the app and all it started, up to 10 s, then SIGKILL for what is left (#1482); before the scratch goes
        await proc_group.end_async(proc, job, TEARDOWN_GRACE_S)
        await proc.wait()
        log_file.close()
        shutil.rmtree(scratch, ignore_errors=True)


async def _walk_app(ctx: Ctx) -> Walk:
    from .design_shots import VIEWPORT_SIZES, context_options

    walk = Walk()
    base = ctx.url.rstrip("/")

    def at(screen: str, state: str) -> str:
        if not screen:
            return base
        return f"{base}/#screen={_slug(screen)}" + (f"&state={_slug(state)}" if state else "")

    async with launched_browser() as browser:
        w, h = VIEWPORT_SIZES["desktop"]
        context = await browser.new_context(viewport={"width": w, "height": h})
        try:
            for flow in ctx.flows:
                title = flow_title(flow)
                page = await context.new_page()
                page.set_default_timeout(PAGE_TIMEOUT_MS)
                try:
                    await page.goto(at(flow.from_.screen, flow.from_.state), wait_until="load")
                    selector = flow.from_.element.selector
                    if not selector:
                        walk.flows.append(FlowResult(flow.id, title, False, "the flow names no element"))
                        continue
                    if await page.locator(selector).count() == 0:
                        walk.flows.append(FlowResult(flow.id, title, False, f"no element `{selector}` on the screen"))
                        continue
                    await page.locator(selector).first.click()
                    await page.wait_for_timeout(150)
                    screens = await page.evaluate(_WHERE_JS)
                    want = _slug(flow.to.screen) if flow.to.screen else ""
                    ok = not want or want in screens
                    walk.flows.append(FlowResult(
                        flow.id, title, ok, "" if ok else f"the screen shown is [{', '.join(screens)}], not `{want}`",
                    ))
                except Exception as exc:  # noqa: BLE001 - this flow is broken; the others are still walked
                    walk.flows.append(FlowResult(flow.id, title, False, f"{type(exc).__name__}: {exc}"[:200]))
                finally:
                    await page.close()
        finally:
            await context.close()
        collector = Collector()
        checks_spent = 0.0  # the layout checks have a budget of their own: once spent, the walk only takes shots
        for viewport in ds.SHOT_VIEWPORTS:
            for theme in ds.shot_themes(viewport):
                context = await browser.new_context(**context_options(viewport, theme))
                try:
                    folder = ctx.out / f"{viewport}-{theme}"
                    folder.mkdir(parents=True, exist_ok=True)
                    for item in ctx.items:
                        page = await context.new_page()
                        page.set_default_timeout(PAGE_TIMEOUT_MS)
                        reached = False
                        try:
                            await page.goto(f"{base}/{item.hash}", wait_until="load")
                            screens = await page.evaluate(_WHERE_JS)
                            reached = not item.screen_slug or item.screen_slug in screens
                            await page.screenshot(path=str(folder / item.file), full_page=True)
                            if reached and theme == "light" and viewport in LAYOUT_CHECK_SIZES and checks_spent < LAYOUT_CHECKS_BUDGET_S:
                                started = time.monotonic()
                                try:  # a failed check never fails the walk
                                    collector.add(item.screen, item.state, viewport, await check_page(page))
                                except Exception as exc:  # noqa: BLE001
                                    log.info("acceptance: layout check of %s at %s failed: %s", item.file, viewport, exc)
                                checks_spent += time.monotonic() - started
                        except Exception as exc:  # noqa: BLE001 - one state failing must not stop the others
                            log.info("acceptance: shot %s %s/%s failed: %s", item.file, viewport, theme, exc)
                        finally:
                            await page.close()
                        walk.shots.append({
                            "screen": item.screen, "state": item.state, "viewport": viewport, "theme": theme,
                            "file": f"{viewport}-{theme}/{item.file}", "reached": reached,
                        })
                finally:
                    await context.close()
        walk.checks = collector.findings()
    return walk


# -- the real reviewer -------------------------------------------------------------------------------------------

REVIEW_SYSTEM = (
    "You compare screenshots of a built app with the screenshots of its design. For each pair (same screen, state, "
    "viewport and theme) open both images with the Read tool and report what differs in layout, missing controls and copy. "
    "Severity: `blocking` = a control or flow of the design is missing or unusable; `should_fix` = a clear visible "
    "difference; `nice_to_have` = polish. Do not report taste. Answer only with the structured output."
)
REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": list(SEVERITIES)},
                    "screen": {"type": "string"}, "state": {"type": "string"}, "text": {"type": "string"},
                    "shot": {"type": "string", "description": "the app file of the pair, as listed"},
                },
                "required": ["severity", "screen", "text"],
            },
        },
    },
    "required": ["findings"],
}


def _pairs(walk: Walk, design: Path, out: Path) -> list[tuple[dict[str, Any], Path, Path]]:
    pairs = []
    for s in walk.shots:
        if not s.get("reached"):
            continue
        app = out / s["file"]
        theirs = design_shot(design, s["file"])
        if app.is_file() and theirs is not None:
            pairs.append((s, app, theirs))
    return pairs


def design_shot(design: Path, file: str) -> Path | None:
    """The design's screenshot of an index name: new designs hold `.webp` (#1135), older ones `.png`; either is found."""
    base = design / "screenshots"
    stem = Path(file).with_suffix("")
    for cand in (base / file, base / stem.with_suffix(".webp"), base / stem.with_suffix(".png")):
        if cand.is_file():
            return cand
    return None


class SawNothing(RuntimeError):
    """#1303: the visual review opened no picture. That is no pass: the check could not run."""


#: the most pictures attached to the visual review of one group of pairs; the others it opens with Read
ATTACH_MAX = 24


async def _agent_reviewer(rt: Runtime, pairs: list[dict[str, Any]], design: Path, out: Path, max_cost: float) -> list[Finding]:
    from .runtime.ports import AgentRequest

    if not pairs:
        return []
    lines = ["Pairs to compare (app first, design second). The first pictures are attached; open the others with Read:", ""]
    lines += [f"- {p['screen']} / {p['state'] or 'default'} / {p['viewport']} {p['theme']}: `{p['app']}` and `{p['design']}`" for p in pairs]
    shown = [Path(f) for p in pairs for f in (p["app"], p["design"])]
    attach = shown[:ATTACH_MAX] if getattr(rt.ports.agents, "supports_images", False) else []
    opened: set[str] = set()

    def on_trace(entry: Any) -> None:
        if getattr(entry, "kind", "") == "tool_use" and getattr(entry, "tool", "") == "Read":
            opened.add(str((getattr(entry, "input", None) or {}).get("file_path", "")))

    with tempfile.TemporaryDirectory(prefix="mifal-acceptance-") as tmp:
        req = AgentRequest(
            step_dir=Path(tmp), cwd=design.parents[2], role="reviewer", agent_file=None, node_name="Design acceptance",
            system_prompt=REVIEW_SYSTEM, prompt="\n".join(lines), model=REVIEW_MODEL, tools=["Read"], max_turns=REVIEW_TURNS,
            timeout_s=900, max_budget_usd=max_cost, output_schema=REVIEW_SCHEMA, read_dirs=[out, design], ticket="acceptance",
            images=attach,
        )
        result = await rt.ports.agents.run(req, on_trace)
    if result.status != "ok" or not isinstance(result.structured, dict):
        raise RuntimeError(f"the visual review failed ({result.status}: {result.error or result.limit or 'no structured answer'})")
    if not attach and not opened & {str(f) for f in shown}:  # a review that opened nothing reports nothing: not a pass
        raise SawNothing("the visual review opened no screenshot of the app or of the design")
    by_file = {p["file"]: p for p in pairs}
    found: list[Finding] = []
    for raw in result.structured.get("findings") or []:
        if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
            continue
        shot = str(raw.get("shot") or "")
        pair = by_file.get(shot)
        found.append(Finding(
            severity=str(raw.get("severity")), screen=str(raw.get("screen") or ""), state=str(raw.get("state") or ""),
            text=" ".join(raw["text"].split())[:500], shot_app=shot if pair else "",
            shot_design=_relative(pair["design"], design) if pair else "",
        ))
    return found


def _relative(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return path.name
