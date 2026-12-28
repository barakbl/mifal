"""#750: a run's before/after phone shots (runtime/phone_shots.py) with a fake shooter: no Playwright, no browser."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

from mifal import phone_audit
from mifal.runtime import phone_shots
from mifal.runtime.phone_shots import AuditOutcome

ROUTES = {"routes": [
    {"pattern": "/r/:repo", "area": "board", "featureDirs": ["web/src/features/board/"]},
    {"pattern": "/r/:repo/w/:workflow", "area": "board", "featureDirs": ["web/src/features/board/"]},
    {"pattern": "/r/:repo/settings", "area": "settings", "featureDirs": ["web/src/features/settings/"]},
]}
BOARD_DIFF = "diff --git a/web/src/features/board/Card.tsx b/web/src/features/board/Card.tsx\n+x\n"
SERVER_DIFF = "diff --git a/server/x.py b/server/x.py\n+x\n"


def git(cwd: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: Path, rel: str, text: str) -> str:
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", rel)
    return git(repo, "rev-parse", "HEAD")


class FakeShooter:
    """Writes the four shots of every route it is asked for, except `miss` (a timeout leaves those without)."""

    def __init__(self, routes: list[dict], miss: set[tuple[str, str]] = frozenset(), raises: bool = False) -> None:
        self.areas = {r["pattern"]: r for r in routes}
        self.calls: list[tuple[str, list[str], float]] = []
        self.trees: list[str] = []
        self.miss, self.raises = set(miss), raises

    def audit(self, web_dir: Path, out_dir: Path, patterns: list[str], timeout_s: float) -> AuditOutcome:
        side = out_dir.name
        self.calls.append((side, list(patterns), timeout_s))
        if self.raises:
            raise RuntimeError("boom")
        missed = False
        for p in patterns:
            if (side, p) in self.miss:
                missed = True
                continue
            for size in phone_audit.SHOT_SIZES:
                for theme in phone_audit.THEMES:
                    f = out_dir / f"{phone_audit.shot_stem(self.areas[p], size, theme)}.png"
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(b"png")
        return AuditOutcome(timed_out=missed, server_sha=f"srv-{side}", violations=[f"{p} | 360 | light | touch-target: 30x30 button" for p in patterns] if side == "after" else [])

    def base_tree(self, repo: Path, sha: str, dest: Path) -> Path:
        self.trees.append(sha)
        return dest / "web"

    def drop_tree(self, repo: Path, dest: Path) -> None:
        self.trees.append("dropped")

    def sides(self) -> list[str]:
        return [c[0] for c in self.calls]


class Run:
    def __init__(self, tmp: Path) -> None:
        self.repo = tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "web/e2e").mkdir(parents=True)
        (self.repo / "web/e2e/phone-routes.json").write_text(json.dumps(ROUTES))
        self.base = commit(self.repo, "web/src/features/board/Card.tsx", "a")
        commit(self.repo, "web/src/features/board/Card.tsx", "b")
        self.run_dir = tmp / "run"
        self.shooter = FakeShooter(ROUTES["routes"])

    def make(self, diff: str = BOARD_DIFF, max_routes: int = 6, timeout_s: float = 240, shooter: FakeShooter | None = None) -> phone_shots.ShotsReport:
        return phone_shots.make_shots(
            shooter=shooter or self.shooter, worktree=self.repo, run_dir=self.run_dir, base_sha=self.base, diff=diff,
            max_routes=max_routes, timeout_s=timeout_s,
        )


def test_a_diff_that_touches_no_mapped_folder_makes_no_shots(tmp_path):
    run = Run(tmp_path)
    assert run.make(SERVER_DIFF).ran is False
    assert run.shooter.calls == [] and not (run.run_dir / "phone-audit").exists()


def test_a_board_diff_shoots_before_and_after_once_each_with_a_deadline_per_side(tmp_path):
    run = Run(tmp_path)
    report = run.make()
    assert run.shooter.calls == [("before", ["/r/:repo", "/r/:repo/w/:workflow"], 240), ("after", ["/r/:repo", "/r/:repo/w/:workflow"], 240)]
    assert run.shooter.trees == [run.base, "dropped"]
    audit = run.run_dir / "phone-audit"
    assert phone_audit.shot_file(audit / "before", "board/r-repo-360-light") and phone_audit.shot_file(audit / "after", "board/r-repo-w-workflow-390-dark")
    assert (report.before, report.after, report.skipped) == (2, 2, 0)
    state = phone_audit.read_state(run.run_dir)
    assert state.before_sha == run.base and state.violations and all(v.startswith("/r/:repo") for v in state.violations)


def test_a_second_round_without_a_web_change_reuses_the_shots(tmp_path):
    run = Run(tmp_path)
    run.make()
    run.shooter.calls.clear()
    assert run.make().ran is False
    assert run.shooter.calls == []


def test_a_web_change_redoes_the_after_shots_only(tmp_path):
    run = Run(tmp_path)
    run.make()
    run.shooter.calls.clear()
    commit(run.repo, "web/src/features/board/Card.tsx", "c")
    run.make()
    assert run.shooter.sides() == ["after"]


def test_a_change_of_the_server_code_or_its_lock_redoes_the_after_shots_only(tmp_path):
    """#1485: the pictures show the server too, so a server change makes them stale."""
    run = Run(tmp_path)
    run.make()
    for rel in ("server/src/mifal/x.py", "server/uv.lock"):
        run.shooter.calls.clear()
        commit(run.repo, rel, "x")
        run.make()
        assert run.shooter.sides() == ["after"], rel


