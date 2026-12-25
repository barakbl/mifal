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
    assert phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-ui-ux.md", "reviewer") == \
        phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-ui.md", "reviewer")
    assert phone_audit.reviewer_section(root, run_dir, DIFF, "agents/agent-reviewer.md", "reviewer") == ""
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
        for size in phone_audit.SHOT_SIZES:
            for theme in ("light", "dark"):
                (d / f"r-repo-{size}-{theme}.png").write_bytes(b"x")
    text = phone_audit.reviewer_section(root, run_dir, DIFF, "agent-ui.md", "reviewer")
    # the open Duo (951 px) is one of the three sizes the reviewers see (#1376)
    assert phone_audit.SHOT_SIZES == ("360", "390", "iphone-open")
    assert text.count("- /r/:repo") == 6 and "951 px (Duo open) · light" in text
    assert "before" in text and "after" in text and "360 px · dark" in text
    many = {"routes": [{"pattern": f"/p{i}", "area": "rest", "featureDirs": ["web/src/features/board/"]} for i in range(12)]}
    (root / phone_audit.ROUTES_FILE).write_text(json.dumps(many))
    for i in range(12):
        d = run_dir / "phone-audit" / "after" / "rest"
        d.mkdir(parents=True, exist_ok=True)
        for size in phone_audit.SHOT_SIZES:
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


# -- #750: the run's before/after shots ------------------------------------------------------------


def test_shot_file_finds_a_png_or_the_jpeg_fallback(tmp_path):
    (tmp_path / "board").mkdir()
    assert phone_audit.shot_file(tmp_path, "board/x-360-light") is None
    (tmp_path / "board/x-360-light.jpg").write_bytes(b"j")
    assert phone_audit.shot_file(tmp_path, "board/x-360-light").suffix == ".jpg"
    (tmp_path / "board/x-360-light.png").write_bytes(b"p")
    assert phone_audit.shot_file(tmp_path, "board/x-360-light").suffix == ".png"


def _state(run_dir: Path, **kw) -> None:
    from mifal.schemas import PhoneState

    f = run_dir / "phone-audit" / "state.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(PhoneState(**kw).model_dump_json())


def test_the_section_lists_jpeg_shots_violations_and_what_was_not_shot(tmp_path):
    root, run_dir = _root(tmp_path), tmp_path / "run"
    d = run_dir / "phone-audit" / "after" / "board"
    d.mkdir(parents=True)
    (d / "r-repo-360-light.jpg").write_bytes(b"j")
    _state(
        run_dir, violations=["/r/:repo | 360 | light | touch-target: 30x30 button", "/other | 360 | light | x: y"],
        skipped=[{"pattern": "/r/:repo/settings", "reason": "over the route limit"}],
    )
    diff = DIFF + "diff --git a/web/src/features/settings/A.tsx b/web/src/features/settings/A.tsx\n"
    text = phone_audit.reviewer_section(root, run_dir, diff, "agent-ui.md", "reviewer")
    assert "r-repo-360-light.jpg" in text and "before none" in text
    assert "touch-target: 30x30 button" in text and "/other" not in text
    assert "Not shot: `/r/:repo/settings` (over the route limit)" in text


def test_no_shots_still_names_the_skipped_routes(tmp_path):
    root, run_dir = _root(tmp_path), tmp_path / "run"
    _state(run_dir, skipped=[{"pattern": "/r/:repo", "reason": "after: time limit"}])
    text = phone_audit.reviewer_section(root, run_dir, DIFF, "agent-ui.md", "reviewer")
    assert "no phone screenshots" in text and "`/r/:repo` (after: time limit)" in text


