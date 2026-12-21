"""Pokémon data: types, base speed and abilities from PokéAPI; sprites and display names
from the Dex tab of Techno's Prep Doc (data/dex_names.json), with sprites served by
Pokémon Showdown's gen5 sprite set.

Lookups and sprites are cached on disk in data/cache/ since Pokémon data never changes.
"""

from __future__ import annotations

import asyncio
import difflib
import io
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import aiohttp
from PIL import Image

API = "https://pokeapi.co/api/v2"
PS_SPRITES = "https://play.pokemonshowdown.com/sprites/gen5/{}.png"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
SPRITES = CACHE / "sprites"
CACHE_FILE = CACHE / "pokemon_v2.json"
INDEX_FILE = CACHE / "pokemon_index.json"

DEFAULT_FORMS = {"incarnate", "ordinary", "altered", "land", "normal", "standard", "average", "50"}
REGIONS = {"alolan": "alola", "galarian": "galar", "hisuian": "hisui", "paldean": "paldea"}


@dataclass
class Ability:
    name: str
    hidden: bool


@dataclass
class Pokemon:
    query: str  # name as written by the coach
    display: str  # short display name, e.g. "Ogerpon-C"
    slug: str  # PokéAPI pokemon slug
    types: list[str]
    speed: int
    abilities: list[Ability]
    sprite_path: Path | None

    def sprite(self) -> Image.Image | None:
        if self.sprite_path and self.sprite_path.exists():
            return Image.open(self.sprite_path).convert("RGBA")
        return None


def _load_json(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if not k.startswith("_")}
    return data


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _ascii(s).lower())


def to_slug(name: str) -> str:
    """'Mega Charizard X' -> 'charizard-mega-x', 'Hisuian Electrode' -> 'electrode-hisui'."""
    s = _ascii(name).lower().replace("♀", "-f").replace("♂", "-m")
    s = re.sub(r"['’.:]", "", s)
    words = [w for w in re.split(r"[\s_]+", s.strip()) if w]
    if not words:
        return ""
    if words[0] in REGIONS and len(words) > 1:
        words = [words[1], REGIONS[words[0]], *words[2:]]
    elif words[0] in ("mega", "primal") and len(words) > 1:
        words = [words[1], words[0], *words[2:]]
    return re.sub(r"-+", "-", "-".join(words)).strip("-")


class Dex:
    """Display names and Showdown sprite ids from Techno's Prep Doc."""

    def __init__(self) -> None:
        names: dict[str, str] = _load_json(DATA / "dex_names.json", {})
        self.by_key: dict[str, tuple[str, str]] = {}
        for display, ps in names.items():
            self.by_key.setdefault(norm(display), (display, ps))
        for display, ps in names.items():
            self.by_key.setdefault(norm(ps), (display, ps))

    def find(self, name: str) -> tuple[str, str] | None:
        for key in (norm(name), norm(to_slug(name))):
            if key in self.by_key:
                return self.by_key[key]
        # "Ogerpon-Cornerstone" -> "Ogerpon-C", "Landorus-Therian" -> "Landorus-T"
        if "-" in name:
            base, _, form = name.rpartition("-")
            if form and (hit := self.by_key.get(norm(f"{base}-{form[0]}"))):
                return hit
            # "Urshifu-Single-Strike" -> "Urshifu-S"
            first, _, rest = name.partition("-")
            if rest and (hit := self.by_key.get(norm(f"{first}-{rest[0]}"))):
                return hit
            # Default forms the doc lists under the bare name ("Landorus-Incarnate" -> "Landorus").
            if form.lower() in DEFAULT_FORMS and (hit := self.by_key.get(norm(base))):
                return hit
        return None


