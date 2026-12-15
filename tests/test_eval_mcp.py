from pathlib import Path

import pytest

from zelles.config import Settings
from zelles.domain.items import ItemBook, ItemKind, ItemValue, JoineryItem
from zelles.domain.spec import Citation, Requirement, SpecField
from zelles.evaluation.harness import (
    CaseReport,
    Expected,
    bootstrap_f1,
    field_counts,
    keys_digest,
    matches,
    micro_f1,
    overlap_score,
    rule_counts,
    run_eval,
    score,
)
from zelles.evaluation.items import ItemKey, pair_items, score_items

from .conftest import ROOT


async def test_rules_only_baseline(settings: Settings) -> None:
    report = await run_eval(ROOT / "evals" / "golden", settings)
    assert report.model == "rules"
    assert report.cases and report.strict_f1 >= 0.85
    assert report.strict_f1 <= report.f1
    assert report.f1_ci[0] <= report.f1 <= report.f1_ci[1]


def _req(value: str, quote: str) -> Requirement:
    return Requirement(
        field=SpecField.FINISH, value=value, citation=Citation(chunk_id="c1", quote=quote)
    )


def test_strict_match_ignores_the_quote() -> None:
    expected = Expected(field=SpecField.FINISH, value="RAL 9016")
    garbled = _req(
        "laqué blanc placé entre 0", "Profilés laqués blanc RAL 9016 placés entre 0,90 m"
    )
    clean = _req("laqué RAL 9016", "Profilés laqués blanc RAL 9016")
    assert matches(garbled, expected)
    assert not matches(garbled, expected, strict=True)
    assert matches(clean, expected, strict=True)


def test_strict_match_ignores_gender_agreement() -> None:
    expected = Expected(field=SpecField.FINISH, value="teintées dans la masse")
    assert matches(_req("teinté dans la masse", "PVC teinté dans la masse"), expected, strict=True)
    assert not matches(_req("teinte grise", "teinte grise"), expected, strict=True)


def test_strict_match_ignores_code_dots_and_spelling_variants() -> None:
    nv = Expected(field=SpecField.FINISH, value="NV 65")
    assert matches(_req("Règles NV.65", "Règles NV.65"), nv, strict=True)
    assert not matches(_req("NV 84", "NV 84"), nv, strict=True)
    limiter = Expected(field=SpecField.FINISH, value="limiteur de débattement")
    assert matches(_req("limitateur de débattement", "x"), limiter, strict=True)


def test_field_counts_split_misses_and_extras() -> None:
    expected = [
        Expected(field=SpecField.FINISH, value="RAL 9016"),
        Expected(field=SpecField.FINISH, value="anodisé"),
    ]
    predicted = [
        _req("laqué RAL 9016", "Profilés laqués blanc RAL 9016"),
        _req("brut", "Profilés bruts"),
    ]
    finish = field_counts(predicted, expected)["finish"]
    assert (finish.expected, finish.found, finish.misses) == (2, 1, 1)
    assert (finish.predicted, finish.correct, finish.extras) == (2, 1, 1)


async def test_blinded_report_keeps_counts_only(settings: Settings) -> None:
    report = await run_eval(ROOT / "evals" / "golden", settings)
    blind = report.blinded()
    dumped = blind.model_dump_json()
    assert "residence_tilleuls" not in dumped
    assert blind.fields == report.fields and blind.strict_f1 == report.strict_f1
    assert all(not c.misses and not c.extras for c in blind.cases)
    # Per-rule counts would point at the rules to change: rules are tuned on train only.
    assert report.rules and not blind.rules and all(not c.rules for c in blind.cases)


def test_rule_counts_credit_every_rule_of_a_value_group() -> None:
    expected = [Expected(field=SpecField.FINISH, value="RAL 9016")]
    right = _req("RAL 9016", "a").model_copy(update={"rule": "finish.1"})
    twin = _req("ral 9016", "b").model_copy(update={"rule": "finish.2"})
    wrong = _req("brut", "c").model_copy(update={"rule": "finish.2"})
    model = _req("anodisé", "d")  # no rule: counted under its source
    counts = rule_counts([right, twin, wrong, model], expected)
    assert (counts["finish.1"].predicted, counts["finish.1"].correct) == (1, 1)
    assert (counts["finish.2"].predicted, counts["finish.2"].extras) == (2, 1)
    assert (counts["llm"].predicted, counts["llm"].correct) == (1, 0)


