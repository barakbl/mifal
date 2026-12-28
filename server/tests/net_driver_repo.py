"""A small made-up repo for the safety net driver tests: two routes in two folders, a harness made of two scripts."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from engine_stubs import Harness, sh

from mifal import yamlio
from mifal.schemas import LanguageGauges, NetTargets, NetView, Survey

PY = sys.executable
API = {"a": '@r.get("/a")\ndef a(x):\n    return x > 1\n', "b": '@r.get("/b")\ndef b(x):\n    return x > 2\n'}

#: what the harness command checks: the program is as written. A mutant is "killed" because the command fails on it.
CHECK = '''import pathlib, sys
API = %r
import os, signal, subprocess, urllib.request
if not all(pathlib.Path(f"app/{k}/api.py").read_text() == v for k, v in API.items()):
    sys.exit(1)
server = os.environ.get("MIFAL_NET_SERVER")
if server:  # the same test against the program the harness was told to start
    proc = subprocess.Popen(server, shell=True, stdout=subprocess.PIPE, text=True, start_new_session=True)
    try:
        port = int(proc.stdout.readline())
        urllib.request.urlopen(f"http://127.0.0.1:{port}/a", timeout=30).read()
    except Exception as exc:
        print("scenario a.spec.ts failed:", exc)
        sys.exit(1)
    finally:  # the whole group: a shell that does not exec its command would leave the server holding our output open
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
''' % API

#: a reach report with absolute paths, as a coverage tool writes it: a route counts as reached when a scenario tags it
REACH = '''import json, pathlib, sys
root = pathlib.Path(".").resolve()
given = [f for a in sys.argv[2:] for f in (pathlib.Path(a).glob("*.spec.ts") if pathlib.Path(a).is_dir() else [pathlib.Path(a)])]
tags = " ".join(p.read_text() for p in (given or (root / "e2e" / "net").glob("*.spec.ts")))
files = {}
for k in ("a", "b"):
    hit = f"http_route:/{k}" in tags
    files[str(root / f"app/{k}/api.py")] = {"executed_lines": [1, 2, 3] if hit else [], "missing_lines": [] if hit else [1, 2, 3]}
files["/somewhere/else/outside.py"] = {"executed_lines": [1], "missing_lines": []}
json.dump({"files": files}, open(sys.argv[1], "w"))
'''


def write_config(h: Harness, **net: object) -> None:
    path = h.project.mifal_dir / "net-config-test"
    cfg = yamlio.load(h.project.config_path.read_text(encoding="utf-8")) if h.project.config_path.is_file() else {}
    cfg = cfg if isinstance(cfg, dict) else {}
    cfg["net"] = {"harness_command": f"{PY} e2e/net/harness/check.py", **net}
    h.project.config_path.write_text(yamlio.dump(cfg), encoding="utf-8")
    path.unlink(missing_ok=True)


#: a small server: `server.py ok` answers 200 to everything, `server.py bad` answers 500. It prints its port first.
SERVER = '''import http.server, sys
status = 200 if sys.argv[1] == "ok" else 500
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b"x")
    def log_message(self, *a):
        pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
print(srv.server_address[1], flush=True)
srv.serve_forever()
'''


def make_net_repo(h: Harness, issue: int = 1, targets: dict[str, str] | None = None, scenario_reach: bool = False, **net: object) -> None:
    """The repo's base commit holds the program and the harness; an approved net on an umbrella issue that exists."""
    root: Path = h.root
    for k, text in API.items():
        (root / "app" / k).mkdir(parents=True)
        (root / "app" / k / "api.py").write_text(text, encoding="utf-8")
    harness = root / "e2e" / "net" / "harness"
    harness.mkdir(parents=True)
    (harness / "check.py").write_text(CHECK, encoding="utf-8")
    (harness / "reach.py").write_text(REACH, encoding="utf-8")
    command = f"{PY} e2e/net/harness/reach.py {{report}}" + (" {scenarios}" if scenario_reach else "")
    manifest = {"reach": {"python": {"command": command, "report": "reach-report.json"}}}
    if targets:
        manifest["targets"] = {name: {"command": f"{PY} e2e/net/harness/server.py {kind}"} for name, kind in targets.items()}
        (harness / "server.py").write_text(SERVER, encoding="utf-8")
    (harness / "harness.json").write_text(json.dumps(manifest), encoding="utf-8")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "the program and its harness", cwd=root)
    sh("git", "push", "origin", "main", cwd=root)
    write_config(h, **net)
    h.gh.add_issue("Safety net: the whole repo", body="Umbrella.", labels=("safety-net",), number=issue)
    approve(h, issue)


def approve(h: Harness, issue: int = 1, harness_issue: int | None = None, **survey: object) -> None:
    d = h.project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    langs = [LanguageGauges(language="python", reach_available=True, mutation_available=True, tool="coverage.py")]
    s = Survey(languages=langs, targets=NetTargets(surface=100, reach=90, mutation=80), **survey)  # type: ignore[arg-type]
    (d / f"{issue}.json").write_text(NetView(issue=issue, state="approved", scope="repo", survey=s, harness_issue=harness_issue).model_dump_json(), encoding="utf-8")


def merge_scenario(h: Harness, child: int, route: str) -> None:
    """The ticket's PR lands on main: the scenario file is pushed, the PR is merged, the issue closes."""
    spec = h.root / "e2e" / "net" / f"{route}.spec.ts"
    spec.write_text(f"// @surface:http_route:/{route}\nimport {{ test }} from '@playwright/test';\n", encoding="utf-8")
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", f"scenario for /{route}", cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)
    pr = h.gh.create_pr(f"mifal/issue-{child}", "main", f"Scenario /{route}", "")
    h.gh.merge_pr(pr.number)
    h.gh.close_issue(child)
