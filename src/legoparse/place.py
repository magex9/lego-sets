"""Index parts that no step callout accounts for.

These are mostly minifigure pieces: LEGO draws minifigures on bag-start pages without "Nx"
counts, so nothing reliably ties each piece to a bag. They are listed with bag = None so the
checklist still adds up to the index total.
"""
from __future__ import annotations

from .layout import IndexEntry


def leftovers(index: list[IndexEntry], used: dict) -> list[tuple[str, int]]:
    out = []
    for e in index:
        r = e.qty - used.get(e.element_id, 0)
        if r > 0:
            out.append((e.element_id, r))
    return out
