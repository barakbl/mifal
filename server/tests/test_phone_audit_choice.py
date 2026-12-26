"""#1508: which pages the phone audit checks on GitHub, with the repo's real route list and real file paths."""

from pathlib import Path

import pytest

from mifal import phone_audit_choice as pac
from mifal.phone_audit import load_routes

ROOT = Path(__file__).resolve().parents[2]


def pr(*paths: str) -> pac.Choice:
    return pac.choose(ROOT, "pull_request", list(paths))


def test_one_page_checks_only_that_page_with_all_its_views():
    c = pr("web/src/features/triage/TriagePage.tsx")
    assert c.mode == "pages" and c.routes == ["/triage", "/triage/recent", "/r/:repo/triage/:number"]
    total = sum(pac.views(r) for r in load_routes(ROOT))
    assert c.summary == f"3 of {total} views: /triage, /triage/recent, /r/:repo/triage/:number"


def test_a_page_with_extra_views_counts_them_all():
    c = pr("web/src/features/dashboard/DashboardPage.tsx")
    assert c.mode == "pages" and "/dashboard" in c.routes
    assert int(c.summary.split(" of ")[0]) >= 2


def test_a_page_plus_a_test_file_is_still_that_page():
    c = pr("web/src/features/triage/TriagePage.tsx", "web/src/features/triage/TriagePage.test.tsx")
    assert c.mode == "pages" and c.routes[0] == "/triage"


@pytest.mark.parametrize("path", [
    "web/src/index.css", "web/src/App.tsx", "web/src/components/ui/button.tsx", "web/src/components/Header.tsx",
])
def test_a_shared_file_checks_all_pages_and_says_which(path):
    c = pr(path, "web/src/features/triage/TriagePage.tsx")
    assert c.mode == "all" and c.summary == f"all pages: {path} changed"


def test_a_file_no_page_claims_checks_all_pages():
    c = pr("web/src/features/grill/Grill.tsx")
    assert c.mode == "all" and "web/src/features/grill/Grill.tsx" in c.summary


def test_web_files_outside_src_check_all_pages():
    assert pr("web/package.json").mode == "all"
    assert pr("web/e2e/helpers.ts").mode == "all"


@pytest.mark.parametrize("path", [
    "web/src/features/triage/TriagePage.test.tsx", "web/src/test/setup.ts", "web/src/lib/api/types.ts",
    "web/src/lib/api/types/runs.ts", "web/e2e/board.spec.ts", "web/src/features/board/fixtures.ts",
    "web/src/features/runs/testUtils.tsx", "docs/ci.md", "server/src/mifal/board.py",
])
def test_tests_types_fixtures_and_server_files_need_no_audit(path):
    c = pr(path)
    assert c.mode == "none" and c.summary.startswith("no audit")


def test_a_fixture_the_seed_imports_counts_as_its_page():
    assert "web/src/features/lab/fixtures" in pac.seed_imports(ROOT)
    c = pr("web/src/features/lab/fixtures.ts")
    assert c.mode == "pages" and c.routes


@pytest.mark.parametrize("path", [
    "web/e2e/phone-audit.spec.ts", "web/e2e/phone-audit-rules.ts", "web/e2e/phone-seed.ts", "web/e2e/phone-routes.json",
    "server/src/mifal/layout_rules/rules.mjs", "server/src/mifal/phone_audit.py", "scripts/phone_audit_comment.py", ".github/workflows/ci.yml",
])
def test_a_change_to_the_audit_itself_checks_all_pages(path):
    c = pr(path, "web/src/features/triage/TriagePage.tsx")
    assert c.mode == "all" and path in c.summary


def test_many_shared_files_are_counted_in_the_summary():
    c = pr("web/src/index.css", "web/src/App.tsx", "web/src/components/ui/a.tsx")
    assert c.summary == "all pages: web/src/index.css (+2 more) changed"


def test_an_empty_change_needs_no_audit():
    assert pr().mode == "none"


def test_a_push_to_main_has_no_audit_and_the_nightly_run_checks_all_pages():
    assert pac.choose(ROOT, "push", ["web/src/index.css"]).mode == "none"
    c = pac.choose(ROOT, "schedule", [])
    assert c.mode == "all" and c.summary == "all pages: nightly run"
    assert pac.choose(ROOT, "workflow_dispatch", []).summary == "all pages: manual run"


def test_an_unreadable_route_list_means_all_pages(tmp_path):
    assert pac.choose(tmp_path, "pull_request", ["web/src/features/triage/TriagePage.tsx"]).mode == "all"


def test_main_prints_the_output_lines(monkeypatch, capsys):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("web/src/features/triage/TriagePage.tsx\n"))
    assert pac.main(["--event", "pull_request", "--root", str(ROOT)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "audit=pages" and lines[1].startswith("audit_routes=/triage,") and lines[2].startswith("audit_summary=3 of ")
    monkeypatch.setattr("sys.stdin", io.StringIO("web/src/index.css\n"))
    pac.main(["--event", "pull_request", "--root", str(ROOT)])
    assert capsys.readouterr().out.splitlines()[:2] == ["audit=all", "audit_routes="]


@pytest.mark.parametrize("path, page", [
    ("web/src/features/review/ReviewForm.tsx", "/r/:repo/runs/:ticket/:seq"),
    ("web/src/features/review/QuestionCard.tsx", "/inbox"),
    ("web/src/features/deploy/DeployMerged.tsx", "/r/:repo/w/:workflow"),
    ("web/src/features/runs/StepSections.tsx", "/r/:repo/w/:workflow"),
])
def test_a_component_used_by_another_page_checks_that_page_too(path, page):
    c = pr(path)
    assert c.mode == "pages" and page in c.routes
