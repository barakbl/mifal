"""The review panel rule (#739): which reviewers a change needs. Pure, no agents."""

from __future__ import annotations

from mifal.runtime.review_panel import PanelDecision, decide, panel_name

SITE_STAT = [("public/index.html", 40, 10), ("public/style.css", 30, 5), ("docs/site.md", 10, 2), ("tests/test_site.py", 20, 0)]
SITE_DIFF = "diff --git a/public/index.html b/public/index.html\n+<nav>menu</nav>\n"
PANEL = ("ui", "ux", "docs", "code", "security")


def runs(stat, diff=SITE_DIFF, risk="low", labels=(), run_on=None) -> dict[str, bool]:
    return {p: decide(p, stat=stat, diff=diff, risk=risk, labels=list(labels), run_on=run_on).run for p in PANEL}


def test_panel_names_come_from_the_agent_file():
    assert [panel_name(f) for f in ("agent-reviewer.md", "agent-security.md", "agent-docs-review.md", "agent-ui.md", "agent-ux.md")] == [
        "code", "security", "docs", "ui", "ux"]
    assert panel_name("agent-coder.md") is None and panel_name(None) is None


def test_one_ui_ux_reviewer_is_its_own_panel_and_either_label_runs_it():
    assert panel_name("agents/agent-ui-ux.md") == "ui-ux"
    small = [("docs/a.md", 1, 0)]
    kw = dict(stat=small, diff="", risk="low", run_on="panel")
    assert not decide("ui-ux", labels=[], **kw).run  # a docs-only change has nothing for it
    assert decide("ui-ux", labels=["review:ui"], **kw).run and decide("ui-ux", labels=["review:ux"], **kw).run
    assert decide("ui-ux", labels=["review:ui-ux"], **kw).run
    assert not decide("ui-ux", labels=["review:docs"], **kw).run
    assert decide("ui-ux", stat=SITE_STAT, diff=SITE_DIFF, risk="low", labels=[], run_on="panel").run  # a site change keeps it
    # the two separate reviewers each follow only their own label
    assert decide("ui", labels=["review:ui"], **kw).run and not decide("ui", labels=["review:ux"], **kw).run
    assert decide("ux", labels=["review:ux"], **kw).run and not decide("ux", labels=["review:ui"], **kw).run


def test_a_small_low_risk_site_change_skips_code_and_security_with_a_reason():
    assert runs(SITE_STAT) == {"ui": True, "ux": True, "docs": True, "code": False, "security": False}
    d = decide("security", stat=SITE_STAT, diff=SITE_DIFF, risk="low", labels=[], run_on=None)
    assert d == PanelDecision(False, "small low-risk site change: security review not needed")


def test_a_fetch_in_site_js_brings_security_back():
    stat = [*SITE_STAT, ("public/site.js", 12, 0)]
    diff = SITE_DIFF + "diff --git a/public/site.js b/public/site.js\n+++ b/public/site.js\n+fetch('/api/x')\n"
    assert all(runs(stat, diff).values())


def test_a_server_change_runs_all_five():
    stat = [*SITE_STAT, ("server/src/mifal/api.py", 3, 1)]
    assert all(runs(stat).values())


def test_risk_above_low_or_300_lines_runs_all_five():
    assert all(runs(SITE_STAT, risk="medium").values())
    assert all(runs([("public/index.html", 290, 10)]).values())
    assert not all(runs([("public/index.html", 290, 9)]).values())  # 299 lines is still small


def test_a_docs_only_change_runs_docs_and_code():
    # UI and UX run on every change by default (the seed's `paths` keep them off docs); pinned to the panel they follow it
    got = runs([("docs/site.md", 5, 1)], run_on="panel")
    assert got == {"ui": False, "ux": False, "docs": True, "code": True, "security": False}
    assert runs([("docs/site.md", 5, 1)])["code"] and not runs([("docs/site.md", 5, 1)])["security"]


def test_sensitive_paths_run_everyone():
    for path in (".github/workflows/ci.yml", ".mifal/workflows/default/v2.yaml", "public/auth.js", "docs/secrets.md", ".env.example"):
        assert all(runs([(path, 1, 0)]).values()), path


def test_manifests_and_nested_config_run_security():
    for path in ("web/package.json", "package-lock.json", "web/package-lock.json", "uv.lock", "pyproject.toml", "fly.toml.d/x.toml",
                 "deploy/docker-compose.yml", "config/app.yaml", "public/_headers", "public/_redirects", "Dockerfile"):
        assert runs([(path, 1, 0)])["security"], path
    assert not runs([("tsconfig.json", 1, 0)])["security"]  # top-level tool config stays non-runtime


def test_risky_code_is_found_in_any_site_file_and_quoted_paths():
    for name, line in (("public/page.htm", "+<script src=x>"), ("public/a.svg", "+<svg onload=run()>"),
                       ("public/s.js", "+document.write(x)"), ("public/s.js", "+window.location.href = u")):
        diff = f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n{line}\n"
        assert runs([(name, 1, 0)], diff)["security"], name
    quoted = 'diff --git "a/public/x y.js" "b/public/x y.js"\n--- "a/public/x y.js"\n+++ "b/public/x y.js"\n+fetch(u)\n'
    assert runs([("public/x y.js", 1, 0)], quoted)["security"]
    test_diff = "diff --git a/tests/a.test.ts b/tests/a.test.ts\n+++ b/tests/a.test.ts\n+fetch(u)\n"
    assert not runs([("tests/a.test.ts", 1, 0)], test_diff)["security"]


def test_prose_and_plain_variables_are_not_risky_code():
    for name, line in (("public/s.js", "+const online = true"), ("public/s.js", "+onload = 1"),
                       ("public/page.html", "+<p>Our location. Find us.</p>")):
        diff = f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n{line}\n"
        assert not runs([(name, 1, 0)], diff)["security"], line


def test_a_file_outside_the_non_runtime_set_runs_everyone():
    assert all(runs([("web/src/app.tsx", 3, 1)]).values())
    assert all(runs([("scripts/build.sh", 3, 1)]).values())


def test_run_on_every_pins_a_reviewer_and_panel_makes_the_rest_follow_the_rule():
    assert decide("security", stat=SITE_STAT, diff=SITE_DIFF, risk="low", labels=[], run_on="every").run
    assert not decide("ui", stat=[("docs/a.md", 1, 0)], diff="", risk="low", labels=[], run_on="panel").run
    assert decide("ui", stat=[("docs/a.md", 1, 0)], diff="", risk="low", labels=[], run_on=None).run  # UI: every by default


def test_a_review_label_always_runs_that_reviewer():
    d = decide("security", stat=SITE_STAT, diff=SITE_DIFF, risk="low", labels=["mifal:ready", "Review:Security"], run_on=None)
    assert d.run
    assert not decide("code", stat=SITE_STAT, diff=SITE_DIFF, risk="low", labels=["review:security"], run_on=None).run


def test_unknown_diff_or_risk_runs_everyone():
    assert decide("security", stat=None, diff="", risk="low", labels=[], run_on=None).run
    assert decide("security", stat=SITE_STAT, diff="", risk=None, labels=[], run_on=None).run
    assert decide(None, stat=SITE_STAT, diff="", risk="low", labels=[], run_on=None).run  # a custom agent
