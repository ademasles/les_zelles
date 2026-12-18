"""A tender from its whole folder: files unpacked, sorted by kind, the joinery lot picked.

Every name and text here is made up; the patterns follow how consultation files are
usually named (surveyed on the public training tenders, names only)."""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_dpgf import DPGF
from tests.test_tender_files import CCTP, _client
from zeal.ingest.dce import (
    DceError,
    DceFile,
    Kind,
    Limits,
    joinery_lots,
    kind_of_name,
    lot_numbers,
    lots_listed,
    lots_of,
    newer_issues,
    rules_pages,
    sort,
    unpack,
)


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("01_RC.pdf", Kind.RC),
        ("02 - CCAP.pdf", Kind.CCAP),
        ("Pieces administratives/AE lot 4.pdf", Kind.AE),
        ("CCTP_LOT_04_Menuiseries_exterieures.pdf", Kind.CCTP),
        ("Lot 4 - DPGF.xlsx", Kind.DPGF),
        ("04 BPU.xlsx", Kind.DPGF),
        ("PLN-A-101 Facades.pdf", Kind.PLAN),
        ("Pieces graphiques/A-PRO-101-IND B.pdf", Kind.PLAN),
        ("plans/x.dwg", Kind.PLAN),
        ("Diagnostics/Rapport repérage amiante avant travaux.pdf", Kind.ASBESTOS),
        ("CREP plomb.pdf", Kind.LEAD),
        ("Etude thermique RE2020.pdf", Kind.THERMAL),
        ("Notice acoustique.pdf", Kind.ACOUSTIC),
        ("PGC.pdf", Kind.SAFETY),
        ("Planning previsionnel.pdf", Kind.SCHEDULE),
        ("DC1.docx", Kind.FORM),
        ("Cadre de mémoire technique.docx", Kind.FORM),
        ("photos/IMG_0001.HEIC", Kind.PHOTO),
        ("rapport.pdf", Kind.OTHER),
        ("Lot 4 CDPGF.xlsx", Kind.DPGF),
        ("DPG lot 4.pdf", Kind.DPGF),
        ("Cadres quantitatifs/Lot 4.pdf", Kind.DPGF),
        ("CCTP + DPGF/Lot 4 Menuiseries.xlsx", Kind.DPGF),
        ("ActeEngagementLot4.pdf", Kind.AE),
        ("ReglementConsultation.pdf", Kind.RC),
        ("Descriptif lot 4.pdf", Kind.CCTP),
        ("CCTP/Nomenclature menuiseries.pdf", Kind.PLAN),
    ],
)
def test_a_file_s_kind_comes_from_its_name_or_its_folder(path: str, kind: Kind) -> None:
    assert kind_of_name(path)[0] is kind


def test_the_joinery_lot_is_told_by_its_number_and_name_not_interior_joinery() -> None:
    assert kind_of_name("05-CCTP menuiseries.pdf")[1:] == (True, "5")
    assert kind_of_name("LOT 05 MENUISERIES/DPGF.xlsx")[1:] == (True, "5")
    assert kind_of_name("Lot 08 Menuiseries intérieures/CCTP.pdf")[1] is False
    assert kind_of_name("CCTP Lot 03 Gros oeuvre.pdf")[1:] == (False, "3")
    for short in ("CCTP Men_Ext.pdf", "DPGF Menui-Ext alu.xlsx", "CCTP MenuiseriesExt.pdf"):
        assert kind_of_name(short)[1] is True, short
    assert kind_of_name("CCAP lots 01 a 04.pdf")[2] == "1,2,3,4"
    assert kind_of_name("CCTP lot 2 et 4 a 6.pdf")[2] == "2,4,5,6"


def test_one_spec_for_every_lot_is_kept_beside_another_lot_s_named_files() -> None:
    dce = sort(
        unpack(
            [
                ("CCTP tous corps d'etat.pdf", b"%PDF-1"),
                ("CCTP Lot 02 Gros oeuvre.pdf", b"%PDF-2"),
                ("DPGF Lot 05 Menuiseries.xlsx", b"PK-5"),
                ("DPGF Lots 01 a 06.xlsx", b"PK-all"),
            ]
        )
    )
    kinds = {f.path: f.kind for f in dce.files}
    assert kinds["CCTP Lot 02 Gros oeuvre.pdf"] is Kind.CCTP_OTHER
    assert kinds["DPGF Lots 01 a 06.xlsx"] is Kind.DPGF  # it holds the joinery lot too
    assert dce.cctp is not None and dce.cctp.path == "CCTP tous corps d'etat.pdf"
    assert dce.dpgf is not None and dce.dpgf.path == "DPGF Lot 05 Menuiseries.xlsx"


