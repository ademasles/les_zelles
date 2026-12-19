"""The company's drop rules: the reasons it gives up a tender at once, checked on what the
readers already found.

A firm writes its own rules (a material or a kind of joinery it does not make, a place too far, too few days to
price, a lot too small or too big, asbestos on the joinery, a delay penalty above what it
accepts) as server settings, never in the code. Each rule is checked on the go/no-go
summary and gives one of four answers: the tender breaks it, with the passage that shows
it; it meets it; it cannot be checked because no document read gives the fact; or the
reader is still at work. The asbestos rule never says a tender is clear: with no joinery
page found, it is left to be checked by reading the surveys."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from zeal.domain.items import materials_in

# the frame materials a rule names, as the summary codes them
MATERIALS = {"pvc": "pvc", "aluminium": "alu", "wood": "boi", "steel": "aci", "mixed": "mix"}
Material = Literal["pvc", "aluminium", "wood", "steel", "mixed"]
# a French department as a postcode starts: "57", Corsica's "2A"/"2B", overseas "974"
Department = Annotated[str, Field(pattern=r"^(?:\d{2}|2[AB]|9[78]\d)$")]
# a postcode in a place: "57000 Metz", "57 000", "Metz (57000)"
_POSTCODE = re.compile(r"(?<![\d,.])(\d{2}) ?(\d{3})(?![\d,.])")
_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")

Status = Literal["drop", "met", "unchecked", "pending"]


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(
        min_length=1, max_length=200, description="The company's own words for the reason."
    )
    on: bool = Field(default=True, description="Off: kept, not checked.")


class MaterialRule(_Rule):
    """A frame material the company does not make: a tender whose joinery is made of it."""

    kind: Literal["material"]
    not_made: list[Material] = Field(min_length=1)


class PlaceRule(_Rule):
    """The departments the company works in: works whose postcode is in none of them."""

    kind: Literal["place"]
    departments: list[Department] = Field(min_length=1)


class DeadlineRule(_Rule):
    """The fewest whole days the company needs to price: an offer due sooner."""

    kind: Literal["deadline"]
    min_days: int = Field(ge=0, le=365)


class LotSizeRule(_Rule):
    """How much joinery the company answers for: units the DPGF counts, item types the CCTP
    describes (windows, doors, glazed walls; shutters are not counted)."""

    kind: Literal["lot_size"]
    min_units: int | None = Field(default=None, ge=0)
    max_units: int | None = Field(default=None, ge=0)
    min_types: int | None = Field(default=None, ge=0)
    max_types: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _bounded(self) -> LotSizeRule:
        if all(v is None for v in (self.min_units, self.max_units, self.min_types, self.max_types)):
            raise ValueError("give at least one of min_units, max_units, min_types, max_types")
        return self


class AsbestosRule(_Rule):
    """A survey's page that reports asbestos on or near the joinery."""

    kind: Literal["asbestos"]


class ItemKindRule(_Rule):
    """A kind of joinery the company does not supply (glazed walls, shutters…): a tender
    whose CCTP describes items of that kind."""

    kind: Literal["item_kind"]
    not_made: list[Literal["window", "door", "facade", "shutter"]] = Field(min_length=1)


class FireRule(_Rule):
    """Fire-rated joinery the company does not supply: an item given a fire class of its
    own (EI 30, E 60, coupe-feu…)."""

    kind: Literal["fire_rated"]


class VisitRule(_Rule):
    """A site visit the company cannot attend: one the rules make mandatory."""

    kind: Literal["visit"]


class QualificationRule(_Rule):
    """The qualifications the company holds (Qualibat codes, RGE): a tender asking for one
    it lacks."""

    kind: Literal["qualification"]
    held: list[Annotated[str, Field(pattern=r"^(?:\d{4}|RGE)$")]] = Field(default_factory=list)


class PenaltyRule(_Rule):
    """The highest daily delay penalty the company accepts, in euros or in thousandths of
    the price."""

    kind: Literal["penalty"]
    max_per_day: float | None = Field(default=None, gt=0, description="Euros per day.")
    max_per_mille: float | None = Field(
        default=None, gt=0, description="Thousandths of the price per day: 1/1000 is 1."
    )

    @model_validator(mode="after")
    def _bounded(self) -> PenaltyRule:
        if self.max_per_day is None and self.max_per_mille is None:
            raise ValueError("give max_per_day, max_per_mille or both")
        return self


Rule = Annotated[
    MaterialRule
    | ItemKindRule
    | PlaceRule
    | DeadlineRule
    | LotSizeRule
    | AsbestosRule
    | FireRule
    | VisitRule
    | QualificationRule
    | PenaltyRule,
    Field(discriminator="kind"),
]


