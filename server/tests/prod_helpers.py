"""A fake `.mifal/prod/deploy.sh` that keeps its state in a temp dir (docs/prod.md)."""

from __future__ import annotations

import textwrap
from pathlib import Path

from mifal.config import Project
from mifal.schemas import RepoSettings
from mifal.settings import save_repo_settings

TOKEN = "prodtok-9f8e7d6c5b4a3210"

# State: <state>/releases/<name>/db_revision, <state>/current, <state>/log (one line per call).
# <state>/mode picks the behaviour: ok (default) | faildeploy (only `deploy` fails) | sleep | badjson | nojson | schema | leak | exit1 | switchfail (`deploy` switches `current`, prints ok and exits 1)
FAKE_SCRIPT = """\
#!/usr/bin/env bash
STATE="{state}"
mkdir -p "$STATE/releases"
echo "$@" >> "$STATE/log"
MODE="$(cat "$STATE/mode" 2>/dev/null || echo ok)"
emit() {{ python3 -c 'import json,sys; print(json.dumps(dict(status=sys.argv[1], release=sys.argv[2], url="https://prod.example", db_revision=sys.argv[3], summary=sys.argv[4])))' "$@"; }}
case "$MODE" in
  sleep) echo $$ > "$STATE/pid"; sleep 30; exit 0 ;;
  badjson) echo '{{not json'; exit 0 ;;
  faildeploy) [ "$1" = deploy ] && {{ echo 'boom: the deploy broke'; exit 3; }} ;;
  switchfail) [ "$1" = deploy ] && {{ rel="r${{2:0:7}}"; mkdir -p "$STATE/releases/$rel"; echo rev9 > "$STATE/releases/$rel/db_revision"; echo "$rel" > "$STATE/current"; emit ok "$rel" rev9 "switched $rel"; exit 1; }} ;;
  nojson) echo 'boom: something broke'; exit 3 ;;
  schema) echo '{{"status": "maybe"}}'; exit 0 ;;
  leak) emit ok r1 rev "token is ${{PROD_ADMIN_TOKEN:-unset}}"; echo "stderr ${{PROD_ADMIN_TOKEN:-}}" >&2; exit 0 ;;
esac
case "$1" in
  deploy)
    rel="r${{2:0:7}}"
    if [ "$3" = "--dry-run" ]; then emit ok "$rel" "$(cat "$STATE/releases/$(cat "$STATE/current" 2>/dev/null)/db_revision" 2>/dev/null)" "dry run of $rel"; exit 0; fi
    n=$(( $(ls "$STATE/releases" | wc -l) + 1 ))
    mkdir -p "$STATE/releases/$rel"; echo "rev$n" > "$STATE/releases/$rel/db_revision"; echo "$rel" > "$STATE/current"
    ls -1t "$STATE/releases" | tail -n +6 | while read -r old; do rm -rf "$STATE/releases/$old"; done
    emit ok "$rel" "rev$n" "deployed $rel" ;;
  rollback)
    [ -d "$STATE/releases/$2" ] || {{ emit failed "$2" "" "unknown release"; exit 0; }}
    echo "downgrade $(cat "$STATE/releases/$2/db_revision")" >> "$STATE/log"
    echo "$2" > "$STATE/current"
    emit ok "$2" "$(cat "$STATE/releases/$2/db_revision")" "rolled back to $2" ;;
  current)
    cur="$(cat "$STATE/current" 2>/dev/null)"; [ -n "$cur" ] || {{ emit failed "" "" "nothing deployed"; exit 0; }}
    emit ok "$cur" "$(cat "$STATE/releases/$cur/db_revision")" "live $cur" ;;
  restore-backup) emit ok "$2" "" "restored backup of $2" ;;
esac
"""


def seed_live(project: Project, state: Path, sha: str, release: str = "rbase") -> None:
    """`sha` is live: the release log and the fake script's `current` both say so (an empty log means "unknown")."""
    from mifal.prod import ProdService
    from mifal.schemas import ProdResult

    (state / "releases" / release).mkdir(parents=True, exist_ok=True)
    (state / "releases" / release / "db_revision").write_text("rev0\n")
    (state / "current").write_text(release + "\n")
    ProdService(project)._record("deploy", ProdResult(status="ok", release=release, url="https://prod.example"), sha=sha)


def setup_prod(project: Project, state: Path, *, timeout_s: int = 20, env_allow: list[str] | None = None,
               live: bool = False) -> Path:
    """Write a fake deploy.sh + prod.yaml under `.mifal/prod/`; returns the state dir. `live`: the repo's HEAD is
    what is live (release log and `current`), so a later commit is plainly newer; False (the default) leaves the live version unknown: the first deploy needs a typed yes."""
    d = project.mifal_dir / "prod"
    d.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    (d / "deploy.sh").write_text(textwrap.dedent(FAKE_SCRIPT.format(state=state)), encoding="utf-8")
    (d / "prod.yaml").write_text(
        f"url: https://prod.example\ntoggles_base: https://prod.example/t\nadmin_token_env: PROD_ADMIN_TOKEN\n"
        f"deploy_timeout_s: {timeout_s}\n", encoding="utf-8",
    )
    if env_allow is not None:
        save_repo_settings(project, RepoSettings(env_allow=env_allow))
    if live:
        import subprocess

        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project.root, capture_output=True, text=True)
        if head.returncode == 0 and head.stdout.strip():
            seed_live(project, state, head.stdout.strip())
    return state


def set_mode(state: Path, mode: str) -> None:
    (state / "mode").write_text(mode)


def all_calls(state: Path) -> list[str]:
    p = state / "log"
    return p.read_text().splitlines() if p.exists() else []


def calls(state: Path) -> list[str]:
    """What the script was called with, without the bare `current` questions the guard asks before each deploy."""
    return [c for c in all_calls(state) if c != "current"]
