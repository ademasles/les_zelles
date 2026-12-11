"""Paired comparison of two evaluation reports on the same cases.

Two systems scored on the same tenders share most of their noise: a hard
tender is hard for both. Resampling the tenders once and scoring both systems
on each resample gives an interval for the difference that is much narrower
than either score's own interval, so a gain can be told from noise on a small
set. Reports hold counts only, so blind reports compare as well.
"""

from __future__ import annotations

import random
from collections.abc import Sequence

from pydantic import BaseModel, Field

from zelles.evaluation.harness import CaseReport, EvalReport, micro_f1

Pair = tuple[CaseReport, CaseReport]


class PairedScore(BaseModel):
    base: float
    new: float
    delta: float
    ci: tuple[float, float] = Field(description="95 % paired bootstrap interval of the delta.")
    up: int = Field(description="Cases whose F1 went up.")
    down: int = Field(description="Cases whose F1 went down.")


class Comparison(BaseModel):
    cases: int
    strict: PairedScore
    lenient: PairedScore
    strict_precision_delta: float
    strict_recall_delta: float


def pair_cases(base: EvalReport, new: EvalReport) -> list[Pair]:
    """Pair the cases of two reports, refusing reports scored on different keys."""
    if base.manifest and new.manifest and base.manifest.keys_sha256 != new.manifest.keys_sha256:
        msg = "the reports were scored against different keys"
        raise ValueError(msg)
    if [c.name for c in base.cases] != [c.name for c in new.cases]:
        msg = "the reports do not hold the same cases in the same order"
        raise ValueError(msg)
    return list(zip(base.cases, new.cases, strict=True))


def paired_score(
    pairs: Sequence[Pair], *, strict: bool, samples: int = 2000, seed: int = 0
) -> PairedScore:
    """Micro F1 of both runs, their difference and its paired bootstrap interval."""
    base = [b for b, _ in pairs]
    new = [n for _, n in pairs]
    before = micro_f1(base, strict=strict)[2]
    after = micro_f1(new, strict=strict)[2]
    if not pairs:
        return PairedScore(base=0.0, new=0.0, delta=0.0, ci=(0.0, 0.0), up=0, down=0)
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    deltas: list[float] = []
    for _ in range(samples):
        picks = rng.choices(range(len(pairs)), k=len(pairs))
        deltas.append(
            micro_f1([new[i] for i in picks], strict=strict)[2]
            - micro_f1([base[i] for i in picks], strict=strict)[2]
        )
    deltas.sort()
    ci = (deltas[int(0.025 * (samples - 1))], deltas[int(0.975 * (samples - 1))])
    changes = [(n.strict_f1 - b.strict_f1) if strict else (n.f1 - b.f1) for b, n in pairs]
    return PairedScore(
        base=before,
        new=after,
        delta=after - before,
        ci=ci,
        up=sum(c > 1e-9 for c in changes),
        down=sum(c < -1e-9 for c in changes),
    )


def compare(base: EvalReport, new: EvalReport) -> Comparison:
    """Compare a run with a reference run on the same cases and keys."""
    pairs = pair_cases(base, new)
    p0, r0, _ = micro_f1([b for b, _ in pairs], strict=True)
    p1, r1, _ = micro_f1([n for _, n in pairs], strict=True)
    return Comparison(
        cases=len(pairs),
        strict=paired_score(pairs, strict=True),
        lenient=paired_score(pairs, strict=False),
        strict_precision_delta=p1 - p0,
        strict_recall_delta=r1 - r0,
    )
