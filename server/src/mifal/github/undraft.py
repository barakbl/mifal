"""Take a draft PR out of draft, retrying a transient GitHub error (issue #634)."""

from __future__ import annotations

import re
import time

from ..runtime.ports import GitHub, GitHubError, GitHubGraphQLError, GitHubRateLimited, is_transient

#: waits before the 2nd and 3rd try (3 tries over about 20 s)
DELAYS_S = (5.0, 15.0)
#: an error that says the PR cannot be undrafted: asking again will not help
_CANNOT_RE = re.compile(
    r"\bis (already )?(closed|merged)\b|\bnot a draft\b|\balready (ready|marked)\b|could not resolve to a pullrequest"
    r"|\bHTTP (404|403|401)\b",
    re.IGNORECASE,
)
_sleep = time.sleep  # a module attribute so tests run without real waits


def _retryable(exc: GitHubError) -> bool:
    if isinstance(exc, GitHubRateLimited):
        return False
    if _CANNOT_RE.search(str(exc)):
        return False
    return isinstance(exc, GitHubGraphQLError) or is_transient(exc)


def undraft(gh: GitHub, number: int, *, retry: bool = True) -> None:
    """Blocking. Marks the PR ready and confirms with `get_pr` that it is no longer a draft. Retries a GraphQL error
    and a transient failure (sleeping up to about 20 s); raises GitHubError when the tries run out or the error cannot
    be retried. `retry=False` is one try with no sleep, for a caller that holds a lock and is called again anyway."""
    last: GitHubError | None = None
    for attempt in range(len(DELAYS_S) + 1 if retry else 1):
        if attempt:
            _sleep(DELAYS_S[attempt - 1])
        try:
            gh.mark_pr_ready(number)
            if not gh.get_pr(number).draft:
                return
            last = GitHubError(f"pull request #{number} is still a draft after marking it ready")
        except GitHubError as exc:
            if not _retryable(exc):
                # an earlier try may have marked it ready and failed only on the read-back
                try:
                    if not gh.get_pr(number).draft:
                        return
                except GitHubError:
                    pass
                raise
            last = exc
    assert last is not None
    raise last