def test_one_long_value_states_one_expected_requirement() -> None:
    expected = [
        Expected(field=SpecField.FINISH, value="RAL 9016"),
        Expected(field=SpecField.FINISH, value="anodisé"),
    ]
    both = _req("laqué RAL 9016 ou anodisé", "x")
    found, misses, extras, scored = score([both], expected, strict=True)
    assert (found, len(misses), len(extras), scored) == (1, 1, 0, 1)


def test_matching_finds_the_best_assignment_whatever_the_order() -> None:
    # "RAL 9016 anodisé" could take either key; only giving it "anodisé" lets
    # the plain "RAL 9016" value take the other one.
    expected = [
        Expected(field=SpecField.FINISH, value="RAL 9016"),
        Expected(field=SpecField.FINISH, value="anodisé"),
    ]
    predicted = [_req("RAL 9016 anodisé", "x"), _req("laqué RAL 9016", "x")]
    for order in (predicted, predicted[::-1]):
        for keys in (expected, expected[::-1]):
            assert score(order, keys, strict=True)[0] == 2


def test_a_value_repeated_across_scopes_counts_once() -> None:
    expected = [Expected(field=SpecField.FINISH, value="RAL 9016")]
    repeated = [_req("RAL 9016", "Logements"), _req("ral 9016", "Hall")]
    wrong = [_req("brut", "a"), _req("Brut", "b")]
    found, _, extras, scored = score(repeated + wrong, expected, strict=True)
    assert (found, len(extras), scored) == (1, 1, 2)
    counts = field_counts(repeated + wrong, expected)["finish"]
    assert (counts.predicted, counts.correct, counts.extras) == (2, 1, 1)


async def test_report_records_how_it_was_produced(settings: Settings) -> None:
    report = await run_eval(ROOT / "evals" / "golden", settings)
    manifest = report.manifest
    assert manifest is not None
    assert manifest.scorer_version == "6" and manifest.model == "rules"
    assert manifest.cases == len(report.cases)
    key = ROOT / "evals" / "golden" / "residence_tilleuls" / "expected.json"
    assert manifest.keys_sha256 == keys_digest([key])
    assert report.blinded().manifest == manifest


def _case(name: str, predicted: int, expected: int, correct: int) -> CaseReport:
    p, r = correct / predicted, correct / expected
    f1 = 2 * p * r / (p + r)
    return CaseReport(
        name=name,
        predicted=predicted,
        expected=expected,
        true_positives=correct,
        correct_predictions=correct,
        strict_true_positives=correct,
        strict_correct_predictions=correct,
        precision=p,
        recall=r,
        f1=f1,
        strict_precision=p,
        strict_recall=r,
        strict_f1=f1,
        grounded_rate=1.0,
        cost_usd=0.0,
        seconds=0.0,
    )


def test_bootstrap_interval_spans_the_case_spread() -> None:
    cases = [_case("a", 10, 10, 10), _case("b", 10, 10, 5), _case("c", 20, 20, 18)]
    low, high = bootstrap_f1(cases)
    assert low < micro_f1(cases)[2] < high
    assert low >= 0.5 and high <= 1.0
    assert bootstrap_f1(cases) == (low, high)  # seeded, so reproducible
    assert bootstrap_f1([cases[0]]) == (1.0, 1.0)


async def test_mcp_server_exposes_tools(settings: Settings) -> None:
    pytest.importorskip("mcp")
    from zelles.agent.tools import REQUIREMENTS_DESCRIPTION
    from zelles.mcp_server import build_server

    server = build_server(settings)
    tools = {t.name: t for t in await server.list_tools()}
    assert {"analyze_file", "search_passages", "check_product", "graph_neighbors"} <= set(tools)
    assert tools["get_requirements"].description == REQUIREMENTS_DESCRIPTION


