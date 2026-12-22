"""Guard for the `mifal.db` package: one module per feature, `__init__` only re-exports, every table in a database."""

import importlib
import pkgutil
from pathlib import Path

from sqlmodel import SQLModel

import mifal.db as db
from test_schemas_package import _one_import_per_line

PKG_DIR = Path(db.__file__).parent


def _defined() -> dict[str, str]:
    """Class name -> module, for every table class of the package."""
    out: dict[str, str] = {}
    for info in pkgutil.iter_modules([str(PKG_DIR)]):
        module = importlib.import_module(f"mifal.db.{info.name}")
        for name, value in vars(module).items():
            if isinstance(value, type) and issubclass(value, SQLModel) and value.__module__ == module.__name__:
                assert name not in out, f"{name} is defined in {out[name]} and {info.name}"
                out[name] = info.name
    return out


def test_init_holds_one_whole_import_per_name_and_both_sides_are_kept() -> None:
    _one_import_per_line((PKG_DIR / "__init__.py").read_text())
    assert "server/src/mifal/db/__init__.py merge=union" in (PKG_DIR.parents[3] / ".gitattributes").read_text().splitlines()


def test_every_table_is_exported_and_belongs_to_a_database() -> None:
    """A table that is in no list is never created: the first query fails with "no such table"."""
    repo, home = {t.name for t in db.REPO_TABLES}, {t.name for t in db.HOME_TABLES}
    for name, module in _defined().items():
        assert getattr(db, name, None) is getattr(importlib.import_module(f"mifal.db.{module}"), name), f"{name} is not exported"
        assert getattr(db, name).__tablename__ in repo | home, f"add the module {module} to REPO_TABLES or HOME_TABLES (engine.py)"
    assert repo & home == {"settings"}
    assert len(repo) == len(db.REPO_TABLES) and len(home) == len(db.HOME_TABLES)
