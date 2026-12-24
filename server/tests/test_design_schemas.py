"""Feature design 4/8: the repo's types the fake data is shaped by (design_schemas.py)."""

from __future__ import annotations

import pytest

from pathlib import Path

from mifal import design_schemas as dsx

PY = '''
from sqlmodel import SQLModel, Field

class Invoice(SQLModel, table=True):
    id: int = Field(primary_key=True)
    customer_name: str
    total_cents: int
    status: str = "open"
    due_date: str | None = None

class Unrelated(SQLModel):
    flavour: str

class Helper:
    pass
'''
TS = '''
export interface Customer {
  id: string
  email?: string
  invoices: Invoice[]
}
export type Invoice = {
  id: string
  total: number
}
'''
SQL = "CREATE TABLE IF NOT EXISTS payments (\n  id INTEGER PRIMARY KEY,\n  invoice_id INTEGER,\n  paid_at TEXT\n);\n"


def repo(root: Path) -> Path:
    (root / "server/models").mkdir(parents=True)
    (root / "server/models/billing.py").write_text(PY)
    (root / "web/src/types").mkdir(parents=True)
    (root / "web/src/types/customer.ts").write_text(TS)
    (root / "db").mkdir()
    (root / "db/schema.sql").write_text(SQL)
    return root


def test_relevant_types_are_found_by_the_data_section_with_real_field_names(tmp_path):
    ctx = dsx.collect_schemas(repo(tmp_path), "invoices with the customer name, total and status; payments")
    assert {"Invoice", "Customer", "payments"} <= set(ctx.names)
    assert "Unrelated" not in ctx.names and "Helper" not in ctx.names
    for field in ("customer_name", "total_cents", "due_date", "email?", "paid_at"):
        assert field in ctx.text
    assert ctx.names[0] in ("Invoice", "Customer")  # names that match the section come first
    assert "server/models/billing.py" in ctx.files and "db/schema.sql" in ctx.files


def test_nothing_matching_gives_an_empty_context(tmp_path):
    repo(tmp_path)
    assert dsx.collect_schemas(tmp_path, "weather forecasts").text == ""
    assert dsx.collect_schemas(tmp_path, "").text == ""


def test_the_size_is_capped(tmp_path):
    (tmp_path / "models").mkdir()
    body = "".join(f"class Invoice{i}(BaseModel):\n" + "".join(f"    field_{j}: str\n" for j in range(60)) + "\n" for i in range(30))
    (tmp_path / "models/many.py").write_text(body)
    ctx = dsx.collect_schemas(tmp_path, "invoice")
    assert len(ctx.names) <= dsx.MAX_DEFS and len(ctx.text.encode()) <= dsx.MAX_TOTAL_BYTES + 2000 and ctx.truncated
    assert max(len(block.splitlines()) for block in ctx.text.split("### ")) <= dsx.MAX_DEF_LINES + 4


def test_env_files_databases_tests_and_dependencies_are_never_read(tmp_path):
    repo(tmp_path)
    (tmp_path / ".env").write_text("class Invoice(BaseModel):\n    api_key: str\n")
    (tmp_path / "models").mkdir()
    (tmp_path / "models/invoice.db").write_bytes(b"CREATE TABLE invoices (secret TEXT);")
    (tmp_path / "node_modules/x/types").mkdir(parents=True)
    (tmp_path / "node_modules/x/types/a.d.ts").write_text("export interface InvoiceLeak { leak: string }")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/models.py").write_text("class InvoiceFixture(BaseModel):\n    fixture_only: str\n")
    text = dsx.collect_schemas(tmp_path, "invoices").text
    for leaked in ("api_key", "secret", "leak", "fixture_only"):
        assert leaked not in text


def test_the_repo_walk_is_done_once_per_ttl(tmp_path, monkeypatch):
    now = [5.0]
    monkeypatch.setattr(dsx, "_clock", lambda: now[0])
    walks = []
    real = dsx._scan_defs
    monkeypatch.setattr(dsx, "_scan_defs", lambda root: walks.append(root) or real(root))
    root = repo(tmp_path)
    first = dsx.collect_schemas(root, "invoices with the customer name")
    assert dsx.collect_schemas(root, "payments").files is not None and len(walks) == 1
    assert first.text
    now[0] += dsx._DEFS_TTL_S + 1
    dsx.collect_schemas(root, "invoices")
    assert len(walks) == 2


def test_a_pin_and_a_chat_element_may_name_the_foldable_iphone_sizes():
    """#1377: the focus view offers four sizes; a change made at one keeps it."""
    from pydantic import ValidationError

    from mifal.schemas import AddPinRequest, ChatElement

    for viewport in ("", "360", "iphone-closed", "iphone-open", "desktop"):
        assert AddPinRequest(selector="#a", viewport=viewport).viewport == viewport
    for viewport in ("360", "iphone-closed", "iphone-open", "desktop"):
        assert ChatElement(selector="#a", viewport=viewport).viewport == viewport
    with pytest.raises(ValidationError):
        AddPinRequest(selector="#a", viewport="ipad")
