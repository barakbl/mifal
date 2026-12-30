"""The parts of the ticket's own tree in a check step (#1488, docs/repo-knowledge.md §2 "A part that appears later").

A Lint, Typecheck or Run tests step compares the parts of the tree it checks with `profile.parts`:
- mifal's per-part script is rendered again for the tree's parts, so a part the ticket adds (or removes) is covered at once;
- a part the resolved check does not reach (a plain script, a script a person edited) gets its own generated script, run next
  to it, and a missing tool there is "not checked", never a failed ticket;
- the tests of a part mifal proved run when its files changed; a part with a usual test command not tried yet is tried once in a
  throwaway worktree: tests that run and fail fail the step, any other failure is a note;
- the summary says what no check looked at (`not checked: go/ (Go), 38 files`) and never "docs only" for code.

Everything here is best effort around the check: an error is logged and the step runs as it did before."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import part_checks
from .. import parts as parts_mod
from ..schemas import CheckRunResult, DetectedCommand, PartCommand, RepoProfile
from . import part_trial
from .check_slots import check_slot, slots_dir
from .ports import CheckRequest

if TYPE_CHECKING:  # pragma: no cover
    from .executor import Executor
    from ..schemas import StepRecord

log = logging.getLogger("mifal.part_step")

PART_KINDS = ("lint", "typecheck", "test")
TESTS_PASSED = "Tests passed"
DOCS_ONLY = "skipped: no code changed (docs only)"
NO_PART_FILES = "skipped: no part's files changed"


@dataclass
class Extra:
    """What the generated checks of the parts the resolved check does not reach reported."""

    status: str = "pass"  # pass | fail
    summary: str = ""
    parts: list[dict[str, Any]] = field(default_factory=list)
    command: str = ""
    tail: str = ""
    ran: list[str] = field(default_factory=list)  # short names (`go/`) of the parts that really ran
    reasons: dict[str, str] = field(default_factory=dict)  # part label -> why it was not checked
    tested: set[tuple[str, str]] = field(default_factory=set)  # (part, language) whose tests ran and passed


@dataclass
class PartsCtx:
    kind: str
    rows: list[PartCommand]  # the parts of the ticket's tree
    prof: RepoProfile
    changed: list[str] | None
    step_dir: Path
    command: str  # the repo-wide command of this kind in the profile ("" = none)
    repo: str
    rendered: bool = False  # the check script was rendered for the tree's rows: it reaches all of them
    script_parts: "list[PartCommand] | set[tuple[str, str]] | None" = None  # what a per-part script covers
    #: the test command the step really runs, for "Tests passed (server/, go/)": a narrowed or mapped run names only what it ran
    #: (`MIFAL_TEST_CMD`); selected tests without a command name nothing; None = no label can be told
    labels_cmd: str | None = None
    #: (part, language) that are new in this ticket: not in the profile, or brought by this ticket's branch (the root part never)
    new_parts: set[tuple[str, str]] = field(default_factory=set)


def _changed(check_env: dict[str, str]) -> list[str] | None:
    listing = check_env.get("MIFAL_CHANGED_FILES")
    if not listing:
        return None
    try:
        return [ln.strip() for ln in Path(listing).read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return None


async def context(
    ex: "Executor", kind: str | None, step_dir: Path, check_env: dict[str, str], changed: list[str] | None = None,
) -> PartsCtx | None:
    """The comparison of the tree with the profile, or None (not a lint, typecheck or test step; no profile with parts; any
    error). Reads files only. `changed`: the changed files when `check_env` carries no listing."""
    if kind not in PART_KINDS:
        return None
    try:
        prof = ex._profile()  # noqa: SLF001
        if prof is None or not prof.parts:
            return None
        det = {k: DetectedCommand(command=c.command, confidence=c.confidence) for k, c in prof.commands.items() if c.command.strip()}
        rows = await asyncio.to_thread(part_checks.refresh_rows, prof.parts, ex.worktree, det)
        from ..explorer import repo_name

        cmd = prof.commands.get(kind)  # type: ignore[arg-type]
        command = cmd.command if cmd is not None else ""
        narrowed = check_env.get("MIFAL_TEST_CMD") or ""
        labels_cmd = narrowed if narrowed else (None if check_env.get("MIFAL_SELECTED_TESTS") else command)
        got = _changed(check_env)
        new_parts = part_checks.new_parts(prof.parts, rows, ex.record.branch or "")
        return PartsCtx(kind, rows, prof, got if got is not None else changed, step_dir, command, repo_name(ex.env.project),
                        labels_cmd=labels_cmd, new_parts=new_parts)
    except Exception as exc:  # noqa: BLE001 - the step runs as before
        log.warning("parts of %s: %s", ex.record.ticket, exc)
        return None


def render_script(ctx: PartsCtx, script: Path) -> Path:
    """The script a lint or typecheck step runs: mifal's per-part script is written again for the tree's parts (into the step's
    folder) when they differ from the profile's; a plain script, an edited one or a generic one is returned as it is."""
    if ctx.kind == "test":
        return script
    try:
        text = script.read_text(encoding="utf-8", errors="replace")
        if "MIFAL_PARTS_TABLE" not in text:
            return script
        from ..check_parts import is_generated, script_covers
        from ..explorer import check_script

        mine_old, mine_new = (parts_mod.rows_for_kind(r, ctx.kind) for r in (ctx.prof.parts, ctx.rows))
        if not is_generated(text):
            # an edited script covers what its own table lists, not what the profile lists (the profile learns parts the
            # script never will); unreadable: only what the repo-wide command reaches
            ctx.script_parts = script_covers(text)
            return script
        ctx.script_parts = ctx.prof.parts
        if part_checks.same_rows(mine_old, mine_new):
            ctx.rendered = True
            return script
        if not parts_mod.needs_parts_script(ctx.rows, ctx.kind):
            return script
        new = check_script(ctx.kind, ctx.command, ctx.repo, ctx.rows)
        out = ctx.step_dir / f"parts-{ctx.kind}.sh"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(new, encoding="utf-8")
        out.chmod(0o755)
        ctx.rendered = True
        return out
    except OSError as exc:
        log.warning("could not render the parts script: %s", exc)
        return script


