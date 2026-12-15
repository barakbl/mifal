"""The retrying undraft (#634): a GraphQL error is tried again, a PR that cannot be undrafted stops at once."""

from __future__ import annotations

import pytest

from mifal.github import undraft as undraft_mod
from mifal.github.fake import FakeGitHub
from mifal.runtime.ports import GitHubError, GitHubGraphQLError

GRAPHQL = GitHubGraphQLError("GitHub refused to mark pull request #1 ready: [{'message': 'Something went wrong'}]")


@pytest.fixture
def waits(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(undraft_mod, "_sleep", slept.append)
    return slept


def draft_pr() -> tuple[FakeGitHub, int]:
    fake = FakeGitHub()
    return fake, fake.create_pr("mifal/issue-1", "main", "T", "", draft=True).number


def test_a_graphql_error_once_then_ready(waits):
    fake, n = draft_pr()
    fake.fail_next("mark_pr_ready", GRAPHQL)
    undraft_mod.undraft(fake, n)
    assert not fake.get_pr(n).draft
    assert waits == [5.0]


def test_always_failing_raises_after_three_tries(waits):
    fake, n = draft_pr()
    fake.fail_next("mark_pr_ready", GRAPHQL, times=10)
    with pytest.raises(GitHubError):
        undraft_mod.undraft(fake, n)
    assert fake.get_pr(n).draft
    assert waits == [5.0, 15.0]
    assert fake._faults["mark_pr_ready"][1] == 7  # 3 of the 10 faults were used


@pytest.mark.parametrize("message", ["pull request #1 is closed", "Pull request is not a draft", "HTTP 404: Not Found"])
def test_a_pr_that_cannot_be_undrafted_stops_at_once(waits, message):
    fake, n = draft_pr()
    fake.fail_next("mark_pr_ready", GitHubGraphQLError(message), times=10)
    with pytest.raises(GitHubError):
        undraft_mod.undraft(fake, n)
    assert waits == []


def test_a_5xx_is_retried(waits):
    fake, n = draft_pr()
    fake.fail_next("mark_pr_ready", GitHubError("GitHub returned HTTP 502 for x"))
    undraft_mod.undraft(fake, n)
    assert not fake.get_pr(n).draft


def test_still_a_draft_after_the_call_counts_as_a_failed_try(waits, monkeypatch):
    fake, n = draft_pr()
    monkeypatch.setattr(fake, "mark_pr_ready", lambda number: None)  # answers OK, changes nothing
    with pytest.raises(GitHubError, match="still a draft"):
        undraft_mod.undraft(fake, n)
    assert waits == [5.0, 15.0]


def test_a_not_a_draft_error_after_a_read_back_failure_is_success(waits):
    fake, n = draft_pr()
    fake.mark_pr_ready(n)  # an earlier try worked; only its read-back failed
    fake.fail_next("mark_pr_ready", GitHubError("Pull request is not a draft"))
    undraft_mod.undraft(fake, n)
    assert not fake.get_pr(n).draft
    assert waits == []


def test_a_cannot_error_on_a_pr_still_in_draft_is_raised(waits):
    fake, n = draft_pr()
    fake.fail_next("mark_pr_ready", GitHubError("Pull request is not a draft"))
    with pytest.raises(GitHubError, match="not a draft"):
        undraft_mod.undraft(fake, n)


def test_a_transient_message_with_a_loose_word_is_still_retried(waits):
    fake, n = draft_pr()
    fake.fail_next("mark_pr_ready", GitHubGraphQLError("GraphQL: connection closed by peer, not found upstream"))
    undraft_mod.undraft(fake, n)
    assert not fake.get_pr(n).draft
    assert waits == [5.0]
