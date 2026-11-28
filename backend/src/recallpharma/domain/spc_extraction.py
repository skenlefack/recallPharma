"""Extraction des rubriques d'un RCP à partir du texte de ses pages (modèle QRD vétérinaire).

Fonction pure : le texte de chaque page est fourni par l'appelant (lecture du PDF hors du domaine). Une rubrique est
reconnue à son numéro suivi de son titre officiel, en français ou en anglais (accents, casse et ponctuation ignorés) ;
elle s'étend jusqu'au titre de rubrique suivant, quel qu'il soit (« 3.6 Effets indésirables » arrête « 3.5 » même si
3.6 n'est pas retenue). Le résultat est une proposition : le préparateur la relit et la corrige avant de la soumettre
au circuit de validation, comme toute autre saisie.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from recallpharma.domain.passages import RUBRICS

# Ligne de titre : un numéro de rubrique (« 3 », « 3.12 », « 3.12. ») puis un texte qui commence par une majuscule.
_HEADING = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2})?)\.?\s+(\S.*)$")
# Comparaison des titres sur leur début : les RCP abrègent ou prolongent souvent le libellé officiel.
_TITLE_PREFIX = 18

Language = Literal["fr", "en"]
LANGUAGES: tuple[Language, Language] = ("fr", "en")  # ordre des titres dans RUBRICS


@dataclass(frozen=True, slots=True)
class ExtractedSection:
    rubric: str
    language: Language  # selon le titre reconnu
    title: str  # titre officiel de la rubrique (pas celui, parfois abrégé, du document)
    text: str
    page: int  # page du titre, à partir de 1


def _fold(text: str) -> str:
    """Minuscules, sans accents ni ponctuation, espaces réduits : « Temps d'attente » → « temps d attente »."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.lower()).split())


def _key(number: str) -> tuple[int, ...]:
    return tuple(int(n) for n in number.split("."))


def _match_rubric(number: str, title: str) -> Language | None:
    """Langue du titre officiel reconnu pour cette rubrique, ou None."""
    if number not in RUBRICS:
        return None
    folded = _fold(title)
    for language, official in zip(LANGUAGES, RUBRICS[number], strict=True):
        expected = _fold(official)[:_TITLE_PREFIX]
        if folded.startswith(expected) or (len(folded) >= 8 and expected.startswith(folded)):
            return language
    return None


def _candidate(line: str) -> tuple[str, str] | None:
    """Ligne qui commence comme un titre : numéro de rubrique (10 au plus) puis une majuscule. Écarte les valeurs
    (« 2 ml par 10 kg », « 3.5 mg/kg ») au fil du texte."""
    m = _HEADING.match(line)
    if not m:
        return None
    number, title = m.group(1), m.group(2).strip()
    if not title[0].isupper() or _key(number)[0] > 10:
        return None
    return number, title


def _clean(lines: list[str]) -> str:
    """Recolle les mots coupés en fin de ligne et les lignes d'une même phrase. Une ligne qui finit par « . », « : »
    ou « ; » suivie d'une majuscule ou d'une puce garde son retour à la ligne (listes de contre-indications, de
    temps d'attente) ; une ligne vide sépare deux paragraphes."""
    paragraphs: list[list[str]] = []
    current: list[str] = []
    for raw in lines:
        line = " ".join(raw.split())
        if not line:
            if current:
                paragraphs.append(current)
                current = []
            continue
        if not current:
            current.append(line)
        elif current[-1].endswith("-") and line[:1].islower():
            current[-1] = current[-1][:-1] + line
        elif current[-1].endswith((".", ":", ";")) and (line[:1].isupper() or line[:1] in "-•–"):
            current.append(line)
        else:
            current[-1] = f"{current[-1]} {line}"
    if current:
        paragraphs.append(current)
    return "\n\n".join("\n".join(p) for p in paragraphs)


def extract_sections(pages: Sequence[str]) -> list[ExtractedSection]:
    """Rubriques retenues (`RUBRICS`) trouvées dans le texte, dans l'ordre du document. Une rubrique vide est omise ;
    une rubrique déjà trouvée dans la même langue n'est pas remplacée (la première occurrence fait foi)."""
    found: list[ExtractedSection] = []
    seen: set[tuple[str, str]] = set()
    current: tuple[str, Language, int] | None = None  # rubrique, langue, page du titre
    body: list[str] = []
    previous: tuple[int, ...] | None = None

    def close() -> None:
        if current is None:
            return
        rubric, language, page = current
        text = _clean(body)
        if text and (rubric, language) not in seen:
            seen.add((rubric, language))
            fr, en = RUBRICS[rubric]
            found.append(ExtractedSection(rubric, language, en if language == "en" else fr, text, page))

    for page_number, page_text in enumerate(pages, start=1):
        for line in page_text.splitlines():
            candidate = _candidate(line)
            heading: tuple[str, Language | None] | None = None
            if candidate is not None:
                number, title = candidate
                language = _match_rubric(number, title)
                if previous is None or _key(number) > previous:
                    # Numéro croissant : titre officiel retenu, ou titre d'une autre rubrique qui clôt la précédente.
                    if language or _looks_like_any_heading(title):
                        heading = (number, language)
                elif language and (number, language) not in seen and (current is None or current[1] != language):
                    # La numérotation repart : RCP bilingue, la seconde langue commence (« 1 Name of… »).
                    heading = (number, language)
            if heading is None:
                if current is not None:
                    body.append(line)
                continue
            close()
            number, language = heading
            previous = _key(number)
            current = (number, language, page_number) if language else None
            body = []
        if current is not None:
            body.append("")  # fin de page : fin de paragraphe
    close()
    return found


def _looks_like_any_heading(title: str) -> bool:
    """Titre d'une rubrique non retenue (3.6, 4.2…) : il arrête la rubrique en cours. Court et sans chiffre, il ne
    ressemble pas à une phrase du texte."""
    return len(title) <= 120 and not re.search(r"\d", title) and not title.endswith((".", ";", ","))


def missing_rubrics(sections: Sequence[ExtractedSection]) -> list[str]:
    """Rubriques retenues absentes de l'extraction, toutes langues confondues (à saisir ou à vérifier)."""
    present = {s.rubric for s in sections}
    return [r for r in RUBRICS if r not in present]
