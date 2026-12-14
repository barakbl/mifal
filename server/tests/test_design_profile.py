"""Feature design 4/8: the repo's design profile (design_profile.py) and its API."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from api_helpers import R, StubRuntime, app_client, stub_factory

from mifal import design_profile as dp
from mifal.config import Project
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.ports import AgentResult

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
JPG = b"\xff\xd8\xff\xe0" + b"0" * 32

INDEX_CSS = """
@import "tailwindcss";
@font-face { font-family: "Inter"; src: local("Inter"); }
:root { --background: #fff; --primary: #2563eb; --radius: 0.5rem; }
.dark { --background: #09090b; --primary: #3b82f6; }
@theme inline { --color-primary: var(--primary); --font-sans: "Inter", sans-serif; }
body { font-family: "Inter", sans-serif; }
"""


def styled_repo(root: Path) -> Path:
    (root / "web/src/components/ui").mkdir(parents=True)
    (root / "web/src/index.css").write_text(INDEX_CSS)
    (root / "web/src/components/ui/button.tsx").write_text("export const Button = () => null")
    (root / "web/src/components/ui/card.tsx").write_text("export const Card = () => null")
    (root / "web/package.json").write_text('{"dependencies": {"tailwindcss": "4", "react": "19"}}')
    return root


def project_at(root: Path) -> Project:
    return Project(root=root, config={})


def run(coro):
    return asyncio.run(coro)


class Agents:
    """Counts runs and answers with a canned structured result."""

    def __init__(self, structured=None, status="ok") -> None:
        self.calls = []
        self.structured = structured
        self.status = status

    async def run(self, req, on_trace):
        self.calls.append(req)
        return AgentResult(status=self.status, structured=self.structured, cost_usd=0.1, error=None if self.status == "ok" else "boom")


# -- extraction ---------------------------------------------------------------------------------------------

def test_extract_finds_tokens_fonts_components_in_a_tailwind_shadcn_repo(tmp_path):
    facts = dp.extract_styling(styled_repo(tmp_path))
    assert facts.recognisable and facts.tailwind
    assert facts.light["--primary"] == "#2563eb" and facts.light["--radius"] == "0.5rem"
    assert facts.light["--color-primary"] == "var(--primary)"  # @theme
    assert facts.dark["--background"] == "#09090b"
    assert "Inter" in facts.fonts
    assert facts.components == ["web/src/components/ui/button.tsx", "web/src/components/ui/card.tsx"]
    assert "tailwindcss" in facts.deps
    assert "--primary: #2563eb" in facts.summary()


def test_extract_a_plain_css_variables_repo(tmp_path):
    (tmp_path / "static").mkdir()
    (tmp_path / "static/site.css").write_text(
        ":root{--bg:#fafafa;--ink:#111}\n@media (prefers-color-scheme: dark){:root{--bg:#000;--ink:#eee}}"
    )
    facts = dp.extract_styling(tmp_path)
    assert facts.recognisable and not facts.tailwind
    assert facts.light["--bg"] == "#fafafa" and facts.dark["--bg"] == "#000"


def test_a_repo_without_styling_is_not_recognisable(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')")
    (tmp_path / "plain.css").write_text("p { margin: 0 }")
    assert not dp.extract_styling(tmp_path).recognisable


def test_dependencies_and_build_output_are_ignored(tmp_path):
    for d in ("node_modules/x", "dist", ".mifal/runtime"):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "a.css").write_text(":root{--secret:1}")
    assert not dp.extract_styling(tmp_path).recognisable


def test_fingerprint_changes_with_styling_files_only(tmp_path):
    styled_repo(tmp_path)
    before = dp.extract_styling(tmp_path).fingerprint
    (tmp_path / "README.md").write_text("hello")
    (tmp_path / "web/src/app.tsx").write_text("x")
    assert dp.extract_styling(tmp_path).fingerprint == before
    (tmp_path / "web/src/index.css").write_text(INDEX_CSS.replace("#2563eb", "#ff0000"))
    assert dp.extract_styling(tmp_path).fingerprint != before


def test_check_css_refuses_loading_and_script_like_css():
    assert dp.check_css(":root{--a:1}") is None
    assert dp.check_css("") is not None
    assert dp.check_css('@import "x.css";') is not None
    assert dp.check_css("a{background:url(https://evil.test/x.png)}") is not None
    assert dp.check_css("a{background:url(data:image/png;base64,AA)}") is None
    assert dp.check_css("a{width:expression(alert(1))}") is not None
    assert dp.check_css("a{}" + " " * dp.MAX_CSS_BYTES) is not None


# -- the store ----------------------------------------------------------------------------------------------

def test_a_repo_without_styling_gets_the_neutral_profile_and_no_agent_run(tmp_path):
    async def main():
        agents = Agents()
        store = dp.DesignProfileStore(project_at(tmp_path))
        assert store.status()["status"] == "missing"
        state = store.refresh(agents)
        assert agents.calls == [] and state["status"] == "neutral" and state["exists"]
        assert "neutral" in state["note"] and not state["recognisable"]
        assert "prefers-color-scheme" in (tmp_path / ".mifal/design/design.css").read_text()
        assert not state["stale"]

    run(main())


def test_the_agent_writes_the_profile_and_mifal_writes_the_files(tmp_path):
    async def main():
        styled_repo(tmp_path)
        agents = Agents({"profile_md": "# Profile\n\nBlue primary, 8px radius.", "css": ":root{--primary:#2563eb}"})
        store = dp.DesignProfileStore(project_at(tmp_path))
        state = store.refresh(agents)
        assert state["running"]
        with pytest.raises(dp.ProfileBusy):
            store.refresh(agents)
        await dp.drain()
        state = store.status()
        assert state["status"] == "ok" and not state["running"] and not state["stale"] and state["error"] is None
        assert "Blue primary" in store.profile_text() and "--primary" in store.css_text()
        req = agents.calls[0]
        assert req.cwd == tmp_path and req.prompt.startswith("# Design profile") and "--primary: #2563eb" in req.prompt
        assert "Write" not in req.tools and req.output_schema is not None
        # the second refresh may run again once the first ended
        store.refresh(agents)
        await dp.drain()
        assert len(agents.calls) == 2

    run(main())


def test_unsafe_css_is_refused_and_the_old_profile_stays(tmp_path):
    async def main():
        styled_repo(tmp_path)
        store = dp.DesignProfileStore(project_at(tmp_path))
        store.refresh(Agents({"profile_md": "good", "css": ":root{--a:1}"}))
        await dp.drain()
        store.refresh(Agents({"profile_md": "evil", "css": '@import url("https://x.test/a.css");'}))
        await dp.drain()
        state = store.status()
        assert "not accepted" in state["error"] and "@import" in state["error"]
        assert store.profile_text() == "good" and store.css_text().strip() == ":root{--a:1}"
        store.refresh(Agents(status="error"))
        await dp.drain()
        assert store.status()["error"] == "boom" and store.profile_text() == "good"

    run(main())


def test_the_profile_goes_stale_when_styling_or_screenshots_change(tmp_path):
    async def main():
        styled_repo(tmp_path)
        store = dp.DesignProfileStore(project_at(tmp_path))
        store.refresh(Agents({"profile_md": "p", "css": ":root{--a:1}"}))
        await dp.drain()
        assert not store.status()["stale"]
        (tmp_path / "web/src/index.css").write_text(INDEX_CSS.replace("#2563eb", "#ff0000"))
        dp._FACTS.clear()  # `status` remembers the scan for a few seconds
        state = store.status()
        assert state["stale"] and state["changed_files"] == ["web/src/index.css"]
        store.refresh(Agents({"profile_md": "p", "css": ":root{--a:1}"}))
        await dp.drain()
        dp._FACTS.clear()
        assert not store.status()["stale"]
        store.add_screenshot("home.png", PNG, "image/png")
        dp._FACTS.clear()
        state = store.status()
        assert state["stale"] and "screenshots" in state["changed_files"]

    run(main())


def test_the_prompt_lists_the_screenshots_and_the_run_may_read_them(tmp_path):
    async def main():
        styled_repo(tmp_path)
        store = dp.DesignProfileStore(project_at(tmp_path))
        shot = store.add_screenshot("home.png", PNG, "image/png")
        agents = Agents({"profile_md": "p", "css": ":root{--a:1}"})
        store.refresh(agents)
        await dp.drain()
        assert str(store.shots_dir / shot["id"]) in agents.calls[0].prompt
        assert agents.calls[0].read_dirs == [store.shots_dir]

    run(main())


def test_screenshot_validation(tmp_path):
    store = dp.DesignProfileStore(project_at(tmp_path))
    with pytest.raises(dp.BadScreenshot):
        store.add_screenshot("a.png", b"not an image", "image/png")
    with pytest.raises(dp.BadScreenshot):
        store.add_screenshot("a.png", PNG, "image/jpeg")  # magic bytes must match the type
    with pytest.raises(dp.BadScreenshot):
        store.add_screenshot("a.svg", b"<svg/>", "image/svg+xml")
    with pytest.raises(dp.ScreenshotTooBig):
        store.add_screenshot("a.png", PNG + b"0" * dp.MAX_SHOT_BYTES, "image/png")
    ids = [store.add_screenshot(f"{i}.jpg", JPG, "image/jpeg")["id"] for i in range(dp.MAX_SHOTS)]
    with pytest.raises(dp.TooManyScreenshots):
        store.add_screenshot("x.jpg", JPG, "image/jpeg")
    store.remove_screenshot(ids[0])
    assert len(store.screenshots()) == dp.MAX_SHOTS - 1
    for bad in ("../profile.json", "..%2f", "x.png", "0123456789ab.gif", ids[0]):
        with pytest.raises(dp.NoScreenshot):
            store.screenshot_path(bad)


def test_the_fake_runner_makes_a_profile_from_the_prompt(tmp_path):
    async def main():
        styled_repo(tmp_path)
        store = dp.DesignProfileStore(project_at(tmp_path))
        store.refresh(FakeAgentRunner())
        await dp.drain()
        assert store.status()["status"] == "ok" and "--primary:#2563eb" in store.css_text()

    run(main())


# -- the API ------------------------------------------------------------------------------------------------

@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project: Project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        stub[0].ports.agents = FakeAgentRunner()
        yield c


def test_api_profile_neutral_refresh_and_screenshots(api, project):
    state = api.get(f"{R}/design/profile").json()
    assert state["exists"] is False and state["status"] == "missing" and state["screenshots"] == []
    r = api.post(f"{R}/design/profile/refresh")  # the test repo has no styling: neutral, at once
    assert r.status_code == 202 and r.json()["status"] == "neutral" and "neutral" in r.json()["note"]
    up = api.post(f"{R}/design/profile/screenshots?name=home.png", content=PNG, headers={"content-type": "image/png"})
    assert up.status_code == 201
    sid = up.json()["id"]
    assert api.get(f"{R}/design/profile").json()["screenshots"][0]["id"] == sid
    got = api.get(f"{R}/design/profile/screenshots/{sid}")
    assert got.content == PNG and got.headers["content-type"] == "image/png" and got.headers["x-content-type-options"] == "nosniff"
    assert api.delete(f"{R}/design/profile/screenshots/{sid}").status_code == 204
    assert api.get(f"{R}/design/profile/screenshots/{sid}").status_code == 404
    assert api.delete(f"{R}/design/profile/screenshots/{sid}").status_code == 404


def test_api_screenshot_errors(api):
    h = {"content-type": "image/png"}
    assert api.post(f"{R}/design/profile/screenshots", content=b"nope", headers=h).status_code == 415
    assert api.post(f"{R}/design/profile/screenshots", content=b"x", headers={"content-type": "text/plain"}).status_code == 415
    assert api.post(f"{R}/design/profile/screenshots", content=PNG + b"0" * dp.MAX_SHOT_BYTES, headers=h).status_code == 413
    for _ in range(dp.MAX_SHOTS):
        assert api.post(f"{R}/design/profile/screenshots", content=PNG, headers=h).status_code == 201
    r = api.post(f"{R}/design/profile/screenshots", content=PNG, headers=h)
    assert r.status_code == 409 and r.json()["reason"] == "too_many_screenshots"
    assert api.get(f"{R}/design/profile/screenshots/..%2fprofile.json").status_code in (404, 400)


def test_status_scans_the_styling_files_once_per_ttl(tmp_path, monkeypatch):
    now = [1.0]
    monkeypatch.setattr(dp, "_clock", lambda: now[0])
    scans = []
    real = dp.extract_styling
    monkeypatch.setattr(dp, "extract_styling", lambda root: scans.append(root) or real(root))
    styled_repo(tmp_path)
    store = dp.DesignProfileStore(project_at(tmp_path))
    store.status()
    store.status()
    assert len(scans) == 1
    now[0] += dp._FACTS_TTL_S + 1
    store.status()
    assert len(scans) == 2
