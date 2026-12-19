"""The company's drop rules, checked on a tender's summary. Every rule, place and passage
here is made up."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from tests.test_summary import RC, _summary_done
from tests.test_tender_files import CCTP, _client
from zeal.cli import app
from zeal.config import Settings
from zeal.drops import DropRules, check, days_left, department
from zeal.storage.company import CompanySettings
from zeal.storage.workspace import Workspace

TODAY = date(2027, 1, 5)


def _term(field: str, quote: str, **said: Any) -> dict[str, Any]:
    return {
        "field": field,
        "quote": quote,
        "document": "RC.pdf",
        "kind": "rc",
        "page": 2,
        "code": None,
        "amount": None,
        "unit": None,
        "text": None,
        "lot": None,
        "others": 0,
        **said,
    }


def _summary(**parts: Any) -> dict[str, Any]:
    return {
        "pending": [],
        "terms": {},
        "materials": [],
        "items": [],
        "asbestos": None,
        "pieces": {"cctp": ["CCTP.pdf"]},
        "links": {"RC.pdf": "/api/v1/documents/x/folder/0"},
        **parts,
    }


def _rules(*rules: dict[str, Any]) -> DropRules:
    return DropRules.model_validate({"rules": [{"label": "reason", **r} for r in rules]})


def _one(rule: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
    [found] = check(_rules(rule), summary, TODAY)
    return found


def test_a_material_the_company_does_not_make_drops_the_tender_with_its_passage() -> None:
    steel = {"material": "aci", "value": "acier", "quote": "Portes en acier", "page": 4, "items": 2}
    pvc = {"material": "pvc", "value": "PVC", "quote": "Fenêtres PVC", "page": 3, "items": 5}
    rule = {"kind": "material", "not_made": ["steel"]}
    found = _one(rule, _summary(materials=[pvc, steel]))
    assert found["status"] == "drop" and found["found"] == ["aci"]
    assert found["passages"] == [
        {"quote": "Portes en acier", "document": "CCTP.pdf", "page": 4, "link": None}
    ]
    assert _one(rule, _summary(materials=[pvc]))["status"] == "met"
    assert _one(rule, _summary())["status"] == "unchecked"
    # cited in the CCTP (a standard, another lot) but no item is made of it: no reason
    cited = {"material": "aci", "value": "acier", "quote": "NF EN acier", "page": 9}
    found = _one(rule, _summary(materials=[cited]))
    assert found["status"] == "unchecked" and found["why"] == "material_cited"
    assert found["passages"][0]["page"] == 9
    # items whose material comes from a standard's line, or roof windows (the roofer's)
    made = [
        {"title": "Fenêtres de toit", "quote": "fenêtres de toit en acier", "page": 5},
        {"title": "Châssis A", "quote": "selon NF EN 10025 acier", "page": 6},
    ]
    made += [
        {"title": "Exutoire de désenfumage", "quote": "exutoire en acier", "page": 5},
        {"title": "Châssis B", "quote": "XP P 20-650 acier", "page": 6},
        {"title": "Châssis C", "quote": "châssis acier ou aluminium", "page": 6},
    ]
    steel_cited = {**steel, "items": 2, "made": made}
    found = _one(rule, _summary(materials=[steel_cited]))
    assert found["why"] == "material_cited"
    doors = {"title": "Portes de service", "quote": "portes en acier galvanisé", "page": 7}
    found = _one(rule, _summary(materials=[{**steel_cited, "made": [*made, doors]}]))
    assert found["status"] == "drop" and found["passages"][0]["page"] == 7
    assert _one(rule, _summary(pending=["cctp"]))["status"] == "pending"


def test_a_kind_of_joinery_the_company_does_not_supply_drops_the_tender() -> None:
    items = [{"kind": "window", "items": 3}, {"kind": "facade", "items": 2}]
    rule = {"kind": "item_kind", "not_made": ["facade", "shutter"]}
    found = _one(rule, _summary(items=items))
    assert (
        found["status"] == "drop"
        and found["found"] == ["facade"]
        and found["counts"] == {"facade": 2}
    )
    assert _one(rule, _summary(items=items[:1]))["status"] == "met"
    assert _one(rule, _summary())["why"] == "no_items"
    # a glass roof, or a wall only taken out or sealed, is no glazed wall supplied
    roof = [
        {"kind": "facade", "items": 2, "titles": ["Verrière zénithale", "Dépose du mur-rideau"]}
    ]
    assert _one(rule, _summary(items=roof)) | {"rule": 0} == {
        "rule": 0, "kind": "item_kind", "label": "reason", "status": "met", "found": []
    }  # fmt: skip
    walls = [
        {"kind": "facade", "items": 2, "titles": ["Mur-rideau hall", "Dépose et repose châssis"]}
    ]
    assert _one(rule, _summary(items=walls))["counts"] == {"facade": 2}


def test_a_place_outside_the_company_s_departments_drops_the_tender() -> None:
    rule = {"kind": "place", "departments": ["54", "57", "2A"]}
    far = _term("place", "Lieu : 3 rue des Lilas, 67000 Strasbourg", text="67000 Strasbourg")
    found = _one(rule, _summary(terms={"place": far}))
    assert found["status"] == "drop" and found["found"] == ["67"]
    assert found["passages"][0]["link"] == "/api/v1/documents/x/folder/0"
    near = _term("place", "Lieu : Metz (57 000)", text="Metz (57 000)")
    assert _one(rule, _summary(terms={"place": near}))["status"] == "met"
    corsica = _term("place", "Lieu : 20090 Ajaccio", text="20090 Ajaccio")
    assert _one(rule, _summary(terms={"place": corsica}))["status"] == "met"
    town = _term("place", "Lieu : centre-ville", text="centre-ville")
    assert _one(rule, _summary(terms={"place": town}))["why"] == "no_postcode"
    # a place given for another lot checks nothing
    other = {**far, "lot": "other"}
    assert _one(rule, _summary(terms={"place": other}))["why"] == "no_place"
    assert _one(rule, _summary(pending=["terms"]))["status"] == "pending"


def test_postcodes_give_their_department() -> None:
    assert department("12 avenue Foch 57000 Metz") == "57"
    assert department("97400 Saint-Denis") == "974"
    assert department("lot 12 345,00 €") is None
    assert department("bâtiment B") is None


def test_an_offer_due_too_soon_drops_the_tender() -> None:
    rule = {"kind": "deadline", "min_days": 10}
    soon = _term("deadline", "Remise des offres : 12/01/2027 à 12h", text="2027-01-12 12:00")
    found = _one(rule, _summary(terms={"deadline": soon}))
    assert found["status"] == "drop" and found["days"] == 7
    later = _term("deadline", "…", text="2027-02-12 12:00")
    assert _one(rule, _summary(terms={"deadline": later})) | {"passages": []} == {
        "rule": 0,
        "kind": "deadline",
        "label": "reason",
        "status": "met",
        "days": 38,
        "passages": [],
    }
    no_year = _term("deadline", "le 12 janvier", text="--01-12")
    assert _one(rule, _summary(terms={"deadline": no_year}))["why"] == "no_year"
    assert days_left("2027-01-04", TODAY) == -1
    assert days_left("2027-02-30", TODAY) is None


def test_the_lot_s_size_is_its_units_and_types_without_shutters() -> None:
    items = [
        {"kind": "window", "items": 3, "units": 40},
        {"kind": "door", "items": 1},
        {"kind": "shutter", "items": 2, "units": 500},
    ]
    found = _one({"kind": "lot_size", "max_units": 30, "min_types": 5}, _summary(items=items))
    assert found["status"] == "drop"
    assert found["broken"] == ["few_types", "many_units"]
    assert found["types"] == 4 and found["units"] == 40
    assert _one({"kind": "lot_size", "max_units": 50}, _summary(items=items))["status"] == "met"
    uncounted = [{"kind": "window", "items": 3}]
    found = _one({"kind": "lot_size", "min_units": 10}, _summary(items=uncounted))
    assert found["why"] == "no_units"
    # an item no DPGF line counts: the units read are a floor, too few is no reason
    partial = [{"kind": "window", "items": 3, "units": 2, "uncounted": 1}]
    found = _one({"kind": "lot_size", "min_units": 10}, _summary(items=partial))
    assert found["status"] == "unchecked" and found["why"] == "units_partial"
    found = _one({"kind": "lot_size", "max_units": 1}, _summary(items=partial))
    assert found["status"] == "drop" and found["broken"] == ["many_units"]
    # a floor that already reaches the minimum meets it; below a maximum, it cannot tell
    assert _one({"kind": "lot_size", "min_units": 2}, _summary(items=partial))["status"] == "met"
    found = _one({"kind": "lot_size", "max_units": 5}, _summary(items=partial))
    assert found["why"] == "units_partial"
    with pytest.raises(ValidationError):
        _rules({"kind": "lot_size"})


def test_the_asbestos_rule_never_says_a_tender_is_clear() -> None:
    rule = {"kind": "asbestos"}
    page = {"document": "Amiante.pdf", "page": 7, "reason": "joinery", "quote": "Mastic : amiante"}
    found = _one(rule, _summary(asbestos={"surveys": 1, "joinery": [page], "joinery_count": 3}))
    assert found["status"] == "drop" and found["pages"] == 3
    assert found["passages"][0]["quote"] == "Mastic : amiante"
    nothing = _one(rule, _summary(asbestos={"surveys": 1, "joinery": [], "joinery_count": 0}))
    assert nothing == {**nothing, "status": "unchecked", "why": "read_surveys"}
    no_survey = _one(rule, _summary(asbestos={"surveys": 0, "joinery": [], "joinery_count": 0}))
    assert no_survey["why"] == "no_survey"
    assert _one(rule, _summary(pending=["asbestos"]))["status"] == "pending"


def test_a_penalty_above_the_cap_drops_the_tender_in_euros_or_thousandths() -> None:
    rule = {"kind": "penalty", "max_per_day": 300, "max_per_mille": 1}
    euros = _term("penalty", "pénalité de 500 € par jour", amount=500.0, unit="€ per day")
    assert _one(rule, _summary(terms={"penalty": euros}))["status"] == "drop"
    small = {**euros, "amount": 150.0}
    assert _one(rule, _summary(terms={"penalty": small}))["status"] == "met"
    share = _term("penalty", "1/500 du montant", text="1/500", unit="of the price per day")
    assert _one(rule, _summary(terms={"penalty": share}))["status"] == "drop"
    low = {**share, "text": "1/3000"}
    assert _one(rule, _summary(terms={"penalty": low}))["status"] == "met"
    only_euros = {"kind": "penalty", "max_per_day": 300}
    assert _one(only_euros, _summary(terms={"penalty": share}))["why"] == "penalty_form"


def test_fire_rated_items_a_mandatory_visit_and_a_qualification_not_held() -> None:
    fire = {"title": "Porte local technique", "value": "EI 30", "quote": "porte EI 30", "page": 8}
    items = [{"kind": "door", "items": 2, "fire": [fire]}, {"kind": "window", "items": 3}]
    found = _one({"kind": "fire_rated"}, _summary(items=items))
    assert found["status"] == "drop" and found["found"] == ["EI 30"]
    assert found["passages"][0] == {
        "quote": "porte EI 30", "document": "CCTP.pdf", "page": 8, "link": None
    }  # fmt: skip
    assert _one({"kind": "fire_rated"}, _summary(items=items[1:]))["status"] == "met"

    visit = _term("visit", "La visite est obligatoire.", code="mandatory")
    assert _one({"kind": "visit"}, _summary(terms={"visit": visit}))["status"] == "drop"
    optional = {**visit, "code": "optional"}
    assert _one({"kind": "visit"}, _summary(terms={"visit": optional}))["status"] == "met"
    assert _one({"kind": "visit"}, _summary())["why"] == "no_visit"

    asked = _term("qualifications", "Qualibat 3511 et 3521", text="Qualibat 3511, 3521")
    rule = {"kind": "qualification", "held": ["3511", "RGE"]}
    found = _one(rule, _summary(terms={"qualifications": asked}))
    assert found["status"] == "drop" and found["found"] == ["3521"]
    held = {**asked, "text": "Qualibat 3511"}
    assert _one(rule, _summary(terms={"qualifications": held}))["status"] == "met"
    with pytest.raises(ValidationError):
        _rules({"kind": "qualification", "held": ["Qualibat"]})


def test_broken_rules_come_first_and_rules_turned_off_are_not_checked() -> None:
    rules = _rules(
        {"kind": "asbestos"},
        {"kind": "material", "not_made": ["wood"], "on": False},
        {"kind": "material", "not_made": ["pvc"]},
    )
    pvc = {"material": "pvc", "value": "PVC", "quote": "Fenêtres PVC", "page": 3, "items": 1}
    found = check(rules, _summary(materials=[pvc]), TODAY)
    assert [(f["rule"], f["status"]) for f in found] == [(2, "drop"), (0, "unchecked")]


def test_a_rule_must_be_written_whole() -> None:
    with pytest.raises(ValidationError):
        _rules({"kind": "material", "not_made": ["glass"]})
    with pytest.raises(ValidationError):
        _rules({"kind": "place", "departments": ["Moselle"]})
    with pytest.raises(ValidationError):
        _rules({"kind": "penalty"})
    with pytest.raises(ValidationError):
        DropRules.model_validate({"rules": [{"kind": "deadline", "min_days": 3}]})  # no label


def test_each_change_of_the_rules_is_kept(tmp_path: Path) -> None:
    workspace = Workspace(Settings(data_dir=tmp_path, llm_model="none"))
    try:
        company = CompanySettings(workspace.sessions)
        assert company.drop_rules() == (DropRules(), None)
        first = company.set_drop_rules(_rules({"kind": "asbestos"}), "Élodie")
        second = company.set_drop_rules(_rules({"kind": "deadline", "min_days": 5}), "Marc")
        rules, version = company.drop_rules()
        assert rules.rules[0].kind == "deadline" and version == second
        history = company.history()
        assert [h["version"] for h in history] == [second["version"], first["version"]]
        assert [h["by"] for h in history] == ["Marc", "Élodie"]
    finally:
        workspace.close()


def test_an_administrator_sets_the_rules_and_the_summary_checks_them(tmp_path: Path) -> None:
    from tests.test_dce import _wait, _zip

    folder = _zip({"DCE/01 RC.md": RC.encode(), "DCE/CCTP Lot 02 Menuiseries.md": CCTP.encode()})
    with _client(tmp_path) as client:
        assert client.get("/api/v1/settings/drop-rules").json() == {
            "rules": [], "assumed": False, "version": None
        }  # fmt: skip
        bad = client.put("/api/v1/settings/drop-rules", json={"rules": [{"kind": "colour"}]})
        assert bad.status_code == 422
        rules = {
            "rules": [
                {"kind": "place", "label": "Too far", "departments": ["57"]},
                {"kind": "material", "label": "No PVC", "not_made": ["pvc"]},
            ]
        }
        saved = client.put("/api/v1/settings/drop-rules", json=rules)
        assert saved.status_code == 200, saved.text
        assert saved.json()["version"]["by"] == "owner"
        assert len(client.get("/api/v1/settings/drop-rules/history").json()) == 1

        member = client.post("/api/v1/users", json={"name": "Marc"}).json()["key"]
        as_member = {"X-API-Key": member}
        assert client.get("/api/v1/settings/drop-rules", headers=as_member).status_code == 200
        put = client.put("/api/v1/settings/drop-rules", json=rules, headers=as_member)
        assert put.status_code == 403

        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        _wait(client, sent.json()["job_id"])
        drops = _summary_done(client, sent.json()["document_id"])["drops"]
        by_label = {d["label"]: d for d in drops}
        # the place is in 54, not 57; the CCTP's windows are PVC
        assert by_label["Too far"]["status"] == "drop"
        assert by_label["Too far"]["passages"][0]["link"].endswith("/folder/0")
        assert by_label["No PVC"]["status"] == "drop"
        summary = _summary_done(client, sent.json()["document_id"])
        assert summary["drops_assumed"] is False
        assumed = client.put("/api/v1/settings/drop-rules", json={**rules, "assumed": True})
        assert assumed.json()["assumed"] is True
        assert _summary_done(client, sent.json()["document_id"])["drops_assumed"] is True


def test_the_console_sets_and_shows_the_rules(tmp_path: Path) -> None:
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[rules]]\nkind = "deadline"\nlabel = "Too little time"\nmin_days = 8\n',
        encoding="utf-8",
    )
    env = {"ZEAL_LLM_MODEL": "none", "ZEAL_EMBEDDING_MODEL": "none", "COLUMNS": "200"}
    data = ["--data-dir", str(tmp_path / "data")]
    done = CliRunner().invoke(app, ["rules", "set", str(rules), *data], env=env)
    assert done.exit_code == 0, done.output
    assert "1 drop rule(s) saved" in done.output
    shown = CliRunner().invoke(app, ["rules", "show", *data], env=env)
    assert '"min_days": 8' in shown.output
    history = CliRunner().invoke(app, ["rules", "history", *data], env=env)
    assert "console" in history.output
    rules.write_text('[[rules]]\nkind = "deadline"\nmin_days = 8\n', encoding="utf-8")
    refused = CliRunner().invoke(app, ["rules", "set", str(rules), *data], env=env)
    assert refused.exit_code != 0


def test_the_example_rules_are_valid() -> None:
    import tomllib

    example = Path(__file__).parents[1] / "docs/drop-rules.example.toml"
    rules = DropRules.model_validate(tomllib.loads(example.read_text(encoding="utf-8")))
    assert {r.kind for r in rules.rules} == {
        "material", "item_kind", "place", "deadline", "lot_size", "asbestos", "penalty",
        "fire_rated", "visit", "qualification",
    }  # fmt: skip


def test_two_requests_saving_a_tender_s_terms_at_once_both_succeed(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    workspace = Workspace(Settings(data_dir=tmp_path, llm_model="none"))
    try:
        doc = "0123456789abcdef"
        workspace.register(doc, "c.md", "text/markdown", b"# Lot 05\n")
        with ThreadPoolExecutor(8) as pool:
            done = [pool.submit(workspace.save_terms, doc, {"n": n}) for n in range(40)]
            for d in done:
                d.result()
        assert workspace.terms(doc) is not None
        assert not list(workspace.path(doc).glob("*.part"))
    finally:
        workspace.close()
