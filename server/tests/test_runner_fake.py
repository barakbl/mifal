from __future__ import annotations

import asyncio
import json
from pathlib import Path

import jsonschema
import pytest
from runner_helpers import Collector, agent_request

from mifal.runtime.agent_fake import (
    FakeAgentRunner,
    FakeScriptError,
    generate_from_schema,
)
from mifal.runtime.ports import AgentRunner
from mifal.runtime.roles import EXPLORER_SCHEMA, VERDICT_SCHEMA
from mifal.schemas import ExplorerOutput, VerdictOutput

SCRIPT = """
defaults: {delay_s: 0.0, cost_usd: 0.05, turns: 4}
responses:
  - match: {issue: 7, node: "Code review", attempt: 1}
    structured: {verdict: request_changes, summary: "Fix it", findings: [{severity: blocking, summary: "bad", file: a.py, line: 3, fix: "do x"}]}
  - match: {role: coder, issue: 7}
    text: "Done {node} for {ticket} try {attempt}."
    edits:
      - {path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}
      - {path: "sub/new.txt", content: "hello {node}"}
    tool_calls: [{tool: Bash, input: {command: ls}, output: "a b"}]
  - match: {issue: 9, node: agent-coder.md}
    error: "simulated failure"
  - match: {node: Planner, issue: 11}
    limit: agent_timeout
"""


def run(runner, req):
    c = Collector()
    return asyncio.run(runner.run(req, c)), c


@pytest.fixture
def script(tmp_path: Path) -> Path:
    p = tmp_path / "script.yaml"
    p.write_text(SCRIPT)
    return p


def test_implements_protocol() -> None:
    assert isinstance(FakeAgentRunner(), AgentRunner)


def test_structured_rule_by_node_and_attempt(tmp_path: Path, script: Path) -> None:
    req = agent_request(tmp_path, role="reviewer", node_name="Code review", output_schema=VERDICT_SCHEMA)
    res, c = run(FakeAgentRunner(script), req)
    assert res.status == "ok" and res.structured["verdict"] == "request_changes"
    assert res.cost_usd == 0.05 and res.num_turns == 4 and res.tokens.input > 0
    assert "Changes requested" in res.text
    VerdictOutput.model_validate(res.structured)
    assert c.kinds()[0] == "prompt" and c.kinds()[-1] == "result"
    # attempt 2 no longer matches the rule: falls back to the approving default
    res2, _ = run(FakeAgentRunner(script), agent_request(tmp_path, role="reviewer", node_name="Code review",
                                                         attempt=2, output_schema=VERDICT_SCHEMA))
    assert res2.structured["verdict"] == "approve"


def test_prompt_rule_is_a_regex_searched_in_the_prompt(tmp_path: Path) -> None:
    script = tmp_path / "script.yaml"
    script.write_text(
        'responses:\n'
        '  - match: {prompt: "^# Design build[\\\\s\\\\S]*Option b of"}\n'
        '    text: "option b"\n'
        '  - match: {prompt: "^# Design build"}\n'
        '    text: "any build"\n'
    )
    runner = FakeAgentRunner(script)
    build = "# Design build\n\nOption {} of 3: Night shift. Direction: dark."
    assert run(runner, agent_request(tmp_path, prompt=build.format("b")))[0].text == "option b"
    assert run(runner, agent_request(tmp_path, prompt=build.format("a")))[0].text == "any build"
    # `^` is a line start, so a header quoted inside another prompt does not match
    res, _ = run(runner, agent_request(tmp_path, prompt="# Issue #7\n\nquote: # Design build"))
    assert res.text not in ("option b", "any build")


def test_a_planner_rule_text_is_the_plan_file(tmp_path: Path) -> None:
    from mifal.runtime.roles import planner_schema

    script = tmp_path / "script.yaml"
    script.write_text('responses:\n  - match: {role: planner}\n    text: "## Goal\\n\\nShip #{ticket}.\\n\\n## Tests\\n\\n- Stub: R1"\n')
    req = agent_request(tmp_path, role="planner", node_name="Planner", output_schema=planner_schema(["code"], 3))
    res, _ = run(FakeAgentRunner(script), req)
    assert res.status == "ok" and res.structured is not None
    assert (req.step_dir / "plan.md").read_text() == "## Goal\n\nShip #7.\n\n## Tests\n\n- Stub: R1"
    # without a rule the default plan is written
    run(FakeAgentRunner(), req)
    assert (req.step_dir / "plan.md").read_text().startswith("## Goal\n\nDeliver:")


