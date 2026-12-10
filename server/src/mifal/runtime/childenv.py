"""The environment of the commands mifal starts (checks, setup, installs, agents).

`mifal serve` marks its own process with a few variables (it is the UI process, it runs with --reload, the host it is
bound to). Children must not inherit them: a repo's own test suite then believes it is that process. For mifal
itself this started the self-updater inside the tests and turned on the Host check (issues #26 and #28).
"""

from __future__ import annotations

import os

#: set by `mifal serve` on itself (cli.py): self_update.HOST_ENV, self_update.RELOAD_ENV, app.BIND_HOST_ENV
PROCESS_MARKERS = ("MIFAL_UI_PROCESS", "MIFAL_RELOAD", "MIFAL_BIND_HOST")


def child_environ(extra: dict[str, str] | None = None) -> dict[str, str]:
    """mifal's environment without its process markers, plus `extra` (which may set them on purpose)."""
    env = {k: v for k, v in os.environ.items() if k not in PROCESS_MARKERS}
    env.update(extra or {})
    return env


def masked_markers() -> dict[str, str]:
    """For a child whose environment is merged over mifal's (the agent SDK): blank markers read as unset."""
    return {k: "" for k in PROCESS_MARKERS if k in os.environ}
