"""The proof that the fix of a flaky test works (runtime/fix_proof.py). Small fake repos in tmp_path, never the real suite."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mifal import flaky
from mifal.db import create_tables, make_engine
from mifal.runtime import fix_proof
from mifal.runtime.fix_proof import Prover, run_shell
from mifal.schemas import FixProof

FLAKY = "tests/test_calc.py::test_pick"
BUG = "import random\n\n\ndef pick():\n    return random.randrange(4)\n"
FIXED = "import random\n\n\ndef pick():\n    return random.randrange(1, 4)\n"
TEST = "from calc import pick\n\n\ndef test_pick():\n    assert pick() != 0\n"


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "calc.py").write_text(BUG)
    (root / "tests" / "test_calc.py").write_text(TEST)
    (root / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n')
    sh(root, "git", "init", "-q", "-b", "main")
    sh(root, "git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A")
    sh(root, "git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base")
    return root


class Still:
    """A fake clock: each pytest run of the check takes `step` seconds on it."""

    def __init__(self, step: float = 0.0) -> None:
        self.now, self.step, self.calls = 0.0, step, 0

    def __call__(self) -> float:
        return self.now

    async def runner(self, command, cwd, env, timeout_s):
        self.calls += 1
        self.now += self.step
        return await run_shell(command, cwd, env, 120)


def prover(repo, tmp_path, *, changed=(), clock=None, runner=None, tests=(FLAKY,), **kw) -> Prover:
    clock = clock or Still()
    return Prover(repo=repo, base_sha=sh(repo, "git", "rev-parse", "HEAD"), tests=list(tests),
                  command=f"{sys.executable} -m pytest -q", work=tmp_path / "proof" / "base", changed=list(changed),
                  clock=clock, runner=runner or clock.runner, **kw)


def run(coro):
    return asyncio.run(coro)


def worktrees(repo: Path) -> list[str]:
    return [ln for ln in sh(repo, "git", "worktree", "list").splitlines() if ln]


def test_a_fix_that_the_flaky_test_feels_is_proven_by_a_seed(repo, tmp_path):
    (repo / "calc.py").write_text(FIXED)
    proof = run(prover(repo, tmp_path, changed=["calc.py"]).prove())
    assert proof.state == "proven" and proof.how == "seed" and isinstance(proof.seed, int)
    assert proof.proof_test == FLAKY
    assert len(worktrees(repo)) == 1 and not (tmp_path / "proof" / "base").exists()  # the base worktree is gone


def test_a_changed_test_that_fails_on_the_old_code_is_a_proof(repo, tmp_path):
    (repo / "calc.py").write_text("def pick():\n    return 1\n")
    sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "bug that never flakes")
    base = sh(repo, "git", "rev-parse", "HEAD")
    (repo / "calc.py").write_text("def pick():\n    return 2\n")
    (repo / "tests" / "test_calc.py").write_text(TEST + "\n\ndef test_fix():\n    assert pick() == 2\n")
    p = prover(repo, tmp_path, changed=["calc.py", "tests/test_calc.py"])
    p.base_sha = base
    proof = run(p.prove())
    assert proof.state == "proven" and proof.how == "changed_test" and proof.proof_test == "tests/test_calc.py::test_fix"


def test_a_fix_that_changes_nothing_is_not_proven_and_the_limit_holds(repo, tmp_path):
    (repo / "calc.py").write_text(BUG + "# a comment\n")
    clock = Still(step=250.0)  # a pytest run takes 250 s: the 600 s limit ends it after a few
    proof = run(prover(repo, tmp_path, changed=["calc.py"], clock=clock).prove())
    assert proof.state == "not_proven" and proof.how is None
    assert clock.calls <= 4 and "out of time" in " ".join(proof.tried)
    assert len(worktrees(repo)) == 1


def test_a_test_that_cannot_import_a_new_name_on_the_old_code_is_no_proof(repo, tmp_path):
    (repo / "calc.py").write_text(BUG + "\n\ndef fresh():\n    return 1\n")
    (repo / "tests" / "test_calc.py").write_text("from calc import fresh\n\n\ndef test_fresh():\n    assert fresh() == 1\n")
    clock = Still(step=300.0)
    proof = run(prover(repo, tmp_path, changed=["calc.py", "tests/test_calc.py"], clock=clock).prove())
    assert proof.state == "not_proven"
    assert any("none failed for a reason that counts" in t for t in proof.tried)


def test_a_test_command_that_cannot_take_ids_is_not_proven_with_a_reason(repo, tmp_path):
    p = prover(repo, tmp_path)
    p.command = "npm test"
    proof = run(p.prove())
    assert proof.state == "not_proven" and "cannot run" in proof.reason and len(worktrees(repo)) == 1


def test_a_failed_install_is_not_proven_with_a_reason(repo, tmp_path):
    proof = run(prover(repo, tmp_path, install="exit 3").prove())
    assert proof.state == "not_proven" and "install" in proof.reason and len(worktrees(repo)) == 1


# ---- with stub test runs: which reports count -------------------------------------------------------------------------


class Stub:
    """Writes the JUnit report of each pytest run from a script: `answer(line, cwd) -> list of (name, status)`."""

    def __init__(self, answer) -> None:
        self.answer, self.lines, self.now = answer, [], 0.0

    def __call__(self) -> float:
        return self.now

    async def runner(self, command, cwd, env, timeout_s):
        self.lines.append((command, cwd))
        m = re.search(r"--junitxml=(\S+)", command)
        if not m:
            return 0
        cases = "".join(
            f'<testcase classname="tests.test_calc" name="{name}">'
            + {"fail": '<failure message="assert 0 != 0">AssertionError</failure>', "skip": "<skipped/>", "pass": "",
               "nonetype": '<failure message="AttributeError: \'NoneType\' object has no attribute \'x\'">E   AttributeError: '
                           "'NoneType' object has no attribute 'x'</failure>",
               "newname": '<failure message="ImportError: cannot import name \'fresh\'">E   ImportError</failure>',
               "patchnew": '<failure message="AttributeError: &lt;module \'calc\' from \'/x/calc.py\'&gt; has no attribute \'fresh\'">'
                           "E   AttributeError: &lt;module 'calc' from '/x/calc.py'&gt; has no attribute 'fresh'</failure>",
               "longnew": '<failure message="module \'calc\' has no attribute \'fresh\'">' + "x = 1\n" * 900
                          + "E   AttributeError: module 'calc' has no attribute 'fresh'</failure>",
               "longsrc": '<failure message="assert 0 != 0">' + "# ImportError in a comment\n" * 300
                          + "E   assert 0 != 0</failure>"}[status]
            + "</testcase>" for name, status in self.answer(command, cwd))
        Path(m.group(1)).write_text(f"<testsuite>{cases}</testsuite>")
        self.now += 1.0
        return 0


def stubbed(repo, tmp_path, answer, **kw):
    stub = Stub(answer)
    return stub, prover(repo, tmp_path, clock=stub, runner=stub.runner, **kw)


def test_a_failure_that_does_not_come_back_with_the_same_seed_is_no_proof(repo, tmp_path):
    def answer(command, cwd):
        if "--mifal-seeds 0-24" in command:
            return [("test_pick[mifalseed3]", "fail")]
        return [("test_pick[mifalseed3]", "pass")]

    stub, p = stubbed(repo, tmp_path, answer, limit_s=5.0)
    proof = run(p.prove())
    assert proof.state == "not_proven"
    assert any("not again" in t for t in proof.tried)


def test_a_skipped_test_on_the_branch_is_not_a_pass(repo, tmp_path):
    def answer(command, cwd):
        if cwd.name == "base":
            return [("test_pick[mifalseed3]", "fail")]
        return [("test_pick[mifalseed3]", "skip")]

    stub, p = stubbed(repo, tmp_path, answer, limit_s=5.0)
    proof = run(p.prove())
    assert proof.state == "not_proven" and any("does not pass on the branch" in t for t in proof.tried)


def test_a_failure_that_comes_back_and_passes_three_times_on_the_branch_is_a_proof(repo, tmp_path):
    def answer(command, cwd):
        if cwd.name == "base":
            return [("test_pick[mifalseed3]", "fail")]
        return [("test_pick[mifalseed3]", "pass")]

    stub, p = stubbed(repo, tmp_path, answer, limit_s=50.0)
    proof = run(p.prove())
    assert proof.state == "proven" and proof.seed == 3 and proof.proof_test == FLAKY
    on_branch = [c for c, cwd in stub.lines if cwd == repo]
    assert len(on_branch) == fix_proof.CONFIRM_PASSES and all("--mifal-seeds 3-3" in c for c in on_branch)


def test_the_seeds_the_registry_knows_are_tried_first(repo, tmp_path):
    stub, p = stubbed(repo, tmp_path, lambda c, w: [("test_pick[mifalseed41]", "pass")], limit_s=5.0, known_seeds=[41])
    run(p.prove())
    seeds = [c for c, _ in stub.lines if "--mifal-seeds" in c]
    assert "--mifal-seeds 41-41" in seeds[0]


def test_a_nonetype_attribute_error_is_a_failure_that_counts_and_a_missing_module_name_is_not(repo, tmp_path):
    cases = lambda *st: [(f"test_pick[mifalseed{i}]", x) for i, x in enumerate(st)]  # noqa: E731
    stub, p = stubbed(repo, tmp_path, lambda c, w: [])
    for status, bad in [("nonetype", True), ("newname", False), ("longnew", False), ("patchnew", False), ("longsrc", True)]:
        stub.answer = lambda c, w, s=status: cases(s)
        report = tmp_path / f"{status}.xml"
        run(stub.runner(f"x --junitxml={report}", repo, {}, 1.0))
        [case] = fix_proof.read_report(report)
        assert case.bad is bad, status


def test_a_run_that_executes_nothing_is_not_read_as_no_failure(repo, tmp_path):
    stub, p = stubbed(repo, tmp_path, lambda c, w: [], limit_s=500.0)
    proof = run(p.prove())
    assert proof.state == "not_proven"
    assert any("could not be run on the merge base" in t for t in proof.tried)
    assert not any("no failure" in t for t in proof.tried)
    assert len([1 for c, _ in stub.lines if "--mifal-seeds" in c]) == 1  # it stopped at once, not at the limit


def test_the_proof_and_its_install_run_without_the_process_markers_of_mifal_serve(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_BIND_HOST", "0.0.0.0")
    seen = []

    class Spy(Stub):
        async def runner(self, command, cwd, env, timeout_s):
            seen.append(env)
            return await super().runner(command, cwd, env, timeout_s)

    spy = Spy(lambda c, w: [("test_pick[mifalseed0]", "pass")])
    p = prover(repo, tmp_path, clock=spy, runner=spy.runner, limit_s=3.0, install="true", env={"FOO": "1"})
    run(p.prove())
    assert seen and all("MIFAL_BIND_HOST" not in e and e.get("FOO") == "1" for e in seen)


# ---- the executor's side ----------------------------------------------------------------------------------------------


class FakeGit:
    def tree_hash(self, worktree):
        return "tree-" + (worktree / "code.txt").read_text()

    def merge_base(self, a, b, cwd=None):
        return "b" * 40

    def worktree_changes(self, worktree, base):
        return []


def executor(tmp_path, *, title="Fix flaky test `tests/test_calc.py::test_pick`", coder=True, test_id=FLAKY):
    engine = make_engine(tmp_path / "db.sqlite")
    create_tables(engine)
    flaky.record_flake(engine, test_id, pr=1, head="x", run_url="", source="retry", excerpt="E boom")
    flaky.set_fix_ticket(engine, test_id, 7)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "code.txt").write_text("1")
    events = []
    ex = SimpleNamespace(
        record=SimpleNamespace(kind="issue", ticket="7", seq=1, fix_proof=None, fix_proof_rounds=0, base_branch="main"),
        _issue=SimpleNamespace(title=title, body=flaky.marker_of(test_id)),
        env=SimpleNamespace(engine=engine, ports=SimpleNamespace(git=FakeGit()), project=SimpleNamespace(home=tmp_path / "home", root=tmp_path / "repo"),
                            settings=SimpleNamespace(max_concurrent_checks=0)),
        _allowed={}, worktree=wt,
        paths=SimpleNamespace(ticket_dir=lambda t: tmp_path / "t"),
        _profile=lambda: SimpleNamespace(commands={"test": SimpleNamespace(command="pytest -q")}),
        _fail_coder=lambda node: (SimpleNamespace(id="coder"), None) if coder else None,
        _event=lambda *a, **k: events.append(a), _save=lambda: None, _skipped={"s1"}, _node_change={}, _uncounted_fail=None)
    step = SimpleNamespace(id="s1", node_id="n1", node_name="Run tests", summary="")
    return ex, step, engine, events


def canned(monkeypatch, proof: FixProof) -> list[int]:
    calls: list[int] = []

    async def prove(self):
        calls.append(1)
        return proof

    monkeypatch.setattr(Prover, "prove", prove)
    return calls


NOT = FixProof(state="not_proven", tests=[FLAKY], tried=["200 seeds on the merge base: no failure"], seconds=598.0)


def test_no_proof_gives_the_coder_one_round_then_the_run_goes_on(tmp_path, monkeypatch):
    ex, step, engine, _ = executor(tmp_path)
    canned(monkeypatch, NOT)
    assert run(fix_proof.run(ex, step, "pass")) == "fail"
    assert ex.record.fix_proof.round_step == "s1"  # executor._no_progress reads it: no change in this round is fine
    assert ex.record.fix_proof_rounds == 1 and ex._uncounted_fail == "s1" and "s1" not in ex._skipped
    assert "200 seeds" in ex._node_change["coder"] and "fails without your fix" in ex._node_change["coder"]
    (ex.worktree / "code.txt").write_text("2")  # the Coder changed something
    assert run(fix_proof.run(ex, step, "pass")) == "pass"  # the one round is used: the run goes on
    assert ex.record.fix_proof.state == "not_proven" and "Fix not proven" in step.summary
    assert flaky.get(engine, FLAKY).fix_proof == "not_proven"


def test_a_proof_is_kept_in_the_registry_and_the_summary(tmp_path, monkeypatch):
    ex, step, engine, _ = executor(tmp_path)
    canned(monkeypatch, FixProof(state="proven", tests=[FLAKY], how="seed", proof_test=FLAKY, seed=5))
    assert run(fix_proof.run(ex, step, "pass")) == "pass"
    assert flaky.get(engine, FLAKY).fix_proof == "proven" and "Fix proven" in step.summary
    flaky.mark_fixed(engine, 7)
    assert flaky.get(engine, FLAKY).state == "fixed"


def test_the_same_code_is_not_checked_twice(tmp_path, monkeypatch):
    ex, step, _, _ = executor(tmp_path)
    calls = canned(monkeypatch, FixProof(state="proven", tests=[FLAKY], how="seed", proof_test=FLAKY, seed=5))
    run(fix_proof.run(ex, step, "pass"))
    run(fix_proof.run(ex, step, "pass"))
    assert len(calls) == 1


def test_a_vitest_id_is_not_proven_without_a_coder_round(tmp_path, monkeypatch):
    ex, step, engine, _ = executor(tmp_path, title="Fix flaky test `web/a.test.ts > it works`", test_id="web/a.test.ts > it works")
    calls = canned(monkeypatch, NOT)
    assert run(fix_proof.run(ex, step, "pass")) == "pass"
    assert not calls and ex.record.fix_proof_rounds == 0
    assert "not a pytest test" in ex.record.fix_proof.reason


def test_a_ticket_that_is_not_a_flaky_fix_and_a_failed_check_are_left_alone(tmp_path, monkeypatch):
    ex, step, _, _ = executor(tmp_path, title="Add a button")
    ex._issue.body = "no marker"
    calls = canned(monkeypatch, NOT)
    assert run(fix_proof.run(ex, step, "pass")) == "pass" and not calls
    ex2, step2, _, _ = executor(tmp_path / "b")
    assert run(fix_proof.run(ex2, step2, "fail")) == "fail" and not calls


def test_an_error_in_the_check_never_fails_the_run(tmp_path, monkeypatch):
    ex, step, _, _ = executor(tmp_path)

    async def boom(self):
        raise RuntimeError("git exploded")

    monkeypatch.setattr(Prover, "prove", boom)
    assert run(fix_proof.run(ex, step, "pass")) == "pass"
    assert ex.record.fix_proof.state == "not_proven" and "git exploded" in ex.record.fix_proof.reason


def test_the_pull_request_says_whether_the_fix_was_proven():
    from mifal.runtime import deliver

    none = SimpleNamespace(fix_proof=None)
    assert deliver.fix_proof_section(none) == []
    proven = SimpleNamespace(fix_proof=FixProof(state="proven", how="seed", seed=9, proof_test=FLAKY))
    assert "## Fix proven" in deliver.fix_proof_section(proven) and "seed 9" in "\n".join(deliver.fix_proof_section(proven))
    unproven = SimpleNamespace(fix_proof=FixProof(state="not_proven", tried=["200 seeds on the merge base: no failure"]))
    text = "\n".join(deliver.fix_proof_section(unproven))
    assert "## Fix not proven" in text and "200 seeds" in text and "14 days" in text


def test_a_flaky_fix_run_goes_through_the_executor_and_keeps_its_proof(tmp_path):
    """The whole path: Run tests of a ticket with the marker calls the check; the harness repo has no test command, so the
    proof is "not proven" with that reason, no Coder round, and it lands on the run record and the registry row."""
    from engine_stubs import Harness

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        flaky.record_flake(h.engine, FLAKY, pr=1, head="x", run_url="", source="retry", excerpt="E boom")
        n = h.gh.add_issue("Fix flaky test `tests/test_calc.py::test_pick`", body=flaky.marker_of(FLAKY) + "\nfix it",
                           labels=("mifal:ready",)).number
        flaky.set_fix_ticket(h.engine, FLAKY, n)
        await h.run_to_idle()
        record, row = h.record(n), flaky.get(h.engine, FLAKY)
        await h.rt.stop()
        return record, row

    record, row = run(main())
    assert record.fix_proof is not None and record.fix_proof.state == "not_proven"
    assert "no test command" in record.fix_proof.reason and record.fix_proof_rounds == 0
    assert row.fix_proof == "not_proven"


def test_a_changed_conftest_fixture_named_like_a_test_gives_no_test_id():
    conftest = "import pytest\n\n\n@pytest.fixture\ndef test_db():\n    return {}\n\n\n@pytest.fixture(scope='session')\ndef test_other():\n    return 1\n"
    assert fix_proof.changed_test_ids({}, {"tests/conftest.py": conftest}) == []
    assert fix_proof.changed_test_ids({}, {"tests/helpers.py": "def test_x():\n    pass\n"}) == []  # pytest does not collect it
    # a fixture in a test file is no test either, a test next to it is
    mixed = conftest + "\n\ndef test_real():\n    pass\n"
    assert fix_proof.changed_test_ids({}, {"tests/test_m.py": mixed}) == ["tests/test_m.py::test_real"]


def test_a_run_that_collects_nothing_is_never_all_passed(repo, tmp_path):
    (repo / "tests" / "test_calc.py").write_text(TEST + "\n\ndef test_more():\n    assert pick() >= 0\n")
    clock = Still()

    async def silent(command, cwd, env, timeout_s):  # exits 0 and writes no report
        return 0

    proof = run(prover(repo, tmp_path, changed=["tests/test_calc.py"], clock=clock, runner=silent, tests=()).prove())
    assert proof.state == "not_proven"
    assert any("the tests could not run" in t for t in proof.tried)
    assert not any("all passed" in t for t in proof.tried)


def test_a_file_that_cannot_be_imported_on_the_old_code_does_not_hide_the_proof_in_another_file(repo, tmp_path):
    (repo / "calc.py").write_text("def pick():\n    return 1\n")
    sh(repo, "git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "bug that never flakes")
    base = sh(repo, "git", "rev-parse", "HEAD")
    (repo / "calc.py").write_text("def pick():\n    return 2\n\n\ndef fresh():\n    return 3\n")
    (repo / "tests" / "test_a_fresh.py").write_text("from calc import fresh\n\n\ndef test_fresh():\n    assert fresh() == 3\n")
    (repo / "tests" / "test_b_fix.py").write_text("from calc import pick\n\n\ndef test_fix():\n    assert pick() == 2\n")
    p = prover(repo, tmp_path, changed=["calc.py", "tests/test_a_fresh.py", "tests/test_b_fix.py"], clock=Still(step=100.0))
    p.base_sha = base
    proof = run(p.prove())
    assert proof.state == "proven" and proof.how == "changed_test" and proof.proof_test == "tests/test_b_fix.py::test_fix", proof.tried


def test_a_file_whose_run_gives_no_case_is_not_hidden_by_a_file_that_passes(repo, tmp_path):
    (repo / "tests" / "test_a_ok.py").write_text("def test_ok():\n    assert True\n")
    (repo / "tests" / "test_b_silent.py").write_text(
        "class TestBox:\n    def __init__(self):\n        pass\n\n    def test_inside(self):\n        assert True\n")
    p = prover(repo, tmp_path, changed=["tests/test_a_ok.py", "tests/test_b_silent.py"], clock=Still(step=100.0))
    proof = run(p.prove())
    assert proof.state == "not_proven"
    assert any("the tests could not run: tests/test_b_silent.py" in t for t in proof.tried), proof.tried
    assert not any("all passed" in t for t in proof.tried), proof.tried
