"""Environment-vs-code classification of failed checks (docs/repo-knowledge.md §6). Pure.

OWNER: S1. Contract stub.
"""

from __future__ import annotations

from ..schemas import CheckRunResult, FailureCategory


def classify_failure(result: CheckRunResult) -> FailureCategory | None:
    """`result.category` when the script set it; "environment" when the output/exit code shows the tool or its
    environment is broken (§6 list); else None (unknown). Never "code" from heuristics alone."""
    raise NotImplementedError
