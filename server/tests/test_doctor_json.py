"""`mifal doctor --json`: every check with its result and the command that fixes a failure (#983)."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
from cli_helpers import runner

from mifal import doctor
from mifal.cli import app
from mifal.home import dispose_home_engines
from mifal.schemas import DoctorCheck

REAL_LISTENING = doctor._listening
IDS = ["git", "gh", "gh_auth", "uv", "node", "npm", "claude", "path", "mifal_home", "owner_key", "server", "port"]


@pytest.fixture(autouse=True)
def green(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A machine where every check passes; each test then breaks one thing."""
    home = tmp_path / "home"
    monkeypatch.setenv("MIFAL_HOME", str(home))
    monkeypatch.setenv("MIFAL_FAKE_AGENT", "1")
    from mifal import owner_key

    monkeypatch.delenv(owner_key.OFF_ENV, raising=False)  # the key is on, with its file
    owner_key.load_or_create(home)
    monkeypatch.delenv("MIFAL_FAKE", raising=False)
    monkeypatch.delenv("MIFAL_FAKE_GITHUB", raising=False)
    monkeypatch.setenv("PATH", f"{Path.home() / '.local' / 'bin'}:/usr/bin")
    monkeypatch.setattr(doctor.shutil, "which", lambda b: f"/usr/bin/{b}")
    monkeypatch.setattr(doctor, "_platform", lambda: "macos")
    monkeypatch.setattr(doctor, "git_version", lambda: "2.50")
    monkeypatch.setattr(doctor, "gh_version", lambda: "2.9")
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (True, "me", "Logged in as me"))
    monkeypatch.setattr(doctor, "_tool_version", lambda b: "v22.1.0" if b == "node" else f"{b} 1.0")
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: {"ok": True})
    monkeypatch.setattr(doctor, "_listening", lambda host, port: True)
    monkeypatch.setattr(doctor, "_check_sdk", lambda: (doctor._check("sdk", "SDK", "ok", "sdk"), None))
    monkeypatch.setattr(doctor, "_check_claude_auth", lambda cli: doctor._check("claude_auth", "Login", "ok", "ok"))
    monkeypatch.setattr(doctor, "_check_tailscale", lambda: [])
    yield
    dispose_home_engines()


def run_json(*args: str) -> tuple[int, dict]:
    result = runner.invoke(app, ["doctor", "--json", *args])
    return result.exit_code, json.loads(result.stdout)


def by_id(report: dict) -> dict:
    return {c["id"]: c for c in report["checks"]}


def test_green_machine_follows_the_shape_and_exits_0():
    code, report = run_json()
    assert code == 0
    assert report["schema"] == 1 and report["ok"] is True
    assert [c["id"] for c in report["checks"]][: len(IDS)] == IDS
    for c in report["checks"]:
        assert set(c) == {"id", "ok", "detail", "fix", "fix_needs_person", "docs"}
        assert c["ok"] is True and c["fix"] is None and c["fix_needs_person"] is False
        assert c["docs"] == f"https://mifal.app/agents/troubleshooting.md#{c['id']}"


def test_missing_binary_macos_uses_brew(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda b: None if b == "git" else f"/usr/bin/{b}" if b != "brew" else "/usr/bin/brew")
    monkeypatch.setattr(doctor, "git_version", lambda: None)
    code, report = run_json()
    git = by_id(report)["git"]
    assert code == 1 and report["ok"] is False
    assert git["ok"] is False and git["fix"] == "brew install git" and git["fix_needs_person"] is False


def test_missing_binary_linux_uses_apt_and_needs_a_person(monkeypatch):
    monkeypatch.setattr(doctor, "_platform", lambda: "linux")
    monkeypatch.setattr(doctor.shutil, "which", lambda b: None if b in ("brew", "npm") else f"/usr/bin/{b}")
    code, report = run_json()
    npm = by_id(report)["npm"]
    assert code == 1 and npm["ok"] is False
    assert npm["fix"] == "sudo apt-get install -y npm" and npm["fix_needs_person"] is True


def test_no_package_manager_has_no_fix_and_says_why(monkeypatch):
    monkeypatch.setattr(doctor, "_platform", lambda: "linux")
    monkeypatch.setattr(doctor.shutil, "which", lambda b: None if b in ("brew", "apt-get", "npm") else f"/usr/bin/{b}")
    npm = by_id(run_json()[1])["npm"]
    assert npm["ok"] is False and npm["fix"] is None and "No package manager" in npm["detail"]


def test_old_node_fails(monkeypatch):
    monkeypatch.setattr(doctor, "_tool_version", lambda b: "v18.19.0")
    code, report = run_json()
    node = by_id(report)["node"]
    assert code == 1 and node["ok"] is False and "too old" in node["detail"]
    assert node["fix"] == "brew install node@20"


def test_uv_missing_falls_back_to_the_installer_script(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda b: None if b in ("uv", "brew") else f"/usr/bin/{b}")
    uv = by_id(run_json()[1])["uv"]
    assert uv["ok"] is False and uv["fix"] == "curl -LsSf https://astral.sh/uv/install.sh | sh"


