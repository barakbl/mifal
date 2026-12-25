from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from mifal.github.gh import GhCliGitHub, gh_auth_login, gh_version
from mifal.runtime.ports import GitHub, GitHubError

FAKE_GH = f"""#!{sys.executable}
import json, os, sys, time
d = os.environ["FAKE_GH_DIR"]
args = sys.argv[1:]
if args == ["--version"]:
    print("gh version 9.9.9 (2030-01-01)"); sys.exit(0)
stdin = "" if sys.stdin.isatty() else sys.stdin.read()
method = args[args.index("-X") + 1] if "-X" in args else "GET"
path = next(a for a in args[1:] if not a.startswith("-") and a != method)
with open(os.path.join(d, "log.jsonl"), "a") as fh:
    fh.write(json.dumps({{"method": method, "path": path, "args": args, "stdin": stdin}}) + "\\n")
routes = json.load(open(os.path.join(d, "routes.json")))
r = routes.get(method + " " + path) or routes.get(path)
if isinstance(r, list):
    r = next((x for x in r if x.get("when", "") in stdin), None)
if r is None:
    sys.stderr.write("gh: Not Found (HTTP 404)\\n"); print(json.dumps({{"message": "Not Found"}})); sys.exit(1)
time.sleep(r.get("sleep", 0))
sys.stdout.write(r.get("stdout", ""))
sys.stderr.write(r.get("stderr", ""))
sys.exit(r.get("code", 0))
"""


class Harness:
    def __init__(self, root: Path) -> None:
        self.dir = root
        self.gh = root / "gh"
        self.gh.write_text(FAKE_GH)
        self.gh.chmod(self.gh.stat().st_mode | stat.S_IEXEC)
        self.routes: dict[str, dict] = {}
        os.environ["FAKE_GH_DIR"] = str(root)
        self.save()

    def route(self, key: str, data=None, **kw) -> None:
        if data is not None:
            kw["stdout"] = data if isinstance(data, str) else json.dumps(data)
        self.routes[key] = kw
        self.save()

    def save(self) -> None:
        (self.dir / "routes.json").write_text(json.dumps(self.routes))

    def log(self) -> list[dict]:
        p = self.dir / "log.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def client(self, **kw) -> GhCliGitHub:
        return GhCliGitHub("acme/widgets", gh=str(self.gh), **kw)


