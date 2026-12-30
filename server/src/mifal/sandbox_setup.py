"""The sandbox setup wizard (issue #637, docs/sandbox.md): a read-only agent explores the repo and drafts a whole sandbox;
mifal (not the agent) proves the draft in a temporary folder (`up`, wait for the URL, smoke, `down`) and, when the person
presses Apply, writes `.mifal/sandbox/<name>/`.

Stateless like `prod_setup.py`: the client sends the conversation and the current draft. Secret VALUES never go through
the wizard: only variable NAMES (`env`), the reply and the draft are redacted, and a draft that holds an allowed value is
refused."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import shutil
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import yaml
from pydantic import BaseModel, Field, ValidationError

from . import sandbox, sandbox_ssh, settings as settings_mod, yamlio
from .config import Project
from .runtime.paths import OUTPUT_MD, PROMPT_MD
from .runtime.ports import AgentRequest, AgentResult, AgentRunner
from .runtime.redact import Redactor
from .runtime.roles import READ_ONLY_TOOLS, _schema_of
from .runtime.trace import TraceWriter
from .schemas import (
    RuntimeSettings, SandboxApplyRequest, SandboxApplyResult, SandboxConfig, SandboxDraft, SandboxJobRef,
    SandboxProofJob, SandboxSetupChatRequest, SandboxSetupChatResponse, SandboxTestResult, SshSpec,
)
from .util import atomic_write
from .vcs.git import GitCli, GitError

if TYPE_CHECKING:
    from .hub import RepoContext

log = logging.getLogger("mifal.sandbox_setup")

CHAT_MAX_TURNS = 12
CHAT_TIMEOUT_S = 300
CHAT_BUDGET_USD = 0.5
CHAT_TICKET = "sandbox-setup"
_KEEP_RUNS = 20
_KEEP_JOBS = 20
ENV_ALLOW_CAP = 50

SYSTEM_PROMPT = (
    "You are a release engineer helping a person set up a SANDBOX for a repository in mifal. A sandbox is a staging place "
    "on the way to production: the Deploy screen's Verify and the verify stage after a merge start a commit there, "
    "smoke-test it, and stop it. It is the folder `.mifal/sandbox/<name>/` with `sandbox.sh` (`up <sha> <worktree>`, "
    "`down`, `status`, `logs`: each prints ONE JSON object on stdout, {\"status\": \"ok\"|\"failed\", \"url\": ..., "
    "\"summary\": ..., \"logs_hint\": ...}) and `sandbox.yaml` (`kind`, `url` that may contain {port}, "
    "`ready_timeout_s`, `env`). mifal picks a free port and gives it to the script as `MIFAL_SANDBOX_PORT` (also "
    "`MIFAL_SANDBOX_URL`, `MIFAL_SANDBOX_DIR`); the app must listen there. `down` must remove everything `up` started.\n\n"
    "You can read the repository. Explore it first: Dockerfile, compose files, Makefile, package scripts, the repo's "
    "how-to-run notes (README, docs/), `.env.example`, health routes, seed and migration commands. Never read "
    "`.mifal/sandbox/` or `.mifal/prod/`.\n\n"
    "Each turn you get the conversation and the current draft. Answer with:\n"
    "- `draft`: the WHOLE sandbox, starting from the draft you were given: `name`, `kind` (`local` or `ssh`), `template` "
    "(`process` for one command, `compose` for docker compose), `sandbox_sh` (the full script; for the `process` template "
    "you may leave it empty and put the start command in `files` as `start.cmd`: mifal then uses its process script), "
    "`url`, `ready_timeout_s`, `env` (variable NAMES the app needs), `seed_command` (how to seed data, if any), `files` "
    "(other files of the folder by plain name) and `reasons`: one short line per choice (`key`, `text`) citing the file "
    "you found it in.\n"
    "- `reply`: a short friendly message about what you drafted or changed, and what the person should put in `.env`.\n"
    "- `ready`: true when the draft is complete enough to be proven.\n"
    "For `kind: ssh` the host details (`ssh`) are fixed by the person: leave them as given. The script runs on THIS "
    "machine and drives the host with `$MIFAL_SANDBOX_HOST`, `$MIFAL_SANDBOX_SSH_OPTS`, `$MIFAL_SANDBOX_REMOTE_DIR` and "
    "`$MIFAL_SANDBOX_PORT`, as in mifal's `ssh-process.sh.example`.\n"
    "NEVER ask for, write or repeat a secret value (token, password, key). Give the variable NAME in `env` and tell the "
    "person to put the value in the repo's `.env`. Answer only through the structured output."
)


class _Output(BaseModel):
    reply: str
    #: validated as `SandboxDraft` afterwards; a bad shape keeps the draft the client sent
    draft: dict[str, Any] = Field(default_factory=dict)
    ready: bool = False


OUTPUT_SCHEMA: dict[str, Any] = _schema_of(_Output)


class SandboxSetupError(RuntimeError):
    """The agent run failed or returned something unusable."""


class SandboxDraftInvalid(sandbox.SandboxError):
    """The draft cannot be written or proven as it is."""


class SandboxExists(sandbox.SandboxError):
    """The sandbox exists and `overwrite` was not set."""


# -- the draft as files ---------------------------------------------------------------------------------


def render_files(draft: SandboxDraft) -> dict[str, str]:
    """The folder of the draft: file name -> text. `sandbox.yaml` is built from the fields."""
    script = draft.sandbox_sh
    if not script.strip() and draft.template == "process" and "start.cmd" in draft.files:
        script = sandbox._MIGRATED_SCRIPT
    conf: dict[str, Any] = {"kind": draft.kind, "url": draft.url, "ready_timeout_s": draft.ready_timeout_s}
    if draft.env:
        conf["env"] = list(draft.env)
    if draft.kind == "ssh" and draft.ssh is not None:
        spec = draft.ssh
        for key in ("host", "user", "ssh_port", "identity_file", "remote_dir", "remote_port"):
            value = getattr(spec, key)
            if value not in ("", None):
                conf[key] = value
        conf["min_disk_mb"] = spec.min_disk_mb
    out = {sandbox.SCRIPT: script, sandbox.CONFIG: yaml.safe_dump(conf, sort_keys=False)}
    if draft.seed_command.strip():
        out["seed.cmd"] = draft.seed_command.rstrip() + "\n"
    out.update(draft.files)
    return out


def draft_hash(draft: SandboxDraft) -> str:
    return hashlib.sha256(json.dumps(draft.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:16]


def validate_draft(project: Project, draft: SandboxDraft) -> dict[str, str]:
    """The files of the draft, or `SandboxDraftInvalid` with a reason a person can act on."""
    if draft.kind == "ssh" and draft.ssh is None:
        raise SandboxDraftInvalid("the draft has no host details")
    files = render_files(draft)
    if not files[sandbox.SCRIPT].strip():
        raise SandboxDraftInvalid("the draft has no sandbox.sh (or a start.cmd for the process template)")
    if not draft.url.strip():
        raise SandboxDraftInvalid("the draft has no url")
    try:
        SandboxConfig.model_validate(yaml.safe_load(files[sandbox.CONFIG]))
    except ValidationError as exc:
        first = exc.errors()[0]
        raise SandboxDraftInvalid(f"sandbox.yaml: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from exc
    red = sandbox.redactor(project)
    for fname, text in files.items():
        if red.text(text) != text:
            raise SandboxDraftInvalid(f"{fname} contains a secret value: keep secrets in .env and use the variable name")
    for name in draft.env:
        if red.text(name) != name:
            raise SandboxDraftInvalid("a variable name looks like a secret value: give the NAME, keep the value in .env")
    return files


def _write_folder(dest: Path, files: dict[str, str]) -> None:
    for fname, text in files.items():
        path = dest / fname
        atomic_write(path, text)
        if fname == sandbox.SCRIPT:
            path.chmod(0o755)


def _redact_draft(draft: SandboxDraft, red: Redactor) -> SandboxDraft:
    return draft.model_copy(update={
        "sandbox_sh": red.text(draft.sandbox_sh), "url": red.text(draft.url), "seed_command": red.text(draft.seed_command),
        "files": {k: red.text(v) for k, v in draft.files.items()},
        "reasons": [r.model_copy(update={"text": red.text(r.text)}) for r in draft.reasons],
    })


# -- the chat -------------------------------------------------------------------------------------------


def existing_brief(project: Project, name: str) -> str:
    """Repair / Edit: the files of the sandbox and its last failure, for the agent's brief."""
    parts = [f"# The existing sandbox `{name}`"]
    folder = sandbox.sandbox_dir(project, name)
    red = sandbox.redactor(project)
    if not folder.is_dir():
        return parts[0] + "\n\nIt does not exist (any more)."
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name not in ("data",):
            try:
                text = path.read_text(encoding="utf-8")[:20_000]
            except (OSError, UnicodeDecodeError):
                continue
            parts.append(f"## {path.name}\n```\n{red.text(text)}\n```")
    last = sandbox.last_test_of(project, name)
    if last is not None and not last.ok:
        parts.append(
            f"# Its last failure\n{red.text(last.summary)}\n```\n{red.text(last.log_tail or last.logs_hint or '')[-3000:]}\n```"
        )
    return "\n\n".join(parts)


