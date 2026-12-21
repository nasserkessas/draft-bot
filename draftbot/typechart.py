"""Type effectiveness, including immunities granted by abilities."""

from __future__ import annotations

import json
from pathlib import Path

from .pokedata import DATA, Pokemon

TYPES = [
    "bug", "dark", "dragon", "electric", "fairy", "fighting", "fire", "flying", "ghost",
    "grass", "ground", "ice", "normal", "poison", "psychic", "rock", "steel", "water",
]

# ATTACK -> {defending type: multiplier}; anything missing is 1x.
_CHART: dict[str, dict[str, float]] = {
    "normal": {"rock": .5, "steel": .5, "ghost": 0},
    "fire": {"grass": 2, "ice": 2, "bug": 2, "steel": 2, "fire": .5, "water": .5, "rock": .5, "dragon": .5},
    "water": {"fire": 2, "ground": 2, "rock": 2, "water": .5, "grass": .5, "dragon": .5},
    "electric": {"water": 2, "flying": 2, "electric": .5, "grass": .5, "dragon": .5, "ground": 0},
    "grass": {"water": 2, "ground": 2, "rock": 2, "fire": .5, "grass": .5, "poison": .5, "flying": .5,
              "bug": .5, "dragon": .5, "steel": .5},
    "ice": {"grass": 2, "ground": 2, "flying": 2, "dragon": 2, "fire": .5, "water": .5, "ice": .5, "steel": .5},
    "fighting": {"normal": 2, "ice": 2, "rock": 2, "dark": 2, "steel": 2, "poison": .5, "flying": .5,
                 "psychic": .5, "bug": .5, "fairy": .5, "ghost": 0},
    "poison": {"grass": 2, "fairy": 2, "poison": .5, "ground": .5, "rock": .5, "ghost": .5, "steel": 0},
    "ground": {"fire": 2, "electric": 2, "poison": 2, "rock": 2, "steel": 2, "grass": .5, "bug": .5,
               "flying": 0},
    "flying": {"grass": 2, "fighting": 2, "bug": 2, "electric": .5, "rock": .5, "steel": .5},
    "psychic": {"fighting": 2, "poison": 2, "psychic": .5, "steel": .5, "dark": 0},
    "bug": {"grass": 2, "psychic": 2, "dark": 2, "fire": .5, "fighting": .5, "poison": .5, "flying": .5,
            "ghost": .5, "steel": .5, "fairy": .5},
    "rock": {"fire": 2, "ice": 2, "flying": 2, "bug": 2, "fighting": .5, "ground": .5, "steel": .5},
    "ghost": {"psychic": 2, "ghost": 2, "dark": .5, "normal": 0},
    "dragon": {"dragon": 2, "steel": .5, "fairy": 0},
    "dark": {"psychic": 2, "ghost": 2, "fighting": .5, "dark": .5, "fairy": .5},
    "steel": {"ice": 2, "rock": 2, "fairy": 2, "fire": .5, "water": .5, "electric": .5, "steel": .5},
    "fairy": {"fighting": 2, "dragon": 2, "dark": 2, "fire": .5, "poison": .5, "steel": .5},
}


def _load(name: str) -> dict:
    data = json.loads((DATA / name).read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


ABILITY_IMMUNITIES: dict[str, list[str]] = _load("ability_immunities.json")
ABILITY_OVERRIDES: dict[str, str] = _load("ability_overrides.json")


def immune_types(mon: Pokemon) -> set[str]:
    """Types this Pokémon is immune to through its ability.

    If data/ability_overrides.json names an ability for this Pokémon, only that one
    counts. Otherwise any of its regular (non-hidden) abilities count.
    """
    forced = ABILITY_OVERRIDES.get(mon.slug)
    abilities = [forced] if forced else [a.name for a in mon.abilities if not a.hidden]
    return {t for a in abilities for t in ABILITY_IMMUNITIES.get(a, [])}


def effectiveness(attack: str, mon: Pokemon) -> float:
    if attack in immune_types(mon):
        return 0.0
    mult = 1.0
    for t in mon.types:
        mult *= _CHART[attack].get(t, 1.0)
    return mult
