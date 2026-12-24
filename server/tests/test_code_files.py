"""One rule for "what is a code file" and for the size of a change (#1387): the dashboard's Planner comparison and the Lab's
bench share it."""

from __future__ import annotations

import pytest

from mifal import dashboard_planner
from mifal.code_files import is_code_file, size_key


@pytest.mark.parametrize("path", ["server/src/mifal/lab.py", "web/src/App.tsx", "scripts/build.sh"])
def test_source_files_are_code(path):
    assert is_code_file(path)


@pytest.mark.parametrize("path", ["server/tests/test_lab.py", "docs/lab.md", "README.md", "web/package-lock.json", "uv.lock"])
def test_tests_docs_and_lock_files_are_not_code(path):
    assert not is_code_file(path)


@pytest.mark.parametrize("count,key", [(0, None), (1, "1-3"), (3, "1-3"), (4, "4-8"), (8, "4-8"), (9, "9+"), (40, "9+")])
def test_size_edges(count, key):
    assert size_key(count) == key


def test_the_dashboard_uses_the_same_rule():
    assert dashboard_planner.SIZES is not None and dashboard_planner.is_code_file is is_code_file
