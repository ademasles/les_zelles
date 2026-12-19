"""The consultation rules and contract terms reader. Every passage here is made up, in the
way such documents are usually worded."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.test_dce import _wait, _zip
from tests.test_tender_files import CCTP, _client
from zeal.terms import Term, gather, read_folder, read_terms

RC = """ARTICLE 4 - VISITE DU SITE
Une visite des lieux est obligatoire. Elle aura lieu le 8 janvier 2027 à 10h00.
ARTICLE 5 - VARIANTES
Les variantes ne sont pas autorisées. Le marché comporte une prestation supplémentaire
éventuelle (PSE n°1 : volets roulants motorisés).
ARTICLE 6 - QUALIFICATIONS
Les candidats justifieront d'une qualification Qualibat 3511 ou 3521, ou équivalent.
ARTICLE 7 - CRITERES D'ATTRIBUTION
Le jugement des offres se fera selon les critères pondérés suivants :
- Prix des prestations : 60 %
- Valeur technique : 40 % décomposée en méthodologie (20 points) et planning (20 points)
ARTICLE 8 - DELAI DE VALIDITE DES OFFRES
Le délai de validité des offres est fixé à 120 jours à compter de la date limite.
ARTICLE 9 - REMISE DES OFFRES
Date et heure limites de réception des offres : 15/01/2027 à 12 h 00.
"""

CCAP = """3.1 Délai d'exécution
Le délai global d'exécution des travaux est de 8 mois, période de préparation de 1 mois
non comprise.
4.2 Forme des prix
Les prix sont révisables mensuellement.
4.5 Retenue de garantie
Une retenue de garantie de 5 % est appliquée sur chaque acompte.
6.1 Pénalités de retard
En cas de retard, le titulaire encourt une pénalité. Les pénalités de retard sont fixées à
250 € HT par jour calendaire de retard.
"""


def _one(terms: list[Term], name: str) -> Term:
    found = [t for t in terms if t.field == name]
    assert found, name
    return found[0]


def test_the_consultation_rules_give_each_term_with_its_passage_and_page() -> None:
    terms = read_terms([(3, RC)], "RC.pdf", "rc")
    assert _one(terms, "deadline").text == "2027-01-15 12:00"
    visit = _one(terms, "visit")
    assert (visit.code, visit.text) == ("mandatory", "2027-01-08 10:00")
    assert "8 janvier 2027" in visit.quote
    assert _one(terms, "variants").code == "not allowed"
    assert _one(terms, "options").code == "yes"
    assert _one(terms, "qualifications").text == "Qualibat 3511, 3521"
    criteria = _one(terms, "criteria")
    assert criteria.text == "Prix des prestations 60 %; Valeur technique 40 %"
    validity = _one(terms, "validity")
    assert (validity.amount, validity.unit) == (120, "days")
    for term in terms:
        assert term.page == 3 and term.document == "RC.pdf"
        assert term.quote and term.quote.replace("…", "") in " ".join(RC.split())


def test_the_contract_gives_its_period_price_form_retention_and_penalty() -> None:
    terms = read_terms([(5, CCAP)], "CCAP.pdf", "ccap")
    duration = _one(terms, "duration")
    assert (duration.amount, duration.unit) == (8, "months")
    preparation = _one(terms, "preparation")
    assert (preparation.amount, preparation.unit) == (1, "months")
    assert _one(terms, "price").code == "revisable"
    assert _one(terms, "retention").amount == 5
    penalty = _one(terms, "penalty")
    assert (penalty.amount, penalty.unit) == (250, "€ per day")


def test_other_wordings() -> None:
    text = (
        "La visite du site est facultative mais conseillée. Aucune variante n'est admise. "
        "Les pénalités pour retard sont calculées par application de la formule P = V x R / "
        "1/3000e du montant. Les prix sont fermes et actualisables. Il n'est pas prévu de "
        "prestations supplémentaires éventuelles : sans objet. Date limite de remise des plis : "
        "le 3 février 2027 avant 16:30."
    )
    terms = read_terms([(1, text)], "a.pdf", "rc")
    assert _one(terms, "visit").code == "optional"
    assert _one(terms, "variants").code == "not allowed"
    assert _one(terms, "penalty").text == "1/3000"
    assert _one(terms, "price").code == "firm, updatable"
    assert _one(terms, "options").code == "none"
    assert _one(terms, "deadline").text == "2027-02-03 16:30"


def test_nothing_is_read_from_a_passage_that_does_not_give_it() -> None:
    text = "Le candidat devra prendre connaissance des lieux. Les offres seront jugées."
    assert read_terms([(1, text)], "a.pdf", "rc") == []


def test_the_folder_s_rc_comes_first_for_its_terms_and_disagreements_show() -> None:
    other = "Le délai d'exécution est de 6 mois. Une visite des lieux est obligatoire."
    pages = {"RC.pdf": [(1, RC + " " + other)], "CCAP.pdf": [(2, CCAP)], "scan.pdf": [(1, " ")]}
    terms = read_folder(
        [
            ("CCAP.pdf", "ccap", b""),
            ("RC.pdf", "rc", b""),
            ("scan.pdf", "rc", b""),
            ("plan.pdf", "plan", b""),
        ],
        lambda data, path: pages[path],
    )
    assert terms.read == ["CCAP.pdf", "RC.pdf"] and terms.unread == ["scan.pdf"]
    duration = terms.fields["duration"]
    assert [(t.document, t.amount) for t in duration] == [("CCAP.pdf", 8), ("RC.pdf", 6)]
    assert len(terms.fields["visit"]) == 1  # the same answer twice shows once
    assert terms.fields["deadline"][0].document == "RC.pdf"


def test_gather_keeps_the_field_order() -> None:
    terms = read_terms([(1, CCAP + RC)], "x.pdf", "rc")
    assert next(iter(gather(terms))) == "deadline"


def test_a_tender_s_terms_are_read_from_its_folder_and_served(tmp_path: Path) -> None:
    folder = _zip(
        {
            "DCE/01 RC.md": RC.encode(),
            "DCE/02 CCAP.md": CCAP.encode(),
            "DCE/CCTP Lot 02 Menuiseries exterieures.md": CCTP.encode(),
            "DCE/plan.pdf": b"%PDF-1.4 plan",
        }
    )
    with _client(tmp_path) as client:
        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        assert sent.status_code == 202, sent.text
        doc = sent.json()["document_id"]
        _wait(client, sent.json()["job_id"])
        got = client.get(f"/api/v1/documents/{doc}/terms")
        assert got.status_code == 200, got.text
        body = got.json()
        assert sorted(body["read"]) == ["01 RC.md", "02 CCAP.md"]
        assert body["fields"]["deadline"][0]["text"] == "2027-01-15 12:00"
        assert body["fields"]["duration"][0]["document"] == "02 CCAP.md"
        link = body["links"]["01 RC.md"]
        assert client.get(link).content == RC.encode()
        # a tender from its CCTP alone has no folder, so nothing to read
        alone = client.post("/api/v1/documents", files={"file": ("c.md", b"# CCTP\n\nAutre.\n")})
        other = client.get(f"/api/v1/documents/{alone.json()['document_id']}/terms").json()
        assert other["folder"] is False and other["fields"] == {}
        assert client.get("/api/v1/documents/0123456789abcdef/terms").status_code == 404


def test_wordings_from_tables_and_headings() -> None:
    text = "\n".join(
        [
            "Article 7 - Critères de jugement des offres",
            "Pondération",
            "50 % Prix des prestations",
            "40 % Valeur technique",
            "10 % Performances environnementales",
            "Article 8 - Variantes",
            "Variantes : sans objet.",
            "Variation des prix : révision mensuelle selon l'index BT 18a.",
            "Une pénalité de 100 € par absence à une réunion de chantier sera appliquée.",
            "Pour chaque jour calendaire de retard dans l'exécution, le titulaire paiera 300 euros.",
            "Le délai d'exécution des travaux, période de préparation de 2 mois comprise, est de "
            "10 mois.",
            "Le délai de remise des documents d'exécution est de 6 semaines.",
        ]
    )
    terms = read_terms([(1, text)], "a.pdf", "rc")
    assert _one(terms, "criteria").text == (
        "Prix des prestations 50 %; Valeur technique 40 %; Performances environnementales 10 %"
    )
    assert _one(terms, "variants").code == "not allowed"
    assert _one(terms, "price").code == "revisable"
    penalty = _one(terms, "penalty")
    assert (penalty.amount, penalty.unit) == (300, "€ per day")
    # the works' period is the figure after the preparation it holds, not the documents'
    assert [t.amount for t in terms if t.field == "duration"] == [10]
    assert _one(terms, "preparation").amount == 2


def test_the_joinery_lot_s_passage_wins_and_a_later_rules_issue_too() -> None:
    rc = "\n".join(
        [
            "Visite : une visite des lieux est obligatoire pour le lot 02 gros oeuvre.",
            "Pour le lot 05, la visite du site est facultative.",
            "Date limite de réception des offres : 10/01/2027 à 12h00.",
        ]
    )
    later = "Date limite de réception des offres : 24/01/2027 à 12h00."
    terms = read_folder(
        [("RC.pdf", "rc", b""), ("RC modificatif.pdf", "rc", b"")],
        lambda data, path: [(1, rc if path == "RC.pdf" else later)],
        lots={"5"},
    )
    visit = terms.fields["visit"]
    assert [(t.code, t.lot) for t in visit] == [("optional", "joinery"), ("mandatory", "other")]
    assert terms.fields["deadline"][0].text == "2027-01-24 12:00"


def test_a_reissued_piece_replaces_the_first_and_what_only_the_first_gives_is_marked() -> None:
    first = "\n".join(
        [
            "Date limite de réception des offres : 10/01/2027 à 12h00.",
            "Une visite des lieux est obligatoire pour le lot 05 menuiseries extérieures.",
            "Les variantes ne sont pas autorisées.",
        ]
    )
    reissued = "\n".join(
        [
            "Date limite de réception des offres : 24/01/2027 à 12h00.",
            "La visite du site est facultative.",
        ]
    )
    texts = {"RC.pdf": first, "RC_V1.pdf": reissued}
    terms = read_folder(
        [("RC.pdf", "rc", b""), ("RC_V1.pdf", "rc", b"")],
        lambda data, path: [(1, texts[path])],
        lots={"5"},
        newer={"RC.pdf": "RC_V1.pdf"},
    )
    # the first issue's deadline and visit are gone, even its joinery lot's passage
    assert [t.text for t in terms.fields["deadline"]] == ["2027-01-24 12:00"]
    assert [(t.code, t.document) for t in terms.fields["visit"]] == [("optional", "RC_V1.pdf")]
    # what the reissue does not say stays, marked as from the earlier issue
    (variants,) = terms.fields["variants"]
    assert (variants.document, variants.earlier) == ("RC.pdf", True)


def test_the_lot_a_term_is_for_comes_from_its_clause_its_heading_or_its_piece() -> None:
    rc = "\n".join(
        [
            "Pour le lot 02, la visite du site est obligatoire ; pour le lot 05, la visite du site "
            "est facultative.",
            "Lots 1, 3 et 5 : les offres sont valables 120 jours.",
            "Lot 02 : les offres sont valables 90 jours.",
        ]
    )
    terms = read_terms([(1, rc)], "RC.pdf", "rc", {"5"})
    visit = {t.code: t.lot for t in terms if t.field == "visit"}
    assert visit == {"mandatory": "other", "optional": "joinery"}
    validity = {t.amount: t.lot for t in terms if t.field == "validity"}
    assert validity == {120: "joinery", 90: "other"}
    # a heading of its own above the passage
    headed = "Lot 05 - Menuiseries\nArticle 3\nUne visite des lieux est obligatoire.\n"
    assert [
        t.lot
        for t in read_terms(
            [(1, headed.replace("Menuiseries", "Couverture"))], "RC.pdf", "rc", {"7"}
        )
        if t.field == "visit"
    ] == ["other"]
    # a list of lots heads nothing
    listed = "Lot 04 : Peinture\nLot 05 : Sols\nUne visite des lieux est obligatoire.\n"
    assert [
        t.lot for t in read_terms([(1, listed)], "RC.pdf", "rc", {"7"}) if t.field == "visit"
    ] == [None]
    # one form of agreement per lot: another lot's is set apart, the joinery's ranks as any
    # piece, so the rules stay first for the rules' terms
    ae = "Le délai d'exécution est de 6 mois."
    (other,) = [
        t for t in read_terms([(1, ae)], "AE lot 02.pdf", "ae", {"5"}) if t.field == "duration"
    ]
    (mine,) = [
        t for t in read_terms([(1, ae)], "AE lot 05.pdf", "ae", {"5"}) if t.field == "duration"
    ]
    assert (other.lot, mine.lot) == ("other", None)
    form = "Date limite de remise des offres : 02/03/2026 à 12h00."
    rules = "Date limite de réception des offres : 15/01/2027 à 12h00."
    terms = read_folder(
        [("AE lot 05.pdf", "ae", b""), ("RC.pdf", "rc", b"")],
        lambda data, path: [(1, form if path.startswith("AE") else rules)],
        lots={"5"},
    )
    assert terms.fields["deadline"][0].document == "RC.pdf"


def test_qualification_codes_joined_by_and_or() -> None:
    text = "Les candidats justifieront des qualifications Qualibat 3511 et/ou 3521 ou équivalent."
    (codes,) = [t for t in read_terms([(1, text)], "RC.pdf", "rc") if t.field == "qualifications"]
    assert codes.text == "Qualibat 3511, 3521"


@pytest.mark.parametrize(
    ("text", "value"),
    [
        # the completion penalty after others in the same article
        (
            "En cas de retard dans la remise des DOE, une pénalité de 50 € par jour sera "
            "appliquée. En cas de non-transmission des renseignements relatifs à l'insertion, "
            "une pénalité de 100 € par jour. En cas de retard dans l'exécution des travaux, "
            "le titulaire subira une pénalité journalière de 250 € HT.",
            (250.0, None),
        ),
        # a floor is no rate
        (
            "Pénalités de retard : 1/3000 du montant du marché par jour de retard, avec un "
            "minimum de 150 € par jour.",
            (None, "1/3000"),
        ),
        # cents written with a point
        ("Par jour de retard, une pénalité de 300.00 € sera appliquée.", (300.0, None)),
        # the formula of the general terms
        (
            "Pénalités pour retard. Le titulaire encourt, sans mise en demeure préalable, une "
            "pénalité calculée par la formule P = V x R / 1000.",
            (None, "1/1000"),
        ),
    ],
)
def test_the_delay_penalty_is_the_one_for_finishing_late(
    text: str, value: tuple[float | None, str | None]
) -> None:
    (penalty,) = [t for t in read_terms([(1, text)], "CCAP.pdf", "ccap") if t.field == "penalty"]
    assert (penalty.amount, penalty.text) == value


def test_award_criteria_as_tables_and_lists_give_them() -> None:
    def criteria(*pages: str) -> list[tuple[int | None, str]]:
        found = read_terms(list(enumerate(pages, 1)), "RC.pdf", "rc")
        return [(t.page, t.text) for t in found if t.field == "criteria"]

    # the heading at a page's foot, the table at the next one's head
    assert criteria(
        "Article 7 - Critères de jugement des offres\nLes offres sont classées selon :",
        "Prix des prestations 60 %\nValeur technique 40 %\nArticle 8 - Variantes",
    ) == [(1, "Prix des prestations 60 %; Valeur technique 40 %")]
    # a price by another name, an environmental criterion
    assert criteria(
        "Critères d'attribution : coût global de l'offre : 50 % ; valeur technique : 40 % ; "
        "critère environnemental : 10 %."
    ) == [(1, "coût global de l'offre 50 %; valeur technique 40 %; critère environnemental 10 %")]
    # the unit only in the column's heading
    assert criteria(
        "Critères de jugement\nCritère | Pondération (%)\nPrix des prestations | 60\n"
        "Valeur technique | 40\nArticle 8"
    ) == [(1, "Prix des prestations 60 %; Valeur technique 40 %")]
    # a main criterion's parts are not the next criteria
    assert criteria(
        "Critères de jugement des offres :\n- Prix : 50 %\n- Valeur technique : 40 %, dont "
        "méthodologie : 20 % et moyens humains : 20 %\n- Performances environnementales : 10 %"
    ) == [(1, "Prix 50 %; Valeur technique 40 %; Performances environnementales 10 %")]
    # a table laid flat, each criterion's parts numbered under it
    assert criteria(
        "Critères de jugement des offres\nCritères Pondération 1-Prix des prestations 50.0 % "
        "2-Valeur technique 40.0 % 2.1-Méthodologie 15.0 % 2.2-Planning 15.0 % "
        "2.3-Moyens humains 10.0 %\n3-Performances environnementales 10.0 %"
    ) == [
        (
            1,
            "Prix des prestations 50.0 %; Valeur technique 40.0 %; "
            "Performances environnementales 10.0 %",
        )
    ]
    # the parts in points out of their criterion's weight in %
    assert criteria(
        "Critères d'attribution : valeur technique 60 % (méthodologie 30 points, moyens "
        "humains 30 points) ; prix 40 %."
    ) == [(1, "valeur technique 60 %; prix 40 %")]


@pytest.mark.parametrize(
    ("text", "codes"),
    [
        ("Il n'est pas prévu de prestations supplémentaires éventuelles.", [("none", None)]),
        ("Le marché est traité sans variante ni PSE.", [("none", None)]),
        # the variants' answer just before is not the options'
        ("Variantes : aucune.\nP.S.E. : le lot comporte une P.S.E. n°1 (stores).", [("yes", None)]),
        # a line of the contents says nothing
        ("Article 5 - Prestations supplémentaires éventuelles ........ 12", []),
        # a heading over each lot's options: the lines say whose they are
        # a heading over lines that say there are none
        (
            "Article 4 - Variantes et PSE\n4.1 Variantes\nNon.\n4.2 PSE exigées\nLe marché ne "
            "comporte pas de prestations supplémentaires éventuelles.",
            [("none", None)],
        ),
        # a line of the contents with its page, then the next line's number
        ("2.3 Variantes, tranches et PSE 4 2.4 Délais 5", []),
        # an opening sentence over options each for a lot named by its trade
        (
            "Le marché comporte des PSE.\n- PSE n° 01 : bardage - Concerne le lot : couverture\n"
            "- PSE n° 02 : faux plafonds - Concerne le lot : plâtrerie",
            [("yes", "other")],
        ),
        # another line's options named in passing
        ("Le cadre comporte une ligne : variante en remplacement de la PSE 3.", []),
        (
            "Article 5 - Prestations supplémentaires éventuelles\nLot 02 : PSE n°1 - ravalement.\n"
            "Lot 03 : PSE n°2 - peinture des façades.",
            [("yes", "other")],
        ),
    ],
)
def test_optional_extras_in_the_ways_they_are_said(
    text: str, codes: list[tuple[str, str | None]]
) -> None:
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, text)], lots={"5"})
    assert [(t.code, t.lot) for t in terms.fields.get("options", [])] == codes


@pytest.mark.parametrize(
    ("text", "duration", "preparation"),
    [
        # figures in words, a figure in brackets
        ("Le délai d'exécution est de trois (3) mois.", (3, "months"), None),
        ("La période de préparation est d'un mois.", None, (1, "months")),
        ("La durée de préparation est de quinze (15) jours calendaires.", None, (15, "days")),
        # the preparation said after its figure, in the works' period
        ("Délai d'exécution : 6 mois dont 1 mois de préparation.", (6, "months"), (1, "months")),
        # what the period holds or leaves out says nothing of whose its figure is
        ("Délai d'exécution (période de préparation exclue) : 6 mois.", (6, "months"), None),
        ("Délai d'exécution hors DOE : 7 mois.", (7, "months"), None),
        # a threshold or bad weather is not the period, the next one may be
        (
            "Lorsque le délai d'exécution excède 3 mois, les prix sont révisables. Le délai "
            "d'exécution est de 9 mois.",
            (9, "months"),
            None,
        ),
        ("Le délai d'exécution est prolongé au-delà de 5 jours d'intempéries.", None, None),
        # other names of the works' period
        ("Les délais d'exécution des travaux sont de 10 mois.", (10, "months"), None),
        ("Durée prévisionnelle des travaux : 12 mois.", (12, "months"), None),
        ("Le délai global prévu pour l'exécution est de 8 mois.", (8, "months"), None),
        ("Délai global maximum : 14 mois.", (14, "months"), None),
        ("Les travaux se dérouleront sur une période de 11 mois.", (11, "months"), None),
    ],
)
def test_the_works_and_preparation_periods_in_the_ways_they_are_said(
    text: str, duration: tuple[int, str] | None, preparation: tuple[int, str] | None
) -> None:
    terms = read_terms([(1, text)], "CCAP.pdf", "ccap")
    for name, want in (("duration", duration), ("preparation", preparation)):
        found = [(t.amount, t.unit) for t in terms if t.field == name]
        assert found[:1] == ([want] if want else []), (name, found)


def test_what_is_not_a_period_or_a_weight() -> None:
    def first(text: str, name: str) -> float | str | None:
        found = [t for t in read_terms([(1, text)], "CCAP.pdf", "ccap") if t.field == name]
        return (found[0].amount or found[0].text) if found else None

    assert first("Le délai global de paiement est de 30 jours.", "duration") is None
    assert first("Les offres restent valables cent vingt (120) jours.", "validity") == 120
    assert (
        first(
            "La période de préparation débute à l'ordre de service, dans un délai de quinze jours.",
            "preparation",
        )
        is None
    )
    # a mark's scale is not a weight
    criteria = first(
        "Critères de jugement : l'offre est notée sur 100 points. Prix : 60 points ; valeur "
        "technique : 40 points.",
        "criteria",
    )
    assert criteria == "Prix 60 pts; valeur technique 40 pts"
    noted = first(
        "Critères de jugement : le prix noté sur 60 points, la valeur technique notée sur 40 "
        "points.",
        "criteria",
    )
    assert noted == "prix 60 pts; valeur technique 40 pts"
    assert first("Délai de paiement : délai global maximum de 30 jours.", "duration") is None
    assert (
        first(
            "L'assurance couvre pendant toute la durée d'exécution du marché un délai de 10 jours.",
            "duration",
        )
        is None
    )


def test_a_preparation_said_left_out_and_a_penalty_under_its_heading() -> None:
    ae = "Le délai d'exécution est de 8 mois, période de préparation exclue."
    assert not [t for t in read_terms([(1, ae)], "AE.pdf", "ae") if t.field == "preparation"]
    ccap = (
        "Retard dans l'exécution des travaux. Par dérogation à l'article 20.1 du CCAG. "
        "La pénalité journalière est fixée à 1/300e du montant du marché."
    )
    (penalty,) = [t for t in read_terms([(1, ccap)], "CCAP.pdf", "ccap") if t.field == "penalty"]
    assert penalty.text == "1/300"
    floor = "Pénalités : 1,00/3000 du montant par jour de retard, avec un minimum de 100 €."
    (penalty,) = [t for t in read_terms([(1, floor)], "CCAP.pdf", "ccap") if t.field == "penalty"]
    assert penalty.text == "1/3000"


@pytest.mark.parametrize(
    ("text", "place"),
    [
        (
            "ARTICLE 2 - LIEU D'EXECUTION\nLieu d'exécution : Résidence des Acacias, 4 allée des "
            "Pins, 54500 Vandœuvre-lès-Nancy.\nARTICLE 3 - DUREE",
            "Résidence des Acacias, 4 allée des Pins, 54500 Vandœuvre-lès-Nancy",
        ),
        (
            "1.3 Lieu(x) d'exécution\nGroupe scolaire du Centre\nCommune de Bellevue\n"
            "1.4 Durée du marché\nLe marché est conclu pour 10 mois.",
            "Groupe scolaire du Centre Commune de Bellevue",
        ),
        (
            "Le lieu d'exécution des travaux est situé à Thionville (57100).",
            "Thionville (57100)",
        ),
        (
            "Adresse du chantier : 12 rue de la Gare 88000 Épinal Code NUTS FRF34",
            "12 rue de la Gare 88000 Épinal",
        ),
        (
            "Lieu d'exécution: 12, rue Haute - 57000 Metz Le délai d'exécution est de 6 mois.",
            "12, rue Haute - 57000 Metz",
        ),
        ("Les pénalités sont appliquées sur le lieu d'exécution.", None),
        ("Lieu d'exécution : voir article 3 du CCAP.", None),
        (
            "Lieu d'exécution : Les travaux se dérouleront au 4 rue des Lilas, 57 000 Metz.",
            "4 rue des Lilas, 57 000 Metz",
        ),
        (
            "Objet et lieu d'exécution : Réhabilitation de 24 logements collectifs avec "
            "remplacement des menuiseries, sis 12 avenue des Tilleuls, 54000 Nancy.",
            "12 avenue des Tilleuls, 54000 Nancy",
        ),
        (
            "Lieu d'exécution avec adresse : 3 place du Marché, Épinal (88000)\nDurée : 6 mois",
            "3 place du Marché, Épinal (88000)",
        ),
        # no line for it: the object's sentence says where, with the town
        (
            "Le présent marché porte sur le remplacement des menuiseries du groupe scolaire "
            "situé 2 rue de l'École, 54000 Nancy.",
            "2 rue de l'École, 54000 Nancy",
        ),
        ("Les travaux sont situés en zone urbaine dense.", None),
        # a town found further on, past the next heading, is not this place's
        (
            "Lieu d'exécution : Groupe scolaire des Tilleuls, bâtiment B\nARTICLE 3 - ACHETEUR\n"
            "Mairie, 1 place de la République, 54000 Nancy",
            "Groupe scolaire des Tilleuls, bâtiment B",
        ),
        (
            "Rendez-vous sur site : parvis de l'école, 8 rue des Écoles, 54600 Villers-lès-Nancy",
            "parvis de l'école, 8 rue des Écoles, 54600 Villers-lès-Nancy",
        ),
        ("La visite se fait sur rendez-vous. Les candidats contactent la mairie.", None),
        ("Le chantier est situé 2 rue de l'École, à proximité de la mairie.", None),
    ],
)
def test_where_the_works_are_is_read_where_a_line_gives_it(text: str, place: str | None) -> None:
    found = [t.text for t in read_terms([(1, text)], "RC.pdf", "rc") if t.field == "place"]
    assert found[:1] == ([place] if place else [])


def test_a_place_given_on_a_line_ranks_before_one_read_in_the_object() -> None:
    text = (
        "Le marché porte sur les menuiseries de l'école sise 1 rue Basse, 54000 Nancy.\n"
        "Lieu d'exécution : 3 rue Haute, 54000 Nancy."
    )
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, text)])
    assert [t.text for t in terms.fields["place"]] == [
        "3 rue Haute, 54000 Nancy",
        "1 rue Basse, 54000 Nancy",
    ]


@pytest.mark.parametrize(
    ("text", "code", "day"),
    [
        # a table cell, the next cell after it
        ("Visite du site Sans\nVariantes Non autorisées", "none", None),
        ("Visite du site Obligatoire\nVariantes Sans objet", "mandatory", None),
        # a heading, then the lines that answer
        (
            "ARTICLE 6 - VISITE DES LIEUX\nLes candidats devront obligatoirement visiter le "
            "site avant de remettre leur offre.\nARTICLE 7 - JUGEMENT DES OFFRES",
            "mandatory",
            None,
        ),
        (
            "Une visite du chantier est prévue. Cette visite est facultative. Elle se tiendra "
            "le 15 décembre à 9h.",
            "optional",
            "--12-15 09:00",
        ),
        (
            "Une visite des lieux, facultative, aura lieu le mardi 12/01 à 14h.",
            "optional",
            "--01-12 14:00",
        ),
        # a list of lots is not a date, nor the offers' date the visit's
        ("La visite des lieux est obligatoire pour les lots 01-02-04.", "mandatory", None),
        (
            "La visite du site est obligatoire. La remise des offres est fixée au 12/02/2027.",
            "mandatory",
            None,
        ),
        # a day to book by is not the visit's
        (
            "La visite des lieux est facultative, sur rendez-vous à prendre avant le 6 janvier "
            "2027 ; elle aura lieu le 8 janvier 2027 à 14h.",
            "optional",
            "2027-01-08 14:00",
        ),
        (
            "La visite du site est obligatoire. Pour cela, les candidats prennent rendez-vous "
            "avec le maître d'ouvrage afin d'établir leur offre au plus juste ; elle aura lieu le "
            "jeudi 7 janvier 2027 à 10 h 30.",
            "mandatory",
            "2027-01-07 10:30",
        ),
    ],
)
def test_the_site_visit_in_the_ways_it_is_said(text: str, code: str, day: str | None) -> None:
    visit = _one(read_terms([(1, text)], "RC.pdf", "rc"), "visit")
    assert (visit.code, visit.text) == (code, day)


def test_one_clause_can_give_each_lot_its_own_visit() -> None:
    for text in (
        "La visite des lieux est obligatoire pour les lots 1, 2 et 3 et facultative pour les "
        "autres lots.",
        "Pour les lots 1 et 2, la visite du site est obligatoire, pour les autres lots elle "
        "est facultative.",
    ):
        mine = {t.code: t.lot for t in read_terms([(1, text)], "RC.pdf", "rc", {"5"})}
        assert mine == {"mandatory": "other", "optional": "joinery"}, text
        theirs = {t.code: t.lot for t in read_terms([(1, text)], "RC.pdf", "rc", {"2"})}
        assert theirs == {"mandatory": "joinery", "optional": "other"}, text
    # other trades named in words, not by number
    text = (
        "La visite des lieux est obligatoire pour les lots gros œuvre et électricité et "
        "recommandée pour les autres lots."
    )
    mine = {t.code: t.lot for t in read_terms([(1, text)], "RC.pdf", "rc", {"5"})}
    assert mine == {"mandatory": "other", "optional": "joinery"}
    # … or in a sentence of their own, the joinery's in the next
    text = (
        "La visite des lieux est obligatoire pour les lots Gros-Œuvre, terrassement et VRD. "
        "Pour les autres lots, elle est recommandée."
    )
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, text)], lots={"5"})
    assert [(t.code, t.lot) for t in terms.fields["visit"]] == [
        ("optional", "joinery"),
        ("mandatory", "other"),
    ]
    text = text.replace("Gros-Œuvre, terrassement et VRD", "1 et 2")
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, text)], lots={"2"})
    assert [(t.code, t.lot) for t in terms.fields["visit"]] == [
        ("mandatory", "joinery"),
        ("optional", "other"),
    ]


def test_the_other_lots_of_a_visit_said_sentences_later_are_ours() -> None:
    text = (
        "Article 5 - Visite du site\n"
        "La visite du site est obligatoire pour les lots Maçonnerie et Voirie - Réseaux divers, "
        "afin que ces entreprises voient les existants. Pour ces deux lots, les visites ont "
        "lieu le 12 janvier 2027 à 10h. Les candidats à ces lots y participent. L'attestation "
        "signée lors de la visite sur site est jointe à l'offre pour chaque lot concerné. Les "
        "visites obligatoires se font sur rendez-vous auprès de la mairie. Pour les autres "
        "lots, vu la nature des travaux, la visite du site est facultative. Aucune attestation "
        "n'est demandée pour ces lots.\n"
        "Article 6 - Jugement des offres"
    )
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, text)], lots={"5"})
    # the attestation's sentence answers nothing: it does not borrow the next one's answer
    assert [(t.code, t.lot) for t in terms.fields["visit"]] == [
        ("optional", "joinery"),
        ("mandatory", "other"),
    ]
    numbered = text.replace("Maçonnerie et Voirie - Réseaux divers", "1 et 2")
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, numbered)], lots={"2"})
    first = terms.fields["visit"][0]
    assert (first.code, first.lot) == ("mandatory", "joinery")


def test_a_visit_day_takes_the_offers_year_and_its_dated_telling() -> None:
    text = (
        "Une visite des lieux est obligatoire.\n"
        "ARTICLE 8 - VISITE\nVisite du chantier : obligatoire, le 15 décembre à 10h.\n"
        "Date limite de réception des offres : 08/01/2027 à 12h00."
    )
    terms = read_folder([("RC.pdf", "rc", b"")], lambda data, path: [(1, text)])
    visit = terms.fields["visit"]
    assert [(t.code, t.text) for t in visit] == [("mandatory", "2026-12-15 10:00")]


@pytest.mark.parametrize(
    ("text", "field", "want"),
    [
        # a period set apart from the CCAG's default
        (
            "La période de préparation est de 1 mois (article 28.1 du CCAG). Par dérogation, "
            "la période de préparation est ramenée à 3 semaines.",
            "preparation",
            (3, "weeks"),
        ),
        (
            "Le délai d'exécution est de 6 mois. Par dérogation à l'article 19 du CCAG, les "
            "pénalités sont dues après 5 jours.",
            "duration",
            (6, "months"),
        ),
        # what the period holds, a document's short name joined to it
        (
            "Délai d'exécution des travaux, réserves et DOE-DIUO inclus, fixé à 12 semaines.",
            "duration",
            (12, "weeks"),
        ),
    ],
)
def test_a_period_by_derogation_and_what_it_holds(
    text: str, field: str, want: tuple[int, str]
) -> None:
    found = [
        (t.amount, t.unit) for t in read_terms([(1, text)], "CCAP.pdf", "ccap") if t.field == field
    ]
    assert found[:1] == [want], found


@pytest.mark.parametrize(
    ("text", "want"),
    [
        # the unit only in the heading, parts numbered without a dash
        (
            "Critères de jugement :\nPour tous les lots\nCritères Pondération 1- Valeur de la "
            "note de méthode 60\n1.1 Organisation 30\n1.2 Moyens affectés 20\n1.3 Gestion des "
            "déchets 10\n2- Prix des prestations 40",
            "Valeur de la note de méthode 60 pts; Prix des prestations 40 pts",
        ),
        # a deadline in a part's name is not a criterion
        (
            "Critères de jugement :\nCritères Pondération\n1- Valeur technique 50 %\n1.1- Moyens "
            "humains 20 %\n1.2- Respect du délai de préparation et du planning 30 %\n"
            "2- Prix des prestations 40 %\n3- Performance en matière de protection de "
            "l'environnement 10 % 3.1- Tri des déchets 10 %",
            "Valeur technique 50 %; Prix des prestations 40 %; Performance en matière de "
            "protection de l'environnement 10 %",
        ),
        # the weight after the criterion's bullets
        (
            "Critères de jugement :\nCritères Pondération 1- Prix des prestations 60 % "
            "2- Valeur technique 30 % 2.1- Méthode 30 %\n3- Démarche environnementale : "
            "appréciée sur\n- le tri sur chantier\n- les emballages ; 10 %",
            "Prix des prestations 60 %; Valeur technique 30 %; Démarche environnementale 10 %",
        ),
    ],
)
def test_numbered_criteria_laid_flat(text: str, want: str) -> None:
    found = [t.text for t in read_terms([(1, text)], "RC.pdf", "rc") if t.field == "criteria"]
    assert found[:1] == [want], found


def test_a_period_in_its_list_and_a_penalty_said_of_documents() -> None:
    def first(text: str, field: str) -> tuple[Any, ...] | None:
        found = [t for t in read_terms([(1, text)], "CCAP.pdf", "ccap") if t.field == field]
        return (found[0].amount or found[0].text, found[0].unit) if found else None

    lead = (
        "Le marché prend effet à compter de la notification de l'ordre de service de démarrage "
        "de la période de préparation, et pour une période de 14 mois sur l'ensemble de "
        "l'opération et comprenant :\n- une durée de préparation de 2 mois ;\n- l'exécution "
        "des travaux sur une période de 12 mois."
    )
    assert first(lead, "duration") == (14, "months")
    assert first(lead, "preparation") == (2, "months")
    dates = (
        "Le délai global prévu pour l'exécution de l'ensemble des travaux est de :\nPour la "
        "tranche ferme :\n- date de début (notification du marché) : 2 mars 2026 - date de "
        "fin : 30 novembre 2026 soit 39 semaines (y compris la période de préparation)."
    )
    assert first(dates, "duration") == (39, "weeks")
    documents = (
        "Pénalités pendant la période de préparation\nEn cas de retard dans la remise des "
        "documents d'exécution, une pénalité est appliquée. Le montant de cette pénalité est "
        "fixé à 200 € par jour calendaire de retard."
    )
    assert first(documents, "penalty") is None
    overall = (
        "b. Retard sur délai global d'exécution, pénalité par jour calendaire : 400 € par jour."
    )
    assert first(overall, "penalty") == (400, "€ per day")


def test_the_contract_term_and_a_penalty_near_subcontracting() -> None:
    def first(text: str, field: str) -> tuple[Any, ...] | None:
        found = [t for t in read_terms([(1, text)], "CCAP.pdf", "ccap") if t.field == field]
        return (found[0].amount or found[0].text, found[0].unit) if found else None

    term = "Durée du marché. Le marché est conclu pour une période de 16 mois à compter de sa notification."
    assert first(term, "duration") is None
    penalty = (
        "Le titulaire peut sous-traiter une partie des prestations dans les conditions du CCAG. "
        "En cas de dépassement, le titulaire encourt la pénalité suivante (calendaire par jour "
        "de retard), égale à : 250 € HT."
    )
    assert first(penalty, "penalty") == (250, "€ per day")


def test_a_daily_penalty_set_lot_by_lot_in_a_table() -> None:
    def penalties(text: str) -> list[tuple[float | None, str | None]]:
        found = gather(read_terms([(1, text)], "CCAP.pdf", "ccap", {"5"}))
        return [(t.amount, t.lot) for t in found.get("penalty", [])]

    rows = (
        "En cas de retard, le titulaire subit une pénalité journalière fixée comme suit :\n"
        "Lot(s) | Désignation | Montant de la pénalité journalière\n"
        "Lot 01 - Gros œuvre | 300,00\nLot 02 - Charpente | 200,00\n"
        "Lot 05 - Menuiseries extérieures | 150,00\nLot 06 - Plâtrerie | 100,00"
    )
    assert penalties(rows)[0] == (150.0, "joinery")
    columns = (
        "Retard dans les délais partiels d'exécution, par jour calendaire, pénalité "
        "Lot n° 03 Lot n° 04 Lot n° 05 100 € 100 € 100 €\n"
        "Retard sur le délai global d'exécution des travaux, par jour calendaire, pénalité "
        "Lot n° 01 Lot n° 02 Lot n° 03 Lot n° 04 Lot n° 05 Lot n° 06 1 000 800 700 650 500 "
        "400"
    )
    assert penalties(columns)[0] == (500.0, "joinery")
    # with no joinery lot known, no lot's row is taken
    assert not [
        t for t in read_terms([(1, rows)], "CCAP.pdf", "ccap") if t.field == "penalty" and t.lot
    ]
