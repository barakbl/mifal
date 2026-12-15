"""The duplicate-definition guard of the merge stage (#929): pure text in, names out."""

from __future__ import annotations

from mifal.dup_guard import find_duplicates


def test_a_python_function_defined_twice_at_module_level_is_found():
    text = "def a():\n    pass\n\n\ndef b():\n    pass\n\n\ndef a():\n    pass\n"
    assert find_duplicates({"x.py": text}) == ["x.py: definition `a` appears twice"]


def test_the_same_method_name_in_two_classes_is_fine_but_twice_in_one_class_is_not():
    ok = "class A:\n    def run(self): ...\n\n\nclass B:\n    def run(self): ...\n"
    bad = "class A:\n    def run(self): ...\n    def run(self): ...\n"
    assert find_duplicates({"x.py": ok}) == []
    assert find_duplicates({"x.py": bad}) == ["x.py: definition `run` appears twice"]


def test_python_overloads_setters_and_nested_functions_are_not_duplicates():
    text = (
        "from typing import overload\n\n\n@overload\ndef f(a: int) -> int: ...\n@overload\ndef f(a: str) -> str: ...\n"
        "def f(a): return a\n\n\nclass P:\n    @property\n    def v(self): return 1\n    @v.setter\n    def v(self, x): ...\n\n\n"
        "def outer():\n    def inner(): ...\n    def inner(): ...\n"
    )
    assert find_duplicates({"x.py": text}) == []


def test_typescript_top_level_names_are_found_with_and_without_export():
    text = (
        "export type SelectedNote = { id: string }\n\nexport function useBrainNote() {\n  return 1\n}\n\n"
        "const OpenNote = 1\nfunction useBrainNote() {\n  return 2\n}\ntype SelectedNote = string\n"
    )
    found = find_duplicates({"web/a.tsx": text})
    assert sorted(found) == ["web/a.tsx: definition `SelectedNote` appears twice", "web/a.tsx: definition `useBrainNote` appears twice"]


def test_typescript_overload_signatures_inner_names_and_interface_merging_are_fine():
    text = (
        "function f(a: string): string;\nfunction f(a: number): number;\nfunction f(a: any) {\n  return a\n}\n\n"
        "interface I { a: 1 }\ninterface I { b: 2 }\n\nfunction g() {\n  const x = 1\n  const x2 = 2\n}\n"
        "function h() {\n  const x = 1\n}\n"
    )
    assert find_duplicates({"a.ts": text}) == []


def test_a_markdown_heading_twice_is_found_but_not_inside_a_code_fence():
    text = "# T\n\n## Map side panel (issue #873)\n\ntext\n\n## Map side panel (issue #873)\n\n```\n# x\n# x\n```\n"
    assert find_duplicates({"docs/brain.md": text}) == ["docs/brain.md: heading `Map side panel (issue #873)` appears twice"]


def test_a_name_the_base_already_defined_twice_is_not_reported():
    text = "def a(): ...\ndef a(): ...\n"
    assert find_duplicates({"x.py": text}, {"x.py": text}) == []
    assert find_duplicates({"x.py": text}, {"x.py": "def a(): ...\n"}) == ["x.py: definition `a` appears twice"]


def test_other_file_types_are_not_read():
    assert find_duplicates({"a.json": "def a\ndef a\n", "b.txt": "# x\n# x\n"}) == []


def test_python_conditional_alternatives_are_not_duplicates():
    text = (
        "try:\n    import x\n    def f():\n        pass\nexcept ImportError:\n    def f():\n        pass\n"
        "if sys.version_info >= (3, 12):\n    def g():\n        pass\nelse:\n    def g():\n        pass\n"
    )
    assert find_duplicates({"a.py": text}) == []


def test_python_duplicate_inside_one_branch_is_reported():
    text = "if X:\n    def f():\n        pass\n    def f():\n        pass\n"
    assert find_duplicates({"a.py": text}) == ["a.py: definition `f` appears twice"]
