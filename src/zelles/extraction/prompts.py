"""Prompts. Written in English; the model is told to keep source values in French."""

from __future__ import annotations

from zelles.domain.documents import Chunk
from zelles.domain.spec import FIELD_CATALOG, Requirement, SpecField

EXTRACTION_SYSTEM = """\
You are a senior estimator for PVC, aluminium and wood joinery in France. You read \
the joinery lot of a CCTP (Cahier des Clauses Techniques Particulières) and list the \
requirements an estimator must price or comply with.

What to extract:
- Only requirements explicitly stated in the source that bind the joinery lot. Never \
infer, never fill gaps from general knowledge or from what is usual. A general sentence \
("les menuiseries seront de qualité"), a regulation cited without a value, and a value \
the source only allows ("pourra", "possibilité de") are not requirements.
- Leave out other lots' requirements, site organisation, work on existing joinery, and \
interior doors when the lot is exterior joinery.
- An equivalence clause ("ou techniquement équivalent") is not a value; the named \
reference is.
- Two different values for one field are two items. When one value is stated in several \
articles, return it once per article, with the same value text each time.
- When the source says nothing about a field, return no item for it.

How to write an item:
- `value`: the words of the source, in French, cut to the shortest span that identifies \
the requirement ("PVC blanc", not the whole sentence). Keep a qualifier only when it \
changes the requirement. Keep the comparator and unit of a figure ("≤ 1,3 W/m².K"). \
One value per item: split lists ("NF P 85-530/540" gives "NF P 85-530" and \
"NF P 85-540").
- `quote`: copied verbatim from the source, character for character: the shortest \
sentence or clause that states the value. It is checked automatically.
- `chunk_id`: the id in square brackets of the passage the quote comes from.
- `scope`: what the requirement applies to (a building, a window type, a door, a \
facade), from the sentence or else from the section heading.
"""

