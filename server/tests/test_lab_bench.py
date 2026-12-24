"""The Lab's bench (#1387): the pool of old tickets, why other runs are left out, and the pick. Small repos and run records
built under `tmp_path`; nothing reads the real `.mifal` folder."""

from __future__ import annotations

import json
import random
from collections import Counter

import pytest
import yaml
from lab_helpers import commit, git, make_repo, project, prompt_text, write_run
from sqlalchemy import text
from sqlmodel import Session

from mifal import lab, lab_bench
from mifal.db import LabExperimentRow, create_tables, make_engine
from mifal.lab_bench import PoolEntry, area_of, build_pool, pick

REPO = "r"


@pytest.fixture(autouse=True)
def _fresh():
    lab_bench.clear_cache()
    yield
    lab_bench.clear_cache()


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


class World:
    """A repo where each ticket is a start commit followed by one merged PR."""

    def __init__(self, tmp_path):
        self.repo = make_repo(tmp_path / "repo")
        self.project = project(self.repo)

    def merge(self, pr: int, files: dict[str, str | None], subject: str | None = None) -> tuple[str, str]:
        """(start commit, merge commit) of a change merged as `<subject> (#pr)`."""
        start = git(self.repo, "rev-parse", "HEAD")
        return start, commit(self.repo, files, subject or f"Do it (#{pr})")

    def ticket(self, ticket: int, *, files=None, seq: int = 1, **run) -> tuple[str, str]:
        start, merged = self.merge(ticket + 1000, files or {f"server/t{ticket}.py": "x\n"})
        run.setdefault("pr", ticket + 1000)
        write_run(self.project, ticket, seq, base_sha=start, **run)
        return start, merged

    def pool(self):
        return build_pool(self.project, "main")


def test_a_usable_run_is_one_entry_with_its_commits_and_files(tmp_path):
    w = World(tmp_path)
    start, merged = w.ticket(7, files={"server/a.py": "1\n", "web/src/App.tsx": "1\n", "docs/x.md": "d\n", "server/tests/test_a.py": "t\n"})
    pool = w.pool()
    assert pool.left_out == {} and pool.runs == 1
    (e,) = pool.entries
    assert (e.ticket, e.run, e.start_commit, e.merge_commit) == (7, 1, start, merged)
    assert sorted(e.merged_files) == ["server/a.py", "web/src/App.tsx"]  # docs and tests are not code files
    assert (e.size, e.area) == ("1-3", "both") and e.planned_files == ("server/a.py",)


def test_the_start_commit_is_the_one_in_the_prompt_when_base_sha_moved(tmp_path):
    w = World(tmp_path)
    start, _ = w.merge(1, {"server/one.py": "1\n"})
    later = commit(w.repo, {"server/two.py": "2\n"}, "main moved")  # the executor merged this into the branch mid-run
    merged = commit(w.repo, {"server/three.py": "3\n"}, "Do it (#50)")
    write_run(w.project, 50, base_sha=later, start=start, pr=50)
    (e,) = w.pool().entries
    assert e.start_commit == start and e.merge_commit == merged


def test_a_prompt_without_the_worktree_section_uses_base_sha_only_when_no_main_merge_happened(tmp_path):
    w = World(tmp_path)
    start, _ = w.merge(1, {"server/a.py": "1\n"})
    write_run(w.project, 1, base_sha=start, pr=1, section=False)
    start2, _ = w.merge(2, {"server/b.py": "1\n"})
    write_run(w.project, 2, base_sha=start2, pr=2, section=False, main_merges=("abc",))
    pool = w.pool()
    assert [e.ticket for e in pool.entries] == [1] and pool.left_out == {"start_commit_missing": 1}


def test_every_run_is_counted_once_under_its_reason(tmp_path):
    w = World(tmp_path)
    w.ticket(1)  # usable
    w.ticket(2, status="failed")
    w.ticket(3, kind="feedback")
    w.ticket(4, prompt=None)
    w.ticket(5, plan_files=None)
    w.ticket(6, real_diff=("server/earlier.py",))
    start, _ = w.merge(7, {"server/seven.py": "1\n"})
    write_run(w.project, 7, base_sha=start, start="1" * 40, pr=1007)  # a start commit that is not in the repo
    start, _ = w.merge(8, {"server/eight.py": "1\n"})
    write_run(w.project, 8, base_sha=start, pr=None)  # no PR: unknown merge
    w.ticket(9, files={"docs/only.md": "d\n", "server/tests/test_x.py": "t\n"})
    w.ticket(10, seq=1, created_at="2026-01-01T00:00:00+00:00")
    start, _ = w.merge(1011, {"server/ten2.py": "1\n"})
    write_run(w.project, 10, 2, base_sha=start, pr=1011, created_at="2026-02-01T00:00:00+00:00")
    pool = w.pool()
    assert sorted(e.ticket for e in pool.entries) == [1, 10]
    assert [e.run for e in pool.entries if e.ticket == 10] == [2]  # the newest usable run of a ticket
    assert pool.left_out == {
        "not_succeeded": 1, "other_kind": 1, "no_prompt": 1, "no_plan_files": 1, "not_a_fresh_start": 1,
        "start_commit_missing": 1, "unknown_merge": 1, "no_code_files": 1, "older_run": 1,
    }
    assert pool.runs == 11 and len(pool.entries) + sum(pool.left_out.values()) == 11


