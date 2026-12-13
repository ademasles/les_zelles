from zelles.domain.documents import Chunk
from zelles.domain.spec import (
    Citation,
    Requirement,
    RequirementSource,
    RequirementStatus,
    SpecField,
)
from zelles.extraction.llm_extractor import LLMExtractor
from zelles.extraction.merge import merge_requirements
from zelles.extraction.rules import RULES, extract_with_rules
from zelles.extraction.rules.catalog import FAMILIES
from zelles.extraction.verify import locate_quote, mentions_field, verify_requirement
from zelles.ingest.chunking import chunk_document
from zelles.ingest.parsers import parse_document
from zelles.llm.fake import FakeLLM


def _chunks(sample_bytes: bytes) -> list[Chunk]:
    doc, _ = parse_document(sample_bytes, "cctp.md")
    return chunk_document(doc)


def test_rules_find_core_values_with_citations(sample_bytes: bytes) -> None:
    reqs = extract_with_rules(_chunks(sample_bytes))
    uw = {r.numeric_value: r for r in reqs if r.field == SpecField.UW}
    assert set(uw) == {1.3, 1.6}
    assert uw[1.3].comparator == "<="
    assert uw[1.3].scope == "2 MENUISERIES PVC - LOGEMENTS"
    assert uw[1.6].scope == "3 MENUISERIES ALUMINIUM - HALL ET LOCAUX COMMUNS"
    assert {r.value for r in reqs if r.field == SpecField.AEV} == {"A*3 E*7B V*A2", "A*4 E*9A V*C3"}
    assert all(r.citation and r.citation.quote for r in reqs)
    assert all(r.status == RequirementStatus.VERIFIED for r in reqs)


def test_every_value_names_the_rule_that_found_it(sample_bytes: bytes) -> None:
    names = [r.name for r in RULES]
    assert all(names) and len(set(names)) == len(names)
    assert all(r.name.startswith(f"{r.field.value}.") for r in RULES)
    reqs = extract_with_rules(_chunks(sample_bytes))
    assert reqs and all(r.rule in set(names) for r in reqs)
    assert all(r.rule.startswith(f"{r.field.value}.") for r in reqs if r.rule)


def test_a_field_keeps_its_rules_in_one_family_module() -> None:
    # A name counts the rules of its field in order: it must not depend on the family order.
    homes: dict[SpecField, set[str]] = {}
    for family, rules in FAMILIES.items():
        for rule in rules:
            homes.setdefault(rule.field, set()).add(family)
    assert all(len(families) == 1 for families in homes.values()), homes
    assert sum(len(rules) for rules in FAMILIES.values()) == len(RULES)


def test_rules_skip_heading_lines(sample_bytes: bytes) -> None:
    reqs = extract_with_rules(_chunks(sample_bytes))
    assert not any(r.value == "Volets roulants" for r in reqs)


def test_locate_quote_exact_and_fuzzy() -> None:
    text = "Coefficient de transmission thermique des fenêtres : Uw ≤ 1,3 W/m².K. Facteur solaire Sw ≥ 0,40."
    assert locate_quote("Uw ≤ 1,3 W/m².K", text) == 1.0
    assert locate_quote("Uw <= 1,3 W/m2.K", text) > 0.85
    assert locate_quote("Uw ≤ 1,1 W/m².K pour les portes", text) < 0.88


def test_verify_flags_hallucinated_quote(sample_bytes: bytes) -> None:
    chunks = {c.id: c for c in _chunks(sample_bytes)}
    fake = Requirement(
        field=SpecField.UW,
        value="≤ 0,9 W/m².K",
        citation=Citation(chunk_id="c0005", quote="Uw ≤ 0,9 W/m².K pour toutes les menuiseries"),
    )
    checked = verify_requirement(fake, chunks)
    assert checked.status == RequirementStatus.UNVERIFIED
    assert checked.confidence <= 0.35


def test_verify_requires_number_in_quote(sample_bytes: bytes) -> None:
    chunks = {c.id: c for c in _chunks(sample_bytes)}
    wrong_number = Requirement(
        field=SpecField.UW,
        value="≤ 1,4 W/m².K",
        citation=Citation(
            chunk_id="c0005",
            quote="Coefficient de transmission thermique des fenêtres : Uw ≤ 1,3 W/m².K",
        ),
    )
    checked = verify_requirement(wrong_number, chunks)
    assert checked.status == RequirementStatus.UNVERIFIED
    assert "the number is not in the quoted text" in checked.notes


def test_verify_repairs_wrong_chunk_id(sample_bytes: bytes) -> None:
    chunks = {c.id: c for c in _chunks(sample_bytes)}
    req = Requirement(
        field=SpecField.ACOUSTIC,
        value="28 dB",
        scope="autres façades",
        citation=Citation(chunk_id="c0001", quote="28 dB pour les autres façades"),
    )
    checked = verify_requirement(req, chunks)
    assert checked.status == RequirementStatus.VERIFIED
    assert checked.citation is not None and "2.3 Performances" in checked.citation.locator


