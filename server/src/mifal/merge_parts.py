"""The merge stage's local checks for the parts of the merged tree that the profile does not know yet (#1488).

Two branches that are fine alone can fail to build together; when one of them brings a part the profile has no checks for
(`go/` with a `go.mod`), the lint and typecheck commands of the profile never look at it. After the merge the tree is compared
with `profile.parts` (files only) and the generated per-part script of each kind runs for the parts it does not reach."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from . import part_checks
from .explorer import parts_script, repo_name
from .config import Project
from .runtime.checks_runner import parse_check_output, run_shell
from .schemas import DetectedCommand, PartCommand, RepoProfile

log = logging.getLogger("mifal.merge_parts")


def planned(project: Project, wt: Path, names: list[str], profile: RepoProfile | None) -> list[tuple[str, list[PartCommand]]]:
    """[(kind, rows)] of the lint and typecheck rows of the tree at `wt` that the profile's command and its known parts do not
    reach, with changed files in `names`. Reads files only; an error gives no extras."""
    if profile is None or not profile.parts:
        return []
    try:
        det = {k: DetectedCommand(command=c.command, confidence=c.confidence) for k, c in profile.commands.items() if c.command.strip()}
        rows = part_checks.refresh_rows(profile.parts, wt, det)
        out = []
        for kind in ("lint", "typecheck"):
            cmd = profile.commands.get(kind)  # type: ignore[call-overload]
            todo = part_checks.uncovered(rows, kind, cmd.command if cmd is not None else "", names, script_parts=profile.parts)
            if todo:
                out.append((kind, todo))
        return out
    except Exception as exc:  # noqa: BLE001 - the stage goes on with the checks of the profile
        log.warning("merge: could not compare the parts of the merged tree: %s", exc)
        return []


async def run(
    project: Project, wt: Path, names: list[str], kind: str, rows: list[PartCommand], env: dict[str, str], timeout_s: int,
) -> tuple[str | None, bool]:
    """(failure text or None, timed out). A tool that is not installed here is skipped, as for the profile's commands."""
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
