"""Run Playwright flow specs with the Node bundled in the Python `playwright` package (no Node on the service)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from .models import Artifacts, CheckResult, Kind

HARNESS = Path(__file__).parent / "node" / "harness.mjs"
INSTALL_HINT = "install the browser with `python -m playwright install chromium`"


def driver() -> tuple[Path, Path]:
    """(node executable, playwright-core entry) of the bundled driver."""
    from playwright._impl._driver import compute_driver_executable

    node, cli = compute_driver_executable()
    core = Path(cli).parent / "index.mjs"
    return Path(node), core


def _failed(specs: list[tuple[Path, Kind]], status: str, error: str) -> list[CheckResult]:
    return [CheckResult(kind=k, name=p.name, status=status, error=error) for p, k in specs]  # type: ignore[arg-type]


def _missing(specs: list[tuple[Path, Kind]], results: list[CheckResult]) -> list[tuple[Path, Kind]]:
    """Specs that produced no result (results are named `<file> › <test>`)."""
    return [(p, k) for p, k in specs if not any(r.name == p.name or r.name.startswith(f"{p.name} ›") for r in results)]


def run_flows(
    specs: list[tuple[Path, Kind]],
    *,
    base_url: str,
    storage_state: dict | None,
    toggle: dict | None,
    out_dir: Path,
    timeout_s: float,
    test_timeout_s: float = 30.0,
) -> list[CheckResult]:
    """Run `specs` (path, kind) once. Artifacts of failures land under `out_dir`, paths relative to it."""
    if not specs:
        return []
    try:
        node, core = driver()
    except Exception as e:  # noqa: BLE001
        return _failed(specs, "error", f"the Playwright driver is not available: {type(e).__name__}: {e}")
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mifal-smoke-") as tmp:
        tmpdir = Path(tmp)
        state_file = None
        if storage_state:
            state_file = tmpdir / "state.json"
            state_file.write_text(json.dumps(storage_state))
            state_file.chmod(0o600)
        cfg_file = tmpdir / "config.json"
        cfg_file.write_text(json.dumps({
            "baseURL": base_url,
            "storageState": str(state_file) if state_file else None,
            "toggle": toggle,
            "specs": [{"file": str(p.resolve()), "kind": k} for p, k in specs],
            "outDir": str(out_dir.resolve()),
            "playwrightCore": str(core),
            "testTimeoutMs": int(test_timeout_s * 1000),
        }))
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")}
        try:
            proc = subprocess.run(
                [str(node), str(HARNESS), str(cfg_file)],
                capture_output=True, text=True, timeout=timeout_s, env=env, cwd=tmpdir,
            )
        except subprocess.TimeoutExpired:
            partial = _read(out_dir, specs)
            return partial + _failed(_missing(specs, partial), "timeout", f"flows did not finish within {timeout_s:g} s")
        results = _read(out_dir, specs)
        if proc.returncode != 0 or not results:
            tail = (proc.stderr or proc.stdout or "").strip()[-2000:]
            hint = f" ({INSTALL_HINT})" if "xecutable doesn't exist" in tail or "playwright install" in tail else ""
            msg = f"flow runner exited with code {proc.returncode}{hint}: {tail}"
            return results + _failed(_missing(specs, results), "error", msg)
        return results


def _read(out_dir: Path, specs: list[tuple[Path, Kind]]) -> list[CheckResult]:
    f = out_dir / "results.json"
    if not f.is_file():
        return []
    try:
        raw = json.loads(f.read_text())
    except ValueError:
        return []
    out = []
    for r in raw:
        out.append(CheckResult(
            kind=r["kind"], name=r["name"], status=r["status"], duration_ms=r.get("duration_ms", 0),
            error=r.get("error"),
            artifacts=Artifacts(screenshot=r.get("screenshot"), trace=r.get("trace"), har=r.get("har")),
        ))
    f.unlink()
    return out


def node_available() -> bool:
    try:
        node, core = driver()
        return node.is_file() and core.is_file()
    except Exception:  # noqa: BLE001
        return False


def chromium_installed() -> bool:
    try:
        node, core = driver()
        code = "import(process.argv[1]).then(m=>{const p=m.chromium.executablePath();process.stdout.write(require('fs').existsSync(p)?'1':'0')})"
        out = subprocess.run([str(node), "-e", code, core.as_uri()], capture_output=True, text=True, timeout=30)
        return out.stdout.strip() == "1"
    except Exception:  # noqa: BLE001
        return False


__all__ = ["run_flows", "node_available", "chromium_installed"]