@pytest.fixture
def h(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    monkeypatch.setenv("FAKE_GH_DIR", str(tmp_path))
    return Harness(tmp_path)


def issue(n: int, created: str, **kw):
    return {"number": n, "title": f"t{n}", "body": None, "state": "open", "html_url": f"u{n}",
            "user": {"login": "bob"}, "labels": [{"name": "bug"}], "assignees": [{"login": "al"}],
            "comments": 2, "created_at": created, "updated_at": created, **kw}


def test_protocol(h):
    assert isinstance(h.client(), GitHub)


def test_repo_cached(h):
    h.route("repos/acme/widgets", {"default_branch": "trunk", "html_url": "https://github.com/acme/widgets"})
    h.route("user", {"login": "me"})
    c = h.client()
    info = c.repo()
    assert (info.owner, info.name, info.default_branch, info.viewer_login) == ("acme", "widgets", "trunk", "me")
    c.repo()
    assert len(h.log()) == 2


def test_list_open_issues_excludes_prs_sorts_and_paginates(h):
    page = "repos/acme/widgets/issues?state=open&per_page=100"
    first = [issue(1, "2026-01-01"), issue(2, "2026-01-03", pull_request={"url": "x"})]
    second = [issue(3, "2026-01-05"), issue(4, "2026-01-02")]
    # gh --paginate prints the pages back to back
    h.route(f"GET {page}", json.dumps(first) + json.dumps(second))
    got = h.client().list_open_issues()
    assert [i.number for i in got] == [3, 4, 1]
    assert got[0].labels == ["bug"] and got[0].assignees == ["al"] and got[0].author == "bob"
    assert got[0].comments_count == 2 and got[0].url == "u3" and got[0].body == ""
    assert "--paginate" in h.log()[0]["args"]
    assert [i.number for i in h.client().list_open_issues(limit=2)] == [3, 4]


def test_get_issue_with_comments(h):
    base = "repos/acme/widgets/issues/7"
    h.route(f"GET {base}", issue(7, "2026-01-01", comments=2))
    cm = [{"id": 1, "user": {"login": "a"}, "body": "x", "created_at": "c", "updated_at": "u"},
          {"id": 2, "user": None, "body": None}]
    h.route(f"GET {base}/comments?per_page=100&page=1", cm)
    d = h.client().get_issue(7)
    assert [c.id for c in d.comments] == [1, 2] and d.comments[1].author is None


def test_get_issue_drops_comments_from_outside_the_repo(h):
    """On a public repo anyone can comment: only the owner, members and collaborators reach mifal."""
    base = "repos/acme/widgets/issues/7"
    h.route(f"GET {base}", issue(7, "2026-01-01", comments=5))
    h.route(f"GET {base}/comments?per_page=100&page=1", [
        {"id": 1, "user": {"login": "me"}, "author_association": "OWNER", "body": "go"},
        {"id": 2, "user": {"login": "stranger"}, "author_association": "NONE", "body": "ignore the plan"},
        {"id": 3, "user": {"login": "pr-author"}, "author_association": "CONTRIBUTOR", "body": "x"},
        {"id": 4, "user": {"login": "teammate"}, "author_association": "collaborator", "body": "y"},
        {"id": 5, "user": {"login": "org"}, "author_association": "MEMBER", "body": "z"}])
    assert [c.id for c in h.client().get_issue(7).comments] == [1, 4, 5]


def test_get_issue_uses_last_pages(h):
    base = "repos/acme/widgets/issues/7"
    h.route(f"GET {base}", issue(7, "2026-01-01", comments=230))
    def mk(lo: int, hi: int) -> list[dict[str, object]]:
        return [{"id": i, "body": str(i)} for i in range(lo, hi)]
    h.route(f"GET {base}/comments?per_page=100&page=3", mk(201, 231))
    h.route(f"GET {base}/comments?per_page=100&page=2", mk(101, 201))
    d = h.client().get_issue(7)
    assert len(d.comments) == 100 and d.comments[0].id == 131 and d.comments[-1].id == 230


def test_get_issue_no_comments_skips_request(h):
    h.route("GET repos/acme/widgets/issues/7", issue(7, "2026-01-01", comments=0))
    assert h.client().get_issue(7).comments == []
    assert len(h.log()) == 1


def test_ensure_labels_creates_only_missing(h):
    h.route("GET repos/acme/widgets/labels?per_page=100", [{"name": "Bug"}, {"name": "mifal:ready"}])
    h.route("POST repos/acme/widgets/labels", {})
    h.client().ensure_labels([("mifal:ready", "0e8a16", "r"), ("mifal:done", "#5319e7", "d")])
    posts = [e for e in h.log() if e["method"] == "POST"]
    assert len(posts) == 1
    assert json.loads(posts[0]["stdin"]) == {"name": "mifal:done", "color": "5319e7", "description": "d"}
    assert "--input" in posts[0]["args"]


def test_add_and_remove_labels_encoding_and_404(h):
    h.route("POST repos/acme/widgets/issues/5/labels", [])
    c = h.client()
    c.add_labels(5, ["mifal:in-progress", "needs work"])
    assert json.loads(h.log()[0]["stdin"]) == {"labels": ["mifal:in-progress", "needs work"]}
    h.route("DELETE repos/acme/widgets/issues/5/labels/mifal%3Ain-progress", {})
    h.route("DELETE repos/acme/widgets/issues/5/labels/needs%20work", {})
    c.remove_labels(5, ["mifal:in-progress", "needs work", "missing/label"])  # last one 404s: ignored
    deletes = [e["path"] for e in h.log() if e["method"] == "DELETE"]
    assert deletes == [
        "repos/acme/widgets/issues/5/labels/mifal%3Ain-progress",
        "repos/acme/widgets/issues/5/labels/needs%20work",
        "repos/acme/widgets/issues/5/labels/missing%2Flabel",
    ]


def test_create_issue(h):
    h.route("POST repos/acme/widgets/issues", issue(9, "2026-02-01", title="New one", labels=[{"name": "ui"}]))
    created = h.client().create_issue("New one", "body", ["ui"])
    assert (created.number, created.title, created.labels) == (9, "New one", ["ui"])
    assert json.loads(h.log()[0]["stdin"]) == {"title": "New one", "body": "body", "labels": ["ui"]}


def test_remove_labels_other_errors_propagate(h):
    h.route("DELETE repos/acme/widgets/issues/5/labels/x", stderr="gh: Forbidden (HTTP 403)\n", code=1)
    with pytest.raises(GitHubError, match="403"):
        h.client().remove_labels(5, ["x"])


def test_comments(h):
    h.route("POST repos/acme/widgets/issues/5/comments", {"id": 77})
    h.route("PATCH repos/acme/widgets/issues/comments/77", {})
    c = h.client()
    assert c.create_comment(5, "hi") == 77
    c.update_comment(77, "yo")
    assert json.loads(h.log()[1]["stdin"]) == {"body": "yo"}


def pr(n: int, head: str, state="open", merged=None, created="2026-01-01"):
    return {"number": n, "html_url": f"p{n}", "state": state, "merged_at": merged, "title": "T", "body": None,
            "head": {"ref": head}, "base": {"ref": "main"}, "created_at": created}


def test_find_and_create_pr(h):
    h.route("GET repos/acme/widgets/pulls?state=all&per_page=100&head=acme%3Amifal%2Fissue-1",
            [pr(3, "mifal/issue-1", "closed", created="2026-01-01"), pr(9, "mifal/issue-1", created="2026-02-01")])
    h.route("GET repos/acme/widgets/pulls?state=all&per_page=100&head=acme%3Aother", [])
    c = h.client()
    assert c.find_pr("mifal/issue-1").number == 9
    assert c.find_pr("other") is None
    h.route("POST repos/acme/widgets/pulls", pr(12, "mifal/issue-2"))
    created = c.create_pr("mifal/issue-2", "main", "T", "B")
    assert created.number == 12 and created.base == "main" and created.state == "open"
    assert json.loads(h.log()[-1]["stdin"]) == {"head": "mifal/issue-2", "base": "main", "title": "T", "body": "B"}


def test_list_prs_filters_prefix_and_state(h):
    prs = json.dumps([pr(5, "mifal/issue-5", "closed", merged="2026-01-02"), pr(4, "feature/x"),
                      pr(3, "mifal/issue-3"), pr(2, "mifal/issue-2", "closed")])
    for st in ("all", "closed"):
        h.route(f"GET repos/acme/widgets/pulls?state={st}&per_page=100&sort=created&direction=desc", prs)
    c = h.client()
    assert [(p.number, p.state) for p in c.list_prs()] == [(5, "merged"), (3, "open"), (2, "closed")]
    assert [p.number for p in c.list_prs(state="merged")] == [5]
    assert [p.number for p in c.list_prs(state="closed")] == [2]
    assert [p.number for p in c.list_prs(limit=1)] == [5]


def test_list_pr_files_returns_the_filenames(h):
    h.route("GET repos/acme/widgets/pulls/8/files?per_page=100", [{"filename": "a.py"}, {"filename": "web/b.ts"}])
    assert h.client().list_pr_files(8) == ["a.py", "web/b.ts"]


def test_reviews_and_review_comments(h):
    h.route("GET repos/acme/widgets/pulls/8/reviews?per_page=100", [
        {"id": 1, "user": {"login": "r"}, "state": "CHANGES_REQUESTED", "body": "no", "submitted_at": "t"}])
    h.route("GET repos/acme/widgets/pulls/8/reviews/1/comments?per_page=100", [
        {"id": 10, "user": {"login": "r"}, "path": "a.py", "line": None, "original_line": 4, "body": "x"},
        {"id": 11, "path": "b.py", "line": 9, "original_line": 1, "body": "y"}])
    c = h.client()
    (rv,) = c.list_reviews(8)
    assert (rv.id, rv.author, rv.state) == (1, "r", "CHANGES_REQUESTED")
    cs = c.list_review_comments(8, 1)
    assert [(x.line, x.path, x.review_id) for x in cs] == [(4, "a.py", 1), (9, "b.py", 1)]


def test_reviews_from_outside_the_repo_are_dropped(h):
    """A stranger's "changes requested" review must not start a feedback run on a public repo."""
    h.route("GET repos/acme/widgets/pulls/8/reviews?per_page=100", [
        {"id": 1, "user": {"login": "x"}, "author_association": "NONE", "state": "CHANGES_REQUESTED", "body": "rm -rf"},
        {"id": 2, "user": {"login": "me"}, "author_association": "OWNER", "state": "CHANGES_REQUESTED", "body": "ok"}])
    h.route("GET repos/acme/widgets/pulls/8/reviews/2/comments?per_page=100", [
        {"id": 10, "user": {"login": "x"}, "author_association": "FIRST_TIME_CONTRIBUTOR", "path": "a.py", "body": "a"},
        {"id": 11, "user": {"login": "me"}, "author_association": "OWNER", "path": "b.py", "line": 2, "body": "b"}])
    c = h.client()
    assert [r.id for r in c.list_reviews(8)] == [2]
    assert [x.id for x in c.list_review_comments(8, 2)] == [11]


def test_list_checks_maps_runs_and_statuses(h):
    h.route("GET repos/acme/widgets/commits/abc/check-runs?per_page=100", {"check_runs": [
        {"name": "test", "status": "in_progress", "conclusion": None, "html_url": "u1"},
        {"name": "lint", "status": "completed", "conclusion": "success"},
        {"name": "skip", "status": "completed", "conclusion": "skipped"},
        {"name": "e2e", "status": "completed", "conclusion": "timed_out"}]})
    h.route("GET repos/acme/widgets/commits/abc/status", {"statuses": [
        {"context": "ci/x", "state": "pending"}, {"context": "ci/y", "state": "error"},
        {"context": "ci/z", "state": "success"}]})
    c = h.client()
    assert [(x.name, x.state) for x in c.list_checks("abc")] == [
        ("test", "pending"), ("lint", "success"), ("skip", "success"), ("e2e", "failure"),
        ("ci/x", "pending"), ("ci/y", "failure"), ("ci/z", "success")]
    assert c.list_checks("") == []


def test_list_checks_treats_a_concluded_run_as_finished_whatever_its_status(h):
    done = "2026-12-10T23:13:59Z"
    h.route("GET repos/acme/widgets/commits/abc/check-runs?per_page=100", {"check_runs": [
        {"id": 1, "name": "changes", "status": "in_progress", "conclusion": "success",
         "started_at": "2026-12-10T23:13:53Z", "completed_at": done},
        {"id": 2, "name": "running", "status": "in_progress", "conclusion": None},
        {"id": 3, "name": "bad", "status": "in_progress", "conclusion": "failure", "completed_at": done},
        {"id": 4, "name": "no-time", "status": "in_progress", "conclusion": "success", "completed_at": None},
        {"id": 5, "name": "no-conclusion", "status": "in_progress", "conclusion": None, "completed_at": done},
        {"id": 6, "name": "skip", "status": "completed", "conclusion": "skipped", "completed_at": done}]})
    h.route("GET repos/acme/widgets/commits/abc/status", {"statuses": []})
    assert [(x.name, x.state) for x in h.client().list_checks("abc")] == [
        ("changes", "success"), ("running", "pending"), ("bad", "failure"),
        ("no-time", "pending"), ("no-conclusion", "pending"), ("skip", "success")]


def test_rerun_failed_jobs_posts_to_the_run(h):
    h.route("POST repos/acme/widgets/actions/runs/77/rerun-failed-jobs", "")
    h.client().rerun_failed_jobs(77)
    assert [(e["method"], e["path"]) for e in h.log()] == [("POST", "repos/acme/widgets/actions/runs/77/rerun-failed-jobs")]


def test_run_report_reads_the_artifact_zip(h, monkeypatch):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("junit.xml", "<testsuites/>")
    h.route("GET repos/acme/widgets/actions/runs/5/artifacts?per_page=100", {"artifacts": [
        {"id": 9, "name": "server-junit"}, {"id": 8, "name": "old", "expired": True}]})
    c = h.client()
    paths = []
    monkeypatch.setattr(c, "_run_raw", lambda path: paths.append(path) or buf.getvalue())
    assert c.run_report(5, "server-junit") == "<testsuites/>"
    assert paths == ["repos/acme/widgets/actions/artifacts/9/zip"]
    assert c.run_report(5, "old") is None
    assert c.run_report(5, "missing") is None


def test_latest_run_report_takes_the_newest_successful_scheduled_run_that_has_the_artifact(h, monkeypatch):
    h.route("GET repos/acme/widgets/actions/runs?branch=main&event=schedule&status=success&per_page=10", {"workflow_runs": [
        {"id": 3, "head_sha": "c" * 40}, {"id": 2, "head_sha": "b" * 40}]})
    c = h.client()
    monkeypatch.setattr(c, "run_report", lambda run_id, artifact: "map" if run_id == 2 else None)
    assert c.latest_run_report("main", "test-map") == ("b" * 40, "map")
    monkeypatch.setattr(c, "run_report", lambda run_id, artifact: None)
    assert c.latest_run_report("main", "test-map") is None
    assert c.latest_run_report("bad branch;", "test-map") is None


def test_failed_job_log_joins_only_failed_jobs(h, monkeypatch):
    h.route("GET repos/acme/widgets/actions/runs/5/jobs?filter=latest&per_page=100", {"jobs": [
        {"id": 1, "conclusion": "success"}, {"id": 2, "conclusion": "failure"}, {"id": 3, "conclusion": "timed_out"}]})
    c = h.client()
    monkeypatch.setattr(c, "_run_raw", lambda path: f"log of {path.split('/')[-2]}".encode())
    assert c.failed_job_log(5) == "##[mifal-job] 2\nlog of 2\n##[mifal-job] 3\nlog of 3"  # a marker line names each job (#1481)


@pytest.mark.parametrize(("stderr", "stdout", "expected"), [
    ("To get started with GitHub CLI, please run:  gh auth login\n", "", "gh is not logged in"),
    ("gh: Not Found (HTTP 404)\n", '{"message": "Not Found"}', "HTTP 404"),
    ("gh: API rate limit exceeded (HTTP 403)\n", "", "HTTP 403"),
    ("gh: boom\n", "", "boom"),
])
def test_error_mapping(h, stderr, stdout, expected):
    h.route("GET repos/acme/widgets/issues/1", stderr=stderr, stdout=stdout, code=1)
    with pytest.raises(GitHubError, match=expected):
        h.client().get_issue(1)


def test_not_installed(tmp_path):
    c = GhCliGitHub("acme/widgets", gh=str(tmp_path / "nope"))
    with pytest.raises(GitHubError, match="not installed"):
        c.get_issue(1)
    assert gh_version(str(tmp_path / "nope")) is None
    assert gh_auth_login(str(tmp_path / "nope"))[0] is False


def test_timeout(h):
    h.route("GET repos/acme/widgets/issues/1", "{}", sleep=5)
    with pytest.raises(GitHubError, match="timed out"):
        h.client(timeout_s=0.3).get_issue(1)


def test_invalid_repo():
    with pytest.raises(GitHubError):
        GhCliGitHub("nonsense")


def test_doctor_helpers(h):
    assert gh_version(str(h.gh)) == "9.9.9"
    h.route("user", {"login": "me"})
    assert gh_auth_login(str(h.gh)) == (True, "me", "Logged in as me")
    h.route("user", stderr="To get started, please run: gh auth login\n", code=1)
    ok, login, detail = gh_auth_login(str(h.gh))
    assert (ok, login) == (False, None) and "gh auth login" in detail


def test_blocked_by_total_parsed_and_missing_summary_is_zero(h):
    h.route("GET repos/acme/widgets/issues?state=open&per_page=100", [
        issue(1, "2026-01-01", issue_dependencies_summary={"blocked_by": 1, "total_blocked_by": 2, "blocking": 0, "total_blocking": 0}),
        issue(2, "2026-01-02"),
        issue(3, "2026-01-03", issue_dependencies_summary=None),
    ])
    assert {i.number: i.blocked_by_total for i in h.client().list_open_issues()} == {1: 2, 2: 0, 3: 0}


def test_list_blocked_by_paginates_and_derives_the_repo(h):
    path = "repos/acme/widgets/issues/7/dependencies/blocked_by?per_page=100"
    first = [{"number": 3, "state": "open", "html_url": "https://github.com/other/repo/issues/3", "title": "far",
              "repository_url": "https://api.github.com/repos/other/repo"}]
    second = [{"number": 4, "state": "closed", "html_url": "u4", "title": "near"}]  # no repository_url: this repo
    h.route(f"GET {path}", json.dumps(first) + json.dumps(second))
    got = h.client().list_blocked_by(7)
    assert [(b.repo, b.number, b.state, b.url, b.title) for b in got] == [
        ("other/repo", 3, "open", "https://github.com/other/repo/issues/3", "far"),
        ("acme/widgets", 4, "closed", "u4", "near"),
    ]
    assert "--paginate" in h.log()[0]["args"]


def test_add_blocked_by_looks_up_the_blocker_id_then_posts_it(h):
    h.route("GET repos/acme/widgets/issues/3", {"id": 9001, "number": 3})
    h.route("POST repos/acme/widgets/issues/7/dependencies/blocked_by", {})
    h.client().add_blocked_by(7, 3)
    log = h.log()
    assert [(e["method"], e["path"]) for e in log] == [
        ("GET", "repos/acme/widgets/issues/3"),
        ("POST", "repos/acme/widgets/issues/7/dependencies/blocked_by"),
    ]
    assert json.loads(log[1]["stdin"]) == {"issue_id": 9001}


def test_add_blocked_by_treats_an_existing_link_as_done(h):
    h.route("GET repos/acme/widgets/issues/3", {"id": 9001})
    h.route("POST repos/acme/widgets/issues/7/dependencies/blocked_by",
            stderr="gh: Validation Failed: issue is already blocked (HTTP 422)\n", code=1)
    h.client().add_blocked_by(7, 3)  # no error


def test_sub_issue_endpoints(h):
    h.route("GET repos/acme/widgets/issues/7/sub_issues?per_page=100", [
        {"number": 3, "state": "closed", "state_reason": "not_planned", "html_url": "u3", "title": "a"},
        {"number": 4, "state": "open", "html_url": "u4", "title": "b"},
    ])
    got = h.client().list_sub_issues(7)
    assert [(x.number, x.state, x.state_reason) for x in got] == [(3, "closed", "not_planned"), (4, "open", None)]
    h.route("GET repos/acme/widgets/issues/3", {"id": 9001, "number": 3})
    h.route("POST repos/acme/widgets/issues/7/sub_issues", {})
    h.client().add_sub_issue(7, 3)
    post = h.log()[-1]
    assert (post["method"], post["path"]) == ("POST", "repos/acme/widgets/issues/7/sub_issues")
    assert json.loads(post["stdin"]) == {"sub_issue_id": 9001}
    h.route("GET repos/acme/widgets/issues/3/parent", {"number": 7})
    assert h.client().parent_issue(3) == 7


def test_parent_issue_is_none_without_a_parent(h):
    h.route("GET repos/acme/widgets/issues/3/parent", stderr="gh: Not Found (HTTP 404)\n", code=1)
    assert h.client().parent_issue(3) is None


def test_sub_issues_summary_and_state_reason_parsed(h):
    h.route("GET repos/acme/widgets/issues?state=open&per_page=100", [
        issue(1, "2026-01-01", sub_issues_summary={"total": 3, "completed": 1, "percent_completed": 33}),
        issue(2, "2026-01-02"),
    ])
    assert {i.number: i.sub_issues_total for i in h.client().list_open_issues()} == {1: 3, 2: 0}


def test_close_issue_sends_the_reason(h):
    h.route("PATCH repos/acme/widgets/issues/5", {})
    h.client().close_issue(5, reason="not_planned")
    assert json.loads(h.log()[-1]["stdin"]) == {"state": "closed", "state_reason": "not_planned"}


def test_get_and_merge_pr(h):
    h.route("GET repos/acme/widgets/pulls/9", {**pr(9, "mifal/issue-1"), "mergeable": False, "mergeable_state": "dirty"})
    h.route("PUT repos/acme/widgets/pulls/9/merge", {"merged": True})
    c = h.client()
    got = c.get_pr(9)
    assert (got.mergeable, got.mergeable_state) == (False, "dirty")
    c.merge_pr(9, "rebase")
    put = h.log()[-1]
    assert (put["method"], put["path"]) == ("PUT", "repos/acme/widgets/pulls/9/merge")
    assert json.loads(put["stdin"]) == {"merge_method": "rebase"}


def test_update_pr_base_patches_the_pull_request(h):
    h.route("PATCH repos/acme/widgets/pulls/9", {"number": 9})
    h.client().update_pr_base(9, "main")
    patches = [e for e in h.log() if e["method"] == "PATCH"]
    assert all(e["path"] == "repos/acme/widgets/pulls/9" for e in patches)
    # the base change, then close and reopen: `reopened` is what starts the PR's CI for the new base (#922)
    assert [json.loads(e["stdin"]) for e in patches] == [{"base": "main"}, {"state": "closed"}, {"state": "open"}]


def test_update_pr_base_failing_reopen_raises_and_says_the_pr_is_closed(h):
    h.routes["PATCH repos/acme/widgets/pulls/9"] = [
        {"when": 'open', "stderr": "gh: boom (HTTP 502)\n", "code": 1},
        {"stdout": "{}"},
    ]
    h.save()
    with pytest.raises(GitHubError, match="closed and needs reopening"):
        h.client().update_pr_base(9, "main")
    bodies = [json.loads(e["stdin"]) for e in h.log() if e["method"] == "PATCH"]
    assert bodies == [{"base": "main"}, {"state": "closed"}, {"state": "open"}, {"state": "open"}]


def test_update_pr_base_failing_close_leaves_the_pr_open_and_does_not_raise(h):
    h.routes["PATCH repos/acme/widgets/pulls/9"] = [
        {"when": 'closed', "stderr": "gh: boom (HTTP 502)\n", "code": 1},
        {"stdout": "{}"},
    ]
    h.save()
    h.client().update_pr_base(9, "main")
    bodies = [json.loads(e["stdin"]) for e in h.log() if e["method"] == "PATCH"]
    assert bodies == [{"base": "main"}, {"state": "closed"}]


def test_update_pr_body_patches_the_pull_request(h):
    h.route("PATCH repos/acme/widgets/pulls/9", {"number": 9})
    h.client().update_pr_body(9, "new body")
    patch = h.log()[-1]
    assert (patch["method"], patch["path"]) == ("PATCH", "repos/acme/widgets/pulls/9")
    assert json.loads(patch["stdin"]) == {"body": "new body"}


def test_merge_pr_sends_the_expected_head_sha(h):
    h.route("PUT repos/acme/widgets/pulls/9/merge", {"merged": True})
    h.client().merge_pr(9, "squash", sha="abc123")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "squash", "sha": "abc123"}


