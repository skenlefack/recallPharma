"""Présentations d'un produit (EXF-REF-03) et quantité de substance active de chacune (RG-31)."""

from __future__ import annotations

from decimal import Decimal

from recallpharma.api import schemas as s
from recallpharma.db import models as m
from recallpharma.domain.strength import Strength, active_quantity


def plain(value: Decimal) -> Decimal:
    """5000.00000000 → 5000 ; 2.50000000 → 2.5 (sans notation scientifique)."""
    return value.quantize(Decimal(1)) if value == value.to_integral_value() else value.normalize()


def presentation_out(p: m.Presentation) -> s.PresentationOut:
    """RG-31 : une quantité par substance de la composition ; un calcul impossible est expliqué, jamais deviné."""
    quantities = []
    for comp in p.product.components:
        strength = Strength(comp.strength_as_stated, comp.strength_value, comp.strength_unit, comp.strength_basis)
        try:
            q = active_quantity(strength, p.pack_size_value, p.pack_size_unit)
        except ValueError as e:
            notice = (
                "Teneur ambiguë : quantité non calculable (RG-07)"
                if strength.is_ambiguous
                else f"Quantité non calculable : {e}"
            )
            quantities.append(
                s.ActiveQuantityOut(substance=comp.substance.inn_name, as_labelled=None, unit=None, notice=notice)
            )
            continue
        quantities.append(
            s.ActiveQuantityOut(
                substance=comp.substance.inn_name, as_labelled=plain(q.as_labelled), unit=q.unit, notice=None
            )
        )
    return s.PresentationOut(
        id=p.id,
        container=p.container,
        pack_size_value=plain(p.pack_size_value),
        pack_size_unit=p.pack_size_unit,
        quantities=quantities,
    )
