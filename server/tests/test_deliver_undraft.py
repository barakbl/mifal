"""Done undrafts the PR with retries (#634): a GraphQL error once is no warning; a PR that never undrafts is a warning."""

from __future__ import annotations

import pytest
from test_ci_node import checks, ci_harness, still_clock, finish, pr_of, run  # noqa: F401  (still_clock: fixture)

from mifal.github import undraft as undraft_mod
from mifal.runtime.ports import GitHubGraphQLError


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    monkeypatch.setattr(undraft_mod, "_sleep", lambda s: None)


def deliver_with(tmp_path, times: int):
    async def main():
        h = ci_harness(tmp_path)
        h.gh.fail_next(
            "mark_pr_ready", GitHubGraphQLError("GitHub refused to mark pull request #1 ready: [{'message': 'Something went wrong'}]"),
            times=times)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await pr_of(h)
            checks(h, pr.head_sha, server="success", lint="success", web="success")

        await finish(h, n, driver())
        assert h.record(n).status == "succeeded"
        draft = h.gh.state.prs[0].draft
        warnings = [e["message"] for e in h.events(n) if e["type"] == "warning"]
        await h.rt.stop()
        return draft, warnings

    return run(main())


def test_one_graphql_error_is_retried_and_leaves_no_warning(tmp_path):
    draft, warnings = deliver_with(tmp_path, 1)
    assert not draft and warnings == []


def test_failing_every_time_leaves_the_draft_and_the_warning(tmp_path):
    draft, warnings = deliver_with(tmp_path, 50)
    assert draft
    assert any("stays a draft" in w for w in warnings)
