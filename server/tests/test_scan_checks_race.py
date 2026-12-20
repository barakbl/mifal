"""scan_checks must survive another session inserting the same new check path (checks.path is unique)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, select

from mifal import checks as checks_mod
from mifal.config import Project
from mifal.db import Check, make_engine
from mifal.checks import scan_checks

NEW = ["race-a.sh", "race-b.py", "sub/race-c.sh"]


@pytest.fixture
def engine(tmp_path: Path):
    eng = make_engine(tmp_path / "race.db")
    SQLModel.metadata.create_all(eng, tables=[Check.__table__])
    yield eng
    eng.dispose()


def _write_checks(project: Project) -> None:
    for rel in NEW:
        p = project.checks_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")


def _paths(engine) -> list[str]:
    with Session(engine) as s:
        return [c.path for c in s.exec(select(Check)).all()]


def test_another_session_inserting_between_read_and_insert_does_not_fail(project: Project, engine, monkeypatch) -> None:
    _write_checks(project)
    expected = sorted(checks_mod._scan_disk(project))
    fired: list[bool] = []

    with Session(engine) as s:
        real_exec = s.exec

        def exec_then_race(stmt, *a, **kw):
            result = real_exec(stmt, *a, **kw)
            if not fired:
                fired.append(True)
                rows = result.all()  # the read: sees no rows
                with Session(engine) as other:
                    for rel in expected:
                        other.add(Check(path=rel))
                    other.commit()

                class _Done:
                    def all(self_inner):  # noqa: N805
                        return rows

                return _Done()
            return result

        monkeypatch.setattr(s, "exec", exec_then_race)
        rows = scan_checks(project, s)

    assert fired
    assert sorted(c.path for c in rows) == expected
    assert all(c.id is not None for c in rows)
    assert sorted(_paths(engine)) == expected


def test_scan_checks_from_several_threads_inserts_each_path_once(project: Project, engine) -> None:
    _write_checks(project)
    expected = sorted(checks_mod._scan_disk(project))
    n = 6
    barrier = threading.Barrier(n, timeout=30)
    errors: list[BaseException] = []
    results: list[list[str]] = []
    lock = threading.Lock()

    def work() -> None:
        try:
            with Session(engine) as s:
                barrier.wait()
                rows = scan_checks(project, s)
            with lock:
                results.append(sorted(c.path for c in rows))
        except BaseException as exc:  # noqa: BLE001 - collected and asserted below
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=work, name=f"run-scan-{i}") for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert all(r == expected for r in results) and len(results) == n
    assert sorted(_paths(engine)) == expected


def test_vanished_and_returned_files_still_flip_missing(project: Project, engine) -> None:
    _write_checks(project)
    with Session(engine) as s:
        scan_checks(project, s)
        (project.checks_dir / "race-a.sh").unlink()
        rows = {c.path: c for c in scan_checks(project, s)}
        assert rows["race-a.sh"].missing is True
        (project.checks_dir / "race-a.sh").write_text("exit 0\n", encoding="utf-8")
        rows = {c.path: c for c in scan_checks(project, s)}
        assert rows["race-a.sh"].missing is False


def test_skill_session_start_twice_replaces_the_row(mifal_home):
    """`skill_session.start` is one atomic statement: starting again for the same user never hits the unique key."""
    from mifal.chat import skill_session
    from mifal.db import ChatSessionRow
    from mifal.home import home_engine, open_home

    home = open_home()
    for skill in ("a", "b"):
        skill_session.start(home, skill_session.SkillSession(service="telegram", user_id="7", skill_id=skill, skill_version=1, repo="r"))
    with Session(home_engine(home)) as s:
        rows = s.exec(select(ChatSessionRow)).all()
    assert [r.skill_id for r in rows] == ["b"]


def test_runindex_upsert_survives_a_competing_insert(tmp_path, monkeypatch):
    """RunIndex.upsert reads (ticket, seq) then inserts; a row that lands in between is merged on the retry."""
    from sqlalchemy import create_engine
    from sqlmodel import Session, SQLModel, select

    from mifal.db import RunRow
    from mifal.runtime import runindex

    engine = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    SQLModel.metadata.create_all(engine)
    idx = runindex.RunIndex.__new__(runindex.RunIndex)
    idx.engine = engine
    record = type("R", (), {"ticket": "1", "seq": 1})()
    fired = []

    def fake_row(r):
        return RunRow(ticket=r.ticket, seq=r.seq, kind="issue", status="running")

    monkeypatch.setattr(runindex, "_row", fake_row)
    real_exec = Session.exec

    def exec_hook(self, stmt, *a, **kw):
        res = real_exec(self, stmt, *a, **kw)
        if not fired:
            fired.append(1)
            with Session(engine) as other:
                other.add(fake_row(record))
                other.commit()
        return res

    monkeypatch.setattr(Session, "exec", exec_hook)
    idx.upsert(record)  # type: ignore[arg-type]
    monkeypatch.undo()
    with Session(engine) as s:
        assert len(s.exec(select(RunRow)).all()) == 1
