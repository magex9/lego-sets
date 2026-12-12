"""How the re-bag sorter groups loose pieces: by size class, style and colour family.

size_class(): 0 tiny (1x1), 1 small (1x2), 2 medium (1x3, 1x4, 2x2, 2x3, 2x4),
              3 large (up to 16 studs, e.g. 4x4, 2x8, 1x6), 4 XL (bigger).
style(): a few piles that look alike on the table (brick, plate, tile, slope, wedge, ...).
family(): colour families (all the blues, all the beiges, ...) from the colour's RGB.
"""
from __future__ import annotations

import colorsys
import re

SIZES = ["Tiny", "Small", "Medium", "Large", "XL"]
SIZE_HINTS = ["1×1", "1×2", "up to 2×4", "up to 4×4", "bigger"]

# Rebrickable part category id -> style. Anything not listed is "Other".
STYLE_CATS = {
    "Brick": (11, 5, 8),                    # bricks, special bricks, Technic bricks
    "Plate": (14, 9, 1),                    # plates, special plates, baseplates
    "Tile": (19, 15),
    "Slope & curve": (3, 37),
    "Wedge": (6, 49),
    "Round & dish": (20, 21, 67),           # round bricks, cones, round plates and tiles, dishes
    "Bracket & hinge": (18,),
    "Bar & clip": (32,),
    "Peg (Technic pin)": (53,),
    "Technic connector & axle": (12, 46, 54, 26, 25),
    "Technic beam": (51, 55, 40),
    "Wheel & gear": (29, 52, 17),
    "Window & door": (16, 47),
    "Panel": (23,),
    "Minifigure": (13, 27, 59, 60, 61, 62, 63, 64, 65, 70, 71, 72, 73),
    "Plant, animal & rock": (76, 28, 74, 75, 33),
}
STYLES = list(STYLE_CATS) + ["Other"]
_CAT_STYLE = {c: s for s, cats in STYLE_CATS.items() for c in cats}
# when Rebrickable doesn't know the part: first matching word of its name
_NAME_STYLE = [
    (r"^bracket|hinge", "Bracket & hinge"),
    (r"technic pin|^pin\b", "Peg (Technic pin)"),
    (r"technic (axle|connector|bush)|^axle", "Technic connector & axle"),
    (r"liftarm|technic beam", "Technic beam"),
    (r"^wedge", "Wedge"),
    (r"slope|curved|cheese", "Slope & curve"),
    (r"^(plate|tile|brick) round|^dish|^cone", "Round & dish"),
    (r"^tile", "Tile"),
    (r"^plate", "Plate"),
    (r"brick", "Brick"),
    (r"^bar\b|clip", "Bar & clip"),
    (r"wheel|tyre|tire|gear", "Wheel & gear"),
    (r"window|door|glass|windscreen", "Window & door"),
    (r"^panel", "Panel"),
    (r"minifig|^torso|^legs|^hips|^hair|^head\b", "Minifigure"),
    (r"plant|flower|leaves|animal|rock", "Plant, animal & rock"),
]


def style(name: str, cat_id: int | None) -> str:
    # brackets are filed under "Plates Special" on Rebrickable, but they're a pile of their own
    if re.match(r"bracket", name, re.I):
        return "Bracket & hinge"
    if cat_id in _CAT_STYLE:
        return _CAT_STYLE[cat_id]
    for rx, s in _NAME_STYLE:
        if re.search(rx, name, re.I):
            return s
    return "Other"


_FOOT = re.compile(r"(\d+)\s*x\s*(\d+)(?!\s*/)")          # "2 x 4", not the "2/3" of "1 x 1 x 2/3"
_LONG = re.compile(r"\b(?:Bar|Axle|Beam|Liftarm)\D{0,20}?(\d+)L?\b|\b(\d+)L\b", re.I)


def footprint(name: str) -> tuple[int, int] | None:
    """Studs across x along, from names like "Plate 2 x 4" or "Bracket 1 x 2 - 2 x 2" (the bigger one)."""
    name = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", name)
    feet = [tuple(sorted((int(a), int(b)))) for a, b in _FOOT.findall(name)]
    if feet:
        return max(feet, key=lambda f: f[0] * f[1])
    if m := _LONG.search(name):
        n = int(m.group(1) or m.group(2))
        if 0 < n < 40:
            return (1, n)
    return None


# no footprint in the name: judge by the longer side of its picture in the booklet's parts
# index (pt; every part is drawn at one scale there). Limits fitted on parts with a footprint.
PIC_LIMITS = (15, 20, 34, 55)


_TALL = re.compile(r"\d+\s*x\s*\d+\s*x\s*(\d+)(?!\s*/)")   # "1 x 1 x 5": 5 bricks tall


def size_class(name: str, pic_size: list[float] | None) -> int | None:
    f = footprint(name)
    if f:
        a, b = f
        if (a, b) == (1, 1):
            c = 0
        elif (a, b) == (1, 2):
            c = 1
        elif b <= 4 and a * b <= 8:
            c = 2
        elif b <= 8 and a * b <= 16:
            c = 3
        else:
            c = 4
        tall = _TALL.search(re.sub(r"\[[^\]]*\]|\([^)]*\)", "", name))
        return min(4, c + 1) if tall and int(tall.group(1)) >= 3 else c   # pillars, tall walls
    if pic_size:
        side = max(pic_size)
        return next((i for i, lim in enumerate(PIC_LIMITS) if side <= lim), 4)
    return None


FAMILIES = ["Black", "Greys", "White", "Beige & tan", "Browns", "Reds", "Oranges", "Yellows",
            "Greens", "Blues", "Pinks & purples", "Transparent", "Metallic", "Other"]


def family(name: str | None, hexcol: str | None) -> str:
    n = (name or "").lower()
    if "trans" in n:
        return "Transparent"
    if re.search(r"metallic|silver|gold|chrome|pearl", n):
        return "Metallic"
    if "glow" in n:
        return "White"
    if not hexcol or not re.fullmatch(r"#[0-9a-fA-F]{6}", hexcol):
        return "Other"
    r, g, b = (int(hexcol[i:i + 2], 16) for i in (1, 3, 5))
    if max(r, g, b) < 40:
        return "Black"
    if max(r, g, b) - min(r, g, b) < 20:
        return "White" if min(r, g, b) > 235 else "Greys"
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    h *= 360
    if 10 <= h < 56:                                   # the warm earthy band
        if l < 0.4:
            return "Browns"
        if s < 0.62 or l > 0.75:                     # pale or dull: tan, nougat, sand
            return "Beige & tan"
        return "Oranges" if h < 42 else "Yellows"
    if 56 <= h < 70:
        return "Yellows" if s > 0.5 else "Greens"
    if 70 <= h < 165:
        return "Greens"
    if 165 <= h < 240:
        return "Blues"
    if 240 <= h < 330:
        return "Pinks & purples"
    return "Pinks & purples" if l > 0.6 else "Reds"
