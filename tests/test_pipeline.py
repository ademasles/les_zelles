from zelles.config import Settings
from zelles.domain.spec import RequirementStatus, SpecField
from zelles.llm.fake import FakeLLM, HashEmbedder
from zelles.llm.pricing import Price
from zelles.pipeline import analyze, estimate

from .fakes import extraction_responder


async def test_rules_only(sample_bytes: bytes, settings: Settings) -> None:
    analysis = await analyze(sample_bytes, "cctp.md", settings=settings)
    sheet = analysis.sheet
    assert sheet.model == "rules"
    assert sheet.usage.calls == 0 and sheet.usage.cost_usd == 0.0
    assert sheet.lots == ["Lot 05 - MENUISERIES EXTÉRIEURES"]
    assert sheet.coverage() > 0.9
    assert analysis.graph.stats()["Standard"] >= 3


async def test_llm_adds_values_and_hallucinations_are_flagged(
    sample_bytes: bytes, settings: Settings
) -> None:
    llm = FakeLLM(extraction_responder)
    analysis = await analyze(
        sample_bytes, "cctp.md", settings=settings, llm=llm, embedder=HashEmbedder()
    )
    reqs = analysis.sheet.requirements
    acoustic = {r.numeric_value: r for r in reqs if r.field == SpecField.ACOUSTIC}
    assert set(acoustic) == {30.0, 28.0}
    # Found by the rules too: the LLM confirms it and contributes the precise scope.
    assert acoustic[28.0].scope == "autres façades"
    assert "confirmed by rules and LLM" in acoustic[28.0].notes
    assert acoustic[28.0].status == RequirementStatus.VERIFIED
    rc3 = next(r for r in reqs if r.field == SpecField.SECURITY_CLASS and r.value == "RC3")
    assert rc3.status == RequirementStatus.UNVERIFIED
    uw = next(r for r in reqs if r.field == SpecField.UW and r.numeric_value == 1.3)
    assert "confirmed by rules and LLM" in uw.notes
    assert analysis.sheet.summary and "PVC" in analysis.sheet.summary
    assert len(llm.calls) == 6  # five field groups and one summary


async def test_hybrid_search_prefers_relevant_passage(
    sample_bytes: bytes, settings: Settings
) -> None:
    analysis = await analyze(sample_bytes, "cctp.md", settings=settings, embedder=HashEmbedder())
    hits = await analysis.index.search("volets roulants motorisation", k=3)
    assert hits[0].chunk.heading == "4.1 Volets roulants"
    assert hits[0].lexical_rank == 0


async def test_a_large_window_reads_the_whole_lot_in_small_groups(
    sample_bytes: bytes, settings: Settings
) -> None:
    from zelles.extraction.llm_extractor import FINE_GROUPS

    llm = FakeLLM(extraction_responder)
    llm.context_tokens = 200_000  # type: ignore[attr-defined]
    analysis = await analyze(sample_bytes, "cctp.md", settings=settings, llm=llm)
    extraction_calls = [system for system, _ in llm.calls if "SOURCE DOCUMENT" in system]
    assert len(extraction_calls) == len(FINE_GROUPS)
    assert len(set(extraction_calls)) == 1  # one shared prefix: the provider caches it
    assert all(f"[{c.id}]" in extraction_calls[0] for c in analysis.chunks)
    acoustic = {r.numeric_value for r in analysis.sheet.requirements if r.field == "acoustic"}
    assert acoustic == {30.0, 28.0}


async def test_rules_can_be_turned_off_to_measure_a_model_alone(
    sample_bytes: bytes, settings: Settings
) -> None:
    off = settings.model_copy(update={"rules_enabled": False})
    assert not (await analyze(sample_bytes, "cctp.md", settings=off)).sheet.requirements
    llm = FakeLLM(extraction_responder)
    reqs = (await analyze(sample_bytes, "cctp.md", settings=off, llm=llm)).sheet.requirements
    assert reqs and all(r.source == "llm" for r in reqs)


async def test_the_plan_counts_each_prompt_as_it_is_sent(
    sample_bytes: bytes, settings: Settings
) -> None:
    from zelles.extraction.llm_extractor import FINE_GROUPS

    llm = FakeLLM(extraction_responder)
    llm.context_tokens = 200_000  # type: ignore[attr-defined]
    plan = await estimate(sample_bytes, "cctp.md", settings=settings, llm=llm)
    assert not llm.calls  # nothing was sent
    assert len(plan.calls) == len(FINE_GROUPS) + 1  # and the estimator brief
    assert plan.cost_usd is None and "cost unknown" in plan.describe()

    await analyze(sample_bytes, "cctp.md", settings=settings, llm=llm)
    # three characters a token, counted on the prompts sent (the last call is the brief)
    sent = sorted(len(s + "".join(m.content for m in ms)) / 3 for s, ms in llm.calls[:-1])
    extraction = plan.calls[: len(FINE_GROUPS)]
    planned = sorted(c.input_tokens for c in extraction)
    assert all(0 <= n - c < 2 for c, n in zip(planned, sent, strict=True))
    # the first call writes the lot to the provider's cache, the others read it back
    shared = extraction[0].written
    assert shared > 0 and all(c.cached == shared and not c.written for c in extraction[1:])


async def test_a_tender_over_the_cost_limit_is_left_to_the_rules(
    sample_bytes: bytes, settings: Settings
) -> None:
    llm = FakeLLM(extraction_responder)
    llm.price = Price(1_000.0, 1_000.0)  # type: ignore[attr-defined]
    capped = settings.model_copy(update={"llm_max_cost_usd": 0.5})
    sheet = (await analyze(sample_bytes, "cctp.md", settings=capped, llm=llm)).sheet
    assert not llm.calls and sheet.model == "rules" and sheet.requirements
    assert any("ZELLES_LLM_MAX_COST_USD" in w and "would cost" in w for w in sheet.warnings)

    # a model whose price is unknown cannot be held to the limit
    llm.price = None  # type: ignore[attr-defined]
    sheet = (await analyze(sample_bytes, "cctp.md", settings=capped, llm=llm)).sheet
    assert not llm.calls and any("price is unknown" in w for w in sheet.warnings)

    # under the limit, the model reads, and the plan is said before it does
    llm.price = Price(0.0, 0.0)  # type: ignore[attr-defined]
    said: list[str] = []

    async def progress(stage: str, fraction: float, message: str) -> None:
        said.append(message)

    sheet = (
        await analyze(sample_bytes, "cctp.md", settings=capped, llm=llm, progress=progress)
    ).sheet
    assert llm.calls and sheet.model == "fake:model"
    assert any("calls, about" in m and "no charge" in m for m in said)
