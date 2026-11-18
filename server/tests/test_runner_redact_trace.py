from __future__ import annotations

import json
from pathlib import Path

import pytest

from mifal.runtime.redact import REDACTED, Redactor
from mifal.runtime.trace import TraceWriter, read_trace
from mifal.schemas import TraceEntry

R = Redactor(env={})


@pytest.mark.parametrize("secret", [
    "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2",
    "gho_" + "a1B2c3D4e5F6g7H8i9J0k1L2",
    "github_pat_11ABCDEFG0123456789_abcdefghijklmnop",
    "sk-ant-api03-AbCdEfGhIjKlMnOp",
    "sk-" + "A" * 32,
    "AKIAIOSFODNN7EXAMPLE",
    "xoxb-123456789012-abcdefghij",
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----",
])
def test_patterns_redacted(secret: str) -> None:
    out = R.text(f"before {secret} after")
    assert secret not in out
    assert out == f"before {REDACTED} after"


def test_bearer_token() -> None:
    assert R.text("Authorization: Bearer abcdef0123456789abcdef") == f"Authorization: {REDACTED}"


def test_unterminated_pem_is_redacted_to_end() -> None:
    assert R.text("x -----BEGIN PRIVATE KEY-----\nabc").endswith(REDACTED)


def test_env_values_longest_first_and_filtering() -> None:
    r = Redactor(env={
        "MY_TOKEN": "supersecret", "DB_PASSWORD": "supersecret-and-longer", "HOME": "/Users/someone/long",
        "SHORT_KEY": "abc", "OTHER": "notasecretvalue",
    })
    assert r.text("a supersecret-and-longer b supersecret c") == f"a {REDACTED} b {REDACTED} c"
    assert r.text("/Users/someone/long abc notasecretvalue") == "/Users/someone/long abc notasecretvalue"


def test_defaults_to_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIFAL_TEST_SECRET", "hunter2hunter2")
    assert Redactor().text("pw=hunter2hunter2") == f"pw={REDACTED}"


def test_no_false_positives() -> None:
    code = (
        "def risk_assessment(task_id): return sk_list[0]\n"
        "ghost_town = 'ghp_short'\nsk-learn is a library; the bearer of news\n"
        "https://github.com/acme/widgets/pull/12 AKIA is a prefix\nask-anything = 3\n"
    )
    assert R.text(code) == code


def test_obj_deep_and_write_text(tmp_path: Path) -> None:
    tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    out = R.obj({"a": [tok, {"b": f"x {tok}"}], "n": 3, tok: "k"})
    assert out == {"a": [REDACTED, {"b": f"x {REDACTED}"}], "n": 3, tok: "k"}
    p = tmp_path / "d" / "f.txt"
    R.write_text(p, f"t={tok}")
    assert p.read_text() == f"t={REDACTED}"


def entry(kind: str = "text", **kw) -> TraceEntry:
    return TraceEntry(seq=0, ts="", kind=kind, **kw)  # type: ignore[arg-type]


def test_trace_writer_assigns_seq_ts_and_calls_back(tmp_path: Path) -> None:
    seen: list[int] = []
    w = TraceWriter(tmp_path / "s", R, on_line=seen.append)
    for i in range(3):
        w.sink(entry(text=f"t{i}"))
    assert w.lines == 3 and seen == [1, 2, 3]
    w.close()
    lines = (tmp_path / "s" / "trace.jsonl").read_text().splitlines()
    parsed = [json.loads(line) for line in lines]
    assert [p["seq"] for p in parsed] == [0, 1, 2]
    assert all(p["ts"] for p in parsed)


def test_trace_writer_keeps_given_ts_and_redacts(tmp_path: Path) -> None:
    tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    w = TraceWriter(tmp_path, R)
    w.sink(TraceEntry(seq=9, ts="2026-01-01T00:00:00+00:00", kind="tool_use", tool="Bash",
                      input={"command": f"echo {tok}"}, data={"k": tok}))
    w.close()
    [e], _ = read_trace(tmp_path / "trace.jsonl")
    assert e.seq == 0 and e.ts.startswith("2026-01-01")
    assert tok not in json.dumps(e.model_dump())


def test_trace_writer_truncates_big_tool_results(tmp_path: Path) -> None:
    w = TraceWriter(tmp_path, R)
    w.sink(entry(text="hi"))
    big = "x" * 40_000 + "é"
    w.sink(entry("tool_result", tool="Bash", tool_use_id="1", text=big))
    w.sink(entry("tool_result", tool="Bash", tool_use_id="2", text="y" * 1000))
    w.close()
    es, nxt = read_trace(tmp_path / "trace.jsonl")
    assert nxt == 3
    assert es[1].truncated and es[1].blob == "blobs/1.txt" and len(es[1].text or "") == 2048
    assert es[1].bytes == len(big.encode())
    assert (tmp_path / "blobs" / "1.txt").read_text() == big
    assert not es[2].truncated and es[2].blob is None


def test_read_trace_offsets_limit_and_partial_line(tmp_path: Path) -> None:
    path = tmp_path / "trace.jsonl"
    assert read_trace(path) == ([], 0)
    w = TraceWriter(tmp_path, R)
    for i in range(5):
        w.sink(entry(text=str(i)))
    w.close()
    es, nxt = read_trace(path, offset=1, limit=2)
    assert [e.text for e in es] == ["1", "2"] and nxt == 3
    es, nxt = read_trace(path, offset=nxt)
    assert [e.text for e in es] == ["3", "4"] and nxt == 5
    with open(path, "a") as fh:
        fh.write('{"seq": 5, "ts": "x", "kind": "te')  # partial, still being written
    es, nxt = read_trace(path, offset=5)
    assert es == [] and nxt == 5