def test_the_shots_view_pairs_before_and_after(tmp_path):
    run_dir = tmp_path / "run"
    for side in ("before", "after"):
        d = run_dir / "phone-audit" / side / "board"
        d.mkdir(parents=True)
        (d / "r-repo-360-light.png").write_bytes(b"p")
    (run_dir / "phone-audit" / "after" / "board" / "r-repo-390-dark.jpg").write_bytes(b"j")
    _state(run_dir, areas={"/r/:repo": "board"}, before_sha="a", after_sha="b")
    view = phone_audit.shots_view(run_dir)
    assert view.before_sha == "a" and view.routes[0].pattern == "/r/:repo"
    pairs = {(p.size, p.theme): (p.before, p.after) for p in view.routes[0].shots}
    assert pairs == {
        ("360", "light"): ("before/board/r-repo-360-light.png", "after/board/r-repo-360-light.png"),
        ("390", "dark"): (None, "after/board/r-repo-390-dark.jpg"),
    }
    assert phone_audit.shots_view(tmp_path / "none").routes == []


def test_run_audit_with_an_out_folder_uses_its_own_port_home_and_limits(tmp_path):
    web = tmp_path / "web"
    out = tmp_path / "out"
    seen = {}

    def runner(cmd, cwd, env, timeout=None):
        seen.update(env=env, timeout=timeout)
        out.joinpath("report.json").write_text(json.dumps({"results": [{"route": "/r/:repo", "size": "360", "theme": "light", "violations": [{"rule": "r", "detail": "d"}]}], "judged": {"failures": [], "stale": []}}))
        return SimpleNamespace(returncode=1)

    res = phone_audit.run_audit(web, routes=["/r/:repo"], runner=runner, out=out, sizes=["360", "390"], themes=["light"], timeout=60)
    env = seen["env"]
    assert env["PHONE_AUDIT_OUT"] == str(out) and env["PHONE_AUDIT_SIZES"] == "360,390" and env["PHONE_AUDIT_THEMES"] == "light"
    assert int(env["PHONE_AUDIT_PORT"]) > 0 and env["PHONE_AUDIT_ROOT"] != "" and "UV_NO_SYNC" not in env and "UV_PROJECT_ENVIRONMENT" not in env and seen["timeout"] == 60
    assert res.failures == ["/r/:repo | 360 | light | r: d"] and not res.timed_out  # every violation, not the ratchet's
    assert not Path(env["PHONE_AUDIT_ROOT"]).parent.exists()  # the scratch home is removed


def test_run_audit_reports_a_timeout_and_keeps_going(tmp_path):
    import subprocess

    def runner(cmd, cwd, env, timeout=None):
        raise subprocess.TimeoutExpired(cmd, timeout)

    res = phone_audit.run_audit(tmp_path / "web", runner=runner, out=tmp_path / "out", timeout=5)
    assert res.timed_out and res.failures == []


def test_run_group_kills_the_process_group_at_the_timeout(tmp_path):
    import subprocess

    import pytest

    with pytest.raises(subprocess.TimeoutExpired):
        phone_audit.run_group(["sleep", "30"], tmp_path, dict(__import__("os").environ), timeout=0.2)


def test_the_cli_passes_out_sizes_and_themes(tmp_path, monkeypatch):
    web = tmp_path / "web"
    (web / "e2e").mkdir(parents=True)
    (web / "e2e" / "phone-audit.spec.ts").write_text("")
    got = {}

    def run_audit(w, url=None, routes=None, runner=None, **kw):
        got.update(kw)
        return phone_audit.AuditResult(code=0, report=tmp_path / "none.json", failures=[])

    monkeypatch.setattr(phone_audit, "run_audit", run_audit)
    res = CliRunner().invoke(app, ["phone-audit", "--web-dir", str(web), "--no-open", "--route", "/r/:repo", "--out", str(tmp_path / "o"), "--sizes", "360,390", "--themes", "light"])
    assert res.exit_code == 0 and got["sizes"] == ["360", "390"] and got["themes"] == ["light"] and got["out"] == (tmp_path / "o").resolve()


def _shots(tmp_path: Path) -> tuple[Path, Path]:
    root = _root(tmp_path)
    run_dir = tmp_path / "run"
    for phase in ("before", "after"):
        d = run_dir / "phone-audit" / phase / "board"
        d.mkdir(parents=True)
        (d / "r-repo-360-light.png").write_bytes(b"x")
    return root, run_dir