def test_cli_analyze(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from zelles.cli import app
    from zelles.config import get_settings

    monkeypatch.setenv("ZELLES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZELLES_OCR_ENABLED", "false")
    get_settings.cache_clear()
    out = tmp_path / "sheet.xlsx"
    result = CliRunner().invoke(
        app, ["analyze", str(ROOT / "evals/golden/residence_tilleuls/cctp.md"), "-o", str(out)]
    )
    get_settings.cache_clear()
    assert result.exit_code == 0, result.output
    assert out.exists() and "Saved as document" in result.output


def test_cli_eval_on_a_sealed_set_logs_each_look_and_hides_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    from typer.testing import CliRunner

    from zelles.cli import app
    from zelles.config import get_settings

    monkeypatch.setenv("ZELLES_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZELLES_OCR_ENABLED", "false")
    get_settings.cache_clear()
    sealed = tmp_path / "test"
    shutil.copytree(ROOT / "evals/golden", sealed)
    (sealed / "SEALED").write_text("", encoding="utf-8")
    for _ in range(2):
        result = CliRunner().invoke(app, ["eval", str(sealed)])
        assert result.exit_code == 0, result.output
    get_settings.cache_clear()
    assert "residence_tilleuls" not in result.output and "case 1" in result.output
    assert len((sealed / "SEALED").read_text(encoding="utf-8").splitlines()) == 2


def test_overlap_gives_part_credit_to_a_value_cut_short() -> None:
    expected = [Expected(field=SpecField.FINISH, value="laqué blanc RAL 9016 satiné")]
    cut = _req("laqué blanc RAL 9016", "a")
    assert 0.8 < overlap_score([cut], expected) < 1.0
    assert overlap_score([_req("Laqué blanc RAL 9016 satiné", "b")], expected) == 1.0
    assert overlap_score([_req("brut", "c")], expected) == 0.0


def test_overlap_scores_numbers_all_or_nothing() -> None:
    expected = [Expected(field=SpecField.UW, numeric=1.3)]
    close = Requirement(
        field=SpecField.UW,
        value="1,4",
        numeric_value=1.4,
        citation=Citation(chunk_id="c", quote="q"),
    )
    right = close.model_copy(update={"value": "1,3", "numeric_value": 1.3})
    assert overlap_score([close], expected) == 0.0
    assert overlap_score([right], expected) == 1.0


def test_overlap_pairs_each_key_value_with_one_prediction_best_first() -> None:
    expected = [
        Expected(field=SpecField.FINISH, value="RAL 9016"),
        Expected(field=SpecField.FINISH, value="RAL 7016 sablé"),
    ]
    # The exact value takes its key value; the other key value gets the rest.
    predicted = [_req("RAL 9016", "a"), _req("RAL 7016", "b")]
    assert overlap_score(predicted, expected) == pytest.approx(1.0 + 0.8)
    # One prediction can never be credited twice.
    assert overlap_score([_req("RAL 9016", "a")], expected) == 1.0


async def test_saved_predictions_score_like_the_run_that_made_them(
    settings: Settings, tmp_path: Path
) -> None:
    golden = ROOT / "evals" / "golden"
    run = await run_eval(golden, settings, save_to=tmp_path / "preds")
    saved = sorted(p.name for p in (tmp_path / "preds").iterdir())
    assert saved == [f"{c.name}.json" for c in run.cases]
    again = await run_eval(golden, settings, predictions=tmp_path / "preds")
    assert again.manifest and again.manifest.predictions == str(tmp_path / "preds")
    assert again.model == "rules"
    assert (again.strict_f1, again.f1, again.overlap_f1) == (run.strict_f1, run.f1, run.overlap_f1)
    assert 0 < run.overlap_f1 <= 1


async def test_a_missing_saved_sheet_is_an_error(settings: Settings, tmp_path: Path) -> None:
    (tmp_path / "preds").mkdir()
    with pytest.raises(FileNotFoundError, match="residence_tilleuls"):
        await run_eval(ROOT / "evals" / "golden", settings, predictions=tmp_path / "preds")


def test_cli_eval_never_saves_a_sealed_set(tmp_path: Path) -> None:
    import shutil

    from typer.testing import CliRunner

    from zelles.cli import app

    sealed = tmp_path / "test"
    shutil.copytree(ROOT / "evals/golden", sealed)
    (sealed / "SEALED").write_text("", encoding="utf-8")
    result = CliRunner().invoke(
        app, ["eval", str(sealed), "--save-predictions", str(tmp_path / "preds")]
    )
    assert result.exit_code == 2
    assert not (tmp_path / "preds").exists()
    assert (sealed / "SEALED").read_text(encoding="utf-8") == ""


def _item(
    name: str, kind: ItemKind, values: list[Requirement], codes: list[str] | None = None
) -> JoineryItem:
    item = JoineryItem(name=name, kind=kind, codes=codes or [])
    for req in values:
        item.values.setdefault(req.field, []).append(ItemValue(requirement=req))
    return item


def _val(field: SpecField, value: str) -> Requirement:
    return Requirement(field=field, value=value, citation=Citation(chunk_id="c", quote=value))


def test_a_value_on_the_wrong_item_is_a_miss_and_an_extra() -> None:
    keys = [
        ItemKey(
            heading="2.1 Fenêtres",
            values=[
                Expected(field=SpecField.FRAME_MATERIAL, value="PVC"),
                Expected(field=SpecField.HARDWARE, value="crémone"),
            ],
        ),
        ItemKey(
            heading="2.2 Porte de service",
            values=[Expected(field=SpecField.HARDWARE, value="ferme-porte")],
        ),
    ]
    windows = _item("2.1 Fenêtres", ItemKind.WINDOW, [_val(SpecField.FRAME_MATERIAL, "PVC")])
    door = _item(
        "2.2 Porte de service",
        ItemKind.DOOR,
        [_val(SpecField.HARDWARE, "crémone"), _val(SpecField.HARDWARE, "ferme-porte")],
    )
    counts = score_items(ItemBook(items=[windows, door]), keys)
    assert (counts.expected, counts.found, counts.predicted) == (2, 2, 2)
    assert (counts.values_expected, counts.values_shown, counts.values_found) == (3, 3, 2)
    assert counts.coverage == counts.pasteable == pytest.approx(2 / 3)
    assert counts.missed == counts.extra == {"other_item": 1}
    assert counts.shown_by_field == {"frame_material": 1, "hardware": 2}
    assert counts.found_by_field == {"frame_material": 1, "hardware": 1}
    assert counts.expected_by_field == {"frame_material": 1, "hardware": 2}


def test_an_item_scores_the_lines_its_recap_column_shows() -> None:
    keys = [
        ItemKey(
            heading="2.1 Fenêtres",
            values=[Expected(field=SpecField.GLAZING_TYPE, value="double vitrage")],
        )
    ]
    longer = _val(SpecField.GLAZING_TYPE, "double vitrage à remplissage argon")
    windows = _item(
        "2.1 Fenêtres", ItemKind.WINDOW, [_val(SpecField.GLAZING_TYPE, "remplissage argon"), longer]
    )
    counts = score_items(ItemBook(items=[windows]), keys)
    # the recap leaves out the line the longer one says, and so does the score
    assert (counts.values_shown, counts.values_found) == (1, 1)
    assert counts.pasteable == 1.0


def test_item_misses_and_extras_are_sorted_by_cause() -> None:
    sash = Requirement(
        field=SpecField.OPENING_TYPE,
        value="ouvrant à la française",
        citation=Citation(chunk_id="c", quote="ouvrant à la française et oscillo-battant"),
    )
    keys = [
        ItemKey(
            heading="2.1 Fenêtres",
            values=[
                Expected(field=SpecField.FRAME_MATERIAL, value="PVC"),
                Expected(field=SpecField.OPENING_TYPE, value="oscillo-battant"),
                Expected(field=SpecField.HARDWARE, value="crémone"),
                Expected(field=SpecField.COLOR, value="blanc"),
                Expected(field=SpecField.HARDWARE, value="gâche électrique"),
            ],
        ),
        ItemKey(
            heading="2.2 Porte de service",
            values=[Expected(field=SpecField.HARDWARE, value="ferme-porte")],
        ),
        ItemKey(
            heading="2.9 Verrière",
            values=[Expected(field=SpecField.FRAME_MATERIAL, value="aluminium")],
        ),
    ]
    windows = _item(
        "2.1 Fenêtres",
        ItemKind.WINDOW,
        [_val(SpecField.FRAME_MATERIAL, "PVC"), sash, _val(SpecField.HARDWARE, "poignée")],
    )
    door = _item(
        "2.2 Porte de service",
        ItemKind.DOOR,
        [_val(SpecField.HARDWARE, "crémone"), _val(SpecField.HARDWARE, "ferme-porte")],
    )
    door.held[SpecField.HARDWARE] = [ItemValue(requirement=_val(SpecField.HARDWARE, "pivot"))]
    keys[1].values.append(Expected(field=SpecField.HARDWARE, value="pivot"))
    read = [_val(SpecField.COLOR, "blanc")]
    counts = score_items(ItemBook(items=[windows, door]), keys, read=read)
    assert (counts.values_expected, counts.values_shown, counts.values_found) == (8, 5, 2)
    assert counts.missed == {
        "no_item": 1,  # the glass roof is no item of the recap
        "cut": 1,  # its sash type is in the quote, not in the value
        "to_check": 1,  # the door's pivot is one click away
        "other_item": 1,  # the window's espagnolette sits on the door
        "not_shown": 1,  # the colour was read, then shown on no item
        "not_read": 1,  # the electric strike was never read
    }
    assert counts.extra == {"cut": 1, "other_item": 1, "not_keyed": 1}
    assert counts.missed_by_field == {
        "frame_material no_item": 1,
        "opening_type cut": 1,
        "hardware other_item": 1,
        "color not_shown": 1,
        "hardware not_read": 1,
        "hardware to_check": 1,
    }
    total = counts.model_copy(deep=True)
    total.add(counts)
    assert total.missed["no_item"] == 2 and total.extra["not_keyed"] == 2


def test_items_pair_by_number_then_plan_mark_then_title() -> None:
    keys = [
        ItemKey(heading="3.1 Fenêtres bois"),
        ItemKey(heading="Porte arrière", codes=["PE1"]),
        ItemKey(heading="Châssis fixes"),
        ItemKey(heading="3.9 Verrière"),
    ]
    items = [
        _item("3.4 Volets", ItemKind.SHUTTER, []),
        _item("Châssis FIXES", ItemKind.WINDOW, []),
        _item("Porte de service", ItemKind.DOOR, [], codes=["PE1"]),
        _item("3.1 Fenêtres en bois", ItemKind.WINDOW, []),
    ]
    assert pair_items(keys, items) == {0: 3, 1: 2, 2: 1}


def test_tender_wide_values_are_left_out_of_items() -> None:
    keys = [ItemKey(heading="1 Fenêtres", values=[Expected(field=SpecField.UW, numeric=1.3)])]
    item = _item("1 Fenêtres", ItemKind.WINDOW, [_val(SpecField.STANDARDS, "NF DTU 36.5")])
    counts = score_items(ItemBook(items=[item]), keys)
    assert (counts.values_expected, counts.values_shown) == (1, 0)


async def test_item_keys_are_scored_and_hashed_apart(settings: Settings, tmp_path: Path) -> None:
    golden = ROOT / "evals" / "golden"
    run = await run_eval(golden, settings, save_to=tmp_path / "preds")
    assert run.items is not None and run.items.expected == 3
    # the recap reads the lines to check of every item, found or not, a general clause once
    assert run.items.lines_to_check > 0
    assert run.manifest and run.manifest.item_keys_sha256
    assert run.manifest.item_keys_sha256 != run.manifest.keys_sha256
    # saved sheets are scored on items too: the source is parsed again, no model runs
    again = await run_eval(golden, settings, predictions=tmp_path / "preds")
    assert again.items == run.items


SIZED_CCTP = (
    "# 2 Menuiseries extérieures\n\n"
    "## 2.1 Fenêtres PVC M1\n\n"
    "Fenêtres en PVC, dimensions 1,20 x 1,35 m ou 0,60 x 0,90 m. Uw ≤ 1,3 W/m².K.\n\n"
    "## 2.2 Porte d'entrée P1\n\n"
    "Porte en aluminium de 1,00 x 2,15 m dont imposte de 1,00 x 0,40 m.\n\n"
    "## 2.3 Châssis fixe M3\n\n"
    "Châssis fixe en aluminium.\n"
)


def _sized_case(folder: Path) -> Path:
    from openpyxl import Workbook

    case = folder / "golden" / "sized"
    case.mkdir(parents=True)
    (case / "cctp.md").write_text(SIZED_CCTP)
    (case / "expected.json").write_text('{"requirements": [{"field": "uw", "numeric": 1.3}]}')
    wb = Workbook()
    for row in (
        ["N°", "Désignation", "U", "Qté"],
        ["2.1", "Fenêtre M1 - 1200 x 1350", "U", 4],
        ["2.1", "Fenêtre M1 - 600 x 950", "U", 2],
        ["2.2", "Porte P1 - 1000 x 2150", "U", 1],
        ["2.3", "Châssis fixe M3 - 1000 x 1000", "U", 1],
    ):
        wb.active.append(row)
    wb.save(case / "dpgf.xlsx")
    return case.parent


async def test_the_sizes_of_items_are_checked_against_the_case_s_dpgf(
    settings: Settings, tmp_path: Path
) -> None:
    golden = _sized_case(tmp_path)
    run = await run_eval(golden, settings, save_to=tmp_path / "preds")
    assert run.sizes is not None
    # the window and the door are sized from the CCTP, all three items from the DPGF,
    # which gives one of the window's two sizes and the door's; the door's transom, a
    # part, is not checked
    assert run.sizes.model_dump() == {
        "items": 3, "sized": 2, "priced": 3, "both": 2, "checked": 3, "agreed": 2, "unread": 0
    }  # fmt: skip
    assert run.blinded().sizes == run.sizes
    # saved sheets are checked too: the source is parsed again, no model runs
    again = await run_eval(golden, settings, predictions=tmp_path / "preds")
    assert again.sizes == run.sizes


async def test_a_dpgf_that_cannot_be_read_leaves_the_case_s_other_scores(
    settings: Settings, tmp_path: Path
) -> None:
    golden = _sized_case(tmp_path)
    (golden / "sized" / "dpgf.xlsx").write_bytes(b"not a workbook")
    run = await run_eval(golden, settings)
    assert run.sizes is not None
    assert run.sizes.model_dump() == {
        "items": 3, "sized": 2, "priced": 0, "both": 0, "checked": 0, "agreed": 0, "unread": 1
    }  # fmt: skip
    [case] = run.cases  # still scored on its values
    assert (case.expected, case.true_positives) == (1, 1)


def test_agreement_scores_each_key_against_the_other() -> None:
    from zelles.evaluation.agreement import agreement

    first = [
        Expected(field=SpecField.FRAME_MATERIAL, value="PVC"),
        Expected(field=SpecField.COLOR, value="RAL 9016"),
        Expected(field=SpecField.UW, numeric=1.3),
    ]
    second = [
        Expected(field=SpecField.FRAME_MATERIAL, value="PVC blanc"),
        Expected(field=SpecField.COLOR, value="RAL 9016"),
        Expected(field=SpecField.UW, numeric=1.4),
    ]
    report = agreement(first, second)
    # "PVC" is inside "PVC blanc" but not the reverse: strict matching is one-way.
    assert report.f1_second_on_first == pytest.approx(2 / 3)
    assert report.f1_first_on_second == pytest.approx(1 / 3)
    assert report.f1 == pytest.approx(0.5)
    assert {k: v.f1 for k, v in report.fields.items()} == {
        "uw": 0.0,
        "frame_material": 0.5,
        "color": 1.0,
    }
    assert list(report.fields) == ["uw", "frame_material", "color"]  # least agreed first


def test_cli_agree_prints_counts_and_scores_only(tmp_path: Path) -> None:
    import json

    from typer.testing import CliRunner

    from zelles.cli import app

    for name, value in (("first", "PVC"), ("second", "aluminium")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "expected.json").write_text(
            json.dumps({"requirements": [{"field": "frame_material", "value": value}]}),
            encoding="utf-8",
        )
    result = CliRunner().invoke(
        app, ["corpus", "agree", str(tmp_path / "first"), str(tmp_path / "second")]
    )
    assert result.exit_code == 0, result.output
    assert "agreement" in result.output and "frame_material" in result.output
    assert "PVC" not in result.output and "aluminium" not in result.output