class DropRules(BaseModel):
    """The company's drop rules, in the order it weighs them."""

    model_config = ConfigDict(extra="forbid")

    rules: list[Rule] = Field(default_factory=list, max_length=100)
    assumed: bool = Field(
        default=False,
        description="Rules guessed, not yet confirmed by the company: the summary says so.",
    )


def _passage(quote: str, document: str | None, page: int | None) -> dict[str, Any]:
    return {"quote": quote, "document": document, "page": page}


def _term(summary: dict[str, Any], name: str) -> dict[str, Any] | None:
    """The summary's term for the joinery lot; one said for another lot checks nothing."""
    term: dict[str, Any] | None = summary.get("terms", {}).get(name)
    return term if term and term.get("lot") != "other" else None


def _terms_wait(summary: dict[str, Any]) -> bool:
    return bool({"cctp", "terms"} & set(summary.get("pending", [])))


# a material named in a standard's reference or title says nothing of what is supplied
_STANDARD = re.compile(
    r"\b(?:NF\s*)?(?:EN|ISO|DTU|(?:NF|XP|FD|PR|GA)\s+[A-Z])\s*[\d.-]{2,}|\bnormes?\b|"
    r"\bDTU\b|\bfascicule\b",
    re.IGNORECASE,
)
# roof windows and smoke vents are the roofer's in French tenders: a joinery lot that
# lists them rarely supplies them
_ROOF_WINDOW = re.compile(
    r"fen[êe]tres?\s+(?:de\s+)?toit|ch[âa]ssis\s+(?:de\s+)?toit|tabati[èe]res?|velux|"
    r"d[ée]senfumage|exutoires?|lanterneaux?",
    re.IGNORECASE,
)


# a choice between materials ("acier ou aluminium") does not impose either
_EITHER = re.compile(r"\bou\b|/", re.IGNORECASE)


def _made_of(item: dict[str, Any]) -> bool:
    """Whether an item is one supplied made of the material: not from a standard's line,
    not a roof window or smoke vent, not a choice between materials."""
    quote = item["quote"]
    either = len(materials_in(quote)) > 1 and _EITHER.search(quote)
    return not _STANDARD.search(quote) and not _ROOF_WINDOW.search(item["title"]) and not either


def _weighed(material: dict[str, Any]) -> dict[str, Any]:
    """A material with only the items truly made of it, by what their passage says, and
    the first such passage."""
    made = material.get("made")
    if made is None:
        return material
    kept = [i for i in made if _made_of(i)]
    first = (kept or made or [None])[0]
    found = {**material, "items": len(kept)}
    return {**found, "quote": first["quote"], "page": first["page"]} if first else found


