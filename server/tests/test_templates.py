from __future__ import annotations

from sqlmodel import Session

from mifal import graph as graph_mod
from mifal.checks import scan_checks
from mifal.config import load_project
from mifal.db import create_tables, make_engine
from mifal.initialize import seed_repo
from mifal.templates import has_template, load_template, template_ids


def test_template_ids_and_loading():
    assert template_ids() == ["design", "dev", "input", "net", "publish", "release", "research"]
    assert has_template("dev") and not has_template("custom")
    assert load_template("custom", {}) is None
    dev = load_template("dev", {"run-tests.sh": 11, "lint.sh": 12})
    assert [n.type for n in dev.nodes].count("check") == 6
    # `check:` is the fallback script, `check_kind` wins at step time (phase 6)
    assert {n.check_id for n in dev.nodes if n.type == "check"} == {11, 12, None}
    assert [n.check_kind for n in dev.nodes if n.type == "check"] == ["net_first", "test", "contract", "net", "lint", "typecheck"]
    assert [n.type for n in load_template("input", {}).nodes] == ["start", "agent", "end"]
    release = load_template("release", {"release.sh": 7})
    assert [n.type for n in release.nodes] == ["start", "agent", "check", "end"]
    assert [n.check_id for n in release.nodes if n.type == "check"] == [7]


def test_templates_pass_activation_validation(tmp_path):
    project = load_project(tmp_path / "p")
    seed_repo(project)
    engine = make_engine(project.db_path)
    create_tables(engine)
    try:
        with Session(engine) as s:
            ids = {c.path: c.id for c in scan_checks(project, s) if c.id}
        for type_id in template_ids():
            issues = graph_mod.validate_for_activation(project, engine, load_template(type_id, ids))
            assert [i for i in issues if i.severity == "error"] == [], type_id
    finally:
        engine.dispose()
