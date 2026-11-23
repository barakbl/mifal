"""`POST /brain/update` ("Run librarian") spends no agent run when there is nothing to do, and says why."""

from __future__ import annotations

from api_helpers import R
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)


def test_run_librarian_with_nothing_to_do_returns_the_reason(live: TestClient) -> None:  # noqa: F811
    res = live.post(f"{R}/brain/update")
    assert res.status_code == 202
    body = res.json()
    assert body["started"] is False and body["reason"].startswith("Nothing new")
