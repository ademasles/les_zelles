"""Distillation data: a teacher's sheets become the article reader's training records."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import Settings
from zelles.corpus.distil import (
    SilverStats,
    check_teacher,
    label_cases,
    own_words,
    silver_records,
    training_pair,
)
from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    Citation,
    Requirement,
    RequirementSource,
    SpecField,
    SpecSheet,
)
from zelles.evaluation.harness import load_sheet
from zelles.extraction.article_reader import STOP, instructions_for, render_prompt, template_for
from zelles.llm.base import LLMError, Message
from zelles.llm.fake import FakeLLM
from zelles.pipeline import document_id_for, failed_groups, read_chunks

F = SpecField
TEACHER = "openrouter:some-lab/open-teacher:free"
ARTICLES = {
    "c0001": "Quincaillerie\nCrémone à came en applique, finition inox.\n"
    "Paumelles réglables en 3 dimensions.",
    "c0002": "Volets roulants à lames aluminium, manœuvre électrique par moteur radio. "
    "Vitrage feuilleté côté rue.",
    "c0003": "Le chantier sera tenu propre et rangé chaque soir.",
    "c0004": "Une crémone à came équipe aussi les châssis du hall.",
    "c0005": "Les poignées sont fournies par le lot serrurerie.",
    "c0006": "Volets roulants à manœuvre par moteur électrique.",
}
CHUNKS = [
    Chunk(id=cid, index=int(cid[1:]), text=text, section_path=["3 Menuiseries"])
    for cid, text in ARTICLES.items()
]


def _value(
    spec_field: SpecField,
    value: str,
    chunk_id: str,
    source: RequirementSource = RequirementSource.LLM,
) -> Requirement:
    return Requirement(
        field=spec_field,
        value=value,
        citation=Citation(chunk_id=chunk_id, quote=value),
        source=source,
    )


def _sheet(*values: Requirement, model: str = TEACHER) -> SpecSheet:
    return SpecSheet(document_id="d", filename="cctp.md", model=model, requirements=list(values))


def test_own_words_find_a_value_in_other_case_accents_and_spacing() -> None:
    text = "Pose en\nAPPLIQUE intérieure, paumelles à ressort."
    start, end = own_words(text, "pose en applique") or (0, 0)
    assert text[start:end] == "Pose en\nAPPLIQUE"
    assert own_words(text, "Paumelles a ressort") is not None
    assert own_words(text, "pose en tunnel") is None


def test_teacher_values_become_spans_of_each_article_that_states_them() -> None:
    sheet = _sheet(
        _value(F.HARDWARE, "crémone à came", "c0001"),
        _value(F.HARDWARE, "paumelles réglables en 3 dimensions", "c0001"),
        _value(F.SHUTTERS, "volets roulants à lames aluminium", "c0002"),
        _value(F.SHUTTERS, "volets électriques", "c0006"),  # a paraphrase: c0006 left out
        _value(F.GLAZING_TYPE, "vitrage", "c0002"),  # names no value
        _value(F.INSTALLATION, "tenu propre", "c0003"),  # an article the reader skips
        _value(F.HARDWARE, "barre antipanique", "c0099"),  # an article this reading lacks
        _value(F.HARDWARE, "paumelles", "c0001", RequirementSource.RULES),  # never a rule's
        _value(F.UW, "1,3", "c0001"),  # not a reader field
    )
    stats = SilverStats()
    fields = [F.HARDWARE, F.SHUTTERS, F.GLAZING_TYPE, F.INSTALLATION]
    records = list(silver_records("26-1", CHUNKS, sheet, fields, stats))
    by_article = {r.article: r for r in records}
    assert list(by_article) == ["c0001", "c0002", "c0004", "c0005"]
    assert by_article["c0001"].output["hardware"] == [
        "Crémone à came",
        "Paumelles réglables en 3 dimensions",
    ]
    # In the article's own words, also where the teacher cited another article.
    assert by_article["c0004"].output["hardware"] == ["crémone à came"]
    assert by_article["c0002"].output["shutters"] == ["Volets roulants à lames aluminium"]
    assert not any(by_article["c0005"].output.values())  # nothing there: leave it alone
    for record in records:
        for name, spans in record.output.items():
            for span, (start, end) in zip(spans, record.offsets[name], strict=True):
                assert " ".join(record.text[start:end].split()) == span
    assert (stats.records, stats.with_values, stats.left_out) == (4, 3, 1)
    assert stats.kept == {"hardware": 3, "shutters": 1}
    assert stats.dropped == {
        "not_verbatim": 1,
        "refused": 1,
        "unread_article": 1,
        "unknown_article": 1,
    }


def test_a_value_in_other_words_order_is_taken_in_the_words_of_its_article() -> None:
    chunks = [
        Chunk(
            id="c0001",
            index=1,
            text="Crémone de type pompier, marque Vachette, sur les portes de secours. "
            "Ferme-porte hydraulique à bras compas.",
            section_path=["3 Menuiseries"],
        ),
        Chunk(
            id="c0002",
            index=2,
            text="Paumelles en acier et crémone à came sur les châssis, de marque Ferco et "
            "de finition inox.",
            section_path=["3 Menuiseries"],
        ),
    ]
    sheet = _sheet(
        _value(F.HARDWARE, "crémone pompier Vachette", "c0001"),  # joined as the guide asks
        _value(F.HARDWARE, "ferme porte hydraulique", "c0001"),  # a hyphen left out
        _value(F.HARDWARE, "crémone Ferco inox", "c0002"),  # its words too far apart
    )
    stats = SilverStats()
    records = list(silver_records("26-1", chunks, sheet, [F.HARDWARE], stats))
    assert [r.article for r in records] == ["c0001"]
    assert records[0].output["hardware"] == [
        "Crémone de type pompier, marque Vachette",
        "Ferme-porte hydraulique",
    ]
    for span, (start, end) in zip(
        records[0].output["hardware"], records[0].offsets["hardware"], strict=True
    ):
        assert " ".join(records[0].text[start:end].split()) == span
    assert (stats.snapped, stats.left_out) == (2, 1)
    assert stats.dropped == {"not_verbatim": 1}


def test_a_training_pair_is_the_reader_prompt_and_its_answer() -> None:
    sheet = _sheet(_value(F.HARDWARE, "crémone à came", "c0001"))
    fields = [F.SHUTTERS, F.HARDWARE]
    record = next(silver_records("26-1", CHUNKS, sheet, fields, SilverStats()))
    pair = training_pair(record, fields)
    assert pair["prompt"] == render_prompt(
        record.text, template=template_for(fields), instructions=instructions_for(fields)
    )
    assert "【examples_start】" not in pair["prompt"]  # the student learns the task
    assert pair["completion"].endswith(STOP[0])
    answer = json.loads(pair["completion"].removesuffix(STOP[0]))
    assert list(answer) == ["shutters", "hardware"]
    assert answer == {"shutters": [], "hardware": ["Crémone à came"]}


def test_a_teacher_from_anthropic_is_refused() -> None:
    check_teacher(TEACHER)
    with pytest.raises(ValueError, match="evaluation keys"):
        check_teacher("anthropic:claude-opus-5-5")
    sheet = _sheet(_value(F.HARDWARE, "crémone à came", "c0001"), model="Claude Opus")
    with pytest.raises(ValueError, match="evaluation keys"):
        list(silver_records("26-1", CHUNKS, sheet, [F.HARDWARE], SilverStats()))


SOURCE = """# CCTP Lot 3 Menuiseries extérieures

