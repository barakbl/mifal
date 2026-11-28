"""The follow-up backfill's cost shows in the dashboard's spend (#155)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from engine_stubs import Harness

from mifal import dashboard
from mifal.runtime import follow_up_backfill as bf
from mifal.settings import set_setting


def test_backfill_spend_is_counted_by_the_dashboard(tmp_path):
    h = Harness(tmp_path)
    now = datetime.now(timezone.utc)
    set_setting(h.engine, bf.SETTING_KEY, {"done": True, "runs": [
        {"at": now.isoformat(), "cost_usd": 0.5, "batch": 20, "tokens": {"input": 10, "output": 5, "cache_read": 2, "cache_write": 1}},
        {"at": (now - timedelta(days=30)).isoformat(), "cost_usd": 9.0, "batch": 20, "tokens": {}},
    ]})
    ctx = SimpleNamespace(id="r", engine=h.engine)
    q = dashboard.DashQuery(from_=now - timedelta(days=1), to=now + timedelta(minutes=1), tz=ZoneInfo("UTC"), tz_name="UTC")
    spend = dashboard._backfill_rows([ctx], q, q.from_)
    assert len(spend) == 1
    kpi = dashboard._kpi_window(q.from_, q.to, [], [], {}, [], spend)
    assert kpi.cost_usd == 0.5 and kpi.tokens.input == 10 and kpi.tokens.output == 5
    q.workflows = ["default"]  # a workflow filter drops spend that belongs to no workflow
    assert dashboard._backfill_rows([ctx], q, q.from_) == []
