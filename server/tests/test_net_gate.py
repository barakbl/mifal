"""Auto-merge guard for net PRs (R43): net folder only, 3 passes, black-box lint, exactly one reviewer."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from mifal import net_gate
from mifal.schemas import ChildTicket, NetLoopState

FOLDER = "e2e/net"


def test_a_clean_pr_passes_and_each_rule_refuses() -> None:
    ok = net_gate.check_pr([f"{FOLDER}/a.spec.ts"], FOLDER, 3, [], 1)
    assert ok.ok and ok.reasons == []
    assert not net_gate.check_pr([f"{FOLDER}/a.spec.ts", "src/app.py"], FOLDER, 3, [], 1).ok
    assert not net_gate.check_pr([f"{FOLDER}x/a.spec.ts"], FOLDER, 3, [], 1).ok  # a sibling folder is not the net folder
    assert not net_gate.check_pr([f"{FOLDER}/a.spec.ts"], FOLDER, 2, [], 1).ok
    assert not net_gate.check_pr([f"{FOLDER}/a.spec.ts"], FOLDER, 3, ["a:1: imports app code"], 1).ok
    assert not net_gate.check_pr([f"{FOLDER}/a.spec.ts"], FOLDER, 3, [], 0).ok
    assert not net_gate.check_pr([f"{FOLDER}/a.spec.ts"], FOLDER, 3, [], 2).ok


def test_blackbox_lint_flags_app_imports_only(tmp_path: Path) -> None:
    d = tmp_path / FOLDER
    d.mkdir(parents=True)
    (d / "ok.spec.ts").write_text("import { test } from '@playwright/test';\nimport { login } from './helpers/login';\n", encoding="utf-8")
    (d / "bad.spec.ts").write_text("import { thing } from '../../src/thing';\n", encoding="utf-8")
    (d / "bad.py").write_text("import mifal\n", encoding="utf-8")
    issues = net_gate.blackbox_lint(d)
    assert len(issues) == 2 and any(i.startswith("bad.spec.ts:1") for i in issues) and any(i.startswith("bad.py:1") for i in issues)
    assert net_gate.blackbox_lint(tmp_path / "missing") == []


class _Gh:
    def __init__(self, labels: list[str], files: list[str]) -> None:
        self.labels, self.files = labels, files

    def get_issue(self, n: int):
        return SimpleNamespace(labels=self.labels)

    def list_pr_files(self, n: int) -> list[str]:
        return self.files


def _record(project, passes: int, approvals: int) -> None:
    d = project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    state = NetLoopState(issue=1, children=[ChildTicket(issue=7, kind="scenario", passes_on_base=passes, approvals=approvals)])
    (d / "1.loop.json").write_text(state.model_dump_json(), encoding="utf-8")


def test_merge_gate_only_judges_net_children(project) -> None:
    assert net_gate.merge_gate(project, _Gh(["safety-net-scenario"], []), 7, 70) is None  # no loop record: untouched
    _record(project, 3, 1)
    assert net_gate.merge_gate(project, _Gh(["bug"], []), 7, 70) is None  # an ordinary ticket
    good = net_gate.merge_gate(project, _Gh(["safety-net-scenario"], [f"{FOLDER}/a.spec.ts"]), 7, 70)
    assert good is not None and good.ok
    bad = net_gate.merge_gate(project, _Gh(["safety-net-gap"], [f"{FOLDER}/a.spec.ts", "README.md"]), 7, 70)
    assert bad is not None and not bad.ok
    _record(project, 2, 1)
    assert not net_gate.merge_gate(project, _Gh(["safety-net-scenario"], [f"{FOLDER}/a.spec.ts"]), 7, 70).ok
    assert json.loads((project.mifal_dir / "net" / "1.loop.json").read_text())["children"][0]["passes_on_base"] == 2
