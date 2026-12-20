"""The global merge defaults a new board starts with (`mifal merge defaults`, docs/merge-stage.md, "Global defaults")."""

from __future__ import annotations

from .schemas import GlobalSettings, MergeDefaults, RiskLevel

LEVELS: tuple[RiskLevel, ...] = ("low", "medium", "high")
#: what `--auto` accepts -> the levels that merge by themselves
AUTO_CHOICES: dict[str, list[RiskLevel]] = {
    "low": ["low"],
    "low,medium": ["low", "medium"],
    "all": ["low", "medium", "high"],
    "none": [],
}
AUTO_HELP = "low | low,medium | all | none"


class BadAuto(ValueError):
    pass


def parse_auto(value: str) -> list[RiskLevel]:
    """`low`, `low,medium`, `all` or `none` -> the levels. Spaces and case are ignored."""
    key = ",".join(part.strip().lower() for part in value.split(",") if part.strip())
    if key == "medium,low":
        key = "low,medium"
    if key not in AUTO_CHOICES:
        raise BadAuto(f"unknown level set {value!r}")
    return list(AUTO_CHOICES[key])


def effective_auto(settings: GlobalSettings) -> list[RiskLevel]:
    """The levels a new board auto-merges (the code default, low, when nothing was set)."""
    levels = MergeDefaults(auto=settings.merge_default_auto).levels()
    return [lvl for lvl in LEVELS if levels[lvl] == "auto"]


def never_set(settings: GlobalSettings) -> bool:
    """Nobody has answered yet: the switch is off, and no levels and no authors were saved."""
    return not settings.merge_manager and settings.merge_default_auto is None and not settings.merge_default_authors


def levels_text(auto: list[RiskLevel]) -> str:
    if not auto:
        return "no risk level"
    if len(auto) == 3:
        return "all risk levels"
    return " and ".join(auto) + " risk"


def summary_line(settings: GlobalSettings) -> str:
    """One line: what applies to the boards of a new repo."""
    if not settings.merge_manager:
        return "Auto-merge: off. Turn on: mifal merge defaults --on"
    authors = settings.merge_default_authors
    who = f"your tickets ({', '.join(authors)})" if authors else "your tickets (the GitHub account mifal runs as)"
    return f"Auto-merge: on, {who}, {levels_text(effective_auto(settings))}. Change: mifal merge defaults"
