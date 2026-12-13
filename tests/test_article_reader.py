"""The article reader: NuExtract's own prompt, spans checked against the article, examples."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from pydantic import BaseModel
from typer.testing import CliRunner

from zelles.cli import app
from zelles.config import Settings
from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    Citation,
    Requirement,
    RequirementSource,
    RequirementStatus,
    SpecField,
    Usage,
)
from zelles.evaluation.harness import reader_label
from zelles.extraction.article_reader import (
    READER_FIELDS,
    STOP,
    ArticleReader,
    Example,
    combine_with_rules,
    example_candidates,
    parse_reply,
    pick_examples,
    reader_fields,
    render_prompt,
    spans_to_requirements,
)
from zelles.llm.base import Completion, LLMError, Message
from zelles.llm.fake import FakeLLM
from zelles.llm.ollama import OllamaLLM
from zelles.llm.openai_compat import OpenAICompatibleLLM
from zelles.pipeline import analyze

F = SpecField

HARDWARE_ARTICLE = (
    "Les fenêtres recevront une crémone Dupont à 3 points, des paumelles réglables "
    "et une poignée aluminium laquée.\n"
    "Les portes seront équipées d'un ferme-porte à bras compas."
)


def _chunk(text: str, *, index: int = 1, section: Sequence[str] = ("3 Menuiseries",)) -> Chunk:
    return Chunk(id=f"c{index:04d}", index=index, text=text, section_path=list(section))


class FakePrompt:
    """A model server that takes raw prompts, answering from the article in each one."""

    name = "fake:prompt"

    def __init__(
        self, answer: Callable[[str], dict[str, list[str]] | str], context_tokens: int | None = None
    ) -> None:
        self.answer = answer
        self.context_tokens = context_tokens
        self.prompts: list[str] = []

    async def generate(
        self, prompt: str, *, max_tokens: int | None = None, stop: Sequence[str] = ()
    ) -> Completion[BaseModel]:
        assert tuple(stop) == STOP
        self.prompts.append(prompt)
        article = prompt.split("【document_start】\n")[1].split("\n【document_end】", maxsplit=1)[0]
        reply = self.answer(article)
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return Completion(text=text, parsed=None, usage=Usage(calls=1, input_tokens=len(prompt)))

    async def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        schema: type[Any] | None = None,
        max_tokens: int | None = None,
    ) -> Completion[Any]:
        raise AssertionError("the article reader sends raw prompts only")

    async def aclose(self) -> None:
        return None


def _nothing(article: str) -> dict[str, list[str]]:
    return {}


def test_the_prompt_is_the_model_chat_template() -> None:
    """Rendered as NuExtract3's chat template does: examples as developer messages, no thinking."""
    example = Example(text="  Article A.\n", output={"hardware": ["poignée Dupont"]})
    prompt = render_prompt(
        " Le texte.\n",
        template='{"hardware": ["verbatim-string"]}',
        instructions="Copy.",
        examples=[example],
    )
    assert prompt == (
        "<|im_start|>user\n"
        "【task】structured\n"
        '【template_start】{"hardware": ["verbatim-string"]}【template_end】\n'
        "【instructions_start】Copy.【instructions_end】\n"
        "【examples_start】\n"
        "【example_input_start】Article A.【example_input_end】\n"
        '【example_output_start】{"hardware": ["poignée Dupont"]}【example_output_end】\n'
        "【document_start】\nLe texte.\n【document_end】<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    bare = render_prompt("Le texte.", template="{}", instructions="")
    assert "【instructions_start】" not in bare and "【examples_start】" not in bare


def test_the_reply_keeps_template_keys_and_strings() -> None:
    reply = 'Voici :\n{"hardware": ["crémone", 3, " "], "shutters": "volet", "uw": ["1,3"]}'
    assert parse_reply(reply, ["hardware", "shutters"]) == {
        "hardware": ["crémone"],
        "shutters": ["volet"],
    }
    assert parse_reply('{"hardware": [', ["hardware"]) == {}
    assert parse_reply("no JSON", ["hardware"]) == {}


def test_spans_must_be_in_the_article() -> None:
    chunk = _chunk(HARDWARE_ARTICLE)
    reqs = spans_to_requirements(
        chunk,
        {
            "hardware": [
                "crémone Dupont à 3 points",
                "Crémone  DUPONT à 3 points",  # the same span, other case and spacing
                "serrure 5 points",  # not in the article
                "ferme-porte à bras compas",
            ],
            "finish": ["poignée aluminium laquée"],  # a finish said of hardware
        },
    )
    assert [r.value for r in reqs] == ["crémone Dupont à 3 points", "ferme-porte à bras compas"]
    first = reqs[0]
    assert first.source == RequirementSource.LLM and first.status == RequirementStatus.VERIFIED
    assert first.citation is not None and first.citation.chunk_id == "c0001"
    assert first.citation.quote.startswith("Les fenêtres recevront une crémone Dupont")
    assert first.scope == "3 Menuiseries"


def test_contents_and_standards_lines_are_not_requirements() -> None:
    chunk = _chunk("3.4 Volets roulants ........ 12\nNF EN 13659 volets roulants extérieurs")
    reply = {"shutters": ["Volets roulants", "volets roulants extérieurs"]}
    assert spans_to_requirements(chunk, reply) == []


VARIED_ARTICLE = (
    "Le présent lot comprend la pose des menuiseries extérieures et des entrées d'air. "
    "Travaux conformes au NF DTU 99.9 et à la RE2020, accessibles PMR. "
    "Profilés gamme Dupont 75 en châssis fixes et ouvrants à la française. "
    "Double vitrage argon, vitrage retardateur d'effraction au rez-de-chaussée. "
    "Entrées d'air hygroréglables. Pose en tunnel."
)


@pytest.mark.parametrize(
    ("key", "spans", "kept"),
    [
        ("regulation", ["NF DTU 99.9", "RE2020", "PMR"], ["RE2020"]),
        (
            "profile_system",
            ["châssis fixes", "ouvrants à la française", "gamme Dupont 75"],
            ["gamme Dupont 75"],
        ),
        (
            "glazing_type",
            ["vitrage retardateur d'effraction", "Double vitrage argon"],
            ["Double vitrage argon"],
        ),
        (
            "air_inlets",
            ["entrées d'air", "Entrées d'air hygroréglables"],
            ["Entrées d'air hygroréglables"],
        ),
        (
            "installation",
            ["pose des menuiseries extérieures", "Pose en tunnel"],
            ["Pose en tunnel"],
        ),
    ],
)
def test_a_span_must_name_a_value_of_its_field(key: str, spans: list[str], kept: list[str]) -> None:
    """A standard's code, the field's bare name, or another field's value is left out."""
    reqs = spans_to_requirements(_chunk(VARIED_ARTICLE), {key: spans})
    assert [r.value for r in reqs] == kept


async def test_only_articles_with_the_fields_vocabulary_are_read() -> None:
    model = FakePrompt(lambda article: {"hardware": ["crémone Dupont à 3 points"]})
    chunks = [
        _chunk(HARDWARE_ARTICLE, index=1),
        _chunk("Le chantier sera nettoyé chaque semaine.", index=2),
        _chunk("La crémone actuelle est rouillée.", index=3, section=("1 État des lieux",)),
    ]
    reader = ArticleReader(model, fields=[F.HARDWARE])
    plan = reader.plan(chunks)
    outcome = await reader.read(chunks)
    assert outcome.articles_read == 1 and len(model.prompts) == 1
    assert [r.value for r in outcome.requirements] == ["crémone Dupont à 3 points"]
    assert outcome.usage.calls == 1
    # planned before the call: one article, its prompt as sent
    assert [c.input_tokens for c in plan] == [int(len(model.prompts[0]) / 3)]


async def test_a_value_repeated_for_another_scope_stays() -> None:
    model = FakePrompt(lambda article: {"hardware": ["crémone Dupont à 3 points"]})
    chunks = [
        _chunk(HARDWARE_ARTICLE, index=1, section=("3.1 Logements",)),
        _chunk(HARDWARE_ARTICLE, index=2, section=("3.2 Hall",)),
        _chunk(HARDWARE_ARTICLE, index=3, section=("3.2 Hall",)),
    ]
    outcome = await ArticleReader(model, fields=[F.HARDWARE]).read(chunks)
    assert [r.scope for r in outcome.requirements] == ["3.1 Logements", "3.2 Hall"]


async def test_an_example_from_the_same_tender_is_left_out() -> None:
    model = FakePrompt(_nothing)
    own = Example(text=HARDWARE_ARTICLE, output={"hardware": ["crémone Dupont à 3 points"]})
    other = Example(text="Volets roulants Martin à lames alu.", output={"shutters": ["Martin"]})
    reader = ArticleReader(model, fields=[F.HARDWARE, F.SHUTTERS], examples=[own, other])
    await reader.read([_chunk(HARDWARE_ARTICLE)])
    examples = model.prompts[0].split("【document_start】")[0]
    assert "Volets roulants Martin" in examples and "crémone Dupont" not in examples
    # Each example answers for the fields read, and only those.
    assert '{"hardware": [], "shutters": ["Martin"]}' in examples
    hardware_only = ArticleReader(model, fields=[F.HARDWARE], examples=[own, other])
    assert [e.text for e in hardware_only.examples] == [HARDWARE_ARTICLE]


SMALL_WINDOW = 5000  # tokens: the prompt with two of the examples below fits, not with three


def test_examples_are_dropped_until_the_prompt_fits_the_window() -> None:
    examples = [Example(text="x" * 3000, output={"hardware": [f"part {i}"]}) for i in range(3)]
    small = ArticleReader(FakePrompt(_nothing, context_tokens=SMALL_WINDOW), examples=examples)
    large = ArticleReader(FakePrompt(_nothing, context_tokens=100_000), examples=examples)
    chunk = _chunk(HARDWARE_ARTICLE)
    assert small.prompt_for(chunk, small.examples).count("【example_input_start】") == 2
    assert large.prompt_for(chunk, large.examples).count("【example_input_start】") == 3


async def test_a_failed_article_is_reported_and_the_others_read() -> None:
    def answer(article: str) -> dict[str, list[str]]:
        if "volet" in article:
            raise LLMError("fake:prompt: HTTP 500")
        return {"hardware": ["crémone Dupont à 3 points"]}

    chunks = [_chunk(HARDWARE_ARTICLE, index=1), _chunk("Un volet roulant.", index=2)]
    outcome = await ArticleReader(FakePrompt(answer)).read(chunks)
    assert outcome.errors == ["c0002: fake:prompt: HTTP 500"]
    assert [r.value for r in outcome.requirements] == ["crémone Dupont à 3 points"]


def _rule(spec_field: SpecField, value: str) -> Requirement:
    return Requirement(
        field=spec_field,
        value=value,
        citation=Citation(chunk_id="c0001", quote=value),
        source=RequirementSource.RULES,
        status=RequirementStatus.VERIFIED,
    )


def test_a_rule_value_the_reader_restates_gives_way() -> None:
    rules = [
        _rule(F.HARDWARE, "crémone Dupont"),  # inside a span: the same requirement
        _rule(F.HARDWARE, "paumelles réglables"),  # no span says it: kept
        _rule(F.UW, "1,3"),  # not a reader field
    ]
    read = [_rule(F.HARDWARE, "crémone Dupont à 3 points")]
    kept = combine_with_rules(rules, read, [F.HARDWARE])
    assert [r.value for r in kept] == ["paumelles réglables", "1,3"]
    alone = combine_with_rules(rules, read, [F.HARDWARE], keep_rules=False)
    assert [r.value for r in alone] == ["1,3"]


def test_reader_fields_are_named_or_all() -> None:
    assert reader_fields(None) == READER_FIELDS
    assert reader_fields("hardware, shutters") == (F.HARDWARE, F.SHUTTERS)
    with pytest.raises(ValueError, match="no rule for uw"):
        reader_fields("hardware,uw")


def test_example_candidates_hold_the_key_values_their_article_states() -> None:
    chunks = [
        _chunk(HARDWARE_ARTICLE, index=1),
        _chunk("Le chantier sera nettoyé.", index=2),
        _chunk("Volets roulants Martin. " * 80, index=3),  # too long
    ]
    key = {F.HARDWARE: ["crémone Dupont à 3 points", "serrure 5 points"], F.UW: ["1,3"]}
    [example] = example_candidates("26-000001", chunks, key, max_chars=1200)
    assert example.case == "26-000001" and example.text == HARDWARE_ARTICLE
    assert example.output["hardware"] == ["crémone Dupont à 3 points"]
    assert set(example.output) == {f.value for f in READER_FIELDS}


def test_picked_examples_cover_most_fields_from_most_tenders() -> None:
    def example(case: str, text: str, **values: list[str]) -> Example:
        return Example(text=text, output=values, case=case)

    candidates = [
        example("a", "aaaa", hardware=["h1"]),
        example("a", "bb", hardware=["h2"], shutters=["s1"]),
        example("a", "cc", finish=["f1"]),
        example("b", "dd", finish=["f2"]),
    ]
    chosen = pick_examples(candidates, 2)
    # Two fields first, then the new field, from the tender not shown yet.
    assert [(e.case, e.text) for e in chosen] == [("a", "bb"), ("b", "dd")]


OPENAI_COMPLETIONS = "http://llm.test/v1/completions"
OLLAMA_GENERATE = "http://ollama.test/api/generate"


@respx.mock
async def test_an_openai_compatible_server_gets_the_raw_prompt() -> None:
    route = respx.post(OPENAI_COMPLETIONS).mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"text": '{"hardware": []}'}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 6},
            },
        )
    )
    llm = OpenAICompatibleLLM("llamacpp", "nuextract", base_url="http://llm.test/v1")
    result = await llm.generate("PROMPT", max_tokens=64, stop=STOP)
    assert result.text == '{"hardware": []}'
    assert (result.usage.input_tokens, result.usage.output_tokens) == (40, 6)
    sent = json.loads(route.calls[0].request.read())
    assert sent == {
        "model": "nuextract",
        "prompt": "PROMPT",
        "max_tokens": 64,
        "temperature": 0,
        "stop": ["<|im_end|>"],
    }


