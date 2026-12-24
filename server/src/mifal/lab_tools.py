"""The tools of an agent that has a box (#1390): `run`, `read`, `write`, `edit` and `search`, each doing its work inside the
box through `lab_box.Box.call`. They are the only tools such an agent is offered (an in-process MCP server named `box`);
every built-in tool is switched off in `agent_sdk._box_options`, and `allowed` is the one gate for anything else."""

from __future__ import annotations

from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, create_sdk_mcp_server, tool

from .lab_box import Box

SERVER = "box"
TOOLS = ("run", "read", "write", "edit", "search")
#: the names the model sees and the permission list holds
NAMES = [f"mcp__{SERVER}__{t}" for t in TOOLS]
#: the names of the built-in tools, listed as denied as well (`tools=[]` already leaves them out)
BUILTIN_NAMES = [
    "Bash", "BashOutput", "KillShell", "Monitor", "TaskOutput", "TaskStop", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit",
    "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent", "TodoWrite", "ToolSearch", "Skill", "SlashCommand",
    "AskUserQuestion", "EnterPlanMode", "ExitPlanMode", "ListMcpResources", "ReadMcpResource",
]
#: what the structured answer is called when the request has an output schema
STRUCTURED_OUTPUT = "StructuredOutput"
#: the keys each tool passes on to the box: nothing else of the agent's input travels
KEYS = {
    "run": ("command", "timeout"), "read": ("path", "offset", "limit"), "write": ("path", "content"),
    "edit": ("path", "old", "new", "all"), "search": ("pattern", "path", "glob"),
}

DESCRIPTIONS = {
    "run": "Run a shell command (bash -c) in the box, in /work. Returns its output and exit code. A command that passes `timeout` seconds "
           "(default 120, at most 600) is ended together with every process it started. The box has no network.",
    "read": "Read a text file in the box. A relative path starts in /work. Optional `offset` and `limit` are in lines.",
    "write": "Write a text file in the box (it is replaced; folders are made). A relative path starts in /work.",
    "edit": "Replace exact text in a file in the box. `old` must match once, unless `all` is true.",
    "search": "Search files in the box for a regular expression. Optional `path` (default /work) and `glob` (a file name pattern).",
}
SCHEMAS: dict[str, dict[str, Any]] = {
    "run": {"type": "object", "properties": {"command": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["command"]},
    "read": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}}, "required": ["path"]},
    "write": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
    "edit": {"type": "object", "properties": {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}, "all": {"type": "boolean"}}, "required": ["path", "old", "new"]},
    "search": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}, "glob": {"type": "string"}}, "required": ["pattern"]},
}


def allowed(name: str, output_schema: Any = None) -> bool:
    """The one gate: the five box tools, and the structured answer only when the request has a schema. Everything else
    (a built-in tool, another MCP server's tool, a name nobody knows) is refused."""
    return name in NAMES or (name == STRUCTURED_OUTPUT and bool(output_schema))


def answer_text(op: str, answer: dict[str, Any]) -> tuple[str, bool]:
    """(text for the model, is_error) from the helper's answer."""
    if not answer.get("ok"):
        return f"error: {answer.get('error') or 'the box gave no answer'}", True
    text = str(answer.get("output") or "")
    if op == "run":
        code = answer.get("exit_code")
        text += f"\n[exit code {code}]" if code is not None else "\n[still running: no exit code]"
        return text, False
    return text, False


def make_tools(box: Box) -> list[SdkMcpTool[Any]]:
    """The five tools, bound to one box."""

    def make(op: str) -> SdkMcpTool[Any]:
        @tool(op, DESCRIPTIONS[op], SCHEMAS[op], annotations=ToolAnnotations(maxResultSizeChars=60000))
        async def handler(args: dict[str, Any]) -> dict[str, Any]:
            given = args if isinstance(args, dict) else {}
            call = {k: given[k] for k in KEYS[op] if k in given}
            try:
                answer = await box.call(op, call)
            except Exception as e:  # a failed tool call is an answer for the model, not a crash of the step
                answer = {"ok": False, "error": getattr(e, "what", None) or f"{type(e).__name__}: {e}"}
            text, is_error = answer_text(op, answer)
            return {"content": [{"type": "text", "text": text}], **({"is_error": True} if is_error else {})}

        return handler

    return [make(t) for t in TOOLS]


def server(box: Box) -> Any:
    """The in-process MCP server with the five tools, bound to one box."""
    return create_sdk_mcp_server(SERVER, "1.0.0", make_tools(box))
