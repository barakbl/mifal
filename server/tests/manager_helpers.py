"""Test helpers of the board manager's agent (#411): a spy agent that answers the manager role from a script and
records every call. No sleep, no real agent."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mifal.runtime.ports import AgentRequest, AgentResult, Ports, TraceSink
from mifal.schemas import TokenUsage


def decision(**over: Any) -> dict[str, Any]:
    """A valid decision of the manager agent."""
    out: dict[str, Any] = {
        "analysis": "The run stopped on a timeout in the tests; it looks transient.",
        "options": [
            {"action": "resume", "params": {}, "label": "Resume the run", "why": "Continues at the failed step."},
            {"action": "send_back", "params": {"note": "Look at the timeout."}, "label": "Send back",
             "why": "Asks the Coder to look."},
        ],
        "recommended": 0, "confidence": 0.9, "escalate": False,
    }
    out.update(over)
    return out


Reply = dict[str, Any] | AgentResult | None


class Spy:
    """An `AgentRunner`: the manager role gets `reply(req)` (a decision dict, an `AgentResult`, or None for the default
    decision); every other role goes to `inner` when there is one."""

    def __init__(self, reply: Callable[[AgentRequest], Reply] | None = None, *, cost: float = 0.1, inner: Any = None) -> None:
        self.reply, self.cost, self.inner = reply, cost, inner
        self.calls: list[AgentRequest] = []

    @property
    def models(self) -> list[str]:
        return [c.model for c in self.calls]

    async def run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        if req.role != "manager":
            return await self.inner.run(req, on_trace)
        self.calls.append(req)
        out = self.reply(req) if self.reply is not None else None
        if isinstance(out, AgentResult):
            return out
        return AgentResult(
            status="ok", structured=out if out is not None else decision(), cost_usd=self.cost,
            tokens=TokenUsage(input=1000, output=200), model=req.model,
        )


def stub_ports(spy: Spy, github: Any = None) -> Ports:
    return Ports(github=github, git=None, agents=spy, checks=None, fake=True)  # type: ignore[arg-type]


def patch_action(monkeypatch: Any, name: str, fn: Callable[..., Any]) -> None:
    """Replace what an action of the catalog does: `fn(ctx, row, params_dict, label)` returns the owner's message (or
    raises `ApplyError`)."""
    import dataclasses

    from mifal.runtime.manager import actions

    async def run(ctx: Any, row: Any, params: Any, label: str) -> Any:
        return actions.Outcome(await fn(ctx, row, params.model_dump(), label))

    monkeypatch.setitem(actions.ACTIONS, name, dataclasses.replace(actions.ACTIONS[name], run=run, undo=None))