def test_claude_missing(monkeypatch):
    monkeypatch.delenv("MIFAL_FAKE_AGENT")
    monkeypatch.setattr(doctor.shutil, "which", lambda b: None if b == "claude" else f"/usr/bin/{b}")
    claude = by_id(run_json()[1])["claude"]
    assert claude["ok"] is False and claude["fix"] == "npm install -g @anthropic-ai/claude-code"
    assert claude["fix_needs_person"] is False


def test_gh_missing(monkeypatch):
    monkeypatch.setattr(doctor, "gh_version", lambda: None)
    checks = by_id(run_json()[1])
    assert checks["gh"]["fix"] == "brew install gh" and checks["gh"]["ok"] is False
    assert checks["gh_auth"]["fix"] == "gh auth login" and checks["gh_auth"]["fix_needs_person"] is True


def test_gh_not_logged_in_needs_a_person(monkeypatch):
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (False, None, "gh is installed but not logged in"))
    code, report = run_json()
    auth = by_id(report)["gh_auth"]
    assert code == 1 and auth["ok"] is False
    assert auth["fix"] == "gh auth login" and auth["fix_needs_person"] is True
    assert by_id(report)["gh"]["ok"] is True


def test_path_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setattr(doctor.Path, "home", lambda: tmp_path / "h")
    path = by_id(run_json()[1])["path"]
    assert path["ok"] is False and ".local/bin" in path["fix"] and "~/.zshrc" in path["fix"]
    assert path["fix"].startswith("grep -qs")  # guarded: a loop does not append twice


def test_path_already_in_rc_file_says_open_a_new_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setenv("SHELL", "/bin/zsh")
    (tmp_path / "h").mkdir()
    (tmp_path / "h" / ".zshrc").write_text('export PATH="$HOME/.local/bin:$PATH"\n')
    monkeypatch.setattr(doctor.Path, "home", lambda: tmp_path / "h")
    path = by_id(run_json()[1])["path"]
    assert path["ok"] is False and path["fix"] == "exec $SHELL -l"
    assert "open a new shell" in path["detail"]


def test_prose_advice_is_not_a_fix(tmp_path):
    assert doctor._check("x", "X", "warn", "advice in the detail").fix is None


def test_mifal_home_not_writable(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.os, "access", lambda p, mode: False)
    home = by_id(run_json()[1])["mifal_home"]
    assert home["ok"] is False and home["fix"].startswith("chmod u+rwx ")


def test_mifal_home_missing():
    check = doctor._check_mifal_home(Path("/nonexistent-mifal-home"))
    assert check.status == "error" and check.fix == "mkdir -p /nonexistent-mifal-home"


def test_server_down(monkeypatch):
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: None)
    monkeypatch.setattr(doctor, "_listening", lambda host, port: False)
    code, report = run_json()
    server = by_id(report)["server"]
    assert code == 1 and server["ok"] is False and server["fix"] == "nohup mifal serve >/dev/null 2>&1 &"
    assert "http://127.0.0.1:4995" in server["detail"]
    assert by_id(report)["port"]["ok"] is True  # nothing listens: the port is free


def test_port_taken_by_another_program(monkeypatch):
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: None)
    port = by_id(run_json()[1])["port"]
    assert port["ok"] is False and port["fix_needs_person"] is True
    assert port["fix"].startswith("lsof -i :4995")


def test_port_check_against_a_real_listener():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        assert REAL_LISTENING("127.0.0.1", port) is True
    assert REAL_LISTENING("127.0.0.1", port) is False


def test_every_failing_check_has_a_fix_or_a_reason(monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda b: None)
    monkeypatch.setattr(doctor, "git_version", lambda: None)
    monkeypatch.setattr(doctor, "gh_version", lambda: None)
    monkeypatch.setattr(doctor, "_probe_health", lambda host, port: None)
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setattr(doctor, "_platform", lambda: "linux")
    _, report = run_json()
    failing = [c for c in report["checks"] if not c["ok"]]
    assert len(failing) >= 8
    for c in failing:
        assert c["fix"] or "No package manager" in c["detail"], c


def test_text_output_shows_the_fix_under_each_failure(monkeypatch):
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (False, None, "gh is installed but not logged in"))
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert "fix: gh auth login  (needs a person)" in result.output
    for label in ("Git", "uv", "Node.js", "npm", "Claude Code CLI", "PATH", "mifal home", "mifal server", "Port"):
        assert label in result.output


def test_unknown_repo_with_json_stays_exit_4():
    result = runner.invoke(app, ["doctor", "--json", "--repo", "nope"])
    assert result.exit_code == 4


def test_doctor_check_defaults_are_additive():
    c = DoctorCheck(id="x", label="X", status="ok", detail="d")
    assert c.fix_needs_person is False and c.docs is None


def test_owner_key_check_warns_when_off_or_open_and_is_ok_otherwise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from mifal import owner_key

    monkeypatch.setenv(owner_key.OFF_ENV, "off")
    assert doctor._check_owner_key(tmp_path).status == "warn"
    monkeypatch.delenv(owner_key.OFF_ENV)
    assert doctor._check_owner_key(tmp_path).status == "warn"  # no file yet
    owner_key.load_or_create(tmp_path)
    assert doctor._check_owner_key(tmp_path).status == "ok"
    (tmp_path / owner_key.KEY_FILE).chmod(0o644)
    check = doctor._check_owner_key(tmp_path)
    assert check.status == "warn" and "chmod 600" in (check.fix or "")