def test_the_brief_asks_to_open_the_after_images_only_when_there_are_shots(tmp_path):
    root, run_dir = _shots(tmp_path)
    text = phone_audit.reviewer_section(root, run_dir, DIFF, "agent-ui.md", "reviewer")
    assert 'Open the "after" images' in text and "name in your summary which ones you opened" in text
    assert "cannot be opened, say so in the summary" in text
    none = phone_audit.reviewer_section(root, tmp_path / "empty", DIFF, "agent-ui.md", "reviewer")
    assert "Open the" not in none and "no phone screenshots" in none
    assert phone_audit.reviewer_section(root, run_dir, "diff --git a/server/x.py b/server/x.py\n", "agent-ui.md", "reviewer") == ""
    assert len(phone_audit.listed_shots(root, run_dir, DIFF)) == 2


def test_opened_counts_one_opened_one_refused(tmp_path):
    run_dir = tmp_path / "run"
    ok = run_dir / "phone-audit" / "after" / "board" / "a.png"
    bad = run_dir / "phone-audit" / "before" / "board" / "a.png"
    ok.parent.mkdir(parents=True)
    ok.write_bytes(b"x")
    rows = [
        {"kind": "tool_use", "tool": "Read", "tool_use_id": "1", "input": {"file_path": str(ok)}},
        {"kind": "tool_result", "tool_use_id": "1", "text": "image"},
        {"kind": "tool_use", "tool": "Read", "tool_use_id": "2", "input": {"file_path": str(bad)}},
        {"kind": "tool_result", "tool_use_id": "2", "text": "outside the working directory", "is_error": True},
        {"kind": "tool_use", "tool": "Bash", "tool_use_id": "3", "input": {"command": str(ok)}},
        {"kind": "tool_use", "tool": "Read", "tool_use_id": "4", "input": {"file_path": str(tmp_path / "x.png")}},
        {"kind": "tool_result", "tool_use_id": "4", "text": "outside the working directory"},
    ]
    trace = tmp_path / "trace.jsonl"
    trace.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    assert phone_audit.opened_counts(trace, run_dir) == (1, 1, [str(bad.resolve())])
    assert phone_audit.opened_counts(tmp_path / "missing.jsonl", run_dir) == (0, 0, [])


def test_executor_gives_the_ui_reviewers_only_their_runs_phone_folders(tmp_path):
    from mifal.runtime.executor import RunExecutor as Executor
    from mifal.runtime.agent_sdk import path_denial

    run_dir = tmp_path / "runs" / "6"
    other = tmp_path / "runs" / "7"
    cwd = tmp_path / "wt"
    cwd.mkdir()
    for d in (run_dir, other):
        (d / "phone-audit" / "after" / "settings").mkdir(parents=True)
        (d / "phone-audit" / "before" / "settings").mkdir(parents=True)
        (d / "phone-audit" / "state.json").write_text("{}")
        (d / "run.json").write_text("{}")
    (run_dir / "steps" / "other").mkdir(parents=True)
    stub = SimpleNamespace(run_dir=run_dir, _read_dirs=lambda: [])
    for name in phone_audit.UI_REVIEWERS:
        dirs = Executor._step_read_dirs(stub, SimpleNamespace(agent=f"agents/{name}"))
        for side in ("before", "after"):
            assert path_denial("Read", {"file_path": str(run_dir / "phone-audit" / side / "settings" / "x.jpg")}, cwd, dirs) is None
        for denied in (run_dir / "run.json", run_dir / "steps" / "other" / "x", run_dir / "phone-audit" / "state.json",
                       other / "phone-audit" / "after" / "settings" / "x.jpg"):
            assert path_denial("Read", {"file_path": str(denied)}, cwd, dirs) is not None, denied
    code = Executor._step_read_dirs(stub, SimpleNamespace(agent="agents/agent-code.md"))
    assert path_denial("Read", {"file_path": str(run_dir / "phone-audit" / "after" / "settings" / "x.jpg")}, cwd, code) is not None


