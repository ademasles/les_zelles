"""Read the descriptive fields with a small token tagger trained on the train keys.

Rules read figures and standards well but miss the many ways a tender words a part: a
lock, a shutter's drive, how a frame is fitted. A French encoder fine-tuned to mark where
each requirement starts and ends (one BIO label per field) learns those wordings from
the keyed train tenders. It copies spans from the text, so it can miss a value but never
invent one. It runs locally on CPU or GPU; ``torch`` and ``transformers`` are optional.

Training data comes from ``label_chunks``: each key value of a tagged field is found in
the tender's chunks by a folded match (case, accents, quotes and spaces ignored) and
every place that states it is marked.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    FIELD_CATALOG,
    Citation,
    Requirement,
    RequirementSource,
    RequirementStatus,
    SpecField,
)

F = SpecField

# The fields the tagger answers for: free text, where rules miss the long tail.
TAG_FIELDS: tuple[SpecField, ...] = (
    F.HARDWARE,
    F.SHUTTERS,
    F.INSTALLATION,
    F.OPENING_TYPE,
    F.ACCESSIBILITY,
    F.FINISH,
    F.GLAZING_TYPE,
    F.PROFILE_SYSTEM,
    F.SAFETY_GLAZING,
    F.AIR_INLETS,
)
WINDOW = 512  # tokens the encoder reads at once
STRIDE = 128  # tokens two windows share, so a span cut by one is whole in the next
_EDGE = " \t\n.,;:-"
_SAME = {"’": "'", "‘": "'", "«": '"', "»": '"', "“": '"', "”": '"'}


def labels_for(fields: Sequence[SpecField]) -> list[str]:
    """The BIO labels: outside, then the begin and inside label of each field."""
    return ["O", *(f"{p}-{f.value}" for f in fields for p in ("B", "I"))]


def tag_fields(names: str | None) -> tuple[SpecField, ...]:
    """The fields named in a comma-separated list, all tagged fields when it is empty."""
    if not names:
        return TAG_FIELDS
    chosen = tuple(SpecField(n.strip()) for n in names.split(",") if n.strip())
    if unknown := [f.value for f in chosen if f not in TAG_FIELDS]:
        msg = f"the tagger does not answer for {', '.join(unknown)}"
        raise ValueError(msg)
    return chosen


def fold(text: str) -> tuple[str, list[int]]:
    """The text as a match sees it, and where each of its characters sits in ``text``.

    Lower case, no accents, one kind of apostrophe and quote, and each run of spaces one
    space: "Béquille  double" and "bequille double" fold the same.
    """
    out: list[str] = []
    where: list[int] = []
    space = False
    for at, char in enumerate(text):
        if char.isspace():
            if not space and out:
                out.append(" ")
                where.append(at)
            space = True
            continue
        space = False
        for part in unicodedata.normalize("NFKD", char):
            if unicodedata.combining(part):
                continue
            out.append(_SAME.get(part, part).lower())
            where.append(at)
    return "".join(out), where


def _places(folded: str, value: str) -> Iterable[tuple[int, int]]:
    """Each place in a folded text that states a folded value as whole words."""
    if not value:
        return
    start = folded.find(value)
    while start >= 0:
        end = start + len(value)
        before = folded[start - 1] if start else " "
        after = folded[end] if end < len(folded) else " "
        if not before.isalnum() and not after.isalnum():
            yield start, end
        start = folded.find(value, start + 1)


@dataclass
class Labelled:
    """One chunk's text and the spans its key marks, for training."""

    text: str
    spans: list[tuple[int, int, str]]  # start, end, field


def label_chunks(
    chunks: Sequence[Chunk], key: Mapping[SpecField, Sequence[str]], fields: Sequence[SpecField]
) -> tuple[list[Labelled], int, int]:
    """Every chunk marked with the places that state a key value of a tagged field.

    Returns the chunks, how many key values were found somewhere, and how many nowhere
    (a value the annotator reworded teaches nothing and is left out).
    """
    out: list[Labelled] = []
    found: set[tuple[SpecField, str]] = set()
    wanted = {(f, v) for f in fields for v in key.get(f, [])}
    folded_values = {(f, v): fold(v.strip(_EDGE))[0] for f, v in wanted}
    for chunk in chunks:
        folded, where = fold(chunk.text)
        spans: list[tuple[int, int, str]] = []
        for (field, value), folded_value in folded_values.items():
            for start, end in _places(folded, folded_value):
                spans.append((where[start], where[end - 1] + 1, field.value))
                found.add((field, value))
        out.append(Labelled(chunk.text, _no_overlap(spans)))
    return out, len(found), len(wanted) - len(found)


