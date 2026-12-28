"""`--json` on every command (docs/cli.md, "JSON output"): one document on stdout, `schema` 1, errors as JSON.

The commands run against a fake client (board, triage, merged, issue), a fake service and tailscale, and a tmp home
(repo, brain, doctor, report, help). `test_every_command_is_covered` fails for a command no case here runs.
"""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import typer
from cli_helpers import add_repo, make_git_repo
from typer.testing import CliRunner

from mifal import cli, cli_help, cli_json, features, lab, tailscale
from mifal import issue_client as ic
from mifal.cli import app
from mifal.home import Home, dispose_home_engines, home_dir

runner = CliRunner()
EXEMPT = {"completion", "serve", "tui", "phone-audit"}


def all_commands() -> dict[str, Any]:
    root = typer.main.get_command(app)
    return {path.removeprefix("mifal "): cmd for path, cmd in cli_help._leaves(root, "mifal")}


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    yield
    dispose_home_engines()


def doc_of(result) -> dict:
    """stdout is exactly one JSON document."""
    document = json.loads(result.stdout)
    assert isinstance(document, dict) and document["schema"] == 1, result.stdout
    return document


def assert_error(result, code: str, exit_code: int, next_: str | None = None) -> dict:
    assert result.exit_code == exit_code, (result.stdout, result.stderr)
    document = doc_of(result)
    assert set(document) == {"schema", "error"}
    error = document["error"]
    assert set(error) == {"code", "message", "next"} and error["code"] == code and error["message"]
    if next_ is not None:
        assert error["next"] == next_
    return error


# -- the contract -----------------------------------------------------------------------------------


def test_every_command_but_the_exempt_four_accepts_json_and_documents_it():
    commands = all_commands()
    assert EXEMPT <= set(commands)
    for path, cmd in commands.items():
        text = cli_help.agent_help(cmd, f"mifal {path}")
        if path in EXEMPT:
            assert not any("--json" in p.opts for p in cmd.params if hasattr(p, "opts")) or path == "phone-audit", path
            assert "json: not available:" in text, path
        else:
            assert any("--json" in getattr(p, "opts", ()) for p in cmd.params), f"`mifal {path}` has no --json: add the option, with a `schema` field in its output (docs/cli.md, Adding a command)"
            output = next(line for line in text.splitlines() if line.startswith("output:"))
            assert "--json" in output, f"`mifal {path}`: its `output:` agent help field does not name the --json shape; add it to its @doc(...)"


def test_the_root_help_explains_json():
    text = runner.invoke(app, ["--help"]).stdout
    assert '"schema": 1' in text and "--json" in text


# -- success: one case per command ------------------------------------------------------------------


LAB_ASKED = {"id": "abc123", "state": "done", "question": "is it nice?", "started": "t", "finished": "t", "cost_usd": 0.02, "max_usd": 0.5, "code": None, "error": "",
             "result": {"answer": "cannot_test", "plan": None, "sides": None, "why": {}, "before": None, "warnings": [], "missing": None, "ticket": None,
                        "reason": "Taste cannot be counted.", "explore_note": "An Explore may help."}}


REBASED = {"case": "nothing_carried", "blocker": None, "base": "main", "branch": "mifal/issue-12", "dropped": [], "kept": [], "warnings": []}


class FakeBoardClient:
    repo = "o-r"
    base = ""

    def _url(self, path: str) -> str:  # `--dry-run` names the address it would post to
        return path

    def post_global(self, path: str, body: Any = None) -> Any:
        assert path == "/api/owner/codes"
        return {"code": "abc", "url": "http://127.0.0.1:4995/connect#abc", "expires_at": "2026-12-25T15:05:00Z"}

    def get(self, path: str) -> Any:
        if path.endswith("/stack/rebase"):
            return REBASED
        if path == "/issues/12/review/picks":  # #1473: no answer round: the answer goes the old way
            raise ic.ApiError(409, "error: this question has no answer round. next: answer it as before", "no_round")
        if path == "/workflows":
            return [{"meta": {"id": "default", "active_version": 1}, "counts": {"ready": 1}}]
        if path == "/workflows/default/board":
            return {"columns": [{"id": "ready", "title": "Ready"}], "cards": [{"number": 3, "title": "Fix it", "column": "ready"}]}
        if path == "/triage":
            return {"items": [{"number": 7, "title": "Crash"}], "recent": []}
        if "/steps/" in path:
            return {"id": "02-code", "output": "done"}
        if path == "/publish/settings":
            return {"settings": {"mode": "site", "dir": "public"}, "effective_mode": "site", "reason": None}
        if path == "/publish":
            return {"publishes": [{"id": "p1", "target": "demos/a", "issue": 5, "state": "live", "url": None, "remove": False, "created_at": "t"}]}
        if path == "/ideas/4":
            return {"id": 4, "title": "Dark mode", "maturity": "shaping", "status": "active", "tags": [], "source_kind": "page", "notes": [{"text": "a"}], "files": [], "links": [{"kind": "ticket", "target": "5"}], "brief": "## Problem\nx", "brief_versions": 2, "ticket_number": None, "total_cost_usd": 0.5}
        if path == "/ideas/4/brief/versions":
            return {"versions": [{"version": 1, "by": "you", "created_at": "t"}]}
        if path == "/lab/ask/abc123":
            return LAB_ASKED
        if path == "/deploy/merged":
            return {"state": "waiting", "configured": True, "expect": "abc123", "live": {"known": True, "sha": "1" * 40, "release": "r1"},
                    "target": {"sha": "2" * 40}, "risk": "low", "needs_yes": False, "tickets": [{"number": 14, "title": "Fix", "sha": "2" * 40, "risk": "low", "wait_for": "approval"}]}
        if path == "/lab/bench":
            return {"runs": 5, "usable": 2, "groups": [{"size": "1-3", "area": "server", "tickets": 2, "unused": 2, "explore": 0, "trial": 0}], "uses": [{"times": 0, "tickets": 2}], "left_out": [{"reason": "not_succeeded", "text": "the run did not succeed", "runs": 3}]}
        if path == "/lab/blocks":
            return {"steps": [{"id": "planner", "name": "The Planner", "sentence": "The Planner step of an old ticket is replayed."}], "changes": [],
                    "measures": [{"id": "file_match", "name": "File match", "unit": "fraction", "direction": "higher", "step": "planner", "sentence": "x", "spread": 0.29, "limit_note": "y"}]}
        if path == "/lab/experiments/4":
            return {"id": 4, "mode": "trial", "step": "own", "state": "draft", "own": {"time_limit_s": 60, "cases": {"repeat": 10}}}
        if path.startswith("/lab/experiments/"):
            return {"id": 3, "mode": "trial", "state": "counted", "version": 1, "question": "Does it?", "events": [], "earlier": [], "replications": []}
        if path.startswith("/lab/"):
            return {"items": [{"id": 3, "mode": "trial", "state": "counted", "question": "Does it?"}], "count": {"counted": 1, "with_difference": 0, "expected_false": 0.1, "text": "1 Trial counted."}}
        if path.startswith("/challenges/"):
            return {"id": 7, "target": "brain", "kind": "B1", "title": "Why?", "state": "your_call", "evidence": [{"type": "run", "ref": "5/1", "fact": "x"}], "events": [{"id": 1, "at": "t", "kind": "opened", "who": "rule", "why": ""}]}
        if path.startswith("/challenges"):
            return [{"id": 7, "target": "brain", "kind": "B1", "title": "Why?", "state": "your_call", "created_at": "t"}]
        if path.startswith("/ideas"):
            return {"ideas": [{"id": 4, "title": "Dark mode", "maturity": "spark", "tags": ["ui"]}], "starter_tags": ["ui"]}
        raise AssertionError(path)

    def get_bytes(self, path: str, timeout: float) -> bytes:
        assert path == "/lab/experiments/3/pdf"
        return b"%PDF-1.4 fake"

    def get_global(self, path: str) -> Any:
        assert path.startswith("/api/time-report")
        return {"tickets": [{"number": 9, "title": "Done", "pr": 12}]}

    def request(self, method: str, path: str, body: Any = None) -> Any:
        if path.startswith("/lab/"):
            assert method == "PATCH"
            return {"id": 3, "state": "draft", "version": 1}
        assert (method, path) == ("PUT", "/ideas/4/brief")
        return {"id": 4, "maturity": "shaping", "brief_versions": 3}

    def post_slow(self, path: str, timeout: float, body: Any = None) -> Any:
        if path == "/lab/experiments/4/check":
            side = {"exit_code": 0, "score": 1.0, "error": "", "stdout": "1\n", "stderr": "", "seconds": 0.1, "files": ["stdout.txt"]}
            return {"id": 4, "case": "check", "first": "a", "excluded": False, "a": side, "b": side}
        return {**REBASED, "changed": True, "head": "9a8b7c6", "kept_ref": None, "resumed_seq": None}

    def post(self, path: str, body: Any = None) -> Any:
        if path == "/lab/ask":
            return LAB_ASKED
        if path == "/deploy/merged":
            return {"id": "14-2", "sha": "2" * 40, "tickets": [14]}
        if path.startswith("/lab/"):
            return {"id": 3, "state": "decided" if path.endswith("/decide") else "waiting", "version": 1, "warnings": ["not confirmed"] if path.endswith("/decide") else []}
        if path.startswith("/challenges/") and path.endswith("/answer"):
            return {"request": {"id": 2, "state": "allowed" if body["answer"] == "allow" else "denied"}, "open_requests": 0, "second_look": None}
        if path in ("/publish", "/publish/upload"):
            return {"id": "p1", "issue": 5, "target": body["target"], "url": None}
        if path == "/surprise/suggest":
            return {"round": 1, "cost_usd": 0.4, "empty": False, "note": "", "cards": [{
                "id": "r1-1", "title": "Show a date", "size": "small", "problem": "p", "shape": "s", "risk": "low", "risk_reason": "r",
                "good": ["g"], "bad": ["b"], "ugly": ["u"], "board": "default", "board_cost_usd": 3.0, "evidence": [{"kind": "ticket", "ref": "88", "label": "#88"}]}]}
        if path.startswith("/surprise/cards/"):
            idea = {"id": 7, "title": "Show a date", "maturity": "closed" if path.endswith("/reject") else "in_work" if body.get("run") else "spark"}
            if path.endswith("/reject"):
                return {"idea": idea}
            return {"idea": idea, "ticket": {"number": 123, "url": "", "board": "default"} if body.get("run") else None, "state": "running" if body.get("run") else "saved", "warning": ""}
        if path == "/ideas":
            if body["text"] == "missing":
                raise ic.ApiError(422, "write something first")
            return {"idea": {"id": 4, "title": body["text"], "maturity": "spark", "tags": body.get("tags", [])}, "suggested_tags": []}
        if path.startswith("/ideas/"):
            if path.startswith("/ideas/99/"):
                raise ic.ApiError(404, "no idea #99")
            if path.endswith("/triage/preview"):
                return {"one": {"title": "Dark mode", "body": "x", "tags": [], "blocked_by": []}, "several": [], "split_error": "", "questions": [{"text": "Which?", "choice": "ask", "answer": "", "constraint": "", "ticket": 0}], "images": [], "cost_usd": 0}
            if path.endswith("/triage"):
                return {"tickets": [{"number": 12, "title": body["tickets"][0]["title"], "url": "", "tags": []}], "umbrella": None, "warnings": []}
            if path.endswith(("/close", "/reopen", "/links")):
                return {"id": 4, "maturity": "closed", "links": [body]}
            return {"id": 4, "title": "Dark mode", "maturity": "spark", "tags": [], "notes": [{"text": "a"}, {"text": body["text"]}]}
        if path.startswith("/challenges/"):
            return {"id": 7, "state": "applied" if path.endswith("/accept") else "closed", "outcome": None if path.endswith("/accept") else "dismissed"}
        if path == "/triage/apply":
            return {"applied": body["numbers"][:1], "skipped": [{"number": n, "reason": "no suggestion"} for n in body["numbers"][1:]]}
        return {"ticket": "12", "seq": 2, "status": "running"}

    def events(self):
        return ic.EventStream(io.BytesIO())

    def latest_run(self, number: int) -> dict | None:
        return {"record": {"ticket": "12", "seq": 1, "status": "succeeded", "steps": [], "issue": {"number": 12, "title": "Add x", "url": "u"}}}


@pytest.fixture
def fake_client(monkeypatch) -> FakeBoardClient:
    client = FakeBoardClient()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    monkeypatch.setattr(cli, "_server_client", lambda url, home: client)
    return client


class FakeService:
    def __init__(self) -> None:
        self.echo = typer.echo

    def line(self, text: str) -> int:
        self.echo(text)
        return 0

    def install(self, host, port, restart=False) -> int:
        return self.line("installed")

    uninstall = lambda self: self.line("removed")  # noqa: E731
    start = lambda self: self.line("started")  # noqa: E731
    stop = lambda self: self.line("stopped")  # noqa: E731
    restart = lambda self: self.line("restarted")  # noqa: E731
    status = lambda self: self.line("running, pid 1")  # noqa: E731

    def logs(self, lines=50, follow=False) -> int:
        return self.line("log line one\nlog line two")


class FakeTailscale:
    def __init__(self, backend="Running"):
        self.calls: list[list[str]] = []

    def __call__(self, args):
        out = ""
        if args[1:3] == ["status", "--json"]:
            out = json.dumps({"BackendState": "Running", "Self": {"DNSName": "mac.t.ts.net.", "UserID": 1}, "User": {"1": {"LoginName": "me@x.com"}}, "CertDomains": ["mac.t.ts.net"]})
        return subprocess.CompletedProcess(args, 0, out, "")


@pytest.fixture
def local(monkeypatch, tmp_path):
    """A registered repo, a fake service, a fake tailscale and a fake headless engine."""
    monkeypatch.setattr(cli, "_service", lambda home: FakeService())
    real = tailscale.Tailscale
    monkeypatch.setattr(cli.ts_mod, "Tailscale", lambda: real(FakeTailscale()))

    async def fake_run(home, repos, once, timeout):
        cli._log("engine started")  # progress: stderr in JSON mode
        return 0

    monkeypatch.setattr(cli, "_run_headless", fake_run)
    root = make_git_repo(tmp_path / "proj")
    (root / "site").mkdir()
    (root / "site" / "index.html").write_text("<p>hi</p>\n")
    return root


def _setup_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=vault, check=True, capture_output=True)
    (vault / "index.md").write_text("# index\n")
    return vault


def _cases(root: Path, vault: Path) -> list[tuple[list[str], dict | None]]:
    """(argv, keys the document must have). `None` keys: only the schema and ok/lines."""
    old = vault.parent / "old-vault" / "repos" / "o" / "r" / "gotchas"
    old.mkdir(parents=True, exist_ok=True)
    (old / "a.md").write_text("# A gotcha\n\nbody\n", encoding="utf-8")
    (root / "lab.yaml").write_text("question: Does it?\nbackground: Nothing known\n")
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")  # `lab try-box --dry-run` asks the toggle, not the server
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/acme/proj.git"], cwd=root, capture_output=True)  # `brain remember` names the repo
    return [
        (["version"], {"version": cli.__version__}),
        (["open", "--print"], {"url": "http://127.0.0.1:4995/connect#abc"}),
        (["report", "time"], {"tickets": []}),
        (["service", "install"], {"ok": True, "lines": ["installed"]}),
        (["service", "uninstall", "--yes"], {"ok": True}),
        (["service", "start"], {"ok": True}),
        (["service", "stop"], {"ok": True}),
        (["service", "restart"], {"ok": True}),
        (["service", "status"], {"ok": True, "lines": ["running, pid 1"]}),
        (["service", "logs"], {"ok": True, "lines": ["log line one", "log line two"]}),
        (["run", "--once"], {"ok": True, "once": True}),
        (["repo", "add", str(root), "--id", "proj", "--no-explore"], {"ok": True, "repo": {"id": "proj"}}),
        (["repo", "list"], {"repos": [{"id": "proj"}]}),
        (["brain", "remember", "Keep it", "--repo", "proj", "--dry-run"], {"dry_run": True, "status": "dry_run"}),
        (["repo", "rename", "proj", "proj2"], {"ok": True, "renamed": {"from": "proj", "to": "proj2"}}),
        (["repo", "remove", "proj2", "--yes"], {"ok": True, "removed": "proj2"}),
        (["doctor"], {}),
        (["brain", "path"], {}),
        (["brain", "import-vault", str(old.parents[3]), "--vault", str(vault)], {"ok": True, "imported": ["repos/o/r/gotchas/a.md"]}),
        (["brain", "search", "index", "--vault", str(vault)], {"results": []}),
        (["brain", "scope-notes", "--repo", "o/r", "--repo-dir", str(root), "--vault", str(vault)], {"ok": True, "changed": []}),
        (["brain", "rebuild-usage", "--repo-dir", str(root)], {"ok": True, "steps": 0}),
        (["issue", "status", "12"], {"record": {"status": "succeeded"}}),
        (["issue", "status", "12", "--step", "02-code"], {"output": "done"}),
        (["issue", "answer", "12", "-a", "yes"], {"ok": True, "ticket": "12", "seq": 2, "status": "running"}),
        (["issue", "pick", "12", "--no-pick", "--dry-run"], {"dry_run": True}),
        (["issue", "extend", "12", "--minutes", "60"], {"ok": True, "ticket": "12", "seq": 2, "status": "running"}),
        (["issue", "close", "12", "--yes"], {"ok": True}),
        (["issue", "cancel", "12", "--yes"], {"ok": True}),
        (["issue", "retry", "12"], {"ok": True}),
        (["issue", "send-back", "12", "--note", "fix the join"], {"ok": True}),
        (["issue", "accept-design", "12", "--reason", "fine", "--yes"], {"ok": True, "ticket": 12}),
        (["issue", "check-design", "12"], {"ok": True, "ticket": 12}),
        (["issue", "rebase", "12"], {"ok": True, "case": "nothing_carried", "changed": True, "head": "9a8b7c6"}),
        (["idea", "add", "dark mode", "--tag", "ui"], {"ok": True, "idea": {"id": 4, "tags": ["ui"]}}),
        (["idea", "list"], {"ideas": [{"id": 4}]}),
        (["idea", "note", "4", "also phone"], {"ok": True, "idea": {"id": 4}}),
        (["idea", "show", "4"], {"ok": True, "idea": {"id": 4, "brief_versions": 2}}),
        (["idea", "brief", "4"], {"brief": "## Problem\nx", "versions": 2}),
        (["idea", "brief", "4", "--versions"], {"versions": [{"version": 1}]}),
        (["idea", "close", "4", "--reason", "later"], {"ok": True, "idea": {"id": 4, "maturity": "closed"}}),
        (["idea", "reopen", "4"], {"ok": True, "idea": {"id": 4}}),
        (["idea", "link", "4", "--ticket", "5"], {"ok": True, "idea": {"id": 4}}),
        (["idea", "triage", "4"], {"ok": True, "tickets": [{"number": 12, "title": "Dark mode"}], "warnings": []}),
        (["idea", "suggest", "--focus", "onboarding"], {"ok": True, "round": 1, "cards": [{"id": "r1-1", "risk": "low"}]}),
        (["idea", "take", "r1-1"], {"ok": True, "state": "saved", "idea": {"id": 7}}),
        (["idea", "take", "r1-1", "--run"], {"ok": True, "state": "running", "ticket": {"number": 123}}),
        (["idea", "reject", "r1-1", "--reason", "tried"], {"ok": True, "idea": {"id": 7, "maturity": "closed"}}),
        (["board", "list"], {"workflows": [{"meta": {"id": "default"}}]}),
        (["board", "show"], {"cards": [{"number": 3}]}),
        (["challenger", "list"], {"items": [{"id": 7}]}),
        (["challenger", "show", "7"], {"id": 7, "state": "your_call"}),
        (["challenger", "accept", "7"], {"ok": True, "id": 7, "state": "applied"}),
        (["challenger", "dismiss", "7", "--reason", "no"], {"ok": True, "id": 7, "outcome": "dismissed"}),
        (["challenger", "undo", "7"], {"ok": True, "id": 7}),
        (["challenger", "allow", "7", "2"], {"ok": True, "id": 7, "request": 2, "state": "allowed"}),
        (["challenger", "deny", "7", "2"], {"ok": True, "id": 7, "request": 2, "state": "denied"}),
        (["lab", "list"], {"items": [{"id": 3}], "count": {"counted": 1}}),
        (["lab", "show", "3"], {"id": 3, "state": "counted"}),
        (["lab", "ask", "is it nice?"], {"ok": True, "id": "abc123", "state": "done", "result": {"answer": "cannot_test"}, "saved": None}),
        (["lab", "ask", "is it nice?", "--dry-run"], {"dry_run": True}),
        (["agent", "stop"], {"ok": True, "step": {"run": "9/1", "id": "03-coder"}, "dry_run": False, "programs": [], "stopped": []}),
        (["lab", "bench"], {"runs": 5, "usable": 2, "groups": [{"size": "1-3"}], "uses": [{"times": 0}], "left_out": [{"reason": "not_succeeded"}]}),
        (["lab", "blocks"], {"steps": [{"id": "planner"}], "changes": [], "measures": [{"id": "file_match", "unit": "fraction", "direction": "higher"}]}),
        (["lab", "new", "--file", str(root / "lab.yaml")], {"ok": True, "id": 3}),
        (["lab", "new", "--replicates", "3", "--budget", "20"], {"ok": True, "id": 3}),
        (["lab", "edit", "3", "--file", str(root / "lab.yaml")], {"ok": True, "id": 3}),
        (["lab", "edit", "3", "--submit"], {"ok": True, "id": 3, "state": "waiting"}),
        (["lab", "edit", "3", "--new-version"], {"ok": True, "id": 3}),
        (["lab", "approve", "3"], {"ok": True, "id": 3}),
        (["lab", "no-wait", "3"], {"ok": True, "id": 3, "no_wait": False, "warnings": ["This experiment now shares your Claude usage limit with running tickets. If the limit is reached, tickets pause too."]}),
        (["lab", "stop", "3", "--reason", "too costly"], {"ok": True, "id": 3}),
        (["lab", "decide", "3", "adopted", "--note", "good"], {"ok": True, "id": 3, "state": "decided", "warnings": ["not confirmed"]}),
        (["lab", "check", "4"], {"id": 4, "case": "check", "first": "a", "excluded": False}),
        (["lab", "check", "4", "--dry-run"], {"dry_run": True}),
        (["lab", "try-box", "--dry-run"], {"dry_run": True}),
        (["lab", "pdf", "3", "--output", str(root / "experiment-3.pdf")], {"ok": True, "id": 3, "path": str(root / "experiment-3.pdf"), "bytes": 13}),
        (["triage", "list"], {"items": [{"number": 7}]}),
        (["triage", "set", "7", "--board", "default"], {"ok": True, "ticket": 7, "board": "default", "priority": "normal"}),
        (["triage", "apply", "7"], {"ok": True, "applied": [7], "skipped": []}),
        (["triage", "undo", "7", "--yes"], {"ok": True, "ticket": 7}),
        (["publish", "push", str(root / "site"), "--to", "demos/a"], {"ok": True, "issue": 5, "target": "demos/a", "dir": "public", "files": 1}),
        (["publish", "rm", "demos/a"], {"ok": True, "issue": 5, "target": "demos/a"}),
        (["publish", "list"], {"publishes": [{"target": "demos/a", "state": "live"}]}),
        (["merged"], {"tickets": [{"number": 9}]}),
        (["help"], {"path": "mifal"}),
        (["help", "--all"], {}),
        (["tailscale", "status"], {"ok": True}),
        (["tailscale", "off"], {"ok": True}),
        (["tailscale", "allow", "a@x.com"], {"ok": True}),
        (["tailscale", "disallow", "a@x.com"], {"ok": True}),
        (["deploy", "list"], {"ok": True, "state": "waiting", "tickets": [{"number": 14}]}),
        (["deploy", "merged", "--yes"], {"ok": True, "id": "14-2", "tickets": [14]}),
        (["merge", "defaults"], {"ok": True, "merge_manager": False, "auto": ["low"], "authors": [], "changed": False}),
    ]


def _matches(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and _matches(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) >= len(expected) and all(_matches(a, e) for a, e in zip(actual, expected))
    return actual == expected


def test_every_command_prints_one_json_document(fake_client, local, tmp_path, monkeypatch):
    for name, value in {"MIFAL_RUN": "9/1", "MIFAL_STEP": "03-coder", "MIFAL_ROOT": str(tmp_path)}.items():
        monkeypatch.setenv(name, value)  # `mifal agent stop` reads the step's mark (#1490)
    vault = _setup_vault(tmp_path)
    ran: set[str] = set()
    for argv, expected in _cases(local, vault):
        result = runner.invoke(app, [*argv, "--json"])
        # doctor exits 1 when a check fails, and that depends on the machine running the test
        allowed = (0, 1) if argv[0] == "doctor" else (0,)
        assert result.exit_code in allowed, (argv, result.stdout, result.stderr)
        document = doc_of(result)
        assert "error" not in document, argv
        assert _matches(document, expected), (argv, document)
        ran.add(" ".join(a for a in argv[:2] if not a.startswith(("-", "/"))) if argv[0] in {"report", "service", "repo", "brain", "issue", "idea", "board", "triage", "challenger", "lab", "tailscale", "publish", "merge", "agent", "deploy"} else argv[0])
    assert {"doctor", "report time", "version"} <= ran
    # every command is covered: a new command without a case here fails this list
    commands = set(all_commands()) - EXEMPT
    covered = {" ".join(argv[: 2 if argv[0] in {"report", "service", "repo", "brain", "issue", "idea", "board", "triage", "challenger", "lab", "tailscale", "publish", "merge", "agent", "deploy"} else 1]) for argv, _ in _cases(local, vault)}
    assert commands <= covered | {"issue watch", "smoke"}, sorted(commands - covered)


def test_deploy_merged_is_refused_in_an_agent_and_dry_run_only_reads(fake_client, monkeypatch):
    posts: list[str] = []
    monkeypatch.setattr(fake_client, "post", lambda path, body=None: posts.append(path), raising=False)
    monkeypatch.setenv("MIFAL_AGENT", "1")
    refused = runner.invoke(app, ["deploy", "merged", "--yes", "--json"])
    assert refused.exit_code == 5 and doc_of(refused)["error"]["code"] == "agent_refused"
    monkeypatch.delenv("MIFAL_AGENT")
    dry = runner.invoke(app, ["deploy", "merged", "--dry-run", "--json"])
    assert dry.exit_code == 0 and doc_of(dry)["dry_run"] is True
    assert posts == []  # neither asked the server to deploy


def test_the_documents_of_help_and_doctor(fake_client, local):
    doc = doc_of(runner.invoke(app, ["help", "--all", "--json"]))
    assert {"mifal", "mifal version", "mifal issue watch"} <= {c["path"] for c in doc["commands"]}
    doc = doc_of(runner.invoke(app, ["doctor", "--json"]))
    assert isinstance(doc["ok"], bool) and doc["checks"]
    assert set(doc["checks"][0]) == {"id", "ok", "detail", "fix", "fix_needs_person", "docs"}


def test_issue_watch_prints_json_lines(fake_client):
    result = runner.invoke(app, ["issue", "watch", "12", "--json"])
    assert result.exit_code == 0, result.stderr
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert lines and all(obj["schema"] == 1 for obj in lines)
    assert lines[0]["event"] == "update" and lines[0]["ticket"] == "12" and lines[0]["message"]
    assert lines[-1]["event"] == "end" and lines[-1]["status"] == "succeeded" and lines[-1]["at"].endswith("Z")


def test_issue_watch_a_failed_run_keeps_exit_1(fake_client, monkeypatch):
    monkeypatch.setattr(fake_client, "latest_run", lambda n: {"record": {"ticket": "12", "seq": 1, "status": "failed", "steps": [], "issue": {"number": 12, "title": "t", "url": "u"}}})
    result = runner.invoke(app, ["issue", "watch", "12", "--json"])
    assert result.exit_code == 1
    assert [json.loads(line)["event"] for line in result.stdout.splitlines()][-1] == "end"


def test_issue_watch_not_found_is_an_error_line(fake_client, monkeypatch):
    def gone(number):
        raise ic.ApiError(404, "no such issue")

    monkeypatch.setattr(fake_client, "latest_run", gone)
    result = runner.invoke(app, ["issue", "watch", "12", "--json"])
    assert result.exit_code == 4
    error = json.loads(result.stdout.splitlines()[-1])
    assert error["schema"] == 1 and error["error"]["code"] == "not_found" and error["error"]["next"]


def test_service_logs_follow_is_json_lines(local, monkeypatch, tmp_path):
    log = tmp_path / "service.log"
    log.write_text("one\ntwo\n")
    monkeypatch.setattr(cli.service, "log_path", lambda home: log)

    class Proc:
        stdout = iter(["one\n", "two\n"])

        def terminate(self): ...
        def wait(self): ...

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Proc())
    result = runner.invoke(app, ["service", "logs", "-f", "--json"])
    assert result.exit_code == 0
    assert [json.loads(line) for line in result.stdout.splitlines()] == [{"schema": 1, "line": "one"}, {"schema": 1, "line": "two"}]


def test_smoke_json_keeps_the_report_and_adds_schema(tmp_path):
    from smoke_fake_service import TOKEN, FakeService as SmokeService
    import yaml

    svc = SmokeService().start()
    try:
        project = add_repo(make_git_repo(tmp_path / "r"), "r")
        (project.root / ".mifal" / "prod.yaml").write_text(yaml.safe_dump({"url": svc.url, "smoke_token": TOKEN}))
        result = runner.invoke(app, ["smoke", "--repo", "r", "--out", str(tmp_path / "out"), "--json"])
        assert result.exit_code == 0, result.stderr
        document = doc_of(result)
        assert document["summary"]["passed"] == 1
    finally:
        svc.stop()


def test_triage_apply_with_a_skipped_ticket_keeps_its_document_and_exit_1(fake_client):
    result = runner.invoke(app, ["triage", "apply", "7", "8", "--json"])
    assert result.exit_code == 1
    document = doc_of(result)
    assert document["ok"] is False and document["applied"] == [7] and document["skipped"][0]["number"] == 8


# -- errors: one failure per command family ---------------------------------------------------------


class DownClient(FakeBoardClient):
    def get(self, path):
        raise ic.ServerUnreachable("connection refused")

    get_global = get
    post = lambda self, path, body=None: self.get(path)  # noqa: E731
    latest_run = lambda self, number: self.get("")  # noqa: E731


@pytest.mark.parametrize("argv", [["issue", "status", "12"], ["board", "list"], ["triage", "list"], ["triage", "undo", "7", "--yes"], ["merged"], ["issue", "cancel", "12", "--yes"], ["idea", "add", "x"], ["idea", "list"], ["idea", "note", "4", "x"]])
def test_server_down_is_server_unreachable_with_next_mifal_serve(monkeypatch, argv):
    client = DownClient()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    monkeypatch.setattr(cli, "_server_client", lambda url, home: client)
    result = runner.invoke(app, [*argv, "--json"])
    error = assert_error(result, "server_unreachable", 3, "mifal serve")
    assert "mifal serve is not reachable" in error["message"]
    assert "error: mifal serve is not reachable" in result.stderr  # the human text is on stderr, the JSON alone on stdout


def test_a_409_is_refused(fake_client, monkeypatch):
    def conflict(path, body=None):
        raise ic.ApiError(409, "not allowed now")

    monkeypatch.setattr(fake_client, "post", conflict)
    error = assert_error(runner.invoke(app, ["issue", "close", "12", "--yes", "--json"]), "refused", 5, "mifal issue status 12")
    assert "not allowed now" in error["message"]
    assert_error(runner.invoke(app, ["triage", "undo", "7", "--yes", "--json"]), "refused", 5, "mifal triage list")


def test_not_waiting_and_agent_refused_have_their_own_codes(fake_client, monkeypatch):
    def not_waiting(path, body=None):
        raise ic.ApiError(409, "no review", reason="not_waiting")

    monkeypatch.setattr(fake_client, "post", not_waiting)
    assert_error(runner.invoke(app, ["issue", "answer", "12", "--json"]), "not_waiting", 5)
    monkeypatch.setenv("MIFAL_AGENT", "1")
    assert_error(runner.invoke(app, ["issue", "cancel", "12", "--yes", "--json"]), "agent_refused", 5)


def test_not_found_is_exit_4(fake_client, monkeypatch):
    def missing(path):
        raise ic.ApiError(404, "no such workflow")

    monkeypatch.setattr(fake_client, "get", missing)
    assert_error(runner.invoke(app, ["board", "show", "nope", "--json"]), "not_found", 4, "mifal board list")


def test_repo_family_errors(tmp_path):
    assert_error(runner.invoke(app, ["repo", "remove", "nope", "--yes", "--json"]), "not_found", 4, "mifal repo list")
    assert_error(runner.invoke(app, ["repo", "rename", "nope", "x", "--json"]), "not_found", 4)
    assert_error(runner.invoke(app, ["repo", "add", str(tmp_path / "missing"), "--no-explore", "--json"]), "failed", 1)


def test_local_commands_errors(tmp_path):
    assert_error(runner.invoke(app, ["doctor", "--repo", "nope", "--json"]), "not_found", 4, "mifal repo list")
    assert_error(runner.invoke(app, ["report", "time", "--repo", "nope", "--json"]), "not_found", 4)
    assert_error(runner.invoke(app, ["smoke", "--repo", "nope", "--json"]), "not_found", 4)
    assert_error(runner.invoke(app, ["brain", "search", "x", "--vault", str(tmp_path / "none"), "--json"]), "failed", 1)
    assert_error(runner.invoke(app, ["help", "no-such", "--json"]), "not_found", 4)
    assert_error(runner.invoke(app, ["run", "--once", "--json"]), "usage", 2, "mifal repo add PATH")


def test_bad_usage_is_a_json_error_with_exit_2(fake_client):
    error = assert_error(runner.invoke(app, ["issue", "status", "--json"]), "usage", 2)
    assert "N" in error["message"] or "Missing" in error["message"]
    assert_error(runner.invoke(app, ["issue", "status", "abc", "--json"]), "usage", 2)
    assert_error(runner.invoke(app, ["no-such-command", "--json"]), "usage", 2)
    assert_error(runner.invoke(app, ["version", "--bogus", "--json"]), "usage", 2)
    assert_error(runner.invoke(app, ["triage", "set", "7", "--board", "d", "-p", "urgent", "--json"]), "usage", 2)


def test_an_unexpected_exception_is_an_internal_error(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaput")

    monkeypatch.setattr(cli, "_open_home", boom)
    error = assert_error(runner.invoke(app, ["repo", "list", "--json"]), "internal", 1)
    assert "kaput" in error["message"]


def test_warnings_go_to_stderr_and_stdout_stays_one_document(local):
    result = runner.invoke(app, ["run", "--once", "--json"])
    assert result.exit_code == 0
    assert "engine started" in result.stderr
    assert doc_of(result) == {"schema": 1, "ok": True, "once": True}


def test_without_json_nothing_changes(fake_client):
    result = runner.invoke(app, ["merged"])
    assert result.exit_code == 0 and "schema" not in result.stdout


def test_exempt_commands_have_no_json_option():
    for path in ("completion", "serve", "tui"):
        result = runner.invoke(app, [*path.split(), "--json"])
        assert result.exit_code == 2, path
    assert cli_json.EXEMPT.keys() >= EXEMPT


def test_idea_add_sends_the_source_and_rejects_unknown_ones(fake_client):
    sent: list[dict] = []
    real = fake_client.post
    fake_client.post = lambda path, body=None: (sent.append(body), real(path, body))[1]  # noqa: E731
    result = runner.invoke(app, ["idea", "add", "dark mode", "--source", "claude", "--detail", "  refactor chat  ", "--json"])
    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert sent == [{"text": "dark mode", "source_kind": "claude", "source_detail": "refactor chat"}]
    assert_error(runner.invoke(app, ["idea", "add", "x", "--source", "telegram", "--json"]), "usage", 2, "use --source cli or --source claude")
    assert len(sent) == 1


def test_idea_errors_and_dry_run(fake_client):
    assert_error(runner.invoke(app, ["idea", "add", "   ", "--json"]), "usage", 2)
    assert_error(runner.invoke(app, ["idea", "add", "missing", "--json"]), "usage", 2, "mifal idea add --help")
    assert_error(runner.invoke(app, ["idea", "note", "99", "later", "--json"]), "not_found", 4, "mifal idea list")
    posted: list[str] = []
    fake_client.base = ""
    fake_client._url = lambda path: path
    fake_client.post = lambda path, body=None: posted.append(path)  # noqa: E731
    for argv in (["idea", "add", "x"], ["idea", "note", "4", "x"]):
        result = runner.invoke(app, [*argv, "--dry-run"])
        assert result.exit_code == 0, (result.stdout, result.stderr)
    assert posted == []


def test_try_box_json_documents(monkeypatch, tmp_path):
    from mifal import lab_box, lab_try

    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
    report = lab_try.TryReport(
        check_only=True, locked=[lab_try.Worked(label, True, "unreachable") for label in lab_box.CHECK_NAMES.values()], removed=True,
    )

    async def fine(home, agents, *, check_only=False, say=None):
        return report

    real = lab_try.run_try
    monkeypatch.setattr(lab_try, "run_try", fine)
    document = doc_of(runner.invoke(app, ["lab", "try-box", "--check-only", "--json"]))
    assert document["ok"] is True and document["box_removed"] is True and len(document["locked"]) == 5 and document["worked"] == []
    assert set(document) >= {"check_only", "locked", "worked", "refused", "calls", "median_call_s", "longest_call_s", "cost_usd", "trace"}

    async def locked(home, agents, *, check_only=False, say=None):
        raise lab_box.BoxLocked("the locked-box check failed for: GitHub", {**{n: [] for n in lab_box.CHECK_NAMES}, "github": ["github.com"]})

    monkeypatch.setattr(lab_try, "run_try", locked)
    result = runner.invoke(app, ["lab", "try-box", "--check-only", "--json"])
    error = assert_error(result, "box_not_locked", 1)
    assert "GitHub" in error["message"]

    monkeypatch.setattr(lab_try, "run_try", real)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert_error(runner.invoke(app, ["lab", "try-box", "--check-only", "--json"]), "docker_missing", 1)
    monkeypatch.setenv("MIFAL_AGENT", "1")
    assert_error(runner.invoke(app, ["lab", "try-box", "--json"]), "agent_refused", 5)
