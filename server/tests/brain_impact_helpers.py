"""Seeded step folders and a fixture vault for the brain impact measure (docs/brain.md §12). No agent runs."""

from __future__ import annotations

import json
from pathlib import Path

from mifal import brain, brain_index
from mifal.brain import Vault

R = "acme/app"
BASE = f"repos/{R}/gotchas/"
WARNS = BASE + "warns"  # names `test_alpha`
OTHER = BASE + "other"  # names nothing the checks print


def make_vault(brain_dir: Path, updated: str | None = None) -> Vault:
    v = Vault(brain_dir).ensure()
    meta: dict = {"type": "gotcha", "repos": [R], "sources": []}
    if updated:
        meta["updated"] = updated
    for name, body in (("warns", "# Alpha\n\n`test_alpha` fails when the clock moves."), ("other", "# Other\n\nunrelated words")):
        p = v.path / f"{BASE}{name}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(brain.make_note(meta, body), encoding="utf-8")
    v._commit_all("seed notes")
    brain_index.rebuild(v)
    return v


def _step(index: int, name: str, node: str, *, role: str | None = None, check: bool = False, outcome: str | None = None, at: str = "") -> dict:
    return {
        "id": f"{index:02d}-{name}", "index": index, "node_id": node, "node_type": "check" if check else "agent",
        "node_name": name, "role": role, "status": "succeeded", "outcome": outcome, "finished_at": at, "started_at": at,
        "files": {"stdout": "stdout.log"},
    }


def seed_run(
    root: Path, ticket: str, *, at: str, coder_had: list[str], fix_had: list[str] | None, fail_text: str,
    retry_passes: bool | None, reasons: dict[str, str] | None = None, seq: int = 1,
) -> Path:
    """One run: Coder, a check that fails with `fail_text`, then (with `fix_had` not None) the fix Coder and the next try
    of the check (`retry_passes`). Each Coder's `brain.json` injected the notes `*_had`."""
    run = root / ticket / "runs" / str(seq)
    steps = [
        _step(1, "coder", "n_code", role="coder", outcome="done", at=at),
        _step(2, "tests", "n_tests", check=True, outcome="fail", at=at),
    ]
    if fix_had is not None:
        steps.append(_step(3, "coder", "n_code", role="coder", outcome="done", at=at))
        if retry_passes is not None:
            steps.append(_step(4, "tests", "n_tests", check=True, outcome="pass" if retry_passes else "fail", at=at))
    run.mkdir(parents=True, exist_ok=True)
    (run / "run.json").write_text(json.dumps({"ticket": ticket, "seq": seq, "steps": steps}), encoding="utf-8")
    for s, had in ((steps[0], coder_had), (steps[2] if fix_had is not None else None, fix_had or [])):
        if s is None:
            continue
        d = run / "steps" / s["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "brain.json").write_text(json.dumps({
            "shown": had, "injected": had, "reasons": reasons or {n: "paths" for n in had}, "bytes": 1000,
        }), encoding="utf-8")
    check_dir = run / "steps" / steps[1]["id"]
    check_dir.mkdir(parents=True, exist_ok=True)
    (check_dir / "stdout.log").write_text(fail_text, encoding="utf-8")
    return run


ALPHA_FAIL = "FAILED tests/test_clock.py::test_alpha - assert 1 == 2\n1 failed"
UNWARNED_FAIL = "FAILED tests/test_zeta.py::test_zeta - assert 3 == 4\n1 failed"
