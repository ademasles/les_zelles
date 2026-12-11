"""Agreement between two answer keys of one tender.

Two annotators key the same tender without seeing each other's key. Each key is
scored against the other under the strict scorer, the one models are scored with.
Strict matching asks for the key's words inside the other value, so it is not
symmetric ("PVC" is inside "PVC blanc", not the reverse): the agreement is the
mean of the two F1. The annotation guide treats a field below 0.8 as a rule to
make clearer.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from zelles.domain.spec import FIELD_CATALOG, Requirement
from zelles.evaluation.harness import Expected, score

CLEAR_RULE = 0.8


class FieldAgreement(BaseModel):
    first: int
    second: int
    f1: float


class Agreement(BaseModel):
    first: int
    second: int
    f1: float
    f1_second_on_first: float
    f1_first_on_second: float
    fields: dict[str, FieldAgreement]


def load_key(path: Path) -> list[Expected]:
    """An answer key, from its expected.json or the case folder holding it."""
    if path.is_dir():
        path /= "expected.json"
    return [Expected.model_validate(e) for e in json.loads(path.read_text("utf-8"))["requirements"]]


def _as_values(key: list[Expected]) -> list[Requirement]:
    return [
        Requirement(
            field=e.field,
            value=e.value if e.value is not None else f"{e.numeric or 0:g}",
            numeric_value=e.numeric,
        )
        for e in key
    ]


def _f1(reference: list[Expected], other: list[Expected]) -> float:
    found, _, extras, scored = score(_as_values(other), reference, strict=True)
    precision = (scored - len(extras)) / scored if scored else 0.0
    recall = found / len(reference) if reference else 0.0
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


def agreement(first: list[Expected], second: list[Expected]) -> Agreement:
    """Strict F1 of each key against the other, overall and per field."""
    fields: dict[str, FieldAgreement] = {}
    for field in (f for f in FIELD_CATALOG if any(e.field == f for e in [*first, *second])):
        a = [e for e in first if e.field == field]
        b = [e for e in second if e.field == field]
        fields[field.value] = FieldAgreement(
            first=len(a), second=len(b), f1=(_f1(a, b) + _f1(b, a)) / 2
        )
    one, two = _f1(first, second), _f1(second, first)
    return Agreement(
        first=len(first),
        second=len(second),
        f1=(one + two) / 2,
        f1_second_on_first=one,
        f1_first_on_second=two,
        fields=dict(sorted(fields.items(), key=lambda kv: (kv[1].f1, kv[0]))),
    )
