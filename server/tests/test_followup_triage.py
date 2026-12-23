"""Follow-up triage (#253): no duplicates, close what the code changed, one cleanup ticket a week."""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine_stubs import Harness
from sqlmodel import Session, select

from mifal import followup_triage as ft
from mifal.db import FollowUp, IssueRow, create_tables, make_engine
from mifal.settings import get_setting
from mifal.schemas import RepoSettings
from mifal.settings import save_repo_settings

MON = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # a Monday
TUE = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
NEXT_MON = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


def add(engine, summary="Rename it", **kw) -> int:
    kw = {"run_ticket": "7", "run_seq": 1, "reviewer": "Code review", **kw}
    with Session(engine) as s:
        row = FollowUp(summary=summary, **kw)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.id


def get(engine, i) -> FollowUp:
    with Session(engine) as s:
        return s.get(FollowUp, i)


def mem_engine(tmp_path):
    engine = make_engine(tmp_path / "db.sqlite")
    create_tables(engine)
    return engine


# ---- duplicates ------------------------------------------------------------------------------


def test_the_same_finding_twice_is_one_row_seen_twice(tmp_path):
    engine = mem_engine(tmp_path)
    first = add(engine, "Rename the helper!", file="a.py", line=3)
    with Session(engine) as s:
        twin = ft.find_duplicate(s, "a.py", "  rename   the HELPER ")
        assert twin is not None and twin.id == first
        ft.bump_seen(twin, "9", 2)
        s.add(twin)
        s.commit()
    row = get(engine, first)
    assert row.seen == 2 and ft._seen_runs(row) == ["9/2"]


def test_different_findings_and_files_stay_apart(tmp_path):
    engine = mem_engine(tmp_path)
    add(engine, "Rename the helper", file="a.py")
    add(engine, "Rename the helper", status="closed", file="b.py")
    with Session(engine) as s:
        assert ft.find_duplicate(s, "a.py", "Add a docstring") is None
        assert ft.find_duplicate(s, "b.py", "Rename the helper") is None  # closed rows do not count
        assert ft.find_duplicate(s, None, "Rename the helper") is None  # no file is not a.py
        assert ft.find_duplicate(s, "a.py", "Rename the helper") is not None


def test_one_time_merge_keeps_the_oldest_and_is_safe_to_repeat(tmp_path):
    engine = mem_engine(tmp_path)
    a = add(engine, "Fix wording", file="a.py", run_ticket="1")
    b = add(engine, "fix wording.", file="a.py", run_ticket="2")
    c = add(engine, "Fix wording", file="a.py", run_ticket="3")
    other = add(engine, "Fix wording", file="b.py")
    assert ft.merge_duplicates(engine) == [b, c]
    row = get(engine, a)
    assert row.seen == 3 and ft._seen_runs(row) == ["2/1", "3/1"]
    assert get(engine, b) is None and get(engine, other) is not None
    assert ft.merge_duplicates(engine) == []
    assert get(engine, a).seen == 3


def test_save_follow_ups_bumps_instead_of_storing(tmp_path):
    from mifal.runtime import executor
    from mifal.schemas import VerdictOutput

    h = Harness(tmp_path)
    verdict = VerdictOutput.model_validate({
        "verdict": "approve", "summary": "Code review approves the change after reading the whole diff and tests",
        "findings": [{"severity": "nice_to_have", "summary": "Rename the helper", "file": "a.py", "line": 3}],
    })
    n = h.issue()

    def save(seq: int) -> None:
        ex = executor.RunExecutor.__new__(executor.RunExecutor)
        ex.record = type("R", (), {"ticket": str(n), "seq": seq, "pr": None, "workflow_id": "default"})()
        ex.env = type("E", (), {"engine": h.engine})()
        ex.redactor = executor.redactor_for({})
        step = type("S", (), {"node_name": "Code review", "id": "s"})()
        ex._save_follow_ups(step, verdict)

    save(1)
    save(2)
    with Session(h.engine) as s:
        rows = list(s.exec(select(FollowUp)).all())
    assert len(rows) == 1 and rows[0].seen == 2 and ft._seen_runs(rows[0]) == [f"{n}/2"]


# ---- the "code changed" rule, with real git --------------------------------------------------


