"""Evaluation harness: score extraction on a golden set of annotated CCTPs.

Layout: ``evals/golden/<case>/`` holds the source (``cctp.pdf|docx|md|txt``) and
``expected.json`` with the requirements a careful estimator would list. A
prediction matches an expectation when the field is the same and the value
matches (numbers exactly, text by containment after accent folding).
Predictions are grouped by field and value, since keys list a value once per
tender, and groups are matched to expected requirements one to one. Precision
counts value groups; recall counts expected requirements. Wording variants
are folded by ``retrieval.text.comparable``, shared with the sheet's merge of
near-duplicate values.

Two scores are reported. The lenient one also looks in the cited quote, which
credits a correct line whose extracted value is garbled. The strict one looks
at the extracted value only: it is what an estimator reads in the sheet.
Micro F1 comes with a 95 % bootstrap interval over cases (tenders), so a
change smaller than the interval is noise.

A third score, overlap, gives partial credit: each expected value is paired with
at most one predicted value, and the pair scores the share of words they have in
common (token F1). A value cut too short or running on too long scores between 0
and 1, where the strict score gives 0 or 1. It measures how well values are
bounded, apart from whether they are found.

A run can save its predictions (one spec sheet per case) and be scored again
later from them, so a costly model run is made once and re-scored with any scorer.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import subprocess
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from zelles import __version__
from zelles.config import Settings
from zelles.domain.documents import Chunk
from zelles.domain.spec import Requirement, SpecField, SpecSheet
from zelles.domain.validators import parse_aev
from zelles.llm.registry import create_embedder, create_llm
from zelles.retrieval.text import comparable

SOURCE_NAMES = ("cctp.pdf", "cctp.docx", "cctp.md", "cctp.txt")


class Expected(BaseModel):
    field: SpecField
    value: str | None = None
    numeric: float | None = None


class FieldCounts(BaseModel):
    """Strict counts for one field, summed into the per-field table."""

    expected: int = 0
    found: int = 0
    predicted: int = 0
    correct: int = 0

    def add(self, other: FieldCounts) -> None:
        self.expected += other.expected
        self.found += other.found
        self.predicted += other.predicted
        self.correct += other.correct

    @property
    def misses(self) -> int:
        return self.expected - self.found

    @property
    def extras(self) -> int:
        return self.predicted - self.correct


class RuleCounts(BaseModel):
    """Strict counts for one rule: the value groups it found, and how many were right."""

    predicted: int = 0
    correct: int = 0

    def add(self, other: RuleCounts) -> None:
        self.predicted += other.predicted
        self.correct += other.correct

    @property
    def extras(self) -> int:
        return self.predicted - self.correct


class ItemCounts(BaseModel):
    """The recap's items and the values shown on each, against an item key."""

    expected: int = 0
    found: int = 0
    predicted: int = 0
    values_expected: int = 0
    values_shown: int = Field(default=0, description="Value groups shown on the items found.")
    values_found: int = Field(default=0, description="Key values shown on their own item.")
    values_to_check: int = Field(
        default=0, description="Value groups offered to check on the items found, not shown."
    )
    found_to_check: int = Field(
        default=0, description="Key values missing from their item's cells but offered to check."
    )
    lines_to_check: int = Field(
        default=0,
        description="Lines the recap offers to check, on every item: a shared clause once.",
    )
    missed: dict[str, int] = Field(
        default_factory=dict, description="Key values not shown on their own item, by cause."
    )
    missed_by_field: dict[str, int] = Field(
        default_factory=dict,
        description="The same, by field and cause: 'hardware not_read'.",
    )
    extra: dict[str, int] = Field(
        default_factory=dict, description="Values shown on an item that its key lacks, by cause."
    )
    shown_by_field: dict[str, int] = Field(
        default_factory=dict, description="Value groups shown on the items found, by field."
    )
    found_by_field: dict[str, int] = Field(
        default_factory=dict, description="Key values shown on their own item, by field."
    )
    expected_by_field: dict[str, int] = Field(
        default_factory=dict, description="Key values of the items, found or not, by field."
    )

    def add(self, other: ItemCounts) -> None:
        for name in type(self).model_fields:
            mine, theirs = getattr(self, name), getattr(other, name)
            if isinstance(mine, dict):
                for cause, n in theirs.items():
                    mine[cause] = mine.get(cause, 0) + n
            else:
                setattr(self, name, mine + theirs)

    @property
    def coverage(self) -> float:
        return _ratio(self.values_found, self.values_expected)

    @property
    def pasteable(self) -> float:
        return _ratio(self.values_found, self.values_shown)


