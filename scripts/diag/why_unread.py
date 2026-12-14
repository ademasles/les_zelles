"""Why the rules never read a key value: where its words are, and which check drops them.

A diagnostic for rule work, not part of the product. For every key value of the chosen
fields that no rule reads (no value of its field holds it, nor the sentence it was read
from: the eval's lenient match), it finds the line that holds the value's words and
replays the field's rules there, naming the first check that drops each match.

Run it from the repository with the package on the path, for example:

    PYTHONPATH=src python scripts/diag/why_unread.py corpus/train --out why.tsv

``--blind`` prints the counts of reasons only, never a value or a line of the tender:
use it on held-out cases.
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from zelles.config import Settings
from zelles.domain.documents import Chunk
from zelles.domain.spec import Requirement, SpecField
from zelles.domain.validators import validate
from zelles.evaluation.harness import SOURCE_NAMES, Expected, matches
from zelles.extraction.rules import engine as E  # noqa: N812
from zelles.extraction.rules.base import _BEFORE, _SHUTTER_SUBJECT, Rule, lead_in
from zelles.extraction.rules.catalog import RULES
from zelles.extraction.scope import focus_on_joinery
from zelles.pipeline import read_chunks
from zelles.retrieval.text import comparable

DEFAULT_FIELDS = ("hardware", "installation", "shutters")


@dataclass
class Finding:
    case: str
    field: str
    value: str
    reason: str
    detail: str
    line: str


def _words(match: re.Match[str] | None) -> str:
    return "" if match is None else f": {' '.join(match.group(0).split()).lower()[:30]}"


def why_dropped(rule: Rule, match: re.Match[str], body: str, headings: str) -> str:
    """The first context check of ``engine._keep`` that drops a match, as a label."""
    sentence = E._sentence_around(body, match.start())
    outside_lot = E._excluded_spans(body)
    if E._keep(
        rule, match, body=body, sentence=sentence, headings=headings, outside_lot=outside_lot
    ):
        return ""
    near = " ".join([sentence, *headings.split(" > ")[-2:]])
    before = body[max(0, match.start() - _BEFORE) : match.start()]
    if rule.requires is not None and not rule.requires.search(sentence):
        return "rule requires a word"
    if rule.excludes is not None and (m := rule.excludes.search(sentence)):
        return "rule excludes" + _words(m)
    if rule.context_requires is not None and not rule.context_requires.search(
        f"{sentence} {headings}"
    ):
        return "rule requires a context word"
    if rule.near_requires is not None and not rule.near_requires.search(near):
        return "rule requires a nearby word"
    if rule.lead_requires is not None and not (
        rule.lead_requires.search(headings)
        or rule.lead_requires.search(lead_in(body, match.start()))
    ):
        return "lead-in lacks a word"
    if rule.before_excludes is not None and (m := rule.before_excludes.search(before)):
        return "words before excluded" + _words(m)
    if rule.before_requires is not None and not rule.before_requires.search(before):
        return "words before required"
    if rule.field in E._PART_FIELDS:
        if m := E._NO_PART_SPEC.search(sentence):
            return "general sentence" + _words(m)
        if m := E._NO_SPEC_HEADING.search(headings.rsplit(" > ", 1)[-1]):
            return "heading with no spec" + _words(m)
    line_start = body.rfind("\n", 0, match.start()) + 1
    line_end = body.find("\n", match.start())
    line = body[line_start : line_end if line_end >= 0 else len(body)]
    window = body[max(0, match.start() - E._TITLE_WINDOW) : match.start()]
    word = match.group(0).lower()
    descriptive = rule.field in E._DESCRIPTIVE
    checks = [
        (descriptive and bool(E._CONTENTS_LINE.search(line)), "table of contents line"),
        (rule.field in E._PART_FIELDS and E._in_choice(body, match), "label offering a choice"),
        (
            descriptive
            and bool(E._IN_LISTED_TITLE.search(window))
            and len(E._STANDARD_REF.findall(window)) > 1,
            "standard's title in a list",
        ),
        (
            rule.field == SpecField.FRAME_MATERIAL
            and E._TITLE_OF_REF.match(body, match.end()) is not None,
            "title of a reference",
        ),
        (descriptive and bool(E._REFERENCE_ITEM.search(sentence)), "line of a standard"),
        (
            descriptive
            and bool(E._DOCUMENT_LIST.search(sentence))
            and bool(E._DOCUMENT_LIST.search(E._own_statement(body, match))),
            "document list" + _words(E._DOCUMENT_LIST.search(sentence)),
        ),
        (
            descriptive and any(a <= match.start() < b for a, b in outside_lot),
            "listed outside the lot",
        ),
        (
            rule.field == SpecField.HARDWARE
            and word.startswith("poign")
            and bool(E._HANDLE_POSITION.search(sentence)),
            "handle position note",
        ),
        (
            rule.field == SpecField.HARDWARE
            and word.startswith("bras")
            and bool(_SHUTTER_SUBJECT.search(near)),
            "arms of a blind",
        ),
        (
            rule.field == SpecField.HARDWARE and bool(E._STATEMENT.search(match.group(0))),
            "part as a statement's subject" + _words(E._STATEMENT.search(match.group(0))),
        ),
        (
            rule.field in E._PART_FIELDS
            and bool(E._EXISTING.search(match.group(0)) or E._REMOVED_BEFORE.search(before)),
            "existing or removed part",
        ),
    ]
    return next((label for hit, label in checks if hit), "other check")


def _lines(text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in re.finditer(r"\n", text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    return spans


def locate(want: str, chunks: Sequence[Chunk], lot: set[str]) -> tuple[Chunk, int, int, str] | None:
    """The chunk and span holding a value's words: one line, two lines, or a whole chunk.

    A place in the joinery lot is preferred to one the lot focus dropped.
    """
    found: list[tuple[Chunk, int, int, str]] = []
    for chunk in chunks:
        text = chunk.text
        if want not in comparable(text):
            continue
        lines = _lines(text)
        pairs = [(a, d) for (a, _), (_, d) in itertools.pairwise(lines)]
        place = next(((a, b, "one line") for a, b in lines if want in comparable(text[a:b])), None)
        place = place or next(
            ((a, b, "crosses a line break") for a, b in pairs if want in comparable(text[a:b])),
            (0, len(text), "spans several lines"),
        )
        found.append((chunk, *place))
    found.sort(key=lambda f: f[0].id not in lot)
    return found[0] if found else None


def explain(
    exp: Expected, chunks: Sequence[Chunk], lot_chunks: Sequence[Chunk], read: list[Requirement]
) -> tuple[str, str, str]:
    """(reason, detail, line) for one never-read key value."""
    assert exp.value is not None
    want = comparable(exp.value)
    others = sorted(
        {
            r.field.value
            for r in read
            if r.field != exp.field
            and want in comparable(r.value + " " + (r.citation.quote if r.citation else ""))
        }
    )
    elsewhere = f"; read under {', '.join(others)}" if others else ""
    lot = {c.id for c in lot_chunks}
    place = locate(want, chunks, lot)
    if place is None:
        return "words not in the parsed text", elsewhere.lstrip("; "), ""
    chunk, start, end, shape = place
    line = re.sub(r"\s+", " ", chunk.text[start:end]).strip()
    if chunk.id not in lot:
        return "outside the joinery lot", shape + elsewhere, line
    if E.describes_existing(chunk):
        return "section on the existing building", shape + elsewhere, line
    body = chunk.text
    headings = " > ".join(chunk.section_path)
    skip = len(chunk.heading) if chunk.heading and body.startswith(chunk.heading) else 0
    reasons: list[str] = []
    kept: list[tuple[str, str]] = []
    for rule in (r for r in RULES if r.field == exp.field):
        # only a rule whose words are on the value's line has a reason to give
        here = [m for m in rule.pattern.finditer(body) if m.end() > start and m.start() < end]
        if not here:
            continue
        if rule.heading_excludes is not None and rule.heading_excludes.search(headings):
            reasons.append(f"{rule.name} heading excluded")
            continue
        if rule.heading_requires is not None and not rule.heading_requires.search(headings):
            reasons.append(f"{rule.name} heading lacks a word")
            continue
        for match in here:
            if match.start() < skip and not (rule.in_heading or rule.heading_only):
                reasons.append(f"{rule.name} heading line")
                continue
            dropped = why_dropped(rule, match, body, headings)
            if dropped:
                reasons.append(f"{rule.name} {dropped}")
                continue
            value = E._value_of(rule, body, match)
            check = validate(rule.field, value)
            if not check.ok:
                reasons.append(f"{rule.name} validator")
                continue
            kept.append((rule.name, check.normalized or value))
    if kept:
        final = {(r.rule, r.value) for r in read}
        held = [k for k in kept if k in final]
        reason = "read here, key holds other words" if held else "kept, dropped later"
        shown = " | ".join(f"{name} '{value[:60]}'" for name, value in kept)
        return reason, f"{shape}; {shown}{elsewhere}", line
    if not reasons:
        return f"no rule's words ({shape})", elsewhere.lstrip("; "), line
    first = reasons[0].split(" ", 1)[1]
    return first, f"{shape}; {' | '.join(reasons)}{elsewhere}", line


def run(case_dirs: Sequence[Path], fields: set[str]) -> list[Finding]:
    settings = Settings(
        _env_file=None,  # never read a .env: no key is needed here
        data_dir=Path(tempfile.mkdtemp()),
        llm_model="none",
        embedding_model="none",
        ocr_enabled=False,
    )
    findings: list[Finding] = []
    for case_dir in case_dirs:
        source = next((case_dir / n for n in SOURCE_NAMES if (case_dir / n).exists()), None)
        key_file = case_dir / "expected.json"
        if source is None or not key_file.exists():
            continue
        key = [
            Expected.model_validate(e)
            for e in json.loads(key_file.read_text("utf-8"))["requirements"]
        ]
        chunks = read_chunks(source.read_bytes(), source.name, settings)
        focus = focus_on_joinery(chunks) if settings.joinery_focus else None
        lot = focus.chunks if focus else chunks
        read = E.extract_with_rules(lot)
        for exp in key:
            if exp.field.value not in fields or exp.value is None or exp.numeric is not None:
                continue
            if any(matches(r, exp) for r in read):
                continue
            reason, detail, line = explain(exp, chunks, lot, read)
            findings.append(
                Finding(case_dir.name, exp.field.value, exp.value, reason, detail, line)
            )
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cases", type=Path, help="a split folder, or one case folder")
    parser.add_argument("--fields", nargs="+", default=list(DEFAULT_FIELDS))
    parser.add_argument("--only", nargs="*", default=[], help="case folder names to keep")
    parser.add_argument("--blind", action="store_true", help="counts only, no tender text")
    parser.add_argument("--out", type=Path, help="TSV of every finding (not with --blind)")
    args = parser.parse_args(argv)
    root: Path = args.cases
    dirs = [root] if (root / "expected.json").exists() else sorted(p for p in root.iterdir())
    dirs = [d for d in dirs if d.is_dir() and (not args.only or d.name in args.only)]
    findings = run(dirs, set(args.fields))
    for field in args.fields:
        mine = [f for f in findings if f.field == field]
        print(f"{field}: {len(mine)} never read")
        for reason, n in Counter(
            f.reason.split(":")[0] if args.blind else f.reason for f in mine
        ).most_common():
            print(f"  {n:4d}  {reason}")
    if args.out and not args.blind:
        with args.out.open("w", encoding="utf-8") as out:
            out.write("case\tfield\tvalue\treason\tdetail\tline\n")
            for f in findings:
                cells = [f.case, f.field, f.value, f.reason, f.detail, f.line[:300]]
                cells = [" ".join(c.split()) for c in cells]
                out.write("\t".join(c.replace("\t", " ") for c in cells) + "\n")
        print(f"wrote {len(findings)} findings to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