def _label(row: PartCommand) -> str:
    return parts_mod.part_label(row)


def _short(row: PartCommand) -> str:
    """The name of a part in "Tests passed (server/, go/)"."""
    return f"{row.part}/" if row.part != "." else "root"


def _parts_of(res: CheckRunResult) -> list[dict[str, Any]]:
    raw = res.details.get("parts") if isinstance(res.details, dict) else None
    return [p for p in raw if isinstance(p, dict)] if isinstance(raw, list) else []


async def _run_parts_script(
    ex: "Executor", ctx: PartsCtx, name: str, rows: list[PartCommand], check_env: dict[str, str], use_slot: bool,
) -> CheckRunResult:
    from ..explorer import parts_script

    text = parts_script(ctx.kind, ctx.repo, rows)
    folder = ctx.step_dir / "parts"
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / name
    script.write_text(text, encoding="utf-8")
    script.chmod(0o755)
    request = CheckRequest(
        script=script, cwd=ex.worktree, step_dir=folder, timeout_s=ex.record.limits.check_timeout_s,
        env={**check_env, "MIFAL_NO_TOOL_IS_OK": "1"}, slots_dir=slots_dir(ex.env.project.home),
        max_parallel=ex.env.settings.max_concurrent_checks, use_slot=use_slot,
    )
    return await ex.env.ports.checks.run(request)