def _material(rule: MaterialRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    if "cctp" in s.get("pending", []):
        return {"status": "pending"}
    banned = {MATERIALS[m] for m in rule.not_made}
    said = [_weighed(m) for m in s.get("materials", []) if m["material"] in banned]
    if said and not any(m.get("items") for m in said):
        # only cited in the CCTP (a standard, another lot, the old joinery): no item is
        # made of it, so it is shown to read, not taken for a reason
        cctp = (s.get("pieces", {}).get("cctp") or [None])[0]
        return {
            "status": "unchecked",
            "why": "material_cited",
            "found": [m["material"] for m in said],
            "passages": [_passage(m["quote"], cctp, m.get("page")) for m in said],
        }
    said = [m for m in said if m.get("items")]
    if said:
        cctp = (s.get("pieces", {}).get("cctp") or [None])[0]
        return {
            "status": "drop",
            "found": [m["material"] for m in said],
            "passages": [_passage(m["quote"], cctp, m.get("page")) for m in said],
        }
    if not s.get("materials"):
        return {"status": "unchecked", "why": "no_material"}
    return {"status": "met", "found": [m["material"] for m in s["materials"]]}


# an item that is only taken out or made good, not supplied: "Dépose du mur-rideau"
_REMOVED = re.compile(
    r"^\W*(?:[\w.-]+\s+)?(?:d[ée]pose|d[ée]montage|d[ée]molition|retrait|"
    r"[ée]tanch[ée]it[ée]|calfeutrement|reprise)s?\b(?!.*\b(?:fourniture|remplacement|"
    r"repose|pose\s+(?:d|de|des)\b))",
    re.IGNORECASE,
)
# glazing on a roof is no glazed wall: a skylight, a glass roof, a smoke vent
_ROOF = re.compile(
    r"verri[èe]res?|lanterneaux?|z[ée]nith|toitures?|couvertures?|sheds?|d[ôo]mes?|"
    r"exutoires?|puits\s+de\s+lumi[èe]re",
    re.IGNORECASE,
)


def _supplied(title: str, kind: str) -> bool:
    """Whether an item's heading names one supplied of its kind, not one only removed or
    sealed, nor, for a glazed wall, glazing on the roof."""
    return not _REMOVED.search(title) and not (kind == "facade" and _ROOF.search(title))


def _item_kind(rule: ItemKindRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    if "cctp" in s.get("pending", []):
        return {"status": "pending"}
    if not s.get("items"):
        return {"status": "unchecked", "why": "no_items"}
    kinds: dict[str, int] = {}
    for i in s["items"]:
        titles = i.get("titles")
        kinds[i["kind"]] = (
            sum(_supplied(t, i["kind"]) for t in titles) if titles is not None else i["items"]
        )
    said = [k for k in rule.not_made if kinds.get(k)]
    if said:
        return {"status": "drop", "found": said, "counts": {k: kinds[k] for k in said}}
    return {"status": "met", "found": sorted(k for k, n in kinds.items() if n)}


def department(place: str) -> str | None:
    """The department of the last postcode a place gives: "57" for "… 57000 Metz", "974"
    overseas, "20" for Corsica (its postcodes do not tell 2A from 2B)."""
    found = list(_POSTCODE.finditer(place))
    if not found:
        return None
    head, rest = found[-1].group(1), found[-1].group(2)
    return head + rest[0] if head in {"97", "98"} else head


def _place(rule: PlaceRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    term = _term(s, "place")
    if term is None:
        return (
            {"status": "pending"} if _terms_wait(s) else {"status": "unchecked", "why": "no_place"}
        )
    found = department(term.get("text") or term["quote"])
    if found is None:
        return {"status": "unchecked", "why": "no_postcode", "passages": [_of(term)]}
    allowed = {d if not d.startswith("2") or d[1:].isdigit() else "20" for d in rule.departments}
    if found in allowed:
        return {"status": "met", "found": [found]}
    return {"status": "drop", "found": [found], "passages": [_of(term)]}


def _of(term: dict[str, Any]) -> dict[str, Any]:
    return _passage(term["quote"], term.get("document"), term.get("page"))


def days_left(deadline: str, today: date) -> int | None:
    """Whole days from today to a deadline written "2027-01-15 12:00"; None for a day the
    documents give without its year ("--01-15")."""
    m = _DAY.match(deadline)
    if not m:
        return None
    try:
        due = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    return (due - today).days


def _deadline(rule: DeadlineRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    term = _term(s, "deadline")
    if term is None:
        return (
            {"status": "pending"}
            if _terms_wait(s)
            else {"status": "unchecked", "why": "no_deadline"}
        )
    left = days_left(term.get("text") or "", today)
    if left is None:
        return {"status": "unchecked", "why": "no_year", "passages": [_of(term)]}
    status = "drop" if left < rule.min_days else "met"
    return {"status": status, "days": left, "passages": [_of(term)] if status == "drop" else []}


def _lot_size(rule: LotSizeRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    if "cctp" in s.get("pending", []):
        return {"status": "pending"}
    joinery = [i for i in s.get("items", []) if i["kind"] != "shutter"]
    if not joinery:
        return {"status": "unchecked", "why": "no_items"}
    types = sum(i["items"] for i in joinery)
    counted = [i["units"] for i in joinery if "units" in i]
    units = sum(counted) if counted else None
    # items no DPGF line counts: the units read are only a floor
    uncounted = sum(i.get("uncounted", 0) for i in joinery)
    broken = []
    if rule.min_types is not None and types < rule.min_types:
        broken.append("few_types")
    if rule.max_types is not None and types > rule.max_types:
        broken.append("many_types")
    low = rule.min_units
    if low is not None and units is not None and not uncounted and units < low:
        broken.append("few_units")
    if units is not None and rule.max_units is not None and units > rule.max_units:
        broken.append("many_units")
    found: dict[str, Any] = {"types": types, "units": units, "uncounted": uncounted}
    if broken:
        return {"status": "drop", **found, "broken": broken}
    # the units read are a floor: reaching the minimum already, they meet it
    reached = units is not None and rule.min_units is not None and units >= rule.min_units
    short = rule.min_units is not None and not reached
    units_unknown = units is None or (uncounted and (short or rule.max_units is not None))
    if units_unknown and (rule.min_units is not None or rule.max_units is not None):
        why = "no_units" if units is None else "units_partial"
        return {"status": "unchecked", "why": why, **found}
    return {"status": "met", **found}


def _asbestos(rule: AsbestosRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    found = s.get("asbestos")
    if found is None:
        pending = "asbestos" in s.get("pending", [])
        return {"status": "pending"} if pending else {"status": "unchecked", "why": "no_survey"}
    if found.get("joinery_count"):
        pages = found.get("joinery", [])
        return {
            "status": "drop",
            "pages": found["joinery_count"],
            "passages": [_passage(p["quote"], p.get("document"), p.get("page")) for p in pages],
        }
    # never "clear": a page the reader missed, a survey it could not read
    why = "no_survey" if not found.get("surveys") else "read_surveys"
    return {"status": "unchecked", "why": why}


def _penalty(rule: PenaltyRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    term = _term(s, "penalty")
    if term is None:
        return (
            {"status": "pending"}
            if _terms_wait(s)
            else {"status": "unchecked", "why": "no_penalty"}
        )
    over: bool | None = None
    if term.get("unit") == "€ per day" and term.get("amount") is not None:
        if rule.max_per_day is not None:
            over = term["amount"] > rule.max_per_day
    elif term.get("unit") == "of the price per day" and (term.get("text") or "").startswith("1/"):
        try:
            per_mille = 1000 / float(term["text"][2:].replace(" ", ""))
        except (ValueError, ZeroDivisionError):
            per_mille = None
        if rule.max_per_mille is not None and per_mille is not None:
            over = per_mille > rule.max_per_mille
    if over is None:
        return {"status": "unchecked", "why": "penalty_form", "passages": [_of(term)]}
    return {"status": "drop" if over else "met", "passages": [_of(term)] if over else []}


def _fire(rule: FireRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    if "cctp" in s.get("pending", []):
        return {"status": "pending"}
    if not s.get("items"):
        return {"status": "unchecked", "why": "no_items"}
    cctp = (s.get("pieces", {}).get("cctp") or [None])[0]
    fire = [f for i in s["items"] for f in i.get("fire", [])]
    if not fire:
        return {"status": "met"}
    return {
        "status": "drop",
        "types": len(fire),
        "found": sorted({f["value"] for f in fire}),
        "passages": [_passage(f["quote"], cctp, f.get("page")) for f in fire[:3]],
    }


def _visit(rule: VisitRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    term = _term(s, "visit")
    if term is None:
        return (
            {"status": "pending"} if _terms_wait(s) else {"status": "unchecked", "why": "no_visit"}
        )
    if term.get("code") == "mandatory":
        return {"status": "drop", "found": ["mandatory"], "passages": [_of(term)]}
    return {"status": "met", "found": [term.get("code") or ""]}


_QUALIFICATION = re.compile(r"\b\d{4}\b|\bRGE\b")


def _qualification(rule: QualificationRule, s: dict[str, Any], today: date) -> dict[str, Any]:
    term = _term(s, "qualifications")
    if term is None:
        return (
            {"status": "pending"}
            if _terms_wait(s)
            else {"status": "unchecked", "why": "no_qualification"}
        )
    asked = _QUALIFICATION.findall(term.get("text") or "")
    if not asked:
        return {"status": "unchecked", "why": "no_qualification", "passages": [_of(term)]}
    lacking = [q for q in dict.fromkeys(asked) if q not in rule.held]
    if lacking:
        return {"status": "drop", "found": lacking, "passages": [_of(term)]}
    return {"status": "met", "found": asked}


_CHECKS: dict[str, Callable[[Any, dict[str, Any], date], dict[str, Any]]] = {
    "material": _material,
    "item_kind": _item_kind,
    "place": _place,
    "deadline": _deadline,
    "lot_size": _lot_size,
    "asbestos": _asbestos,
    "penalty": _penalty,
    "fire_rated": _fire,
    "visit": _visit,
    "qualification": _qualification,
}


def check(rules: DropRules, summary: dict[str, Any], today: date) -> list[dict[str, Any]]:
    """Each rule that is on, checked on a summary: the tender breaks it (with the passages
    that show it), meets it, cannot be checked (and why), or is still being read. A
    passage's file links to the folder's copy when the summary has one."""
    links = summary.get("links", {})
    checked = []
    for n, rule in enumerate(rules.rules):
        if not rule.on:
            continue
        found = _CHECKS[rule.kind](rule, summary, today)
        for p in found.get("passages", []):
            p["link"] = links.get(p["document"])
        checked.append({"rule": n, "kind": rule.kind, "label": rule.label, **found})
    order: dict[str, int] = {"drop": 0, "pending": 1, "unchecked": 2, "met": 3}
    return sorted(checked, key=lambda c: order[c["status"]])


__all__ = ["DropRules", "Rule", "check", "days_left", "department"]