class SizeCounts(BaseModel):
    """The sizes the CCTP gives the items, against the sizes the tender's DPGF lines give.

    The DPGF is an answer key that costs nothing: a size a DPGF line of the item gives
    too is right, unless both documents are wrong the same way. Only an item's own sizes
    count, not its parts' or a limit.
    """

    items: int = 0
    sized: int = Field(default=0, description="Items with a size of their own from the CCTP.")
    priced: int = Field(default=0, description="Items whose DPGF lines give a size.")
    both: int = Field(default=0, description="Items with a size from each.")
    checked: int = Field(
        default=0, description="CCTP sizes on the items whose DPGF lines give a size."
    )
    agreed: int = Field(default=0, description="Of those, sizes a DPGF line of the item gives.")
    unread: int = Field(default=0, description="DPGFs that could not be read.")

    def add(self, other: SizeCounts) -> None:
        for name in type(self).model_fields:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    @property
    def agreement(self) -> float:
        return _ratio(self.agreed, self.checked)


class CaseReport(BaseModel):
    name: str
    predicted: int
    expected: int
    true_positives: int
    correct_predictions: int
    strict_true_positives: int
    strict_correct_predictions: int
    precision: float
    recall: float
    f1: float
    strict_precision: float
    strict_recall: float
    strict_f1: float
    grounded_rate: float
    cost_usd: float | None
    seconds: float
    overlap: float = Field(default=0.0, description="Sum of token F1 over paired values.")
    misses: list[str] = Field(default_factory=list)
    extras: list[str] = Field(default_factory=list)
    fields: dict[str, FieldCounts] = Field(default_factory=dict)
    rules: dict[str, RuleCounts] = Field(default_factory=dict)
    items: ItemCounts | None = Field(default=None, description="Against the case's item key.")
    sizes: SizeCounts | None = Field(default=None, description="Against the case's DPGF.")
    failed_groups: int = Field(default=0, description="Model calls that failed.")


class RunManifest(BaseModel):
    """What produced a score, so two numbers can be told apart months later."""

    scorer_version: str
    package_version: str
    git_commit: str | None = Field(description="Commit of the code, '+dirty' if modified.")
    keys_sha256: str = Field(description="Hash of every case's expected.json, in case order.")
    cases: int
    model: str
    embedding_model: str
    item_keys_sha256: str | None = Field(
        default=None, description="Hash of the cases' items.json, when any has one."
    )
    predictions: str | None = Field(
        default=None, description="Folder of saved predictions scored, when no model ran."
    )
    rules: bool = Field(default=True, description="Whether the rules engine ran.")
    reader: str | None = Field(
        default=None,
        description="How the model read: 'groups', or 'articles' with the examples' hash.",
    )
    started_at: datetime


class EvalReport(BaseModel):
    model: str
    manifest: RunManifest | None = None
    cases: list[CaseReport]
    precision: float
    recall: float
    f1: float
    f1_ci: tuple[float, float]
    strict_precision: float
    strict_recall: float
    strict_f1: float
    strict_f1_ci: tuple[float, float]
    overlap_precision: float = 0.0
    overlap_recall: float = 0.0
    overlap_f1: float = 0.0
    misses: list[str]
    fields: dict[str, FieldCounts] = Field(default_factory=dict)
    rules: dict[str, RuleCounts] = Field(
        default_factory=dict, description="Strict counts per rule, most extras first."
    )
    items: ItemCounts | None = Field(
        default=None, description="Summed over the cases that have an item key."
    )
    sizes: SizeCounts | None = Field(
        default=None, description="Summed over the cases that have a DPGF."
    )

    def blinded(self) -> EvalReport:
        """Counts only: no case names, values or quotes (for a held-out set).

        Per-rule counts are dropped too: they would point at the rules to change,
        and rules are tuned on train only.
        """
        cases = [
            c.model_copy(update={"name": f"case {i}", "misses": [], "extras": [], "rules": {}})
            for i, c in enumerate(self.cases, 1)
        ]
        return self.model_copy(update={"cases": cases, "misses": [], "rules": {}})


def git_commit(path: Path | None = None) -> str | None:
    """The checked-out commit of the code, or None outside a git checkout."""
    cwd = path or Path(__file__).resolve().parent
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],  # noqa: S607
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],  # noqa: S607
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{commit}+dirty" if dirty else commit


