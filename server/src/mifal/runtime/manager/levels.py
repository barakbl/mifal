"""How much the manager may do by itself, per action (docs/manager.md, "Actions, levels and safety").

`manager.levels.<action>` is `off` (never offered), `suggest` (a button the owner clicks) or `auto` (applied by the
manager when it is the recommendation, logged, with Undo). An action that is not listed has its default."""

from __future__ import annotations

from ...schemas.settings import ManagerSettings

#: automatic by default: each is safe to repeat and changes nothing the owner would not retry by hand
DEFAULT_AUTO = frozenset({"resume", "send_back", "answer_environment_retry", "rerun_failed_jobs", "retry_merge"})
#: auto only when the owner sets it explicitly (the settings page warns about it)
NEVER_AUTO_UNLESS_EXPLICIT = frozenset({"close_issue", "cancel_run", "change_setting"})
#: automatic actions on one problem cause; the next decision is a suggestion
MAX_AUTO_PER_CAUSE = 2


def level_of(settings: ManagerSettings, name: str) -> str:
    """`off`, `suggest` or `auto`: the owner's choice, else the default."""
    explicit = settings.levels.get(name)
    if explicit is not None:
        return explicit
    return "auto" if name in DEFAULT_AUTO and name not in NEVER_AUTO_UNLESS_EXPLICIT else "suggest"


def risky_auto(settings: ManagerSettings) -> list[str]:
    """The actions of `NEVER_AUTO_UNLESS_EXPLICIT` the owner set to `auto` (the settings page warns)."""
    return sorted(n for n in NEVER_AUTO_UNLESS_EXPLICIT if settings.levels.get(n) == "auto")