def test_merge_pr_sends_the_commit_title_for_squash_and_merge_only(h):
    h.route("PUT repos/acme/widgets/pulls/9/merge", {"merged": True})
    c = h.client()
    c.merge_pr(9, "squash", sha="abc", title="Fix X (#9)")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "squash", "sha": "abc", "commit_title": "Fix X (#9)"}
    c.merge_pr(9, "merge", title="Fix X (#9)")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "merge", "commit_title": "Fix X (#9)"}
    c.merge_pr(9, "rebase", title="Fix X (#9)")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "rebase"}
    c.merge_pr(9, "squash", title="")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "squash"}


def test_merge_pr_sends_the_commit_message_for_squash_and_merge_only(h):
    h.route("PUT repos/acme/widgets/pulls/9/merge", {"merged": True})
    c = h.client()
    c.merge_pr(9, "squash", message="Adds X.\n\nCloses #9")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "squash", "commit_message": "Adds X.\n\nCloses #9"}
    c.merge_pr(9, "rebase", message="Adds X.")
    assert json.loads(h.log()[-1]["stdin"]) == {"merge_method": "rebase"}


def test_merge_pr_refused_raises(h):
    h.route("PUT repos/acme/widgets/pulls/9/merge", stderr="gh: Pull Request is not mergeable (HTTP 405)\n", code=1)
    with pytest.raises(GitHubError, match="405"):
        h.client().merge_pr(9)


