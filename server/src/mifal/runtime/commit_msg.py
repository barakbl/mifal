"""The commit messages mifal writes on a ticket branch: the ticket's name as the subject, the step in the body."""

from __future__ import annotations

SUBJECT_MAX = 72


def cut_at_word(text: str, limit: int) -> str:
    """`text` on one line, cut at a word so it is at most `limit` characters (a single long word is cut hard)."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if text[limit] != " " and " " in cut:  # the cut falls inside a word: drop it
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip(" ,;:-")


def branch_commit_message(number: int, title: str, detail: str) -> str:
    """`mifal(#N): <title>` (at most 72 characters; the prefix is what `carried_subjects` recognises), a blank line, `detail`."""
    prefix = f"mifal(#{number}): "
    name = cut_at_word(title, SUBJECT_MAX - len(prefix)) or "changes"
    return f"{prefix}{name}\n\n{detail}"

FINAL_DETAIL = "Final changes before delivery"
