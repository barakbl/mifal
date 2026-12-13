"""Does Claude Code keep a `cache_control` marker on a streamed input block? (#739)

Real calls, about 2 cents. Two sessions send the same long first block (with a cache breakpoint) and a different second
block, one after the other, the way two reviewers of a round do. If the second one reads the first block from the
cache, `cache_read` of call 2 covers the shared block and `cache_creation` is only the rest. Run:

    cd server && uv run python ../scripts/probe_cache_blocks.py [--plain]

`--plain` sends one block (today's behaviour) as the control.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

from mifal.runtime.agent_sdk import _prompt_input
from mifal.runtime.ports import AgentRequest


def request(shared: str, role: str, plain: bool, tmp: Path) -> AgentRequest:
    return AgentRequest(
        step_dir=tmp, cwd=tmp, role="reviewer", agent_file=None, node_name="probe", system_prompt="Answer with one word.",
        prompt=shared + role, model="claude-sonnet-5-5", tools=[], max_turns=1, timeout_s=120, max_budget_usd=0.2,
        prompt_shared=0 if plain else len(shared),
    )


async def call(req: AgentRequest) -> dict:
    options = ClaudeAgentOptions(system_prompt=req.system_prompt, model=req.model, max_turns=1, allowed_tools=[], cwd=str(req.cwd))
    async with ClaudeSDKClient(options) as client:
        await client.query(_prompt_input(req))
        async for msg in client.receive_response():
            if isinstance(msg, ResultMessage):
                print(f"  result: {msg.subtype} error={msg.is_error} {(msg.result or '')[:120]!r}")
                return msg.usage or {}
    return {}


async def main(plain: bool) -> None:
    tmp = Path(".").resolve()
    salt = uuid.uuid4().hex  # a fresh first block every run, so an earlier run's cache entry cannot answer
    shared = f"Run {salt}\n\n" + "".join(f"Line {i}: the shared part of the brief, the same for every reviewer.\n" for i in range(400)) + "\n\n"
    for role in ("## Your role\n\nYou are the code reviewer. Say OK.", "## Your role\n\nYou are the security reviewer. Say OK."):
        usage = await call(request(shared, role, plain, tmp))
        print(f"{'plain' if plain else 'two blocks'}: cache_creation={usage.get('cache_creation_input_tokens')} "
              f"cache_read={usage.get('cache_read_input_tokens')} input={usage.get('input_tokens')}")


if __name__ == "__main__":
    asyncio.run(main("--plain" in sys.argv))
