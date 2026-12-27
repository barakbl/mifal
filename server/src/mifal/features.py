"""mifal's own feature toggles (docs/toggles.md, "mifal's own toggles").

mifal has no prod, so its toggles live in the home database (`mifal_toggles` + `mifal_toggle_history`) with the same
model as a service's: name, description, state (`off` | `on`), ticket, PR, history. They are declared in `FEATURES`
below; startup creates a declared toggle that is missing (Off). Code reads them with `is_on(name)` and the web app
with `useFeature(name)`. An unknown name is off.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Engine
from sqlmodel import Session, select

from .db import ToggleHistoryRow, ToggleRow, utcnow

FeatureState = Literal["off", "on"]
STATES = ("off", "on")
SEEN_KEY = "features_seen"
GLOBAL_SETTINGS_KEY = "global_settings"  # home.GLOBAL_SETTINGS_KEY (not imported: home imports this module)


@dataclass(frozen=True)
class Feature:
    name: str
    description: str
    ticket: int | None = None
    pr: int | None = None


#: every toggle of mifal itself. Add a line per new feature, with the ticket that introduces it. Remove the line (and
#: delete the toggle on the Toggles page) when the cleanup ticket has removed the old code path.
FEATURES: list[Feature] = [
    Feature("mifal-139-skill-buttons", "Skill buttons, the sticky banner and question cards in the chats", 139),
    Feature("mifal-140-telegram-skills", "A Skills button and free-text skill sessions in Telegram", 140),
    Feature("mifal-141-skill-updates", "Skill update checks, versions, usage and cost", 141, 151),
    Feature("mifal-153-brain-evidence", "Brain learnings need checked evidence and a bar", 153),
    Feature("mifal-156-followups-grouped", "Follow-ups grouped by ticket, ranked, filters, bulk actions", 156, 162),
    Feature("mifal-157-followups-chat", "A chat panel and the \"Top 5 worth doing\" skill on Follow-ups", 157, 163),
    Feature("mifal-167-umbrellas", "Umbrella issues: Tracking state, ticked checklists, automatic close", 167, 170),
    Feature("mifal-255-test-map-selection", "Run only the server test files the test map selects for a change", 255),
    Feature("mifal-260-brain-pack", "Brain prompt section: a scoped pack of notes in place of the hub and the menu", 260),
    Feature("mifal-1204-challenger", "The Challenger: an agent that doubts finished work and raises challenges", 1204),
    Feature("mifal-1384-lab", "The Lab: locked experiments on old tickets", 1385),
    Feature("mifal-1522-autonomous-umbrella", "Autonomous umbrella: \"Run as one\" that asks nothing until the end", 1523),
]

#: the settings these toggles replaced (setting key -> toggle name); `migrate_settings` moves them once
LEGACY_SETTINGS: dict[str, str] = {
    "skill_buttons": "mifal-139-skill-buttons",
    "telegram_skills": "mifal-140-telegram-skills",
    "skill_updates": "mifal-141-skill-updates",
    "brain_evidence": "mifal-153-brain-evidence",
    "followups_grouped": "mifal-156-followups-grouped",
    "followups_chat": "mifal-157-followups-chat",
    "umbrellas": "mifal-167-umbrellas",
}


class FeatureNotFound(LookupError):
    pass


class FeatureDeclared(PermissionError):
    """A toggle that the code still declares cannot be deleted."""


def _now() -> str:
    return utcnow().isoformat()


def _engine(home: Any) -> Engine:
    from .home import Home, home_dir, home_engine

    if home is None:
        home = Home(home_dir())
    return home_engine(home)


def _root(home: Any) -> Path:
    from .home import home_dir

    if home is None:
        return home_dir()
    return Path(home) if isinstance(home, (str, Path)) else home.root  # a Path has a `root` of its own ("/")


# ---- cache ---------------------------------------------------------------------------------------------

_cache: dict[Path, dict[str, bool]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _refresh(engine: Engine, root: Path) -> dict[str, bool]:
    with _cache_lock:  # around the read too: a slow reader must not store what it read before another thread's change
        with Session(engine) as s:
            values = {r.name: r.state == "on" for r in s.exec(select(ToggleRow)).all()}
        _cache[root] = values
    return values


def is_on(name: str, home: Any = None) -> bool:
    """Whether the toggle is On. Cached; every change refreshes it. An unknown name is off. `home` defaults to
    `$MIFAL_HOME` / `~/.mifal`."""
    root = _root(home)
    with _cache_lock:
        values = _cache.get(root)
    if values is None:
        values = _refresh(_engine(home), root)
    return values.get(name, False)


# ---- store ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FeatureRow:
    name: str
    description: str
    state: FeatureState
    ticket: int | None
    pr: int | None
    created_at: str
    changed_at: str
    changed_by: str
    declared: bool


def _view(row: ToggleRow, declared: set[str]) -> FeatureRow:
    return FeatureRow(
        row.name, row.description, "on" if row.state == "on" else "off", row.ticket, row.pr,
        row.created_at, row.changed_at, row.changed_by, row.name in declared,
    )


def _declared() -> set[str]:
    return {f.name for f in FEATURES}


def list_features(home: Any = None) -> list[FeatureRow]:
    """Declared toggles in `FEATURES` order, then the ones no longer declared ("removed from code")."""
    declared = _declared()
    with Session(_engine(home)) as s:
        rows = {r.name: r for r in s.exec(select(ToggleRow)).all()}
    order = [f.name for f in FEATURES if f.name in rows]
    order += sorted(n for n in rows if n not in declared)
    return [_view(rows[n], declared) for n in order]


def get_feature(home: Any, name: str) -> FeatureRow:
    with Session(_engine(home)) as s:
        row = s.get(ToggleRow, name)
        if row is None:
            raise FeatureNotFound(name)
        return _view(row, _declared())


def history(home: Any, name: str) -> list[ToggleHistoryRow]:
    """Newest first."""
    with Session(_engine(home)) as s:
        if s.get(ToggleRow, name) is None:
            raise FeatureNotFound(name)
        rows = s.exec(select(ToggleHistoryRow).where(ToggleHistoryRow.name == name)).all()
    return sorted(rows, key=lambda r: (r.at, r.id or 0), reverse=True)


def _add_history(s: Session, name: str, by: str, from_state: str | None, to_state: str, description: str) -> None:
    s.add(ToggleHistoryRow(name=name, at=_now(), by=by, from_state=from_state, to_state=to_state, description=description))


def set_feature(
    home: Any, name: str, state: str | None = None, description: str | None = None, by: str = "ui"
) -> FeatureRow:
    """Set the state and/or the description; one history entry per change. FeatureNotFound / ValueError."""
    if state is not None and state not in STATES:
        raise ValueError(f"a mifal toggle is off or on, not {state!r}")
    engine = _engine(home)
    with Session(engine) as s:
        row = s.get(ToggleRow, name)
        if row is None:
            raise FeatureNotFound(name)
        before = row.state
        changed = False
        if description is not None and description != row.description:
            row.description = description
            changed = True
        if state is not None and state != row.state:
            row.state = state
            changed = True
        if changed:
            now = _now()
            row.changed_at, row.changed_by = now, by
            _add_history(s, name, by, before, row.state, row.description)
            s.add(row)
            s.commit()
        s.refresh(row)
        view = _view(row, _declared())
    # also when the row had this state already: another process may have written it, and then only our copy is old
    _refresh(engine, _root(home))
    return view


def delete_feature(home: Any, name: str) -> None:
    """Only a toggle the code no longer declares. FeatureNotFound / FeatureDeclared."""
    if name in _declared():
        raise FeatureDeclared(f"{name!r} is still declared in features.py; remove it there first")
    engine = _engine(home)
    with Session(engine) as s:
        row = s.get(ToggleRow, name)
        if row is None:
            raise FeatureNotFound(name)
        for h in s.exec(select(ToggleHistoryRow).where(ToggleHistoryRow.name == name)).all():
            s.delete(h)
        s.delete(row)
        s.commit()
    _refresh(engine, _root(home))


def _create(s: Session, f: Feature, state: str, by: str, note: str) -> None:
    now = _now()
    s.add(ToggleRow(
        name=f.name, description=f.description, state=state, ticket=f.ticket, pr=f.pr,
        created_at=now, changed_at=now, changed_by=by,
    ))
    _add_history(s, f.name, by, None, state, note or f.description)


def sync_registry(engine: Engine) -> list[str]:
    """Startup: create a declared toggle that is missing (Off); refresh ticket, PR and description of the others from
    the code. Never touches a state. Returns the names created."""
    created: list[str] = []
    with Session(engine) as s:
        rows = {r.name: r for r in s.exec(select(ToggleRow)).all()}
        dirty = False
        for f in FEATURES:
            row = rows.get(f.name)
            if row is None:
                _create(s, f, "off", "startup", "created from features.py")
                created.append(f.name)
                dirty = True
            elif (row.ticket, row.pr) != (f.ticket, f.pr) or not row.description:
                row.ticket, row.pr = f.ticket, f.pr
                row.description = row.description or f.description
                s.add(row)
                dirty = True
        if dirty:
            s.commit()
    if dirty:
        clear_cache()
    return created


def migrate_settings(engine: Engine) -> list[str]:
    """One-time and idempotent: each legacy `GlobalSettings` boolean becomes a toggle with its current value (history
    "migrated from the setting `<key>`"), then the keys leave the stored settings. Returns the keys moved."""
    from .settings import get_setting, set_setting

    raw = get_setting(engine, GLOBAL_SETTINGS_KEY)
    if not isinstance(raw, dict):
        return []
    keys = [k for k in LEGACY_SETTINGS if k in raw]
    if not keys:
        return []
    by_name = {f.name: f for f in FEATURES}
    with Session(engine) as s:
        for key in keys:
            name = LEGACY_SETTINGS[key]
            state = "on" if raw[key] is True else "off"
            note = f"migrated from the setting `{key}`"
            row = s.get(ToggleRow, name)
            if row is None:
                _create(s, by_name[name], state, "migration", note)
            elif row.state != state:  # a downgrade wrote the setting back: the setting is the newer value
                _add_history(s, name, "migration", row.state, state, note)
                row.state, row.changed_at, row.changed_by = state, _now(), "migration"
                s.add(row)
        s.commit()
    set_setting(engine, GLOBAL_SETTINGS_KEY, {k: v for k, v in raw.items() if k not in LEGACY_SETTINGS})
    clear_cache()
    return keys


def downgrade_settings(engine: Engine) -> list[str]:
    """The reverse of `migrate_settings`, for a rollback to a build that still reads the settings: write every
    migrated toggle's state back as its `GlobalSettings` boolean. The toggle tables stay. Returns the keys written."""
    from .settings import get_setting, set_setting

    raw = get_setting(engine, GLOBAL_SETTINGS_KEY)
    raw = dict(raw) if isinstance(raw, dict) else {}
    with Session(engine) as s:
        states = {r.name: r.state == "on" for r in s.exec(select(ToggleRow)).all()}
    written = []
    for key, name in LEGACY_SETTINGS.items():
        if name in states:
            raw[key] = states[name]
            written.append(key)
    set_setting(engine, GLOBAL_SETTINGS_KEY, raw)
    return written