def test_an_unchanged_coder_round_gets_fresh_after_shots_once_per_round(tmp_path):
    run = Run(tmp_path)
    run.make()
    run.shooter.calls.clear()
    kw = dict(shooter=run.shooter, worktree=run.repo, run_dir=run.run_dir, base_sha=run.base, diff=BOARD_DIFF, max_routes=6, timeout_s=240)
    phone_shots.make_shots(**kw, reshoot_for="step-7")
    phone_shots.make_shots(**kw, reshoot_for="step-7")  # the UX reviewer asks for the same round
    assert run.shooter.sides() == ["after"]
    phone_shots.make_shots(**kw, reshoot_for="step-9")
    assert run.shooter.sides() == ["after", "after"]


def test_the_shots_record_the_server_commit_of_each_side_and_the_brief_names_both_commits(tmp_path):
    run = Run(tmp_path)
    run.make()
    state = phone_audit.read_state(run.run_dir)
    assert (state.before_server_sha, state.after_server_sha) == ("srv-before", "srv-after")
    head = git(run.repo, "rev-parse", "HEAD")
    line = phone_audit.code_line(state)
    assert f"Before: pages of `{run.base[:10]}`, server code of `srv-before`" in line
    assert f"After: pages of `{head[:10]}`, server code of `srv-after`" in line
    state.after_server_sha = None
    assert "After: pages of `%s` (server commit not recorded)" % head[:10] in phone_audit.code_line(state)
    state.after = []  # a side that made no pictures is not named
    assert "After" not in phone_audit.code_line(state)
    state.before = []
    assert phone_audit.code_line(state) == ""
    state = phone_audit.read_state(run.run_dir)
    section = phone_audit.reviewer_section(run.repo, run.run_dir, BOARD_DIFF, "agents/agent-ui.md", "reviewer")
    assert "server code of `srv-before`" in section


def test_a_side_that_could_not_run_says_why_in_a_warning(tmp_path):
    run = Run(tmp_path)
    shooter = run.shooter
    inner = shooter.audit

    def audit(web, out, patterns, timeout_s):
        inner(web, out, [], timeout_s)
        return AuditOutcome(code=1, error="the app's server code is not the tree's: no network")

    shooter.audit = audit  # type: ignore[method-assign]
    events: list[tuple[str, str]] = []
    asyncio.run(phone_shots.ensure_shots(
        shooter=shooter, lock=asyncio.Lock(), worktree=run.repo, run_dir=run.run_dir, base_sha=run.base, diff=BOARD_DIFF,
        max_routes=6, timeout_s=240, event=lambda level, msg: events.append((level, msg)),
    ))
    assert any(level == "warn" and "no network" in msg for level, msg in events)
    assert any("no network" in s.reason for s in phone_audit.read_state(run.run_dir).skipped)


def test_a_change_outside_web_keeps_the_shots(tmp_path):
    run = Run(tmp_path)
    run.make()
    run.shooter.calls.clear()
    commit(run.repo, "server/x.py", "x")
    run.make()
    assert run.shooter.calls == []


def test_a_newly_touched_route_is_shot_before_only_for_it(tmp_path):
    run = Run(tmp_path)
    run.make()
    run.shooter.calls.clear()
    run.make(BOARD_DIFF + "diff --git a/web/src/features/settings/A.tsx b/web/src/features/settings/A.tsx\n")
    assert run.shooter.calls[0] == ("before", ["/r/:repo/settings"], 240)
    assert run.shooter.sides() == ["before", "after"]