def _from_result(res: CheckRunResult, rows: list[PartCommand]) -> Extra:
    parts = _parts_of(res)
    ran = [r for r in parts if r.get("status") not in ("skipped", "unavailable")]
    by_key = {(r.part, r.language): r for r in rows}
    labels = [_short(by_key[(p["part"], p.get("language", ""))]) for p in ran if (p.get("part"), p.get("language", "")) in by_key]
    reasons = {}
    for p in parts:
        row = by_key.get((p.get("part"), p.get("language", "")))
        if p.get("status") == "unavailable" and row is not None:
            reasons[_label(row)] = "command not found (is the tool installed?)"
    details = res.details if isinstance(res.details, dict) else {}
    return Extra(
        status=res.status, summary=res.summary, parts=parts, command=str(details.get("command") or ""),
        tail=str(details.get("output_tail") or ""), ran=labels, reasons=reasons,
        tested={(p["part"], p.get("language", "")) for p in ran if p.get("status") == "pass" and "part" in p},
    )


async def _lint_extras(ex: "Executor", ctx: PartsCtx, check_env: dict[str, str], use_slot: bool) -> Extra | None:
    if ctx.rendered:
        return None
    rows = part_checks.uncovered(ctx.rows, ctx.kind, ctx.command, ctx.changed, script_parts=ctx.script_parts)
    if not rows:
        return None
    res = await _run_parts_script(ex, ctx, f"extra-{ctx.kind}.sh", rows, check_env, use_slot)
    return _from_result(res, rows)


async def _test_extras(ex: "Executor", ctx: PartsCtx, check_env: dict[str, str], use_slot: bool) -> Extra | None:
    changed = ctx.changed
    proven = [r for r in ctx.rows if r.kind == "test" and r.extra and r.source == "repo" and r.command.strip()
              and (changed is None or part_checks.part_files(ctx.rows, r, changed))]
    extra: Extra | None = None
    if proven:
        extra = _from_result(await _run_parts_script(ex, ctx, "extra-test.sh", proven, check_env, use_slot), proven)
    untried = [(r, c) for r, c in await asyncio.to_thread(part_checks.untried_test_rows, ctx.rows, ex.worktree)
               if changed is None or part_checks.part_files(ctx.rows, r, changed)]
    if not untried:
        return extra
    extra = extra or Extra()
    await _try_new_parts(ex, ctx, untried, extra, check_env)
    return extra


async def _try_new_parts(
    ex: "Executor", ctx: PartsCtx, untried: list[tuple[PartCommand, str]], extra: Extra, check_env: dict[str, str],
) -> None:
    """Try the usual test command of each new part once, in a throwaway worktree of the ticket's HEAD (d3)."""
    dest = ctx.step_dir / "trial-worktree"
    cm = part_trial.throwaway_worktree(ex.worktree, dest, "HEAD")
    try:
        async with ex.env.git("trying the tests of a new part"):
            tree = await asyncio.to_thread(cm.__enter__)
    except Exception as exc:  # noqa: BLE001 - not tried: the part has no tests yet, the step goes on
        for row, _ in untried:
            extra.reasons[_label(row)] = f"its tests could not be tried: {exc}"
        return
    try:
        timeout = ex.record.limits.check_timeout_s
        async with check_slot(slots_dir(ex.env.project.home), ex.env.settings.max_concurrent_checks, None, None, None):
            for row, command in untried:
                part = parts_mod.Part(row.part, row.language, "x")
                trial = await part_trial.try_command(tree, part, command, check_env, timeout)
                label = _label(row)
                if trial.ok:
                    extra.ran.append(_short(row))
                    extra.tested.add((row.part, row.language))
                    extra.parts.append({"part": row.part, "language": row.language, "status": "pass", "command": command})
                    extra.command = "; ".join(x for x in (extra.command, f"(cd {row.part} && {command})") if x)
                elif trial.tests_failed:
                    extra.status = "fail"
                    extra.parts.append({"part": row.part, "language": row.language, "status": "fail", "command": command})
                    extra.tail += f"$ ({label}) {command}\n{trial.output[-3000:]}\n"
                    extra.summary = (extra.summary + " · " if extra.summary else "") + f"Tests failed: {label} (`{command}`): {trial.reason}"
                else:
                    extra.reasons[label] = f"`{command}` {trial.reason}"
    finally:
        async with ex.env.git("trying the tests of a new part"):
            await asyncio.to_thread(cm.__exit__, None, None, None)


