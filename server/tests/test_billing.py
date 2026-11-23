from __future__ import annotations

import asyncio

import pytest
from runner_helpers import agent_request

from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.agent_sdk import billing_from_key_source
from mifal.runtime.executor import _merge_results, _pick_billing
from mifal.runtime.ports import AgentResult
from mifal.schemas import RunRecord


@pytest.mark.parametrize("src,expected", [
    ("none", "subscription"), ("ANTHROPIC_API_KEY", "api"), ("apiKeyHelper", "api"),
    ("/login managed key", "api"), ("", None), (None, None), (5, None),
])
def test_billing_from_key_source(src, expected) -> None:
    assert billing_from_key_source(src) == expected


def test_pick_billing_subscription_wins_and_none_never_overwrites() -> None:
    assert _pick_billing(None, None) is None
    assert _pick_billing("api", None) == "api"
    assert _pick_billing(None, "api") == "api"
    assert _pick_billing("subscription", "api") == "subscription"
    assert _pick_billing("api", "subscription") == "subscription"


def test_merge_results_carries_billing() -> None:
    a = AgentResult(status="error", billing="subscription")
    b = AgentResult(status="ok")
    assert _merge_results(a, b).billing == "subscription"
    assert _merge_results(b, AgentResult(status="ok", billing="api")).billing == "api"


def test_record_without_billing_loads() -> None:
    assert "billing" in RunRecord.model_fields
    assert RunRecord.model_fields["billing"].default is None


def test_fake_runner_billing(tmp_path) -> None:
    runner = FakeAgentRunner()
    res = asyncio.run(runner.run(agent_request(tmp_path), lambda _e: None))
    assert res.billing == "api"