def test_a_merge_that_is_already_in_the_start_commit_is_left_out(tmp_path):
    w = World(tmp_path)
    _, merged = w.merge(5, {"server/a.py": "1\n"})
    after = commit(w.repo, {"server/b.py": "1\n"}, "later")
    write_run(w.project, 5, base_sha=after, start=after, pr=5)
    assert w.pool().left_out == {"already_in_start": 1}


def test_a_rename_keeps_its_old_name_and_the_pr_number_is_read_from_the_subject(tmp_path):
    w = World(tmp_path)
    w.merge(1, {"server/old_name.py": "".join(f"line {i}\n" for i in range(30))})
    start = git(w.repo, "rev-parse", "HEAD")
    git(w.repo, "mv", "server/old_name.py", "server/new_name.py")
    git(w.repo, "commit", "-qm", "Merge pull request #44 from x/y")
    write_run(w.project, 44, base_sha=start, pr=44)
    (e,) = w.pool().entries
    assert e.merged_files == ("server/new_name.py",) and e.renames == (("server/new_name.py", "server/old_name.py"),)


@pytest.mark.parametrize(
    "files,area", [(["server/a.py"], "server"), (["web/src/a.ts"], "web"), (["a.css"], "web"), (["server/a.py", "web/x.html"], "both"), (["frontend/p.py"], "web")],
)
def test_area(files, area):
    assert area_of(files) == area


# -- the pick ------------------------------------------------------------------------------------------------------


def entry(n: int, size: str = "1-3", area: str = "server") -> PoolEntry:
    return PoolEntry(
        ticket=n, run=1, step_id="02-planner", start_commit="a" * 40, merge_commit="b" * 40, planned_files=(), merged_files=(), renames=(),
        size=size, area=area, created_at=f"2026-01-{n % 28 + 1:02d}T00:00:00+00:00",
    )


def pool_of(shape: dict[tuple[str, str], int]) -> list[PoolEntry]:
    out, n = [], 0
    for (size, area), count in shape.items():
        for _ in range(count):
            n += 1
            out.append(entry(n, size, area))
    return out


SHAPE = {("1-3", "server"): 60, ("1-3", "web"): 20, ("4-8", "server"): 30, ("4-8", "both"): 7, ("9+", "both"): 3}


def test_the_same_seed_gives_the_same_tickets_and_another_seed_others():
    pool = pool_of(SHAPE)
    a = [e.ticket for e in pick(pool, 20, 5)]
    assert a == [e.ticket for e in pick(pool, 20, 5)]
    assert a != [e.ticket for e in pick(pool, 20, 6)]
    shuffled = list(pool)
    random.Random(1).shuffle(shuffled)
    assert a == [e.ticket for e in pick(shuffled, 20, 5)]  # the order of the input never matters
    assert len(set(a)) == 20


def test_the_spread_follows_the_pool_within_one_ticket_per_group():
    pool = pool_of(SHAPE)
    total = len(pool)
    for n in (10, 20, 33, 60):
        got = Counter(e.group for e in pick(pool, n, 3))
        assert sum(got.values()) == n
        for g, size in SHAPE.items():
            assert abs(got[g] - n * size / total) < 1, (n, g)


def test_least_used_first_then_newest_first():
    pool = pool_of({("1-3", "server"): 30})
    used = {e.ticket: {"explore": 0, "trial": 1} for e in pool[:20]}
    got = pick(pool, 10, 1, used)
    assert all(e.ticket > 20 for e in got)  # the 10 never-used tickets all go first
    pool = pool_of({("1-3", "server"): 40})
    newest = {e.ticket for e in sorted(pool, key=lambda e: (e.created_at, e.ticket), reverse=True)[:10]}
    assert {e.ticket for e in pick(pool, 5, 9)} <= newest  # drawn from the newest 2 x 5


def test_a_replication_shares_nothing_and_too_few_left_gives_both_numbers(engine):
    pool = pool_of({("1-3", "server"): 30})
    original = lab.create(engine, REPO, yaml.safe_load(lab.TEMPLATE), "o").id
    lab.submit(engine, REPO, original, "o")
    lab.RUNNERS[("trial", "planner")] = lambda e, r: None
    try:
        lab.approve(engine, REPO, original, "o")
        first = lab.set_tickets(engine, original, [e.ticket for e in pick(pool, 20, 1)], seed=1)
        lab.finish(engine, original, "clear", {})
        taken = {e["ticket"] for e in lab.ticket_entries(first)}
        rep = lab.create(engine, REPO, {"replicates": original}, "o").id
        lab.submit(engine, REPO, rep, "o")
        lab.approve(engine, REPO, rep, "o")
        exclude = lab.excluded_tickets(engine, lab.get_row(engine, rep))
        assert exclude == taken
        with pytest.raises(lab.LabError) as err:
            pick(pool, 20, 2, exclude=exclude)  # 10 left, the plan needs 20
        assert "only 10 old tickets are left and the plan needs 20" in err.value.message
        pool = pool_of({("1-3", "server"): 60})
        second = pick(pool, 20, 2, exclude=exclude)
        assert not {e.ticket for e in second} & taken
        lab.set_tickets(engine, rep, [e.ticket for e in second], seed=2)
    finally:
        lab.RUNNERS.pop(("trial", "planner"), None)


