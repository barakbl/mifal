"""The publish workflow's records, settings and stage (docs/publish.md).

A publish is a folder `.mifal/runtime/publish/<id>/` with `publish.json` and the staged files in `files/`. The
`publish` board stages them into the worktree (`publish-stage.sh`), the path guard checks the diff
(`publish-guard.sh`, `publish_guard.py`) and the merge line merges the PR with no review.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from .runtime import states
from .config import Project
from .schemas import MergeRules, PublishItem, PublishMode, PublishSettings, PublishState, check_relative_path
from .util import atomic_write, iso
from .vcs import git_safe

if TYPE_CHECKING:
    from .hub import RepoContext

BOARD_ID = "publish"
MARKER = "<!-- mifal:publish {id} -->"
RECORD_FILE = "publish.json"
FILES_DIR = "files"
#: serialises "is a publish active for this target" with creating the record
LOCK = threading.Lock()


class PublishRecord(BaseModel):
    id: str
    target: str
    dir: str
    base: str
    title: str
    remove: bool = False
    #: the staged files are added into the target folder, which is not emptied first (index pages of a folder other
    #: publishes own: design_published.py)
    merge: bool = False
    issue: int | None = None
    created_at: str
    #: the end state once it is known (a merged PR does not change back): "live" | "removed"
    final: str | None = None


def folder_of(project_root: Path) -> Path:
    return project_root / ".mifal" / "runtime" / "publish"


def root_of(project: Project) -> Path:
    return folder_of(project.root)


def new_id() -> str:
    return "p" + secrets.token_hex(5)


def save(project: Project, rec: PublishRecord) -> None:
    folder = root_of(project) / rec.id
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / RECORD_FILE, rec.model_dump_json(indent=2))


def records(project: Project) -> list[PublishRecord]:
    """Every record, oldest first."""
    out: list[PublishRecord] = []
    root = root_of(project)
    if not root.is_dir():
        return out
    for path in sorted(root.glob(f"*/{RECORD_FILE}")):
        try:
            out.append(PublishRecord.model_validate_json(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue  # a record cut short by a crash: not a publish
    return sorted(out, key=lambda r: r.created_at)


def record_for_issue(project_root: Path, issue: str | int) -> PublishRecord | None:
    """The record of publish issue `issue` (a check knows only the ticket number)."""
    folder = folder_of(project_root)
    for path in sorted(folder.glob(f"*/{RECORD_FILE}")) if folder.is_dir() else []:
        try:
            rec = PublishRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if rec.issue is not None and str(rec.issue) == str(issue):
            return rec
    return None


# ---- state -----------------------------------------------------------------------------------------------------


def state_of(ctx: "RepoContext", rec: PublishRecord) -> PublishState:
    """`publishing` until the PR merged: then `live` (or `removed` for an unpublish); `failed` when the run or the
    merge failed or the issue was closed without a merge."""
    if rec.final in ("live", "removed"):
        return rec.final  # type: ignore[return-value]
    if rec.issue is None:
        return "publishing"
    rt = ctx.runtime
    hub = rt.ports.github if rt is not None else None
    if hub is not None:
        try:
            pr = hub.find_pr(f"mifal/issue-{rec.issue}")
        except Exception:  # noqa: BLE001 - GitHub unreachable: say what the local files say
            pr = None
        if pr is not None and pr.state == "merged":
            rec.final = "removed" if rec.remove else "live"
            save(ctx.project, rec)
            return rec.final  # type: ignore[return-value]
        try:
            closed = hub.get_issue(rec.issue).state == "closed"
        except Exception:  # noqa: BLE001
            closed = False
        if closed:
            return "failed"
    return "failed" if _local_failure(ctx.project, rec.issue) else "publishing"


def _latest_status(folder: Path, pattern: str) -> str | None:
    files = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    if not files:
        return None
    try:
        return str(json.loads(files[-1].read_text(encoding="utf-8")).get("status"))
    except (OSError, ValueError):
        return None


def _local_failure(project: Project, issue: int) -> bool:
    """The last run, or the last merge stage, of the issue ended badly."""
    ticket = project.mifal_dir / "runtime" / str(issue)
    run = _latest_status(ticket / "runs", "*/run.json")
    if states.is_failed_or_cancelled(run):
        return True
    stage = _latest_status(ticket / "merge" / "stages", "*.json")
    return states.is_failed_or_cancelled(stage)


def has_active(ctx: "RepoContext", target: str) -> bool:
    return any(r.target == target and state_of(ctx, r) == "publishing" for r in records(ctx.project))


class AlreadyActive(RuntimeError):
    """A publish of the target is still running."""


def reserve(ctx: "RepoContext", rec: PublishRecord, source: Path | None) -> None:
    """Write the record and copy `source` into it, unless a publish of the target is active (`AlreadyActive`)."""
    with LOCK:
        if has_active(ctx, rec.target):
            raise AlreadyActive(f"A publish of {rec.target} is already running")
        if source is not None:
            shutil.copytree(source, root_of(ctx.project) / rec.id / FILES_DIR, symlinks=True)
        save(ctx.project, rec)


def url_for(settings: PublishSettings, target: str) -> str | None:
    if not settings.base_url:
        return None
    return settings.base_url.rstrip("/") + "/" + target.strip("/") + "/"


def items(ctx: "RepoContext", settings: PublishSettings) -> list[PublishItem]:
    out = []
    for r in reversed(records(ctx.project)):
        out.append(PublishItem(id=r.id, target=r.target, issue=r.issue, state=state_of(ctx, r),
                               url=url_for(settings, r.target), remove=r.remove, created_at=r.created_at))
    return out


# ---- settings --------------------------------------------------------------------------------------------------


def folder_on_base(project: Project, base: str, folder: str) -> bool:
    """The folder exists on the base branch (origin first, then the local branch)."""
    for ref in (f"origin/{base}", base):
        try:
            proc = git_safe.run(
                ["git", "-C", str(project.root), "ls-tree", "-d", "--name-only", ref, "--", folder],
                capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            return bool(proc.stdout.strip())
    return False


def effective_mode(project: Project, settings: PublishSettings, base: str) -> tuple[PublishMode, str | None]:
    """(mode, reason when it is `download`): `site` needs the setting and the folder on the base branch."""
    if settings.mode != "site":
        return "download", "Publishing to a site is off in the repo settings (mode: download)."
    if not folder_on_base(project, base, settings.dir):
        return "download", f"The folder {settings.dir}/ does not exist on {base}."
    return "site", None


# ---- the board -------------------------------------------------------------------------------------------------


async def ensure_board(ctx: "RepoContext") -> None:
    """Create the repo's `publish` board from the template the first time, with merge rules `auto` at every level."""
    import asyncio

    from . import merge_manager as mm
    from .checks import scan_checks
    from .initialize import _seed_files, _write_if_absent
    from .schemas import WorkflowMeta
    from .templates import load_template
    from sqlmodel import Session

    assert ctx.runtime is not None
    if ctx.workflows.exists(BOARD_ID) and ctx.workflows.meta(BOARD_ID).active_version is not None:
        return

    def create() -> None:
        for name, text in _seed_files("checks"):  # a repo seeded before this type has no publish checks yet
            if name.startswith("publish-"):
                _write_if_absent(ctx.project.checks_dir / name, text, executable=True)
        with Session(ctx.engine) as session:
            ids = {c.path: c.id for c in scan_checks(ctx.project, session) if c.id}
        if not ctx.workflows.exists(BOARD_ID):
            graph = load_template("publish", ids)
            assert graph is not None
            meta = WorkflowMeta(
                id=BOARD_ID, name="Publish", description="Put static files into the publish folder, no AI reviews",
                type="publish", created_at=iso(datetime.now(timezone.utc)))
            ctx.workflows.create(meta, graph, note="Created from the publish template")
        mm.set_rules(ctx.engine, BOARD_ID, MergeRules(levels={"low": "auto", "medium": "auto", "high": "auto"}))

    await asyncio.to_thread(create)
    await ctx.runtime.set_active_version(BOARD_ID, 1)


