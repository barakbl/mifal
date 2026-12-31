"""The phone audit (docs/phone-audit.md, #735): `mifal phone-audit` and the reviewers' contact-sheet section.

The audit itself is the Playwright spec `web/e2e/phone-audit.spec.ts`. Its route list is `web/e2e/phone-routes.json`,
read here too (the TS and the Python side share one JSON file)."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import tree_env as tree_env_mod
from .runtime import leftovers, proc_group, temp_folders, wall
from .schemas.phone import PhoneRouteShots, PhoneShotPair, PhoneShots, PhoneState

ROUTES_FILE = Path("web") / "e2e" / "phone-routes.json"
REPORT_DIR = Path("web") / "e2e" / "__phone__"
#: the reviewers that get the phone audit (the web list `PHONE_REVIEWERS` in PhoneShots.tsx mirrors it)
UI_REVIEWERS = ("agent-ui.md", "agent-ux.md", "agent-ui-ux.md")
#: the sizes of the reviewers' before/after shots: two phone widths and the Duo open (951 px, between phone and desktop, #1376)
SHOT_SIZES = ("360", "390", "iphone-open")
#: how a shot size reads in the reviewers' list
SHOT_LABELS = {"360": "360 px", "390": "390 px", "iphone-open": "951 px (Duo open)"}
#: the sizes of the audit, by engine (web/e2e/phone-audit-rules.ts SIZES): the iPhone Duo sizes run in WebKit, the rest in Chromium
CHROMIUM_SIZES = ("360", "390", "768")
IPHONE_SIZES = ("iphone-closed", "iphone-open", "iphone-open-portrait")
#: the width of each iPhone size, so `--sizes 951` names `iphone-open` like the spec does
IPHONE_WIDTHS = {"iphone-closed": "466", "iphone-open": "951", "iphone-open-portrait": "669"}
WEBKIT_INSTALL = "cd web && npx playwright install webkit"
THEMES = ("light", "dark")
MAX_SHOTS = 36
#: the byte cap of the reviewers' section: six pages at three sizes and two themes (and the file names) fit
SECTION_CAP = 12 * 1024
MAX_VIOLATIONS = 10


def slug(route: str) -> str:
    """The screenshot file stem of a route (the same rule as `slug` in web/e2e/phone-audit-rules.ts)."""
    return re.sub(r"^-|-$", "", re.sub(r"[^a-zA-Z0-9]+", "-", route.replace("*", "star"))) or "home"


def shot_file(directory: Path, stem: str) -> Path | None:
    """The screenshot `<stem>.png`, or `<stem>.jpg` when the PNG was over the size cap (web/e2e/phone-shot.ts)."""
    for ext in ("png", "jpg"):
        f = directory / f"{stem}.{ext}"
        if f.is_file():
            return f
    return None


def shot_stem(route: dict, size: str, theme: str) -> str:
    """`<area>/<route>-<w>-<theme>`, the stem of a route's screenshot under `before/` or `after/`."""
    return f"{route.get('area', 'rest')}/{slug(route['pattern'])}-{size}-{theme}"


