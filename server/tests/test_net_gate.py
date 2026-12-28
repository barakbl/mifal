"""Auto-merge guard for net PRs (R43): net folder only, 3 passes, black-box lint, exactly one reviewer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from types import SimpleNamespace

from mifal import net_gate
from mifal.schemas import ChildTicket, NetLoopState

FOLDER = "e2e/net"
SHA = "abc123"
OK_SPEC = "import { test } from '@playwright/test';\n"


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
    def __init__(self, files: list[str], reviews: list | None = None, head: str = SHA, fail: bool = False) -> None:
        self.files, self.head, self.fail = files, head, fail
        self.reviews = reviews if reviews is not None else [_review("a", "APPROVED")]

    def get_pr(self, n: int):
        if self.fail:
            raise RuntimeError("github is down")
        return SimpleNamespace(head_sha=self.head)

    def list_pr_files(self, n: int) -> list[str]:
        return self.files

    def list_reviews(self, n: int):
        return self.reviews


def _review(author: str, state: str, sha: str = SHA):
    return SimpleNamespace(author=author, state=state, commit_id=sha)


def _reader(texts: dict[str, str]):
    return lambda root, sha, n: (lambda path: texts.get(path))


def _record(project, passes: int | None = 3, sha: str = SHA) -> None:
    d = project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    state = NetLoopState(issue=1, children=[ChildTicket(issue=7, kind="scenario")])
    (d / "1.loop.json").write_text(state.model_dump_json(), encoding="utf-8")
    if passes is not None:
        (d / "7.passes").write_text(json.dumps({"passes": passes, "sha": sha}), encoding="utf-8")


def _gate(project, gh, texts=None):
    return net_gate.merge_gate(project, gh, 7, 70, reader=_reader({f"{FOLDER}/a.spec.ts": OK_SPEC} if texts is None else texts))


def test_merge_gate_only_judges_children_in_the_loop_record(project) -> None:
    assert _gate(project, _Gh([f"{FOLDER}/a.spec.ts"])) is None  # no loop record: untouched
    _record(project)
    assert net_gate.merge_gate(project, _Gh([]), 8, 80) is None  # an ordinary ticket
    good = _gate(project, _Gh([f"{FOLDER}/a.spec.ts"]))
    assert good is not None and good.ok
    bad = _gate(project, _Gh([f"{FOLDER}/a.spec.ts", "README.md"]))
    assert bad is not None and not bad.ok


def test_the_gate_reads_the_pr_live_and_fails_closed(project) -> None:
    files = [f"{FOLDER}/a.spec.ts"]
    _record(project, passes=2)
    assert not _gate(project, _Gh(files)).ok  # 2 passes
    _record(project, passes=3, sha="old")
    assert not _gate(project, _Gh(files)).ok  # the passes were run on another head
    _record(project)
    assert not _gate(project, _Gh(files, [_review("a", "APPROVED", "old")])).ok  # approval of a stale head
    assert not _gate(project, _Gh(files, [_review("a", "APPROVED"), _review("b", "APPROVED")])).ok  # two reviewers
    assert _gate(project, _Gh(files, [_review("a", "APPROVED", "old"), _review("a", "APPROVED")])).ok
    assert not _gate(project, _Gh(files, [_review("a", "APPROVED"), _review("a", "CHANGES_REQUESTED")])).ok
    assert not _gate(project, _Gh(files, fail=True)).ok  # a read error never falls back to the ordinary rules
    assert not _gate(project, _Gh(files), texts={}).ok  # the file at the head cannot be read
    bad = _gate(project, _Gh(files), texts={files[0]: "import { x } from '../../src/x';\n"})
    assert not bad.ok and "imports app code" in bad.reasons[0]  # linted at the PR head, not the checkout


@pytest.mark.parametrize("rel,text", [
    ("a.spec.ts", "import x from '../app/x';"),
    ("a.spec.ts", "import x from '../../x';"),
    ("a.spec.ts", "const x = require('../server/x');"),
    ("a.spec.ts", "const x = await import('../x');"),
    ("sub/a.spec.ts", "import x from '../../app/x';"),
    ("a.spec.ts", "import x from '~/x';"),
    ("a.spec.ts", "import x from '@/x';"),
    ("a.spec.ts", "import x from '@app/x';"),
    ("a.py", "from .. import x"),
    ("a.py", "import mifal.core"),
    ("a.py", "from app.x import y"),
    ("sub/a.py", "from ... import x"),
])
def test_lint_flags_imports_that_leave_the_net_folder(rel: str, text: str) -> None:
    assert len(net_gate.lint_text(rel, text)) == 1


@pytest.mark.parametrize("rel,text", [
    ("sub/a.spec.ts", "import h from '../harness/h';"),
    ("a.spec.ts", "import h from './helpers';"),
    ("a.spec.ts", "import { test } from '@playwright/test';"),
    ("a.py", "from . import h"),
    ("a.py", "import pytest"),
    ("sub/a.py", "from ..h import x"),
])
def test_lint_passes_imports_that_stay_in_the_net_folder(rel: str, text: str) -> None:
    assert net_gate.lint_text(rel, text) == []


def _run(project, issue: int, *, status: str = "succeeded", sha: str = SHA, verdicts: tuple = ("approve",)) -> None:
    from mifal.runtime.paths import RuntimePaths
    from mifal.schemas import RunRecord, StepRecord

    steps = [StepRecord(id=f"0{i}-review", index=i, node_id=f"n{i}", node_type="agent", node_name="Code review", verdict=v)  # type: ignore[arg-type]
             for i, v in enumerate(verdicts, start=1)]
    record = RunRecord(ticket=str(issue), seq=1, kind="issue", created_at="t", status=status, verified_sha=sha, steps=steps)  # type: ignore[arg-type]
    path = RuntimePaths(project).run_json(str(issue), 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(), encoding="utf-8")


def test_mifals_own_code_review_on_the_current_head_is_the_approval(project) -> None:
    files = [f"{FOLDER}/a.spec.ts"]
    _record(project)
    no_review = _Gh(files, [])
    assert not _gate(project, no_review).ok  # no GitHub review and no run: nothing approved it
    _run(project, 7)
    assert _gate(project, no_review).ok
    _run(project, 7, sha="old")
    assert not _gate(project, no_review).ok  # it reviewed another head
    _run(project, 7, verdicts=("request_changes", "approve"))
    assert _gate(project, no_review).ok  # the last verdict counts: the Coder fixed it
    _run(project, 7, verdicts=("approve", "request_changes"))
    assert not _gate(project, no_review).ok
    _run(project, 7, status="failed")
    assert not _gate(project, no_review).ok