## 3.1 Fenêtres

Fenêtres PVC oscillo-battantes, double vitrage. Crémone à came sur chaque ouvrant.

## 3.2 Volets

Volets roulants à manœuvre électrique.
"""


def _corpus(root: Path, cases: list[str]) -> Path:
    for n, case in enumerate(cases):
        folder = root / case
        folder.mkdir(parents=True)
        (folder / "cctp.md").write_text(SOURCE.replace("Fenêtres PVC", f"Fenêtres PVC n°{n}"))
    return root


class _Teacher:
    """Answers every field group with the hardware it sees, or fails on one tender."""

    def __init__(self, fail_on: str | None = None) -> None:
        self.fail_on = fail_on
        self.prompts: list[str] = []

    def __call__(self, system: str, messages: list[Message], schema: type[BaseModel] | None) -> Any:
        self.prompts.append(system + "\n".join(m.content for m in messages))
        if self.fail_on and self.fail_on in system:
            raise LLMError("429 quota exceeded")
        chunk = re.search(r"\[(c\d{4})\][^\n]*\n[^\[]*Crémone à came", system)
        if not chunk or "- hardware:" not in messages[-1].content:
            return {"items": []}
        item = {"field": "hardware", "value": "crémone à came", "chunk_id": chunk.group(1)}
        return {"items": [{**item, "quote": "Crémone à came sur chaque ouvrant."}]}


async def test_labelling_skips_finished_tenders_and_stops_at_a_failed_call(
    settings: Settings, tmp_path: Path
) -> None:
    corpus = _corpus(tmp_path / "train", ["26-1", "26-2", "26-3"])
    sheets = tmp_path / "teacher"
    failing = _Teacher(fail_on="n°1")
    first = await label_cases(corpus, settings, sheets, llm=FakeLLM(failing, name=TEACHER))
    assert [(o.case, o.failed_calls > 0) for o in first] == [("26-1", False), ("26-2", True)]
    assert not (sheets / "26-3.json").exists()
    labelled = load_sheet(sheets, "26-1")
    assert labelled.requirements and {r.source for r in labelled.requirements} == {
        RequirementSource.LLM
    }
    assert not any("pattern matcher" in p for p in failing.prompts)  # alone, without the rules
    again = await label_cases(corpus, settings, sheets, llm=FakeLLM(_Teacher(), name=TEACHER))
    assert [(o.case, o.already) for o in again] == [
        ("26-1", True),
        ("26-2", False),
        ("26-3", False),
    ]
    assert failed_groups(load_sheet(sheets, "26-2").warnings) == 0


async def test_labelling_passes_over_a_document_without_text(
    settings: Settings, tmp_path: Path
) -> None:
    corpus = _corpus(tmp_path / "train", ["26-1", "26-2"])
    (corpus / "26-1" / "cctp.md").write_text("   \n", encoding="utf-8")
    outcomes = await label_cases(
        corpus, settings, tmp_path / "teacher", llm=FakeLLM(_Teacher(), name=TEACHER)
    )
    assert [(o.case, bool(o.error)) for o in outcomes] == [("26-1", True), ("26-2", False)]
    assert not (tmp_path / "teacher" / "26-1.json").exists()


async def test_labelling_refuses_an_anthropic_teacher(settings: Settings, tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "train", ["26-1"])
    claude = FakeLLM(_Teacher(), name="anthropic:claude-opus-5-5")
    with pytest.raises(ValueError, match="evaluation keys"):
        await label_cases(corpus, settings, tmp_path / "teacher", llm=claude)
    assert not claude.calls


def test_cli_writes_silver_records_and_pairs(settings: Settings, tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "train", ["26-1"])
    data = (corpus / "26-1" / "cctp.md").read_bytes()
    chunks = read_chunks(data, "cctp.md", settings)
    windows = next(c for c in chunks if "Crémone" in c.text)
    shutters = next(c for c in chunks if "Volets roulants" in c.text)
    sheet = _sheet(
        _value(F.HARDWARE, "crémone à came", windows.id),
        _value(F.SHUTTERS, "volets roulants manœuvre électrique", shutters.id),
    ).model_copy(update={"document_id": document_id_for(data)})
    sheets = tmp_path / "teacher"
    sheets.mkdir()
    (sheets / "26-1.json").write_text(sheet.model_dump_json(), encoding="utf-8")
    runner = CliRunner()
    out = tmp_path / "silver.jsonl"
    args = ["corpus", "silver", str(corpus), str(sheets), "--out", str(out)]
    result = runner.invoke(app, args, env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert any(r["output"]["hardware"] == ["Crémone à came"] for r in records)
    assert any(
        r["output"]["shutters"] == ["Volets roulants à manœuvre électrique"] for r in records
    )
    assert "hardware 1" in result.output
    assert "teacher values put in their article's words: 1" in result.output
    result = runner.invoke(app, [*args, "--pairs", "--fields", "hardware"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    pairs = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert all(set(p) == {"case", "prompt", "completion"} for p in pairs)
    assert any('"hardware": ["Crémone à came"]' in p["completion"] for p in pairs)


def test_cli_reads_train_tenders_only(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "validation", ["26-1"])
    sheets = tmp_path / "teacher"
    sheets.mkdir()
    runner = CliRunner()
    for args in (
        ["corpus", "silver", str(corpus), str(sheets)],
        ["corpus", "label", str(corpus), "--save-to", str(sheets), "-m", TEACHER],
    ):
        result = runner.invoke(app, args, env={"COLUMNS": "200"})
        assert result.exit_code != 0
        assert "train tenders only" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)