def test_edits_placeholders_and_tool_calls(tmp_path: Path, script: Path) -> None:
    req = agent_request(tmp_path, attempt=2)
    res, c = run(FakeAgentRunner(script), req)
    assert res.status == "ok" and res.text == "Done Coder for 7 try 2."
    assert (req.cwd / "MIFAL_FAKE.md").read_text() == "- 7 attempt 2\n"
    assert (req.cwd / "sub" / "new.txt").read_text() == "hello Coder"
    run(FakeAgentRunner(script), req)
    assert (req.cwd / "MIFAL_FAKE.md").read_text().count("attempt 2") == 2
    uses = [e for e in c.entries if e.kind == "tool_use"]
    assert [u.tool for u in uses] == ["Bash", "Edit", "Write"]
    results = [e for e in c.entries if e.kind == "tool_result"]
    assert all(r.tool_use_id == u.tool_use_id for r, u in zip(results, uses))


def test_edit_outside_cwd_is_an_error(tmp_path: Path) -> None:
    p = tmp_path / "s.yaml"
    p.write_text("defaults: {delay_s: 0}\nresponses:\n  - match: {}\n    edits: [{path: '../evil', content: x}]\n")
    res, c = run(FakeAgentRunner(p), agent_request(tmp_path))
    assert res.status == "error" and "outside" in res.error and not (tmp_path / "evil").exists()
    assert c.kinds()[-1] == "error"


def test_error_and_limit_rules(tmp_path: Path, script: Path) -> None:
    res, c = run(FakeAgentRunner(script), agent_request(tmp_path, ticket="9"))
    assert res.status == "error" and res.error == "simulated failure" and c.kinds()[-1] == "error"
    res, c = run(FakeAgentRunner(script), agent_request(tmp_path, ticket="11", role="planner", node_name="Planner"))
    assert res.status == "limit" and res.limit == "agent_timeout" and c.kinds()[-1] == "limit"


def test_bad_script(tmp_path: Path) -> None:
    p = tmp_path / "s.yaml"
    p.write_text("responses:\n  - match: {color: red}\n")
    with pytest.raises(FakeScriptError):
        run(FakeAgentRunner(p), agent_request(tmp_path))
    p.write_text("responses:\n  - match: {}\n    limit: nope\n")
    with pytest.raises(FakeScriptError):
        run(FakeAgentRunner(p), agent_request(tmp_path))


def test_default_script_roles(tmp_path: Path) -> None:
    r = FakeAgentRunner()
    res, _ = run(r, agent_request(tmp_path, role="planner", node_name="Planner"))
    assert "## Steps" in res.text and "Add thing" in res.text
    res, _ = run(r, agent_request(tmp_path))
    assert "MIFAL_FAKE.md" in res.text and "7 Coder attempt 1" in (tmp_path / "wt" / "MIFAL_FAKE.md").read_text()
    res, c = run(r, agent_request(tmp_path, role="reviewer", output_schema=VERDICT_SCHEMA))
    v = VerdictOutput.model_validate(res.structured)
    assert v.verdict == "approve" and [f.severity for f in v.findings] == ["nice_to_have"]


def test_default_explorer_detects_commands(tmp_path: Path) -> None:
    req = agent_request(tmp_path, role="explorer", output_schema=EXPLORER_SCHEMA)
    (req.cwd / "package.json").write_text(json.dumps({"scripts": {"test": "vitest", "build": "vite build"}}))
    (req.cwd / "pyproject.toml").write_text("[project]\nname='x'\n")
    res, _ = run(FakeAgentRunner(), req)
    out = ExplorerOutput.model_validate(res.structured)
    assert out.commands["test"].command == "npm test" and out.commands["build"].command == "npm run build"
    assert out.commands["lint"].command == "ruff check ." and out.stack == ["Node.js", "Python"]
    jsonschema.validate(res.structured, EXPLORER_SCHEMA)


def test_generated_structured_from_schema(tmp_path: Path) -> None:
    schema = {"type": "object", "required": ["a", "b", "c", "d"], "properties": {
        "a": {"type": "string"}, "b": {"enum": ["x", "y"]}, "c": {"type": "array", "items": {}},
        "d": {"anyOf": [{"type": "null"}, {"type": "integer"}]}, "e": {"type": "string"}}}
    assert generate_from_schema(schema) == {"a": "", "b": "x", "c": [], "d": 0}
    req = agent_request(tmp_path, role="planner", output_schema=schema)
    res, _ = run(FakeAgentRunner(), req)
    jsonschema.validate(res.structured, schema)


def test_trace_is_spread_over_delay(tmp_path: Path) -> None:
    p = tmp_path / "s.yaml"
    p.write_text("defaults: {delay_s: 0.3}\nresponses: []\n")
    import time
    t = time.monotonic()
    run(FakeAgentRunner(p), agent_request(tmp_path))
    assert time.monotonic() >= t + 0.25  # spread over the delay: a floor, no ceiling


def test_cancellation(tmp_path: Path) -> None:
    p = tmp_path / "s.yaml"
    p.write_text("defaults: {delay_s: 30}\nresponses: []\n")

    async def main() -> None:
        task = asyncio.create_task(FakeAgentRunner(p).run(agent_request(tmp_path), Collector()))
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