def build_prompt(project: Project, req: SandboxSetupChatRequest) -> str:
    parts = ["# Current draft", "```json\n" + json.dumps(req.draft.model_dump(mode="json"), indent=1) + "\n```"]
    if req.repair is not None:
        parts.append(existing_brief(project, req.repair.name))
    if req.messages:
        parts.append("# Conversation")
        parts += [f"{'Person' if m.role == 'user' else 'You'}: {m.content}" for m in req.messages]
    else:
        parts.append("The person just started the wizard: explore the repository, then draft the whole sandbox.")
    return "\n\n".join(parts)


def _prune(root: Path, keep: int) -> None:
    runs = sorted((p for p in root.iterdir() if p.is_dir() and p.name != "jobs"), key=lambda p: p.stat().st_mtime)
    for old in runs[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


def _ssh_of(project: Project, req: SandboxSetupChatRequest) -> SshSpec | None:
    """The host details of the person's draft; Edit/Repair of an ssh sandbox starts from its `sandbox.yaml`."""
    if req.draft.ssh is not None or req.repair is None:
        return req.draft.ssh
    try:
        cfg = sandbox.load_config(project, req.repair.name)
        if cfg.kind != "ssh":
            return None
        return SshSpec(
            host=cfg.host, user=cfg.user, ssh_port=cfg.ssh_port, identity_file=cfg.identity_file,
            remote_dir=cfg.remote_dir, remote_port=cfg.remote_port, min_disk_mb=cfg.min_disk_mb,
        )
    except (sandbox.SandboxError, ValidationError, ValueError, OSError):
        return None


async def run_sandbox_setup_chat(
    project: Project, settings: RuntimeSettings, agents: AgentRunner, req: SandboxSetupChatRequest
) -> SandboxSetupChatResponse:
    """One agent call. Raises `SandboxSetupError` when the agent fails or its output does not validate."""
    root = project.root / ".mifal" / "runtime" / CHAT_TICKET
    run_dir = root / uuid.uuid4().hex[:12]
    run_dir.mkdir(parents=True, exist_ok=True)
    red = sandbox.redactor(project)
    prompt = build_prompt(project, req)
    red.write_text(run_dir / PROMPT_MD, SYSTEM_PROMPT + "\n\n---\n\n" + prompt)
    writer = TraceWriter(run_dir, red)
    try:
        areq = AgentRequest(
            step_dir=run_dir, cwd=project.root, role="planner", agent_file=None, node_name="Sandbox setup",
            system_prompt=SYSTEM_PROMPT, prompt=prompt, model=settings.default_model, tools=list(READ_ONLY_TOOLS),
            max_turns=CHAT_MAX_TURNS, timeout_s=CHAT_TIMEOUT_S, max_budget_usd=CHAT_BUDGET_USD,
            output_schema=OUTPUT_SCHEMA, effort="low", ticket=CHAT_TICKET,
        )
        result: AgentResult = await agents.run(areq, writer.sink)
    finally:
        writer.close()
    try:
        _prune(root, _KEEP_RUNS)
    except OSError as exc:  # housekeeping only
        log.info("sandbox setup: cannot prune old runs: %s", exc)
    if result.status != "ok":
        raise SandboxSetupError(result.error or f"The planner ended with status {result.status}")
    try:
        out = _Output.model_validate(result.structured or {})
    except ValidationError as exc:
        raise SandboxSetupError("The planner returned an answer that could not be read") from exc
    red.write_text(run_dir / OUTPUT_MD, out.reply)
    try:
        proposed = SandboxDraft.model_validate(out.draft)
    except ValidationError:
        log.info("sandbox setup: dropping a draft that does not validate")
        proposed = req.draft
    ssh = _ssh_of(project, req)
    kind = "ssh" if ssh is not None and req.draft.ssh is None else req.draft.kind  # Edit/Repair of an ssh sandbox
    proposed = proposed.model_copy(update={"kind": kind, "ssh": ssh})
    return SandboxSetupChatResponse(
        reply=red.text(out.reply).strip() or "Let's set up a sandbox.", draft=_redact_draft(proposed, red), ready=out.ready,
    )


# -- the proof ------------------------------------------------------------------------------------------


def jobs_dir(project: Project) -> Path:
    return project.mifal_dir / "runtime" / CHAT_TICKET / "jobs"


_JOB_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z(?:-[0-9]{1,3})?$")
_lock = threading.Lock()
_running: dict[str, str] = {}  # str(project.root) -> id of the proof in flight


def _now_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _save(project: Project, job: SandboxProofJob) -> None:
    atomic_write(jobs_dir(project) / job.id / "state.json", job.model_dump_json())


def get_proof(project: Project, job_id: str) -> SandboxProofJob | None:
    """The job, or None. A job that says `running` while no thread of this server runs it was cut off."""
    if not _JOB_ID_RE.match(job_id):
        return None
    # Ask whether the thread lives BEFORE reading the file: the thread saves its final state and only then leaves
    # `_running`, so "not alive" means the final state is already on disk (the other order read a stale `running`).
    with _lock:
        alive = _running.get(str(project.root)) == job_id
    try:
        job = SandboxProofJob.model_validate_json((jobs_dir(project) / job_id / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if job.state == "running" and not alive:
        job = job.model_copy(update={"state": "failed", "phase": "done", "summary": "the proof was interrupted"})
    return job


def _prune_jobs(project: Project) -> None:
    root = jobs_dir(project)
    dirs = sorted(p for p in root.iterdir() if p.is_dir())
    for old in dirs[:-_KEEP_JOBS]:
        shutil.rmtree(old, ignore_errors=True)


def start_proof(ctx: RepoContext, draft: SandboxDraft) -> SandboxProofJob:
    """Validate the draft and prove it on a background thread. `SandboxBusy` while another proof of the repo runs."""
    project = ctx.project
    validate_draft(project, draft)
    key = str(project.root)
    with _lock:
        if key in _running:
            raise sandbox.SandboxBusy("a proof is already running")
        job_id, n = _now_id(), 2
        while (jobs_dir(project) / job_id).exists():
            job_id, n = f"{_now_id()}-{n}", n + 1
        _running[key] = job_id
    job = SandboxProofJob(
        id=job_id, state="running", phase="up", draft_hash=draft_hash(draft), started_at=sandbox.now(),
    )
    try:
        _save(project, job)
        thread = threading.Thread(target=_proof_thread, args=(ctx, job, draft), name=f"mifal-sandbox-proof-{job_id}", daemon=True)
        thread.start()
    except BaseException:
        with _lock:
            _running.pop(key, None)
        raise
    return job


def _proof_thread(ctx: RepoContext, job: SandboxProofJob, draft: SandboxDraft) -> None:
    project = ctx.project
    try:
        final = _prove(ctx, job, draft)
    except Exception as exc:  # noqa: BLE001 - the job must end with a reason
        log.exception("sandbox proof %s crashed", job.id)
        final = job.model_copy(update={"state": "failed", "phase": "done", "summary": f"the proof crashed: {type(exc).__name__}: {exc}"})
    try:
        # the list status and Repair read the last result under the sandbox's name.
        # Written before the final state on purpose: the state is the "done" signal,
        # so everything it implies must already be on disk when it flips.
        sandbox.record_last_test(project, draft.name, SandboxTestResult(
            ok=final.state == "passed", status="ok" if final.state == "passed" else "failed",
            summary=final.summary, log_tail=final.log_tail,
        ))
        _save(project, final)
        with contextlib.suppress(OSError):
            _prune_jobs(project)
    finally:
        with _lock:
            _running.pop(str(project.root), None)


def _prove(ctx: RepoContext, job: SandboxProofJob, draft: SandboxDraft) -> SandboxProofJob:
    from . import deploy_manager
    from .repo_base import base_branch_of
    from .smoke_card import _ref_of

    project = ctx.project

    def failed(summary: str, tail: str = "", smoke: str = "") -> SandboxProofJob:
        return job.model_copy(update={
            "state": "failed", "phase": "done", "summary": summary, "log_tail": tail[-sandbox.LOGS_CAP:], "smoke": smoke,
        })

    def phase(name: str) -> None:
        job.phase = name
        with contextlib.suppress(OSError):
            _save(project, job)

    files = validate_draft(project, draft)
    cfg = SandboxConfig.model_validate(yaml.safe_load(files[sandbox.CONFIG]))
    if cfg.kind == "ssh":
        access = sandbox_ssh.check_access(cfg, sandbox.redactor(project, cfg))
        if not access.ok:
            return failed(access.summary, access.hint)
    tmp = Path(tempfile.mkdtemp(prefix="mifal-sandbox-proof-"))
    folder, work = tmp / "sandbox" / draft.name, tmp / "src"
    git = GitCli(project.root)
    lines: list[str] = []
    target: sandbox.Target | None = None
    started = time.monotonic()
    try:
        github = ctx.runtime.ports.github if ctx.runtime is not None else None
        git, ref = _ref_of(project, github)
        if not ref:
            return failed(f"the default branch {base_branch_of(project, github)} does not exist yet")
        sha = git.rev_parse(ref)
        _write_folder(folder, files)
        git.ensure_detached_worktree(work, sha)
        target = sandbox.new_target(project, draft.name, cfg, folder)
        res = sandbox.start_and_wait(project, target, sha, work, lines.append)
        red = sandbox.redactor(project, cfg)
        if res.status != "ok":
            return failed(res.summary or "the sandbox did not come up", red.text("\n".join(lines)))
        smoke = ""
        if git.list_files(sha, "smoke"):
            phase("smoke")
            report = deploy_manager._smoke_suite(project, git, sha, tmp / "smoke", target.url)
            ok, smoke = deploy_manager._smoke_ok(report)
            if not ok:
                return failed(smoke, red.text(sandbox.logs_text(project, target)), smoke)
        summary = f"ready in {time.monotonic() - started:.0f}s" + (f"; {smoke}" if smoke else "")
        return job.model_copy(update={
            "state": "passed", "phase": "done", "summary": summary, "smoke": smoke,
            "log_tail": red.text(sandbox.logs_text(project, target)),
        })
    except (GitError, sandbox.SandboxError) as exc:
        return failed(str(exc), "\n".join(lines))
    finally:
        phase("down")
        if target is not None:
            with contextlib.suppress(Exception):
                sandbox.bring_down(project, target)
        with contextlib.suppress(Exception):
            git.remove_worktree(work)
        shutil.rmtree(tmp, ignore_errors=True)


# -- apply ----------------------------------------------------------------------------------------------


def apply_setup(project: Project, engine: Any, req: SandboxApplyRequest,
                in_use_by: Callable[[str], str] = lambda name: "") -> SandboxApplyResult:
    """Write the confirmed draft as `.mifal/sandbox/<name>/`: sandbox.sh (executable), sandbox.yaml, seed.cmd and the
    extra files, the names into `env_allow`, git-exclude, and the default when it is the first sandbox. An existing sandbox
    needs `overwrite` (its `data/` and the keys of its sandbox.yaml that the draft does not know are kept)."""
    draft = req.draft
    files = validate_draft(project, draft)
    repo = settings_mod.load_repo_settings(project)
    merged = list(dict.fromkeys([*repo.env_allow, *draft.env]))
    if len(merged) > ENV_ALLOW_CAP:
        raise SandboxDraftInvalid(f"env_allow would exceed {ENV_ALLOW_CAP} names")
    dest = sandbox.sandbox_dir(project, draft.name)
    exists = dest.is_dir()
    if exists and not req.overwrite:
        raise SandboxExists(f"sandbox {draft.name} already exists")
    first = not sandbox.names(project)
    user = in_use_by(draft.name) if exists else ""
    if user:
        raise sandbox.SandboxBusy(f"sandbox {draft.name} is in use by {user}")
    sandbox.acquire(project, draft.name, SandboxJobRef(holder="setup apply", kind="apply", started_at=sandbox.now()), wait_s=0)
    try:
        if exists:
            old = dest / sandbox.CONFIG
            with contextlib.suppress(OSError, yaml.YAMLError):
                extra = yamlio.load(old.read_text(encoding="utf-8"))
                if isinstance(extra, dict):
                    conf = yaml.safe_load(files[sandbox.CONFIG])
                    files[sandbox.CONFIG] = yaml.safe_dump({**extra, **conf}, sort_keys=False)
            if "seed.cmd" not in files:
                (dest / "seed.cmd").unlink(missing_ok=True)
        dest.mkdir(parents=True, exist_ok=True)
        _write_folder(dest, files)
    finally:
        sandbox.release(project, draft.name)
    if merged != repo.env_allow:
        settings_mod.save_repo_settings(project, repo.model_copy(update={"env_allow": merged}))
    sandbox.ensure_excluded(project)
    if first:
        sandbox.set_default(project, engine, draft.name)
    return SandboxApplyResult(
        written=[f".mifal/sandbox/{draft.name}/{n}" for n in files], env_allow=merged, default=first,
    )
