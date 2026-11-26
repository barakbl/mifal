"""Entry IDs: stable sha ids for log lines, run events and trace entries, refs between them, lookup by ID."""

from __future__ import annotations

import json
import logging

import pytest

from mifal import entries, logs
from mifal.ids import entry_id, parse_ref
from mifal.runtime.redact import Redactor
from mifal.runtime.trace import TraceWriter, last_trace_ref, read_trace
from mifal.schemas import Finding, TraceEntry


def test_entry_id_is_stable_short_and_content_sensitive():
    a = entry_id("tr", "x", 1, "hi")
    assert a == entry_id("tr", "x", 1, "hi")
    assert len(a) == 12 and int(a, 16) >= 0
    assert a != entry_id("tr", "x", 2, "hi") and a != entry_id("ev", "x", 1, "hi")
    with pytest.raises(ValueError):
        entry_id("nope")


def test_parse_ref():
    assert parse_ref("tr:0123456789ab") == ("tr", "0123456789ab")
    for bad in ("tr:xyz", "0123456789ab", "zz:0123456789ab", "tr:0123456789ABC"):
        with pytest.raises(ValueError):
            parse_ref(bad)


def test_trace_entries_get_unique_ids_and_results_ref_their_tool_use(tmp_path):
    step = tmp_path / "t" / "runs" / "1" / "steps" / "01-coder"
    w = TraceWriter(step, Redactor({}))
    w.sink(TraceEntry(seq=0, ts="", kind="text", text="same"))
    w.sink(TraceEntry(seq=0, ts="", kind="text", text="same"))
    w.sink(TraceEntry(seq=0, ts="", kind="tool_use", tool="Bash", tool_use_id="u1", input={"command": "ls"}))
    w.sink(TraceEntry(seq=0, ts="", kind="tool_result", tool_use_id="u1", text="ok"))
    w.close()
    entries_, _ = read_trace(step / "trace.jsonl")
    ids = [e.id for e in entries_]
    assert all(ids) and len(set(ids)) == 4
    assert entries_[3].refs == [f"tr:{ids[2]}"]
    assert entries_[0].refs is None
    assert last_trace_ref(step / "trace.jsonl") == f"tr:{ids[3]}"


def test_old_trace_lines_without_id_still_parse(tmp_path):
    p = tmp_path / "trace.jsonl"
    p.write_text(json.dumps({"seq": 0, "ts": "t", "kind": "text", "text": "x"}) + "\n")
    entries_, _ = read_trace(p)
    assert entries_[0].id is None
    assert last_trace_ref(p) is None


def test_log_lines_have_ids_and_filter_by_id(tmp_path):
    fmt = logs.JsonFormatter()
    rec = logging.LogRecord("mifal.x", logging.INFO, __file__, 1, "hi", (), None)
    rec.repo = "tvil"
    rec.refs = ["ev:0123456789ab"]
    e = json.loads(fmt.format(rec))
    assert len(e["id"]) == 12 and e["refs"] == ["ev:0123456789ab"]
    assert json.loads(fmt.format(rec))["id"] == e["id"]
    d = tmp_path / "logs"
    d.mkdir()
    other = dict(e, id="aaaaaaaaaaaa", message="other", refs=[])
    (d / "tvil.log").write_text(json.dumps(e) + "\n" + json.dumps(other) + "\n")
    got, _ = logs.read_logs(tmp_path, "tvil", id=e["id"])
    assert [x["message"] for x in got] == ["hi"]
    by_ref, _ = logs.read_logs(tmp_path, "tvil", id="0123456789ab")  # lines that reference an id match too
    assert [x["id"] for x in by_ref] == [e["id"]]
    assert logs.read_logs(tmp_path, "tvil", id="bbbbbbbbbbbb")[0] == []


def test_find_entry_trace_event_and_log(tmp_path):
    from mifal.config import load_project
    from mifal.runtime.paths import RuntimePaths
    from mifal.runtime.runindex import append_event

    root = tmp_path / "repo"
    (root / ".mifal").mkdir(parents=True)
    (root / ".mifal" / "config.yaml").write_text("name: demo\n")
    paths = RuntimePaths(load_project(root))
    w = TraceWriter(paths.step_dir("5", 1, "01-coder"), Redactor({}))
    w.sink(TraceEntry(seq=0, ts="", kind="text", text="hello"))
    w.close()
    tr = last_trace_ref(paths.step_dir("5", 1, "01-coder") / "trace.jsonl")
    ev_id = append_event(paths, "5", 1, "info", "did a thing", refs=[tr])
    got = entries.find_entry(tmp_path, "demo", paths, tr)
    assert got and got["entry"]["text"] == "hello"
    assert got["where"] == {"ticket": "5", "seq": 1, "step": "01-coder", "line": 0}
    ev = entries.find_entry(tmp_path, "demo", paths, f"ev:{ev_id}")
    assert ev and ev["entry"]["refs"] == [tr] and ev["where"]["seq"] == 1
    assert entries.find_entry(tmp_path, "demo", paths, "tr:000000000000") is None
    with pytest.raises(ValueError):
        entries.find_entry(tmp_path, "demo", paths, "junk")


def test_finding_evidence_roundtrips_and_renders():
    from mifal.runtime.brief import EVIDENCE_RULE, _finding_line

    f = Finding(severity="blocking", summary="bug", evidence=["a.py:3", "`pytest` → fail"])
    assert Finding.model_validate_json(f.model_dump_json()).evidence == f.evidence
    assert "Evidence: a.py:3; `pytest` → fail" in _finding_line(1, f)
    assert "evidence" in EVIDENCE_RULE
    assert Finding(severity="blocking", summary="x").evidence == []
