"""The token tagger's data and decoding, without a model."""

from __future__ import annotations

from zelles.domain.spec import SpecField
from zelles.extraction.tagger import TAG_FIELDS, decode, fold, label_chunks, labels_for, tag_fields
from zelles.ingest.chunking import chunk_document
from zelles.ingest.parsers import parse_document

F = SpecField


def _chunks(body: str):  # type: ignore[no-untyped-def]
    text = f"# 2 Description\n\n## 2.1 Portes\n\n{body}\n"
    document, _ = parse_document(text.encode(), "cctp.md")
    return chunk_document(document)


def test_fold_ignores_case_accents_quotes_and_spaces() -> None:
    folded, where = fold("Béquille  double « inox »")
    assert folded == 'bequille double " inox "'
    assert len(where) == len(folded)
    assert where[folded.index("double")] == "Béquille  double « inox »".index("double")


def test_key_values_are_marked_where_the_text_states_them() -> None:
    chunks = _chunks("Chaque porte recevra une Béquille double en inox et un ferme-porte.")
    key = {F.HARDWARE: ["béquille double en inox", "ferme-porte", "pêne dormant"]}
    labelled, found, lost = label_chunks(chunks, key, TAG_FIELDS)
    marked = [(item.text[a:b], name) for item in labelled for a, b, name in item.spans]
    assert ("Béquille double en inox", "hardware") in marked
    assert ("ferme-porte", "hardware") in marked
    assert (found, lost) == (2, 1)


def test_a_part_inside_a_longer_key_value_is_that_value() -> None:
    chunks = _chunks("Serrure trois points à relevage.")
    key = {F.HARDWARE: ["serrure trois points à relevage", "serrure"]}
    labelled, _, _ = label_chunks(chunks, key, TAG_FIELDS)
    marked = [item.text[a:b] for item in labelled for a, b, _ in item.spans]
    assert marked == ["Serrure trois points à relevage"]


def test_a_value_inside_a_word_is_not_marked() -> None:
    chunks = _chunks("Les paumelles seront réglables.")
    labelled, found, _ = label_chunks(chunks, {F.HARDWARE: ["paume"]}, TAG_FIELDS)
    assert not any(item.spans for item in labelled)
    assert found == 0


def test_labels_are_decoded_into_spans() -> None:
    tokens = [
        ((0, 4), "B-hardware"),
        ((5, 9), "I-hardware"),
        ((10, 12), "O"),
        ((13, 17), "I-shutters"),
        ((18, 22), "I-shutters"),
        ((23, 26), "B-hardware"),
    ]
    assert decode(tokens) == [(0, 9, "hardware"), (13, 22, "shutters"), (23, 26, "hardware")]


def test_labels_and_fields() -> None:
    assert labels_for([F.HARDWARE]) == ["O", "B-hardware", "I-hardware"]
    assert tag_fields("hardware, shutters") == (F.HARDWARE, F.SHUTTERS)
    assert tag_fields(None) == TAG_FIELDS


def test_the_tagger_answers_for_its_fields_beside_the_rules(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from pathlib import Path

    from zelles import pipeline
    from zelles.config import Settings
    from zelles.domain.spec import Requirement, RequirementSource

    class Fake:
        fields = (F.HARDWARE,)

        def read(self, chunks):  # type: ignore[no-untyped-def]
            return [
                Requirement(
                    field=F.HARDWARE,
                    value="béquille double en inox brossé",
                    source=RequirementSource.LLM,
                    rule="tagger",
                )
            ]

    monkeypatch.setattr(pipeline, "_tagger", lambda *_: Fake())
    chunks = _chunks("Béquille double en inox brossé. Menuiseries Uw ≤ 1,4 W/m².K.")
    settings = Settings(tagger_dir=Path("model"), joinery_focus=False)
    _, _, found = pipeline._rules_on_lot(chunks, settings)
    hardware = [r for r in found if r.field == F.HARDWARE]
    assert [r.rule for r in hardware] == ["tagger"]  # the rule's shorter read is the same part
    assert any(r.field == F.UW for r in found)  # other fields keep the rules


def test_tag_data_comes_from_train_tenders_only(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from typer.testing import CliRunner

    from zelles.cli import app

    folder = tmp_path / "validation"
    folder.mkdir()
    result = CliRunner().invoke(app, ["corpus", "tagdata", str(folder), "-o", str(tmp_path / "x")])
    assert result.exit_code != 0
    assert not (tmp_path / "x").exists()