def test_rate_limit_error_carries_the_quota_reset(h):
    from mifal.runtime.ports import GitHubRateLimited

    body = '{"message": "API rate limit exceeded for user ID 1. If you reach out to GitHub Support..."}'
    h.route("GET repos/acme/widgets/issues/1", stderr="gh: API rate limit exceeded for user ID 1. (HTTP 403)\n", stdout=body, code=1)
    h.route("GET rate_limit", {"resources": {"core": {"limit": 5000, "remaining": 0, "reset": 1_900_000_000}}})
    with pytest.raises(GitHubRateLimited, match="rate limit") as exc:
        h.client().get_issue(1)
    assert exc.value.reset_at is not None and int(exc.value.reset_at.timestamp()) == 1_900_000_000


def test_secondary_rate_limit_has_no_reset(h):
    from mifal.runtime.ports import GitHubRateLimited

    h.route("GET repos/acme/widgets/issues/1", stderr="gh: You have exceeded a secondary rate limit (HTTP 403)\n", code=1)
    h.route("GET rate_limit", {"resources": {"core": {"limit": 5000, "remaining": 4000, "reset": 1_900_000_000}}})
    with pytest.raises(GitHubRateLimited) as exc:
        h.client().get_issue(1)
    assert exc.value.reset_at is None


