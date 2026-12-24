"""#1414: the documents a design job reads, the limits of a type, the assumptions store and the quote check."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from mifal import design_assumptions as das
from mifal import design_documents as ddoc
from mifal import design_rules as rules
from mifal.config import load_project
from mifal.design_limits import py_limits, ts_limits
from mifal.design_schemas import collect_schemas
from mifal.runtime.redact import default_redactor

LAB = (
    "# Lab\n\n| field | meaning |\n|---|---|\n| `tickets`, `looks` | how many tickets (10 to 60) and after how many to look |\n"
    "| `budget_usd` | above 0, at most 100 |\n"
)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "docs" / "api").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    (root / "docs" / "lab.md").write_text(LAB)
    (root / "docs" / "api" / "openapi.yaml").write_text("openapi: 3.1.0\n")
    (root / "docs" / "big.md").write_text("x" * (ddoc.MAX_FILE_BYTES + 50 * 1024))
    (root / "docs" / "binary.json").write_bytes(b"\xff\xfe\x00")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("x = 1\n")
    (root / ".env.md").write_text("SECRET=1\n")
    os.symlink("/etc/hostname", root / "docs" / "link.md")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "docs")
    (root / "docs" / "draft.md").write_text("not committed\n")  # untracked
    (tmp_path / "outside.md").write_text("outside\n")
    return load_project(root)


# -- which names a text holds --------------------------------------------------------------------------------

def test_names_drop_links_anchors_lines_and_punctuation():
    text = (
        "Use the API of docs/lab.md and docs/api/1385/openapi.yaml. See https://example.com/docs/other.md and "
        "(docs/lab.md#limits), docs/lab.md:12, `src/app.py`, version 1.2.3, example.com, e.g. and /api/design-kit/kit.js."
    )
    assert ddoc.named_paths(text) == ["docs/lab.md", "docs/api/1385/openapi.yaml", "src/app.py"]
    assert ddoc.named_paths("", "README.md, ./docs/x.txt") == ["README.md", "docs/x.txt"]


# -- what is copied, what is left out and why --------------------------------------------------------------

def test_a_tracked_document_is_read_from_git_and_everything_else_is_left_out_with_its_reason(repo, tmp_path):
    text = (
        "docs/lab.md docs/api/openapi.yaml docs/draft.md docs/missing.md docs/big.md docs/link.md docs/binary.json "
        "src/app.py ../outside.md /etc/passwd.txt ~/notes.md .mifal/config.yaml .env.md"
    )
    docs = ddoc.collect(repo, text)
    assert docs.paths == ["docs/lab.md", "docs/api/openapi.yaml"]
    why = {x.path: x.reason for x in docs.left_out}
    assert why["docs/draft.md"] == "not committed to git"
    assert why["docs/missing.md"] == "not in the repo"
    assert why["docs/big.md"].startswith("too big (250 KB, the limit is 200 KB)")
    assert why["docs/link.md"] == "a link"
    assert why["docs/binary.json"] == "not text"
    assert why["src/app.py"] == "not a document"
    assert why["../outside.md"] == "outside the repo" and why["/etc/passwd.txt"] == "outside the repo"
    assert why["~/notes.md"] == "outside the repo"
    assert why[".mifal/config.yaml"] == "mifal's own folder"
    assert why[".env.md"] == "may hold secrets"


def test_the_committed_text_is_read_not_the_working_tree(repo):
    (repo.root / "docs" / "lab.md").write_text("changed but not committed: 5 to 9 tickets\n")
    docs = ddoc.collect(repo, "docs/lab.md")
    assert "10 to 60" in docs.files[0].text and "5 to 9" not in docs.files[0].text


def test_too_many_files_or_bytes_are_left_out_over_the_total_limit(repo, monkeypatch):
    monkeypatch.setattr(ddoc, "MAX_FILES", 1)
    docs = ddoc.collect(repo, "docs/lab.md docs/api/openapi.yaml")
    assert docs.paths == ["docs/lab.md"] and [(x.path, x.reason) for x in docs.left_out] == [("docs/api/openapi.yaml", "over the total limit")]


def test_a_folder_without_git_leaves_every_name_out_and_never_raises(tmp_path):
    root = tmp_path / "nogit"
    root.mkdir()
    (root / "a.md").write_text("a\n")
    docs = ddoc.collect(load_project(root), "a.md")
    assert docs.files == [] and [(x.path, x.reason) for x in docs.left_out] == [("a.md", "git could not be read")]


def test_the_copies_are_read_only_and_the_prompt_lists_files_and_left_out_names(repo, tmp_path):
    docs = ddoc.collect(repo, "docs/lab.md docs/missing.md")
    ddoc.write(docs, tmp_path / "out")
    target = tmp_path / "out" / "docs" / "lab.md"
    assert target.read_text() == LAB and not os.access(target, os.W_OK) or os.geteuid() == 0
    prompt = "\n".join(ddoc.prompt_lines(docs, "_docs"))
    assert "## Documents of the product" in prompt and "`_docs/docs/lab.md`" in prompt
    assert "`docs/missing.md`: not in the repo" in prompt and "list the difference as an assumption" in prompt
    none = "\n".join(ddoc.prompt_lines(ddoc.Documents(), "_docs"))
    assert "name no file" in none


# -- the limits of a type --------------------------------------------------------------------------------

PY_TYPE = '''
from typing import Annotated, Literal
from enum import Enum
from pydantic import BaseModel, Field

MAX_TICKETS = 60
Mode = Literal["trial", "explore"]
Budget = Annotated[float, Field(gt=0, le=100)]


class Kind(str, Enum):
    a = "alpha"
    b = "beta"


class ExperimentRequest(BaseModel):
    tickets: int = Field(10, ge=10, le=MAX_TICKETS)
    budget_usd: Budget
    mode: Mode | None = None
    kind: Kind = Kind.a
    name: str = Field(min_length=1, max_length=200)
    note: str = ""
'''


def test_python_limits_come_from_the_whole_class_aliases_enums_and_constants():
    assert py_limits(PY_TYPE) == {"ExperimentRequest": (
        "Limits: tickets 10 to 60; budget_usd above 0, at most 100; mode one of trial, explore; kind one of alpha, beta; "
        "name length 1 to 200"
    )}
    assert py_limits("def broken(:") == {}


def test_typescript_limits_are_the_string_unions_of_the_fields_and_of_an_alias():
    text = "type State = 'draft' | 'running';\ninterface Experiment {\n  state: State;\n  mode?: 'trial' | 'explore' | null;\n  name: string;\n}\n"
    block = text.splitlines()[1:]
    assert ts_limits(text, block) == "Limits: state one of draft, running; mode one of trial, explore"


def test_the_limits_of_a_type_are_in_the_fake_data_text_even_past_the_forty_lines(tmp_path):
    root = tmp_path / "p"
    (root / "server").mkdir(parents=True)
    filler = "".join(f"    f{i}: int = 0\n" for i in range(45))
    (root / "server" / "models.py").write_text(
        "from pydantic import BaseModel, Field\n\n\nclass Experiment(BaseModel):\n" + filler + "    tickets: int = Field(10, ge=10, le=60)\n"
    )
    got = collect_schemas(root, "experiment tickets", "")
    assert "### Experiment" in got.text and "Limits: tickets 10 to 60" in got.text
    assert "tickets: int" not in got.text  # the source is still cut at 40 lines: the limit line is what carries it


# -- assumptions -----------------------------------------------------------------------------------------------

BRIEF = "# Lab\n<!-- has-ui: true -->\n\n## Screens\n- **New experiment**: the form\n  - Empty\n"


def test_assumptions_are_stored_cleaned_and_a_repeat_is_not_asked_twice(tmp_path):
    red = default_redactor()
    raw = [
        {"text": "An experiment takes 6 to 60 tickets.", "screen": "new experiment", "settles": "docs/lab.md"},
        {"text": "Not now puts an experiment back to draft.", "screen": "Nowhere"},
        {"text": ""}, "junk", {"screen": "x"},
    ]
    assert das.add(tmp_path, "a", "v1", raw, BRIEF, red) == 2
    mine = das.items(tmp_path, "a")
    assert [(a["id"], a["screen"], a["status"], a["version"]) for a in mine] == [("s1", "New experiment", "open", "v1"), ("s2", "", "open", "v1")]
    # reworded, same numbers: a repeat; other numbers: a new guess; the same text again: a repeat
    assert das.add(tmp_path, "a", "v2", [
        {"text": "An experiment takes between 6 to 60 tickets"}, {"text": "An experiment takes 10 to 60 tickets."},
        {"text": "Not now puts an experiment back to draft."},
    ], BRIEF, red) == 1
    assert [a["id"] for a in das.items(tmp_path, "a")] == ["s1", "s2", "s3"]
    assert das.add(tmp_path, "a", "v2", "none", BRIEF, red) == 0 and das.add(tmp_path, "a", "v2", None, BRIEF, red) == 0
    assert das.add(tmp_path, "a", "v2", [{"text": f"guess number {i} about {chr(97 + i)}{chr(98 + i)}"} for i in range(20)], BRIEF, red) == das.MAX_PER_ANSWER


def test_the_not_checked_block_is_replaced_not_repeated_and_removed_when_nothing_is_open():
    body = "## Goal\n\nBuild it.\n"
    open_ = [{"text": "Six to sixty tickets.", "screen": "New experiment", "settles": "docs/lab.md", "status": "open"}]
    once = das.apply_not_checked(body, open_)
    assert "- Not checked: Six to sixty tickets (New experiment). To settle: docs/lab.md" in once
    assert "They are not requirements" in once
    assert das.apply_not_checked(once, open_) == once  # safe to run again
    both = das.apply_not_checked(once, [*open_, {"text": "Another guess.", "status": "open"}])
    assert both.count("## Not checked") == 1 and both.count("- Not checked:") == 2
    assert das.apply_not_checked(both, [{"text": "x", "status": "right"}]) == body  # nothing open: the block is gone


def test_open_assumptions_go_to_the_ticket_that_owns_the_screen_else_the_first():
    a = {"text": "one", "screen": "Detail", "status": "open"}
    b = {"text": "two", "screen": "", "status": "open"}
    got = das.owners([a, b], [("t1", ["Main"]), ("t2", ["Detail"])])
    assert got == {"t1": [b], "t2": [a]}


def test_the_prompt_lists_confirmed_corrected_and_open_assumptions():
    lines = "\n".join(das.prompt_lines([
        {"text": "A.", "status": "right"}, {"text": "B.", "status": "corrected", "correction": "C."}, {"text": "D.", "status": "open"},
    ]))
    assert "confirmed these" in lines and "- A." in lines and "- B. → right: C." in lines and "Still open" in lines and "- D." in lines
    assert das.prompt_lines([]) == []


# -- the quote check -------------------------------------------------------------------------------------------

def _docs() -> ddoc.Documents:
    return ddoc.Documents(files=[ddoc.Document("docs/lab.md", LAB, len(LAB))])


def test_a_quote_must_be_in_a_given_document_ignoring_marks_case_and_bars():
    docs = _docs()
    assert rules.find_document("HOW MANY tickets (10 to 60)", "docs/lab.md", docs) == "docs/lab.md"
    assert rules.find_document("| `tickets`, `looks` | how many tickets", "", docs) == "docs/lab.md"
    assert rules.find_document("tickets can be any number", "docs/lab.md", docs) is None
    assert rules.find_document("10", "docs/lab.md", docs) is None  # too short to prove anything


def test_a_contradiction_with_a_made_up_quote_is_dropped_with_a_warning():
    good = {"document": "docs/lab.md", "quote": "how many tickets (10 to 60)", "demo": "The demo takes 6 to 60 tickets."}
    bad = {"document": "docs/lab.md", "quote": "never happens", "demo": "The demo breaks a rule."}
    kept, warnings = rules.candidates([("ui", good), ("ux", bad)], _docs())
    assert [(a, d) for a, _, d in kept] == [("ui", "docs/lab.md")]
    assert len(warnings) == 1 and "its quote is in no given document" in warnings[0]
    assert rules.text_of(kept[0][1], "docs/lab.md") == 'The demo takes 6 to 60 tickets. docs/lab.md says: "how many tickets (10 to 60)"'


def test_the_review_says_whether_the_rules_were_checked():
    docs = _docs()
    assert rules.status(docs, {"docs/lab.md"}, set())["rules"] == "checked"
    assert rules.status(docs, set(), {"docs/lab.md"})["rules"] == "checked"
    unread = rules.status(docs, set(), set())
    assert unread["rules"] == "unread" and unread["documents_unread"] == ["docs/lab.md"]
    none = rules.status(ddoc.Documents(left_out=[ddoc.LeftOut("docs/x.md", "not in the repo")]), set(), set())
    assert none["rules"] == "no_documents" and none["documents_left_out"] == [{"path": "docs/x.md", "reason": "not in the repo"}]
    assert "not checked" in rules.NOT_CHECKED_LINE


def test_the_review_prompt_with_only_left_out_names_lists_them_and_does_not_crash():
    docs = ddoc.Documents(left_out=[ddoc.LeftOut("docs/x.md", "not in the repo")])
    text = "\n".join(rules.prompt_lines(docs, "/x"))
    assert "`docs/x.md`: not in the repo" in text and "do not judge the product's rules" in text
    assert text.count("## Documents of the product") == 1


def test_names_beyond_the_caps_are_counted_and_the_prompt_says_so(repo):
    names = [f"docs/n{i}.md" for i in range(ddoc.MAX_CANDIDATES + 5)]
    docs = ddoc.collect(repo, " ".join(names))
    assert docs.not_listed == 5 + (ddoc.MAX_CANDIDATES - ddoc.MAX_LEFT_OUT) and len(docs.left_out) == ddoc.MAX_LEFT_OUT
    text = "\n".join(ddoc.prompt_lines(docs, "/x"))
    assert f"{docs.not_listed} more named files were not looked at or listed" in text


def test_the_review_prompt_without_documents_says_not_to_judge_the_rules():
    text = "\n".join(rules.prompt_lines(ddoc.Documents(), "/x"))
    assert "do not judge the product's rules" in text
    with_docs = "\n".join(rules.prompt_lines(_docs(), "/x/docs"))
    assert "`/x/docs/docs/lab.md`" in with_docs and "`contradictions`" in with_docs
