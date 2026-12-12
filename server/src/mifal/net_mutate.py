"""Mutation sampler (R44): small mutations on lines the scenarios reach, a seeded sample, the kill score.

The original tree is never written: `LoopEnv.run_mutant` applies a mutant in a temporary copy."""

from __future__ import annotations

import random
import re

from .schemas import Mutant

_FLIPS = [(" == ", " != "), (" != ", " == "), (" >= ", " < "), (" <= ", " > "), (" > ", " <= "), (" < ", " >= "),
          (" and ", " or "), (" or ", " and "), (" && ", " || "), (" || ", " && "), (" === ", " !== "), (" !== ", " === ")]
_CONDITION = re.compile(r"^\s*(?:if|elif|while|\}?\s*else if)\b|^\s*return\b.*(?:==|!=|<|>|and|or|&&|\|\|)")
_CALL = re.compile(r"^(\s*)(?:await\s+)?([\w.]+)\((.*)\)\s*;?\s*$")  # a statement that is only a call
_NUMBER = re.compile(r"(?<![\w.])(\d+)(?![\w.])")
_SKIP = re.compile(r"^\s*(#|//|\*|/\*|import\b|from\b|def\b|class\b|@)")


def candidates(source: str, reached: set[int], file: str = "") -> list[Mutant]:
    """Flip-a-condition, drop-a-call and change-a-constant mutations, only on reached lines."""
    out: list[Mutant] = []
    for no, text in enumerate(source.splitlines(), start=1):
        if no not in reached or not text.strip() or _SKIP.match(text):
            continue
        if _CONDITION.match(text):
            for a, b in _FLIPS:
                if a in text:
                    out.append(Mutant(file=file, line=no, kind="flip_condition", before=text, after=text.replace(a, b, 1)))
                    break
        if m := _CALL.match(text):
            out.append(Mutant(file=file, line=no, kind="drop_call", before=text, after=f"{m.group(1)}pass" if file.endswith(".py") else f"{m.group(1)};"))
        if m := _NUMBER.search(text):
            out.append(Mutant(file=file, line=no, kind="change_constant", before=text,
                              after=text[:m.start()] + str(int(m.group(1)) + 1) + text[m.end():]))
    return out


def apply(source: str, m: Mutant) -> str:
    """The source with the mutant applied (a new string; nothing is written)."""
    lines = source.split("\n")
    lines[m.line - 1] = m.after
    return "\n".join(lines)


def sample(cands: list[Mutant], n: int = 50, seed: int = 0) -> list[Mutant]:
    """A deterministic sample of at most `n` (the same seed gives the same mutants)."""
    if len(cands) <= n:
        return list(cands)
    return random.Random(seed).sample(cands, n)


def score(mutants: list[Mutant]) -> float | None:
    """Killed over judged mutants in percent; None when none was judged."""
    judged = [m for m in mutants if m.killed is not None]
    if not judged:
        return None
    return round(100 * sum(1 for m in judged if m.killed) / len(judged), 1)