def test_a_piece_given_twice_counts_once_and_a_later_issue_wins() -> None:
    same = sort(unpack([("a/CCTP lot 5.pdf", b"%PDF-x"), ("b/CCTP lot 5.pdf", b"%PDF-x")]))
    assert same.cctp is not None
    later = sort(
        unpack([("CCTP lot 5.pdf", b"%PDF-1"), ("CCTP lot 5 modificatif ind B.pdf", b"%PDF-2")])
    )
    assert later.cctp is not None and "modificatif" in later.cctp.path


def test_a_zip_with_zips_inside_is_unpacked_and_its_names_kept() -> None:
    inner = _zip({"Plans/RDC.pdf": b"%PDF plan"})
    outer = _zip(
        {
            "DCE/01 RC.pdf": b"%PDF rc",
            "DCE/Lot 05/CCTP Lot 05 Menuiseries exterieures.md": CCTP.encode(),
            "DCE/graphiques.zip": inner,
            "DCE/__MACOSX/._x": b"junk",
            "DCE/Thumbs.db": b"junk",
        }
    )
    dce = sort(unpack([("dce.zip", outer)]))
    paths = {f.path: f.kind for f in dce.files}
    assert paths == {
        "01 RC.pdf": Kind.RC,
        "Lot 05/CCTP Lot 05 Menuiseries exterieures.md": Kind.CCTP,
        "graphiques/Plans/RDC.pdf": Kind.PLAN,
    }
    assert dce.cctp is not None and dce.cctp.lot == "5"


