"""Issue #1527: the contract file of an autonomous umbrella: reading it, running its checks, the comparison and the two
rules (docs/autonomous-umbrella.md). Real `pytest` commands in small temp folders; no clock, no model."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from mifal.runtime import umbrella_contract as uc
from mifal.schemas import Promise, PromiseResult, UmbrellaContract

GOOD = """\
promises:
  - id: C1
    text: A note can be moved
    kind: new
    check: server/tests/test_move.py
    tickets: [72]
  - id: C2
    text: Notes still list
    kind: stays
    check: "person: open the list"
    tickets: [73]
tests:
  - {paths: ["server/**"], run: "cd server && uv run pytest"}
"""


def test_a_good_file_is_read():
    c = uc.parse(GOOD)
    assert [(p.id, p.kind, p.tickets, p.line) for p in c.promises] == [("C1", "new", [72], 2), ("C2", "stays", [73], 7)]
    assert c.tests[0].run == "cd server && uv run pytest"
    assert uc.test_files(c) == ["server/tests/test_move.py"]


def test_an_error_names_the_line_and_what_to_write():
    with pytest.raises(uc.ContractError) as e:
        uc.parse(GOOD.replace("kind: new", "kind: old"))
    assert e.value.errors == ['contract.yaml line 2: C1 kind is "old". Write kind: new or kind: stays']


def test_several_errors_come_at_once():
    text = GOOD.replace("kind: new", "kind: old").replace("[73]", "[x]").replace("server/tests/test_move.py", "../x.py")
    with pytest.raises(uc.ContractError) as e:
        uc.parse(text)
    assert len(e.value.errors) == 3 and all(x.startswith("contract.yaml line ") for x in e.value.errors)


@pytest.mark.parametrize("text,word", [
    ("promises: []\n", "no promises"),
    ("promises: [oops\n", "not valid YAML"),
    (GOOD.replace("id: C2", "id: C1"), "used twice"),
    (GOOD.replace("check: server/tests/test_move.py", "check: /etc/passwd"), "not a path inside the repo"),
    (GOOD.replace('check: "person: open the list"', 'check: "person:"'), "not what to look at"),
])
def test_other_mistakes_are_named(text, word):
    with pytest.raises(uc.ContractError) as e:
        uc.parse(text)
    assert word in e.value.errors[0]


def test_a_recursive_alias_does_not_loop():
    with pytest.raises(uc.ContractError):
        uc.parse("promises: &a\n  - *a\n")


def test_the_two_rules():
    c = uc.parse(GOOD.replace("tickets: [73]", "tickets: []"))
    errors = uc.check_rules(c, [72])
    assert len(errors) == 1 and "C2 has no ticket" in errors[0] and "line 7" in errors[0]
    errors = uc.check_rules(uc.parse(GOOD), [72])
    assert len(errors) == 1 and "C2 names #73" in errors[0]
    assert uc.check_rules(uc.parse(GOOD), [72, 73]) == []


# ---- running a check ---------------------------------------------------------------------------------------------------

BASE = f"{sys.executable} -m pytest -p no:cacheprovider -q"
CONTRACT = UmbrellaContract(promises=[])


def run(tmp_path: Path, name: str, body: str | None, check: str | None = None, base: str | None = BASE) -> PromiseResult:
    if body is not None:
        (tmp_path / name).write_text(body)
    p = Promise(id="C1", text="t", kind="new", check=check or name, tickets=[1])
    env = {"PATH": os.environ["PATH"], "PYTEST_ADDOPTS": "", "PYTHONDONTWRITEBYTECODE": "1"}
    return asyncio.run(uc.run_check(p, CONTRACT, tmp_path, env, base, 120))


def test_a_passing_test_is_met(tmp_path):
    assert run(tmp_path, "test_a.py", "def test_a():\n    assert True\n").state == "met"


def test_a_failing_test_is_not_met(tmp_path):
    r = run(tmp_path, "test_a.py", "def test_a():\n    assert 1 == 2\n")
    assert r.state == "not_met" and "assert 1 == 2" in r.reason


def test_code_that_is_not_there_yet_is_not_met(tmp_path):
    r = run(tmp_path, "test_a.py", "import not_written_yet\n\ndef test_a():\n    pass\n")
    assert r.state == "not_met"


def test_one_test_of_a_file_by_its_name(tmp_path):
    body = "def test_a():\n    pass\n\ndef test_b():\n    assert False\n"
    assert run(tmp_path, "test_a.py", body, check="test_a.py::test_a").state == "met"
    assert run(tmp_path, "test_a.py", None, check="test_a.py::test_b").state == "not_met"


def test_a_check_that_cannot_run_is_never_met(tmp_path):
    assert run(tmp_path, "test_gone.py", None).state == "not_checked"  # the file is missing
    assert run(tmp_path, "test_a.py", "def test_a():\n    pass\n", base=None).state == "not_checked"  # no command
    assert run(tmp_path, "test_a.py", "def test_a():\n    pass\n", base="make check").state == "not_checked"  # unknown runner
    empty = run(tmp_path, "test_e.py", "x = 1\n")  # pytest exit 5: no test collected
    assert empty.state == "not_checked" and "exit 5" in empty.reason
    skipped = run(tmp_path, "test_s.py", "import pytest\n\n@pytest.mark.skip\ndef test_s():\n    pass\n")
    assert skipped.state == "not_checked" and "skipped" in skipped.reason


def test_a_person_promise_runs_nothing(tmp_path):
    r = run(tmp_path, "x", None, check="person: open the list and press Move", base=None)
    assert r.state == "person" and r.reason == "open the list and press Move"


@pytest.mark.parametrize("command,code,out,state", [
    ("npx vitest run a.test.ts", 1, "FAIL a.test.ts", "not_met"),
    ("npx vitest run a.test.ts", 1, "No test files found, exiting with code 1", "not_checked"),
    ("npx playwright test a.spec.ts", 1, "1 failed", "not_met"),
    ("npx vitest run a.test.ts", 127, "command not found", "not_checked"),
    ("npx vitest run a.test.ts", 0, "1 passed", "met"),
])
def test_other_runners(command, code, out, state):
    assert uc.classify(command, code, out).state == state


def test_a_timeout_or_a_start_error_is_not_checked():
    assert uc.classify("pytest x", None, "", timed_out=True).state == "not_checked"
    assert uc.classify("pytest x", None, "", error="boom").state == "not_checked"


# ---- the comparison and the left-out ---------------------------------------------------------------------------------


def test_the_comparison_finds_a_green_new_and_a_red_stays_promise():
    c = uc.parse(GOOD + "")
    c.promises.append(Promise(id="C3", text="x", kind="stays", check="a.py", tickets=[72]))
    c.promises.append(Promise(id="C4", text="y", kind="new", check="b.py", tickets=[72]))
    got = uc.compare(c, {
        "C1": PromiseResult(state="met"), "C2": PromiseResult(state="person", reason="x"),
        "C3": PromiseResult(state="not_met", reason="red"), "C4": PromiseResult(state="not_checked", reason="no file"),
    })
    assert got == {"new_but_met": ["C1"], "stays_but_red": ["C3"], "not_checked": ["C4"], "person": ["C2"]}


def test_a_ticket_leaves_out_the_failing_tests_of_other_tickets_only():
    left = [Promise(id="C2", text="t", kind="new", check="server/tests/test_other.py", tickets=[9]),
            Promise(id="C3", text="t", kind="new", check="server/tests/test_n.py::test_one", tickets=[9])]
    failed = ["tests/test_other.py::test_x", "tests/test_n.py::test_one", "tests/test_n.py::test_two", "tests/test_mine.py::t"]
    assert uc.drop_left_out(failed, left) == ["tests/test_n.py::test_two", "tests/test_mine.py::t"]
    assert uc.left_out(left) == ["server/tests/test_n.py::test_one", "server/tests/test_other.py"]


def test_the_forms_of_a_junit_report_match_the_left_out_promises():
    """A vitest classname `src/a.test.ts` is read as `src/a/test/ts.py`; a pytest collection error is the dotted module."""
    left = [Promise(id="C2", text="t", kind="new", check="web/src/a.test.ts", tickets=[9]),
            Promise(id="C3", text="t", kind="new", check="server/tests/test_move.py", tickets=[9])]
    failed = ["src/a/test/ts.py::it moves", "src/a.test.ts > it moves", "tests.test_move", "tests.test_mine"]
    assert uc.drop_left_out(failed, left) == ["tests.test_mine"]
    assert uc.collection_error_of("tests.test_move", left) and not uc.collection_error_of("tests.test_mine", left)
    assert not uc.collection_error_of("tests/test_move.py::t", left)


def test_a_test_command_is_cut_at_its_top_level_and_only():
    assert uc.split_and("(cd server && uv run pytest) && (cd web && npm test)") == ["(cd server && uv run pytest)", "(cd web && npm test)"]
    assert uc.split_and("echo 'a && b' && true") == ["echo 'a && b'", "true"]
    assert uc.split_and("a || b") is None and uc.split_and("a; b") is None


def test_every_segment_runs_even_when_the_first_is_red(tmp_path):
    first = "printf 'FAILED tests/test_other.py::test_x - boom\n'; exit 1"
    ok, ids = asyncio.run(uc.run_segments(f"({first}) && echo second > ran.txt", tmp_path, dict(os.environ), 30))
    assert ok and ids == ["tests/test_other.py::test_x"] and (tmp_path / "ran.txt").is_file()
    ok, ids = asyncio.run(uc.run_segments("exit 1 && true", tmp_path, dict(os.environ), 30))
    assert not ok and ids == []  # a red segment that names no test is the ticket's


def test_a_chain_inside_one_subshell_is_chained_and_runs_every_command(tmp_path):
    assert uc.chained("(cd web && npm test && npm run e2e)")
    assert not uc.chained("(cd web && npm test)") and not uc.chained("( cd web && npm test )")
    cmd = "(printf 'FAILED tests/test_other.py::test_x\\n'; exit 1) && echo b > ran.txt"
    inner = "(cd . && (printf 'FAILED tests/test_other.py::test_x\\n'; exit 1) && echo b > ran.txt)"
    ok, ids = asyncio.run(uc.run_segments(inner, tmp_path, dict(os.environ), 30))
    assert ok and ids == ["tests/test_other.py::test_x"] and (tmp_path / "ran.txt").is_file()
    assert uc.chained(cmd)


def test_a_cd_segment_carries_on_to_the_later_ones(tmp_path):
    (tmp_path / "sub").mkdir()
    ok, ids = asyncio.run(uc.run_segments("cd sub && (pwd > where.txt; printf 'FAILED tests/test_other.py::test_x\n'; exit 1)",
                                          tmp_path, dict(os.environ), 30))
    assert ok and ids == ["tests/test_other.py::test_x"]
    assert (tmp_path / "sub" / "where.txt").is_file() and not (tmp_path / "where.txt").exists()


def test_replacing_a_text_keeps_comments_and_everything_else():
    text = GOOD.replace("text: A note can be moved\n", "text: A note can be moved   # keep this\n")
    out = uc.replace_text(text, "C1", "A note moves to a folder")
    assert out.replace('"A note moves to a folder"', "A note can be moved") == text
    assert "# keep this" in out and uc.parse(out).promises[0].text == "A note moves to a folder"
    with pytest.raises(uc.ContractError):
        uc.replace_text(text, "C9", "x")
