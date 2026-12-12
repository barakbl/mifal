"""Helpers for tests that build an old-shaped dev workflow (before the Contract tests step, #624, and the net steps, #693)."""

from __future__ import annotations

from mifal.schemas import WorkflowGraph


def without_net(g: WorkflowGraph) -> WorkflowGraph:
    """`g` without Net first and the Safety net check (#693): the Planner reaches the Coder, Contract tests the reviewers."""
    first = next(n for n in g.nodes if n.id == "n_net_first")
    net = next(n for n in g.nodes if n.id == "n_net")
    for n in g.nodes:  # the layers right of a removed step move one layer left (the right one first)
        if n.position.x > net.position.x:
            n.position = type(n.position)(x=n.position.x - 448, y=n.position.y)
    for n in g.nodes:
        if n.position.x > first.position.x:
            n.position = type(n.position)(x=n.position.x - 448, y=n.position.y)
    g.nodes = [n for n in g.nodes if n.id not in ("n_net_first", "n_net")]
    g.edges = [e for e in g.edges if e.id not in ("e_net_first_code", "e_net_first_ask", "e_contract_net", "e_net_code")]
    for e in g.edges:
        if e.id == "e_plan_net_first":
            e.id, e.target = "e_plan_code", "n_code"
        elif e.source == "n_net":
            e.source = "n_contract"
    return g


def without_contract(g: WorkflowGraph) -> WorkflowGraph:
    """`g` without the Contract tests step: Run tests fans out to the reviewers again, as it did before #624."""
    if any(n.id == "n_net" for n in g.nodes):
        g = without_net(g)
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
