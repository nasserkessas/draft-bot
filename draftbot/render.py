"""Pillow renderers for the /matchup and /types graphics.

Layout, colours, fonts and the Weak formula follow Techno's Prep Doc. Colours are sampled
from screenshots of the doc.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .pokedata import ROOT, Pokemon
from .teams import Team, TeamMember
from .typechart import TYPES, effectiveness

FONTS = ROOT / "assets" / "fonts"
BG = "#262626"
FRAME = "#000000"
WHITE = "#efefef"
BLACK = "#000000"


@lru_cache(maxsize=None)
def font(family: str, weight: str, size: int) -> ImageFont.FreeTypeFont:
    """family: 'Exo2', 'Exo2-Italic' or 'Cabin'; weight: a variation name such as 'Bold'."""
    f = ImageFont.truetype(str(FONTS / f"{family}.ttf"), size)
    f.set_variation_by_name(weight)
    return f


def text_center(draw, box, text, fnt, fill=BLACK):
    x0, y0, x1, y1 = box
    draw.text(((x0 + x1) / 2, (y0 + y1) / 2), text, font=fnt, fill=fill, anchor="mm")


def lerp_color(c0: str, c1: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def _scale(img: Image.Image, factor: float) -> Image.Image:
    """Scale pixel art: whole-number nearest-neighbour step first so it stays crisp."""
    w, h = img.size
    step = max(1, int(factor + 0.999))
    if step > 1:
        img = img.resize((w * step, h * step), Image.NEAREST)
    return img.resize((max(1, round(w * factor)), max(1, round(h * factor))), Image.LANCZOS)


def paste_sprite_uniform(canvas: Image.Image, sprite: Image.Image | None, box, canvas_px: int):
    """Scale the sprite's full canvas so that every 96px sprite ends up the same scale."""
    if sprite is None:
        return
    x0, y0, x1, y1 = box
    factor = canvas_px / max(sprite.size)
    img = _scale(sprite, factor)
    canvas.alpha_composite(img, (x0 + (x1 - x0 - img.width) // 2, y0 + (y1 - y0 - img.height) // 2))


def paste_icon(canvas: Image.Image, sprite: Image.Image | None, box, zoom: float = 1.3, inset: int = 1):
    """Small icon, like the prep doc: trim transparent padding, zoom the sprite so it fills
    the cell, and cut off whatever would spill past the cell's border."""
    if sprite is None:
        return
    if bbox := sprite.getbbox():
        sprite = sprite.crop(bbox)
    x0, y0, x1, y1 = box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset
    bw, bh = x1 - x0, y1 - y0
    img = _scale(sprite, min(bw / sprite.width, bh / sprite.height) * zoom)
    left, top = max(0, (img.width - bw) // 2), max(0, (img.height - bh) // 2)
    img = img.crop((left, top, left + min(bw, img.width), top + min(bh, img.height)))
    canvas.alpha_composite(img, (x0 + (bw - img.width) // 2, y0 + (bh - img.height) // 2))


@dataclass
class Entry:
    member: TeamMember
    mon: Pokemon | None

    @property
    def name(self) -> str:
        return self.mon.display if self.mon else self.member.name

    @property
    def label(self) -> str:
        tag = " (T)" if self.member.tera_captain else ""
        tag += " (Z)" if self.member.z_captain else ""
        return self.name + tag

    @property
    def sprite(self):
        return self.mon.sprite() if self.mon else None


# ============================================================================ /matchup

SIDES = {
    "you": dict(header="#23547e", cell="#a4d7f8", label="#62aee5", speed=("#a5d7f9", "#246da5")),
    "opp": dict(header="#841b0f", cell="#f0aea8", label="#d9665d", speed=("#efaba7", "#af1c0e")),
}
TERA = dict(cell="#eadb82", label="#e1c441")
ZCAP = dict(cell="#99dc7f", label="#66c042")
SPEED_MAX = 200  # top of the speed colour scale, as in the doc

COLS, CELL_W, SPRITE_H, LABEL_H = 3, 134, 124, 30
CELL_H = SPRITE_H + LABEL_H
HEADER_H, ICON_W, NUM_W, SPEED_ROW_H = 40, 44, 50, 31
SPEED_W = ICON_W + NUM_W
GAP = 4
LABEL_MAX, LABEL_MIN = 16, 10


def _label_font(draw, entries: list[Entry]) -> ImageFont.FreeTypeFont:
    """One font size for every label: the biggest that fits the longest one."""
    for size in range(LABEL_MAX, LABEL_MIN - 1, -1):
        if all(draw.textlength(e.label, font=font("Cabin", "Bold", size)) <= CELL_W - 8 for e in entries):
            return size
    return LABEL_MIN


def _team_panel(canvas, draw, entries: list[Entry], x: int, y: int, side: str, size: int):
    colors = SIDES[side]
    for i, e in enumerate(entries):
        cx = x + (i % COLS) * CELL_W
        cy = y + (i // COLS) * CELL_H
        theme = TERA if e.member.tera_captain else ZCAP if e.member.z_captain else colors
        draw.rectangle((cx, cy, cx + CELL_W - 1, cy + SPRITE_H - 1), fill=theme["cell"])
        draw.rectangle((cx, cy + SPRITE_H, cx + CELL_W - 1, cy + CELL_H - 1), fill=theme["label"])
        paste_sprite_uniform(canvas, e.sprite, (cx, cy, cx + CELL_W, cy + SPRITE_H), canvas_px=120)
        captain = e.member.tera_captain or e.member.z_captain
        fnt = font("Cabin", "Bold" if captain else "Medium", size)
        text_center(draw, (cx, cy + SPRITE_H, cx + CELL_W, cy + CELL_H), e.label, fnt)
        if e.mon is None:
            text_center(draw, (cx, cy, cx + CELL_W, cy + SPRITE_H), "?", font("Exo2", "Bold", 48), "#555555")


def _speed_column(canvas, draw, entries: list[Entry], x: int, y: int, side: str):
    colors = SIDES[side]
    lo, hi = colors["speed"]
    ranked = sorted(entries, key=lambda e: e.mon.speed if e.mon else -1, reverse=True)
    num_font = font("Exo2-Italic", "Bold Italic", 20)
    for i, e in enumerate(ranked):
        ry = y + i * SPEED_ROW_H
        draw.rectangle((x, ry, x + ICON_W - 1, ry + SPEED_ROW_H - 1), fill=colors["label"])
        paste_icon(canvas, e.sprite, (x, ry, x + ICON_W, ry + SPEED_ROW_H))
        nx = x + ICON_W
        speed = e.mon.speed if e.mon else 0
        draw.rectangle((nx, ry, nx + NUM_W - 1, ry + SPEED_ROW_H - 1), fill=lerp_color(lo, hi, speed / SPEED_MAX))
        draw.text((nx + NUM_W - 6, ry + SPEED_ROW_H / 2), str(speed) if e.mon else "?",
                  font=num_font, fill=BLACK, anchor="rm")


def render_matchup(you: Team, you_entries: list[Entry], opp: Team, opp_entries: list[Entry]) -> io.BytesIO:
    rows = max(-(-len(you_entries) // COLS), -(-len(opp_entries) // COLS), 1)
    panel_w = COLS * CELL_W
    speed_h = max(len(you_entries), len(opp_entries)) * SPEED_ROW_H
    width = panel_w * 2 + SPEED_W * 2 + GAP * 3
    height = HEADER_H + max(rows * CELL_H, speed_h)
    canvas = Image.new("RGBA", (width, height), BG)
    draw = ImageDraw.Draw(canvas)
    size = _label_font(draw, you_entries + opp_entries)

    x_you, x_spd1 = 0, panel_w + GAP
    x_spd2 = x_spd1 + SPEED_W + GAP
    x_opp = x_spd2 + SPEED_W + GAP
    for x, w, side, title in (
        (x_you, panel_w, "you", you.coach),
        (x_spd1, SPEED_W, "you", "Speed"),
        (x_spd2, SPEED_W, "opp", "Tiers"),
        (x_opp, panel_w, "opp", opp.coach),
    ):
        draw.rectangle((x, 0, x + w - 1, HEADER_H - 1), fill=SIDES[side]["header"])
        text_center(draw, (x, 0, x + w, HEADER_H), title, font("Exo2", "Bold", 24 if w > SPEED_W else 20), WHITE)

    _team_panel(canvas, draw, you_entries, x_you, HEADER_H, "you", size)
    _team_panel(canvas, draw, opp_entries, x_opp, HEADER_H, "opp", size)
    _speed_column(canvas, draw, you_entries, x_spd1, HEADER_H, "you")
    _speed_column(canvas, draw, opp_entries, x_spd2, HEADER_H, "opp")
    return _png(canvas)


# ============================================================================ /types

TYPE_COLORS = {
    "bug": "#b8e36c", "dark": "#7c7876", "dragon": "#7d8bf7", "electric": "#ead560", "fairy": "#eab6fa",
    "fighting": "#c3605c", "fire": "#e6924f", "flying": "#afcaf3", "ghost": "#8b7dbe", "grass": "#84d275",
    "ground": "#dcb689", "ice": "#8ae0eb", "normal": "#d0d0d0", "poison": "#c76fe5", "psychic": "#e173b3",
    "rock": "#bf8a33", "steel": "#b1b0c9", "water": "#5d90f7",
}
TYPE_ABBR = {
    "bug": "Bug", "dark": "Dark", "dragon": "Drag", "electric": "Elec", "fairy": "Fairy", "fighting": "Fight",
    "fire": "Fire", "flying": "Fly", "ghost": "Ghs", "grass": "Gras", "ground": "Grd", "ice": "Ice",
    "normal": "Nrm", "poison": "Psn", "psychic": "Psy", "rock": "Rock", "steel": "Steel", "water": "Wtr",
}
RED, DARK_RED, YELLOW, GREEN, DARK_GREEN = "#e2615c", "#841b0f", "#e9df69", "#89d679", "#32711f"
MULT_FILL = {
    8: RED, 4: DARK_RED, 2: RED, 1: "#434343",
    0.5: GREEN, 0.25: DARK_GREEN, 0.125: "#27e6d8", 0: "#173a0d",
}
TITLE_FILL = "#62cc76"
DARK_FILLS = {DARK_RED, DARK_GREEN, MULT_FILL[0], "#23547e", "#841b0f"}


def text_on(fill: str) -> str:
    """As in the doc: black text, except white on the dark reds/greens and header blues."""
    return WHITE if fill in DARK_FILLS else BLACK
SLOTS = 12  # the doc always shows 12 rows
T_FIRST_W, T_CELL_W, T_ROW_H, T_HDR_H, T_TITLE_H = 56, 36, 29, 26, 30
BORDER = 3


def weak_score(column: list[float]) -> int:
    """The 'Weak' row formula from Techno's Prep Doc, for one attacking type."""
    n = lambda m: column.count(m)
    resists = n(0) + n(0.5) + n(0.25) + n(0.125)
    score = -2 if resists == 0 else -1 if resists == 1 else 0
    score += n(0.5) + 2 * n(0.25) + 2 * n(0.125) + 2 * n(0)
    score -= n(2) + 2 * n(4) + 2 * n(8)
    return score


def _weak_fill(v: int) -> str:
    if v < -2:
        return DARK_RED
    if v < 0:
        return RED
    if v == 0:
        return YELLOW
    return GREEN if v <= 3 else DARK_GREEN


def _stab_fill(v: int) -> str:
    return {1: GREEN, 2: YELLOW}.get(v, RED)


def render_types(team: Team, entries: list[Entry]) -> io.BytesIO:
    slots = max(SLOTS, len(entries))
    grid_w = T_FIRST_W + T_CELL_W * len(TYPES)
    sep = 6
    inner_h = T_TITLE_H + T_HDR_H + slots * T_ROW_H + sep + 2 * T_ROW_H
    width, height = grid_w + 2 * BORDER, inner_h + 2 * BORDER + 2
    canvas = Image.new("RGBA", (width, height), FRAME)
    draw = ImageDraw.Draw(canvas)
    ox, oy = BORDER, BORDER

    def box(col: int, y: int, h: int):
        x = ox if col < 0 else ox + T_FIRST_W + col * T_CELL_W
        w = T_FIRST_W if col < 0 else T_CELL_W
        return (x, y, x + w, y + h)

    def cell(b, fill, text=None, fnt=None, fg=None, grid=True):
        x0, y0, x1, y1 = b
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=fill, outline=BG if grid else None)
        if text is not None:
            text_center(draw, b, text, fnt, fg or text_on(fill))

    # Title
    title = f"Detailed Type Matchups: {team.coach}"
    cell((ox, oy, ox + grid_w, oy + T_TITLE_H), TITLE_FILL, title, font("Exo2", "Bold", 18), BLACK, grid=False)
    y = oy + T_TITLE_H + 2

    # Header row
    cell(box(-1, y, T_HDR_H), "#23547e", "Team", font("Exo2", "Bold", 16))
    for j, t in enumerate(TYPES):
        cell(box(j, y, T_HDR_H), TYPE_COLORS[t], TYPE_ABBR[t], font("Cabin", "SemiBold", 14), BLACK, grid=False)
    y += T_HDR_H

    num = font("Exo2", "Bold", 15)
    columns: dict[str, list[float]] = {t: [] for t in TYPES}
    stab = dict.fromkeys(TYPES, 0)
    for i in range(slots):
        ry = y + i * T_ROW_H
        draw.rectangle((ox, ry, ox + T_FIRST_W - 1, ry + T_ROW_H - 1), fill="#62aee5")
        e = entries[i] if i < len(entries) else None
        if e is not None:
            paste_icon(canvas, e.sprite, (ox, ry, ox + T_FIRST_W, ry + T_ROW_H))
            if e.mon is None:
                text_center(draw, box(-1, ry, T_ROW_H), "?", num, BLACK)
            else:
                for t in e.mon.types:
                    stab[t] += 1
        for j, t in enumerate(TYPES):
            if e is None or e.mon is None:
                cell(box(j, ry, T_ROW_H), BG, grid=False)
                continue
            m = effectiveness(t, e.mon)
            columns[t].append(m)
            cell(box(j, ry, T_ROW_H), MULT_FILL[m], None if m == 1 else f"{m:g}", num)
    y += slots * T_ROW_H
    draw.rectangle((ox, y, ox + grid_w - 1, y + sep - 1), fill=FRAME)
    y += sep

    for label, values, fill in (
        ("STAB", [stab[t] for t in TYPES], _stab_fill),
        ("Weak", [weak_score(columns[t]) for t in TYPES], _weak_fill),
    ):
        cell(box(-1, y, T_ROW_H), "#23547e", label, font("Exo2", "Bold", 16))
        for j, v in enumerate(values):
            cell(box(j, y, T_ROW_H), fill(v), str(v), font("Exo2", "Bold", 17))
        y += T_ROW_H
    return _png(canvas)




# ============================================================================ /speed

ROW_A, ROW_B = "#a4d7f8", "#cae9fc"  # alternating row colours
SPRITE_COL = "#62aee5"
HEADER_BLUE = "#23547e"
# The doc's Spe colour scale: 30 red -> 85 yellow -> 140 cyan.
SPE_SCALE = ((30, "#e2615c"), (85, "#ebe267"), (140, "#6ae3ef"))
S_SPRITE_W, S_NAME_W, S_SPE_W, S_NUM_W, S_ROW_H, S_TITLE_H, S_HDR_H = 60, 176, 46, 50, 34, 34, 32


def spe_color(base: int) -> str:
    (lo, c_lo), (mid, c_mid), (hi, c_hi) = SPE_SCALE
    if base <= mid:
        return lerp_color(c_lo, c_mid, (base - lo) / (mid - lo))
    return lerp_color(c_mid, c_hi, (base - mid) / (hi - mid))


def speed_stats(base: int) -> tuple[int, int, int]:
    """Level 100, 31 IVs: 0 EVs, 252 EVs, 252 EVs + positive nature (as in the doc)."""
    return base * 2 + 36, base * 2 + 99, int((base * 2 + 99) * 1.1)


def _captain_theme(member: TeamMember) -> dict | None:
    return TERA if member.tera_captain else ZCAP if member.z_captain else None


def render_speed(team: Team, entries: list[Entry]) -> io.BytesIO:
    ranked = sorted(entries, key=lambda e: e.mon.speed if e.mon else -1, reverse=True)
    grid_w = S_SPRITE_W + S_NAME_W + S_SPE_W + 3 * S_NUM_W
    width = grid_w + 2 * BORDER
    height = 2 * BORDER + S_TITLE_H + 2 + S_HDR_H + len(ranked) * S_ROW_H
    canvas = Image.new("RGBA", (width, height), FRAME)
    draw = ImageDraw.Draw(canvas)
    ox, y = BORDER, BORDER

    def rect(x, y, w, h, fill, text=None, fnt=None, fg=BLACK, align="c"):
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=fill, outline=BG)
        if text is not None:
            if align == "l":
                draw.text((x + 8, y + h / 2), text, font=fnt, fill=fg, anchor="lm")
            else:
                text_center(draw, (x, y, x + w, y + h), text, fnt, fg)

    draw.rectangle((ox, y, ox + grid_w - 1, y + S_TITLE_H - 1), fill=TITLE_FILL)
    text_center(draw, (ox, y, ox + grid_w, y + S_TITLE_H), f"Speed Tiers - {team.coach}", font("Exo2", "Bold", 20), BLACK)
    y += S_TITLE_H + 2

    hdr = font("Exo2", "Bold", 16)
    rect(ox, y, S_SPRITE_W + S_NAME_W, S_HDR_H, HEADER_BLUE, "Team", hdr, WHITE)
    x = ox + S_SPRITE_W + S_NAME_W
    for label, w in (("Spe", S_SPE_W), ("0", S_NUM_W), ("252", S_NUM_W), ("252+", S_NUM_W)):
        rect(x, y, w, S_HDR_H, HEADER_BLUE, label, hdr, WHITE)
        x += w
    y += S_HDR_H

    size = min(_label_font(draw, ranked), 17)
    num = font("Exo2", "SemiBold", 17)
    for i, e in enumerate(ranked):
        band = ROW_A if i % 2 == 0 else ROW_B
        theme = _captain_theme(e.member)
        x = ox
        rect(x, y, S_SPRITE_W, S_ROW_H, theme["label"] if theme else SPRITE_COL)
        paste_icon(canvas, e.sprite, (x, y, x + S_SPRITE_W, y + S_ROW_H))
        x += S_SPRITE_W
        captain = theme is not None
        rect(x, y, S_NAME_W, S_ROW_H, theme["cell"] if theme else band, e.label,
             font("Cabin", "Bold" if captain else "Medium", size), align="l")
        x += S_NAME_W
        if e.mon:
            rect(x, y, S_SPE_W, S_ROW_H, spe_color(e.mon.speed), str(e.mon.speed), num)
            values = speed_stats(e.mon.speed)
        else:
            rect(x, y, S_SPE_W, S_ROW_H, band, "?", num)
            values = ("?", "?", "?")
        x += S_SPE_W
        for v in values:
            rect(x, y, S_NUM_W, S_ROW_H, band, str(v), num)
            x += S_NUM_W
        y += S_ROW_H
    return _png(canvas)


# ============================================================================ /moves

M_ICON_W, M_MOVE_W, M_ROW_H, M_CAT_H = 40, 128, 30, 34
MOVE_COLORS: dict[str, str] = {
    k: v for k, v in json.loads((ROOT / "data" / "move_colors.json").read_text(encoding="utf-8")).items()
    if not k.startswith("_")
}


def render_moves(team: Team, entries: list[Entry], categories: dict[str, list[tuple[Entry, str]]]) -> io.BytesIO:
    """categories: category name -> [(team member, move)] in display order."""
    col_w = M_ICON_W + M_MOVE_W
    n_rows = max([len(v) for v in categories.values()] + [1])
    grid_w = col_w * len(categories)
    width = grid_w + 2 * BORDER
    height = 2 * BORDER + S_TITLE_H + 2 + M_CAT_H + n_rows * M_ROW_H
    canvas = Image.new("RGBA", (width, height), FRAME)
    draw = ImageDraw.Draw(canvas)
    ox, y0 = BORDER, BORDER

    draw.rectangle((ox, y0, ox + grid_w - 1, y0 + S_TITLE_H - 1), fill=TITLE_FILL)
    text_center(draw, (ox, y0, ox + grid_w, y0 + S_TITLE_H), f"{team.coach}'s Moves", font("Exo2", "Bold", 20), BLACK)
    y0 += S_TITLE_H + 2

    cat_font = font("Exo2", "Bold", 15)
    move_font = font("Cabin", "Medium", 15)
    for j, (cat, rows) in enumerate(categories.items()):
        x = ox + j * col_w
        draw.rectangle((x, y0, x + col_w - 1, y0 + M_CAT_H - 1), fill=HEADER_BLUE, outline=BG)
        text_center(draw, (x, y0, x + col_w, y0 + M_CAT_H), cat, cat_font, WHITE)
        for i in range(n_rows):
            y = y0 + M_CAT_H + i * M_ROW_H
            if i >= len(rows):
                draw.rectangle((x, y, x + col_w - 1, y + M_ROW_H - 1), fill=BG)
                continue
            e, move = rows[i]
            theme = _captain_theme(e.member)
            band = ROW_A if i % 2 == 0 else ROW_B
            draw.rectangle((x, y, x + M_ICON_W - 1, y + M_ROW_H - 1), fill=theme["label"] if theme else SPRITE_COL,
                           outline=BG)
            paste_icon(canvas, e.sprite, (x, y, x + M_ICON_W, y + M_ROW_H))
            fill = MOVE_COLORS.get(move, band)  # coloured by the move's type, as in the doc
            draw.rectangle((x + M_ICON_W, y, x + col_w - 1, y + M_ROW_H - 1), fill=fill, outline=BG)
            fnt = move_font
            if draw.textlength(move, font=fnt) > M_MOVE_W - 10:
                fnt = font("Cabin", "Medium", 13)
            draw.text((x + M_ICON_W + 7, y + M_ROW_H / 2), move, font=fnt, fill=BLACK, anchor="lm")
    return _png(canvas)


def _png(img: Image.Image) -> io.BytesIO:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf
