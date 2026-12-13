"""The phone audit's Python side (#735): the reviewers' contact-sheet section and `mifal phone-audit`."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

from mifal import phone_audit
from mifal.cli import app
from mifal.runtime import brief

ROUTES = {"routes": [
    {"pattern": "/r/:repo", "area": "board", "featureDirs": ["web/src/features/board/"]},
    {"pattern": "/r/:repo/settings", "area": "settings", "featureDirs": ["web/src/features/settings/"]},
]}
DIFF = "diff --git a/web/src/features/board/Card.tsx b/web/src/features/board/Card.tsx\n+x\n"


def _root(tmp_path: Path) -> Path:
    f = tmp_path / phone_audit.ROUTES_FILE
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps(ROUTES))
    return tmp_path


def test_slug_matches_the_ts_rule():
    assert phone_audit.slug("/r/:repo/runs/:ticket/:seq") == "r-repo-runs-ticket-seq"
    assert phone_audit.slug("*") == "star"
    assert phone_audit.slug("/") == "home"


def test_only_ui_and_ux_reviewers_get_the_section(tmp_path):
    root = _root(tmp_path)
    run_dir = tmp_path / "run"
    assert phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-ui.md", "reviewer").startswith("## Phone audit")
    assert phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-ux.md", "reviewer")
    assert phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-code.md", "reviewer") == ""
    assert phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-ui.md", "coder") == ""


def test_a_diff_that_touches_no_page_gets_no_section(tmp_path):
    root = _root(tmp_path)
    diff = "diff --git a/server/x.py b/server/x.py\n"
    assert phone_audit.reviewer_section(root, tmp_path, diff, "agent-ui.md", "reviewer") == ""


def test_missing_shots_are_one_line_that_names_the_command(tmp_path):
    text = phone_audit.reviewer_section(_root(tmp_path), tmp_path / "run", DIFF, "agent-ui.md", "reviewer")
    assert "`/r/:repo`" in text and "mifal phone-audit --route /r/:repo" in text and "/settings" not in text


def test_shots_are_listed_before_and_after_and_capped(tmp_path):
    root = _root(tmp_path)
    run_dir = tmp_path / "run"
    for phase in ("before", "after"):
        d = run_dir / "phone-audit" / phase / "board"
        d.mkdir(parents=True)
        for size in ("360", "390"):
            for theme in ("light", "dark"):
                (d / f"r-repo-{size}-{theme}.png").write_bytes(b"x")
    text = phone_audit.reviewer_section(root, run_dir, DIFF, "agent-ui.md", "reviewer")
    assert text.count("- /r/:repo") == 4
    assert "before" in text and "after" in text and "360 px · dark" in text
    many = {"routes": [{"pattern": f"/p{i}", "area": "rest", "featureDirs": ["web/src/features/board/"]} for i in range(12)]}
    (root / phone_audit.ROUTES_FILE).write_text(json.dumps(many))
    for i in range(12):
        d = run_dir / "phone-audit" / "after" / "rest"
        d.mkdir(parents=True, exist_ok=True)
        for size in ("360", "390"):
            for theme in ("light", "dark"):
                (d / f"p{i}-{size}-{theme}.png").write_bytes(b"x")
    text = phone_audit.reviewer_section(root, run_dir, DIFF, "agent-ui.md", "reviewer")
    assert text.count("\n- /p") == phone_audit.MAX_SHOTS and "more not listed" in text


def test_the_brief_section_reads_the_context(tmp_path):
    ctx = SimpleNamespace(worktree=_root(tmp_path), run_dir=tmp_path / "run", review_diff=DIFF, role="reviewer", step=SimpleNamespace(agent="agent-ux.md"))
    assert "## Phone audit" in brief._phone_section(ctx)


def _web(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    (web / "e2e").mkdir(parents=True)
    (web / "e2e" / "phone-audit.spec.ts").write_text("")
    return web


def test_find_web_dir_needs_the_spec(tmp_path):
    assert phone_audit.find_web_dir(_web(tmp_path)) == (tmp_path / "web").resolve()
    assert phone_audit.find_web_dir(tmp_path / "nope") != tmp_path / "nope"


def test_run_audit_passes_the_url_and_routes_and_reads_the_failures(tmp_path):
    web = _web(tmp_path)
    out = web / "e2e" / "__phone__"
    out.mkdir()
    seen = {}

    def runner(cmd, cwd, env):
        (out / "report.json").write_text(json.dumps({"judged": {"failures": ["/r/:repo | 360 | light | sideways-scroll: 622"], "stale": []}, "results": []}))
        seen.update(cmd=cmd, cwd=cwd, url=env.get("PHONE_AUDIT_URL"), routes=env.get("PHONE_AUDIT_ROUTES"))
        return SimpleNamespace(returncode=1)

    res = phone_audit.run_audit(web, routes=["/r/:repo"], runner=runner)
    assert res.code == 1 and res.failures == ["/r/:repo | 360 | light | sideways-scroll: 622"]
    assert seen["url"] is None and seen["routes"] == "/r/:repo" and "--project=phone-audit" in seen["cmd"]


def test_a_live_run_lists_every_violation(tmp_path):
    web = _web(tmp_path)
    out = web / "e2e" / "__phone__"
    out.mkdir()

    def runner(*a, **k):
        (out / "report.json").write_text(json.dumps({"judged": None, "results": [
            {"route": "/inbox", "size": "390", "theme": "dark", "violations": [{"rule": "touch-target", "detail": "a 30x30"}]}]}))
        return SimpleNamespace(returncode=0)

    res = phone_audit.run_audit(web, url="http://127.0.0.1:8765", runner=runner)
    assert res.failures == ["/inbox | 390 | dark | touch-target: a 30x30"]


def test_an_old_report_never_stands_in_for_a_run_that_wrote_none(tmp_path):
    web = _web(tmp_path)
    out = web / "e2e" / "__phone__"
    out.mkdir()
    (out / "report.json").write_text(json.dumps({"judged": {"failures": ["old"], "stale": []}, "results": []}))
    (out / "contact-sheet.html").write_text("old")
    res = phone_audit.run_audit(web, url="http://127.0.0.1:1", runner=lambda *a, **k: SimpleNamespace(returncode=1))
    assert res.code == 1 and res.failures == [] and not res.report.exists() and not (out / "contact-sheet.html").exists()


def test_cli_exit_codes_and_no_open(tmp_path, monkeypatch):
    web = _web(tmp_path)
    report = web / "e2e" / "__phone__" / "report.json"
    opened: list[str] = []
    monkeypatch.setattr(phone_audit, "open_sheet", lambda r: opened.append(str(r)))
    runner = CliRunner()

    def fake(code, failures):
        def run_audit(w, url=None, routes=None, runner=None):
            report.parent.mkdir(exist_ok=True)
            report.write_text("{}")
            return phone_audit.AuditResult(code=code, report=report, failures=failures)
        return run_audit

    monkeypatch.setattr(phone_audit, "run_audit", fake(1, ["/inbox | 360 | light | tab-bar: gone"]))
    res = runner.invoke(app, ["phone-audit", "--web-dir", str(web), "--no-open"])
    assert res.exit_code == 1 and "/inbox | 360 | light | tab-bar: gone" in res.output and opened == []
    monkeypatch.setattr(phone_audit, "run_audit", fake(0, []))
    res = runner.invoke(app, ["phone-audit", "--web-dir", str(web)])
    assert res.exit_code == 0 and len(opened) == 1
