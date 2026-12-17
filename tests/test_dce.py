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
from zeal.ingest.dce import DceError, DceFile, Kind, Limits, kind_of_name, sort, unpack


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
