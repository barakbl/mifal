"""#1112: the studio step's model / effort fields."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mifal import templates
from mifal.schemas import WorkflowGraph


def test_a_studio_step_without_the_fields_loads_and_the_fields_round_trip():
    graph = templates.load_template("design", {})
    assert graph is not None
    node = next(n for n in graph.nodes if n.type == "studio")
    assert (node.build_model, node.build_effort, node.apply_model, node.apply_effort) == (None, None, None, None)
    node.build_effort, node.apply_model = "xhigh", "claude-opus-5-5"
    again = WorkflowGraph.model_validate(graph.model_dump(mode="json"))
    got = next(n for n in again.nodes if n.type == "studio")
    assert (got.build_effort, got.apply_model, got.build_model) == ("xhigh", "claude-opus-5-5", None)


def test_an_unknown_effort_is_refused():
    graph = templates.load_template("design", {})
    data = graph.model_dump(mode="json")
    next(n for n in data["nodes"] if n["type"] == "studio")["build_effort"] = "huge"
    with pytest.raises(ValidationError):
        WorkflowGraph.model_validate(data)