def test_an_old_windows_zip_s_names_read_right(monkeypatch: pytest.MonkeyPatch) -> None:
    name = "Réglement de consultation.pdf"
    # an archiver that writes UTF-8 names without saying so, as old Windows tools did
    monkeypatch.setattr(
        zipfile.ZipInfo, "_encodeFilenameFlags", lambda self: (name.encode(), self.flag_bits)
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(zipfile.ZipInfo(name), b"%PDF")
    monkeypatch.undo()
    (file,) = unpack([("a.zip", buffer.getvalue())]).files
    assert file.path == name


def test_paths_from_an_archive_cannot_leave_the_folder() -> None:
    dce = unpack([("a.zip", _zip({"../../etc/passwd": b"x", "C:/Windows/x.pdf": b"y"}))])
    assert sorted(f.path for f in dce.files) == ["Windows/x.pdf", "etc/passwd"]


def test_bombs_floods_and_deep_nesting_are_refused() -> None:
    bomb = _zip({"big.txt": b"0" * 5_000_000})
    with pytest.raises(DceError, match="unpacks too far"):
        unpack([("b.zip", bomb)])
    with pytest.raises(DceError, match="more than 3 files"):
        unpack([(f"{n}.pdf", b"x") for n in range(4)], Limits(files=3))
    nested = b"x"
    for depth in range(5):
        nested = _zip({f"{depth}.zip" if depth else "x.pdf": nested})
    with pytest.raises(DceError, match="nested"):
        unpack([("n.zip", nested)])


def test_several_lots_specs_keep_the_joinery_one_and_set_the_others_apart() -> None:
    dce = sort(
        unpack(
            [
                ("CCTP Lot 02 Gros oeuvre.pdf", b"%PDF"),
                ("CCTP Lot 05 Menuiseries exterieures.pdf", b"%PDF"),
                ("CCTP Lot 05 Menuiseries exterieures.docx", b"PK"),
                ("DPGF Lot 02.xlsx", b"PK"),
                ("DPGF Lot 05.xlsx", b"PK"),
            ]
        )
    )
    kinds = {f.path: f.kind for f in dce.files}
    assert kinds["CCTP Lot 02 Gros oeuvre.pdf"] is Kind.CCTP_OTHER
    assert kinds["DPGF Lot 02.xlsx"] is Kind.DPGF_OTHER
    # the same piece as PDF and Word counts once: the PDF, which has pages
    assert dce.cctp is not None and dce.cctp.path.endswith("exterieures.pdf")
    assert dce.dpgf is not None and dce.dpgf.path == "DPGF Lot 05.xlsx"


def test_a_lot_split_in_sub_lots_keeps_the_joinery_one_apart_from_its_siblings() -> None:
    dce = sort(
        unpack(
            [
                ("Lot 2B Menuiseries exterieures/CCTP lot 2B.pdf", b"%PDF b"),
                ("Lot 2B Menuiseries exterieures/DPGF lot 2B.xls", b"xls b"),
                ("Lot 2C/BPU lot 2C.xls", b"xls c"),
                ("Lot 2D/BPU lot 2D.xls", b"xls d"),
                ("DPGF lot 2.xls", b"xls 2"),
            ]
        )
    )
    kinds = {f.path: (f.kind, f.lot) for f in dce.files}
    assert kinds["Lot 2C/BPU lot 2C.xls"] == (Kind.DPGF_OTHER, "2C")
    assert kinds["Lot 2D/BPU lot 2D.xls"] == (Kind.DPGF_OTHER, "2D")
    # the lot without a letter holds its sub-lots: it stays a candidate
    assert kinds["DPGF lot 2.xls"] == (Kind.DPGF, "2")
    assert dce.dpgf is not None and dce.dpgf.path.endswith("DPGF lot 2B.xls")
    # the rules give lot numbers: a sub-lot is in its lot
    assert lots_of("2B") == {"2"}


def test_lots_in_a_row_then_a_range_are_all_read() -> None:
    assert lot_numbers("00 01 03 a 18") == ",".join(str(n) for n in [0, 1, *range(3, 19)])
    assert lot_numbers("2 et 4 a 6") == "2,4,5,6"
    assert kind_of_name("CCTP lots 00-01-03 à 18.pdf")[2] == lot_numbers("0 1 3 a 18")
    assert kind_of_name("DPGF lot 5 a l'entreprise.xls")[2] == "5"


def test_a_file_its_name_does_not_place_is_read_on_its_first_page() -> None:
    dce = unpack([("piece 7.pdf", b"%PDF"), ("photo.pdf", b"%PDF")])
    words = {"piece 7.pdf": "Cahier des clauses techniques particulières\nLot 05 menuiseries"}
    sort(dce, lambda f: words.get(f.path, ""))
    first = dce.files[0]
    assert (first.kind, first.by, first.lot, first.joinery) == (Kind.CCTP, "first page", "5", True)
    assert dce.files[1].by == "none"
    assert isinstance(first, DceFile)


def test_the_covers_tell_the_joinery_spec_when_the_names_do_not() -> None:
    covers = {
        "CCTP/Lot A.pdf": "Cahier des clauses techniques particulieres\nGros oeuvre",
        "CCTP/Lot B.pdf": "Cahier des clauses techniques particulieres\nMenuiseries exterieures",
        "CCTP + DPGF/Piece 1.pdf": "Cahier des clauses techniques particulieres\nTous lots",
        "CCTP + DPGF/Piece 2.pdf": "Decomposition du prix global et forfaitaire",
    }
    several = sort(
        unpack([(p, b"%PDF" + p.encode()) for p in list(covers)[:2]]),
        lambda f: covers[next(p for p in covers if p.endswith(f.path))],
    )
    assert several.cctp is not None and several.cctp.path == "Lot B.pdf"
    # none named: the piece in the "CCTP + DPGF" folder whose cover is a spec
    none = sort(
        unpack([(p, b"%PDF" + p.encode()) for p in list(covers)[2:]]),
        lambda f: covers[next(p for p in covers if p.endswith(f.path))],
    )
    assert none.cctp is not None and none.cctp.path == "Piece 1.pdf"
    assert none.cctp.by == "first page"


RULES = """ARTICLE 1.3 - Allotissement
Les travaux sont répartis en lots :
Lot n°01 : Gros oeuvre - Démolitions
Lot n°02 : Charpente couverture
LOT 03 – MENUISERIES EXTERIEURES PVC
Lot 04 : Menuiseries intérieures bois
Lot 05 : Occultations
Les lots 1 à 5 seront traités par marchés séparés.
"""


def test_the_rules_list_of_lots_gives_the_joinery_lot() -> None:
    assert lots_listed(RULES)[2] == ("3", "MENUISERIES EXTERIEURES PVC")
    # the window lot before the shutters, interior joinery never
    assert joinery_lots(RULES) == ("3", "MENUISERIES EXTERIEURES PVC")
    table = "\n".join(
        [
            "N° Désignation du lot",
            "01 Désamiantage",
            "02 Plâtrerie .......... 4",
            "03 Menuiseries extérieures aluminium",
            "04 Peinture",
            "Les offres sont valables 120 jours.",
        ]
    )
    assert joinery_lots(table) == ("3", "Menuiseries extérieures aluminium")
    # a range, a duration, a count: no list of lots
    assert joinery_lots("Lots 1 à 5 : voir le CCAP\n12 fenêtres seront posées\n") is None
    assert joinery_lots("Lot unique : menuiseries extérieures") is None


def test_the_rules_lot_picks_the_spec_and_prices_the_names_do_not_tell() -> None:
    files = [
        ("01 RC.md", RULES.encode()),
        ("CCTP lot 01.pdf", b"%PDF 1"),
        ("CCTP lot 03.pdf", b"%PDF 3"),
        ("CCTP lot 05 Occultations.pdf", b"%PDF 5"),
        ("DPGF lot 03.xlsx", b"PK 3"),
        ("DPGF lot 05.xlsx", b"PK 5"),
    ]
    dce = sort(unpack(files), None, rules_pages)
    assert dce.lot is not None
    assert (dce.lot.numbers, dce.lot.path) == ("3", "01 RC.md")
    assert dce.cctp is not None and dce.cctp.path == "CCTP lot 03.pdf"
    assert dce.dpgf is not None and dce.dpgf.path == "DPGF lot 03.xlsx"
    kinds = {f.path: f.kind for f in dce.files}
    # the shutters lot names joinery, but the rules say the firm's lot is the third
    assert kinds["CCTP lot 05 Occultations.pdf"] is Kind.CCTP_OTHER
    assert kinds["DPGF lot 05.xlsx"] is Kind.DPGF_OTHER
    # the only spec is another lot's: none is taken for the joinery
    alone = sort(unpack([files[0], files[1]]), None, rules_pages)
    assert alone.cctp is None and alone.files[1].kind is Kind.CCTP_OTHER
    # without the rules, the only name that says joinery is the shutters' spec
    guessed = sort(unpack(files[1:4])).cctp
    assert guessed is not None and guessed.path == "CCTP lot 05 Occultations.pdf"


def test_a_cover_with_the_rules_lot_number_is_the_joinery_spec() -> None:
    covers = {
        "Pieces/CCTP A.pdf": "Cahier des clauses techniques particulieres\nLot 01",
        "Pieces/CCTP B.pdf": "Cahier des clauses techniques particulieres\nLot 03",
    }
    dce = sort(
        unpack([("RC.md", RULES.encode())] + [(p, b"%PDF" + p.encode()) for p in covers]),
        lambda f: covers.get("Pieces/" + f.path.rsplit("/", 1)[-1], ""),
        rules_pages,
    )
    assert dce.cctp is not None and dce.cctp.path.endswith("CCTP B.pdf")


def _wait(client: TestClient, job: str) -> None:
    for _ in range(100):
        if client.get(f"/api/v1/jobs/{job}").json()["status"] == "done":
            return
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_a_tender_comes_from_its_folder_with_its_dpgf_and_its_other_files(
    tmp_path: Path,
) -> None:
    folder = _zip(
        {
            "Consultation/01 RC.pdf": b"%PDF-1.4 rc",
            "Consultation/Lot 02/CCTP Lot 02 Menuiseries exterieures.md": CCTP.encode(),
            "Consultation/Lot 02/DPGF Lot 02 Menuiseries exterieures.xlsx": DPGF,
            "Consultation/Lot 03/CCTP Lot 03 Peinture.md": b"# Lot 03 Peinture\n\nPeinture.\n",
            "Consultation/Diagnostics/Reperage amiante.pdf": b"%PDF-1.4 amiante",
        }
    )
    with _client(tmp_path) as client:
        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        assert sent.status_code == 202, sent.text
        body = sent.json()
        assert body["cctp"] == "Lot 02/CCTP Lot 02 Menuiseries exterieures.md"
        assert body["dpgf"] == "Lot 02/DPGF Lot 02 Menuiseries exterieures.xlsx"
        _wait(client, body["job_id"])
        doc = body["document_id"]
        files = client.get(f"/api/v1/documents/{doc}/files").json()
        kinds = [f["kind"] for f in files]
        assert kinds[:2] == ["cctp", "dpgf"]
        assert sorted(kinds[2:]) == ["asbestos", "cctp_other", "rc"]
        assert client.get(f"/api/v1/documents/{doc}/recap").json()["recap"]["has_dpgf"] is True
        asbestos = next(f for f in files if f["kind"] == "asbestos")
        got = client.get(asbestos["url"])
        assert got.status_code == 200 and got.content == b"%PDF-1.4 amiante"


def test_a_folder_sent_file_by_file_with_two_specs_and_no_joinery_lot_asks_which(
    tmp_path: Path,
) -> None:
    files = [
        ("files", ("DCE/CCTP Lot 02.md", CCTP.encode())),
        ("files", ("DCE/CCTP Lot 03.md", b"# Lot 03\n\nPeinture.\n")),
    ]
    with _client(tmp_path) as client:
        asked = client.post("/api/v1/tenders", files=files)
        assert asked.status_code == 422
        assert sorted(asked.json()["detail"]["cctps"]) == ["CCTP Lot 02.md", "CCTP Lot 03.md"]
        picked = client.post("/api/v1/tenders?cctp=CCTP%20Lot%2002.md", files=files)
        assert picked.status_code == 202 and picked.json()["cctp"] == "CCTP Lot 02.md"
        none = client.post("/api/v1/tenders", files=[("files", ("plan.pdf", b"%PDF"))])
        assert none.status_code == 422 and "no CCTP" in none.json()["detail"]["message"]


def test_a_folder_with_no_file_named_cctp_offers_its_written_pieces(tmp_path: Path) -> None:
    files = [
        ("files", ("DCE/Piece 3.md", CCTP.encode())),
        ("files", ("DCE/01 RC.md", b"# Reglement\n\nRemise des offres.\n")),
        ("files", ("DCE/Plans/RDC.pdf", b"%PDF-1.4 plan")),
    ]
    with _client(tmp_path) as client:
        asked = client.post("/api/v1/tenders", files=files)
        assert asked.status_code == 422
        detail = asked.json()["detail"]
        assert "pick the file" in detail["message"]
        assert detail["cctps"] == ["Piece 3.md", "01 RC.md"]  # unsorted first, no plans
        picked = client.post("/api/v1/tenders?cctp=Piece%203.md", files=files)
        assert picked.status_code == 202 and picked.json()["cctp"] == "Piece 3.md"


def test_a_folder_s_rules_lot_picks_its_spec_and_shows_with_its_terms(tmp_path: Path) -> None:
    folder = _zip(
        {
            "DCE/01 RC.md": RULES.encode(),
            "DCE/CCTP lot 01.md": b"# CCTP\n\nGros oeuvre.\n",
            "DCE/CCTP lot 03.md": CCTP.encode(),
        }
    )
    with _client(tmp_path) as client:
        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        assert sent.status_code == 202, sent.text
        doc = sent.json()["document_id"]
        _wait(client, sent.json()["job_id"])
        files = client.get(f"/api/v1/documents/{doc}/files").json()
        assert files[0]["filename"] == "CCTP lot 03.md"
        lot = client.get(f"/api/v1/documents/{doc}/terms").json()["lot"]
        assert lot == {
            "numbers": "3",
            "title": "MENUISERIES EXTERIEURES PVC",
            "path": "01 RC.md",
            "page": None,
        }


def test_a_lot_that_only_mentions_joinery_as_a_material_is_not_the_windows_lot() -> None:
    contract = "\n".join(
        [
            "Lot 04 : Porte automatique en menuiserie aluminium",
            "Lot 06 : Menuiseries extérieures",
            "Lot 07 : Peinture",
        ]
    )
    assert joinery_lots(contract) == ("6", "Menuiseries extérieures")


def test_files_named_for_the_windows_lot_outweigh_a_lot_read_outside_the_rules() -> None:
    contract = "Lot 04 : Menuiseries extérieures\nLot 06 : Peinture\nLot 08 : Sols\n"
    files = [
        ("CCAP.md", contract.encode()),
        ("CCTP lot 04.pdf", b"%PDF 4"),
        ("CCTP lot 06 Menuiseries exterieures.pdf", b"%PDF 6"),
        ("DPGF lot 06 Menuiseries exterieures.xlsx", b"PK 6"),
    ]
    dce = sort(unpack(files), None, rules_pages)
    # the contract's numbering disagrees with the files' names: the names win
    assert dce.lot is None
    assert dce.cctp is not None and dce.cctp.path == "CCTP lot 06 Menuiseries exterieures.pdf"
    assert dce.dpgf is not None and dce.dpgf.path.startswith("DPGF lot 06")
    # the consultation rules are the estimator's reference: kept, the choice left open
    ruled = sort(unpack([("RC.md", contract.encode()), *files[1:]]), None, rules_pages)
    assert ruled.lot is not None and ruled.lot.numbers == "4"
    assert {f.path: f.kind for f in ruled.files}[files[2][0]] is Kind.CCTP


@pytest.mark.parametrize(
    ("paths", "earlier"),
    [
        # a version number, even V1 against no number at all
        (["RC.pdf", "RC_V1.pdf"], {"RC.pdf": "RC_V1.pdf"}),
        (["RC_V1.pdf", "RC_V2.pdf", "RC_V2.docx"], {"RC_V1.pdf": "RC_V2.pdf"}),
        # an update dated in its name, a "Modif" folder, an indice
        (["01 RC.pdf", "RC_vMAJ1205.pdf"], {"01 RC.pdf": "RC_vMAJ1205.pdf"}),
        (["RC.pdf", "Modif Lot 5/RC.pdf"], {"RC.pdf": "Modif Lot 5/RC.pdf"}),
        (["CCTP ind A.pdf", "CCTP ind B.pdf"], {"CCTP ind A.pdf": "CCTP ind B.pdf"}),
        # one piece per lot is no reissue, modified or not
        (["RC lot 5.pdf", "RC lot 6.pdf"], {}),
        (["RC lot 5 modif.pdf", "RC lot 6.pdf"], {}),
        # two pieces the names cannot order
        (["Annexe RC.pdf", "RC.pdf"], {}),
    ],
)
def test_a_piece_given_again_is_told_by_its_name(paths: list[str], earlier: dict[str, str]) -> None:
    kind = "cctp" if paths[0].startswith("CCTP") else "rc"
    assert newer_issues((p, kind) for p in paths) == earlier


def test_the_latest_rules_give_the_lot_and_an_earlier_spec_is_left_aside() -> None:
    first = RULES.replace("LOT 03", "LOT 07")
    dce = sort(
        unpack(
            [
                ("RC.md", first.encode()),
                ("RC_V2.md", RULES.encode()),
                ("CCTP lot 03 indice A.pdf", b"%PDF a"),
                ("CCTP lot 03 indice B.pdf", b"%PDF b"),
            ]
        ),
        None,
        rules_pages,
    )
    assert dce.lot is not None and (dce.lot.numbers, dce.lot.path) == ("3", "RC_V2.md")
    assert dce.cctp is not None and dce.cctp.path == "CCTP lot 03 indice B.pdf"
    assert [f.path for f in dce.files if f.earlier] == ["RC.md", "CCTP lot 03 indice A.pdf"]


def test_an_older_excel_price_breakdown_is_the_one_read(tmp_path: Path) -> None:
    old = (Path(__file__).parent / "fixtures" / "dpgf_made_up.xls").read_bytes()
    folder = _zip({"DCE/CCTP Lot 05 Menuiseries.md": CCTP.encode(), "DCE/DPGF Lot 05.xls": old})
    with _client(tmp_path) as client:
        sent = client.post("/api/v1/tenders", files=[("files", ("dce.zip", folder))])
        assert sent.status_code == 202, sent.text
        assert sent.json()["dpgf"] == "DPGF Lot 05.xls", sent.json()
        doc = sent.json()["document_id"]
        _wait(client, sent.json()["job_id"])
        files = client.get(f"/api/v1/documents/{doc}/files").json()
        dpgf = next(f for f in files if f["kind"] == "dpgf")
        assert (dpgf["filename"], dpgf["read"] > 0) == ("DPGF Lot 05.xls", True)


def test_one_spec_for_every_lot_is_taken_when_its_contents_list_the_rules_lot() -> None:
    contents = "Sommaire\nLot 01 Gros oeuvre ..... 3\nLot 03 Menuiseries extérieures ..... 21\n"
    files = [
        ("RC.md", RULES.encode()),
        ("CCTP tous corps d'etat.md", contents.encode()),
        ("CCTP annexe thermique.md", b"Annexe: etude thermique"),
    ]
    dce = sort(unpack(files), None, rules_pages)
    assert dce.cctp is not None and dce.cctp.path == "CCTP tous corps d'etat.md"
    assert dce.cctp.by == "contents"
    # without the rules, a joinery chapter in the contents says it too
    alone = sort(unpack(files[1:]), None, rules_pages)
    assert alone.cctp is not None and alone.cctp.path == "CCTP tous corps d'etat.md"
    # two specs that both list it: the estimator picks
    twice = sort(unpack([*files, ("CCTP bis.md", contents.encode() + b" ")]), None, rules_pages)
    assert twice.cctp is None
