"""Import d'une liste officielle (EXF-ING-06, CT-ING-06) : chaque ligne valide devient une fiche proposée.

Fonction pure : le fichier est déjà lu en lignes (colonne → texte), et l'appelant fournit les juridictions, les
substances et les numéros d'AMM connus. Une ligne erronée est écartée avec son numéro de ligne, sa colonne et le
motif ; les autres deviennent des propositions, jamais des fiches publiées : elles suivent le circuit de validation
comme une saisie, et les champs absents de la liste (posologie, délais d'attente…) restent à compléter.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from recallpharma.domain.identifiers import normalise_ma_number
from recallpharma.domain.strength import parse_strength


@dataclass(frozen=True, slots=True)
class Column:
    key: str
    label: str
    required: bool
    example: str


#: Modèle fourni aux autorités et aux titulaires, dans cet ordre.
COLUMNS: tuple[Column, ...] = (
    Column("juridiction", "Code de la juridiction", True, "PA"),
    Column("numero_amm", "Numéro d'AMM", True, "PA-V-2027-0101"),
    Column("denomination", "Nom du médicament", True, "Produit-101"),
    Column("forme_pharmaceutique", "Forme pharmaceutique", True, "solution injectable"),
    Column(
        "substances",
        "Substance et teneur ; « + » entre les substances d'une association",
        True,
        "oxytétracycline 100 mg/mL",
    ),
    Column("titulaire", "Titulaire de l'AMM", True, "Laboratoires Alpha (fictif)"),
    Column("date_octroi", "Date d'octroi (AAAA-MM-JJ ou JJ/MM/AAAA)", True, "2027-03-01"),
    Column("date_expiration", "Date d'expiration, si la liste la donne", False, "2032-03-01"),
    Column("voies", "Voies d'administration, séparées par « | »", False, "IM | SC"),
    Column("especes", "Espèces cibles, séparées par « | »", False, "bovins | ovins"),
    Column("fabricant", "Fabricant", False, ""),
    Column("condition_delivrance", "Condition de délivrance", False, "sur ordonnance vétérinaire"),
    Column("page", "Page de la liste officielle où figure la ligne (1 par défaut)", False, "1"),
)
COLUMN_KEYS = tuple(c.key for c in COLUMNS)
MAX_ROWS = 2000

# Champs critiques que la liste renseigne, et colonne qui les porte : la provenance (document, page) ne vaut que
# pour eux ; les autres restent sans source jusqu'à leur saisie.
SOURCED_FIELDS: dict[str, str] = {
    "jurisdiction": "juridiction",
    "ma_number": "numero_amm",
    "denomination": "denomination",
    "pharmaceutical_form": "forme_pharmaceutique",
    "components": "substances",
    "holder": "titulaire",
    "events": "date_octroi",
    "routes": "voies",
    "target_species": "especes",
    "dispensing_condition": "condition_delivrance",
}


class ImportFormatError(ValueError):
    """Le fichier entier est refusé (colonnes manquantes, trop de lignes) : aucune ligne n'est traitée."""


@dataclass(frozen=True, slots=True)
class RowError:
    line: int  # ligne du fichier, en-tête compris (la première ligne de données est la ligne 2)
    column: str | None
    message: str


@dataclass(frozen=True, slots=True)
class ImportedRow:
    line: int
    payload: dict[str, Any]
    page: int
    sourced: tuple[str, ...]  # champs critiques renseignés par la ligne


@dataclass(frozen=True, slots=True)
class ImportContext:
    jurisdictions: frozenset[str]
    substances: Mapping[str, str]  # nom (DCI) replié → identifiant de la substance
    registered: frozenset[tuple[str, str]]  # (juridiction, numéro normalisé) déjà au registre ou en cours
    scope: frozenset[str] = frozenset()  # périmètre de l'importateur (CT-ADM-01) ; vide = toutes


@dataclass(slots=True)
class ImportResult:
    accepted: list[ImportedRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


def fold(text: str) -> str:
    """Casse, accents et ponctuation ignorés : « Oxytétracycline » et « oxytetracycline » se rejoignent."""
    plain = unicodedata.normalize("NFKD", text.replace("œ", "oe")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.lower()).split())


def _header_key(header: str) -> str:
    return fold(header).replace(" ", "_")


def normalise_headers(rows: Sequence[Mapping[str, str]], headers: Sequence[str]) -> list[dict[str, str]]:
    """En-têtes du modèle, quelle que soit leur casse ou leur accentuation ; refus si une colonne obligatoire
    manque."""
    mapping = {h: _header_key(h) for h in headers}
    present = set(mapping.values())
    missing = [c.key for c in COLUMNS if c.required and c.key not in present]
    if missing:
        raise ImportFormatError(f"Colonnes obligatoires absentes : {', '.join(missing)} (voir le modèle)")
    if len(rows) > MAX_ROWS:
        raise ImportFormatError(f"{len(rows)} lignes : {MAX_ROWS} au plus par fichier")
    return [{mapping[h]: (v or "").strip() for h, v in row.items() if h in mapping} for row in rows]


def _date(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"date illisible « {text} » (AAAA-MM-JJ ou JJ/MM/AAAA)")


