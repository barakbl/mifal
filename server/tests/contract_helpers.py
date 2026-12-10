"""Helpers for tests that build an old-shaped dev workflow (before the Contract tests step, #624)."""

from __future__ import annotations

from mifal.schemas import WorkflowGraph


def without_contract(g: WorkflowGraph) -> WorkflowGraph:
    """`g` without the Contract tests step: Run tests fans out to the reviewers again, as it did before #624."""
    contract = next(n for n in g.nodes if n.id == "n_contract")
    for n in g.nodes:
        if n.position.x > contract.position.x:  # the layers right of it move one layer left
            n.position = type(n.position)(x=n.position.x - 448, y=n.position.y)
    g.nodes = [n for n in g.nodes if n.id != "n_contract"]
    g.edges = [e for e in g.edges if e.id not in ("e_tests_contract", "e_contract_code")]
    for e in g.edges:
        if e.source == "n_contract":
            e.source = "n_tests"
    return g
