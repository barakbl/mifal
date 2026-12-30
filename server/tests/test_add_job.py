"""#1019 (R30-R35, R52, R53, R54): the create/clone job: steps, retry, resume, bus progress, nothing deleted; its API."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from api_helpers import add_repo_dir, app_client, stub_factory

from mifal import repo_job, repo_review
from mifal.github.account import FakeGitHubAccount
from mifal.repo_job import AddJobs, Hooks, JobError
from mifal.runtime import explore_after_merge
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import AddJobRequest


@pytest.fixture
def uhome(tmp_path, monkeypatch):
    h = (tmp_path / "uhome").resolve()
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    return h


def _git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout


def _make(tmp_path, fake=None, register_fail=None):
    fake = fake or FakeGitHubAccount(tmp_path / "gh", user="orenk", orgs=["acme"])
    events: list[dict] = []
    registered: list[tuple[Path, bool]] = []
    after: list[tuple] = []

    def register(folder, explore):
        if register_fail:
            raise register_fail
        registered.append((folder, explore))
        return "new-repo"

    jobs = AddJobs(tmp_path / "mhome", Hooks(
        account=lambda: fake, register=register, after_create=lambda *a: after.append(a), publish=events.append,
    ))
    return jobs, fake, events, registered, after


def _create_req(folder, **kw):
    return AddJobRequest(kind="create", folder=str(folder), owner="orenk", name="new-idea", visibility="private", **kw)


def _statuses(job):
    return {s.id: s.status for s in job.steps}


def test_create_runs_every_step_and_pushes_to_the_new_repo(tmp_path, uhome):
    jobs, fake, events, registered, after = _make(tmp_path)
    folder = uhome / "dev" / "new-idea"
    job = jobs.create_job(_create_req(folder, description="An idea"), folder)
    done = jobs.run(job.id)
    assert done.status == "done" and done.repo_id == "new-repo" and done.github == "orenk/new-idea"
    assert [s.id for s in done.steps] == list(repo_job.CREATE_STEPS)
    assert all(s.status == "done" for s in done.steps)
    assert (folder / "README.md").read_text() == "# new-idea\n\nAn idea\n"
    bare = tmp_path / "gh" / "orenk" / "new-idea.git"
    assert "Initial commit" in _git(bare, "log", "--format=%s", "main")
    assert registered == [(folder, False)]  # R53: a new empty repo gets no explorer run now
    assert after == [("new-repo", folder, False)]
    assert not fake.name_available("orenk", "new-idea")


def test_progress_is_published_on_the_bus_for_every_step(tmp_path, uhome):
    jobs, _, events, _, _ = _make(tmp_path)
    folder = uhome / "p"
    jobs.run(jobs.create_job(_create_req(folder), folder).id)
    seen = [(e["job"]["status"], [s["status"] for s in e["job"]["steps"]]) for e in events if e["type"] == "add_job"]
    assert seen[0][0] == "running" and seen[-1][0] == "done"
    running_steps = [i for _, st in seen for i, s in enumerate(st) if s == "running"]
    assert sorted(set(running_steps)) == list(range(7))  # each step was seen running
    assert len(seen) >= 2 * 7


def test_a_failed_step_keeps_earlier_steps_and_retry_resumes_there(tmp_path, uhome, monkeypatch):
    jobs, fake, _, registered, _ = _make(tmp_path)
    folder = uhome / "keep"
    job = jobs.create_job(_create_req(folder), folder)
    real = repo_job._git
    fail = {"on": True}

    def flaky_git(cwd, *args, **kw):
        if args[0] == "push" and fail["on"]:
            raise JobError("git push failed: network down. next: fix that and retry")
        return real(cwd, *args, **kw)

    monkeypatch.setattr(repo_job, "_git", flaky_git)
    failed = jobs.run(job.id)
    assert failed.status == "failed" and failed.failed_step == "push"
    assert failed.error == "git push failed: network down. next: fix that and retry"
    assert _statuses(failed) == {**{s: "done" for s in repo_job.CREATE_STEPS[:5]}, "push": "failed", "add": "pending"}
    assert (folder / "README.md").exists() and (folder / ".git").exists()  # nothing deleted
    assert not fake.name_available("orenk", "new-idea")
    created = [c for c in fake.calls if c[0] == "create_repo"]

    fail["on"] = False
    jobs.retry(job.id)
    ok = jobs.run(job.id)
    assert ok.status == "done"
    assert [c for c in fake.calls if c[0] == "create_repo"] == created  # no second create
    assert len(registered) == 1


def test_a_github_failure_is_a_one_line_error_and_retry_creates_the_repo(tmp_path, uhome):
    jobs, fake, _, _, _ = _make(tmp_path)
    folder = uhome / "gh-fail"
    job = jobs.create_job(_create_req(folder), folder)
    fake.fail_next("get_repo", "HTTP 403 rate limit exceeded")
    failed = jobs.run(job.id)
    assert failed.failed_step == "gh_repo_create"
    assert failed.error.startswith("GitHub refused this") and "next:" in failed.error
    jobs.retry(job.id)
    assert jobs.run(job.id).status == "done"


def test_a_taken_name_fails_the_step_without_touching_the_other_repo(tmp_path, uhome):
    jobs, fake, _, _, _ = _make(tmp_path)
    fake.add_repo("orenk", "new-idea")
    folder = uhome / "taken"
    out = jobs.run(jobs.create_job(_create_req(folder), folder).id)
    assert out.failed_step == "gh_repo_create" and "already exists on GitHub" in out.error
    assert (folder / ".git").exists()


def test_reopening_resumes_an_interrupted_job(tmp_path, uhome):
    """R34: a new runner on the same home finds the job, marks it interrupted and carries on from where it stopped."""
    jobs, fake, _, registered, _ = _make(tmp_path)
    folder = uhome / "reopen"
    job = jobs.create_job(_create_req(folder), folder)
    jobs.hooks.register = lambda f, e: (_ for _ in ()).throw(KeyboardInterrupt)  # the process "dies" in `add`
    with pytest.raises(KeyboardInterrupt):
        jobs.run(job.id)
    stored = jobs.get(job.id)
    assert stored.status == "running" and _statuses(stored)["push"] == "done"

    again, _, events, registered2, _ = _make(tmp_path, fake=fake)
    assert again.recover() == 1
    resumed = again.get_for_folder(folder)
    assert resumed.status == "interrupted" and resumed.id == job.id
    assert resumed.failed_step == "add"  # the dialog can say where it stopped
    again.retry(job.id)
    done = again.run(job.id)
    assert done.status == "done" and registered2 == [(folder, False)]
    assert len([c for c in fake.calls if c[0] == "create_repo"]) == 1


def test_a_running_job_cannot_be_started_twice(tmp_path, uhome):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "twice"
    job = jobs.create_job(_create_req(folder), folder)
    jobs.retry(job.id)  # still alive? no thread: not running, so a retry is fine
    jobs.run(job.id)
    with pytest.raises(JobError, match="already done"):
        jobs.retry(job.id)


def test_existing_files_are_kept_and_never_overwritten(tmp_path, uhome):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "has-files"
    folder.mkdir()
    (folder / "README.md").write_text("mine\n")
    (folder / ".gitignore").write_text("*.log\n")
    (folder / "app.py").write_text("x = 1\n")
    assert jobs.run(jobs.create_job(_create_req(folder), folder).id).status == "done"
    assert (folder / "README.md").read_text() == "mine\n" and (folder / ".gitignore").read_text() == "*.log\n"
    assert "app.py" in _git(tmp_path / "gh" / "orenk" / "new-idea.git", "ls-tree", "-r", "--name-only", "main")


def test_a_gitignored_secret_is_not_committed(tmp_path, uhome):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "secret"
    folder.mkdir()
    (folder / ".env").write_text("TOKEN=1\n")
    (folder / ".gitignore").write_text("/.env\n")
    assert jobs.run(jobs.create_job(_create_req(folder), folder).id).status == "done"
    assert ".env\n" not in _git(tmp_path / "gh" / "orenk" / "new-idea.git", "ls-tree", "-r", "--name-only", "main").replace(".gitignore", "")


def _big(monkeypatch, folder, *names, size=3000):
    """Files over the (lowered) 100 MB limit: the check is the same, the files stay small."""
    monkeypatch.setattr(repo_review, "BIG_BYTES", 2000)
    for name in names:
        (folder / name).write_bytes(b"x" * size)


def _has_head(folder) -> bool:
    return subprocess.run(["git", "-C", str(folder), "rev-parse", "--verify", "-q", "HEAD"], capture_output=True).returncode == 0


def test_a_file_over_100_mb_fails_before_the_first_commit_and_retry_works_once_it_is_ignored(tmp_path, uhome, monkeypatch):
    jobs, _, _, registered, _ = _make(tmp_path)
    folder = uhome / "big"
    folder.mkdir()
    (folder / "app.py").write_text("x = 1\n")
    _big(monkeypatch, folder, "data.bin")
    job = jobs.create_job(_create_req(folder), folder)

    failed = jobs.run(job.id)

    assert failed.status == "failed" and failed.failed_step == "commit"
    assert failed.error.startswith("GitHub refuses files over 100 MB: data.bin (") and "MB)" in failed.error
    assert failed.error.endswith("next: add it to .gitignore, then retry")
    assert not _has_head(folder) and registered == []  # no commit was made: Retry can still change what goes into it
    assert _git(folder, "diff", "--cached", "--name-only") == ""  # and nothing was staged

    (folder / ".gitignore").write_text("data.bin\n")
    jobs.retry(job.id)
    done = jobs.run(job.id)
    assert done.status == "done", done.error
    remote = _git(tmp_path / "gh" / "orenk" / "new-idea.git", "ls-tree", "-r", "--name-only", "main").split()
    assert "app.py" in remote and "data.bin" not in remote
    assert (folder / "data.bin").exists()  # the file stays where it was


def test_a_big_file_that_an_earlier_try_staged_and_that_is_ignored_now_stays_out_of_the_commit(tmp_path, uhome, monkeypatch):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "staged"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    (folder / "app.py").write_text("x = 1\n")
    _big(monkeypatch, folder, "data.bin")
    _git(folder, "add", "-A")  # what a failed first try left behind
    (folder / ".gitignore").write_text("data.bin\n")

    assert jobs.run(jobs.create_job(_create_req(folder), folder).id).status == "done"

    remote = _git(tmp_path / "gh" / "orenk" / "new-idea.git", "ls-tree", "-r", "--name-only", "main").split()
    assert "app.py" in remote and "data.bin" not in remote and (folder / "data.bin").exists()


def test_a_big_file_of_git_lfs_is_allowed(tmp_path, uhome, monkeypatch):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "lfs"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    (folder / ".gitattributes").write_text("*.bin filter=lfs diff=lfs merge=lfs -text\n")
    _big(monkeypatch, folder, "model.bin")
    assert repo_review.big_files(folder) == []
    (folder / "other.dat").write_bytes(b"x" * 3000)
    assert [name for name, _ in repo_review.big_files(folder)] == ["other.dat"]  # only the LFS file is let through


def test_many_big_files_are_named_up_to_five_and_counted(tmp_path, uhome, monkeypatch):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "many"
    folder.mkdir()
    _big(monkeypatch, folder, *[f"d{i}.bin" for i in range(7)])
    failed = jobs.run(jobs.create_job(_create_req(folder), folder).id)
    assert failed.status == "failed" and failed.error.count(".bin (") == 5 and " and 2 more. next: add them to .gitignore" in failed.error


def test_clone_from_a_bare_repo_registers_with_an_explorer(tmp_path, uhome):
    jobs, fake, _, registered, after = _make(tmp_path)
    seed = tmp_path / "seed"
    seed.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "f.txt").write_text("hi")
    _git(seed, "add", "-A")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    remote = fake.add_repo("acme", "tool", pushed_at="2026-01-01T00:00:00Z")
    _git(seed, "push", "-q", remote.clone_url, "HEAD:main")
    folder = uhome / "dev" / "tool"
    job = jobs.create_job(AddJobRequest(kind="clone", folder=str(folder), source="https://github.com/acme/tool.git"), folder)
    done = jobs.run(job.id)
    assert done.status == "done" and [s.id for s in done.steps] == list(repo_job.CLONE_STEPS)
    assert (folder / "f.txt").read_text() == "hi" and done.github == "acme/tool"
    assert registered == [(folder, True)] and after == []  # a cloned repo has code: explore as usual


def test_clone_of_a_missing_repo_fails_with_a_hint(tmp_path, uhome):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "nope"
    out = jobs.run(jobs.create_job(AddJobRequest(kind="clone", folder=str(folder), source="acme/none"), folder).id)
    assert out.failed_step == "clone" and "next:" in out.error


def test_clone_into_a_folder_with_files_fails_and_keeps_them(tmp_path, uhome):
    jobs, fake, _, _, _ = _make(tmp_path)
    fake.add_repo("acme", "tool")
    folder = uhome / "full"
    folder.mkdir()
    (folder / "mine.txt").write_text("x")
    out = jobs.run(jobs.create_job(AddJobRequest(kind="clone", folder=str(folder), source="acme/tool"), folder).id)
    assert out.failed_step == "folder" and (folder / "mine.txt").read_text() == "x"


def test_job_thread_runs_and_stop_joins_it(tmp_path, uhome):
    jobs, _, _, _, _ = _make(tmp_path)
    folder = uhome / "threaded"
    job = jobs.create_job(_create_req(folder), folder)
    jobs.spawn(job.id)
    jobs.join(job.id)
    assert jobs.get(job.id).status == "done"
    jobs.stop()


def test_explore_after_merge_marker_is_taken_once(project):
    paths = RuntimePaths(project)
    assert explore_after_merge.take(paths) is False
    explore_after_merge.defer(paths)
    assert explore_after_merge.pending(paths)
    assert explore_after_merge.take(paths) is True and explore_after_merge.take(paths) is False


# -- API -------------------------------------------------------------------------------------------


@pytest.fixture
def api(project, web_dist, uhome, tmp_path):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        c.app.state.hub.github_account = FakeGitHubAccount(tmp_path / "gh", user="orenk", orgs=["acme"])
        yield c


def _wait(api, job_id):
    api.app.state.hub.add_jobs.join(job_id)
    return api.get(f"/api/add/jobs/{job_id}").json()


def test_api_owners_name_free_and_search(api):
    fake = api.app.state.hub.github_account
    fake.add_repo("orenk", "old", pushed_at="2025-01-01T00:00:00Z")
    fake.add_repo("acme", "fresh", pushed_at="2026-01-01T00:00:00Z", private=True)
    assert api.get("/api/github/owners").json() == {"user": "orenk", "owners": ["orenk", "acme"]}
    assert api.get("/api/github/name-free", params={"owner": "orenk", "name": "old"}).json()["free"] is False
    assert api.get("/api/github/name-free", params={"owner": "orenk", "name": "brand-new"}).json()["free"] is True
    assert api.get("/api/github/name-free", params={"owner": "orenk", "name": "bad name"}).status_code == 422
    body = api.get("/api/github/repos").json()
    assert [r["full_name"] for r in body["repos"]] == ["acme/fresh", "orenk/old"]
    assert body["repos"][0]["pushed_at"] == "2026-01-01T00:00:00Z" and body["repos"][0]["private"] is True
    assert [r["full_name"] for r in api.get("/api/github/repos", params={"q": "OLD"}).json()["repos"]] == ["orenk/old"]
    assert api.get("/api/github/repos", params={"q": "zzz"}).json()["repos"] == []  # R29


def test_api_github_error_is_a_502_with_next(api):
    api.app.state.hub.github_account.fail_next("owners", "HTTP 401 bad credentials")
    r = api.get("/api/github/owners")
    assert r.status_code == 502 and "next:" in r.json()["detail"] and r.json()["reason"] == "github_error"


def test_api_parse_and_already_added(api, uhome):
    add_repo_dir(api, uhome / "dev" / "tool", "tool", github="acme/tool")
    ok = api.post("/api/github/parse", json={"text": "https://github.com/Acme/Tool.git"}).json()
    assert ok["full_name"] == "Acme/Tool" and ok["already_added"] is True and ok["repo_id"] == "tool"
    new = api.post("/api/github/parse", json={"text": "acme/other"}).json()
    assert new["already_added"] is False and new["repo_id"] is None
    assert api.post("/api/github/parse", json={"text": "not a repo"}).status_code == 422
    api.app.state.hub.github_account.add_repo("acme", "tool")
    listed = api.get("/api/github/repos").json()["repos"][0]
    assert listed["already_added"] is True and listed["repo_id"] == "tool"


def test_api_clone_of_an_added_repo_is_refused_with_its_id(api, uhome):
    add_repo_dir(api, uhome / "dev" / "tool", "tool", github="acme/tool")
    r = api.post("/api/add/jobs", json={"kind": "clone", "folder": str(uhome / "x"), "source": "acme/tool"})
    assert r.status_code == 409 and r.json()["reason"] == "already_added" and r.json()["repo_id"] == "tool"


def test_api_review_and_ignore(api, uhome):
    folder = uhome / "rev"
    folder.mkdir()
    (folder / ".env").write_text("A=1")
    (folder / "a.txt").write_text("a")
    body = api.post("/api/add/review", json={"folder": str(folder), "visibility": "public"}).json()
    assert body["warning"] == "strong" and body["secret_count"] == 1 and body["folder"] == "~/rev"
    assert str(uhome) not in str(body)
    ign = api.post("/api/add/review/ignore", json={"folder": str(folder), "paths": [".env"]}).json()
    assert ign == {"added": [".env"], "already": []}
    assert api.post("/api/add/review", json={"folder": str(folder)}).json()["warning"] == "none"
    assert api.post("/api/add/review", json={"folder": "/etc"}).status_code == 403


def test_api_create_job_end_to_end(api, uhome):
    folder = uhome / "dev" / "brand-new"
    r = api.post("/api/add/jobs", json={"kind": "create", "folder": str(folder), "owner": "orenk", "name": "brand-new", "visibility": "public"})
    assert r.status_code == 202
    job = _wait(api, r.json()["id"])
    assert job["status"] == "done", job
    hub = api.app.state.hub
    assert job["repo_id"] in hub.ids()
    ctx = hub.get(job["repo_id"])
    assert explore_after_merge.pending(RuntimePaths(ctx.project))
    assert not ctx.workflows.exists("design")  # not asked for
    assert api.get("/api/add/jobs", params={"folder": str(folder)}).json()["jobs"][0]["id"] == job["id"]
    from mifal.home import load_global_settings

    g = load_global_settings(hub.home)
    assert (g.add_repo_owner, g.add_repo_visibility, g.add_repo_parent) == ("orenk", "public", str(folder.parent))


def test_api_create_job_seeds_the_design_workflow_when_chosen(api, uhome):
    assert api.get("/api/add/options").json()["design_available"] is True
    folder = uhome / "designed"
    r = api.post("/api/add/jobs", json={"kind": "create", "folder": str(folder), "owner": "orenk", "name": "designed", "seed_design": True})
    job = _wait(api, r.json()["id"])
    assert job["status"] == "done", job
    ctx = api.app.state.hub.get(job["repo_id"])
    assert ctx.workflows.exists("design")


def test_api_design_choice_is_refused_when_there_is_no_template(api, uhome, monkeypatch):
    monkeypatch.setattr("mifal.templates.has_template", lambda t: False)
    assert api.get("/api/add/options").json()["design_available"] is False
    r = api.post("/api/add/jobs", json={"kind": "create", "folder": str(uhome / "d"), "owner": "orenk", "name": "d", "seed_design": True})
    assert r.status_code == 422 and r.json()["reason"] == "design_unavailable"


def test_api_job_outside_home_is_403_and_bad_name_is_422(api, uhome):
    r = api.post("/api/add/jobs", json={"kind": "create", "folder": "/tmp/nope", "owner": "orenk", "name": "x"})
    assert r.status_code == 403 and str(uhome) not in r.text
    r = api.post("/api/add/jobs", json={"kind": "create", "folder": str(uhome / "z"), "owner": "orenk", "name": "bad name"})
    assert r.status_code == 422 and r.json()["reason"] == "bad_name"


def test_api_failed_job_retry_from_the_failed_step(api, uhome):
    fake = api.app.state.hub.github_account
    fake.fail_next("create_repo", "HTTP 500 server error")
    folder = uhome / "retry-me"
    r = api.post("/api/add/jobs", json={"kind": "create", "folder": str(folder), "owner": "orenk", "name": "retry-me"})
    failed = _wait(api, r.json()["id"])
    assert failed["status"] == "failed" and failed["failed_step"] == "gh_repo_create"
    assert [s["status"] for s in failed["steps"]][:3] == ["done", "done", "done"]
    again = api.post(f"/api/add/jobs/{failed['id']}/retry")
    assert again.status_code == 202
    assert _wait(api, failed["id"])["status"] == "done"
    assert api.post(f"/api/add/jobs/{failed['id']}/retry").status_code == 409
    assert api.get("/api/add/jobs/nope").status_code == 404
    assert api.post("/api/add/jobs/nope/retry").status_code == 404


def test_api_clone_job_end_to_end(api, uhome, tmp_path):
    fake = api.app.state.hub.github_account
    remote = fake.add_repo("acme", "lib")
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "x").write_text("1")
    _git(seed, "add", "-A")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    _git(seed, "push", "-q", remote.clone_url, "HEAD:main")
    folder = uhome / "lib"
    r = api.post("/api/add/jobs", json={"kind": "clone", "folder": str(folder), "source": "git@github.com:acme/lib.git"})
    job = _wait(api, r.json()["id"])
    assert job["status"] == "done", job
    assert (folder / "x").read_text() == "1" and job["repo_id"] in api.app.state.hub.ids()
