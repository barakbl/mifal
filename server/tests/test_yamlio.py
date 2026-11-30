"""`mifal.yamlio`: the C loader/dumper must behave exactly like the pure-Python ones (types, key order, style)."""

from __future__ import annotations

import datetime

import pytest
import yaml

from mifal import brain, yamlio
from mifal.config import load_project
from mifal.initialize import seed_repo
from mifal.workflows import _dump as dump_graph_data

SAMPLES = [
    {"b": 1, "a": [1, 2.5, None, True, "yes", "y", "no", "2024-01-02"], "c": {"z": "x: y", "d": "é ünï"}},
    {"text": "multi\nline\n", "long": "word " * 60, "empty": "", "list": [], "map": {}},
]


@pytest.mark.parametrize("data", SAMPLES)
@pytest.mark.parametrize("kw", [{}, {"allow_unicode": True}, {"allow_unicode": True, "width": 100},
                                {"sort_keys": True}])
def test_dump_is_byte_identical_to_safe_dump(data: dict, kw: dict) -> None:
    kw_ref = {"sort_keys": False, **kw}
    assert yamlio.dump(data, **kw) == yaml.safe_dump(data, **kw_ref)


def test_seed_files_and_front_matter_dump_identically(tmp_path) -> None:
    project = load_project(tmp_path / "proj")
    seed_repo(project)
    config = {"project": {"name": "demo", "tags": ["a", "b"]}, "runtime": {"max_concurrent": 2, "x": None}}
    assert yamlio.dump(config, allow_unicode=True) == yaml.safe_dump(config, sort_keys=False, allow_unicode=True)
    for f in sorted((project.mifal_dir / "workflows").rglob("*.yaml")):
        data = yaml.safe_load(f.read_text())
        assert dump_graph_data(data) == yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
    note = brain.make_note({"type": "gotcha", "repos": ["a/b"], "sources": []}, "# T\n\nbody")
    fm = note.split("---\n")[1]
    assert yamlio.dump(yaml.safe_load(fm), allow_unicode=True) == fm


def test_load_returns_the_same_types() -> None:
    text = "a: 1\nb: 1.5\nc: yes\nd: y\ne: null\nf: 2024-01-02\ng: '007'\nh: [1, two]\n"
    got = yamlio.load(text)
    assert got == yaml.safe_load(text)
    assert got["c"] is True and got["d"] == "y" and got["e"] is None
    assert got["f"] == datetime.date(2024, 1, 2) and got["g"] == "007"
    assert yamlio.load("") is None


def test_malformed_yaml_raises_yaml_error() -> None:
    for bad in ("a: [1, 2", "a: b: c", "\tx: 1", "- a\nb: 1"):
        with pytest.raises(yamlio.YAMLError):
            yamlio.load(bad)
        with pytest.raises(yaml.YAMLError):
            yamlio.load(bad)


def test_python_fallback_without_libyaml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(yamlio, "Loader", yaml.SafeLoader)
    monkeypatch.setattr(yamlio, "Dumper", yaml.SafeDumper)
    assert yamlio.load("a: [1, 2]") == {"a": [1, 2]}
    assert yamlio.dump({"b": 1, "a": 2}) == "b: 1\na: 2\n"
    with pytest.raises(yaml.YAMLError):
        yamlio.load("a: [1")
