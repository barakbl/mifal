from __future__ import annotations

import json
from pathlib import Path

import pytest

from mifal.github.fake import FakeGitHub
from mifal.runtime.ports import FakeGitHubState, GitHub, GitHubError


def test_is_github_protocol():
    assert isinstance(FakeGitHub(), GitHub)


def test_repo_and_issue_listing_and_numbering():
    gh = FakeGitHub()
    assert gh.repo().full_name == "acme/widgets"
    a = gh.add_issue("first", "body", labels=["bug"])
    b = gh.add_issue("second")
    pr = gh.create_pr("mifal/issue-1", "main", "t", "b")
    c = gh.add_issue("third")
    assert (a.number, b.number, pr.number, c.number) == (1, 2, 3, 4)
    assert a.url == "https://github.com/acme/widgets/issues/1"
    assert pr.url == "https://github.com/acme/widgets/pull/3"
    gh.close_issue(2)
    assert [i.number for i in gh.list_open_issues()] == [4, 1]
    assert [i.number for i in gh.list_open_issues(limit=1)] == [4]
    assert gh.add_issue("explicit", number=40).number == 40
    assert gh.add_issue("after").number == 41


def test_labels():
    gh = FakeGitHub()
    n = gh.add_issue("x").number
    gh.ensure_labels([("mifal:ready", "0e8a16", "d")])
    gh.ensure_labels([("mifal:ready", "ffffff", "other")])
    assert gh.state.labels["mifal:ready"] == "0e8a16"
    gh.add_labels(n, ["mifal:ready", "mifal:ready", "b"])
    assert gh.labels_of(n) == ["mifal:ready", "b"]
    gh.remove_labels(n, ["mifal:ready", "absent"])
    assert gh.labels_of(n) == ["b"]
    assert gh.get_issue(n).labels == ["b"]


def test_unknown_issue_errors():
    gh = FakeGitHub()
    with pytest.raises(GitHubError, match="404"):
        gh.add_labels(99, ["x"])
    with pytest.raises(GitHubError):
        gh.get_issue(99)
    with pytest.raises(GitHubError):
        gh.create_comment(99, "x")
    with pytest.raises(GitHubError):
        gh.update_comment(12345, "x")
    assert "add_labels 99 x" not in gh.state.calls


def test_comments():
    gh = FakeGitHub()
    n = gh.add_issue("x").number
    cid = gh.create_comment(n, "hello")
    other = gh.add_comment(n, "from human", author="alice")
    assert other == cid + 1
    gh.update_comment(cid, "edited")
    assert gh.comment_bodies(n) == ["edited", "from human"]
    detail = gh.get_issue(n)
    assert detail.comments_count == 2 and detail.comments[0].author == "mifal-bot"
    assert detail.comments[1].author == "alice"


def test_prs_and_reviews():
    gh = FakeGitHub()
    gh.add_issue("x")
    pr1 = gh.create_pr("mifal/issue-1", "main", "T", "B")
    assert gh.find_pr("mifal/issue-1") == pr1
    assert gh.find_pr("nope") is None
    with pytest.raises(GitHubError):
        gh.create_pr("mifal/issue-1", "main", "T", "B")
    gh.close_pr(pr1.number)
    pr2 = gh.create_pr("mifal/issue-1", "main", "T2", "B")
    assert gh.find_pr("mifal/issue-1").number == pr2.number
    gh.create_pr("feature/other", "main", "o", "")
    gh.merge_pr(pr2.number)
    assert [p.number for p in gh.list_prs()] == [pr2.number, pr1.number]
    assert [p.state for p in gh.list_prs(state="merged")] == ["merged"]
    assert [p.number for p in gh.list_prs(state="closed")] == [pr1.number]
    assert gh.list_prs(state="open") == []
    assert len(gh.list_prs(head_prefix="", state="all")) == 3
    assert len(gh.list_prs(limit=1)) == 1

    rv = gh.add_review(pr2.number, "CHANGES_REQUESTED", body="fix",
                       comments=[{"path": "a.py", "line": 3, "body": "no"}])
    assert [r.state for r in gh.list_reviews(pr2.number)] == ["CHANGES_REQUESTED"]
    (c,) = gh.list_review_comments(pr2.number, rv.id)
    assert (c.path, c.line, c.body, c.review_id) == ("a.py", 3, "no", rv.id)
    assert gh.list_reviews(pr1.number) == []
    with pytest.raises(GitHubError):
        gh.add_review(999, "APPROVED")


def test_audit_log_capped_and_formatted():
    gh = FakeGitHub()
    n = gh.add_issue("x").number
    gh.add_labels(n, ["mifal:in-progress"])
    cid = gh.create_comment(n, "c")
    gh.update_comment(cid, "d")
    gh.create_pr("mifal/issue-7", "main", "t", "b")
    calls = gh.state.calls
    assert "add_labels 1 mifal:in-progress" in calls
    assert f"update_comment {cid}" in calls
    assert "create_pr mifal/issue-7 -> main" in calls
    for _ in range(600):
        gh.remove_labels(n, ["z"])
    assert len(gh.state.calls) == 500


def test_updated_at_changes():
    gh = FakeGitHub()
    n = gh.add_issue("x").number
    before = gh.get_issue(n).updated_at
    gh.add_labels(n, ["a"])
    assert gh.get_issue(n).updated_at > before


