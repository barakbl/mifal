"""Run Playwright flow specs with the Node bundled in the Python `playwright` package (no Node on the service)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from ..runtime import wall
from .models import Artifacts, CheckResult, Kind

HARNESS = Path(__file__).parent / "node" / "harness.mjs"
INSTALL_HINT = "install the browser with `python -m playwright install chromium`"


def driver() -> tuple[Path, Path]:
    """(node executable, playwright-core entry) of the bundled driver."""
    from playwright._impl._driver import compute_driver_executable

    node, cli = compute_driver_executable()
    core = Path(cli).parent / "index.mjs"
    return Path(node), core


def browsers_path() -> Path:
    """Where `playwright install` put the browsers (the driver would look under HOME, which the sandbox hides)."""
    if custom := os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return Path(custom)
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local"))) / "ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME", str(home / ".cache"))) / "ms-playwright"


def _run_node(cmd: list[str], env: dict[str, str], cwd: Path, timeout_s: float) -> subprocess.CompletedProcess[str]:
    """Run node in its own process group; on timeout kill the whole group (node and the Chromium it started)."""
    # #1472: the specs are code of the repo (and `--allow-child-process` lets them start any program): inside the wall of
    # the caller (`run_smoke` enters it), as everything else that runs repo code
    proc = subprocess.Popen(
        wall.wrapped(cmd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=cwd, start_new_session=True
    )
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        proc.communicate()
        raise
    except BaseException:
        _kill_group(proc)
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()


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
            fd = os.open(state_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(json.dumps(storage_state))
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
        browsers = browsers_path()
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG")}
        env.update(HOME=str(tmpdir), TMPDIR=str(tmpdir), PLAYWRIGHT_BROWSERS_PATH=str(browsers))
        # Node permission model: specs can only read the spec tree, the harness, playwright-core and the browsers,
        # and write only the temp and artifact dirs. No network from Node itself (the browser is the only client).
        # Child processes stay allowed because Playwright must start Chromium; see docs/smoke.md.
        spec_roots = {str(p.resolve().parent.parent) for p, _ in specs}
        reads = [str(HARNESS.parent), str(core.parent), str(browsers), str(tmpdir), str(out_dir.resolve()), *sorted(spec_roots)]
        writes = [str(tmpdir), str(out_dir.resolve())]
        cmd = [
            str(node), "--permission", "--allow-child-process", "--disable-warning=SecurityWarning",
            *(f"--allow-fs-read={r}" for r in reads), *(f"--allow-fs-write={w}" for w in writes),
            str(HARNESS), str(cfg_file),
        ]
        try:
            proc = _run_node(cmd, env, tmpdir, timeout_s)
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
