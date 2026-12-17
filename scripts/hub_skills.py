#!/usr/bin/env python3
"""Publish mifal's built-in skills to skills-hub.ai, one way only: the repo's SKILL.md is the source (docs/skills.md,
"Built-ins on skills-hub.ai").

Which skills: the keys of `HUB_PUBLISHED_BUILTINS` in server/src/mifal/skills.py (hub slug -> built-in id); the files
are server/src/mifal/seeds/skills/<built-in id>/. mifal reads the same folder, so one edit updates both.

    python3 scripts/hub_skills.py check              # pull requests: is each skill publishable? (no key needed)
    python3 scripts/hub_skills.py publish [--dry-run] # main: publish what is new or has a higher version

For each skill it compares the repo's `version:` with the hub's latest version:

    not on the hub            -> publish it (the first time)
    repo version > hub        -> upload a new version
    same version, same text   -> nothing to do
    same version, other text  -> fail: bump `version:` in SKILL.md
    hub version > repo        -> fail: the hub was changed outside this repo

`publish` needs SKILLS_HUB_API_KEY and runs the official CLI (@skills-hub-ai/cli, pinned) with a throwaway HOME that
holds the key, so it is never on a command line or left on the runner. Standard library only. Exit codes: 0 ok, 1 a skill needs a fix, 2 usage or a
hub error.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_PY = ROOT / "server" / "src" / "mifal" / "skills.py"
SEEDS = ROOT / "server" / "src" / "mifal" / "seeds" / "skills"
API = "https://api.skills-hub.ai/api/v1"
CLI = "@skills-hub-ai/cli@0.11.1"
REPO_URL = "https://github.com/barakbl/mifal"
TIMEOUT_S = 20
#: @skills-hub-ai/shared CATEGORY_SLUGS: `publish` refuses a SKILL.md whose `category` is not one of these
CATEGORIES = {
    "build", "test", "qa", "review", "deploy", "docs", "security", "ux", "analysis", "productivity", "integration", "ops",
    "combo", "meta", "marketing", "product", "creative", "data", "business", "healthcare", "accessibility", "gamedev",
    "research", "education",
}
_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_FRONTMATTER = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)


class Fail(Exception):
    """A skill that needs a fix in the repo (exit 1)."""


class HubError(Exception):
    """The hub could not be read or written (exit 2)."""


@dataclass
class Local:
    slug: str
    folder: Path
    version: str
    description: str
    instructions: str


def published_builtins() -> dict[str, str]:
    """`HUB_PUBLISHED_BUILTINS` from skills.py, read without importing mifal (no dependencies on the runner)."""
    tree = ast.parse(SKILLS_PY.read_text())
    consts: dict[str, str] = {}
    mapping: ast.Dict | None = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                consts[name] = value.value
            elif name == "HUB_PUBLISHED_BUILTINS" and isinstance(value, ast.Dict):
                mapping = value
    if mapping is None:
        raise HubError(f"HUB_PUBLISHED_BUILTINS not found in {SKILLS_PY}")

    def text(node: ast.expr | None) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name) and node.id in consts:
            return consts[node.id]
        raise HubError("HUB_PUBLISHED_BUILTINS must map string literals or module-level string constants")

    return {text(k): text(v) for k, v in zip(mapping.keys, mapping.values)}


def _scalar(frontmatter: str, key: str) -> str:
    m = re.search(rf"^{key}:[ \t]*(.*?)[ \t]*$", frontmatter, re.M)
    return m.group(1).strip().strip("\"'") if m else ""


def normalize(text: str) -> str:
    """What counts as the same instructions: trailing spaces and blank lines at either end don't."""
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def read_local(slug: str, builtin_id: str) -> Local:
    folder = SEEDS / builtin_id
    path = folder / "SKILL.md"
    if not path.is_file():
        raise Fail(f"{path.relative_to(ROOT)} is missing")
    text = path.read_text(encoding="utf-8")
    m = _FRONTMATTER.match(text.lstrip("﻿"))
    if not m:
        raise Fail(f"{path.relative_to(ROOT)} has no frontmatter")
    fm, body = m.group(1), text.lstrip("﻿")[m.end():]
    name, version, category = _scalar(fm, "name"), _scalar(fm, "version"), _scalar(fm, "category")
    problems = []
    if name != slug:
        problems.append(f"name is {name!r}, expected {slug!r} (the hub slug)")
    if not _SEMVER.match(version):
        problems.append(f"version {version!r} is not x.y.z")
    if category not in CATEGORIES:
        problems.append(f"category {category!r} is not a skills-hub.ai category")
    if len(normalize(body)) < 50:
        problems.append("the instructions below the frontmatter are under 50 characters")
    if problems:
        raise Fail(f"{path.relative_to(ROOT)}: " + "; ".join(problems))
    return Local(slug=slug, folder=folder, version=version, description=_scalar(fm, "description"), instructions=body)