def test_persistence_round_trip_and_external_edit(tmp_path: Path):
    path = tmp_path / "sub" / "state.json"
    gh = FakeGitHub(path)
    assert path.exists()
    n = gh.add_issue("persisted", labels=["a"]).number
    gh.create_comment(n, "hi")
    again = FakeGitHub(path)
    assert again.get_issue(n).title == "persisted" and again.comment_bodies(n) == ["hi"]

    # external edit (as e2e/pytest do): add an issue by rewriting the file
    data = json.loads(path.read_text())
    data["issues"].append(FakeGitHubState.model_validate({"issues": [
        {"number": 50, "title": "external"}]}).issues[0].model_dump())
    path.write_text(json.dumps(data))
    assert 50 in [i.number for i in gh.list_open_issues()]
    assert gh.add_issue("next").number == 51
    assert 50 in [i.number for i in again.list_open_issues()]


def test_explicit_state_is_written(tmp_path: Path):
    st = FakeGitHubState()
    gh = FakeGitHub(tmp_path / "s.json", state=st)
    gh.add_issue("a")
    assert FakeGitHubState.model_validate_json((tmp_path / "s.json").read_text()).issues[0].title == "a"


def test_add_blocked_by_dedupes_and_is_listed():
    fake = FakeGitHub()
    a, b = (fake.add_issue(t).number for t in "ab")
    fake.add_blocked_by(b, a)
    fake.add_blocked_by(b, a)
    assert [x.number for x in fake.list_blocked_by(b)] == [a]
    assert fake.get_issue(b).blocked_by_total == 1


def test_blockers_follow_current_issue_states():
    gh = FakeGitHub()
    a, b, c = (gh.add_issue(t).number for t in "abc")
    assert gh.get_issue(a).blocked_by_total == 0
    gh.set_blockers(c, [a, b, 99])
    assert {i.number: i.blocked_by_total for i in gh.list_open_issues()} == {a: 0, b: 0, c: 3}
    assert gh.get_issue(c).blocked_by_total == 3
    got = gh.list_blocked_by(c)
    assert [(x.repo, x.number, x.state) for x in got] == [("acme/widgets", a, "open"), ("acme/widgets", b, "open"), ("acme/widgets", 99, "closed")]
    assert got[0].url == "https://github.com/acme/widgets/issues/1" and got[0].title == "a"
    gh.close_issue(a)
    assert [x.state for x in gh.list_blocked_by(c)] == ["closed", "open", "closed"]
    gh.set_blockers(c, [])
    assert gh.get_issue(c).blocked_by_total == 0 and gh.list_blocked_by(c) == []
    with pytest.raises(GitHubError):
        gh.list_blocked_by(1234)


def test_merge_with_a_sha_refuses_a_different_head():
    fake = FakeGitHub()
    pr = fake.create_pr("mifal/issue-1", "main", "T", "")
    with pytest.raises(GitHubError, match="409"):
        fake.merge_pr(pr.number, "squash", sha="not-the-head")
    assert fake.get_pr(pr.number).state == "open"
    fake.merge_pr(pr.number, "squash", sha=fake.get_pr(pr.number).head_sha)
    assert fake.get_pr(pr.number).state == "merged"


def test_update_pr_base_retargets_a_pr_and_refuses_an_unknown_one():
    fake = FakeGitHub()
    pr = fake.create_pr("mifal/issue-3", "mifal/issue-2", "T", "")
    assert fake.get_pr(pr.number).base == "mifal/issue-2"
    fake.update_pr_base(pr.number, "main")
    assert fake.get_pr(pr.number).base == "main" and fake.find_pr("mifal/issue-3").base == "main"
    with pytest.raises(GitHubError, match="404"):
        fake.update_pr_base(999, "main")


def test_fake_ci_reports_logs_and_reruns():
    from mifal.github.fake import FakeGitHub

    fake = FakeGitHub()
    assert fake.run_report(5, "server-junit") is None and fake.failed_job_log(5) == ""
    fake.set_run_report(5, "server-junit", "<xml/>")
    fake.set_run_log(5, "FAILED tests/a.py::t")
    fake.rerun_failed_jobs(5)
    assert fake.run_report(5, "server-junit") == "<xml/>"
    assert fake.failed_job_log(5) == "FAILED tests/a.py::t"
    assert fake._state.reruns == [5]


def test_sub_issues_are_ordered_deduped_and_have_a_parent():
    fake = FakeGitHub()
    u, a, b = (fake.add_issue(t).number for t in ("umbrella", "a", "b"))
    fake.add_sub_issue(u, b)
    fake.add_sub_issue(u, a)
    fake.add_sub_issue(u, b)
    assert [x.number for x in fake.list_sub_issues(u)] == [b, a]
    assert fake.parent_issue(a) == u and fake.parent_issue(u) is None
    assert fake.get_issue(u).model_dump().get("sub_issues_total") is not None
    assert {i.number: i.sub_issues_total for i in fake.list_open_issues()}[u] == 2
    fake.close_issue(a, reason="not_planned")
    assert [(x.number, x.state, x.state_reason) for x in fake.list_sub_issues(u)] == [(b, "open", None), (a, "closed", "not_planned")]


def test_list_pr_files_returns_what_the_test_set():
    fake = FakeGitHub()
    pr = fake.create_pr("mifal/issue-1", "main", "t", "b")
    assert fake.list_pr_files(pr.number) == []
    fake.set_pr_files(pr.number, ["a.py", "b.py"])
    assert fake.list_pr_files(pr.number) == ["a.py", "b.py"]


def test_update_pr_body_replaces_the_body_and_refuses_an_unknown_pr():
    fake = FakeGitHub()
    pr = fake.create_pr("mifal/issue-3", "main", "T", "old")
    fake.update_pr_body(pr.number, "new")
    assert fake.get_pr(pr.number).body == "new"
    with pytest.raises(GitHubError, match="404"):
        fake.update_pr_body(999, "x")
