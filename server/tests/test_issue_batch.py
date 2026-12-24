"""The "Create task" tabs: POST /issues/batch (links, umbrella, partial failure) and the draft chat's `split`."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.github.fake import FakeGitHub
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import AgentResult, GitHubError


def _fake(live) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(ctx_of(live).project).fake_github_state)


def _board(live) -> dict[int, str]:
    board = live.get(f"{R}/workflows/default/board").json()
    return {c["number"]: c["column"] for c in board["cards"]}


def _task(key, title=None, **kw):
    return {"key": key, "title": title or f"Task {key}", "body": f"## Summary\n{key}", **kw}


def _batch(live, tasks, **kw):
    return live.post(f"{R}/issues/batch", json={"tasks": tasks, "workflow": "default", **kw})


def test_batch_creates_children_links_and_an_umbrella(live):
    res = _batch(live, [_task("a"), _task("b", blocked_by=["a"])], start=True)
    assert res.status_code == 200, res.text
    out = res.json()
    a, b = (i["number"] for i in out["items"])
    fake = _fake(live)
    assert [x.number for x in fake.list_blocked_by(b)] == [a] and fake.list_blocked_by(a) == []
    u = out["umbrella"]["number"]
    umbrella = fake.get_issue(u)
    assert umbrella.title == "Umbrella: Task a (+1)"
    assert f"- [ ] #{a} Task a" in umbrella.body and f"- [ ] #{b} Task b" in umbrella.body
    assert all(i["started"] for i in out["items"])
    board = _board(live)
    assert board[a] != "backlog" and board[u] == "backlog"
    assert not live.get(f"{R}/runs?ticket={u}").json()


def test_batch_not_started_stays_in_backlog(live):
    out = _batch(live, [_task("a"), _task("b")]).json()
    board = _board(live)
    assert all(board[i["number"]] == "backlog" and not i["started"] for i in out["items"])


@pytest.mark.parametrize("tasks", [
    [_task("a", blocked_by=["b"]), _task("b", blocked_by=["a"])],
    [_task("a", blocked_by=["zzz"]), _task("b")],
    [_task("a"), _task("a")],
    [_task("a", blocked_by=["a"]), _task("b")],
    [_task("a", blocked_by=["c"]), _task("b", blocked_by=["a"]), _task("c", blocked_by=["b"])],  # A -> B -> C -> A
])
def test_batch_validation_is_422_and_creates_nothing(live, tasks):
    before = len(_fake(live).state.issues)
    assert _batch(live, tasks).status_code == 422
    assert len(_fake(live).state.issues) == before


def test_a_batch_of_one_is_rejected_and_single_create_has_no_umbrella(live):
    assert _batch(live, [_task("a")]).status_code == 422
    before = len(_fake(live).state.issues)
    assert live.post(f"{R}/issues", json={"title": "Solo", "workflow": "default"}).status_code == 200
    assert len(_fake(live).state.issues) == before + 1


def _fail_on(live, bad: set[int]):
    """Make the n-th (1-based) create_issue call fail."""
    runtime = ctx_of(live).runtime
    real = runtime.ports.github.create_issue
    count = {"n": 0}

    def flaky(title, body, labels):
        count["n"] += 1
        if count["n"] in bad:
            raise GitHubError("boom")
        return real(title, body, labels)

    runtime.ports.github.create_issue = flaky


def test_batch_partial_failure_keeps_the_others(live):
    _fail_on(live, {2})
    out = _batch(live, [_task("a"), _task("b"), _task("c", blocked_by=["b"])]).json()
    a, b, c = out["items"]
    assert a["number"] and c["number"] and b["number"] is None and "boom" in b["error"]
    assert out["umbrella"] is not None
    body = _fake(live).get_issue(out["umbrella"]["number"]).body
    assert f"#{a['number']}" in body and f"#{c['number']}" in body
    assert _fake(live).list_blocked_by(c["number"]) == []  # its blocker was never created


def test_batch_with_one_created_makes_no_umbrella(live):
    _fail_on(live, {2})
    out = _batch(live, [_task("a"), _task("b")]).json()
    assert out["umbrella"] is None and out["items"][1]["error"]


# ---- draft chat split


def _spy(live, structured):
    class Spy:
        async def run(self, req, on_trace):
            return AgentResult(status="ok", structured=structured)

    ctx_of(live).runtime.ports.agents = Spy()


def _split_task(title, **kw):
    return {"title": title, "summary": "s", "acceptance": ["ok"], "context": "", "blocked_by": [], **kw}


def test_split_is_cleaned_and_bad_indexes_dropped(live):
    _spy(live, {"reply": "split it", "split": [
        _split_task("  One  "), _split_task("Two", blocked_by=[0, 1, 7]), _split_task("Three", blocked_by=[1]),
    ]})
    body = live.post(f"{R}/issues/draft/chat", json={"title": "big"}).json()
    assert [t["title"] for t in body["split"]] == ["One", "Two", "Three"]
    assert [t["blocked_by"] for t in body["split"]] == [[], [0], [1]]  # self and out of range removed


def test_split_drops_an_edge_that_would_close_a_cycle(live):
    _spy(live, {"reply": "r", "split": [_split_task("A", blocked_by=[1]), _split_task("B", blocked_by=[0])]})
    body = live.post(f"{R}/issues/draft/chat", json={"title": "big"}).json()
    assert [t["blocked_by"] for t in body["split"]] == [[1], []]


def test_a_split_of_one_task_is_dropped(live):
    _spy(live, {"reply": "r", "split": [_split_task("Only")]})
    assert live.post(f"{R}/issues/draft/chat", json={"title": "x"}).json()["split"] == []


def test_default_answer_has_no_split_and_the_prompt_says_rarely(live):
    from mifal.draft_chat import SYSTEM_PROMPT
    assert live.post(f"{R}/issues/draft/chat", json={"title": "x"}).json()["split"] == []
    assert "never by default" in SYSTEM_PROMPT and "ONLY when" in SYSTEM_PROMPT


def test_fake_planner_splits_only_when_asked(live):
    msg = [{"role": "user", "content": "please split this"}]
    body = live.post(f"{R}/issues/draft/chat", json={"title": "Big", "messages": msg}).json()
    assert len(body["split"]) == 2 and body["split"][1]["blocked_by"] == [0]


def test_batch_ties_tickets_to_existing_issues_marks_designs_and_names_them_in_the_umbrella(live):
    fake = _fake(live)
    design = fake.create_issue("The design", "", [])
    res = _batch(live, [
        _task("a", blocked_by_issues=[design.number], design="12-saved-filters"),
        _task("b", blocked_by=["a"], blocked_by_issues=[design.number], design="12-saved-filters"),
    ], link_issues=[design.number])
    assert res.status_code == 200, res.text
    out = res.json()
    a, b = (i["number"] for i in out["items"])
    assert [x.number for x in fake.list_blocked_by(a)] == [design.number]
    assert sorted(x.number for x in fake.list_blocked_by(b)) == sorted([a, design.number])
    assert fake.get_issue(a).body.startswith("<!-- mifal:design 12-saved-filters -->\n")
    assert f"Design: #{design.number}" in fake.get_issue(out["umbrella"]["number"]).body


def test_a_failed_design_link_is_reported_and_the_ticket_is_not_started(live, monkeypatch):
    fake = _fake(live)
    design = fake.create_issue("The design", "", [])
    remote = ctx_of(live).runtime.ports.github
    real = remote.add_blocked_by

    def flaky(issue, blocker):
        if blocker == design.number:
            raise GitHubError("boom")
        return real(issue, blocker)

    monkeypatch.setattr(remote, "add_blocked_by", flaky)
    out = _batch(live, [_task("a", start=True, blocked_by_issues=[design.number]), _task("b")]).json()
    a = out["items"][0]
    assert a["unlinked"] == [design.number] and a["started"] is False and "blocked by" in a["warning"]


def test_batch_tasks_can_override_start_and_workflow_and_a_bad_design_ref_is_422(live):
    out = _batch(live, [_task("a", start=True), _task("b")]).json()
    a, b = (i["number"] for i in out["items"])
    board = _board(live)
    assert board[a] != "backlog" and board[b] == "backlog"
    assert _batch(live, [_task("a", design="Bad Ref!"), _task("b")]).status_code == 422


def test_the_design_routes_answer_404_for_an_issue_without_a_design_run(live):
    assert live.post(f"{R}/issues/9/design/split/propose").status_code == 404
    body = {"tickets": [{"key": "a", "title": "A"}]}
    r = live.post(f"{R}/issues/9/design/finish", json=body)
    assert r.status_code == 404 and r.json()["reason"] == "not_a_design_run"
    r = live.post(f"{R}/issues/9/design/split/check", json=body)  # #1416: the same answer as the other design routes
    assert r.status_code == 404 and r.json()["reason"] == "not_a_design_run"
