"""Safety net core: `net:` config, surface inventory, adapters, harness plan, survey (R30, R38 to R42, R45)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mifal.net_config import NetConfigError, load_net_config, parse_net_config
from mifal.net_harness import MANIFEST, pick_strategy, plan_harness
from mifal.net_surface import adapter_for, scan_surfaces, scenario_tags, source_files, surface_id
from mifal.net_survey import propose_budget, run_survey


def _repo(root: Path) -> Path:
    (root / "app").mkdir()
    (root / "app" / "api.py").write_text(
        'from fastapi import APIRouter\nr = APIRouter()\n@r.get("/items")\ndef items(): ...\n'
        '@r.post("/items")\ndef add(): ...\nURL = "https://api.stripe.com/v1"\n', encoding="utf-8")
    (root / "app" / "cli.py").write_text('@cli.command("sync")\ndef sync(): ...\n', encoding="utf-8")
    return root


def test_config_defaults_and_overrides() -> None:
    cfg = load_net_config({})
    assert (cfg.targets.surface, cfg.targets.reach, cfg.targets.mutation) == (100, 90, 80)
    assert (cfg.plateau_rounds, cfg.plateau_gain, cfg.budget_usd, cfg.cap, cfg.folder) == (2, 1.0, 50.0, 3, "e2e/net")
    cfg = load_net_config({"net": {"cap": 5, "targets": {"reach": 70}, "unknown": 1}})
    assert cfg.cap == 5 and cfg.targets.reach == 70 and cfg.targets.surface == 100


@pytest.mark.parametrize("raw", [{"cap": 0}, {"targets": {"reach": 101}}, {"budget_usd": -1}, "x"])
def test_config_bad_value_is_a_clear_error(raw) -> None:
    with pytest.raises(NetConfigError, match="net"):
        parse_net_config(raw)


def test_surface_inventory_by_kind_and_ids(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    items = scan_surfaces(root, source_files(root), "e2e/net")
    kinds = {i.id: i.kind for i in items}
    assert kinds["http_route:/items"] == "http_route"
    assert kinds["cli_command:sync"] == "cli_command"
    assert kinds["outside_call:api.stripe.com"] == "outside_call"
    assert {i.status for i in items} == {"missing"}
    assert surface_id("http_route", "/Items ") == "http_route:/items"


def test_scenario_tags_mark_surfaces_covered(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    net = root / "e2e" / "net"
    net.mkdir(parents=True)
    (net / "items.spec.ts").write_text("// @surface:http_route:/items\ntest('x', () => {})\n", encoding="utf-8")
    assert scenario_tags(net) == {"http_route:/items"}
    status = {i.id: i.status for i in scan_surfaces(root, source_files(root), "e2e/net")}
    assert status["http_route:/items"] == "covered" and status["cli_command:sync"] == "missing"


def test_scope_paths_limit_the_scan(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    items = scan_surfaces(root, source_files(root), "e2e/net", ["app/cli.py"])
    assert [i.id for i in items] == ["cli_command:sync"]


def test_adapters_python_and_ts_js_only() -> None:
    for lang in ("python", "typescript", "javascript"):
        a = adapter_for(lang)
        assert a.reach_available and a.mutation_available
    assert adapter_for("python").tool == "coverage.py" and adapter_for("typescript").tool == "istanbul"
    go = adapter_for("go")
    assert not go.reach_available and not go.mutation_available


def test_one_harness_per_repo(tmp_path: Path) -> None:
    cfg = load_net_config({})
    assert plan_harness(tmp_path, cfg).action == "build"
    h = tmp_path / "e2e" / "net" / "harness"
    h.mkdir(parents=True)
    (h / MANIFEST).write_text("{}", encoding="utf-8")
    assert plan_harness(tmp_path, cfg).action == "reuse"


def test_outside_service_strategy_order() -> None:
    assert pick_strategy(True) == "repo_fake_mode"
    assert pick_strategy(False) == "record_replay_proxy"
    assert pick_strategy(False, proxiable=False) == "hand_written_fake"


def test_survey_ready_failed_and_unsupported_language(tmp_path: Path) -> None:
    cfg = load_net_config({})
    assert run_survey(tmp_path, cfg).reason  # empty repo: failed
    root = _repo(tmp_path)
    s = run_survey(root, cfg)
    assert not s.reason and s.counts["http_route"] == 1
    assert s.outside_services[0].strategy == "record_replay_proxy"
    assert s.harness and s.harness.action == "build" and s.budget_usd == 10.0
    (root / "main.go").write_text('r.GET("/x")\n', encoding="utf-8")
    assert {g.language: g.reach_available for g in run_survey(root, cfg).languages} == {"python": True, "go": False}


def test_budget_proposal_follows_surface_size() -> None:
    assert propose_budget(0, 50.0) == 50.0
    assert propose_budget(4, 50.0) == 10.0
    assert propose_budget(100, 50.0) == 50.0
    assert propose_budget(9999, 50.0) == 200.0
