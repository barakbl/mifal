"""Multi-node task claiming (docs/multi-node.md): several mifal nodes share one GitHub repo.

A node owns a task when the issue carries its `mifal:node:<name>` label. The label alone is not an atomic
compare-and-swap, so the arbiter is a marker comment: GitHub numbers comments serially, the lowest-id live claim
comment wins, and a loser edits its own comment to "released" and backs off.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .ports import GhComment, GhIssueDetail, GitHub

NODE_PREFIX = "mifal:node:"
NODE_NAME_PATTERN = r"^[A-Za-z0-9._-]{1,50}$"
_CLAIM_RE = re.compile(r"<!-- mifal:claim node=([A-Za-z0-9._-]+) -->")


def node_label(name: str) -> str:
    return f"{NODE_PREFIX}{name}"


def node_of(labels: list[str]) -> str | None:
    """The node an issue is claimed by (its first `mifal:node:` label), None when unclaimed."""
    return next((x[len(NODE_PREFIX):] for x in labels if x.startswith(NODE_PREFIX)), None)


def node_labels(labels: list[str]) -> list[str]:
    return [x for x in labels if x.startswith(NODE_PREFIX)]


def claim_body(node: str) -> str:
    return f"<!-- mifal:claim node={node} -->\nmifal: node `{node}` is taking this task."


def released_body(node: str) -> str:
    return f"<!-- mifal:claim-released node={node} -->\nmifal: node `{node}` released this task."


def live_claims(comments: list[GhComment]) -> list[tuple[int, str]]:
    """`(comment id, node)` of every claim comment that was not released, lowest id first."""
    out = []
    for c in comments:
        m = _CLAIM_RE.search(c.body)
        if m:
            out.append((c.id, m.group(1)))
    return sorted(out)


def try_claim(gh: GitHub, number: int, node: str) -> bool:
    """Claim issue `number` for `node`. True when this node owns it afterwards (it already did, or it won the race).

    Blocking GitHub calls: run it in a thread."""
    detail = gh.get_issue(number)
    held = node_of(detail.labels)
    if held is not None:
        return held == node
    if any(n != node for _, n in live_claims(detail.comments)):
        return False  # another node is claiming it (or died half way: a person releases it)
    mine = gh.create_comment(number, claim_body(node))
    claims = live_claims(gh.get_issue(number).comments)
    if mine not in {i for i, _ in claims}:  # not read back yet: count it anyway
        claims = sorted([*claims, (mine, node)])
    winner_id, winner = claims[0]
    if winner != node:
        gh.update_comment(mine, released_body(node))
        return False
    if winner_id != mine:  # an earlier claim of ours survives: ours is a duplicate
        gh.update_comment(mine, released_body(node))
    gh.add_labels(number, [node_label(node)])
    return True


def release(gh: GitHub, number: int, detail: GhIssueDetail | None = None) -> None:
    """Free the task: drop every node label and release the live claim comments. `detail`: a recent read of it."""
    detail = detail or gh.get_issue(number)
    labels = node_labels(detail.labels)
    if labels:
        gh.remove_labels(number, labels)
    for comment_id, node in live_claims(detail.comments):
        gh.update_comment(comment_id, released_body(node))


def author_allowed(
    author: str | None, allowed: list[str], email_of: Callable[[str], str | None]
) -> bool:
    """An allow-list entry matches the author's login or their public email (case-insensitive). An email that cannot
    be resolved never matches."""
    if not author or not allowed:
        return False
    wanted = {a.strip().lower() for a in allowed if a.strip()}
    if author.lower() in wanted:
        return True
    if not any("@" in w for w in wanted):
        return False
    email = email_of(author)
    return bool(email) and email.lower() in wanted