@respx.mock
async def test_ollama_gets_the_raw_prompt_without_its_template() -> None:
    route = respx.post(OLLAMA_GENERATE).mock(
        return_value=httpx.Response(
            200, json={"response": '{"shutters": []}', "prompt_eval_count": 30, "eval_count": 5}
        )
    )
    llm = OllamaLLM("nuextract", base_url="http://ollama.test", num_ctx=8192)
    result = await llm.generate("PROMPT", max_tokens=64, stop=STOP)
    assert result.text == '{"shutters": []}'
    assert (result.usage.input_tokens, result.usage.output_tokens) == (30, 5)
    sent = json.loads(route.calls[0].request.read())
    assert sent["raw"] is True and sent["stream"] is False and sent["prompt"] == "PROMPT"
    assert sent["options"] == {
        "temperature": 0,
        "num_predict": 64,
        "num_ctx": 8192,
        "stop": ["<|im_end|>"],
    }


def _sample_answer(article: str) -> dict[str, list[str]]:
    if "Crémone" in article:
        return {"hardware": ["Crémone à 3 points de fermeture minimum", "serrure 5 points"]}
    return {}


async def test_the_pipeline_reads_articles(sample_bytes: bytes, settings: Settings) -> None:
    model = FakePrompt(_sample_answer)
    reader = settings.model_copy(update={"llm_reader": "articles", "reader_fields": "hardware"})
    analysis = await analyze(sample_bytes, "cctp.md", settings=reader, llm=model)
    hardware = [r for r in analysis.sheet.requirements if r.field == F.HARDWARE]
    read = [r for r in hardware if r.source == RequirementSource.LLM]
    assert [r.value for r in read] == ["Crémone à 3 points de fermeture minimum"]
    assert read[0].status == RequirementStatus.VERIFIED
    # No rule value that the span restates is left beside it.
    assert not any(
        "crémone" in r.value.lower() for r in hardware if r.source == RequirementSource.RULES
    )
    assert analysis.sheet.summary is None  # an extraction model writes no brief
    assert analysis.sheet.usage.calls == len(model.prompts) > 0
    assert not any(w.startswith("LLM group") for w in analysis.sheet.warnings)