def test_the_store_refuses_what_the_pick_leaves_out_and_remembers_the_seed(engine):
    lab.RUNNERS[("trial", "planner")] = lambda e, r: None
    lab.RUNNERS[("explore", "planner")] = lambda e, r: None
    try:
        explore = lab.create(engine, REPO, {"mode": "explore", "question": "What?", "background": "none", "budget_usd": 5}, "o").id
        lab.submit(engine, REPO, explore, "o")
        lab.approve(engine, REPO, explore, "o")
        lab.mark_seen(engine, explore, 3, 1)
        lab.mark_seen(engine, explore, 3, 1)  # idempotent
        lab.mark_seen(engine, explore, 4, 2)
        trial = lab.create(engine, REPO, {**yaml.safe_load(lab.TEMPLATE), "source": f"explore:{explore}"}, "o").id
        lab.submit(engine, REPO, trial, "o")
        lab.approve(engine, REPO, trial, "o")
        assert lab.excluded_tickets(engine, lab.get_row(engine, trial)) == {3, 4}
        with pytest.raises(lab.LabError) as err:
            lab.set_tickets(engine, trial, [3, *range(10, 29)])
        assert err.value.status == 422
        with pytest.raises(lab.LabError):
            lab.mark_seen(engine, trial, 9)  # a Trial's tickets come from the pick only
        lab.set_tickets(engine, trial, list(range(10, 30)), seed=77, runs={10: 2})
        row = lab.get_row(engine, trial)
        assert json.loads(row.ticket_list_json)["seed"] == 77 and lab.ticket_entries(row)[0] == {"ticket": 10, "run": 2, "use": "trial"}
        assert lab.ticket_uses(engine, REPO)[3] == {"explore": 1, "trial": 0} and lab.ticket_uses(engine, REPO)[10] == {"explore": 0, "trial": 1}
        with pytest.raises(lab.LabError):
            lab.create(engine, "other-repo", {**yaml.safe_load(lab.TEMPLATE), "source": f"explore:{explore}"}, "o")  # not this repo's Explore
    finally:
        lab.RUNNERS.clear()


def test_old_ticket_lists_are_still_read(engine):
    i = lab.create(engine, REPO, yaml.safe_load(lab.TEMPLATE), "o").id
    with Session(engine) as s:
        row = s.get(LabExperimentRow, i)
        row.ticket_list_json = json.dumps([5, 6])
        s.add(row)
        s.commit()
    assert [e["ticket"] for e in lab.ticket_entries(lab.get_row(engine, i))] == [5, 6]
    assert lab.ticket_seed(lab.get_row(engine, i)) is None


def test_pick_for_stores_the_seed_and_the_list_and_nobody_names_a_ticket(tmp_path, engine):
    w = World(tmp_path)
    for t in range(1, 31):
        w.ticket(t)
    lab.RUNNERS[("trial", "planner")] = lambda e, r: None
    try:
        i = lab.create(engine, REPO, {**yaml.safe_load(lab.TEMPLATE), "tickets": 10, "looks": [10]}, "o").id
        lab.submit(engine, REPO, i, "o")
        lab.approve(engine, REPO, i, "o")
        chosen = lab_bench.pick_for(engine, w.project, "main", i, seed=12)
        row = lab.get_row(engine, i)
        assert [e.ticket for e in chosen] == [e["ticket"] for e in lab.ticket_entries(row)] and lab.ticket_seed(row) == 12
        out = lab_bench.bench(w.project, engine, REPO, "main")
        assert out["usable"] == 30 and out["runs"] == 30
        assert sum(g["trial"] for g in out["groups"]) == 10 and sum(g["unused"] for g in out["groups"]) == 20
        assert out["uses"] == [{"times": 0, "tickets": 20}, {"times": 1, "tickets": 10}]
    finally:
        lab.RUNNERS.clear()


def _facts(diff_header: str, body: list[str]) -> bool:
    from mifal.lab_bench import _prompt_facts

    text = "\n".join(["## The worktree", "", "`git log --oneline abcdef1..HEAD`", "", diff_header, *body, "", "## Next"])
    return _prompt_facts(text)[2]


def test_the_brief_wording_of_1392_still_marks_a_continued_branch():
    old, new = "The branch's real diff against `main` right now:", "The branch's real diff against `main` right now (uncommitted and new files included):"
    for header in (old, new):
        assert _facts(header, ["(empty: the branch is at `main`)"]) is True
        assert _facts(header, ["- `server/a.py` (+1 -0)"]) is False
        assert _facts(header, ["(empty: the files are the same as in `main`; the uncommitted changes undo the commits)"]) is False
    assert _facts(new, ["(empty: the branch is at `main`)", "", "2 changed files are not committed yet."]) is False
