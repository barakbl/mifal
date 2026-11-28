"""The production setup wizard: POST /prod/setup/chat and /prod/setup/apply (docs/prod.md)."""

from __future__ import annotations

import yaml
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.prod import ProdService
from mifal.prod_setup import build_prompt
from mifal.schemas import ProdSetupChatRequest, ProdSetupSettings
from mifal.settings import load_repo_settings

SETTINGS = {"url": "https://app.example.com", "admin_token_env": "PROD_ADMIN_TOKEN", "env_names": ["DEPLOY_HOST"]}


def _chat(live, messages, settings=None):
    return live.post(f"{R}/prod/setup/chat", json={"messages": messages, "settings": settings or {}})


def test_prompt_lists_settings_and_conversation():
    req = ProdSetupChatRequest(messages=[{"role": "user", "content": "hi"}], settings=ProdSetupSettings(url="https://x.io"))
    prompt = build_prompt(req)
    assert "https://x.io" in prompt and "Person: hi" in prompt


def test_chat_returns_items_and_settings(live):
    res = _chat(live, [])
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reply"] and body["ready"] is False
    assert [i["key"] for i in body["items"]][:2] == ["url", "admin_token"]
    assert all(i["status"] == "needed" for i in body["items"])


def test_chat_saves_answers_and_gets_ready(live):
    msgs = [{"role": "user", "content": "It is https://app.example.com"}]
    first = _chat(live, msgs).json()
    assert first["settings"]["url"] == "https://app.example.com" and not first["ready"]
    msgs += [{"role": "assistant", "content": first["reply"]}, {"role": "user", "content": "PROD_ADMIN_TOKEN"}]
    second = _chat(live, msgs, first["settings"]).json()
    assert second["ready"] and second["settings"]["admin_token_env"] == "PROD_ADMIN_TOKEN"


def test_chat_bad_settings_shape_is_422(live):
    assert _chat(live, [], {"admin_token_env": "bad name;"}).status_code == 422


def test_chat_agent_failure_is_502(live):
    res = _chat(live, [{"role": "user", "content": "[fake:fail]"}])
    assert res.status_code == 502


def test_apply_writes_everything(live):
    project = ctx_of(live).project
    res = live.post(f"{R}/prod/setup/apply", json={"settings": SETTINGS})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["written"] == [".mifal/prod/deploy.sh", ".mifal/prod/prod.yaml"]
    assert body["env_allow"] == ["PROD_ADMIN_TOKEN", "DEPLOY_HOST"]
    cfg = yaml.safe_load((project.mifal_dir / "prod" / "prod.yaml").read_text())
    assert cfg["url"] == "https://app.example.com" and cfg["admin_token_env"] == "PROD_ADMIN_TOKEN"
    assert (project.mifal_dir / "prod" / "deploy.sh").is_file()
    assert load_repo_settings(project).env_allow == ["PROD_ADMIN_TOKEN", "DEPLOY_HOST"]
    exclude = (project.root / ".git" / "info" / "exclude").read_text()
    assert ".mifal/prod" in exclude
    assert ProdService(project).problems() == []
    assert live.get(f"{R}/prod").json()["prod"] == "configured"


def test_apply_never_overwrites_deploy_script(live):
    d = ctx_of(live).project.mifal_dir / "prod"
    d.mkdir(parents=True)
    (d / "deploy.sh").write_text("#!/bin/sh\necho mine\n")
    res = live.post(f"{R}/prod/setup/apply", json={"settings": SETTINGS})
    assert res.status_code == 200 and res.json()["written"] == [".mifal/prod/prod.yaml"]
    assert (d / "deploy.sh").read_text() == "#!/bin/sh\necho mine\n"


def test_apply_existing_prod_yaml_needs_overwrite_and_keeps_unknown_keys(live):
    d = ctx_of(live).project.mifal_dir / "prod"
    d.mkdir(parents=True)
    (d / "prod.yaml").write_text("url: https://old.example.com\ncustom: keep\n")
    assert live.post(f"{R}/prod/setup/apply", json={"settings": SETTINGS}).status_code == 409
    assert "old.example.com" in (d / "prod.yaml").read_text()
    ok = live.post(f"{R}/prod/setup/apply", json={"settings": SETTINGS, "overwrite": True})
    assert ok.status_code == 200
    cfg = yaml.safe_load((d / "prod.yaml").read_text())
    assert cfg["url"] == "https://app.example.com" and cfg["custom"] == "keep"


def test_apply_rejects_bad_input(live):
    for settings in (
        {**SETTINGS, "url": "ftp://x.example.com"},
        {**SETTINGS, "url": ""},
        {**SETTINGS, "toggles_base": "javascript:alert(1)"},
    ):
        assert live.post(f"{R}/prod/setup/apply", json={"settings": settings}).status_code == 422
    for bad in ({**SETTINGS, "env_names": ["A B"]}, {**SETTINGS, "admin_token_env": "1;rm"}, {**SETTINGS, "deploy_timeout_s": 0}):
        assert live.post(f"{R}/prod/setup/apply", json={"settings": bad}).status_code == 422
    assert not (ctx_of(live).project.mifal_dir / "prod" / "prod.yaml").exists()


def test_apply_refuses_a_secret_value(live):
    project = ctx_of(live).project
    (project.root / ".env").write_text("DEPLOY_HOST=sekret-host-value-123\n")
    from mifal.settings import save_repo_settings
    from mifal.schemas import RepoSettings

    save_repo_settings(project, RepoSettings(env_allow=["DEPLOY_HOST"]))
    res = live.post(f"{R}/prod/setup/apply", json={"settings": {**SETTINGS, "logs": "ssh sekret-host-value-123 logs"}})
    assert res.status_code == 422 and "secret" in res.text
    assert not (project.mifal_dir / "prod" / "prod.yaml").exists()