def _list(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[|,]", text) if x.strip()]


_COMPONENT = re.compile(r"^(?P<name>.*?[^\d\s])\s+(?P<strength>\d.*)$")


def _components(text: str, ctx: ImportContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for part in [p.strip() for p in text.split("+") if p.strip()]:
        m = _COMPONENT.match(part)
        if not m:
            raise ValueError(
                f"« {part} » : écrire la substance puis sa teneur, par exemple « oxytétracycline 100 mg/mL »"
            )
        name, stated = m.group("name").strip(), m.group("strength").strip()
        substance_id = ctx.substances.get(fold(name))
        if substance_id is None:
            raise ValueError(f"substance inconnue du référentiel : « {name} »")
        s = parse_strength(stated)
        out.append(
            {
                "substance_id": substance_id,
                "strength_as_stated": stated,
                "strength_value": format(s.value, "f") if s.value is not None else None,
                "strength_unit": s.unit,
                "strength_basis": s.basis,
            }
        )
    if not out:
        raise ValueError("aucune substance")
    return out


def _row(line: int, row: Mapping[str, str], ctx: ImportContext, seen: set[tuple[str, str]]) -> ImportedRow:
    """Une fiche proposée, ou ValueError portant « colonne: motif »."""

    def need(key: str) -> str:
        value = row.get(key, "")
        if not value:
            raise _Bad(key, "valeur obligatoire absente")
        return value

    jurisdiction = need("juridiction").upper()
    if jurisdiction not in ctx.jurisdictions:
        raise _Bad("juridiction", f"juridiction inconnue « {jurisdiction} »")
    if ctx.scope and jurisdiction not in ctx.scope:
        raise _Bad("juridiction", f"juridiction {jurisdiction} hors de votre périmètre (CT-ADM-01)")
    number = need("numero_amm")
    key = (jurisdiction, normalise_ma_number(number))
    if key in ctx.registered:
        raise _Bad(
            "numero_amm", f"une AMM ou une proposition porte déjà le numéro {number} dans {jurisdiction} (RG-01)"
        )
    if key in seen:
        raise _Bad("numero_amm", f"numéro {number} en double dans le fichier")
    name = need("denomination")
    form = need("forme_pharmaceutique")
    try:
        components = _components(need("substances"), ctx)
    except ValueError as e:
        raise _Bad("substances", str(e)) from e
    holder = need("titulaire")
    dates: dict[str, date | None] = {}
    for col in ("date_octroi", "date_expiration"):
        try:
            dates[col] = _date(row[col]) if row.get(col) else None
        except ValueError as e:
            raise _Bad(col, str(e)) from e
    grant = dates["date_octroi"]
    if grant is None:
        raise _Bad("date_octroi", "valeur obligatoire absente")
    expiry = dates["date_expiration"]
    if expiry is not None and expiry <= grant:
        raise _Bad("date_expiration", "l'expiration doit suivre l'octroi")
    page_text = row.get("page") or "1"
    if not page_text.isdigit() or int(page_text) < 1:
        raise _Bad("page", f"page invalide « {page_text} »")

    designation = " + ".join(
        f"{n} {c['strength_as_stated']}" for n, c in zip(_names(row["substances"]), components, strict=True)
    )
    payload: dict[str, Any] = {
        "jurisdiction": jurisdiction,
        "ma_number": number,
        "procedure": "nationale",
        "holder": holder,
        "manufacturer": row.get("fabricant") or None,
        "dispensing_condition": row.get("condition_delivrance") or None,
        "grant_date": grant.isoformat(),
        "expiry_date": expiry.isoformat() if expiry else None,
        "renewal_pending": False,
        "events": [{"type": "octroi", "decision_date": grant.isoformat(), "effective_date": grant.isoformat()}],
        "product": {
            "id": None,
            "name": name,
            "designation": f"{designation}, {form}",
            "pharmaceutical_form": form,
            "product_type": "pharmaceutique",
            "routes": _list(row.get("voies", "")),
            "target_species": _list(row.get("especes", "")),
            "components": components,
        },
        "spc": None,
    }
    sourced = tuple(f for f, col in SOURCED_FIELDS.items() if row.get(col))
    seen.add(key)
    return ImportedRow(line, payload, int(page_text), sourced)


def _names(text: str) -> list[str]:
    return [m.group("name").strip() for p in text.split("+") if (m := _COMPONENT.match(p.strip()))]


class _Bad(ValueError):
    def __init__(self, column: str, message: str) -> None:
        super().__init__(message)
        self.column = column


def check_rows(rows: Sequence[Mapping[str, str]], ctx: ImportContext) -> ImportResult:
    """Lignes déjà ramenées aux clés du modèle (`normalise_headers`). Une ligne entièrement vide est ignorée."""
    result = ImportResult()
    seen: set[tuple[str, str]] = set()
    for i, row in enumerate(rows, start=2):
        if not any(row.values()):
            continue
        try:
            result.accepted.append(_row(i, row, ctx, seen))
        except _Bad as e:
            result.errors.append(RowError(i, e.column, str(e)))
    return result