async def test_failed_articles_are_a_failed_group(sample_bytes: bytes, settings: Settings) -> None:
    def answer(article: str) -> dict[str, list[str]]:
        raise LLMError("fake:prompt: HTTP 500")

    reader = settings.model_copy(update={"llm_reader": "articles"})
    analysis = await analyze(sample_bytes, "cctp.md", settings=reader, llm=FakePrompt(answer))
    [warning] = [w for w in analysis.sheet.warnings if w.startswith("LLM group 'articles' failed")]
    assert "articles could not be read" in warning


async def test_a_chat_only_model_cannot_read_articles(
    sample_bytes: bytes, settings: Settings
) -> None:
    reader = settings.model_copy(update={"llm_reader": "articles"})
    with pytest.raises(LLMError, match="takes chat messages only"):
        await analyze(sample_bytes, "cctp.md", settings=reader, llm=FakeLLM(lambda *a: {}))


def test_the_manifest_names_the_reader(tmp_path: Path) -> None:
    examples = tmp_path / "examples.json"
    examples.write_text("[]", encoding="utf-8")
    assert reader_label(Settings()) == "groups"
    label = reader_label(
        Settings(llm_reader="articles", reader_fields="hardware", reader_examples=examples)
    )
    assert label.startswith("articles (hardware), examples ") and len(label.split()[-1]) == 16