async def run_extras(ex: "Executor", ctx: PartsCtx | None, check_env: dict[str, str], use_slot: bool) -> Extra | None:
    """The checks of the parts the resolved check does not reach. Never raises (an error is logged: no extras)."""
    if ctx is None:
        return None
    try:
        if ctx.kind == "test":
            return await _test_extras(ex, ctx, check_env, use_slot)
        return await _lint_extras(ex, ctx, check_env, use_slot)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("extra %s checks of %s: %s", ctx.kind, ex.record.ticket, exc)
        return None


def _main_labels(ctx: PartsCtx) -> list[str]:
    """The parts the test command that really ran covers: the repo-wide one runs the whole suite, whatever changed; a narrowed or
    mapped run names only the parts of its own command."""
    if not ctx.labels_cmd:
        return []
    got = part_checks.reached(ctx.rows, "test", ctx.labels_cmd)
    if not got:
        return []
    out: list[str] = []
    for r in ctx.rows:
        if r.kind == "test" and r.source != "none" and (r.part, r.language) in got and not r.extra and _short(r) not in out:
            out.append(_short(r))
    return out


def _not_checked(ctx: PartsCtx, extra: Extra | None) -> tuple[str, list[dict[str, object]]]:
    rows = ctx.rows
    if extra is not None and extra.tested:  # a trial that passed counts as a test command of the part
        rows = [r.model_copy(update={"source": "repo", "command": r.command or "tried"}) if (
            r.kind == "test" and (r.part, r.language) in extra.tested) else r for r in rows]
    unreached: set[tuple[str, str]] = set()
    if ctx.new_parts and ctx.command.strip() and not ctx.rendered and part_checks.reached(ctx.rows, ctx.kind, ctx.command) is None:
        # `make lint` names no tool: it may or may not reach a part that is new, and the profile never knew it
        script = ctx.script_parts
        covered = script if isinstance(script, set) else {(r.part, r.language) for r in (script or []) if r.kind == ctx.kind
                                                          and r.source != "none" and r.command.strip()}
        tested = extra.tested if extra is not None else set()
        unreached = ctx.new_parts - covered - tested
    groups = part_checks.unchecked(ctx.changed, rows, ctx.kind, unreached)
    reasons = dict(extra.reasons) if extra is not None else {}
    unavailable = {g.label for g in groups} & set(reasons)
    text = part_checks.unchecked_text(groups, {k: v for k, v in reasons.items() if k in unavailable})
    return text, [{"part": g.label, "files": g.files} for g in groups]