def _no_overlap(spans: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The spans with the longer one kept where two overlap: a part named inside a
    longer value of its field is that value."""
    kept: list[tuple[int, int, str]] = []
    for span in sorted(spans, key=lambda s: (-(s[1] - s[0]), s[0])):
        if all(span[1] <= k[0] or k[1] <= span[0] for k in kept):
            kept.append(span)
    return sorted(kept)


class Tagger:
    """A fine-tuned token classifier read over the lot's chunks."""

    def __init__(self, model_dir: Path, fields: Sequence[SpecField] = TAG_FIELDS) -> None:
        try:
            import torch  # noqa: PLC0415
            from transformers import (  # noqa: PLC0415
                AutoModelForTokenClassification,
                AutoTokenizer,
            )
        except ImportError as exc:  # pragma: no cover - optional dependency
            msg = "the tagger needs torch and transformers installed"
            raise RuntimeError(msg) from exc
        self._torch: Any = torch
        self.tokenizer: Any = AutoTokenizer.from_pretrained(model_dir)
        self.model: Any = AutoModelForTokenClassification.from_pretrained(model_dir)
        self.model.eval()
        self.labels: dict[int, str] = {int(k): v for k, v in self.model.config.id2label.items()}
        self.fields = tuple(fields)

    def spans(self, text: str) -> list[tuple[int, int, str]]:
        """The spans the model marks in one text: start, end, field."""
        enc = self.tokenizer(
            text,
            return_offsets_mapping=True,
            truncation=True,
            max_length=WINDOW,
            stride=STRIDE,
            return_overflowing_tokens=True,
            padding=True,
            return_tensors="pt",
        )
        offsets = enc.pop("offset_mapping").tolist()
        enc.pop("overflow_to_sample_mapping", None)
        with self._torch.no_grad():
            logits = self.model(**enc).logits
        best: dict[tuple[int, int], str] = {}  # a token's characters: its label
        for window, row in zip(offsets, logits.argmax(-1).tolist(), strict=True):
            for (a, b), label in zip(window, row, strict=True):
                if b > a:
                    best.setdefault((a, b), self.labels[label])
        return decode(sorted(best.items()))

    def read(self, chunks: Sequence[Chunk]) -> list[Requirement]:
        """The requirements the model marks in the chunks, one per distinct value."""
        wanted = {f.value for f in self.fields}
        out: dict[tuple[str, str, str], Requirement] = {}
        for chunk in chunks:
            for start, end, name in self.spans(chunk.text):
                value = " ".join(chunk.text[start:end].split()).strip(_EDGE)
                if name not in wanted or len(value) < 3:
                    continue
                field = SpecField(name)
                req = Requirement(
                    field=field,
                    value=value,
                    unit=FIELD_CATALOG[field].unit,
                    scope=chunk.scope,
                    citation=Citation(
                        chunk_id=chunk.id,
                        quote=_sentence(chunk.text, start, end),
                        page=chunk.page_at(start),
                        locator=chunk.locator(),
                        match_score=1.0,
                    ),
                    source=RequirementSource.LLM,
                    status=RequirementStatus.VERIFIED,
                    confidence=0.7,
                    rule="tagger",
                )
                out.setdefault(req.dedupe_key(), req)
        return list(out.values())


def decode(tokens: Sequence[tuple[tuple[int, int], str]]) -> list[tuple[int, int, str]]:
    """Join labelled tokens into spans: a B opens one, an I of the same field extends
    it, anything else closes it. An I with no open span of its field opens one."""
    spans: list[tuple[int, int, str]] = []
    open_: list[int | str] | None = None  # start, end, field
    for (a, b), label in tokens:
        kind, _, field = label.partition("-")
        if kind == "I" and open_ is not None and open_[2] == field:
            open_[1] = b
            continue
        if open_ is not None:
            spans.append((int(open_[0]), int(open_[1]), str(open_[2])))
            open_ = None
        if kind in ("B", "I"):
            open_ = [a, b, field]
    if open_ is not None:
        spans.append((int(open_[0]), int(open_[1]), str(open_[2])))
    return spans


def _sentence(text: str, start: int, end: int) -> str:
    """The sentence or list line a span sits in."""
    opens = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    ends = [i for i in (text.find(".", end), text.find("\n", end)) if i >= 0]
    return " ".join(text[opens : min(ends) if ends else len(text)].split())