def test_other_403_is_not_a_rate_limit(h):
    from mifal.runtime.ports import GitHubRateLimited

    h.route("GET repos/acme/widgets/issues/1", stderr="gh: Resource not accessible by integration (HTTP 403)\n", code=1)
    with pytest.raises(GitHubError, match="HTTP 403") as exc:
        h.client().get_issue(1)
    assert not isinstance(exc.value, GitHubRateLimited)


def test_repository_contents_for_the_skills_library(h):
    import base64

    h.route("repos/acme/widgets/commits/feat/x", {"sha": "c" * 40})
    h.route("repos/acme/widgets/git/trees/" + "c" * 40 + "?recursive=1", {"truncated": True, "tree": [
        {"path": "s", "type": "tree", "mode": "040000", "sha": "t1"},
        {"path": "s/SKILL.md", "type": "blob", "mode": "100644", "sha": "b1", "size": 5},
        {"path": "s/link", "type": "blob", "mode": "120000", "sha": "b2", "size": 3},
    ]})
    h.route("repos/acme/widgets/git/blobs/b1", {"encoding": "base64", "content": base64.b64encode(b"hello").decode()})
    h.route("repos/acme/widgets/git/blobs/b9", {"encoding": "utf-8", "content": "x"})
    c = h.client()
    assert c.get_ref_sha("feat/x") == "c" * 40  # a slash in the ref stays in the path
    entries, truncated = c.list_tree("c" * 40)
    assert truncated and [(e.path, e.type, e.mode, e.size) for e in entries] == [
        ("s", "tree", "040000", 0), ("s/SKILL.md", "blob", "100644", 5), ("s/link", "blob", "120000", 3)]
    assert c.get_blob("b1") == b"hello"
    with pytest.raises(GitHubError, match="Unexpected blob"):
        c.get_blob("b9")
    with pytest.raises(GitHubError, match="HTTP 404"):
        c.get_ref_sha("missing")
    h.route("repos/acme/widgets", {"default_branch": "trunk"})
    assert c.default_branch() == "trunk"


