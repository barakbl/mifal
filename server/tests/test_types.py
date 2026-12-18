from __future__ import annotations

import pytest

from mifal import home as home_mod
from mifal.schemas import CreateWorkflowTypeRequest, UpdateWorkflowTypeRequest


@pytest.fixture(autouse=True)
def _tmp_home(tmp_path, monkeypatch):
    """Never touch the real ~/.mifal, even when run without conftest."""
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "mifal-home-guard"))
    yield
    home_mod.dispose_home_engines()


@pytest.fixture
def home():
    return home_mod.open_home()


def test_builtins_are_seeded_idempotently(home):
    types = home_mod.list_types(home)
    assert [(t.id, t.icon, t.color, t.builtin, t.has_template) for t in types] == [
        ("dev", "code", "blue", True, True), ("input", "gauge", "amber", True, True),
        ("research", "search", "violet", True, True), ("release", "rocket", "green", True, True),
        ("design", "palette", "pink", True, True), ("net", "shield", "teal", True, True),
        ("publish", "globe", "slate", True, True),
    ]
    home_mod.dispose_home_engines()
    assert len(home_mod.list_types(home_mod.open_home())) == 7


def test_create_slugs_name_and_has_no_template(home):
    t = home_mod.create_type(home, CreateWorkflowTypeRequest(name="Bug Triage!", icon="bug", color="red"))
    assert (t.id, t.builtin, t.has_template) == ("bug-triage", False, False)
    explicit = home_mod.create_type(home, CreateWorkflowTypeRequest(id="ops", name="Ops", icon="wrench", color="teal"))
    assert explicit.id == "ops"
    assert [x.id for x in home_mod.list_types(home)] == ["dev", "input", "research", "release", "design", "net", "publish", "bug-triage", "ops"]
    with pytest.raises(home_mod.TypeExists):
        home_mod.create_type(home, CreateWorkflowTypeRequest(name="Ops", icon="bug", color="red"))


def test_update_and_builtin_edit_keeps_it_across_restart(home):
    t = home_mod.update_type(home, "dev", UpdateWorkflowTypeRequest(name="Coding", color="green"))
    assert (t.name, t.color, t.icon, t.builtin) == ("Coding", "green", "code", True)
    home_mod.dispose_home_engines()
    assert home_mod.get_type(home_mod.open_home(), "dev").name == "Coding"  # seeding never overwrites
    with pytest.raises(home_mod.TypeNotFound):
        home_mod.update_type(home, "nope", UpdateWorkflowTypeRequest(name="x"))


def test_delete_custom_but_never_builtin(home):
    home_mod.create_type(home, CreateWorkflowTypeRequest(name="Temp", icon="zap", color="pink"))
    home_mod.delete_type(home, "temp")
    with pytest.raises(home_mod.TypeNotFound):
        home_mod.get_type(home, "temp")
    for builtin in ("dev", "input"):
        with pytest.raises(home_mod.TypeBuiltin):
            home_mod.delete_type(home, builtin)
    with pytest.raises(home_mod.TypeNotFound):
        home_mod.delete_type(home, "temp")
