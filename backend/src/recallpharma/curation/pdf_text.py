"""Texte des pages d'un PDF déposé, pour l'extraction des rubriques du RCP (domain/spc_extraction.py)."""

from __future__ import annotations

import io
import logging

from pypdf import PdfReader
from pypdf.errors import PdfReadError

logging.getLogger("pypdf").setLevel(logging.ERROR)  # avertissements de structure sans conséquence sur le texte


class PdfTextError(Exception):
    pass


def page_texts(content: bytes) -> list[str]:
    """Texte de chaque page, dans l'ordre. Un PDF illisible ou chiffré lève PdfTextError ; un scan sans couche texte
    rend des pages vides (l'appelant le signale : il faut alors une reconnaissance de caractères)."""
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise PdfTextError("PDF protégé par un mot de passe")
        return [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, ValueError, KeyError) as e:
        raise PdfTextError(f"PDF illisible : {e}") from e