def load_routes(root: Path) -> list[dict]:
    try:
        data = json.loads((root / ROUTES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    routes = data.get("routes") if isinstance(data, dict) else None
    return [r for r in routes if isinstance(r, dict) and r.get("pattern")] if isinstance(routes, list) else []


def changed_paths(diff: str) -> list[str]:
    """The files of a unified diff (`diff --git a/x b/x` lines)."""
    return re.findall(r"^diff --git a/\S+ b/(\S+)$", diff or "", flags=re.M)


def touched_routes(routes: list[dict], paths: list[str]) -> list[dict]:
    """The routes whose `featureDirs` hold a changed file, in list order."""
    return [r for r in routes if any(p.startswith(d) for p in paths for d in r.get("featureDirs") or [])]


def is_ui_reviewer(agent: str | None) -> bool:
    return bool(agent) and Path(str(agent)).name in UI_REVIEWERS


def listed_shots(root: Path, run_dir: Path, diff: str) -> list[Path]:
    """The screenshot files the reviewers' `## Phone audit` section lists (before and after) for the routes the diff touches."""
    touched = touched_routes(load_routes(root), changed_paths(diff))
    audit = run_dir / "phone-audit"
    out: list[Path] = []
    for r in touched:
        for size in SHOT_SIZES:
            for theme in THEMES:
                stem = shot_stem(r, size, theme)
                for side in ("before", "after"):
                    f = shot_file(audit / side, stem)
                    if f:
                        out.append(f)
    return out


def opened_counts(trace: Path, run_dir: Path) -> tuple[int, int, list[str]]:
    """(opened, refused, refused paths) for the Read calls on `<run>/phone-audit/before|after` in a step's trace (#1284).
    Distinct paths: a path refused and then opened counts as opened. Never raises."""
    audit = run_dir / "phone-audit"
    roots = [(audit / "before").resolve(), (audit / "after").resolve()]
    uses: dict[str, str] = {}
    try:
        lines = trace.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0, 0, []
    ok: set[str] = set()
    bad: set[str] = set()
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("kind") == "tool_use" and e.get("tool") == "Read" and isinstance(e.get("input"), dict):
            raw = e["input"].get("file_path")
            if isinstance(raw, str) and e.get("tool_use_id"):
                try:
                    path = Path(raw).resolve()
                except (OSError, RuntimeError):
                    continue
                if any(path.is_relative_to(d) for d in roots):
                    uses[str(e["tool_use_id"])] = str(path)
        elif e.get("kind") == "tool_result" and str(e.get("tool_use_id")) in uses:
            path = uses[str(e["tool_use_id"])]
            if e.get("is_error") or "outside the working directory" in str(e.get("text") or ""):
                bad.add(path)
            else:
                ok.add(path)
    refused = sorted(bad - ok)
    return len(ok), len(refused), refused


def code_line(state: PhoneState) -> str:
    """Which commit the pages and the server of each side come from (#1485); "" when no side has pictures."""
    def side(name: str, shots: list[str], pages: str | None, server: str | None) -> str:
        if not pages or not shots:
            return ""
        if server:
            return f"{name}: pages of `{pages[:10]}`, server code of `{server[:10]}`"
        return f"{name}: pages of `{pages[:10]}` (server commit not recorded)"
    parts = [x for x in (
        side("Before", state.before, state.before_sha, state.before_server_sha),
        side("After", state.after, state.after_sha, state.after_server_sha),
    ) if x]
    return "The pictures show " + "; ".join(parts) + ".\n\n" if parts else ""


def reviewer_section(root: Path, run_dir: Path, diff: str, agent: str | None, role: str) -> str:
    """`## Phone audit` for the UI and UX reviewers: the contact-sheet images of the routes the diff touches, before
    (`<run>/phone-audit/before/`) and after (`.../after/`), at 360 px, 390 px and the open iPhone Duo (951 px), light and dark. "" for any other role
    or for a diff that touches no page; a missing folder is one line, never a failure."""
    if role != "reviewer" or not is_ui_reviewer(agent):
        return ""
    touched = touched_routes(load_routes(root), changed_paths(diff))
    if not touched:
        return ""
    names = ", ".join(f"`{r['pattern']}`" for r in touched)
    head = f"## Phone audit\n\nThe change touches these pages: {names}.\n\n"
    state = read_state(run_dir)
    head += code_line(state)
    audit = run_dir / "phone-audit"
    lines: list[str] = []
    for r in touched:
        for size in SHOT_SIZES:
            for theme in THEMES:
                stem = shot_stem(r, size, theme)
                before, after = shot_file(audit / "before", stem), shot_file(audit / "after", stem)
                if before or after:
                    lines.append(f"- {r['pattern']} · {SHOT_LABELS[size]} · {theme}: before {before or 'none'} | after {after or 'none'}")
    skipped = f"\n\nNot shot: {', '.join(f'`{k.pattern}` ({k.reason})' for k in state.skipped)}." if state.skipped else ""
    if not lines:
        return head + (
            "There are no phone screenshots for this change (`<run>/phone-audit/`)." + skipped + "\n\n"
            f"Run `mifal phone-audit --route {touched[0]['pattern']}` and look at the contact sheet, or say in your finding "
            "that the layout was not checked in a browser at 360 px."
        )
    shown = lines[:MAX_SHOTS]
    more = f"\n… {len(lines) - MAX_SHOTS} more not listed" if len(lines) > MAX_SHOTS else ""
    mine = {r["pattern"] for r in touched}
    found = [v for v in state.violations if v.split(" | ", 1)[0] in mine][:MAX_VIOLATIONS]
    bad = "\n\nThe audit's violations on these pages (after the change):\n" + "\n".join(f"- {v}" for v in found) if found else ""
    text = head + (
        "Open the \"after\" images of the pages this diff changes with the Read tool before you judge the layout "
        "(360, 390 and 951 px open, both themes), and name in your summary which ones you opened. "
        "If an image cannot be opened, say so in the summary.\n\n"
    ) + "\n".join(shown) + more + bad + skipped
    data = text.encode("utf-8")
    return text if len(data) <= SECTION_CAP else data[:SECTION_CAP].decode("utf-8", errors="ignore") + "\n… (truncated)"


def shots_view(run_dir: Path) -> PhoneShots:
    """The run's shots for the API (`GET /api/runs/{ticket}/{seq}/phone-audit`): per route and size/theme, the before and
    after image as a path under `<run>/phone-audit/`; empty lists when no shots were made."""
    state, audit = read_state(run_dir), run_dir / "phone-audit"
    routes: list[PhoneRouteShots] = []
    for pattern, area in state.areas.items():
        route = {"pattern": pattern, "area": area}
        pairs: list[PhoneShotPair] = []
        for size in SHOT_SIZES:
            for theme in THEMES:
                stem = shot_stem(route, size, theme)
                found = {side: shot_file(audit / side, stem) for side in ("before", "after")}
                if any(found.values()):
                    pairs.append(PhoneShotPair(size=size, theme=theme, **{k: f"{k}/{f.relative_to(audit / k).as_posix()}" if f else None for k, f in found.items()}))
        if pairs:
            routes.append(PhoneRouteShots(pattern=pattern, area=area, shots=pairs))
    return PhoneShots(before_sha=state.before_sha, after_sha=state.after_sha, routes=routes, skipped=state.skipped, violations=state.violations)


def read_state(run_dir: Path) -> PhoneState:
    """`<run>/phone-audit/state.json` (written by `runtime/phone_shots.py`); an empty state when it is missing or unreadable."""
    try:
        return PhoneState.model_validate_json((run_dir / "phone-audit" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return PhoneState()


# -- the CLI ---------------------------------------------------------------------------------------


def find_web_dir(explicit: Path | None = None) -> Path | None:
    """The `web/` folder of a mifal checkout: `--web-dir`, `$MIFAL_WEB_DIST`'s parent, then this file's clone."""
    cands: list[Path] = []
    if explicit:
        cands.append(explicit.expanduser())
    env = os.environ.get("MIFAL_WEB_DIST")
    if env:
        cands.append(Path(env).expanduser().parent)
    cands.append(Path(__file__).resolve().parents[3] / "web")
    for c in cands:
        if (c / "e2e" / "phone-audit.spec.ts").is_file():
            return c.resolve()
    return None


@dataclass
class AuditResult:
    code: int
    report: Path
    failures: list[str]
    timed_out: bool = False
    error: str = ""
    #: one line for the reader when part of the audit did not run (WebKit missing: the iPhone sizes were skipped)
    warning: str = ""
    #: HEAD of the tree whose server code ran (set only when the audit made its own environment); "" otherwise
    server_sha: str = ""


#: written by the spec when the started app runs other code than expected (in the `out` folder): the reason for the reader
CODE_ERROR_FILE = "code-error.txt"


def asks_for_iphone(sizes: list[str] | None) -> bool:
    """Whether `--sizes` names an iPhone size (by name or by width)."""
    return any(s in IPHONE_SIZES or s in IPHONE_WIDTHS.values() for s in sizes or [])


def asks_for_chromium(sizes: list[str] | None) -> bool:
    return not sizes or any(s not in IPHONE_SIZES and s not in IPHONE_WIDTHS.values() for s in sizes)


def webkit_installed(web: Path) -> bool:
    """Whether Playwright's WebKit is downloaded: a short node probe in web/ (`webkit.executablePath()` exists on disk)."""
    probe = "const {webkit}=require('playwright-core');process.exit(require('fs').existsSync(webkit.executablePath())?0:1)"
    try:
        return subprocess.run(wall.wrapped(["node", "-e", probe]), cwd=web, capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def failures_of(report: Path, live: bool) -> list[str]:
    """`page | size | theme | rule: detail` lines from report.json: the new failures when the known list applied, every
    violation in a live run (report only)."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not live and isinstance(data.get("judged"), dict):
        return [*data["judged"].get("failures", []), *[f"STALE {s}" for s in data["judged"].get("stale", [])]]
    return [f"{r['route']} | {r['size']} | {r['theme']} | {v['rule']}: {v['detail']}"
            for r in data.get("results", []) for v in r.get("violations", [])]


def run_group(cmd: list[str], cwd: Path, env: dict[str, str], timeout: float | None = None) -> "subprocess.CompletedProcess":
    """Like `subprocess.run`, but at the timeout (or a cancel of the work it belongs to) everything it started ends:
    SIGTERM for the whole tree, 10 seconds for Playwright to stop its servers, then SIGKILL for what is left, also what
    has a group of its own (`proc_group`, #1482). Raises `subprocess.TimeoutExpired` after that. Inside the step's wall (#1472)."""
    return subprocess.CompletedProcess(cmd, proc_group.run(wall.wrapped(cmd), cwd, env, timeout))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run_audit(
    web: Path,
    url: str | None = None,
    routes: list[str] | None = None,
    runner: Callable[..., "subprocess.CompletedProcess"] | None = None,
    *,
    out: Path | None = None,
    sizes: list[str] | None = None,
    themes: list[str] | None = None,
    timeout: float | None = None,
    has_webkit: Callable[[Path], bool] = webkit_installed,
) -> AuditResult:
    """Run the audit spec. With `out` (a run's before/after shots, docs/phone-audit.md) the shots and report go there, on a
    free port and a scratch e2e home, in the python environment that runs mifal; `timeout` kills the run (the shots
    already written stay) and sets `timed_out`."""
    runner = runner or run_group
    env = {**os.environ}
    if url:
        env["PHONE_AUDIT_URL"] = url
    if routes:
        env["PHONE_AUDIT_ROUTES"] = ",".join(routes)
    if sizes:
        env["PHONE_AUDIT_SIZES"] = ",".join(sizes)
    if themes:
        env["PHONE_AUDIT_THEMES"] = ",".join(themes)
    scratch: Path | None = None
    server_sha = ""
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        scratch = Path(tempfile.mkdtemp(prefix="mifal-phone-"))
        temp_folders.mark(scratch)
        env.update({
            "PHONE_AUDIT_OUT": str(out), "PHONE_AUDIT_PORT": str(_free_port()), "PHONE_AUDIT_ROOT": str(scratch / "e2e"),
        })
        # `uv run mifal ...` in the playwright config and the seed runs the server code of this tree (#1485): its own
        # environment in the scratch, never the service's, and a probe before the first picture
        try:
            made = tree_env_mod.tree_env(web.parent, scratch, env)
        except tree_env_mod.TreeEnvError as exc:
            shutil.rmtree(scratch, ignore_errors=True)
            return AuditResult(code=1, report=out / "report.json", failures=[], error=f"the app's server code is not the tree's: {exc}")
        env = made.env
        tree_env_mod.apply_expect(env, made)
        server_sha = made.commit if made.code_dir is not None else ""
    report = (out or web / "e2e" / "__phone__") / "report.json"
    # an earlier run's results must never pass for this run's: a run that dies early leaves no report
    for stale in (report, report.with_name("contact-sheet.html"), report.with_name("areas.md"), report.with_name(CODE_ERROR_FILE)):
        stale.unlink(missing_ok=True)
    # each size runs in its own engine: Chromium for 360, 390 and 768, WebKit (Safari's engine) for the iPhone sizes
    projects: list[str] = []
    warning = ""
    if asks_for_chromium(sizes):
        projects.append("--project=phone-audit")
    if asks_for_iphone(sizes) or not sizes:
        if has_webkit(web):
            projects.append("--project=phone-audit-webkit")
        elif sizes:
            warning = f"WebKit is not installed: the iPhone sizes did not run. next: {WEBKIT_INSTALL}"
        else:
            warning = f"WebKit is not installed: the iPhone sizes were skipped. next: {WEBKIT_INSTALL}"
    cmd = ["npx", "playwright", "test", *projects, "--reporter=line,./e2e/phone-audit-reporter.ts"]
    kwargs = {"timeout": timeout} if timeout else {}
    if leftovers.MARK_VAR not in env and proc_group.current() is None:
        # a person ran it: the programs still carry a mark, so a later sweep finds them once this process is gone
        env = {**env, **leftovers.marker_env("phone-audit", os.getpid(), "phone-audit", web.parent)}
    timed_out, error = False, ""
    try:
        code = runner(cmd, cwd=web, env=env, **kwargs).returncode
    except subprocess.TimeoutExpired:
        code, timed_out = -9, True
    except OSError as exc:  # no npx
        code, error = 127, f"could not start the audit: {exc}"
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)
    code_error = report.with_name(CODE_ERROR_FILE)
    if code_error.is_file():  # the app answered with other code: no shot of it counts
        error = code_error.read_text(encoding="utf-8", errors="replace").strip()[:500]
        code_error.unlink(missing_ok=True)
        server_sha = ""
    failures = failures_of(report, live=bool(url) or out is not None) if report.is_file() else []
    return AuditResult(
        code=code, report=report, failures=failures, timed_out=timed_out, error=error, warning=warning, server_sha=server_sha,
    )


def open_sheet(report: Path, opener: Callable[[str], object] = webbrowser.open) -> Path:
    sheet = report.parent / "contact-sheet.html"
    opener(sheet.as_uri())
    return sheet