def test_routes_over_the_limit_are_named_not_shot(tmp_path):
    run = Run(tmp_path)
    report = run.make(max_routes=1)
    assert run.shooter.calls[0][1] == ["/r/:repo"]
    skipped = {s.pattern: s.reason for s in phone_audit.read_state(run.run_dir).skipped}
    assert skipped == {"/r/:repo/w/:workflow": phone_shots.OVER_LIMIT} and report.skipped == 1


def test_a_route_that_missed_the_deadline_is_named_and_each_side_has_its_own_limit(tmp_path):
    run = Run(tmp_path)
    shooter = FakeShooter(ROUTES["routes"], miss={("before", "/r/:repo/w/:workflow")})
    run.make(shooter=shooter, timeout_s=30)
    assert [c[2] for c in shooter.calls] == [30, 30]
    state = phone_audit.read_state(run.run_dir)
    assert [(s.pattern, s.reason) for s in state.skipped] == [("/r/:repo/w/:workflow", "before: time limit")]
    assert state.before == ["/r/:repo"] and state.after == ["/r/:repo", "/r/:repo/w/:workflow"]
    # the section names it
    text = phone_audit.reviewer_section(run.repo, run.run_dir, BOARD_DIFF, "agent-ui.md", "reviewer")
    assert "Not shot: `/r/:repo/w/:workflow` (before: time limit)" in text and "before none | after" in text
    # a route that timed out before is not tried again in the next round
    shooter.calls.clear()
    commit(run.repo, "web/src/features/board/Card.tsx", "c")
    run.make(shooter=shooter)
    assert shooter.sides() == ["after"]


def test_changed_dependencies_skip_the_before_side(tmp_path):
    run = Run(tmp_path)
    commit(run.repo, "web/package-lock.json", "{}")
    run.make()
    assert run.shooter.sides() == ["after"]
    assert {s.reason for s in phone_audit.read_state(run.run_dir).skipped} == {"before: dependencies changed"}


def test_a_shooter_that_raises_never_fails_the_step(tmp_path):
    run = Run(tmp_path)
    shooter = FakeShooter(ROUTES["routes"], raises=True)
    run.make(shooter=shooter)
    reasons = {s.reason for s in phone_audit.read_state(run.run_dir).skipped}
    assert reasons == {"before: audit error: RuntimeError", "after: audit error: RuntimeError"}


def test_the_phone_audit_can_be_turned_off(tmp_path):
    run = Run(tmp_path)
    assert run.make(max_routes=0).ran is False and run.shooter.calls == []


def test_the_ui_and_ux_reviewers_asking_together_make_the_shots_once(tmp_path):
    run = Run(tmp_path)
    events: list[tuple[str, str]] = []

    async def both():
        lock = asyncio.Lock()
        kw = dict(shooter=run.shooter, lock=lock, worktree=run.repo, run_dir=run.run_dir, base_sha=run.base, diff=BOARD_DIFF,
                  max_routes=6, timeout_s=240, event=lambda t, m: events.append((t, m)))
        return await asyncio.gather(phone_shots.ensure_shots(**kw), phone_shots.ensure_shots(**kw))

    first, second = asyncio.run(both())
    assert run.shooter.sides() == ["before", "after"] and first.ran and not second.ran
    assert events == [("info", "Phone shots: before 2 route(s), after 2, skipped 0")]


def test_ensure_shots_survives_an_unexpected_error(tmp_path):
    run = Run(tmp_path)
    events: list[tuple[str, str]] = []

    class Broken(FakeShooter):
        def base_tree(self, *a):
            raise OSError("no git")

    async def go():
        return await phone_shots.ensure_shots(
            shooter=Broken(ROUTES["routes"]), lock=asyncio.Lock(), worktree=tmp_path / "missing", run_dir=run.run_dir, base_sha=run.base,
            diff=BOARD_DIFF, max_routes=6, timeout_s=1, event=lambda t, m: events.append((t, m)),
        )

    assert asyncio.run(go()).ran is False