# ---- source folders and zips -----------------------------------------------------------------------------------


class BadSource(ValueError):
    """`files_from` is not a folder the API may read."""


def source_folder(project: Project, raw: str) -> Path:
    """`files_from`: a folder under the repo's runtime folder (its worktrees are in there). Never anything else."""
    runtime = (project.mifal_dir / "runtime").resolve()
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise BadSource("files_from must be an absolute folder")
    path = path.resolve()
    if not path.is_relative_to(runtime):
        raise BadSource("files_from must be inside the repo's runtime folder")
    if not path.is_dir():
        raise BadSource("files_from is not a folder")
    return path


def make_zip(src: Path) -> bytes:
    """The regular files under `src` with their relative paths (symlinks are left out)."""
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.rglob("*")):
            if p.is_symlink() or not p.is_file():
                continue
            z.write(p, p.relative_to(src).as_posix())
    return buf.getvalue()


# ---- chat reports ----------------------------------------------------------------------------------------------


def report_target(ctx: "RepoContext", settings: PublishSettings, base: str, title: str, today: str) -> str:
    """`reports/<today>-<slug>`; `-2`, `-3`... when a publish of it exists (not removed or failed) or the folder is on `base`."""
    from .report_html import slugify

    name = f"{today}-{slugify(title)}"
    taken = {r.target for r in records(ctx.project) if not r.remove and state_of(ctx, r) in ("publishing", "live")}
    target, n = f"reports/{name}", 1
    while target in taken or folder_on_base(ctx.project, base, f"{settings.dir}/{target}"):
        n += 1
        target = f"reports/{name}-{n}"
    return target


