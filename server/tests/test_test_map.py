"""The test map (scripts/test_map.py) and its replay (scripts/test_map_replay.py), docs/ci.md "Test map".
The coverage data is built by hand in tmp_path; nothing runs the suite or touches ~/.mifal."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

from coverage import CoverageData

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 1, 3, 0, 0, tzinfo=timezone.utc)


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


test_map = load_script("test_map")
replay = load_script("test_map_replay")

TESTS = ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"]


def make_data(path: Path, runs: list[tuple[str, str, list[int]]]) -> str:
    """`runs`: (context, source file, lines)."""
    data = CoverageData(basename=str(path))
    for ctx, src, lines in runs:
        data.set_context(ctx)
        data.add_lines({src: lines})
    data.write()
    return str(path)


def build(paths: list[str], tests=TESTS):
    return test_map.build(paths, tests, "abc123", "server/", NOW)


def test_import_only_lines_are_in_no_list(tmp_path):
    data = make_data(tmp_path / "cov", [
        ("", "src/mifal/imported.py", [1, 2, 3]),  # module code at import: no test context
        ("tests/test_a.py::t1|run", "src/mifal/called.py", [10]),
    ])
    tmap = build([data])
    assert tmap["tests"]["server/tests/test_a.py"] == ["server/src/mifal/called.py"]
    assert all("imported.py" not in v for v in tmap["tests"].values())


def test_setup_call_and_teardown_all_count(tmp_path):
    data = make_data(tmp_path / "cov", [
        ("tests/test_a.py::t1|setup", "src/mifal/s.py", [1]),
        ("tests/test_a.py::TestK::t1|run", "src/mifal/r.py", [1]),
        ("tests/test_a.py::t1|teardown", "src/mifal/t.py", [1]),
    ])
    tmap = build([data])
    assert tmap["tests"]["server/tests/test_a.py"] == [
        "server/src/mifal/r.py", "server/src/mifal/s.py", "server/src/mifal/t.py"]


def test_shards_combine_to_the_map_of_one_file(tmp_path):
    runs_a = [("tests/test_a.py::t1|run", "src/mifal/x.py", [1, 2])]
    runs_b = [("tests/test_b.py::t1|run", "src/mifal/y.py", [3]), ("tests/test_a.py::t2|run", "src/mifal/x.py", [5])]
    one = make_data(tmp_path / "one", runs_a + runs_b)
    s1 = make_data(tmp_path / "s1", runs_a)
    s2 = make_data(tmp_path / "s2", runs_b)
    assert build([s1, s2])["tests"] == build([one])["tests"]
    assert Path(s1).exists() and Path(s2).exists()  # the inputs stay


def test_a_test_file_with_no_lines_gets_an_empty_list_and_paths_are_prefixed_and_sorted(tmp_path):
    data = make_data(tmp_path / "cov", [
        ("tests/test_b.py::t|run", "src/mifal/z.py", [1]),
        ("tests/test_b.py::t|run", "src/mifal/a.py", [1]),
        ("tests/test_b.py::t|run", "other/not_mifal.py", [1]),  # outside src/mifal
    ])
    tmap = build([data])
    assert list(tmap["tests"]) == ["server/tests/test_a.py", "server/tests/test_b.py", "server/tests/test_c.py"]
    assert tmap["tests"]["server/tests/test_a.py"] == []
    assert tmap["tests"]["server/tests/test_b.py"] == ["server/src/mifal/a.py", "server/src/mifal/z.py"]
    assert tmap["commit"] == "abc123" and tmap["generated_at"] == "2026-12-01T03:00:00Z" and tmap["version"] == 1


def test_cli_writes_the_map_and_compare_ignores_commit_and_time(tmp_path, capsys):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    for n in ("test_a.py", "test_b.py", "helper.py"):
        (tests_dir / n).write_text("")
    data = make_data(tmp_path / "cov", [("tests/test_a.py::t|run", "src/mifal/x.py", [1])])
    out1, out2 = tmp_path / "m1.json", tmp_path / "m2.json"
    base = ["--data", data, "--tests-dir", str(tests_dir), "--root-prefix", "server/"]
    assert test_map.main([*base, "--commit", "one", "--out", str(out1)]) == 0
    assert test_map.main([*base, "--commit", "two", "--out", str(out2)]) == 0
    m1 = json.loads(out1.read_text())
    assert sorted(m1["tests"]) == ["server/tests/test_a.py", "server/tests/test_b.py"]  # helper.py is no test file
    assert test_map.main(["--compare", str(out1), str(out2)]) == 0
    m2 = json.loads(out2.read_text())
    m2["tests"]["server/tests/test_b.py"] = ["server/src/mifal/x.py"]
    out2.write_text(json.dumps(m2))
    assert test_map.main(["--compare", str(out1), str(out2)]) == 1
    assert "test_b.py" in capsys.readouterr().out


def test_cli_missing_data_file_is_an_error(tmp_path):
    assert test_map.main(["--data", str(tmp_path / "nope"), "--tests-dir", str(tmp_path), "--out", str(tmp_path / "o")]) == 2


# --- replay -----------------------------------------------------------------------------------------------------

JUNIT = """<testsuites><testsuite>
<testcase classname="tests.test_a" name="t1" time="6"/>
<testcase classname="tests.test_a.TestK" name="t2" time="4"/>
<testcase classname="tests.test_b" name="t1" time="10"/>
<testcase classname="tests.test_c" name="t1" time="80"/>
</testsuite></testsuites>"""
MAP = {"tests": {
    "server/tests/test_a.py": ["server/src/mifal/x.py", "server/src/mifal/app.py"],
    "server/tests/test_b.py": ["server/src/mifal/y.py", "server/src/mifal/app.py"],
    "server/tests/test_c.py": ["server/src/mifal/app.py"],
}}
ALL = set(MAP["tests"])


def test_replay_times_are_summed_per_test_file(tmp_path):
    xml = tmp_path / "junit.xml"
    xml.write_text(JUNIT)
    assert replay.test_times(str(xml)) == {"server/tests/test_a.py": 10.0, "server/tests/test_b.py": 10.0,
                                           "server/tests/test_c.py": 80.0}


def test_replay_selection_rules():
    sel = lambda *c: replay.select_by_map(MAP["tests"], list(c), ALL)  # noqa: E731
    assert sel("server/src/mifal/x.py") == {"server/tests/test_a.py"}
    assert sel("server/src/mifal/x.py", "server/tests/test_b.py") == {"server/tests/test_a.py", "server/tests/test_b.py"}
    assert sel("server/tests/conftest.py") == ALL
    assert sel("server/tests/api_helpers.py") == ALL
    assert sel("server/src/mifal/brand_new.py") == ALL  # not in the map: unknown
    assert sel("web/src/App.tsx", "docs/ci.md") == set()


def test_replay_median_and_table(tmp_path):
    xml = tmp_path / "junit.xml"
    xml.write_text(JUNIT)
    times = replay.test_times(str(xml))
    prs = [
        {"number": 1, "files": [{"path": "server/src/mifal/x.py"}]},  # a: 10 of 100 s
        {"number": 2, "files": [{"path": "server/src/mifal/app.py"}]},  # everything
        {"number": 3, "files": [{"path": "server/src/mifal/y.py"}]},  # b: 10 of 100 s
    ]
    rows = replay.replay(prs, MAP, times, imports=lambda changed: ALL)
    assert [round(r["map"][1]) for r in rows] == [10, 100, 10]
    assert [round(r["map"][0]) for r in rows] == [33, 100, 33]
    table = replay.render(rows)
    assert "| #2 | 1 | 100 | 100 | 100 | 100 |" in table
    assert "| **median** | | **33** | **10** | **100** | **100** |" in table


def test_replay_without_junit_weighs_every_file_the_same():
    prs = [{"number": 1, "files": ["server/src/mifal/x.py"]}]
    rows = replay.replay(prs, MAP, {}, imports=lambda changed: ALL)
    assert round(rows[0]["map"][1]) == 33


def test_replay_cli_prints_the_table(tmp_path, capsys):
    (tmp_path / "map.json").write_text(json.dumps({"commit": "abcdef1234567", **MAP}))
    (tmp_path / "prs.json").write_text(json.dumps([{"number": 7, "files": [{"path": "web/src/App.tsx"}]}]))
    assert replay.main(["--map", str(tmp_path / "map.json"), "--prs", str(tmp_path / "prs.json")]) == 0
    out = capsys.readouterr().out
    assert "| #7 | 1 | 0 | 0 |" in out and "count each test file the same" in out
    assert "selects every test, so those rows read 100%" in out