def _projects(cmd):
    return [c for c in cmd if c.startswith("--project=")]


def _audit(tmp_path, sizes, webkit):
    sub = tmp_path / f"w{len(list(tmp_path.iterdir()))}"
    sub.mkdir()
    web = _web(sub)
    seen = {}

    def runner(cmd, cwd, env):
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=0)

    res = phone_audit.run_audit(web, runner=runner, sizes=sizes, has_webkit=lambda w: webkit)
    return res, seen["cmd"]


def test_every_size_runs_in_its_engine_and_a_plain_run_uses_both(tmp_path):
    res, cmd = _audit(tmp_path, None, True)
    assert _projects(cmd) == ["--project=phone-audit", "--project=phone-audit-webkit"] and res.warning == ""
    _, cmd = _audit(tmp_path, ["360", "390"], True)
    assert _projects(cmd) == ["--project=phone-audit"]
    _, cmd = _audit(tmp_path, ["iphone-open", "951"], True)
    assert _projects(cmd) == ["--project=phone-audit-webkit"]
    _, cmd = _audit(tmp_path, ["360", "iphone-closed"], True)
    assert _projects(cmd) == ["--project=phone-audit", "--project=phone-audit-webkit"]


def test_without_webkit_a_plain_run_warns_in_one_line_and_audits_chromium_only(tmp_path):
    res, cmd = _audit(tmp_path, None, False)
    assert _projects(cmd) == ["--project=phone-audit"]
    assert "\n" not in res.warning and phone_audit.WEBKIT_INSTALL in res.warning and "skipped" in res.warning


def test_the_cli_refuses_an_iphone_size_without_webkit_and_names_the_install_command(tmp_path, monkeypatch):
    web = _web(tmp_path)
    called = []
    monkeypatch.setattr(phone_audit, "webkit_installed", lambda w: False)
    monkeypatch.setattr(phone_audit, "run_audit", lambda *a, **k: called.append(1))
    res = CliRunner().invoke(app, ["phone-audit", "--web-dir", str(web), "--sizes", "iphone-open", "--no-open"])
    assert res.exit_code == 2 and called == []
    assert "error: WebKit is not installed" in res.output and f"next: {phone_audit.WEBKIT_INSTALL}" in res.output


def test_the_cli_prints_the_warning_of_a_plain_run(tmp_path, monkeypatch):
    web = _web(tmp_path)
    report = web / "e2e" / "__phone__" / "report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("{}")
    monkeypatch.setattr(phone_audit, "run_audit", lambda *a, **k: phone_audit.AuditResult(code=0, report=report, failures=[], warning="WebKit is not installed: skipped. next: x"))
    res = CliRunner().invoke(app, ["phone-audit", "--web-dir", str(web), "--no-open"])
    assert res.exit_code == 0 and "warning: WebKit is not installed" in res.output


def test_the_webkit_probe_says_no_when_node_is_missing(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("node")

    monkeypatch.setattr(phone_audit.subprocess, "run", boom)
    assert phone_audit.webkit_installed(tmp_path) is False


def test_the_reviewer_brief_carries_the_coders_answer_only_in_a_re_review_after_a_round_without_a_commit():
    """#1485: "the picture is wrong, the code is right" reaches the next review, which has to check it."""
    from types import SimpleNamespace

    from mifal.runtime import brief

    def ctx(**kw):
        base = {"role": "reviewer", "previous_findings": [object()], "coder_answer": "The picture shows the old server; the code is right."}
        return SimpleNamespace(**{**base, **kw})

    text = brief._coder_answer_section(ctx())
    assert text.startswith("## The Coder's answer") and "the code is right" in text and "what you checked" in text
    assert brief._coder_answer_section(ctx(previous_findings=[])) == ""
    assert brief._coder_answer_section(ctx(coder_answer="  ")) == ""
    assert brief._coder_answer_section(ctx(role="coder")) == ""