def startup(engine: Engine) -> None:
    """Called when a home DB is first opened."""
    migrate_settings(engine)
    sync_registry(engine)
    init_seen(engine)  # after the sync: what exists on the first start is not "new"


# ---- "new since the Toggles page was last opened" ---------------------------------------------------------


def new_features(home: Any = None) -> list[str]:
    """Declared toggles created after the Toggles page was last opened. Before it was ever opened: none are new
    (the first visit just marks everything seen)."""
    from .settings import get_setting

    engine = _engine(home)
    seen = get_setting(engine, SEEN_KEY)
    if not isinstance(seen, str):
        return []
    declared = _declared()
    with Session(engine) as s:
        rows = s.exec(select(ToggleRow)).all()
    return [r.name for r in rows if r.name in declared and r.created_at > seen]


def mark_seen(home: Any = None) -> None:
    from .settings import set_setting

    set_setting(_engine(home), SEEN_KEY, _now())


def init_seen(engine: Engine) -> None:
    """Startup on a home that never opened the Toggles page: the first-time marker is "now" so toggles that exist
    already are not announced as new."""
    from .settings import get_setting, set_setting

    if get_setting(engine, SEEN_KEY) is None:
        set_setting(engine, SEEN_KEY, _now())


def cleanup_age_ok(row: FeatureRow, now: datetime | None = None) -> bool:
    from . import toggles as tg

    return tg.cleanup_eligible(
        tg.ToggleView(name=row.name, state=row.state, changed_at=row.changed_at), now or datetime.now(timezone.utc)
    )
