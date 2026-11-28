"""Extraction des rubriques d'un RCP depuis le texte de ses pages."""

from __future__ import annotations

from recallpharma.domain.spc_extraction import extract_sections, missing_rubrics

PAGE_1 = """ANNEXE I
RÉSUMÉ DES CARACTÉRISTIQUES DU PRODUIT
1. DÉNOMINATION DU MÉDICAMENT VÉTÉRINAIRE
Produit-100 300 mg/mL solution injectable pour bovins
2. COMPOSITION QUALITATIVE ET QUANTITATIVE
Chaque mL contient :
Substance active :
Florfénicol 300 mg
3. INFORMATIONS CLINIQUES
3.1 Espèces cibles
Bovins.
3.2 Indications d'utilisation pour chaque espèce cible
Traitement des infections respiratoires dues à Mannheimia haemo-
lytica et Pasteurella multocida.
3.3 Contre-indications
Ne pas utiliser chez les taureaux adultes destinés à la reproduction.
Ne pas utiliser en cas d'hypersensibilité à la substance active.
"""

PAGE_2 = """3.4 Mises en garde particulières
Aucune.
3.6 Effets indésirables
Gonflement au point d'injection.
3.9 Voies d'administration et posologie
Voie intramusculaire.
20 mg/kg de poids vif, soit 1 mL pour 15 kg,
2 injections à 48 heures d'intervalle.
3 injections au plus par site.
3.12 Temps d'attente
Viande et abats : 30 jours.
Lait : ne pas utiliser chez les animaux producteurs de lait destiné à la consommation humaine.
4. INFORMATIONS PHARMACOLOGIQUES
4.1 Code ATCvet : QJ01BA90
"""

PAGE_3 = """6. NOM DU TITULAIRE DE L'AUTORISATION DE MISE SUR LE MARCHÉ
Laboratoires Alpha (fictif)
7. NUMÉRO(S) D'AUTORISATION DE MISE SUR LE MARCHÉ
PA-V-2027-0100
"""


def by_rubric(pages: list[str]) -> dict[str, tuple[str, str, int]]:
    return {s.rubric: (s.language, s.text, s.page) for s in extract_sections(pages)}


def test_rubrics_are_found_with_their_page_and_official_title() -> None:
    sections = extract_sections([PAGE_1, PAGE_2, PAGE_3])
    assert [s.rubric for s in sections] == ["1", "2", "3.1", "3.2", "3.3", "3.4", "3.9", "3.12", "6", "7"]
    assert {s.language for s in sections} == {"fr"}
    found = {s.rubric: s for s in sections}
    assert found["3.12"].title == "Temps d'attente" and found["3.12"].page == 2
    assert found["3.1"].page == 1 and found["3.1"].text == "Bovins."
    assert found["7"].text == "PA-V-2027-0100" and found["7"].page == 3


def test_a_rubric_stops_at_the_next_heading_even_when_not_kept() -> None:
    found = by_rubric([PAGE_1, PAGE_2, PAGE_3])
    assert found["3.4"][1] == "Aucune."  # « 3.6 Effets indésirables » arrête 3.4, sans être retenue
    assert "QJ01BA90" not in found["3.12"][1]  # « 4. INFORMATIONS PHARMACOLOGIQUES » arrête 3.12


def test_one_line_per_sentence_in_lists() -> None:
    found = by_rubric([PAGE_1, PAGE_2, PAGE_3])
    assert found["3.12"][1].split("\n") == [
        "Viande et abats : 30 jours.",
        "Lait : ne pas utiliser chez les animaux producteurs de lait destiné à la consommation humaine.",
    ]
    assert found["3.3"][1].count("\n") == 1


def test_values_inside_the_text_are_not_taken_for_headings() -> None:
    posology = by_rubric([PAGE_1, PAGE_2, PAGE_3])["3.9"][1]
    assert "3 injections au plus par site." in posology  # « 3 injections » : minuscule, pas un titre
    assert "20 mg/kg de poids vif" in posology


def test_hyphenated_words_and_lines_are_joined() -> None:
    indications = by_rubric([PAGE_1])["3.2"][1]
    assert "Mannheimia haemolytica et Pasteurella multocida." in indications
    assert "\n" not in indications


def test_bilingual_spc_restarts_numbering_in_the_second_language() -> None:
    english = """1. NAME OF THE VETERINARY MEDICINAL PRODUCT
Product-100 300 mg/mL solution for injection for cattle
3.1 Target species
Cattle.
3.12 Withdrawal periods
Meat and offal: 30 days.
"""
    sections = extract_sections([PAGE_1, PAGE_2, english])
    pairs = {(s.rubric, s.language) for s in sections}
    assert {("1", "fr"), ("1", "en"), ("3.1", "en"), ("3.12", "fr"), ("3.12", "en")} <= pairs
    english_12 = next(s for s in sections if s.rubric == "3.12" and s.language == "en")
    assert english_12.text == "Meat and offal: 30 days." and english_12.title == "Withdrawal periods"


def test_missing_rubrics_are_listed() -> None:
    assert missing_rubrics(extract_sections([PAGE_1])) == ["3.4", "3.5", "3.9", "3.11", "3.12", "6", "7"]
    assert extract_sections(["Texte sans rubrique.", ""]) == []
