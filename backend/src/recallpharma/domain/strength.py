"""Teneurs (RG-07) et quantité de substance active par présentation (RG-31)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

_PERCENT = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*%\s*(m/v|p/v|m/m|p/p|v/v)?\s*$", re.IGNORECASE)

# Base déclarée d'un pourcentage → (unité normalisée, base normalisée, facteur pour 1 %)
_PERCENT_BASES = {
    "m/v": ("mg", "par mL", Decimal(10)),  # 1 % m/v = 10 mg/mL
    "p/v": ("mg", "par mL", Decimal(10)),
    "m/m": ("mg", "par g", Decimal(10)),  # 1 % m/m = 10 mg/g
    "p/p": ("mg", "par g", Decimal(10)),
    "v/v": ("mL", "par mL", Decimal("0.01")),
}


@dataclass(frozen=True, slots=True)
class Strength:
    as_stated: str  # toujours conservée telle qu'exprimée
    value: Decimal | None
    unit: str | None
    basis: str | None

    @property
    def is_ambiguous(self) -> bool:
        """RG-07 : une teneur sans valeur normalisée bloque la publication."""
        return self.value is None or self.unit is None or self.basis is None


def normalise_percentage(as_stated: str, declared_basis: str | None = None) -> Strength:
    """« 10 % » + base m/v → 100 mg par mL ; sans base déclarée, la teneur reste ambiguë."""
    m = _PERCENT.match(as_stated)
    if not m:
        raise ValueError(f"pas un pourcentage : {as_stated!r}")
    basis = (m.group(2) or declared_basis or "").lower()
    if basis not in _PERCENT_BASES:
        return Strength(as_stated, None, None, None)
    unit, per, factor = _PERCENT_BASES[basis]
    value = Decimal(m.group(1).replace(",", ".")) * factor
    return Strength(as_stated, value.normalize(), unit, per)


# Teneur « valeur unité/base » (espaces, insécables compris, entre les milliers),
# par exemple 100 mg/mL, 2,5 g/kg, 500 000 UI/mL, 50 mg/comprimé.
_RATIO = re.compile(
    r"^\s*(\d+(?:[   ]\d{3})*(?:[.,]\d+)?)\s*(mg|g|µg|μg|mcg|ui|mL|ml)\s*(?:/|par\s)\s*(\S.*?)\s*$",
    re.IGNORECASE,
)
_UNITS = {"ui": "UI", "ml": "mL", "μg": "µg", "mcg": "µg"}


def parse_strength(as_stated: str) -> Strength:
    """Teneur telle qu'écrite dans une liste : « 100 mg/mL » → 100 mg par mL ; un pourcentage suit RG-07 ; toute
    autre écriture reste ambiguë (valeur conservée telle quelle, publication bloquée jusqu'à précision)."""
    if _PERCENT.match(as_stated):
        return normalise_percentage(as_stated)
    m = _RATIO.match(as_stated)
    if not m:
        return Strength(as_stated, None, None, None)
    digits = re.sub(r"[   ]", "", m.group(1)).replace(",", ".")
    unit = _UNITS.get(m.group(2).lower(), m.group(2).lower())
    basis = _UNITS.get(m.group(3).lower(), m.group(3))
    return Strength(as_stated, Decimal(digits).normalize(), unit, f"par {basis}")


@dataclass(frozen=True, slots=True)
class ActiveQuantity:
    as_labelled: Decimal
    unit: str
    as_active_entity: Decimal | None  # option : sel → base par un facteur documenté
    factor_reference: str | None


#: Contenance exprimée dans un multiple de l'unité de la teneur : 1 L = 1 000 mL, 1 kg = 1 000 g.
_CONTENT_FACTORS = {("l", "ml"): Decimal(1000), ("kg", "g"): Decimal(1000), ("g", "kg"): Decimal("0.001")}


def _unit_key(unit: str) -> str:
    """« comprimés » et « comprimé », « mL » et « ml » : même unité de contenance."""
    key = unit.strip().lower()
    return key[:-1] if len(key) > 3 and key.endswith("s") else key


def content_in(content: Decimal, content_unit: str, basis_unit: str) -> Decimal:
    """Contenance ramenée à l'unité de la teneur (« par mL » : un flacon de 1 L compte 1 000 mL)."""
    given, expected = _unit_key(content_unit), _unit_key(basis_unit)
    if given == expected:
        return content
    if (given, expected) in _CONTENT_FACTORS:
        return content * _CONTENT_FACTORS[(given, expected)]
    raise ValueError(f"contenance en {content_unit}, teneur exprimée par {basis_unit}")


def active_quantity(
    strength: Strength,
    content: Decimal,
    content_unit: str,
    active_entity_factor: Decimal | None = None,
    factor_reference: str | None = None,
) -> ActiveQuantity:
    """RG-31 : teneur × contenance ; les deux valeurs (étiquette et entité active) sont conservées."""
    if strength.is_ambiguous:
        raise ValueError("teneur ambiguë : quantité de substance active non calculable (RG-07)")
    assert strength.value is not None and strength.basis is not None and strength.unit is not None
    expected = strength.basis.removeprefix("par ").strip()
    labelled = strength.value * content_in(content, content_unit, expected)
    if active_entity_factor is not None and not factor_reference:
        raise ValueError("un facteur de conversion doit citer sa référence documentée")
    return ActiveQuantity(
        as_labelled=labelled,
        unit=strength.unit,
        as_active_entity=labelled * active_entity_factor if active_entity_factor is not None else None,
        factor_reference=factor_reference,
    )
