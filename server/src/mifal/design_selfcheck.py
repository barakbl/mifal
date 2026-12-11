"""The designer checks its own work (docs/design-studio.md, "The designer checks its own work").

Inside a build or Apply job, after the agent's edit, mifal renders the screens the change touched (the staging folder,
before and after) and hands the designer those shots for ONE correction pass in the same job (its cost is added to the
job's and stays within the job's cap). Every change the designer reports as `applied` must name the after-shot that shows
it: one without a shot is reported as not applied. Without a browser the pass is skipped and nothing is penalised."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import design_approvals as da
from .design_brief import parse_brief_markdown
from .design_shots import read_index, take_shots
from .runtime import design_state as ds

if TYPE_CHECKING:
    from .design_build import DesignBuilder
    from .schemas import RunRecord, StudioJob

log = logging.getLogger("mifal.design_selfcheck")

SELFCHECK_HEADER = "# Design self-check"
#: (max turns, timeout s) of the correction pass; it also needs at least MIN_LEFT_USD of the job's cap
SELFCHECK_LIMITS = (12, 420)
MIN_LEFT_USD = 0.1
#: the shots attached as images (the rest are listed by path)
MAX_IMAGES = 8
NO_SHOT_REASON = "no after-shot named: the designer did not show the change in a screenshot"

SHOT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in ("screen", "state", "viewport", "theme")},
    "required": ["screen", "viewport", "theme"],
}
SELFCHECK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "pins": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"}, "outcome": {"type": "string", "enum": ["applied", "skipped"]},
                "reason": {"type": "string"}, "shot": SHOT_SCHEMA,
            },
            "required": ["id", "outcome"],
        }},
    },
    "required": ["summary"],
}


def label(screen: str, state: str, viewport: str, theme: str) -> str:
    return f"{screen} · {state or 'default'} · {viewport} · {theme}"


def names_shot(shot: Any, shots: list[dict[str, Any]]) -> bool:
    """Whether `shot` (screen, state, viewport, theme) is one of the taken shots (screen and state compare loosely)."""
    if not isinstance(shot, dict):
        return False
    norm = lambda x: " ".join(str(x or "").lower().split())  # noqa: E731
    return any(
        norm(s.get("screen")) == norm(shot.get("screen")) and norm(s.get("state")) == norm(shot.get("state"))
        and str(s.get("viewport")) == str(shot.get("viewport")) and str(s.get("theme")) == str(shot.get("theme"))
        for s in shots
    )


def touched_screens(
    design: Path, option: str, before: str | None, check: Path, after_shots: list[dict[str, Any]], applied: list[dict[str, Any]],
) -> list[str]:
    """The screens an edit touched: those of the applied items, and those whose shots differ from the version it began from."""
    names = list(dict.fromkeys(str(s.get("screen")) for s in after_shots))
    if before is None:
        return names
    touched = {da.screen_key(set(names), str(c.get("screen", ""))) for c in applied} - {None}
    base = ds.shots_dir(design, option, before)
    for s in after_shots:
        key = ds.shot_key(str(s["viewport"]), str(s["theme"]), str(s["file"]))
        if base is None or da.png_changed(base / key, check / key):
            touched.add(str(s["screen"]))
    return [n for n in names if n in touched]


def _prompt(
    option: str, applied: list[dict[str, Any]], shots: list[dict[str, Any]], check: Path,
    before: Path | None, screens: list[str],
) -> str:
    lines = [
        SELFCHECK_HEADER, "",
        f"You just edited the demo of option {option} (your working folder). mifal rendered the screens the change touched, "
        "so you can see the result: you have no browser of your own. This is your ONE correction pass: look at the "
        "shots (the first ones are attached, all are listed with their path: open the others with the Read tool), fix "
        "what is wrong in the files, and stop.", "",
        "## After your edit (what the demo looks like now)", "",
    ]
    for s in shots:
        if s["screen"] in screens:
            lines.append(f"- after · {label(s['screen'], s['state'], s['viewport'], s['theme'])}: {check / ds.shot_key(s['viewport'], s['theme'], s['file'])}")
    if before is not None:
        lines += ["", "## Before (the version you began from)", ""]
        for s in shots:
            path = before / ds.shot_key(s["viewport"], s["theme"], s["file"])
            if s["screen"] in screens and path.is_file():
                lines.append(f"- before · {label(s['screen'], s['state'], s['viewport'], s['theme'])}: {path}")
    if applied:
        lines += ["", "## Changes you reported as applied", ""]
        lines += [f"- id: {c['id']} · {c.get('screen') or 'page'} · {str(c.get('text', ''))[:300]}" for c in applied]
        lines += [
            "", "## Answer", "",
            "For each change above: check that an AFTER shot shows it, fix the files if it does not, and answer in `pins` "
            "with `outcome` applied and `shot` = the `screen`, `state`, `viewport` and `theme` of the after-shot that shows "
            "it. A change that is not visible in any shot, and that you cannot fix, is `skipped` with the `reason`. "
            "A change reported `applied` without a shot counts as NOT applied.",
        ]
    else:
        lines += ["", "## Answer", "", "Fix what looks broken against the brief (overflow, overlap, empty states, contrast) and reply with a short `summary`."]
    return "\n".join(lines)


async def run(
    builder: DesignBuilder, number: int, record: RunRecord, job: StudioJob, jdir: Path, stage: Path, *, option: str,
    version: str, before: str | None, brief_text: str, result: Any, agent_file: str | None, body: str, tools: list[str],
    read_dirs: list[Path],
) -> Any:
    """The correction pass. Returns `result` with its `pins` outcomes settled (an `applied` one without a shot is `skipped`).
    Never raises: a failed pass leaves the result as it was."""
    design = builder._design(record)
    structured = result.structured if result is not None and isinstance(result.structured, dict) else {}
    reported = [o for o in structured.get("pins", []) if isinstance(o, dict)]
    done_ids = {str(o.get("id")) for o in reported if o.get("outcome") == "applied"}
    applied = [c for c in builder._approved(design, option) if c.get("id") in done_ids]
    check = design / "shots-check" / job.id
    try:
        if job.cap_usd - job.cost_usd < MIN_LEFT_USD:
            return result
        shutil.rmtree(stage / "_ref", ignore_errors=True)
        builder.studio.set_phase(number, record.seq, job.id, "screenshots")
        index = await take_shots(design, option, version, parse_brief_markdown(brief_text), out=check, stage=stage)
        if index.get("status") != "ok" or not index.get("shots"):
            return result  # no browser (or the demo does not render): nothing to look at, nothing is penalised
        shots = index["shots"]
        screens = await asyncio.to_thread(touched_screens, design, option, before, check, shots, applied)
        if not screens:
            return _settle(result, reported, shots, None)
        before_dir = ds.shots_dir(design, option, before) if before is not None and read_index(design, option, before) else None
        prompt = _prompt(option, applied, shots, check, before_dir, screens)
        images = [
            check / ds.shot_key(s["viewport"], s["theme"], s["file"])
            for s in sorted(shots, key=lambda s: (s["theme"] != "light", s["viewport"] != "360"))
            if s["screen"] in screens
        ][:MAX_IMAGES]
        turns, timeout = SELFCHECK_LIMITS
        roots = [*read_dirs, check, *([before_dir] if before_dir is not None else [])]
        done, second = await builder.studio.execute_job(
            number, record.seq, job, jdir, role="coder", agent_file=agent_file, cwd=stage, tools=tools, system_prompt=body,
            prompt=prompt, max_turns=turns, timeout_s=timeout, effort=None, output_schema=SELFCHECK_SCHEMA, read_dirs=roots,
            images=images, again=True,
        )
        second_pins = second.structured if second is not None and isinstance(second.structured, dict) else None
        if second is None or second.status != "ok" or second_pins is None:
            return result  # the pass itself failed: keep what the designer reported
        return _settle(result, reported, shots, [o for o in second_pins.get("pins", []) if isinstance(o, dict)])
    except Exception:  # noqa: BLE001 - a failed self-check never fails the job
        log.exception("design: the self-check of job %s failed", job.id)
        return result
    finally:
        shutil.rmtree(check, ignore_errors=True)
        with contextlib.suppress(OSError):
            check.parent.rmdir()  # the `shots-check` folder itself, when it is empty


def _settle(result: Any, reported: list[dict[str, Any]], shots: list[dict[str, Any]], second: list[dict[str, Any]] | None) -> Any:
    """Rewrite `result.structured["pins"]`: an item stays `applied` only when the correction pass names an after-shot for it."""
    if result is None or not reported:
        return result
    said = {str(o.get("id")): o for o in second or []}
    pins: list[dict[str, Any]] = []
    for o in reported:
        if o.get("outcome") != "applied":
            pins.append(o)
            continue
        again = said.get(str(o.get("id")), {})
        if again.get("outcome") == "applied" and names_shot(again.get("shot"), shots):
            pins.append({**o, "reason": str(again.get("reason") or o.get("reason") or "")[:300], "shot": again["shot"]})
        else:
            pins.append({**o, "outcome": "skipped", "reason": NO_SHOT_REASON if again.get("outcome") != "skipped" else str(again.get("reason") or NO_SHOT_REASON)})
    result.structured = {**(result.structured or {}), "pins": pins}
    return result