def test_the_real_shooter_makes_the_base_checkout_with_the_current_harness_and_removes_it(tmp_path):
    run = Run(tmp_path)
    web = run.repo / "web"
    (web / "node_modules").mkdir()
    (web / "playwright.config.ts").write_text("// head config")
    (web / "e2e" / "phone-audit.spec.ts").write_text("// head spec")
    shooter = phone_shots.GitPhoneShooter()
    dest = tmp_path / "base-wt"
    base_web = shooter.base_tree(run.repo, run.base, dest)
    assert (base_web / "src/features/board/Card.tsx").read_text() == "a"  # the base's code
    assert (base_web / "e2e/phone-audit.spec.ts").read_text() == "// head spec" and (base_web / "playwright.config.ts").read_text() == "// head config"
    assert (base_web / "node_modules").is_symlink()
    shooter.drop_tree(run.repo, dest)
    assert not dest.exists() and str(dest) not in git(run.repo, "worktree", "list")


def test_the_base_tree_keeps_its_own_seed_and_config_and_takes_the_tickets_audit_files(tmp_path):
    """#1485: the ticket's seed code must not run against the old server."""
    run = Run(tmp_path)
    web = run.repo / "web"
    (web / "e2e" / "phone-seed.ts").write_text("// base seed")
    (web / "e2e" / "prepare.ts").write_text("// base prepare")
    (web / "playwright.config.ts").write_text("// base config with phone-audit")
    base = git(run.repo, "add", "-A") or commit(run.repo, "web/e2e/phone-rules.ts", "// base rules")
    (web / "e2e" / "phone-seed.ts").write_text("// head seed")
    (web / "e2e" / "phone-rules.ts").write_text("// head rules")
    (web / "e2e" / "prepare.ts").write_text("// head prepare")
    (web / "e2e" / "phone-new.ts").write_text("// head new file")
    (web / "e2e" / "helper-new.ts").write_text("// head helper the base lacks")
    (web / "playwright.config.ts").write_text("// head config with phone-audit")
    shooter = phone_shots.GitPhoneShooter()
    base_web = shooter.base_tree(run.repo, base, tmp_path / "base-wt")
    text = lambda name: (base_web / "e2e" / name).read_text()  # noqa: E731
    assert text("phone-seed.ts") == "// base seed" and text("prepare.ts") == "// base prepare"
    assert text("phone-rules.ts") == "// head rules" and text("phone-new.ts") == "// head new file"
    assert text("helper-new.ts") == "// head helper the base lacks"
    assert (base_web / "playwright.config.ts").read_text() == "// base config with phone-audit"
    shooter.drop_tree(run.repo, tmp_path / "base-wt")


def test_the_real_shooter_without_installed_dependencies_names_why(tmp_path):
    out = phone_shots.GitPhoneShooter().audit(tmp_path / "web", tmp_path / "out", ["/r/:repo"], 10)
    assert out.error == "web dependencies are not installed" and not out.timed_out


def test_the_real_shooter_names_a_missing_webkit_as_the_reason_for_the_missing_shots(tmp_path, monkeypatch):
    """#1376: the open Duo is a WebKit size. Without WebKit the shots are skipped with the install command, not "made no shots"."""
    web = tmp_path / "web"
    (web / "node_modules").mkdir(parents=True)
    seen = {}

    def fake_run_audit(web_dir, **kwargs):
        seen.update(kwargs)
        return phone_audit.AuditResult(code=0, report=tmp_path / "report.json", failures=[], warning=f"WebKit is not installed: the iPhone sizes did not run. next: {phone_audit.WEBKIT_INSTALL}")

    monkeypatch.setattr(phone_audit, "run_audit", fake_run_audit)
    out = phone_shots.GitPhoneShooter().audit(web, tmp_path / "out", ["/r/:repo"], 240)
    assert "WebKit is not installed" in out.error and phone_audit.WEBKIT_INSTALL in out.error
    assert seen["sizes"] == ["360", "390", "iphone-open"] and seen["timeout"] == 240


def test_a_cancel_during_the_first_side_does_not_start_the_second(tmp_path):
    """#1482: the step is cancelled while the before shots run: the after side would start a second Playwright."""
    from mifal.runtime import proc_group

    run = Run(tmp_path)
    work = proc_group.Work({})

    class CancelledInTheFirstSide(FakeShooter):
        def audit(self, web_dir, out_dir, patterns, timeout_s):
            outcome = super().audit(web_dir, out_dir, patterns, timeout_s)
            work.cancelled.set()  # what leaving `proc_group.work(...)` does while this thread is still running
            return outcome

    shooter = CancelledInTheFirstSide(ROUTES["routes"])
    token = proc_group._current.set(work)
    try:
        run.make(shooter=shooter)
    finally:
        proc_group._current.reset(token)
    assert shooter.sides() == ["before"]
