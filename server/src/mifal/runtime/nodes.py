"""Several mifal nodes on one GitHub repo (docs/workflows.md, "Multiple nodes").

A node that takes an issue puts a `mifal:node:<name>` label on it; other nodes never queue an issue that carries
another node's label. Labels are not compare-and-swap, so the claim itself is decided by the order of comments, which
GitHub assigns on its server: every node that wants the issue posts a claim comment, then reads the comments back; the
node of the EARLIEST claim comment wins and the others back off. A release comment (written when the issue goes back
to Backlog) ends all earlier claims."""

from __future__ import annotations

import logging
import re
from typing import Literal

from ..workflows import NODE_PREFIX, claimed_node, node_label
from .ports import GhComment, GitHub

log = logging.getLogger("mifal.runtime")

CLAIM_RE = re.compile(r"<!-- mifal:claim ([a-z0-9][a-z0-9._-]{0,62}) -->")
RELEASE_MARKER = "<!-- mifal:release -->"

NodeClaim = Literal["mine", "other", "none"]


def claim_comment(node: str) -> str:
    return f"<!-- mifal:claim {node} -->\nmifal node `{node}` is taking this issue."


def release_comment(node: str) -> str:
    return f"{RELEASE_MARKER}\nmifal node `{node}` released this issue."


def node_claim_state(labels: list[str], node: str) -> NodeClaim:
    """Who holds the issue according to its labels: this node, another node, or nobody."""
    owner = claimed_node(labels)
    if owner is None:
        return "none"
    return "mine" if owner == node else "other"


def foreign_node_labels(labels: list[str], node: str) -> list[str]:
    return [x for x in labels if x.startswith(NODE_PREFIX) and x != node_label(node)]


def may_auto_take(author: str | None, allowed: list[str]) -> bool:
    """True when the issue's author (a GitHub login, or an email) is on the allowed list; case-insensitive.
    An empty list or an unknown author never matches."""
    if not author:
        return False
    who = author.strip().lower()
    return bool(who) and who in {a.strip().lower() for a in allowed if a.strip()}


def claim_winner(comments: list[GhComment]) -> str | None:
    """The node of the earliest claim comment after the last release (comments are oldest first), or None."""
    winner: str | None = None
    for c in sorted(comments, key=lambda c: c.id):
        if RELEASE_MARKER in c.body:
            winner = None
            continue
        m = CLAIM_RE.search(c.body)
        if m and winner is None:
            winner = m.group(1)
    return winner


def claim_issue(gh: GitHub, number: int, node: str) -> bool:
    """Try to take issue `number` for `node`; True when this node now owns it (its label is on the issue).

    Blocking GitHub calls: run it with `asyncio.to_thread`. Idempotent: a node that already owns the issue, or that
    won earlier but could not label it, gets True again. Raises on GitHub errors (the claim is retried later)."""
    detail = gh.get_issue(number)
    state = node_claim_state(detail.labels, node)
    if state == "mine":
        return True
    if state == "other":
        return False
    gh.create_comment(number, claim_comment(node))
    winner = claim_winner(gh.get_issue(number).comments)
    if winner != node:
        log.info("node %s lost the claim on #%s to %s", node, number, winner)
        return False
    gh.ensure_labels([(node_label(node), "5319e7", "mifal: taken by this node")])
    gh.add_labels(number, [node_label(node)])
    return True


def release_issue(gh: GitHub, number: int, node: str, labels: list[str]) -> None:
    """End every claim on the issue (it returns to Backlog): a release comment plus removing node labels."""
    mine = [x for x in labels if x.startswith(NODE_PREFIX)]
    if not mine:
        return
    gh.create_comment(number, release_comment(node))
    gh.remove_labels(number, mine)


def ensure_node_label(gh: GitHub, number: int, node: str, labels: list[str]) -> bool:
    """This node owns an active run on the issue: put its label back when someone removed it, and take off another
    node's label (two nodes must never both work on one ticket). `labels` is the issue's current GitHub labels.
    Makes no call when nothing differs; returns True when it changed something. Blocking calls, raises on GitHub errors."""
    foreign = foreign_node_labels(labels, node)
    mine = node_label(node)
    if not foreign and mine in labels:
        return False
    if foreign:
        gh.remove_labels(number, foreign)
    if mine not in labels:
        gh.ensure_labels([(mine, "5319e7", "mifal: taken by this node")])
        gh.add_labels(number, [mine])
    return True