def _request(path: str, key: str | None = None) -> dict | None:
    """GET a hub API path; None for a 404."""
    headers = {"Accept": "application/json", "User-Agent": "mifal-hub-skills"}
    if key:
        headers["Authorization"] = f"ApiKey {key}"
    req = urllib.request.Request(API + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise HubError(f"skills-hub.ai answered HTTP {exc.code} for {path}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise HubError(f"skills-hub.ai could not be read ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise HubError(f"skills-hub.ai returned something unexpected for {path}")
    return data


def _semver(v: str) -> tuple[int, int, int]:
    m = _SEMVER.match(v or "")
    if not m:
        raise HubError(f"the hub's version {v!r} is not x.y.z")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def plan(local: Local, hub: dict | None, me: str | None) -> str:
    """What to do for one skill: "publish", "version" or "none". Raises Fail when the repo must change first."""
    if hub is None:
        return "publish"
    owner = (hub.get("author") or {}).get("username")
    if me and owner != me:
        raise Fail(f"the hub slug {local.slug!r} belongs to {owner!r}, not to this key's account {me!r}")
    theirs, ours = hub.get("latestVersion") or "", local.version
    if _semver(theirs) > _semver(ours):
        raise Fail(f"{local.slug}: the hub has v{theirs}, newer than the repo's v{ours}. It was changed outside this "
                   f"repo: copy that change into SKILL.md and set `version:` above {theirs}.")
    if _semver(theirs) < _semver(ours):
        held = {str(v.get("version")) for v in hub.get("versions") or [] if isinstance(v, dict)}
        return "none" if ours in held else "version"
    if normalize(hub.get("instructions") or "") != normalize(local.instructions):
        raise Fail(f"{local.slug}: SKILL.md changed but its version is still {ours}, the version on the hub. "
                   f"Bump `version:` in SKILL.md.")
    return "none"


def _annotate(level: str, msg: str, local: Local | None = None) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        where = f" file={(local.folder / 'SKILL.md').relative_to(ROOT)}" if local else ""
        print(f"::{level}{where}::{msg}")
    else:
        print(f"{level}: {msg}", file=sys.stderr)


def _cli(args: list[str], home: str) -> None:
    env = {**os.environ, "HOME": home, "CI": "true"}
    subprocess.run(["npx", "--yes", CLI, *args], check=True, env=env, cwd=ROOT)


def _changelog() -> str:
    text = os.environ.get("HUB_CHANGELOG", "").strip().splitlines()
    return (text[0] if text else "Updated from the mifal repo")[:200]


def run(mode: str, dry_run: bool) -> int:
    key = os.environ.get("SKILLS_HUB_API_KEY", "").strip() if mode == "publish" else ""
    if mode == "publish" and not dry_run and not key:
        print("error: SKILLS_HUB_API_KEY is not set. next: add it as a repository secret", file=sys.stderr)
        return 2
    me = None
    if key:
        user = _request("/users/me", key)
        me = (user or {}).get("username")
        if not me:
            raise HubError("SKILLS_HUB_API_KEY was not accepted by skills-hub.ai (no user for it)")
    failed = 0
    todo: list[tuple[Local, str]] = []
    for slug, builtin_id in published_builtins().items():
        local = None
        try:
            local = read_local(slug, builtin_id)
            hub = _request(f"/skills/{urllib.parse.quote(slug, safe='')}", key or None)
            step = plan(local, hub, me)
        except Fail as exc:
            _annotate("error", str(exc), local)
            failed += 1
            continue
        hub_v = (hub or {}).get("latestVersion")
        what = {"publish": f"publish v{local.version} (new on the hub)",
                "version": f"upload v{local.version} (the hub has v{hub_v})",
                "none": f"nothing to do (v{local.version})"}[step]
        print(f"{slug}: {what}")
        if step != "none":
            todo.append((local, step))
    if failed or mode == "check" or dry_run or not todo:
        return 1 if failed else 0
    with tempfile.TemporaryDirectory(prefix="hub-skills-") as home:
        # the CLI's own config file (what `login --api-key` writes), so the key is not on a command line
        conf = Path(home) / ".skills-hub"
        conf.mkdir(mode=0o700)
        fd = os.open(conf / "config.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"apiUrl": API.removesuffix("/api/v1"), "apiKey": key}, f)
        for local, step in todo:
            if step == "publish":
                _cli(["publish", str(local.folder), "--github-repo", REPO_URL], home)
                got = _request(f"/skills/{urllib.parse.quote(local.slug, safe='')}", key)
                if not got or (got.get("author") or {}).get("username") != me:
                    _annotate("error", f"published, but the slug {local.slug!r} is not this account's; check the "
                                       "hub and HUB_PUBLISHED_BUILTINS", local)
                    failed += 1
            else:
                _cli(["version", local.slug, str(local.folder), "--changelog", _changelog()], home)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["check", "publish"])
    ap.add_argument("--dry-run", action="store_true", help="with publish: say what would happen, change nothing")
    args = ap.parse_args(argv)
    try:
        return run(args.mode, args.dry_run)
    except HubError as exc:
        print(f"error: {exc}. next: retry; if it persists, check https://skills-hub.ai", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(f"error: the skills-hub CLI failed (exit {exc.returncode}). next: read its output above", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