def finish(ctx: PartsCtx | None, result: CheckRunResult | None, extra: Extra | None, base_summary: str = "",
           ran_nothing: bool | None = None) -> CheckRunResult | None:
    """`result` (the resolved check; None when none ran) joined with `extra`: the worse status, one summary that names the parts
    a passing test step tested and what was not checked, `details.parts` of both. None when there is nothing to add.
    `ran_nothing` (#1498): the caller knows whether the main run ran no test (its summary then says "No test ran: why", which
    stays, with the parts that ran besides); None: read it from the summary."""
    if ctx is None:
        return result
    main_skipped = (result is None or bool(result.details.get("skipped")) or result.summary.startswith(("skipped", "No "))
                    if ran_nothing is None else ran_nothing)
    text, groups = _not_checked(ctx, extra)
    if result is None and extra is None and not text:
        return None
    if result is None:
        result = CheckRunResult(status="pass", summary=base_summary, details={"skipped": True})
    status = "fail" if "fail" in (result.status, extra.status if extra else "pass") else "pass"
    summary = result.summary
    if extra is not None and (extra.ran or extra.summary):
        if extra.status == "fail":
            summary = extra.summary if main_skipped or result.status == "pass" else f"{summary} · {extra.summary}"
        elif ctx.kind == "test" and result.status == "pass" and ran_nothing:
            if extra.ran:  # the reason the main run ran no test stays, and the parts that did run are named
                summary = f"{summary} · also ran the tests of {', '.join(extra.ran)}"
        elif ctx.kind == "test" and result.status == "pass":
            main = [] if main_skipped else _main_labels(ctx)
            labels = main + [x for x in extra.ran]
            if main or main_skipped:
                if labels:
                    summary = f"{TESTS_PASSED} ({', '.join(labels)})" if len(labels) > 1 or main_skipped else summary
                elif main_skipped:  # no part ran a test: never "Tests passed ()"
                    summary = extra.summary or summary
            elif extra.ran:  # a narrowed run: its own parts are not named, the extra ones are
                summary = f"{summary} · also ran the tests of {', '.join(extra.ran)}"
        elif main_skipped:
            summary = extra.summary
        else:
            summary = f"{summary} · {extra.summary}"
    elif extra is None and ctx.kind == "test" and result.status == "pass" and summary == TESTS_PASSED:
        labels = _main_labels(ctx)
        if len(labels) > 1:
            summary = f"{TESTS_PASSED} ({', '.join(labels)})"
    if summary.startswith(DOCS_ONLY) and ctx.changed and not part_checks.all_documents(ctx.changed):
        summary = summary.replace(DOCS_ONLY, NO_PART_FILES, 1)
    if text:
        summary = f"{summary} · {text}" if summary else text
    details = dict(result.details)
    if extra is not None:
        details["parts"] = [*_parts_of(result), *extra.parts]
        details["command"] = "; ".join(x for x in (str(details.get("command") or ""), extra.command) if x and x != "(nothing ran)")
        details["output_tail"] = (str(details.get("output_tail") or "") + "\n" + extra.tail).strip()[-4000:]
        if extra.ran:
            details["skipped"] = False
    if groups:
        details["not_checked"] = groups
    return result.model_copy(update={"status": status, "summary": summary, "details": details})


async def ci_note(ex: "Executor", step_dir: Path) -> str:
    """`not checked: go/ (Go), 38 files` for a test step whose tests run in CI (`tests_in: ci`): nothing is run here, but the
    code of a part the profile has no tests for is still named. "" when there is nothing to say (never raises)."""
    try:
        git, base = ex.env.ports.git, ex.record.base_sha
        if git is None or not base:
            return ""
        changed = list(await asyncio.to_thread(git.worktree_changes, ex.worktree, base))
        ctx = await context(ex, "test", step_dir, {}, changed)
        return _not_checked(ctx, None)[0] if ctx is not None else ""
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the step says what it said before
        log.warning("not-checked text of %s: %s", ex.record.ticket, exc)
        return ""


async def without_script(
    ex: "Executor", step: "StepRecord", kind: str, step_dir: Path, base_summary: str, use_slot: bool,
    check_env: dict[str, str] | None = None, ctx: PartsCtx | None = None,
) -> tuple[CheckRunResult, bool] | None:
    """A step that has no check of its own (no command for the kind, or no tests near the change): the extras still run, and the
    unchecked code is named. (result, an extra check really ran), or None when there is nothing to say."""
    env = check_env if check_env is not None else await ex._check_script_env(step_dir, step)  # noqa: SLF001
    ctx = ctx or await context(ex, kind, step_dir, env)
    if ctx is None:
        return None
    extra = await run_extras(ex, ctx, env, use_slot)
    result = finish(ctx, None, extra, base_summary)
    if result is None:
        return None
    return result, extra is not None and (bool(extra.ran) or extra.status == "fail")
