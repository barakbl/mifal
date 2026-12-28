"""Start, survey and approve a safety net (docs/safety-net.md).

A net is an umbrella issue plus a record at `<repo>/.mifal/net/<issue>.json` (state, scope, survey). At most one net
runs per repo. Approval writes the `net:` block of `.mifal/config.yaml` and opens the harness child ticket."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Any

from . import yamlio
from .config import Project
from .net_config import NetConfigError, load_net_config
from .net_survey import run_survey
from .workflows import WorkflowStore, claim_label
from .schemas import ApproveNetRequest, NetConfig, NetTargets, NetView, StartNetRequest, Survey

log = logging.getLogger("mifal.net")

UMBRELLA_LABEL = "safety-net"
HARNESS_LABEL = "safety-net-harness"
#: the workflow the harness child ticket runs on (`seeds/templates/dev/lean.yaml`); without it the repo's default one runs it
LEAN_WORKFLOW_ID = "lean"


_live: set[tuple[str, int]] = set()  # (repo root, issue) with a survey running in this process
_lock = threading.RLock()  # start / retry / approve / close: one at a time


class NetError(Exception):
    """A net request that cannot be served: `status` and `reason` are what the API answers."""

    def __init__(self, status: int, detail: str, reason: str, **extra: object) -> None:
        super().__init__(detail)
        self.status, self.detail, self.reason, self.extra = status, detail, reason, extra


class NetService:
    def __init__(self, project: Project, github: Any) -> None:
        self.project = project
        self.github = github

    @property
    def _dir(self) -> Path:
        return self.project.mifal_dir / "net"

    # -- store -----------------------------------------------------------------------------
    def _save(self, view: NetView) -> NetView:
        self._dir.mkdir(parents=True, exist_ok=True)
        # a tmp name of its own: two writers of one record (a survey and a `get()` that saw it as dead) never share a file
        tmp = self._dir / f"{view.issue}.json.{uuid.uuid4().hex}.tmp"
        try:
            tmp.write_text(view.model_dump_json(indent=1), encoding="utf-8")
            tmp.replace(self._dir / f"{view.issue}.json")
        except OSError:
            tmp.unlink(missing_ok=True)
            raise
        return view

    def _read(self, issue: int) -> NetView:
        path = self._dir / f"{issue}.json"
        if not path.is_file():
            raise NetError(404, f"no safety net on #{issue}", "not_a_net")
        try:
            return NetView.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except ValueError as exc:
            raise NetError(500, f"the net record of #{issue} is unreadable: {exc}", "bad_record") from exc

    def get(self, issue: int) -> NetView:
        view = self._read(issue)
        if view.state == "surveying" and (str(self.project.root), issue) not in _live:
            # a survey saves its final record while still live, so once the key is not live a re-read is final: the
            # survey may have finished between the first read and the check, and its record must not be overwritten
            view = self._read(issue)
        if view.state == "surveying" and (str(self.project.root), issue) not in _live:
            # the server stopped mid-survey: no job is running it any more, so it failed (and can be retried)
            view = self._save(view.model_copy(update={"state": "failed", "survey": Survey(reason="The survey was interrupted (the server stopped). Retry it.")}))
        return view

    def list(self) -> list[NetView]:
        if not self._dir.is_dir():
            return []
        stems = sorted(int(p.stem) for p in self._dir.glob("*.json") if p.stem.isdigit())
        return [self.get(n) for n in stems]

    def running(self) -> NetView | None:
        return next((n for n in self.list() if n.state not in ("failed", "closed")), None)

    def _fresh_config(self) -> dict[str, Any]:
        path = self.project.config_path
        loaded = yamlio.load(path.read_text(encoding="utf-8")) if path.is_file() else None
        return loaded if isinstance(loaded, dict) else dict(self.project.config)

    def _config(self) -> NetConfig:
        try:
            return load_net_config(self._fresh_config())
        except NetConfigError as exc:
            raise NetError(422, str(exc), "bad_net_config") from exc

    # -- actions ---------------------------------------------------------------------------
    def start(self, req: StartNetRequest) -> NetView:
        with _lock:
            return self._start(req)

    def _start(self, req: StartNetRequest) -> NetView:
        """Open the umbrella, survey, and park at `ready` (or `failed`). The dialog, the `safety-net` label and the
        board move all come through here."""
        if req.scope == "paths" and not req.paths:
            raise NetError(422, "choose at least one path", "no_paths")
        if req.scope == "area" and not req.area.strip():
            raise NetError(422, "choose an area", "no_area")
        cfg = self._config()
        if req.issue is not None and (self._dir / f"{req.issue}.json").is_file():
            return self.get(req.issue)  # a label or a board move seen twice: the net is already there
        current = self.running()
        if current is not None:
            raise NetError(409, "net_running", "net_running", issue=current.issue)
        if req.issue is not None:
            return self._survey(self._adopt(req), cfg)
        what = {"repo": "the whole repo", "paths": ", ".join(req.paths), "area": req.area}[req.scope]
        issue = self.github.create_issue(f"Safety net: {what}", f"Umbrella of the safety net for {what}.", [UMBRELLA_LABEL])
        view = NetView(issue=issue.number, state="surveying", scope=req.scope, paths=req.paths, area=req.area.strip())
        self._save(view)
        return self._survey(view, cfg)

    def _adopt(self, req: StartNetRequest) -> NetView:
        """An existing issue (the `safety-net` label, a board move) becomes the umbrella: no second one is opened."""
        assert req.issue is not None
        try:
            if UMBRELLA_LABEL not in self.github.get_issue(req.issue).labels:
                self.github.add_labels(req.issue, [UMBRELLA_LABEL])  # the label is what marks it as a net's umbrella
        except Exception as exc:  # the GitHub adapters raise their own error types
            raise NetError(502, f"could not read #{req.issue}: {exc}", "github") from exc
        view = NetView(issue=req.issue, state="surveying", scope=req.scope, paths=req.paths, area=req.area.strip())
        return self._save(view)

    def _harness_labels(self) -> list[str]:
        """The harness child's labels: the lean workflow's claim (so `claim_issue` routes it there) when that workflow is
        installed and active, else just the harness label (the repo's default workflow picks it up)."""
        store = WorkflowStore(self.project)
        try:
            lean = store.exists(LEAN_WORKFLOW_ID) and store.active(LEAN_WORKFLOW_ID) is not None
        except Exception:  # an unreadable workflow must not stop the approval
            log.warning("could not read the lean workflow", exc_info=True)
            lean = False
        return [HARNESS_LABEL, claim_label(LEAN_WORKFLOW_ID)] if lean else [HARNESS_LABEL]

    def retry(self, issue: int) -> NetView:
        with _lock:
            view = self.get(issue)
            if view.state != "failed":
                raise NetError(409, "the survey did not fail", "not_failed")
            return self._survey(view.model_copy(update={"state": "surveying"}), self._config())

    def close(self, issue: int) -> NetView:
        """Finish a net (or give it up): it no longer blocks a new one. Its suite and config stay."""
        with _lock:
            view = self.get(issue)
            if view.state == "closed":
                raise NetError(409, "the net is already closed", "already_closed")
            saved = self._save(view.model_copy(update={"state": "closed"}))
            (self._dir / f"{issue}.close-notice").write_text("", encoding="utf-8")  # the driver owes the person one message
            return saved

    def _checked(self, folders: list[str]) -> list[str]:
        """The folders a person typed, as clean repo-relative paths; a folder that is not in the repo is an error."""
        clean: list[str] = []
        for raw in folders:
            f = raw.strip().strip("/")
            if not f:
                continue
            if raw.strip().startswith(("/", "~")) or "\\" in f or ".." in f.split("/"):
                raise NetError(422, f"`{raw}` is not a folder inside the repo", "bad_folder")
            if not (self.project.root / f).is_dir():
                raise NetError(422, f"there is no folder `{f}` in the repo", "no_such_folder")
            if f not in clean:
                clean.append(f)
        return clean

    def set_check_folders(self, issue: int, folders: list[str]) -> NetView:
        """"Check new routes in": the folders the check judges new surfaces in. Empty = the whole repo."""
        clean = self._checked(folders)
        with _lock:
            view = self.get(issue)
            if view.state in ("closed", "failed", "surveying"):
                raise NetError(409, "the net cannot be changed now", "not_changeable")
            return self._save(view.model_copy(update={"check_folders": clean}))

    def _survey(self, view: NetView, cfg: NetConfig) -> NetView:
        only = view.paths if view.scope == "paths" else ([view.area] if view.scope == "area" else [])
        key = (str(self.project.root), view.issue)
        _live.add(key)
        try:
            try:
                self._save(view)
                survey = run_survey(self.project.root, cfg, only)
            except OSError as exc:
                log.warning("survey of #%s failed", view.issue, exc_info=True)
                survey = Survey(reason=f"The survey could not read the repo: {exc}")
            state = "ready" if not survey.reason else "failed"
            # still live while the final record is written: `get()` must not take a finished survey for a dead one
            return self._save(view.model_copy(update={"state": state, "survey": survey}))
        finally:
            _live.discard(key)

    def approve(self, issue: int, req: ApproveNetRequest) -> NetView:
        with _lock:
            return self._approve(issue, req)

    def _approve(self, issue: int, req: ApproveNetRequest) -> NetView:
        view = self.get(issue)
        if view.state == "approved":
            raise NetError(409, "already approved", "already_approved", issue=issue, harness_issue=view.harness_issue)
        if view.state != "ready" or view.survey is None:
            raise NetError(409, "the survey is not ready", "not_ready")
        survey = view.survey
        folders = view.check_folders if req.check_folders is None else self._checked(req.check_folders)  # before anything is written
        targets = req.targets or survey.targets
        plateau = req.plateau_rounds or survey.plateau_rounds
        budget = req.budget_usd or survey.budget_usd
        diffs = survey.allowed_differences if req.allowed_differences is None else [d.strip() for d in req.allowed_differences if d.strip()]
        self._write_config(targets, plateau, budget, diffs)
        harness_issue = view.harness_issue
        if harness_issue is None and survey.harness is not None and survey.harness.action == "build":
            harness_issue = self.github.create_issue(
                f"Safety net harness (umbrella #{issue})",
                f"Build the Playwright harness under `{survey.harness.folder}/` (a `harness.json` manifest, fixtures, "
                f"the runner command) for the safety net #{issue}. One harness per repo; later nets reuse it. To run the same tests against "
                f"more than one program, list them under `targets` in `harness.json` (`{{\"name\": {{\"command\": \"<starts the server>\"}}}}`): "
                f"the runner command is run once per program with `MIFAL_NET_TARGET` (its name) and `MIFAL_NET_SERVER` (that command) set. "
                f"To measure reach per scenario, put `{{scenarios}}` in the reach command.",
                self._harness_labels(),
            ).number
            # save the number first: if linking fails, a retry reuses this ticket instead of opening a second one
            self._save(view.model_copy(update={"harness_issue": harness_issue}))
            self._link(issue, harness_issue)
        survey = survey.model_copy(update={"targets": targets, "plateau_rounds": plateau, "budget_usd": budget, "allowed_differences": diffs})
        return self._save(view.model_copy(update={"state": "approved", "survey": survey, "harness_issue": harness_issue,
                                                  "check_folders": folders}))

    def _link(self, umbrella: int, child: int) -> None:
        """Make the child a sub-issue of the umbrella, as other umbrellas do; a failure is logged, the net goes on."""
        try:
            self.github.add_sub_issue(umbrella, child)
        except Exception:  # the GitHub adapters raise their own error types
            log.warning("could not link #%s under the umbrella #%s", child, umbrella, exc_info=True)

    def _write_config(self, targets: NetTargets, plateau: int, budget: float, diffs: list[str]) -> None:
        cfg = self._fresh_config()
        net = cfg.get("net") if isinstance(cfg.get("net"), dict) else {}
        net.update({"targets": targets.model_dump(), "plateau_rounds": plateau, "budget_usd": budget, "allowed_differences": diffs})
        cfg["net"] = net
        path = self.project.config_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yamlio.dump(cfg), encoding="utf-8")
