"""Useful-move categories for a team, computed the same way as Techno's Prep Doc.

data/moves.json holds, for each format the doc supports, the doc's own pre-computed
category tables: ordered [Pokémon, move] pairs. The doc's Moves tab keeps every pair
whose Pokémon is on the team, in table order; this does the same.
VGC Support and Speed Control are left out on purpose.
"""

from __future__ import annotations

import json
import os

from .pokedata import DATA

_RAW = json.loads((DATA / "moves.json").read_text(encoding="utf-8"))
FORMATS: dict[str, dict[str, list[list[str]]]] = {k: v for k, v in _RAW.items() if not k.startswith("_")}
FORMAT = os.getenv("MOVES_FORMAT", "Gen 9 NatDex")
if FORMAT not in FORMATS:
    raise SystemExit(f"MOVES_FORMAT={FORMAT!r} is not one of: {', '.join(FORMATS)}")


def team_moves(entries) -> dict[str, list[tuple[object, str]]]:
    """Category -> [(entry, move)] for every category, empty ones included."""
    by_name = {}
    for e in entries:
        by_name.setdefault(e.mon.display if e.mon else e.member.name, e)
    return {
        cat: [(by_name[mon], move) for mon, move in pairs if mon in by_name]
        for cat, pairs in FORMATS[FORMAT].items()
    }
