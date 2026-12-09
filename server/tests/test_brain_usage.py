"""Issue #225: which brain notes a step was shown, opened and cited (`brain.json`), the real-search rule, the
per-note counters and their rebuild from the step folders."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlmodel import SQLModel

from mifal import brain
from mifal.brain import Vault
from mifal.db import make_engine
from mifal.runtime import brain_usage
from mifal.runtime.executor import BrainShown, RunExecutor
from mifal.runtime.redact import Redactor
from mifal.runtime.roles import brain_search_prefix

A = "acme/app"


def tool(name: str, **inp: object) -> dict:
    return {"kind": "tool_use", "tool": name, "input": inp}


def bash(cmd: str) -> dict:
    return tool("Bash", command=cmd)


def write_trace(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps({"seq": i, "ts": "t", **e}) for i, e in enumerate(entries)) + "\n")


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    v = Vault(brain_dir).ensure()
    for rel in ("repos/acme/app/gotchas/uv.md", "repos/acme/app/_hub.md", "topics/pytest.md"):
        p = v.path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\ntype: gotcha\n---\n# T\n\nbody\n")
    return v


@pytest.fixture
def engine(tmp_path: Path):
    from mifal.db import REPO_TABLES

    e = make_engine(tmp_path / "db.sqlite")
    SQLModel.metadata.create_all(e, tables=REPO_TABLES)
    return e


# ---- search detection ------------------------------------------------------------------------------


@pytest.mark.parametrize("command", [
    'mifal brain search "x" --repo a/b --vault /v',
    'python -m mifal brain search "x" --repo a/b',
    'python3 -m mifal brain search x',
    f'{brain_search_prefix()} "uv" --repo a/b',
    'cd /w && /usr/bin/python -m mifal brain search "x" | head -5',
    'FOO=1 uv run mifal brain search x',
])
def test_a_real_search_command_counts(command: str) -> None:
    assert brain_usage.is_search(bash(command))
    assert brain_usage.count_searches([bash(command)]) == 1


@pytest.mark.parametrize("entry", [
    tool("Edit", file_path="/r/a.py", new_string="run `mifal brain search` to look"),
    tool("Write", file_path="/r/a.md", content="mifal brain search"),
    tool("Grep", pattern="mifal brain search", path="/r"),
    bash('grep -rn "mifal brain search" server/'),
    bash('echo "python -m mifal brain search x"'),
    bash("echo mifal brain search"),
    bash('git commit -m "mifal brain search counter"'),
    {"kind": "tool_result", "tool": "Bash", "text": "mifal brain search"},
    {"kind": "tool_use", "tool": "Bash", "input": "mifal brain search"},
])
def test_words_of_a_search_are_not_a_search(entry: dict) -> None:
    assert not brain_usage.is_search(entry)


def test_an_unbalanced_quote_does_not_crash() -> None:
    assert brain_usage.is_search(bash("mifal brain search 'unclosed")) in (True, False)


# ---- opened and cited ------------------------------------------------------------------------------


def test_opened_notes_from_read_and_bash(vault: Vault) -> None:
    v = vault.path
    entries = [
        tool("Read", file_path=f"{v}/repos/acme/app/gotchas/uv.md"),
        tool("Read", file_path=f"{v}/repos/acme/app/gotchas/uv.md"),
        bash(f"cat {v}/topics/pytest.md"),
        bash(f"grep -rn uv {v}/topics/pytest.md"),  # a search of the files is not an open
        tool("Read", file_path=f"{v}/raw/runs/x.md"),
        tool("Read", file_path=f"{v}/.index.db"),
        tool("Read", file_path="/work/src/a.py"),
        tool("Read", file_path=f"{v}-other/topics/pytest.md"),
    ]
    assert brain_usage.opened_notes(entries, v) == ["repos/acme/app/gotchas/uv", "topics/pytest"]


def test_trace_entries_ignore_results_and_broken_lines(tmp_path: Path) -> None:
    t = tmp_path / "trace.jsonl"
    write_trace(t, [bash("ls"), {"kind": "tool_result", "tool": "Bash", "text": "x"}])
    t.write_text(t.read_text() + "not json\n")
    assert [e["input"]["command"] for e in brain_usage.trace_entries(t)] == ["ls"]
    assert brain_usage.trace_entries(tmp_path / "missing.jsonl") == []


def test_cited_notes_must_exist(vault: Vault) -> None:
    text = "Used [[repos/acme/app/gotchas/uv]] and topics/pytest.md, not [[nope/missing]] or [[topics/pytest|alias]]."
    assert brain_usage.cited_notes(text, vault.path) == ["repos/acme/app/gotchas/uv", "topics/pytest"]
    assert brain_usage.cited_notes("nothing here", vault.path) == []


def test_menu_ids() -> None:
    menu = "- [[repos/a/b/gotchas/x]] (gotcha): one\n- [[topics/y]] (topic): two\n…and 3 more: search [[not/a/line]]"
    assert brain_usage.menu_ids(menu) == ["repos/a/b/gotchas/x", "topics/y"]


# ---- counters and rebuild --------------------------------------------------------------------------


def make_step(root: Path, ticket: str, step: str, vault: Vault, *, brain_json: bool, opened: str | None) -> dict:
    d = root / ticket / "runs" / "1" / "steps" / step
    entries = [bash("ls")]
    if opened:
        entries.append(tool("Read", file_path=f"{vault.path}/{opened}.md"))
    write_trace(d / "trace.jsonl", entries)
    out = "see [[topics/pytest]]"
    (d / "output.md").write_text(out)
    data = brain_usage.build(vault.path, d / "trace.jsonl", out, ["topics/pytest", "repos/acme/app/gotchas/uv"], [])
    if brain_json:
        (d / "brain.json").write_text(json.dumps(data))
    return data


def rows(engine) -> dict[str, tuple]:
    return {k: (r.shown, r.inlined, r.opened, r.cited, r.last_used is not None)
            for k, r in brain_usage.counters(engine).items()}


def test_apply_adds_one_per_step_and_note(vault: Vault, engine, tmp_path: Path) -> None:
    root = tmp_path / "runtime"
    d1 = make_step(root, "1", "01-coder", vault, brain_json=True, opened="topics/pytest")
    d2 = make_step(root, "1", "02-review", vault, brain_json=True, opened=None)
    for d in (d1, d2):
        brain_usage.apply(engine, d, datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert rows(engine) == {
        "topics/pytest": (2, 0, 1, 2, True),
        "repos/acme/app/gotchas/uv": (2, 0, 0, 0, False),  # shown only: no last_used
    }


def test_rebuild_gives_the_same_counters_from_the_files(vault: Vault, engine, tmp_path: Path) -> None:
    root = tmp_path / "runtime"
    for i, opened in enumerate(("topics/pytest", None), 1):
        brain_usage.apply(engine, make_step(root, "1", f"0{i}-s", vault, brain_json=True, opened=opened))
    live = rows(engine)
    assert brain_usage.rebuild(engine, root, vault.path) == 2
    assert rows(engine) == live
    assert brain_usage.rebuild(engine, root, vault.path) == 2  # idempotent
    assert rows(engine) == live


def test_rebuild_reads_a_step_with_only_a_trace(vault: Vault, engine, tmp_path: Path) -> None:
    root = tmp_path / "runtime"
    make_step(root, "2", "01-coder", vault, brain_json=False, opened="repos/acme/app/gotchas/uv")
    assert brain_usage.rebuild(engine, root, vault.path) == 1
    assert rows(engine) == {
        "repos/acme/app/gotchas/uv": (0, 0, 1, 0, True),
        "topics/pytest": (0, 0, 0, 1, True),
    }
    assert brain_usage.rebuild(engine, root, None) == 0 and rows(engine) == {}  # no vault: nothing to read


def test_rebuild_survives_a_broken_brain_json(vault: Vault, engine, tmp_path: Path) -> None:
    root = tmp_path / "runtime"
    d = root / "3" / "runs" / "1" / "steps" / "01-x"
    d.mkdir(parents=True)
    (d / "brain.json").write_text("{not json")
    assert brain_usage.rebuild(engine, root, vault.path) == 0


# ---- the executor writes brain.json ----------------------------------------------------------------


def executor_stub(engine) -> SimpleNamespace:
    return SimpleNamespace(redactor=Redactor(), env=SimpleNamespace(engine=engine))


def test_brain_json_has_the_five_fields_and_updates_the_counters(vault: Vault, engine, tmp_path: Path) -> None:
    step_dir = tmp_path / "step"
    write_trace(step_dir / "trace.jsonl", [
        bash('python -m mifal brain search "uv"'),
        tool("Read", file_path=f"{vault.path}/repos/acme/app/gotchas/uv.md"),
        tool("Edit", file_path="/r/x.py", new_string="mifal brain search"),
    ])
    step = SimpleNamespace(id="01-coder", files=SimpleNamespace(brain=None))
    shown = BrainShown(vault=str(vault.path), shown=["repos/acme/app/gotchas/uv", "topics/pytest"], inlined=["topics/pytest"])
    RunExecutor._record_brain(executor_stub(engine), step, step_dir, shown, "Done, per [[topics/pytest]].", None)  # type: ignore[arg-type]
    data = json.loads((step_dir / "brain.json").read_text())
    assert data == {
        "shown": ["repos/acme/app/gotchas/uv", "topics/pytest"], "inlined": ["topics/pytest"],
        "opened": ["repos/acme/app/gotchas/uv"], "cited": ["topics/pytest"], "searches": 1,
    }
    assert step.files.brain == "brain.json"
    assert rows(engine) == {
        "repos/acme/app/gotchas/uv": (1, 0, 1, 0, True),
        "topics/pytest": (1, 1, 0, 1, True),
    }


def test_brain_shown_is_none_without_a_brain_section() -> None:
    stub = SimpleNamespace()
    assert RunExecutor._brain_shown(stub, {"brain_vault": "", "brain_menu": ""}) is None  # type: ignore[arg-type]
    got = RunExecutor._brain_shown(  # type: ignore[arg-type]
        stub, {"brain_vault": "/v", "brain_menu": "- [[topics/a]] (topic): x", "brain_hub": "hub", "brain_repo": A},
        [("topics/b", "body")],
    )
    assert got == BrainShown(vault="/v", shown=["topics/a", f"repos/{A}/_hub"], inlined=["topics/b"])


def test_a_failing_recorder_does_not_raise(vault: Vault, tmp_path: Path) -> None:
    stub = SimpleNamespace(redactor=Redactor(), env=SimpleNamespace(engine=None))
    step = SimpleNamespace(id="s", files=SimpleNamespace(brain=None))
    RunExecutor._record_brain(stub, step, tmp_path, BrainShown(vault=str(vault.path)), "", None)  # type: ignore[arg-type]


def test_cited_text_is_the_rendered_verdict_for_a_reviewer() -> None:
    from mifal.runtime.executor import _final_text
    from mifal.schemas import VerdictOutput

    verdict = VerdictOutput(verdict="approve", summary="Fine, see [[topics/pytest]].")
    result = SimpleNamespace(text="")
    assert "[[topics/pytest]]" in _final_text(result, verdict)  # type: ignore[arg-type]
    assert _final_text(SimpleNamespace(text="plain"), None) == "plain"  # type: ignore[arg-type]


def test_cited_text_is_the_diagnosis_for_a_repair_step() -> None:
    from mifal.runtime.executor import _final_text
    from mifal.schemas import RepairOutput

    out = RepairOutput(diagnosis_md="The pin is stale, see [[topics/pytest]].")
    assert _final_text(SimpleNamespace(text="chatter"), out) == "The pin is stale, see [[topics/pytest]]."  # type: ignore[arg-type]
