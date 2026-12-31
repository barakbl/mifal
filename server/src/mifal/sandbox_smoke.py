"""The smoke suite of one commit, run against a sandbox (or prod's own url): shared by the Deploy screen's Verify
(`deploy_manager`) and the sandbox stage of a verify run (`runtime/verify.py`)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Literal

import yaml

from .config import Project
from .prod import CONFIG, prod_dir
from .smoke.models import SmokeReport
from .smoke.runner import run_smoke
from .smoke_card import snapshot
from .vcs.git import GitCli


def smoke_in_snapshot(
    project: Project, git: GitCli, sha: str, out_dir: Path, url: str | None, ticket: str | None = None,
    toggle: str | None = None, suites: list[Literal["api", "flows", "ticket"]] | None = None,
) -> SmokeReport:
    """Run the smoke suite of commit `sha` against `url` (None: prod's own url). With a `toggle`, both passes run.
    A `url` is a sandbox: prod's `toggles_base` is dropped, so the smoke never touches prod's toggles."""
    with tempfile.TemporaryDirectory(prefix="mifal-deploy-smoke-") as tmp:
        root = Path(tmp)
        snapshot(git, sha, root)
        src = prod_dir(project) / CONFIG
        raw: dict = {}
        if src.is_file():
            loaded = yaml.safe_load(src.read_text(encoding="utf-8"))
            raw = {k: v for k, v in loaded.items() if v is not None} if isinstance(loaded, dict) else {}
        if url is not None:
            raw["url"] = url
            raw.pop("toggles_base", None)
        (root / ".mifal" / "prod").mkdir(parents=True)
        (root / ".mifal" / "prod" / CONFIG).write_text(yaml.safe_dump(raw), encoding="utf-8")
        from .runtime.executor import load_allowed_env

        return run_smoke(
            root, out_dir, repo=project.root.name, ticket=ticket, toggle=toggle, suites=suites,
            env=load_allowed_env(project), project=project,
        )