def keys_digest(key_files: Sequence[Path]) -> str:
    digest = hashlib.sha256()
    for path in key_files:
        digest.update(path.parent.name.encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def matches(pred: Requirement, exp: Expected, *, strict: bool = False) -> bool:
    """Whether a prediction states the expected requirement.

    ``strict`` looks at the extracted value only; otherwise the cited quote counts too.
    """
    if pred.field != exp.field:
        return False
    if exp.numeric is not None:
        return pred.numeric_value is not None and abs(pred.numeric_value - exp.numeric) < 1e-6
    if exp.value is None:
        return False
    if exp.field == SpecField.AEV:
        # "A2 E4 VA2" and "A*2 E*4 V*A2" are one class: compare the parsed parts.
        want_aev = parse_aev(exp.value)
        if want_aev is not None and want_aev == parse_aev(pred.value):
            return True
    want = _comparable(exp.value)
    quote = "" if strict or pred.citation is None else " " + pred.citation.quote
    return want in _comparable(pred.value + quote)


_comparable = comparable  # kept for older imports


SCORER_VERSION = "6"
"""Bump when matching changes: scores from two scorer versions are not comparable."""


def _value_group_key(pred: Requirement) -> tuple[str, str]:
    if pred.numeric_value is not None:
        return pred.field.value, f"{pred.numeric_value:g}"
    return pred.field.value, _comparable(pred.value)


def group_predictions(predicted: Sequence[Requirement]) -> list[list[Requirement]]:
    """One group per field and comparable value.

    Answer keys list each value once per tender, while the sheet repeats it for
    every scope that states it ("PVC" in three articles). Scoring groups keeps
    a repeated correct value from inflating precision and a repeated wrong one
    from counting three times.
    """
    groups: dict[tuple[str, str], list[Requirement]] = {}
    for pred in predicted:
        groups.setdefault(_value_group_key(pred), []).append(pred)
    return list(groups.values())


def _group_matches(group: Sequence[Requirement], exp: Expected, *, strict: bool) -> bool:
    return any(matches(p, exp, strict=strict) for p in group)


def match_pairs(
    groups: Sequence[Sequence[Requirement]], expected: Sequence[Expected], *, strict: bool
) -> dict[int, int]:
    """Maximum one-to-one matching, as {expected index: group index}.

    A prediction can state at most one expected requirement, and an expected
    requirement is found by at most one prediction, so one long value that
    contains two expected values is credited once. Kuhn's augmenting paths:
    a tender has at most a few hundred values, so this is instant.
    """
    edges = [
        [g for g, group in enumerate(groups) if _group_matches(group, exp, strict=strict)]
        for exp in expected
    ]
    owner: dict[int, int] = {}  # group index -> expected index

    def augment(e: int, seen: set[int]) -> bool:
        for g in edges[e]:
            if g in seen:
                continue
            seen.add(g)
            if g not in owner or augment(owner[g], seen):
                owner[g] = e
                return True
        return False

    for e in range(len(expected)):
        augment(e, set())
    return {e: g for g, e in owner.items()}


def score(
    predicted: list[Requirement], expected: list[Expected], *, strict: bool = False
) -> tuple[int, list[Expected], list[Requirement], int]:
    """Return (found, misses, extras, scored predictions) under one-to-one matching.

    Extras are one representative per unmatched value group; ``scored`` is the
    number of value groups, the denominator of precision.
    """
    groups = group_predictions(predicted)
    pairs = match_pairs(groups, expected, strict=strict)
    used = set(pairs.values())
    misses = [e for i, e in enumerate(expected) if i not in pairs]
    extras = [group[0] for g, group in enumerate(groups) if g not in used]
    return len(pairs), misses, extras, len(groups)


def _words(text: str) -> Counter[str]:
    return Counter(_comparable(text).split())


def overlap(pred: Requirement, exp: Expected) -> float:
    """Share of words a predicted value has in common with an expected one (token F1).

    A number, an AEV class or a value equal after folding scores 1.
    """
    if pred.field != exp.field:
        return 0.0
    if exp.numeric is not None or exp.field == SpecField.AEV:
        if matches(pred, exp, strict=True):
            return 1.0
        if exp.numeric is not None:
            return 0.0
    if exp.value is None:
        return 0.0
    want, got = _words(exp.value), _words(pred.value)
    common = sum((want & got).values())
    if not common:
        return 0.0
    precision, recall = common / sum(got.values()), common / sum(want.values())
    return 2 * precision * recall / (precision + recall)


def overlap_score(predicted: list[Requirement], expected: list[Expected]) -> float:
    """Sum of token F1 over a one-to-one pairing of value groups and expected values.

    Pairs are taken best first, so each expected value keeps the closest prediction
    left. Divided by the number of value groups it is a precision, by the number of
    expected values a recall.
    """
    groups = group_predictions(predicted)
    pairs = sorted(
        (
            (score, -g, -e)
            for g, group in enumerate(groups)
            for e, exp in enumerate(expected)
            if (score := max(overlap(p, exp) for p in group)) > 0
        ),
        reverse=True,
    )
    used_groups: set[int] = set()
    used_expected: set[int] = set()
    total = 0.0
    for score, g, e in pairs:
        if -g in used_groups or -e in used_expected:
            continue
        used_groups.add(-g)
        used_expected.add(-e)
        total += score
    return total


def field_counts(predicted: list[Requirement], expected: list[Expected]) -> dict[str, FieldCounts]:
    """Strict per-field counts: where recall is lost and where noise comes from."""
    groups = group_predictions(predicted)
    pairs = match_pairs(groups, expected, strict=True)
    used = set(pairs.values())
    counts: dict[str, FieldCounts] = {}
    for i, exp in enumerate(expected):
        c = counts.setdefault(exp.field.value, FieldCounts())
        c.expected += 1
        c.found += i in pairs
    for g, group in enumerate(groups):
        c = counts.setdefault(group[0].field.value, FieldCounts())
        c.predicted += 1
        c.correct += g in used
    return counts


def rule_counts(predicted: list[Requirement], expected: list[Expected]) -> dict[str, RuleCounts]:
    """Strict counts per rule. A value group found by two rules counts for both.

    Values that no rule found (a model's) are counted under their source ("llm").
    """
    groups = group_predictions(predicted)
    used = set(match_pairs(groups, expected, strict=True).values())
    counts: dict[str, RuleCounts] = {}
    for g, group in enumerate(groups):
        for name in sorted({p.rule or p.source.value for p in group}):
            c = counts.setdefault(name, RuleCounts())
            c.predicted += 1
            c.correct += g in used
    return counts


def sum_rules(cases: Sequence[CaseReport]) -> dict[str, RuleCounts]:
    total: dict[str, RuleCounts] = {}
    for case in cases:
        for name, counts in case.rules.items():
            total.setdefault(name, RuleCounts()).add(counts)
    return dict(sorted(total.items(), key=lambda kv: (-kv[1].extras, kv[1].correct, kv[0])))


def sum_items(cases: Sequence[CaseReport]) -> ItemCounts | None:
    keyed = [c.items for c in cases if c.items is not None]
    if not keyed:
        return None
    total = ItemCounts()
    for counts in keyed:
        total.add(counts)
    return total


def sum_sizes(cases: Sequence[CaseReport]) -> SizeCounts | None:
    priced = [c.sizes for c in cases if c.sizes is not None]
    if not priced:
        return None
    total = SizeCounts()
    for counts in priced:
        total.add(counts)
    return total


def sum_fields(cases: Sequence[CaseReport]) -> dict[str, FieldCounts]:
    total: dict[str, FieldCounts] = {}
    for case in cases:
        for name, counts in case.fields.items():
            total.setdefault(name, FieldCounts()).add(counts)
    return dict(sorted(total.items(), key=lambda kv: (-(kv[1].misses + kv[1].extras), kv[0])))


def _f1(p: float, r: float) -> float:
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


def _ratio(num: int, den: int) -> float:
    return num / den if den else 0.0


def micro_f1(cases: Sequence[CaseReport], *, strict: bool = False) -> tuple[float, float, float]:
    """Micro precision, recall and F1 from summed counts."""
    correct = sum(c.strict_correct_predictions if strict else c.correct_predictions for c in cases)
    found = sum(c.strict_true_positives if strict else c.true_positives for c in cases)
    precision = _ratio(correct, sum(c.predicted for c in cases))
    recall = _ratio(found, sum(c.expected for c in cases))
    return precision, recall, _f1(precision, recall)


def micro_overlap(cases: Sequence[CaseReport]) -> tuple[float, float, float]:
    """Micro overlap precision, recall and F1 from summed token F1."""
    total = sum(c.overlap for c in cases)
    predicted = sum(c.predicted for c in cases)
    expected = sum(c.expected for c in cases)
    precision = total / predicted if predicted else 0.0
    recall = total / expected if expected else 0.0
    return precision, recall, _f1(precision, recall)


def bootstrap_f1(
    cases: Sequence[CaseReport],
    *,
    strict: bool = False,
    samples: int = 2000,
    seed: int = 0,
) -> tuple[float, float]:
    """95 % percentile interval of micro F1, resampling cases with replacement.

    Cases, not requirements, are resampled: values within one tender are
    correlated (same author, same template), so tenders are the unit of evidence.
    """
    if not cases:
        return (0.0, 0.0)
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    scores = sorted(
        micro_f1(rng.choices(cases, k=len(cases)), strict=strict)[2] for _ in range(samples)
    )
    return scores[int(0.025 * (samples - 1))], scores[int(0.975 * (samples - 1))]


def score_case(name: str, sheet: SpecSheet, expected: list[Expected]) -> CaseReport:
    """Score one tender's spec sheet against its answer key."""
    predicted = sheet.requirements
    tp, misses, extras, scored = score(predicted, expected)
    strict_tp, _, strict_extras, _ = score(predicted, expected, strict=True)
    correct_preds = scored - len(extras)
    strict_correct = scored - len(strict_extras)
    precision = _ratio(correct_preds, scored)
    recall = _ratio(tp, len(expected))
    strict_precision = _ratio(strict_correct, scored)
    strict_recall = _ratio(strict_tp, len(expected))
    grounded = (
        sum(1 for p in predicted if p.status == "verified") / len(predicted) if predicted else 0.0
    )
    return CaseReport(
        name=name,
        predicted=scored,
        expected=len(expected),
        true_positives=tp,
        correct_predictions=correct_preds,
        strict_true_positives=strict_tp,
        strict_correct_predictions=strict_correct,
        precision=precision,
        recall=recall,
        f1=_f1(precision, recall),
        strict_precision=strict_precision,
        strict_recall=strict_recall,
        strict_f1=_f1(strict_precision, strict_recall),
        grounded_rate=grounded,
        cost_usd=sheet.usage.cost_usd,
        seconds=sheet.usage.seconds,
        overlap=overlap_score(predicted, expected),
        misses=[f"{name}: {m.field.value} = {m.value or m.numeric}" for m in misses],
        extras=[f"{e.field.value} = {e.value}" for e in extras],
        fields=field_counts(predicted, expected),
        rules=rule_counts(predicted, expected),
    )


def load_sheet(folder: Path, case: str) -> SpecSheet:
    """A case's saved spec sheet; a missing one is an error, never a skipped case."""
    saved = folder / f"{case}.json"
    if not saved.exists():
        raise FileNotFoundError(f"no saved predictions for case {case} in {folder}")
    return SpecSheet.model_validate_json(saved.read_text(encoding="utf-8"))


def finished_sheet(folder: Path, case: str) -> SpecSheet | None:
    """A case's saved sheet if every model call behind it succeeded, else None."""
    from zelles.pipeline import failed_groups  # noqa: PLC0415

    if not (folder / f"{case}.json").exists():
        return None
    sheet = load_sheet(folder, case)
    return None if failed_groups(sheet.warnings) else sheet


def save_sheet(folder: Path, case: str, sheet: SpecSheet) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{case}.json").write_text(sheet.model_dump_json(indent=2), encoding="utf-8")


def reader_label(settings: Settings) -> str:
    """'groups', or 'articles' with its fields and the hash of its examples file."""
    if settings.llm_reader == "groups":
        return "groups"
    label = "articles"
    if settings.reader_fields:
        label += f" ({settings.reader_fields})"
    if settings.reader_examples:
        digest = hashlib.sha256(settings.reader_examples.read_bytes()).hexdigest()[:16]
        label += f", examples {digest}"
    return label


def _book_counts(
    case_dir: Path,
    source: Path,
    sheet: SpecSheet,
    chunks: Sequence[Chunk] | None,
    settings: Settings,
) -> tuple[ItemCounts | None, SizeCounts | None]:
    """A case's item counts, when it has an item key, and size counts, when it has a DPGF.

    A saved sheet comes without its chunks: the source is parsed again, once for both.
    """
    from zelles.evaluation.items import ITEMS_FILE, case_items  # noqa: PLC0415
    from zelles.evaluation.sizes import case_dpgf, case_sizes  # noqa: PLC0415
    from zelles.pipeline import read_chunks  # noqa: PLC0415

    dpgf = case_dpgf(case_dir)
    if chunks is None and (dpgf or (case_dir / ITEMS_FILE).exists()):
        chunks = read_chunks(source.read_bytes(), source.name, settings)
    items = case_items(case_dir, source, sheet, chunks, settings)
    sizes = case_sizes(dpgf, sheet, chunks) if dpgf and chunks is not None else None
    return items, sizes


async def run_eval(
    golden_dir: Path,
    settings: Settings,
    *,
    save_to: Path | None = None,
    predictions: Path | None = None,
    resume: bool = False,
) -> EvalReport:
    """Run the pipeline on every case and score it.

    ``save_to`` writes each case's spec sheet as ``<case>.json``. ``predictions``
    scores sheets saved that way instead of running anything: no model is called.
    ``resume`` keeps the sheets already in ``save_to`` whose model calls all
    succeeded and runs only the other cases, so a free API with a daily quota
    can finish a set over several days.
    """
    from zelles.evaluation.items import ITEMS_FILE  # noqa: PLC0415
    from zelles.pipeline import analyze, failed_groups  # noqa: PLC0415

    started = datetime.now(UTC)
    llm = None if predictions else create_llm(settings.llm_model, settings)
    embedder = None if predictions else create_embedder(settings.embedding_model, settings)
    key_files: list[Path] = []
    item_files: list[Path] = []
    cases: list[CaseReport] = []
    models: set[str] = set()
    try:
        for case_dir in sorted(p for p in golden_dir.iterdir() if p.is_dir()):  # noqa: ASYNC240
            source = next((case_dir / n for n in SOURCE_NAMES if (case_dir / n).exists()), None)
            if source is None or not (case_dir / "expected.json").exists():
                continue
            key_files.append(case_dir / "expected.json")
            expected = [
                Expected.model_validate(e)
                for e in json.loads((case_dir / "expected.json").read_text())["requirements"]
            ]
            analysis = None
            sheet = None
            if predictions is not None:
                sheet = load_sheet(predictions, case_dir.name)
            elif resume and save_to is not None:
                sheet = finished_sheet(save_to, case_dir.name)
            if sheet is None:
                analysis = await analyze(
                    source.read_bytes(),
                    source.name,
                    settings=settings,
                    llm=llm,
                    embedder=embedder,
                    summarize=False,
                )
                sheet = analysis.sheet
                if save_to is not None:
                    save_sheet(save_to, case_dir.name, sheet)
            models.add(sheet.model)
            report = score_case(case_dir.name, sheet, expected)
            report.failed_groups = failed_groups(sheet.warnings)
            report.items, report.sizes = await asyncio.to_thread(
                _book_counts,
                case_dir,
                source,
                sheet,
                analysis.chunks if analysis else None,
                settings,
            )
            if report.items is not None:
                item_files.append(case_dir / ITEMS_FILE)
            cases.append(report)
    finally:
        if llm is not None:
            await llm.aclose()
        if embedder is not None:
            await embedder.aclose()
    all_misses = [miss for case in cases for miss in case.misses]
    precision_all, recall_all, f1_all = micro_f1(cases)
    strict_p, strict_r, strict_f = micro_f1(cases, strict=True)
    overlap_p, overlap_r, overlap_f = micro_overlap(cases)
    if predictions is not None:
        model = " + ".join(sorted(models)) or "none"
    else:
        model = llm.name if llm else "rules"
    manifest = RunManifest(
        scorer_version=SCORER_VERSION,
        package_version=__version__,
        git_commit=git_commit(),
        keys_sha256=keys_digest(key_files),
        item_keys_sha256=keys_digest(item_files) if item_files else None,
        cases=len(cases),
        model=model,
        embedding_model=settings.embedding_model,
        predictions=str(predictions) if predictions is not None else None,
        rules=settings.rules_enabled,
        reader=reader_label(settings) if llm else None,
        started_at=started,
    )
    return EvalReport(
        model=model,
        manifest=manifest,
        cases=cases,
        precision=precision_all,
        recall=recall_all,
        f1=f1_all,
        f1_ci=bootstrap_f1(cases),
        strict_precision=strict_p,
        strict_recall=strict_r,
        strict_f1=strict_f,
        strict_f1_ci=bootstrap_f1(cases, strict=True),
        overlap_precision=overlap_p,
        overlap_recall=overlap_r,
        overlap_f1=overlap_f,
        misses=all_misses,
        fields=sum_fields(cases),
        rules=sum_rules(cases),
        items=sum_items(cases),
        sizes=sum_sizes(cases),
    )
