"""The e2e fixtures are written by the account mifal runs as (#1471).

A ticket of another author asks for the owner's OK before it starts, so the phone audit's seed (it moves fake tickets to
Ready and waits for their runs) never finished when the fake GitHub said `octocat` wrote them. The fixtures must say the
viewer wrote them, which is what a real owner's tickets look like.
"""
import re
from pathlib import Path

E2E = Path(__file__).resolve().parents[2] / "web" / "e2e"


def test_e2e_tickets_are_written_by_the_viewer():
    config = (E2E / "e2e-config.ts").read_text()
    viewer = re.search(r"export const VIEWER = '([^']+)'", config)
    assert viewer, "e2e-config.ts must export VIEWER"
    setup = (E2E / "global-setup.ts").read_text()
    helpers = (E2E / "helpers.ts").read_text()
    assert "author: VIEWER" in setup and f"viewer_login: VIEWER" in setup
    assert "author = VIEWER" in helpers
    assert "author: 'octocat'" not in helpers and "'octocat', 'dana'" not in setup