class PokeData:
    def __init__(self) -> None:
        self._cache: dict = _load_json(CACHE_FILE, {})
        self._aliases: dict = {k.lower(): v for k, v in _load_json(DATA / "aliases.json", {}).items()}
        self.dex = Dex()
        self._index: list[str] | None = None
        self._session: aiohttp.ClientSession | None = None
        self._lock = asyncio.Lock()
        self._sem = asyncio.Semaphore(6)

    async def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=20),
                headers={"User-Agent": "draft-league-discord-bot"},
            )
        return self._session

    async def close(self) -> None:
        if self._session:
            await self._session.close()

    async def _get_json(self, url: str) -> dict | None:
        async with self._sem:
            async with (await self._http()).get(url) as r:
                if r.status == 404:
                    return None
                r.raise_for_status()
                return await r.json()

    async def _get_bytes(self, url: str) -> bytes | None:
        async with self._sem:
            async with (await self._http()).get(url) as r:
                return await r.read() if r.status == 200 else None

    async def _pokemon_index(self) -> list[str]:
        if self._index is None:
            self._index = _load_json(INDEX_FILE, None)
            if not self._index:
                data = await self._get_json(f"{API}/pokemon?limit=100000")
                self._index = [p["name"] for p in data["results"]]
                _save_json(INDEX_FILE, self._index)
        return self._index

    async def _exact(self, slug: str) -> dict | None:
        """A /pokemon record for slug, or for the default form of species slug."""
        if not slug:
            return None
        if data := await self._get_json(f"{API}/pokemon/{slug}"):
            return data
        if species := await self._get_json(f"{API}/pokemon-species/{slug}"):
            default = next(v for v in species["varieties"] if v["is_default"])
            return await self._get_json(f"{API}/pokemon/{default['pokemon']['name']}")
        return None

    async def _loose(self, slug: str) -> dict | None:
        index = await self._pokemon_index()
        # Partial form name (ogerpon-cornerstone -> ogerpon-cornerstone-mask).
        prefixed = sorted((n for n in index if n.startswith(slug + "-")), key=len)
        if prefixed:
            return await self._get_json(f"{API}/pokemon/{prefixed[0]}")
        close = difflib.get_close_matches(slug, index, n=1, cutoff=0.85)  # typos
        if close:
            return await self._get_json(f"{API}/pokemon/{close[0]}")
        return None

    async def _resolve(self, name: str, ps_id: str | None) -> dict | None:
        slug = to_slug(name)
        alias = self._aliases.get(slug) or self._aliases.get(name.lower())
        if alias:
            return await self._exact(alias)
        # The doc's Showdown id often names the form directly (terapagos-terastal, palafin-hero).
        return (
            (await self._exact(ps_id) if ps_id else None)
            or await self._exact(slug)
            or await self._loose(slug)
        )

    async def _download_sprite(self, url: str, path: Path) -> Path | None:
        if path.exists():
            return path
        raw = await self._get_bytes(url)
        if not raw:
            return None
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
        return path

    async def _sprite(self, ps_id: str | None, data: dict) -> Path | None:
        if ps_id and (p := await self._download_sprite(PS_SPRITES.format(ps_id), SPRITES / "ps" / f"{ps_id}.png")):
            return p
        url = data["sprites"].get("front_default")
        if url:
            return await self._download_sprite(url, SPRITES / "api" / f"{data['name']}.png")
        return None

    async def get(self, name: str) -> Pokemon | None:
        key = norm(name)
        rec = self._cache.get(key)
        if rec is None:
            hit = self.dex.find(name)
            display, ps_id = hit if hit else (name, None)
            data = await self._resolve(name, ps_id)
            if data is None:
                return None
            sprite = await self._sprite(ps_id, data)
            rec = {
                "display": display,
                "slug": data["name"],
                "types": [t["type"]["name"] for t in sorted(data["types"], key=lambda t: t["slot"])],
                "speed": next(s["base_stat"] for s in data["stats"] if s["stat"]["name"] == "speed"),
                "abilities": [
                    {"name": a["ability"]["name"], "hidden": a["is_hidden"]} for a in data["abilities"]
                ],
                "sprite": str(sprite.relative_to(SPRITES)) if sprite else None,
            }
            async with self._lock:
                self._cache[key] = rec
                _save_json(CACHE_FILE, self._cache)
        return Pokemon(
            query=name,
            display=rec["display"],
            slug=rec["slug"],
            types=rec["types"],
            speed=rec["speed"],
            abilities=[Ability(a["name"], a["hidden"]) for a in rec["abilities"]],
            sprite_path=SPRITES / rec["sprite"] if rec["sprite"] else None,
        )

    async def get_many(self, names: list[str]) -> list[Pokemon | None]:
        return list(await asyncio.gather(*(self.get(n) for n in names)))