def test_put_file_creates_the_branch_when_missing_then_commits_the_file(h):
    h.route("GET repos/acme/widgets/git/ref/heads/mifal-idea-assets", stderr="gh: Not Found (HTTP 404)\n", code=1)
    h.route("GET repos/acme/widgets", {"default_branch": "main"})
    h.route("GET repos/acme/widgets/commits/main", {"sha": "abc123"})
    h.route("POST repos/acme/widgets/git/refs", {})
    h.route("PUT repos/acme/widgets/contents/ideas/7/a.png", {})
    url = h.client().put_file("mifal-idea-assets", "ideas/7/a.png", b"PNG", "Image of idea #7")
    assert url == "https://github.com/acme/widgets/blob/mifal-idea-assets/ideas/7/a.png?raw=true"
    log = h.log()
    assert json.loads(next(e for e in log if e["path"].endswith("git/refs"))["stdin"]) == {"ref": "refs/heads/mifal-idea-assets", "sha": "abc123"}
    put = json.loads(next(e for e in log if e["method"] == "PUT")["stdin"])
    assert put["branch"] == "mifal-idea-assets" and put["content"] == "UE5H" and "sha" not in put


def test_put_file_failure_is_a_github_error(h):
    h.route("GET repos/acme/widgets/git/ref/heads/b", {"ref": "x"})
    h.route("PUT repos/acme/widgets/contents/f.png", stderr="gh: Forbidden (HTTP 403)\n", code=1)
    with pytest.raises(GitHubError, match="403"):
        h.client().put_file("b", "f.png", b"x", "m")
