"""`run_smoke`: API checks and flows, one pass or two (base with the toggle Off, feature with it on Testers)."""

from __future__ import annotations

import io
import json
import secrets
from collections.abc import Collection, Mapping
import zipfile
from pathlib import Path

import httpx

from ..runtime import wall_scope
from ..runtime.redact import Redactor
from ..util import atomic_write
from .api_checks import Auth, run_checks
from .config import ProdConfig, SmokeConfigError, SmokeSuite, load_prod, load_suite
from .flows import run_flows
from .http import ProdClient
from .models import NOT_RUN_PREFIX, CheckResult, PassResult, SmokeReport, Summary
from .toggle import ToggleClient, ToggleError, toggle_session, validate_toggle_name

REPORT = "smoke.json"
OFF, FEATURE = "off", "testers"
# Response bodies stored under resources/ in a trace are not rewritten (documented in docs/smoke.md).
_TEXT_MEMBERS = (".trace", ".network", ".stacks", ".json", ".txt", ".html", ".js", ".css")


def _storage_state(client: ProdClient, base_url: str) -> dict:
    host = httpx.URL(base_url).host
    cookies = [
        {
            "name": c.name, "value": c.value, "domain": c.domain or host, "path": c.path or "/",
            "expires": -1, "httpOnly": False, "secure": base_url.startswith("https"), "sameSite": "Lax",
        }
        for c in client.cookies.jar
    ]
    return {"cookies": cookies, "origins": []}


def _redact_artifacts(root: Path, red: Redactor) -> None:
    """Secrets must not survive in HARs, traces or the results of a run: rewrite them in place."""
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix == ".json":
            p.write_text(red.text(p.read_text(errors="replace")))
        elif p.suffix == ".zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(p) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename.endswith(_TEXT_MEMBERS) and not item.filename.startswith("resources/"):
                        data = red.text(data.decode("utf-8", errors="replace")).encode()
                    zout.writestr(item, data)
            p.write_bytes(buf.getvalue())


def run_smoke(
    repo_root: Path,
    out_dir: Path,
    *,
    repo: str = "",
    ticket: str | None = None,
    toggle: str | None = None,
    suites: Collection[str] | None = None,
    env: Mapping[str, str] | None = None,
    project: object | None = None,
) -> SmokeReport:
    """`_run_smoke` inside the repo's wall (#1472): the flow specs are code of the repo. `project` is the repo whose wall
    it is (`repo_root` is often a snapshot folder). `on` and the wall cannot start: the report says the smoke tests did not
    run (`not_run`), which is not a failing service, and nothing runs without the wall. None: no wall (a caller already in one
    keeps its own)."""
    if project is None:
        return _run_smoke(repo_root, out_dir, repo=repo, ticket=ticket, toggle=toggle, suites=suites, env=env)
    try:
        with wall_scope.ensure_sync(project, f"smoke-{secrets.token_hex(4)}") as w:
            report = _run_smoke(repo_root, out_dir, repo=repo, ticket=ticket, toggle=toggle, suites=suites, env=env)
        line = w.report_line() if w is not None and w.mode == "report" else ""
        if line:  # `report`: what `on` would have blocked; a warning, so the result does not change
            report.warnings.append(Redactor().text(line))
            report = _write(report, out_dir, Redactor())
        return report
    except wall_scope.WallRefused as refused:
        report = SmokeReport(repo=repo, ticket=ticket, toggle=toggle, errors=[f"{NOT_RUN_PREFIX}{refused}"])
        out_dir.mkdir(parents=True, exist_ok=True)
        return _write(report, out_dir, Redactor())


def _run_smoke(
    repo_root: Path,
    out_dir: Path,
    *,
    repo: str = "",
    ticket: str | None = None,
    toggle: str | None = None,
    suites: Collection[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> SmokeReport:
    """Run the repo's smoke suite against its prod URL and write `smoke.json` plus artifacts into `out_dir`.

    Never raises for a failing service: every problem lands in the report (`errors`, failed results).
    """
    report = SmokeReport(repo=repo, ticket=ticket, toggle=toggle)
    out_dir.mkdir(parents=True, exist_ok=True)
    red = Redactor()
    try:
        prod = load_prod(repo_root)
        suite = load_suite(repo_root, ticket, suites)
        prod.env = dict(env or {})
    except SmokeConfigError as e:
        report.errors.append(str(e))
        return _write(report, out_dir, red)
    red = Redactor(extra_values=[prod.token() or ""])
    report.base_url = prod.url
    report.warnings.extend(suite.warnings)
    client = ProdClient(prod.url, prod.timeout_s)
    try:
        auth = Auth(client, prod)
        restore_errors: list[str] = []
        try:
            if toggle:
                validate_toggle_name(toggle)
                tc = ToggleClient(client, prod, auth)
                with toggle_session(tc, toggle, restore_errors) as set_state:
                    for name, state, with_ticket in (("base", OFF, False), ("feature", FEATURE, True)):
                        set_state(state)
                        report.passes.append(
                            _one_pass(name, prod, suite, client, auth, out_dir, toggle, state, with_ticket)
                        )
            else:
                report.passes.append(_one_pass("single", prod, suite, client, auth, out_dir, None, None, True))
        except ToggleError as e:
            report.errors.append(str(e))
        except Exception as e:  # noqa: BLE001 - the report must still be written
            report.errors.append(f"smoke run crashed: {type(e).__name__}: {e}")
        report.errors.extend(restore_errors)
    finally:
        # Session cookies are secrets too: they end up in storage state, HARs and traces.
        red = Redactor(extra_values=[prod.token() or "", *(c.value for c in client.cookies.jar if c.value)])
        client.close()
    return _write(report, out_dir, red)


def _one_pass(
    name: str, prod: ProdConfig, suite: SmokeSuite, client: ProdClient, auth: Auth, out_dir: Path,
    toggle: str | None, state: str | None, with_ticket: bool,
) -> PassResult:
    results: list[CheckResult] = run_checks(suite.checks, client, auth)
    specs = [(p, "flow") for p in suite.flows]
    if with_ticket and suite.ticket_spec is not None:
        specs.append((suite.ticket_spec, "ticket"))
    storage = None
    if specs:
        try:
            if auth.token:
                auth.ensure_session()
                storage = _storage_state(client, prod.url)
        except Exception as e:  # noqa: BLE001 - flows still run, unauthenticated; the reason is a warning
            results.append(CheckResult(kind="flow", name="session", status="error", error=f"cannot create a session: {e}"))
    pass_dir = out_dir / "artifacts" / name
    flow_results = run_flows(
        specs,  # type: ignore[arg-type]
        base_url=prod.url, storage_state=storage,
        toggle={"name": toggle, "state": state} if toggle else None,
        out_dir=pass_dir, timeout_s=prod.flow_timeout_s, test_timeout_s=prod.test_timeout_s,
    )
    for r in flow_results:  # artifact paths relative to the step folder
        for f in ("screenshot", "trace", "har"):
            v = getattr(r.artifacts, f)
            if v:
                setattr(r.artifacts, f, f"artifacts/{name}/{v}")
    results.extend(flow_results)
    return PassResult(name=name, toggle=toggle, toggle_state=state, results=results, summary=Summary.of(results))  # type: ignore[arg-type]


def _write(report: SmokeReport, out_dir: Path, red: Redactor) -> SmokeReport:
    report.finish()
    if (out_dir / "artifacts").is_dir():
        _redact_artifacts(out_dir / "artifacts", red)
    data = red.obj(json.loads(report.model_dump_json()))
    atomic_write(out_dir / REPORT, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return SmokeReport.model_validate(data)
