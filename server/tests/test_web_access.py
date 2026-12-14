"""#709: read-only web access for the planner and coder (`web_access:` in config.yaml)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness
from test_runner_brief import make_ctx

from mifal.config import Project
from mifal.runtime import roles, web_access as wa
from mifal.runtime.agent_sdk import (
    NONOMATCH_PREFIX,
    bash_denial, build_options, cap_web_command, curl_denial, make_pre_tool_use_hook, tool_denial,
)
from mifal.runtime.brief import build_brief
from mifal.runtime.ports import AgentRequest

WEB = wa.WebAccess(("example.org",))


@pytest.fixture
def step_dir(tmp_path: Path) -> Path:
    d = tmp_path / "step"
    d.mkdir()
    return d


# ---- config ---------------------------------------------------------------------------------

def test_parse_empty_and_roles() -> None:
    assert wa.parse_web_access(None).domains == ()
    assert wa.parse_web_access({}).for_role("coder") is not None  # #713: every repo can ask
    assert wa.parse_web_access({"ask": False, "builtin": False}).for_role("coder") is None  # the way to want none
    assert wa.parse_web_access({"ask": False, "builtin": False, "domains": ["a.org"]}).for_role("coder") is not None
    p = wa.parse_web_access({"domains": ["Example.org", "example.org", "*.mako.co.il"], "roles": ["coder"]})
    assert p.domains == ("example.org", "*.mako.co.il")
    assert p.for_role("coder") is p and p.for_role("planner") is None and p.for_role("reviewer") is None
    assert p.for_role("researcher").open  # the researcher reads any host, whatever `roles` says
    assert wa.parse_web_access({"domains": ["a.org"]}).roles == ("planner", "coder")


@pytest.mark.parametrize("raw", [
    "x.org", {"domains": "x.org"}, {"domains": [1]}, {"domains": ["https://x.org"]}, {"domains": ["x.org/a"]},
    {"domains": ["x.org"], "roles": ["reviewer"]},
])
def test_parse_rejects_bad_shapes(raw: Any) -> None:
    with pytest.raises(wa.WebAccessError, match="web_access"):
        wa.parse_web_access(raw)


def test_parse_new_keys_and_defaults() -> None:
    p = wa.parse_web_access({"ask": False, "hold_minutes": 3, "builtin": False, "added": [{"host": "a.org", "at": "t", "ticket": "7"}]})
    assert (p.ask, p.hold_minutes, p.builtin) == (False, 3, False) and p.added == (wa.AddedHost("a.org", "t", "7"),)
    d = wa.parse_web_access(None)
    assert (d.ask, d.hold_minutes, d.builtin, d.open) == (True, 10, True, False)


@pytest.mark.parametrize("raw", [{"ask": "yes"}, {"builtin": 1}, {"hold_minutes": 0}, {"hold_minutes": 500}, {"hold_minutes": "5"}])
def test_parse_rejects_bad_new_keys(raw: Any) -> None:
    with pytest.raises(wa.WebAccessError, match="web_access"):
        wa.parse_web_access(raw)


def test_builtin_hosts_need_no_question_until_turned_off() -> None:
    on = wa.WebAccess()
    for host in ("pypi.org", "docs.rs", "github.com", "foo.readthedocs.io", "readthedocs.io", "raw.githubusercontent.com"):
        assert on.host_allowed(host), host
    assert not on.host_allowed("example.org") and not on.host_allowed("evil-pypi.org")
    assert not wa.WebAccess(builtin=False).host_allowed("pypi.org")
    assert wa.WebAccess(open=True).host_allowed("anything.example")


def test_suggest_pattern_and_valid_pattern() -> None:
    assert wa.suggest_pattern("www.hot.net.il") == "*.hot.net.il"
    assert wa.suggest_pattern("example.org") is None and wa.suggest_pattern("hot.net.il") == "*.net.il"
    assert wa.valid_pattern("www.hot.net.il", "*.hot.net.il") and wa.valid_pattern("www.hot.net.il", "*.net.il")
    assert not wa.valid_pattern("www.hot.net.il", "*.il") and not wa.valid_pattern("example.org", "*.other.org")
    assert not wa.valid_pattern("example.org", "example.org")


def test_plan_section_parsing() -> None:
    plan = (
        "# Plan\n\n## Goal\nx\n\n## Web access needed\n\n- example.org: check the page\n- `www.hot.net.il` — price list\n"
        "- example.org: again\n- not a host!: no\n- none\n\n## Steps\n- other.org: not in the section\n"
    )
    assert wa.parse_plan_hosts(plan) == [("example.org", "check the page"), ("www.hot.net.il", "price list")]
    assert wa.parse_plan_hosts("## Web access needed\n\nNone\n") == []
    assert wa.parse_plan_hosts("## Goal\n- example.org: x\n") == []
    assert wa.parse_plan_hosts("### web ACCESS needed:\nexample.org: Case\n") == [("example.org", "Case")]


def test_add_always_writes_config_and_keeps_other_keys(tmp_path: Path) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text("runtime:\n  max_concurrent: 2\nweb_access:\n  domains: [a.org]\n")
    wa.add_always(cfg, "*.hot.net.il", "713", "2026-12-13T10:00:00+00:00")
    wa.add_always(cfg, "*.hot.net.il", "714", "later")  # twice: once
    loaded = wa.parse_web_access(__import__("yaml").safe_load(cfg.read_text())["web_access"])
    assert loaded.domains == ("a.org", "*.hot.net.il") and loaded.host_allowed("www.hot.net.il")
    assert loaded.added == (wa.AddedHost("*.hot.net.il", "2026-12-13T10:00:00+00:00", "713"),)
    assert "max_concurrent: 2" in cfg.read_text()
    with pytest.raises(wa.WebAccessError):
        wa.add_always(cfg, "https://x.org", "1", "t")


def test_host_allowed_exact_and_suffix() -> None:
    p = wa.WebAccess(("hot.net.il", "*.mako.co.il"))
    assert p.host_allowed("hot.net.il") and p.host_allowed("HOT.net.il")
    assert not p.host_allowed("www.hot.net.il") and not p.host_allowed("nothot.net.il")
    assert p.host_allowed("a.mako.co.il") and p.host_allowed("a.b.mako.co.il")
    assert not p.host_allowed("mako.co.il") and not p.host_allowed("evilmako.co.il")


@pytest.mark.parametrize("host", ["2130706433", "0x7f.1", "0177.0.0.1", "127.1", "10.1", "0xa000001", "127.0.0.1"])
def test_open_policy_refuses_numeric_private_hosts(host: str) -> None:
    assert not wa.WebAccess(open=True).host_allowed(host)


def test_open_policy_allows_real_hosts() -> None:
    p = wa.WebAccess(open=True)
    assert p.host_allowed("example.com") and p.host_allowed("8.8.8.8")


# ---- the guard ------------------------------------------------------------------------------

@pytest.mark.parametrize("cmd", [
    "curl https://example.org/x",
    "curl -sL -A 'Mozilla/5.0' https://example.org/x",
    "curl -s -H 'Accept: text/html' https://EXAMPLE.org:8443/x?a=1",
    "curl -I https://example.org/x",
    "curl -X GET --url https://example.org/x",
    "curl -s https://example.org/x 2>&1",
    "grep -rn curl .",
    "grep curl src/",
    "which curl",
    "command -v wget",
    "git log --grep=wget",
    "pip show curl",
    "ls {dl}/curl.html",
    "curl -s -o {dl}/a.html https://example.org/x",
    "curl -s https://example.org/x > {dl}/a.html",
    "curl -s example.org/x",
    "wget -qO- https://example.org/x",
    "wget -q -O - https://example.org/x",
    "wget -O {dl}/a.html https://example.org/x",
    "ls && echo done",
])
def test_guard_allows(cmd: str, step_dir: Path, tmp_path: Path) -> None:
    assert bash_denial(cmd.replace("{dl}", str(step_dir / "downloads")), tmp_path, step_dir, WEB) is None


@pytest.mark.parametrize("cmd, rule", [
    ("curl -X POST https://example.org/x", "read-only"),
    ("curl -d a=1 https://example.org/x", "read-only"),
    ("curl -F a=b https://example.org/x", "read-only"),
    ("curl https://other.org/x", "not in web_access.domains"),
    ("curl https://sub.example.org/x", "not in web_access.domains"),
    ("curl https://example.org/x https://other.org/y", "not in web_access.domains"),
    ("curl -sL --url https://other.org/x", "not in web_access.domains"),
    ("curl other.org", "not in web_access.domains"),
    ("curl -o /tmp/x https://example.org/x", "step folder"),
    ("curl -o {step}/x.html https://example.org/x", "step folder"),  # the step folder itself, not downloads/
    ("curl -s https://example.org/x > /tmp/x", "step folder"),
    ("curl -u me:pw https://example.org/x", "credentials"),
    ("curl --user me:pw https://example.org/x", "credentials"),
    ("curl -b a=1 https://example.org/x", "credentials"),
    ("curl --cookie a=1 https://example.org/x", "credentials"),
    ("curl -n https://example.org/x", "credentials"),
    ("curl -x http://proxy:3128 https://example.org/x", "credentials"),
    ("curl -H 'Cookie: a=1' https://example.org/x", "credentials"),
    ("curl -H 'authorization: Bearer x' https://example.org/x", "credentials"),
    ("curl --header=Cookie:a https://example.org/x", "credentials"),
    ("curl https://me:pw@example.org/x", "credentials"),
    ("curl https://example.org@other.org/x", "credentials"),
    ("curl ftp://example.org/x", "http(s)"),
    ("curl file:///etc/passwd", "http(s)"),
    ("curl https://$H/x", "shell expansions"),
    ("curl 'https://{example.org,other.org}/x'", "shell expansions"),
    ("curl --max-filesize 999999999999 https://example.org/x", "not allowed"),
    ("curl --next https://other.org", "not allowed"),
    ("/usr/bin/curl https://example.org/x", "plain `curl`"),
    ("bash -c 'curl https://other.org/x'", "directly"),
    ("http_proxy=http://other.org curl https://example.org/x", "first word"),
    ("env -S'sh -c id' curl https://example.org/x", "first word"),
    ("sudo curl https://example.org/x", "first word"),
    ("time wget -O - https://example.org/x", "first word"),
    ("nice -n 5 curl https://example.org/x", "first word"),
    ("timeout 30 curl -d x https://example.org/x", "first word"),
    ("find . -exec curl https://example.org/x \\;", "first word"),
    ("stdbuf -o0 curl https://example.org/x", "first word"),
    ("setsid curl https://example.org/x", "first word"),
    ("ionice -c3 curl https://example.org/x", "first word"),
    ("LD_PRELOAD=x.so wget -O - https://example.org/x", "first word"),
    ("echo hi; curl https://other.org/x", "one simple command"),
    ("curl -s https://example.org/x | head", "one simple command"),
    ("curl https://example.org/x -o {dl}/f; id", "one simple command"),
    ("curl https://example.org/x && id", "one simple command"),
    ("curl https://example.org/x &", "one simple command"),
    ("curl -A \"$(id)\" https://example.org/x", "shell expansions"),
    ("curl -A `id` https://example.org/x", "one simple command"),
    ("curl -m 9999 https://example.org/x", "not allowed"),
    ("curl --retry 99 https://example.org/x", "not allowed"),
    ("wget --timeout=999 -O - https://example.org/x", "not allowed"),
    ("wget -t 99 -O - https://example.org/x", "not allowed"),
    ("wget https://example.org/x", "downloads"),
    ("wget -O - https://other.org/x", "not in web_access.domains"),
    ("wget -O /tmp/x https://example.org/x", "step folder"),
    ("wget --post-data=a=1 -O - https://example.org/x", "read-only"),
    ("wget --method=POST -O - https://example.org/x", "read-only"),
    ("wget --load-cookies c.txt -O - https://example.org/x", "credentials"),
    ("wget --header='Cookie: a' -O - https://example.org/x", "credentials"),
    ("wget -r -O - https://example.org/x", "not allowed"),
    ("wget --user=a --password=b -O - https://example.org/x", "credentials"),
])
def test_guard_refuses_and_names_the_rule(cmd: str, rule: str, step_dir: Path, tmp_path: Path) -> None:
    reason = bash_denial(cmd.replace("{step}", str(step_dir)).replace("{dl}", str(step_dir / "downloads")), tmp_path, step_dir, WEB)
    assert reason and rule in reason, reason


def test_without_web_access_the_guard_is_unchanged(step_dir: Path, tmp_path: Path) -> None:
    assert bash_denial("curl https://other.org/x", tmp_path, step_dir) is None  # reviewer path: no host rule
    assert bash_denial("wget https://other.org/x", tmp_path, step_dir) is None  # wget is not this guard's business
    assert bash_denial("curl -u me:pw https://example.org/x", tmp_path, step_dir) is None
    assert curl_denial(f"curl -o {step_dir}/x https://example.org/x", step_dir) is None  # step folder, not downloads/
    assert tool_denial("WebFetch", {"url": "https://other.org"}, tmp_path, curl_dir=step_dir) is None


def test_webfetch_is_held_to_the_allowlist(step_dir: Path, tmp_path: Path) -> None:
    assert tool_denial("WebFetch", {"url": "https://example.org/x", "prompt": "p"}, tmp_path, curl_dir=step_dir, web=WEB) is None
    reason = tool_denial("WebFetch", {"url": "https://other.org/x"}, tmp_path, curl_dir=step_dir, web=WEB)
    assert reason and "other.org is not in web_access.domains" in reason


def test_cap_adds_size_and_time_limits() -> None:
    capped = cap_web_command("curl -s https://example.org/x -o /s/downloads/curl.html")
    assert capped.endswith("-o /s/downloads/curl.html --max-filesize 5000000 --max-time 60 --proto =http,https)")  # after the agent's options
    assert capped.startswith("(ulimit -f ")
    assert "--quota=5000000 --timeout=60" in cap_web_command("wget -qO- https://example.org/y")


def _call(hook: Any, tool: str, **inp: Any) -> dict[str, Any]:
    return asyncio.run(hook({"tool_name": tool, "tool_input": inp}, "t", {"signal": None}))


def test_hook_caps_allowed_fetches_and_records_refused_hosts(step_dir: Path, tmp_path: Path) -> None:
    hook = make_pre_tool_use_hook(tmp_path, curl_dir=step_dir, web=WEB)
    ok = _call(hook, "Bash", command="curl -s https://example.org/x", description="d")["hookSpecificOutput"]
    assert ok["permissionDecision"] == "allow"
    assert ok["updatedInput"]["command"].startswith(NONOMATCH_PREFIX + "(ulimit")
    assert ok["updatedInput"]["command"].endswith("--max-filesize 5000000 --max-time 60 --proto =http,https)")
    assert ok["updatedInput"]["description"] == "d"
    assert (step_dir / "downloads").is_dir()
    for harmless in ("ls", "grep -rn curl .", "which curl", "git log --grep=wget"):  # the word, not a call: no web cap, no refusal
        assert _call(hook, "Bash", command=harmless)["hookSpecificOutput"]["updatedInput"]["command"] == NONOMATCH_PREFIX + harmless
    assert wa.read_refusals(step_dir) == []

    assert wa.read_refusals(step_dir) == []
    post = _call(hook, "Bash", command="curl -X POST https://example.org/x")["hookSpecificOutput"]
    assert post["permissionDecision"] == "deny" and wa.read_refusals(step_dir) == []  # fixable by the agent: not blocking
    for call in (lambda: _call(hook, "Bash", command="curl https://other.org/x"), lambda: _call(hook, "WebFetch", url="https://other.org/y")):
        assert call()["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert wa.read_refusals(step_dir) == ["other.org"]
    assert "other.org is not in web_access.domains" in wa.refusal_message(["other.org"])


def test_hook_without_web_access_does_not_rewrite(step_dir: Path, tmp_path: Path) -> None:
    hook = make_pre_tool_use_hook(tmp_path, curl_dir=step_dir)
    out = _call(hook, "Bash", command="curl -s https://example.org/x")["hookSpecificOutput"]["updatedInput"]["command"]
    assert out == NONOMATCH_PREFIX + "curl -s https://example.org/x"  # only the nonomatch prefix, no web cap
    assert wa.read_refusals(step_dir) == []


def test_build_options_wires_the_hook_and_downloads_read_dir(step_dir: Path, tmp_path: Path) -> None:
    def req(web: list[str] | None) -> AgentRequest:
        return AgentRequest(
            step_dir=step_dir, cwd=tmp_path, role="coder", agent_file=None, node_name="Coder", system_prompt="",
            prompt="", model="m", tools=[], max_turns=1, timeout_s=1, max_budget_usd=None,
            web=wa.WebAccess(tuple(web)) if web else None,
        )

    assert "WebFetch" in build_options(req(None)).hooks["PreToolUse"][0].matcher
    assert build_options(req(["example.org"])).hooks["PreToolUse"][0].hooks
    from mifal.runtime.agent_sdk import path_denial
    dl, wt = step_dir / "downloads", tmp_path / "worktree"  # the step folder is outside the worktree
    wt.mkdir()
    assert path_denial("Read", {"file_path": str(dl / "a.html")}, wt, [dl]) is None
    assert path_denial("Read", {"file_path": str(step_dir / "prompt.md")}, wt, [dl])


# ---- roles ----------------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["coder", "planner"])
def test_web_tools_for_covered_roles(role: str) -> None:
    web = wa.WebAccess(("example.org",))
    tools = roles.tools_for(role, None, web=web)  # type: ignore[arg-type]
    assert all(t in tools for t in roles.WEB_TOOLS)
    denied = roles.denied_tools_for(role, web=web)  # type: ignore[arg-type]
    assert not set(roles.WEB_TOOLS) & set(denied) and "Bash(gh:*)" in denied
    assert "WebSearch" in tools and "WebSearch" not in denied  # #713: search needs no host approval
    assert roles.tools_for(role, None) == roles.tools_for(role, None, web=None)  # type: ignore[arg-type]
    assert roles.denied_tools_for(role) == roles.DENIED_TOOLS  # type: ignore[arg-type]


@pytest.mark.parametrize("role", ["reviewer", "explorer", "repairer"])
def test_other_roles_ignore_web_access(role: str) -> None:
    web = wa.WebAccess(("example.org",))
    assert roles.tools_for(role, None, web=web) == roles.tools_for(role, None)  # type: ignore[arg-type]
    assert roles.denied_tools_for(role, web=web) == roles.denied_tools_for(role)  # type: ignore[arg-type]


def test_researcher_gets_curl_wget_and_search_with_the_open_policy() -> None:
    web = wa.WebAccess().for_role("researcher")
    tools = roles.research_tools(False, web=web)
    assert all(t in tools for t in roles.WEB_TOOLS)
    assert not {"Bash(curl:*)", "Bash(wget:*)"} & set(roles.research_tools(False))  # without the policy: as before
    denied = roles.denied_tools_for("researcher", web=web)
    assert not set(roles.WEB_TOOLS) & set(denied) and "Bash(gh:*)" in denied


def test_role_not_listed_gets_nothing() -> None:
    web = wa.WebAccess(("example.org",), roles=("coder",))
    assert roles.tools_for("planner", None, web=web) == roles.tools_for("planner", None)
    assert roles.denied_tools_for("planner", web=web) == roles.DENIED_TOOLS


# ---- the prompt -----------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["planner", "coder"])
def test_brief_lists_hosts_and_download_folder(role: str, project: Project, tmp_path: Path) -> None:
    section = wa.brief_section(role, wa.WebAccess(("hot.net.il", "*.mako.co.il")), tmp_path / "step")
    prompt = build_brief(make_ctx(project, tmp_path / "x", role=role, web_section=section)).prompt
    assert "`hot.net.il`" in prompt and "`*.mako.co.il`" in prompt
    assert f"{tmp_path / 'step'}/downloads/" in prompt
    assert "untrusted" in prompt and "never execute" in prompt
    assert ("## Web access needed" in prompt) is (role == "planner")
    assert "Open questions" not in section and "pypi.org" in prompt  # #713: the host goes in the plan section, docs are open


def test_brief_has_no_section_without_access(project: Project, tmp_path: Path) -> None:
    assert wa.brief_section("coder", None, tmp_path) == ""
    assert wa.brief_section("reviewer", WEB, tmp_path) == ""
    assert wa.brief_section("planner", wa.WebAccess(("a.org",), roles=("coder",)), tmp_path) == ""
    assert "Web access" not in build_brief(make_ctx(project, tmp_path / "x", role="coder")).prompt


# ---- the run --------------------------------------------------------------------------------

def _run(tmp_path: Path, refuse: bool) -> tuple[Any, list[Any]]:
    async def main() -> tuple[Any, list[Any]]:
        h = Harness(tmp_path)
        h.project.config["web_access"] = {"domains": ["example.org"], "ask": False}  # #709: refuse and fail
        seen: list[Any] = []
        inner = h.agents

        class Spy:
            async def run(self, req, on_trace):
                seen.append(req)
                if refuse and req.role == "coder":
                    wa.record_refusal(req.step_dir, "hot.net.il", "Bash")
                return await inner.run(req, on_trace)

        h.ports.agents = Spy()  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        await h.rt.stop()
        return rec, seen

    return asyncio.run(main())


def test_a_refused_host_stops_the_run_before_merge(tmp_path: Path) -> None:
    rec, seen = _run(tmp_path, refuse=True)
    assert rec.status == "failed"
    assert rec.error is not None and rec.error.reason == "web_refused"
    assert "hot.net.il is not in web_access.domains" in rec.error.message
    assert rec.error.message.startswith("Couldn't verify against the live site")
    assert not any(s.node_name == "Merge" or s.node_type == "merge" for s in rec.steps)
    assert all(r.web.domains == ("example.org",) for r in seen if r.role in ("planner", "coder"))
    assert all(r.web is None for r in seen if r.role == "reviewer")
    coder = next(r for r in seen if r.role == "coder")
    assert all(t in coder.tools for t in roles.WEB_TOOLS)


def test_a_run_without_refusals_is_unchanged(tmp_path: Path) -> None:
    rec, seen = _run(tmp_path, refuse=False)
    assert rec.status != "failed" or (rec.error and rec.error.reason != "web_refused")
    assert any(r.role == "coder" for r in seen)