def _train_case(root: Path, name: str, text: str, key: list[dict[str, str]]) -> None:
    case = root / name
    case.mkdir(parents=True)
    (case / "cctp.md").write_text(text, encoding="utf-8")
    (case / "expected.json").write_text(json.dumps({"requirements": key}), encoding="utf-8")


def _corpus_examples(*args: str) -> tuple[int, str]:
    env = {"ZELLES_LLM_MODEL": "none", "ZELLES_OCR_ENABLED": "false", "COLUMNS": "200"}
    result = CliRunner().invoke(app, ["corpus", "examples", *args], env=env)
    # CI forces colour: the words of a message are split by ANSI codes
    return result.exit_code, re.sub(r"\x1b\[[0-9;]*m", "", result.output)


def test_examples_are_picked_from_keyed_train_tenders(tmp_path: Path) -> None:
    train = tmp_path / "train"
    _train_case(
        train,
        "26-000001",
        "# 3 Menuiseries extérieures\n\n## 3.2 Quincaillerie\n\n" + HARDWARE_ARTICLE + "\n",
        [{"field": "hardware", "value": "crémone Dupont à 3 points"}],
    )
    _train_case(
        train,
        "26-000002",
        "# 4 Occultations\n\n## 4.1 Volets\n\nVolets roulants Martin à lames aluminium.\n",
        [{"field": "shutters", "value": "Volets roulants Martin"}],
    )
    out = tmp_path / "examples.json"
    code, output = _corpus_examples(str(train), "--out", str(out), "--count", "3")
    assert code == 0, output
    examples = [Example.model_validate(e) for e in json.loads(out.read_text(encoding="utf-8"))]
    assert {e.case for e in examples} == {"26-000001", "26-000002"}
    assert "2 examples from 2 tenders" in output and "hardware, shutters" in output


def test_examples_never_come_from_validation(tmp_path: Path) -> None:
    validation = tmp_path / "validation"
    validation.mkdir()
    code, output = _corpus_examples(str(validation), "--out", str(tmp_path / "e.json"))
    assert code == 2 and "train tenders only" in output
    assert not (tmp_path / "e.json").exists()
