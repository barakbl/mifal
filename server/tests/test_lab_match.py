"""The Lab's main measure `file_match` (#1388): how well a plan names the files the merged change touched."""

from __future__ import annotations

import pytest

from mifal.lab_match import clean_path, file_match, merged_files, planned_files


def score(plan, merged, renames=(), universe=(), prefixes=()):
    return file_match(plan, merged, renames, universe, prefixes)


def test_equal_lists_score_one():
    m = score(["server/a.py", "web/b.ts"], ["server/a.py", "web/b.ts"])
    assert (m.file_match, m.recall, m.precision) == (1.0, 1.0, 1.0)


def test_lists_with_no_overlap_score_zero():
    m = score(["server/a.py"], ["server/b.py"])
    assert (m.file_match, m.recall, m.precision) == (0.0, 0.0, 0.0)


def test_a_plan_without_files_scores_zero():
    assert score([], ["server/a.py"]).file_match == 0.0
    assert score(None or [], ["server/a.py"]).precision == 0.0


def test_a_plan_with_only_test_and_doc_files_has_no_code_files_and_scores_zero():
    m = score(["docs/lab.md", "server/tests/test_a.py", "uv.lock"], ["server/a.py"])
    assert m.planned == () and m.file_match == 0.0


def test_the_formula_is_two_times_the_overlap_over_both_sizes():
    m = score(["server/a.py", "server/b.py", "server/c.py"], ["server/a.py", "server/d.py"])
    assert m.file_match == pytest.approx(2 * 1 / (3 + 2))
    assert m.recall == pytest.approx(1 / 2) and m.precision == pytest.approx(1 / 3)


def test_a_renamed_file_counts_as_the_old_path_and_as_the_new_one():
    renames = [("server/new.py", "server/old.py")]
    both = score(["server/old.py", "server/new.py"], ["server/new.py"], renames)
    assert both.merged == ("server/new.py", "server/old.py") and both.file_match == 1.0
    old_only = score(["server/old.py"], ["server/new.py"], renames)
    assert old_only.file_match == pytest.approx(2 * 1 / (1 + 2))  # the plan named one of the two paths
    new_only = score(["server/new.py"], ["server/new.py"], renames)
    assert new_only.file_match == pytest.approx(2 * 1 / (1 + 2))


def test_the_old_path_of_a_rename_that_is_not_code_is_not_counted():
    assert merged_files(["server/new.py"], [("server/new.py", "docs/old.md")]) == ["server/new.py"]


def test_test_and_doc_files_of_the_merged_change_do_not_count():
    m = score(["server/a.py"], ["server/a.py", "server/tests/test_a.py", "docs/a.md"])
    assert m.merged == ("server/a.py",) and m.file_match == 1.0


def test_a_copy_prefix_and_dot_slash_are_removed():
    prefix = "/tmp/mifal-lab-x/repo"
    assert clean_path(f"{prefix}/server/a.py", [prefix]) == "server/a.py"
    assert clean_path("./server/a.py") == "server/a.py"
    assert score([f"{prefix}/server/a.py", "./server/a.py"], ["server/a.py"], prefixes=[prefix]).planned == ("server/a.py",)


def test_a_directory_entry_expands_to_the_code_files_it_covers():
    universe = ["server/src/a.py", "server/src/b.py", "server/src/tests/test_a.py", "web/c.ts"]
    m = score(["server/src/"], ["server/src/a.py"], universe=universe)
    assert m.planned == ("server/src/a.py", "server/src/b.py")
    assert m.file_match == pytest.approx(2 * 1 / (2 + 1))  # a broad entry costs precision
    assert score(["server/src"], ["server/src/a.py"], universe=universe).planned == m.planned  # without the slash too


def test_a_glob_entry_expands_and_a_file_of_the_merged_change_is_in_the_universe():
    m = score(["web/**/*.ts"], ["web/src/new.ts"], universe=["web/old.ts", "server/a.py"])
    assert m.planned == ("web/old.ts", "web/src/new.ts")


def test_entries_repeated_are_counted_once_and_non_strings_are_ignored():
    assert planned_files(["server/a.py", "server/a.py", None, 3]) == ["server/a.py"]  # type: ignore[list-item]
