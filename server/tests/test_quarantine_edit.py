import ast

import pytest

from mifal import quarantine_edit as qe

SRC = '''"""docs"""
from __future__ import annotations

import os


def test_a():
    assert os


class TestK:
    @staticmethod
    def helper():
        pass

    def test_m(self):
        assert 1
'''


def test_marks_a_module_level_test_and_adds_the_import():
    out = qe.add_marker(SRC, "tests/test_x.py::test_a")
    ast.parse(out)
    assert "@pytest.mark.quarantine\ndef test_a" in out
    assert out.index("from __future__") < out.index("import pytest") < out.index("import os")


def test_marks_a_method_with_its_indent_and_a_param_id():
    out = qe.add_marker(SRC, "tests/test_x.py::TestK::test_m[p-1]")
    ast.parse(out)
    assert "    @pytest.mark.quarantine\n    def test_m" in out


def test_already_marked_or_unknown_is_none():
    out = qe.add_marker(SRC, "tests/test_x.py::test_a")
    assert qe.add_marker(out, "tests/test_x.py::test_a") is None
    assert qe.add_marker(SRC, "tests/test_x.py::test_missing") is None


def test_keeps_an_existing_pytest_import_and_decorators():
    src = "import pytest\n\n\n@pytest.mark.slow\ndef test_a():\n    pass\n"
    out = qe.add_marker(src, "t.py::test_a")
    assert out.count("import pytest") == 1
    assert "@pytest.mark.slow\n@pytest.mark.quarantine\ndef test_a" in out


def test_split_id_rejects_a_non_node_id():
    with pytest.raises(ValueError):
        qe.split_id("src/a.test.ts > does it")
    assert qe.split_id("a.py::C::t[x]") == ("a.py", ["C"], "t")
