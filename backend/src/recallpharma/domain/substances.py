"""Substances actives (EXF-REF-01, CU-01) et classement des antimicrobiens (EXF-AMR-01).

Une substance porte sa dénomination commune, ses synonymes validés, son numéro CAS et son code ATCvet ; un
antimicrobien porte en plus sa classe et ses catégories de l'OMS et de l'OMSA, chacune avec la version de la liste
qui l'a fixée (D3 M8). Le code ATCvet doit figurer dans l'index chargé : un code inexistant est refusé (CT-REF-01).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from recallpharma.domain.curation import CURATOR_ROLES, Actor, Role, WorkflowError
from recallpharma.domain.model import WhoCategory

#: Listes de référence en vigueur (D5 : terminologies) ; la version est enregistrée avec chaque classement.
WHO_LIST_VERSION = "2024"
WOAH_LIST_VERSION = "juin 2024"

#: Liste de l'OMSA des agents antimicrobiens importants en médecine vétérinaire : affichée à titre d'information,
#: sans bandeau (RG-20).
WOAH_CATEGORIES = {
    "AICV": "agent antimicrobien d'importance critique en médecine vétérinaire",
    "ATIV": "agent antimicrobien très important en médecine vétérinaire",
    "AIV": "agent antimicrobien important en médecine vétérinaire",
}

_CAS = re.compile(r"^(\d{2,7})-(\d{2})-(\d)$")
#: Code ATCvet d'une substance : cinquième niveau, par exemple QJ01XB01.
_ATCVET_SUBSTANCE = re.compile(r"^Q[A-Z]\d{2}[A-Z]{2}\d{2}$")
#: Préfixes successifs d'un code ATCvet : groupe principal, sous-groupes thérapeutique, pharmacologique, chimique.
_ATCVET_LEVELS = (2, 4, 5, 6)


class SubstanceError(WorkflowError):
    """Saisie refusée ; `field` désigne la donnée à corriger."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__("validation", message)
        self.field = field


def fold(text: str) -> str:
    """Comparaison sans casse ni accents : « Polymyxine E » et « polymyxine e » désignent le même nom."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).split())


def cas_is_valid(number: str) -> bool:
    """Numéro CAS : trois groupes de chiffres, le dernier étant la clé de contrôle (somme pondérée modulo 10)."""
    m = _CAS.match(number)
    if not m:
        return False
    digits = (m.group(1) + m.group(2))[::-1]
    return sum(i * int(d) for i, d in enumerate(digits, start=1)) % 10 == int(m.group(3))


def atcvet_ancestors(code: str) -> list[str]:
    """QJ01XB01 → QJ, QJ01, QJ01X, QJ01XB : les niveaux qui regroupent la substance (classe, sous-classe)."""
    return [code[:n] for n in _ATCVET_LEVELS if len(code) > n]


def check_reference_editor(actor: Actor, *, shared: bool = False) -> None:
    """CU-01 : le validateur crée ou modifie une substance ; l'administrateur technique ne touche jamais aux données
    (RG-32). Une donnée commune à toutes les juridictions (`shared`, la substance) échappe au périmètre d'un validateur
    limité à certaines juridictions (CT-ADM-01)."""
    if actor.has(Role.TECH_ADMIN):
        raise WorkflowError(
            "tech_admin_cannot_validate", "Un administrateur technique ne modifie jamais de données (RG-32)"
        )
    if not actor.has(*CURATOR_ROLES):
        raise WorkflowError("forbidden", "Rôle de validation requis")
    if shared and actor.jurisdictions:
        raise WorkflowError(
            "out_of_scope",
            "Les substances sont communes à toutes les juridictions : réservées aux validateurs sans limite de "
            "juridiction",
        )


@dataclass(frozen=True, slots=True)
class SubstanceEntry:
    inn_name: str
    synonyms: tuple[str, ...] = ()
    cas_number: str | None = None
    atcvet_code: str | None = None
    is_antimicrobial: bool = False
    antimicrobial_class: str | None = None
    who_category: str | None = None
    who_list_version: str | None = None
    woah_category: str | None = None
    woah_list_version: str | None = None


def _blank(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


def check_substance(entry: SubstanceEntry, atcvet_known: Callable[[str], bool]) -> SubstanceEntry:
    """Normalise la saisie et la refuse si une donnée est invalide. `atcvet_known` dit si le code figure dans
    l'index ATCvet chargé."""
    inn = " ".join(entry.inn_name.split())
    if len(inn) < 2:
        raise SubstanceError("inn_name", "Dénomination commune obligatoire")
    synonyms: list[str] = []
    seen = {fold(inn)}
    for raw in entry.synonyms:
        name = " ".join(raw.split())
        if name and fold(name) not in seen:
            seen.add(fold(name))
            synonyms.append(name)

    cas = _blank(entry.cas_number)
    if cas is not None and not cas_is_valid(cas):
        raise SubstanceError("cas_number", f"Numéro CAS invalide : {cas} (format 1234-56-7, clé de contrôle)")

    atc = _blank(entry.atcvet_code)
    if atc is not None:
        atc = atc.upper().replace(" ", "")
        if not _ATCVET_SUBSTANCE.match(atc):
            raise SubstanceError("atcvet_code", f"Code ATCvet d'une substance attendu (ex. QJ01XB01) : {atc}")
        if not atcvet_known(atc):
            raise SubstanceError("atcvet_code", f"Code ATCvet inexistant dans l'index chargé : {atc}")

    who = _blank(entry.who_category)
    if who is not None and who not in {c.value for c in WhoCategory}:
        raise SubstanceError("who_category", f"Catégorie de l'OMS inconnue : {who}")
    woah = _blank(entry.woah_category)
    if woah is not None and woah not in WOAH_CATEGORIES:
        raise SubstanceError("woah_category", f"Catégorie de l'OMSA inconnue : {woah} (AICV, ATIV ou AIV)")
    amr_class = _blank(entry.antimicrobial_class)
    if not entry.is_antimicrobial and (who or woah or amr_class):
        raise SubstanceError("is_antimicrobial", "Classe et catégories OMS ou OMSA réservées aux antimicrobiens")
    who_version = _blank(entry.who_list_version) if who else None
    woah_version = _blank(entry.woah_list_version) if woah else None
    if who and not who_version:
        raise SubstanceError("who_list_version", "Indiquer la version de la liste de l'OMS (D3 M8)")
    if woah and not woah_version:
        raise SubstanceError("woah_list_version", "Indiquer la version de la liste de l'OMSA (D3 M8)")

    return replace(
        entry,
        inn_name=inn,
        synonyms=tuple(synonyms),
        cas_number=cas,
        atcvet_code=atc,
        antimicrobial_class=amr_class,
        who_category=who,
        who_list_version=who_version,
        woah_category=woah,
        woah_list_version=woah_version,
    )


def name_clash(entry: SubstanceEntry, others: Iterable[tuple[str, Iterable[str]]]) -> str | None:
    """Un nom (dénomination ou synonyme) ne désigne qu'une substance : renvoie le nom déjà pris, s'il y en a un.
    `others` donne, pour chaque autre substance, sa dénomination et ses synonymes."""
    mine = {fold(n): n for n in (entry.inn_name, *entry.synonyms)}
    for inn, synonyms in others:
        for taken in (inn, *synonyms):
            if fold(taken) in mine:
                return mine[fold(taken)]
    return None
