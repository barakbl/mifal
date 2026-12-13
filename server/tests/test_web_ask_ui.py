"""#713: the web access request as an attention item, its Telegram buttons, and the answer route."""

from __future__ import annotations

import pytest
from api_helpers import step
from test_attention import ago, ctx, issue, items, review_step, run  # noqa: F401  (ctx is a fixture)
from test_chat_notify import ALLOWED, env  # noqa: F401  (env is a fixture)

from mifal.runtime import web_requests as wr
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import StepReview


def _ask(ctx, rec, host="example.org", url="https://example.org/p", reason="check the price", source="hook"):  # noqa: F811
    wr.add_request(rec, host, url=url, tool="Bash", role="coder", step_id="01-coder", node_name="Coder", reason=reason, source=source)
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)


def _parked(ctx, number=5, host="example.org", url="https://example.org/p", reason="check the price"):  # noqa: F811
    issue(ctx, number, title="Add scraper")
    st = step(1, "n1", "Web access", "review", status="waiting", review=StepReview(kind="web_access", target="n0"))
    rec = run(ctx, number, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))
    _ask(ctx, rec, host, url, reason)
    return rec


def test_a_live_hold_is_an_attention_item_and_goes_when_answered(client, ctx):  # noqa: F811
    issue(ctx, 5, title="Add scraper")
    rec = run(ctx, 5, 1, "running")
    assert items(client, "web_access") == []
    _ask(ctx, rec)
    [item] = items(client, "web_access")
    assert item["action"] == "allow_host" and item["issue_number"] == 5 and "example.org" in item["summary"]
    assert item["link"] == "/r/test/runs/5/1"
    rec.web_requests[0].status = "allowed_run"
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)
    assert items(client, "web_access") == []


def test_a_new_host_is_a_new_item_and_a_parked_run_is_not_also_a_question(client, ctx):  # noqa: F811
    rec = _parked(ctx)
    [first] = items(client, "web_access")
    assert items(client, "question") == [] and items(client, "environment") == []
    _ask(ctx, rec, "other.org", "https://other.org/", "again")
    [second] = items(client, "web_access")
    assert second["id"] != first["id"] and "other.org" in second["summary"]


def test_telegram_shows_the_request_with_three_answers(env, ctx):  # noqa: F811
    _parked(ctx, reason="check how the page marks the price")
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "https://example.org/p" in msg["text"] and "coder / Coder" in msg["text"]
    assert "The agent says: “check how the page marks the price”" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["✅ Allow for this run", "📌 Always allow", "🚫 Deny"]
    assert all(len(b["callback_data"].encode()) <= 64 for b in env.buttons(msg))


def test_telegram_offers_the_suffix_for_a_host_with_a_subdomain(env, ctx):  # noqa: F811
    _parked(ctx, host="www.hot.net.il", url="https://www.hot.net.il/x")
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "📌 Always *.hot.net.il" in [b["text"] for b in env.buttons(msg)]


def test_telegram_buttons_answer_every_open_host(env, ctx):  # noqa: F811
    rec = _parked(ctx)
    _ask(ctx, rec, "other.org", "https://other.org/", "second")
    env.push()
    msg = env.fake.sent(ALLOWED)[-1]
    assert "other.org" in msg["text"] and "example.org" in msg["text"]
    assert "📌 Always *.org" not in " ".join(b["text"] for b in env.buttons(msg))  # two hosts: no suffix button
    reply = env.tap(env.data_of(msg, "Deny"))
    assert "Denied" in reply.text
    got = ctx.runtime.index.load("5", 1)
    review = got.steps[0].review
    assert sorted((c.host, c.choice) for c in review.web_choices) == [("example.org", "deny"), ("other.org", "deny")]
    assert got.status == "queued" and review.answered_at


def test_telegram_always_suffix_sends_the_pattern(env, ctx):  # noqa: F811
    _parked(ctx, host="www.hot.net.il", url="https://www.hot.net.il/x")
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "Always allowed" in env.tap(env.data_of(msg, "Always *.hot.net.il")).text
    [c] = ctx.runtime.index.load("5", 1).steps[0].review.web_choices
    assert (c.host, c.choice, c.pattern) == ("www.hot.net.il", "always", "*.hot.net.il")


@pytest.mark.parametrize("body, status, detail", [
    ({"answers": [{"host": "nope.org", "choice": "run"}]}, 422, "No open request for nope.org"),
    ({"answers": [{"host": "www.hot.net.il", "choice": "always", "pattern": "*.other.org"}]}, 422, "Pattern must be *. plus a suffix of the host"),
    ({"answers": []}, 422, None),
])
def test_route_refuses_bad_answers(client, ctx, body, status, detail):  # noqa: F811
    _parked(ctx, host="www.hot.net.il", url="https://www.hot.net.il/x")
    res = client.post("/api/repos/test/issues/5/web-access", json=body)
    assert res.status_code == status
    if detail:
        assert res.json()["detail"] == detail


def test_route_404_409_and_the_answer(client, ctx):  # noqa: F811
    body = {"answers": [{"host": "example.org", "choice": "run"}]}
    assert client.post("/api/repos/test/issues/99/web-access", json=body).json() == {"detail": "Issue not found"}
    issue(ctx, 6)
    run(ctx, 6, 1, "running")
    res = client.post("/api/repos/test/issues/6/web-access", json=body)
    assert res.status_code == 409 and res.json()["detail"] == "No web access request is open"
    _parked(ctx)
    res = client.post("/api/repos/test/issues/5/web-access", json=body)
    assert res.status_code == 200 and res.json() == {"ticket": "5", "seq": 1, "status": "queued"}