def write_report(project: Project, title: str, markdown: str, today: str) -> Path:
    """Render the report into a fresh `<runtime>/publish-src/<id>/index.html`; returns the folder."""
    from .report_html import render_page

    folder = project.mifal_dir / "runtime" / "publish-src" / new_id()
    folder.mkdir(parents=True)
    atomic_write(folder / "index.html", render_page(title, markdown, today))
    return folder


# ---- the stage -------------------------------------------------------------------------------------------------


def _wt_git(worktree: Path, *args: str) -> str:
    proc = git_safe.run(["git", "-C", str(worktree), *args], capture_output=True, text=True, timeout=120,
                          stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout


def stage(project_root: Path, ticket: str, worktree: Path) -> str:
    """Copy the staged files into `<dir>/<target>/` of `worktree` (or remove that folder) and commit.
    Returns the summary; raises RuntimeError / ValueError with the reason."""
    rec = record_for_issue(project_root, ticket)
    if rec is None:
        raise RuntimeError(f"No publish record for issue #{ticket}")
    check_relative_path(rec.dir)
    check_relative_path(rec.target)
    rel = f"{rec.dir}/{rec.target}"
    dest = worktree / rel
    folder = (worktree / rec.dir).resolve()
    if not folder.is_relative_to(worktree.resolve()) or (worktree / rec.dir).is_symlink():
        raise ValueError(f"{rec.dir} leaves the worktree")
    existed = dest.exists() or dest.is_symlink()
    if rec.remove and not existed:
        raise RuntimeError(f"Nothing changes in {rel}/: it does not exist.")
    if dest.is_symlink():
        dest.unlink()
    elif dest.exists() and not (rec.merge and not rec.remove):
        shutil.rmtree(dest)
    if not rec.remove:
        src = folder_of(project_root) / rec.id / FILES_DIR
        if not src.is_dir():
            raise RuntimeError("The staged files are gone")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest, symlinks=True, dirs_exist_ok=rec.merge)
    _wt_git(worktree, "add", "-A", "--", rec.dir)  # the folder, not the target: a removed target is no pathspec
    if not _wt_git(worktree, "diff", "--cached", "--name-only", "--", rel).strip():
        if rec.merge and not rec.remove:  # a retried index publish: the pages are already there
            return f"Nothing to change in {rel}/: it is already up to date."
        raise RuntimeError(f"Nothing changes in {rel}/: " + ("it does not exist." if rec.remove else "it is already published."))
    ident = [] if _wt_git(worktree, "config", "user.email").strip() else ["-c", "user.name=mifal", "-c", "user.email=mifal@users.noreply.github.com"]
    _wt_git(worktree, *ident, "commit", "-q", "-m", rec.title)
    return f"{'Removed' if rec.remove else 'Staged'} {rel}/"


def main(argv: list[str]) -> int:
    """`python -m mifal.publish stage`: the `publish-stage.sh` check. Prints the check JSON."""
    try:
        summary = stage(Path(os.environ["MIFAL_PROJECT"]), os.environ["MIFAL_TICKET"], Path(os.environ["MIFAL_WORKTREE"]))
        print(json.dumps({"status": "pass", "summary": summary}))
    except KeyError as exc:
        print(json.dumps({"status": "fail", "category": "environment", "summary": f"{exc.args[0]} is not set"}))
    except (RuntimeError, ValueError, OSError) as exc:
        print(json.dumps({"status": "fail", "category": "code", "summary": str(exc)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
