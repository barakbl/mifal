"""The merge stage's local checks for the parts of the merged tree that the profile does not know yet (#1488).

Two branches that are fine alone can fail to build together; when one of them brings a part the profile has no checks for
(`go/` with a `go.mod`), the lint and typecheck commands of the profile never look at it. After the merge the tree is compared
with `profile.parts` (files only) and the generated per-part script of each kind runs for the parts it does not reach."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import AsyncContextManager, Callable

from . import part_checks
from .explorer import parts_script, repo_name
from .config import Project
from .runtime.checks_runner import parse_check_output, run_shell
from .schemas import DetectedCommand, PartCommand, RepoProfile

log = logging.getLogger("mifal.merge_parts")


def planned(project: Project, wt: Path, names: list[str], profile: RepoProfile | None) -> list[tuple[str, list[PartCommand]]]:
    """[(kind, rows)] of the lint and typecheck rows of the tree at `wt` that the command the stage really runs does not reach,
    with changed files in `names`. The stage runs only a profile command that is verified `pass`; one that is red or unverified
    covers nothing, and a part the profile lists is not covered just by being listed (a part delivery added has no command in
    the string). Reads files only; an error gives no extras."""
    if profile is None or not profile.parts:
        return []
    try:
        det = {k: DetectedCommand(command=c.command, confidence=c.confidence) for k, c in profile.commands.items() if c.command.strip()}
        rows = part_checks.refresh_rows(profile.parts, wt, det)
        out = []
        for kind in ("lint", "typecheck"):
            cmd = profile.commands.get(kind)  # type: ignore[call-overload]
            command = cmd.command if cmd is not None and cmd.status == "pass" else ""
            todo = part_checks.uncovered(rows, kind, command, names)
            if todo:
                out.append((kind, todo))
        return out
    except Exception as exc:  # noqa: BLE001 - the stage goes on with the checks of the profile
        log.warning("merge: could not compare the parts of the merged tree: %s", exc)
        return []


async def run(
    project: Project, wt: Path, names: list[str], kind: str, rows: list[PartCommand], env: dict[str, str], timeout_s: int,
    open_base: Callable[[], AsyncContextManager[Path]] | None = None,
) -> tuple[str | None, bool]:
    """(failure text or None, timed out). A tool that is not installed here is skipped, as for the profile's commands.

    A failure that the base shows as well (`open_base` opens a checkout of `origin/<base>`) is not this branch's: a typecheck of a
    part that is red on the base must not block every merge that touches it. It is logged and the stage goes on."""
    failure, timed_out = await _run_in(project, wt, names, kind, rows, env, timeout_s)
    if failure is None or timed_out or open_base is None:
        return failure, timed_out
    async with open_base() as base_tree:
        again, _ = await _run_in(project, base_tree, names, kind, rows, env, timeout_s)
    if again is not None:
        log.warning("merge: the %s check of the parts is red on the base as well, not blocking: %s", kind, again[:200])
        return None, False
    return failure, False


async def _run_in(
    project: Project, wt: Path, names: list[str], kind: str, rows: list[PartCommand], env: dict[str, str], timeout_s: int,
) -> tuple[str | None, bool]:
    with tempfile.TemporaryDirectory(prefix="mifal-merge-parts-") as tmp:
        script, listing = Path(tmp) / f"{kind}.sh", Path(tmp) / "changed.txt"
        script.write_text(parts_script(kind, repo_name(project), rows), encoding="utf-8")
        listing.write_text("".join(f"{n}\n" for n in names), encoding="utf-8")
        res = await run_shell(f"bash {script}", cwd=wt, env={**env, "MIFAL_CHANGED_FILES": str(listing), "MIFAL_NO_TOOL_IS_OK": "1"},
                              timeout_s=timeout_s)
    if res.timed_out:
        return f"The {kind} check of the new parts timed out.", True
    parsed = parse_check_output(res.output)
    if parsed is None or parsed.status == "pass":
        return None, False
    tail = ""
    raw = parsed.details.get("output_tail") if isinstance(parsed.details, dict) else ""
    if isinstance(raw, str) and raw.strip():
        tail = "\n" + "\n".join(raw.strip().splitlines()[-60:])
    return f"The {kind} check of the parts the profile does not cover failed: {parsed.summary}{tail}", False