# How each field is written, from the annotation guide (docs/annotation.md): the
# model is held to the same conventions as the answer keys it is scored against.
FIELD_CONVENTIONS: dict[SpecField, str] = {
    SpecField.FRAME_MATERIAL: "PVC, aluminium, bois, bois-aluminium, acier. Not the colour "
    "or the finish; a wood species is a finish.",
    SpecField.OPENING_TYPE: "how an opening opens, one item per type as written: "
    "oscillo-battant, coulissant, châssis fixe, soufflet, porte à 2 vantaux; a smoke-vent "
    "sash with its mechanism. Not the item's full description, not its shape.",
    SpecField.PROFILE_SYSTEM: "the named range or reference (Schüco AWS 70, Kömmerling 76), "
    "wood profile shapes, petits bois, a frame-only Uf, a door's durability class. Not the "
    "supplier alone.",
    SpecField.COLOR: "RAL codes or named colours; a bi-colour pair is one item; a colour "
    "named with its RAL code is the RAL code. Not 'laqué', which is a finish.",
    SpecField.FINISH: "thermolaqué, anodisé, plaxé, peinture, wood species and stain, "
    "Qualicoat. Not the colour.",
    SpecField.GLAZING_COMPOSITION: "the build-up as written (44.2/16/4), each distinct one in "
    "a table its own item; a single pane's thickness only when it is the whole build-up. Not "
    "the gas or the coating.",
    SpecField.GLAZING_TYPE: "double vitrage, faible émissivité, argon, contrôle solaire; a "
    "glass Sg, TL or RL as text. Not the build-up.",
    SpecField.SAFETY_GLAZING: "44.2, SP10, P2A, feuilleté, trempé.",
    SpecField.SPACER: "the spacer as written: intercalaire warm edge, intercalaire aluminium.",
    SpecField.UW: "the U-value of the whole element, Ud for doors and Ucw for curtain walls "
    "included; one item per distinct bound.",
    SpecField.UG: "the glass U-value as stated, one item per distinct bound; never derived "
    "from a build-up.",
    SpecField.UJN: "the day-night U-value with closed shutters, one item per distinct bound.",
    SpecField.SW: "the whole window's solar factor; a glass Sg is glazing_type, never sw.",
    SpecField.TLW: "the whole window's light transmission; a glass TL is glazing_type, never tlw.",
    SpecField.AEV: "the classes as written: A*3 E*7B V*A2. Not the standard number.",
    SpecField.ACOUSTIC: "joinery ratings (Ra,tr, Rw), shutter-box Dn,e,w, a facade target set "
    "for the joinery; one figure in two notations is one item. Not air-inlet ratings.",
    SpecField.SECURITY_CLASS: "RC2, CR2, the standard's class. Not hardware parts.",
    SpecField.FIRE_RATING: "fire classes as written: EI 30, E 30, pare-flammes 1/2 h, B-s2,d0, "
    "M1; alternatives ('B-s2,d0 ou M1') are one item. Not the regulation article.",
    SpecField.HARDWARE: "one item per part named (handle, hinge, lock, closer, strike, opening "
    "drive or motor) with the words that identify it (model, maker, finish, function), cut "
    "at the first clause that adds another part or a location: 'crémone pompier Vachette', "
    "'ferme-porte DC700'. Not 'quincaillerie de qualité'; PMR handle rules are "
    "accessibility.",
    SpecField.SHUTTERS: "every shutter, blind and sun protection the lot supplies: type, box, "
    "slat material, drive, controls, named products; a box Uc or gtot as text. Not the box's "
    "acoustic rating.",
    SpecField.AIR_INLETS: "type, airflow module, acoustic rating, hygroréglable; the fitting "
    "of inlets another lot supplies. Not the building's ventilation system.",
    SpecField.ACCESSIBILITY: "PMR requirements, one item each: threshold height, handle "
    "height and type, glazing markings, operating force.",
    SpecField.INSTALLATION: "pose en applique, pose en tunnel, rénovation sur dormant "
    "existant, dépose totale, sealing, pre-frames, fixings. Not site logistics.",
    SpecField.STANDARDS: "each code as cited, one item per code, lists split: NF DTU 36.5, "
    "NF EN 14351-1. From general chapters, only codes cited for the joinery. No year unless "
    "the source gives it.",
    SpecField.CERTIFICATIONS: "marks and labels: CE, NF, Avis Technique, CEKAL, Acotherm, "
    "SNFQ, PEFC; performance classes awarded by a certification scheme.",
    SpecField.REGULATION: "frameworks: RE2020, RT existant, ERP, sismique; heritage "
    "constraints (ABF, Monuments Historiques); regulation articles (CO 48). Not standards.",
}

QA_SYSTEM = """\
You answer questions about a French construction tender specification (CCTP) for \
joinery. Answer only from the passages provided. Cite every claim with the passage \
id and a verbatim quote in French. If the passages do not contain the answer, set \
`found` to false and say what is missing. Set `short` to the bare answer: yes or no \
(oui or non in French) for a yes-no question, otherwise the value itself; leave it \
empty when `found` is false. Answer in the language of the question.
"""

SUMMARY_SYSTEM = """\
You write short briefs for joinery estimators. Use only the requirements given. \
Write 4 to 6 bullet points in English: scope of work, materials, key performances, \
notable constraints or risks for pricing. No preamble.
"""


def format_passages(chunks: list[Chunk]) -> str:
    parts = []
    for chunk in chunks:
        header = f"[{chunk.id}] {chunk.locator()}".rstrip()
        parts.append(f"{header}\n{chunk.text}")
    return "\n\n---\n\n".join(parts)


def extraction_task(fields: list[SpecField], candidates: list[Requirement]) -> str:
    lines = ["Extract the following fields:"]
    for field in fields:
        info = FIELD_CATALOG[field]
        unit = f" (unit: {info.unit})" if info.unit else ""
        lines.append(f"- {field.value}: {info.description}{unit} Write: {FIELD_CONVENTIONS[field]}")
    if candidates:
        lines.append(
            "\nA pattern matcher already found these candidates. They may be incomplete, "
            "mis-scoped or wrong: confirm them, fix their scope, and add what they miss."
        )
        for req in candidates:
            where = f" [{req.citation.chunk_id}]" if req.citation else ""
            lines.append(f"- {req.field.value}: {req.value}{where}")
    return "\n".join(lines)