def git(root: Path, *args: str) -> str:
    env = {"GIT_TEMPLATE_DIR": os.environ["GIT_TEMPLATE_DIR"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(root)}
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def commit(root: Path, files: dict[str, str | None], message: str) -> str:
    for name, text in files.items():
        p = root / name
        if text is None:
            git(root, "rm", "-q", name)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        git(root, "add", name)
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def lines(n: int, changed: dict[int, str] | None = None) -> str:
    return "".join(f"{(changed or {}).get(i, f'line {i}')}\n" for i in range(1, n + 1))


class Repo:
    """A tmp git repo on `main` where PR #12 was squash-merged and closed issue 7 is its source."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "clone"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        commit(self.root, {"README.md": "hi\n"}, "init")
        self.merge = commit(self.root, {"src/a.py": lines(40), "src/b.py": lines(10)}, "Add the thing (#12)")
        self.engine = mem_engine(tmp_path)
        with Session(self.engine) as s:
            s.add(IssueRow(number=7, title="t", state="closed"))
            s.commit()

    def row(self, **kw) -> int:
        return add(self.engine, file="src/a.py", line=20, pr_number=12, **kw)

    def run(self) -> dict[str, int]:
        return ft.close_changed(self.engine, self.root, "main", MON)


def test_a_deleted_file_closes_the_row_with_its_reason(tmp_path):
    r = Repo(tmp_path)
    i = r.row()
    assert r.run() == {"closed_removed": 0, "closed_changed": 0} and get(r.engine, i).status == "pending"
    commit(r.root, {"src/a.py": None}, "Remove a")
    assert r.run() == {"closed_removed": 1, "closed_changed": 0}
    row = get(r.engine, i)
    assert (row.status, row.closed_reason, row.closed_by) == ("closed", "file removed", "triage")


def _during_second_judge(monkeypatch, action) -> None:
    """Runs `action()` when git is asked about the second row of a pass (the first was already judged)."""
    real, calls = ft._judge, []

    def judge(*args, **kw):
        calls.append(1)
        if len(calls) == 2:
            action()
        return real(*args, **kw)

    monkeypatch.setattr(ft, "_judge", judge)


def test_git_runs_without_the_write_lock(tmp_path, monkeypatch):
    import sqlite3

    r = Repo(tmp_path)
    first, second = r.row(), add(r.engine, "two", file="src/a.py", line=21, pr_number=12)
    commit(r.root, {"src/a.py": None}, "Remove a")
    outcome: list[str] = []

    def write_elsewhere() -> None:
        con = sqlite3.connect(tmp_path / "db.sqlite", timeout=0, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")
            outcome.append("wrote")
            con.execute("ROLLBACK")
        except sqlite3.OperationalError as exc:
            outcome.append(str(exc))
        finally:
            con.close()

    _during_second_judge(monkeypatch, write_elsewhere)
    assert r.run() == {"closed_removed": 2, "closed_changed": 0}
    assert outcome == ["wrote"]
    assert get(r.engine, first).status == get(r.engine, second).status == "closed"


def test_a_row_the_owner_changed_during_the_pass_keeps_the_owners_change(tmp_path, monkeypatch):
    r = Repo(tmp_path)
    first, second = r.row(), add(r.engine, "two", file="src/a.py", line=21, pr_number=12)
    commit(r.root, {"src/a.py": None}, "Remove a")

    def owner() -> None:
        with Session(r.engine) as s:
            a, b = s.get(FollowUp, first), s.get(FollowUp, second)
            a.status, a.closed_by = "closed", "owner"
            b.status = "ticket"
            s.add(a)
            s.add(b)
            s.commit()

    _during_second_judge(monkeypatch, owner)
    assert r.run() == {"closed_removed": 0, "closed_changed": 0}
    a, b = get(r.engine, first), get(r.engine, second)
    assert (a.status, a.closed_by, a.closed_reason) == ("closed", "owner", None)
    assert (b.status, b.closed_by) == ("ticket", None)


def test_lines_changed_after_the_merge_close_the_row(tmp_path):
    r = Repo(tmp_path)
    near, far = r.row(), add(r.engine, "far", file="src/a.py", line=2, pr_number=12)
    assert r.run()["closed_changed"] == 0  # the PR's own squash commit does not count
    commit(r.root, {"src/a.py": lines(40, {23: "edited"})}, "Touch line 23")  # within 5 of line 20 only
    assert r.run() == {"closed_removed": 0, "closed_changed": 1}
    assert get(r.engine, near).closed_reason == "code changed since" and get(r.engine, near).status == "closed"
    assert get(r.engine, far).status == "pending"


def test_a_change_elsewhere_in_the_file_leaves_the_row(tmp_path):
    r = Repo(tmp_path)
    i = r.row()
    commit(r.root, {"src/a.py": lines(40, {35: "edited"})}, "Touch line 35")
    commit(r.root, {"src/b.py": lines(10, {3: "x"})}, "Touch b")
    assert r.run() == {"closed_removed": 0, "closed_changed": 0} and get(r.engine, i).status == "pending"


def test_open_source_ticket_and_unknown_pr_are_left_alone(tmp_path):
    r = Repo(tmp_path)
    open_src = add(r.engine, "x", file="src/a.py", line=20, pr_number=12, run_ticket="8")  # no issue 8 cached
    no_pr = add(r.engine, "y", file="src/a.py", line=20)
    unknown = add(r.engine, "z", file="src/a.py", line=20, pr_number=99)
    commit(r.root, {"src/a.py": lines(40, {20: "edited"})}, "Touch")
    assert r.run()["closed_changed"] == 0
    assert all(get(r.engine, i).status == "pending" for i in (open_src, no_pr, unknown))


def test_reopened_row_is_not_closed_again_for_the_same_commit(tmp_path):
    r = Repo(tmp_path)
    i = r.row()
    commit(r.root, {"src/a.py": lines(40, {21: "edited"})}, "Touch 21")
    assert r.run()["closed_changed"] == 1
    head = ft.head_of(r.root, "main")
    with Session(r.engine) as s:
        ft.reopen(s, s.get(FollowUp, i), head)
        s.commit()
    assert get(r.engine, i).status == "pending" and get(r.engine, i).closed_reason is None
    assert r.run()["closed_changed"] == 0  # same head
    commit(r.root, {"src/b.py": lines(10, {1: "y"})}, "Elsewhere")
    assert r.run()["closed_changed"] == 0  # a new head, but the change was already there when reopened
    commit(r.root, {"src/a.py": lines(40, {21: "edited", 19: "again"})}, "Touch 19")
    assert r.run()["closed_changed"] == 1  # a newer change closes it


def test_a_pass_runs_on_a_new_head_or_after_a_day(tmp_path):
    h = Harness(tmp_path)
    root = h.rt.project.root
    commit(root, {"x.txt": "1\n"}, "one")
    assert ft.run_pass(h.rt, MON) is not None  # first pass
    assert ft.run_pass(h.rt, MON) is None  # same head, same day
    commit(root, {"x.txt": "2\n"}, "two")
    assert ft.run_pass(h.rt, MON) is not None  # the base moved
    assert ft.run_pass(h.rt, NEXT_MON) is not None  # a day later


# ---- the weekly ticket -----------------------------------------------------------------------


def seed_pending(engine) -> None:
    for i in range(14):  # 14 effort-S rows in x.py: only 12 go in; the highest impact first
        add(engine, f"x item {i}", file="x.py", line=i + 1, effort="S", impact="low" if i < 12 else "high", category="docs")
    for i in range(3):
        add(engine, f"y item {i}", file="y.py", effort="S", impact="medium", category="ux")
    add(engine, "big one", file="x.py", effort="M", impact="high", category="docs")  # not effort S
    add(engine, "other", file="z.py", effort="S", impact="high", category="docs")


def test_weekly_ticket_takes_one_file_effort_s_high_impact_first(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    state: dict = {}
    n = ft.weekly_ticket(h.rt, state, MON)
    assert n is not None
    issue = h.gh.get_issue(n)
    assert issue.state == "open" and issue.body.count("- [ ]") == 12
    assert "high" not in issue.body and "x item 12" in issue.body and "x item 13" in issue.body  # both high rows in
    assert "y item" not in issue.body and "big one" not in issue.body
    with Session(h.engine) as s:
        rows = s.exec(select(FollowUp).where(FollowUp.group_ticket == n)).all()
        assert len(rows) == 12 and {r.status for r in rows} == {"ticket"} and {r.ticket_number for r in rows} == {n}
        assert s.exec(select(FollowUp).where(FollowUp.file == "y.py")).first().status == "pending"
    assert state["cleanup_ticket"] == n and [e["kind"] for e in state["events"]] == ["cleanup_ticket"]
    assert "mifal:ready" not in issue.labels


def test_weekly_ticket_falls_back_to_a_category(tmp_path):
    h = Harness(tmp_path)
    for i in range(3):
        add(h.engine, f"d{i}", file=f"f{i}.py", effort="S", impact="low", category="docs")
    add(h.engine, "u", file="u.py", effort="S", impact="low", category="ux")
    n = ft.weekly_ticket(h.rt, {}, MON)
    assert n is not None and h.gh.get_issue(n).body.count("- [ ]") == 3


def test_weekly_ticket_waits_for_the_day_the_week_and_the_last_ticket(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    state: dict = {}
    first = ft.weekly_ticket(h.rt, state, MON)
    assert first is not None
    assert ft.weekly_ticket(h.rt, state, MON) is None  # once a week
    add(h.engine, "more", file="m.py", effort="S", category="docs")
    assert ft.weekly_ticket(h.rt, state, NEXT_MON) is None  # the last one is still open
    h.gh._state.issues[[i.number for i in h.gh._state.issues].index(first)].state = "closed"
    second = ft.weekly_ticket(h.rt, state, NEXT_MON)
    assert second is not None and second != first


def test_weekly_ticket_off_and_weekday_setting(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    save_repo_settings(h.project, RepoSettings(follow_up_cleanup=False))
    assert ft.weekly_ticket(h.rt, {}, MON) is None
    save_repo_settings(h.project, RepoSettings(follow_up_cleanup=True, follow_up_cleanup_day="tue"))
    assert ft.weekly_ticket(h.rt, {}, MON) is None
    assert ft.weekly_ticket(h.rt, {}, TUE) is not None


def test_a_later_day_of_the_week_opens_the_missed_ticket_once(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    state: dict = {}
    n = ft.weekly_ticket(h.rt, state, TUE)  # the server was down on Monday (the default day)
    assert n is not None
    assert ft.weekly_ticket(h.rt, state, TUE + timedelta(days=1)) is None  # still one per week


def test_tick_blocking_opens_the_ticket_the_day_after(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    ft.tick_blocking(h.rt, TUE)
    state = ft._state(h.engine)
    assert state["cleanup_ticket"] is not None and state["last_cleanup_week"] == "2026-W50"
    before = len(h.gh._state.issues)
    ft.tick_blocking(h.rt, TUE + timedelta(days=1))
    assert len(h.gh._state.issues) == before


def test_state_is_saved_once_right_after_create_issue(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    ft.run_pass(h.rt, MON)  # the close pass saves its own state first; not what is counted here
    order: list[str] = []
    real_create = h.gh.create_issue

    def create(*a, **k):
        order.append("create")
        return real_create(*a, **k)

    h.gh.create_issue = create  # type: ignore[method-assign]
    real_set = ft.set_setting

    def spy(engine, key, value):
        if key == ft.SETTING_KEY:
            order.append("save")
        return real_set(engine, key, value)

    monkeypatch.setattr(ft, "set_setting", spy)
    import sqlalchemy

    # the row update fails: the state must already be saved

    @sqlalchemy.event.listens_for(h.engine, "before_cursor_execute")
    def _boom(conn, cursor, statement, *a):
        if statement.lstrip().upper().startswith("UPDATE FOLLOW_UP") and "ticket_number" in statement:
            raise RuntimeError("db down")

    try:
        try:
            ft.tick_blocking(h.rt, MON)
        except Exception:  # noqa: BLE001 - the simulated crash
            pass
    finally:
        sqlalchemy.event.remove(h.engine, "before_cursor_execute", _boom)
    assert order == ["create", "save"]
    state = ft._state(h.engine)
    assert state["cleanup_ticket"] is not None and state["last_cleanup_week"] == "2026-W50"
    n_issues = len(h.gh._state.issues)
    ft.tick_blocking(h.rt, MON)  # the next tick does not open a second ticket
    assert len(h.gh._state.issues) == n_issues


def test_a_flag_written_during_the_github_call_survives(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    real_create = h.gh.create_issue

    def create(*a, **k):
        issue = real_create(*a, **k)
        other = ft._state(h.engine)
        other["duplicates_done"] = True
        ft.set_setting(h.engine, ft.SETTING_KEY, other)  # a concurrent writer
        return issue

    h.gh.create_issue = create  # type: ignore[method-assign]
    ft.tick_blocking(h.rt, MON)
    state = ft._state(h.engine)
    assert state["duplicates_done"] is True and state["cleanup_ticket"] is not None


# ---- _file_state -----------------------------------------------------------------------------


def test_file_state_true_false_and_none_for_other_git_errors(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    commit(root, {"a.py": "x\n"}, "one")
    assert ft._file_state(root, "HEAD", "a.py") is True
    assert ft._file_state(root, "HEAD", "gone.py") is False

    def fake(stderr: bytes):
        return lambda *a, **k: subprocess.CompletedProcess(a, 128, b"", stderr)

    monkeypatch.setattr(ft, "_git", fake(b"fatal: not in a git repository\n"))
    assert ft._file_state(root, "HEAD", "a.py") is None
    monkeypatch.setattr(ft, "_git", fake(b""))
    assert ft._file_state(root, "HEAD", "a.py") is None


def test_failed_github_puts_the_rows_back(tmp_path):
    h = Harness(tmp_path)
    seed_pending(h.engine)

    def boom(*a, **k):
        raise RuntimeError("down")

    h.gh.create_issue = boom  # type: ignore[method-assign]
    assert ft.weekly_ticket(h.rt, {}, MON) is None
    with Session(h.engine) as s:
        assert {r.status for r in s.exec(select(FollowUp)).all()} == {"pending"}


def test_a_failed_mark_after_create_issue_opens_no_second_ticket(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    seed_pending(h.engine)
    ft.run_pass(h.rt, MON)

    def boom(engine, number):
        raise RuntimeError("db down")

    monkeypatch.setattr(ft.triage_mod, "mark_mifal_created", boom)
    created = len(h.gh._state.issues)
    ft.tick_blocking(h.rt, MON)
    assert len(h.gh._state.issues) == created + 1
    first = ft._state(h.engine)["cleanup_ticket"]
    assert first is not None
    ft.tick_blocking(h.rt, MON)  # the next tick opens no second ticket
    assert len(h.gh._state.issues) == created + 1
    with Session(h.engine) as s:
        linked = s.exec(select(FollowUp).where(FollowUp.group_ticket == first)).all()
        assert len(linked) == 12 and {r.status for r in linked} == {"ticket"}
        assert not s.exec(select(FollowUp).where(FollowUp.status == "pending", FollowUp.group_ticket == first)).all()


# ---- summary and the one-shot job ------------------------------------------------------------


def test_summary_counts_the_last_seven_days(tmp_path):
    h = Harness(tmp_path)
    add(h.engine, "h", impact="high")
    add(h.engine, "l", impact="low")
    state: dict = {}
    old = datetime(2026, 11, 1, tzinfo=timezone.utc)
    ft._record(state, old, "duplicates", 50)
    ft._record(state, MON, "duplicates", 12)
    ft._record(state, MON, "closed_changed", 31)
    ft._record(state, MON, "cleanup_ticket", 1)
    from mifal.settings import set_setting

    set_setting(h.engine, ft.SETTING_KEY, state)
    assert ft.summary(h.engine, TUE) == {
        "duplicates_merged": 12, "closed_removed": 0, "closed_changed": 31, "cleanup_tickets": 1, "high_pending": 1,
    }


def test_one_shot_duplicate_merge_runs_once(tmp_path):
    h = Harness(tmp_path)
    add(h.engine, "same", file="a.py")
    add(h.engine, "Same.", file="a.py")
    assert len(ft.run_duplicates_once(h.rt, MON)) == 1
    assert ft.run_duplicates_once(h.rt, MON) is None
    add(h.engine, "same", file="a.py")  # a new duplicate is the executor's job from now on, not the one-time pass
    assert ft.run_duplicates_once(h.rt, MON) is None
    assert get_setting(h.engine, ft.SETTING_KEY)["duplicates_done"] is True


# ---- the schema change -----------------------------------------------------------------------

NEW_COLUMNS = ("seen", "seen_runs", "closed_reason", "closed_by", "closed_at", "triage_sha")


def test_new_columns_round_trip_on_an_old_database(tmp_path):
    """upgrade (ensure_columns), downgrade (drop the six columns), upgrade again: rows survive, `seen` defaults to 1."""
    from mifal.db import ensure_columns

    engine = mem_engine(tmp_path)
    i = add(engine, "old row", file="a.py")

    def columns() -> set[str]:
        with engine.begin() as conn:
            return {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("follow_ups")')}

    def downgrade() -> None:
        with engine.begin() as conn:
            for c in NEW_COLUMNS:
                conn.exec_driver_sql(f'ALTER TABLE "follow_ups" DROP COLUMN "{c}"')

    assert set(NEW_COLUMNS) <= columns()
    downgrade()
    assert not set(NEW_COLUMNS) & columns()
    assert ensure_columns(engine, [FollowUp.__table__]) == [f"follow_ups.{c}" for c in NEW_COLUMNS]
    row = get(engine, i)
    assert (row.summary, row.seen, row.closed_reason, row.triage_sha) == ("old row", 1, None, None)
    downgrade()
    ensure_columns(engine, [FollowUp.__table__])
    assert get(engine, i).seen == 1


def test_rows_of_one_file_share_the_git_answers_of_a_pass(tmp_path, monkeypatch):
    r = Repo(tmp_path)
    for n in range(4):
        add(r.engine, f"row {n}", file="src/a.py", line=20, pr_number=12)
    calls = []
    real = ft._git

    def counting(root, *args):
        calls.append(args[0])
        return real(root, *args)

    monkeypatch.setattr(ft, "_git", counting)
    assert r.run() == {"closed_removed": 0, "closed_changed": 0}
    assert calls.count("cat-file") == 1 and calls.count("blame") == 1


# ---- the pass stops with the runtime (#1365) -------------------------------------------------


def test_a_stopped_pass_judges_no_more_rows_writes_nothing_and_the_next_pass_does_it_all(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    root = h.rt.project.root
    names = ("a", "b", "c")
    commit(root, {f"src/{n}.py": lines(40) for n in names}, "Add the thing (#12)")
    with Session(h.engine) as s:
        s.add(IssueRow(number=7, title="t", state="closed"))
        s.commit()
    ids = [add(h.engine, f"row {n}", file=f"src/{n}.py", line=20, pr_number=12) for n in names]
    commit(root, {f"src/{n}.py": None for n in names}, "Remove them")
    before = ft._state(h.engine)

    real, asked = subprocess.run, []
    in_git, release = threading.Event(), threading.Event()

    def run(cmd, *args, **kw):
        if "cat-file" in cmd:  # the first judged row's file question: held here
            asked.append(cmd[-1])
            if len(asked) == 1:
                in_git.set()
                assert release.wait(30)
        return real(cmd, *args, **kw)

    monkeypatch.setattr(ft, "subprocess", SimpleNamespace(
        run=run, TimeoutExpired=subprocess.TimeoutExpired, DEVNULL=subprocess.DEVNULL))
    worker = threading.Thread(target=ft.tick_blocking, args=(h.rt, MON), name="test-followup-pass")
    worker.start()
    try:
        assert in_git.wait(30)
        h.rt.stop_signal.set()  # what `Runtime.stop()` does
    finally:
        release.set()
        worker.join(30)
    assert not worker.is_alive()
    assert len(asked) == 1  # the held call returned, and no further row was judged
    assert [get(h.engine, i).status for i in ids] == ["pending"] * 3
    assert ft._state(h.engine) == before  # no last_head, no last_pass_at, no event

    h2 = h.make_runtime()  # the next start does the whole pass
    ft.tick_blocking(h2, MON)
    assert [get(h.engine, i).status for i in ids] == ["closed"] * 3
    assert ft._state(h.engine)["last_head"] is not None


def test_a_stopped_pass_opens_no_weekly_ticket(tmp_path):
    h = Harness(tmp_path)
    commit(h.rt.project.root, {"x.txt": "1\n"}, "one")
    seed_pending(h.engine)
    before = ft._state(h.engine)
    h.rt.stop_signal.set()
    ft.tick_blocking(h.rt, MON)
    assert ft._state(h.engine) == before
    with Session(h.engine) as s:
        assert {r.status for r in s.exec(select(FollowUp)).all()} == {"pending"}
    ft.tick_blocking(h.make_runtime(), MON)  # not stopped: the ticket is opened
    assert ft._state(h.engine)["cleanup_ticket"] is not None


def test_a_runtime_has_a_new_stop_signal_per_start():
    async def main(tmp_path):
        h = Harness(tmp_path)
        await h.rt.start()
        first = h.rt.stop_signal
        assert not first.is_set()
        await h.rt.stop()
        assert first.is_set()
        await h.rt.start()
        assert h.rt.stop_signal is not first and not h.rt.stop_signal.is_set() and first.is_set()
        await h.rt.stop()

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        asyncio.run(main(Path(d)))