def test_merge_boosts_agreement(sample_bytes: bytes) -> None:
    chunks = _chunks(sample_bytes)
    rules = extract_with_rules(chunks)
    rule_uw = next(r for r in rules if r.field == SpecField.UW and r.numeric_value == 1.3)
    llm = rule_uw.model_copy(
        update={
            "source": RequirementSource.LLM,
            "value": "≤ 1,3 W/m².K",
            "scope": "Logements",
            "confidence": 0.7,
        }
    )
    merged = merge_requirements(rules, [llm])
    uw = [r for r in merged if r.field == SpecField.UW and r.numeric_value == 1.3]
    assert len(uw) == 1
    assert uw[0].confidence > rule_uw.confidence
    assert uw[0].scope == "Logements"
    assert "confirmed by rules and LLM" in uw[0].notes


def test_llm_extractor_fits_the_context_window() -> None:
    unbounded = LLMExtractor(FakeLLM(lambda *_: None))
    small = FakeLLM(lambda *_: None)
    small.context_tokens = 8192  # type: ignore[attr-defined]
    bounded = LLMExtractor(small)
    assert unbounded.whole_document_chars == 24_000
    assert bounded.whole_document_chars < 16_000
    prompt_tokens = (bounded.max_context_chars + 1_100 + 3_000) / 3.2
    assert prompt_tokens + 2048 < 8192


def test_every_field_has_a_writing_convention() -> None:
    from zelles.domain.spec import FIELD_CATALOG
    from zelles.extraction.prompts import FIELD_CONVENTIONS, extraction_task

    assert set(FIELD_CONVENTIONS) == set(FIELD_CATALOG)
    task = extraction_task([SpecField.HARDWARE], [])
    assert "one item per part named" in task


def test_llm_value_codes_must_be_quoted(sample_bytes: bytes) -> None:
    chunks = {c.id: c for c in _chunks(sample_bytes)}
    aev = next(c for c in chunks.values() if "A*3" in c.text)
    start = aev.text.index("A*3")
    quote = aev.text[max(0, start - 20) : start + 20]
    invented = Requirement(
        field=SpecField.AEV,
        value="A*2 V*A2",
        source=RequirementSource.LLM,
        citation=Citation(chunk_id=aev.id, quote=quote),
    )
    checked = verify_requirement(invented, chunks)
    assert checked.status == RequirementStatus.UNVERIFIED
    assert "the value is not in the quoted text" in checked.notes


def test_mentions_field_tolerates_plurals_and_accents() -> None:
    assert mentions_field(SpecField.SHUTTERS, "Persiennes en aluminium")
    assert mentions_field(SpecField.HARDWARE, "Poignées en Zamak")
    assert not mentions_field(SpecField.SHUTTERS, "Poignées en Zamak, système Winkhaus")
    assert not mentions_field(SpecField.FINISH, "largeur vue inférieure à 80 mm")
    assert not mentions_field(SpecField.SW, "Les ouvrants seront oscillo-battants")
    assert not mentions_field(SpecField.PROFILE_SYSTEM, "système Winkhaus pour les fermetures")


def test_mentions_field_reads_terms_of_several_words() -> None:
    """Each word of a term is a stem: 'volet roulant' is found in 'volets roulants'."""
    assert mentions_field(SpecField.SHUTTERS, "Un volet roulant motorisé")
    assert mentions_field(SpecField.SHUTTERS, "Les volets roulants")
    assert mentions_field(SpecField.GLAZING_TYPE, "Doubles vitrages en façade")
    assert mentions_field(SpecField.OPENING_TYPE, "Portes d'entrée vitrées")
    assert mentions_field(SpecField.ACCESSIBILITY, "pour les personnes à mobilité réduite")
    assert not mentions_field(SpecField.SHUTTERS, "Un volet de visite")
    assert mentions_field(SpecField.PROFILE_SYSTEM, "profilés de 60 mm à quatre chambres")


def test_merge_drops_ungrounded_value_beside_grounded_one() -> None:
    def req(value: str, source: RequirementSource, status: RequirementStatus) -> Requirement:
        return Requirement(
            field=SpecField.AEV,
            value=value,
            source=source,
            status=status,
            citation=Citation(chunk_id="c0001", quote=value),
        )

    rules = [req("A*3 E*7B V*A3", RequirementSource.RULES, RequirementStatus.VERIFIED)]
    llm = [req("A*2 V*A2", RequirementSource.LLM, RequirementStatus.UNVERIFIED)]
    assert [r.value for r in merge_requirements(rules, llm)] == ["A*3 E*7B V*A3"]
