"""Build dist/: index.html listing every set, and per set an overview page plus
instructions (slideshow), quick checklist, full checklist and re-bag sorter.

The per-set pages are small HTML shells; assets/app.js renders them from sets/<n>/data.js.
Data is loaded with a <script> tag (not fetch) so the site also works opened from disk.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
from html import escape
from pathlib import Path

import pymupdf

from . import revision, sorting
from .brickset import Brickset
from .ldraw import LDraw, candidates, extent
from . import clearbg

STATIC = Path(__file__).parent / "static"
SECTIONS = [
    ("instructions", "Builder", "Step-by-step slideshow with upcoming steps along the bottom."),
    ("checklist-short", "Bags", "Compact, printable parts list per bag. Fits on as few pages as possible."),
    ("checklist-full", "Full", "Every part, step by step, with names, colours and IDs. Ticks are saved."),
    ("rebag", "Filters", "Look up a loose piece and see which bag it goes back into for the next builder."),
]


def e(s) -> str:
    return escape(str(s)) if s is not None else ""


# ------------------------------------------------------------------ data model for the pages
BAG_RE = re.compile(r"^\d+(\+\d+)*$")   # "3", or "3+4" for bags opened together


def node_key(node: dict) -> str:
    if node["bag"] is None:
        return "main"
    return "+".join(str(n) for n in sorted(node.get("bags") or [node["bag"]]))


def bag_label(k: str) -> str:
    """"3" -> "Bag 3"; "1+2+3+5" (bags opened together) -> "Bags 1–3, 5". Kept in step with app.js."""
    if not BAG_RE.match(k):
        return BAG_LABEL[k]
    nums = sorted(int(n) for n in k.split("+"))
    if len(nums) == 1:
        return f"Bag {nums[0]}"
    runs = []
    for n in nums:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return "Bags " + ", ".join(f"{a}–{b}" if b > a + 1 else f"{a}, {b}" if b > a else f"{a}" for a, b in runs)


def bag_key(p: dict, keys: dict) -> str:
    if p.get("bags"):
        return "+".join(str(n) for n in sorted(p["bags"]))
    if p["bag"] is not None:
        return keys.get(p["bag"], str(p["bag"]))
    if p["step"] == "Minifig":
        return "minifig"
    if p["step"] == "Extra":
        return "extra"
    return "main"


BAG_LABEL = {"minifig": "Minifigure parts", "extra": "Extras / spares", "main": "Build"}


def add_pdf_index(slides: list[dict], js: dict, books: int) -> None:
    """slide["pdf"]: which PDF (1-based) the slide's page is in, for its full-page image.

    Parsed data from before "pdf" was exported only has the parser's booklet count, which also
    goes up where step numbers restart inside one PDF; there a page number dropping well below the
    previous one marks the next PDF."""
    pdfs = [n.get("pdf") for n in js["bags"]] + [st.get("pdf") for n in js["bags"] for st in n["steps"]]
    if all(pdfs) and all(s.get("pdf") for s in slides):
        return
    pdf, prev = 1, 0
    for s in slides:
        if s["page"] < prev - 5 and pdf < books:
            pdf += 1
        s["pdf"] = pdf
        prev = s["page"]


INDEX_DPI = 300   # legoparse renders the parts-index pictures at this, with 1 pt of margin


def index_size(path: Path) -> list[float] | None:
    """Size (pt) of a part's picture in the booklet's parts index, read from the PNG header.

    The index draws every part at one scale (about 0.8 pt per mm in every booklet so far),
    so this is what the size gauge on the page compares against a 2x4 brick."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        w, h = struct.unpack(">II", head[16:24])
    except (OSError, struct.error):
        return None
    return [round(w * 72 / INDEX_DPI - 2, 1), round(h * 72 / INDEX_DPI - 2, 1)]


def is_light(hex_colour: str | None) -> bool:
    """White and very pale parts: their pictures keep the white background (it can't be told from them)."""
    h = (hex_colour or "").lstrip("#")
    if len(h) != 6:
        return False
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.299 * r + 0.587 * g + 0.114 * b > 205


def copy_pictures(found: dict, dest: Path, colour_of, rb) -> dict[str, str]:
    """Copy part pictures into dest with the white background made see-through (clearbg). key -> path."""
    if dest.exists():
        shutil.rmtree(dest)
    if found:
        dest.mkdir(parents=True)
    cache = rb.dir / "parts-clear"
    out = {}
    for key, src in found.items():
        pic = clearbg.clear(src, cache, is_light(colour_of(key)))
        shutil.copy2(pic, dest / pic.name)
        out[key] = f"parts/{pic.name}"
    return out


def collect_part_images(out_dir: Path, js: dict, rb) -> dict[str, str]:
    """Sharp part pictures from Rebrickable, copied into sets/<n>/parts/ (element ID -> path)."""
    found = rb.part_images(sorted(js["parts"]))
    def colour_of(eid):
        d = js["parts"][eid]
        return rb.colour_hex(d.get("bricklink_colour")) or rb.colour_hex(d.get("lego_colour"))
    return copy_pictures(found, out_dir / "parts", colour_of, rb)


def set_data(js: dict, info: dict, figs: list[dict], pages: int, books: int, rb,
             out_dir: Path, hires: dict[str, str]) -> dict:
    parts = {}
    colours = {}
    for eid, d in js["parts"].items():
        c = d.get("lego_colour") or d.get("bricklink_colour")
        pic = d.get("picture_file")
        parts[eid] = {"n": d.get("part_name") or "Unknown part", "c": c, "bl": d.get("bricklink_colour"),
                      "d": d.get("design_id"), "img": pic, "q": d.get("index_qty")}
        if eid in hires:
            parts[eid]["hi"] = hires[eid]
        if pic and (sz := index_size(out_dir / pic)):
            parts[eid]["sz"] = sz
        # for grouping in the re-bag sorter: style and size class (index into sorting.SIZES)
        name = parts[eid]["n"]
        parts[eid]["st"] = sorting.style(name, rb.part_cat(d.get("rebrickable_part")))
        sc = sorting.size_class(name, parts[eid].get("sz"))
        if sc is not None:
            parts[eid]["sc"] = sc
        if fp := sorting.footprint(name):          # studs across x along: drawn as bumps on the card
            parts[eid]["fp"] = list(fp)
        if c and c not in colours:
            colours[c] = rb.colour_hex(d.get("bricklink_colour")) or rb.colour_hex(c) or "#999999"

    # pieces per bag (the checklists group by these)
    keys = {n["bag"]: node_key(n) for n in js["bags"] if n["bag"] is not None}
    bag_counts: dict[str, dict[str, int]] = {}
    for p in js["pieces"]:
        if not p["element_id"]:
            continue
        b = bag_counts.setdefault(bag_key(p, keys), {})
        b[p["element_id"]] = b.get(p["element_id"], 0) + 1

    def order(k):
        return (0, int(k.split("+")[0])) if BAG_RE.match(k) else (1, ["main", "minifig", "extra"].index(k))
    bags = [{"key": k, "label": bag_label(k),
             "parts": sorted(([eid, q] for eid, q in v.items()), key=lambda x: (
                 parts.get(x[0], {}).get("c") or "", parts.get(x[0], {}).get("n") or "")),
             "pieces": sum(v.values())}
            for k, v in sorted(bag_counts.items(), key=lambda kv: order(kv[0]))]

    # slides, in document order: a title card per bag, then each step
    def plist(lst):
        return [[x["element_id"], x["qty"]] + ([1] if (x.get("match_confidence") or 1) < 0.6 else [])
                for x in lst if x["element_id"]]
    slides = []
    for node in js["bags"]:
        bkey = node_key(node)
        if node["bag"] is not None:
            slides.append({"t": "bag", "bag": bkey, "book": node["book"], "pdf": node.get("pdf"),
                           "page": node["start_page"],
                           "loose": plist(node["loose_parts"])})
        for st in node["steps"]:
            merged = plist(st["parts"])
            # same step on another colour path (21329): shown, but its parts are counted on the first path
            rep = {"rep": [st["repeat_of"]["step"], st["repeat_of"]["page"]]} if st.get("repeat_of") else {}
            for sub in st["sub_steps"]:
                if sub["page"] != st["page"] and sub["image"]:   # on its own page: own slide
                    slides.append({"t": "step", "bag": bkey, "step": st["step"], "sub": sub["sub_step"],
                                   "book": st["book"], "pdf": sub.get("pdf"), "page": sub["page"], "img": sub["image"],
                                   "x": sub["multiplier"], "parts": plist(sub["parts"]), **rep})
                else:                                            # drawn inside the step's picture
                    merged += plist(sub["parts"])
            slides.append({"t": "step", "bag": bkey, "step": st["step"], "book": st["book"],
                           "pdf": st.get("pdf"), "page": st["page"], "img": st["image"], "x": st["multiplier"],
                           "parts": merged, **rep})

    add_pdf_index(slides, js, books)
    s = js["set"]
    return {
        "num": s["set_number"], "name": info.get("name") or s.get("name") or f"Set {s['set_number']}",
        "year": info.get("year"), "theme": info.get("theme"),
        "pieces": s["index_piece_count"], "pages": pages, "books": books,
        "bagCount": s["bag_count"], "generated": s["generated"],
        "minifigs": figs, "colours": colours, "parts": parts,
        "families": {c: sorting.family(c, h) for c, h in colours.items()},
        "groups": {"size": sorting.SIZES, "sizeHint": sorting.SIZE_HINTS, "style": sorting.STYLES,
                   "colour": sorting.FAMILIES}, "bags": bags, "slides": slides,
        "checks": {"index": js["checks"]["index_total"], "checklist": js["checks"]["checklist_total"],
                   "mismatch": len(js["checks"]["elements_not_matching_index"]),
                   "lowConfidence": len(js["checks"]["low_confidence_matches"])},
    }


# ------------------------------------------------------------------ assets per set
PAGE_DPI = 100   # full pages behind each step ("see the whole page"); ~80 KB each


def page_file(book: int, page: int) -> str:
    """Kept in step with pageImg() in static/app.js."""
    return f"pages/k{book}_p{page:03d}.jpg"


def render_pages(pdfs: list[Path], out: Path, slides: list[dict], dpi: int = PAGE_DPI) -> int:
    """Render every booklet page that has a slide, unless already rendered from the same PDF."""
    made = 0
    docs: dict[int, pymupdf.Document] = {}
    for book, page in sorted({(s["pdf"], s["page"]) for s in slides}):
        pdf = pdfs[book - 1]
        path = out / page_file(book, page)
        if path.exists() and path.stat().st_mtime >= pdf.stat().st_mtime:
            continue
        if book not in docs:
            docs[book] = pymupdf.open(pdf)
        path.parent.mkdir(parents=True, exist_ok=True)
        docs[book][page - 1].get_pixmap(dpi=dpi).save(path, jpg_quality=78 if dpi > PAGE_DPI else 72)
        made += 1
    return made


def render_cover(pdf: Path, out: Path, width_px=900) -> int:
    """Title page of the first booklet as cover.jpg. Returns that booklet's page count."""
    doc = pymupdf.open(pdf)
    n = len(doc)
    if not out.exists() or out.stat().st_mtime < pdf.stat().st_mtime:
        page = doc[0]
        pix = page.get_pixmap(dpi=round(width_px / page.rect.width * 72))
        pix.save(out, jpg_quality=85)
    return n


def collect_minifigs(num: str, out_dir: Path, js: dict, rb) -> list[dict]:
    figs = []
    for f in rb.minifigs(num):
        src = rb.fig_image(f)
        img = None
        if src:
            (out_dir / "minifigs").mkdir(exist_ok=True)
            shutil.copy2(src, out_dir / "minifigs" / src.name)
            img = f"minifigs/{src.name}"
        figs.append({"name": f["name"], "qty": f["qty"], "img": img, "id": f["fig_num"]})
    if not figs:   # no Rebrickable inventory: show the minifigure parts found in the booklet
        for x in js["no_bag"]:
            if x["label"] == "Minifig":
                p = js["parts"].get(x["element_id"], {})
                figs.append({"name": p.get("part_name") or x["element_id"], "qty": x["qty"],
                             "img": p.get("picture_file"), "id": x["element_id"], "part": True})
    return figs


# ------------------------------------------------------------------ legacy sets
LEGACY_DPI = 150   # a scanned page is the instructions themselves, so sharper than PAGE_DPI


def legacy_data(num: str, info: dict, figs: list[dict], pdfs: list[Path], rb, out: Path) -> dict:
    """A set whose booklets can't be parsed (old, scanned, or none at all).

    The checklist is Rebrickable's parts inventory, all in one group since old sets had no
    numbered bags; the instructions are the scanned pages, one slide each."""
    rb_set = info.get("rebrickable_set") or f"{num}-1"
    inv_figs = [{"fig_num": f["id"], "qty": f["qty"]} for f in figs if not f.get("part")]
    rows = rb.set_parts(rb_set, inv_figs)
    parts, colours, pics = {}, {}, {}
    groups: dict[str, dict[str, int]] = {}
    for r in rows:
        key = rb.element_for(r["part"], r["color_id"]) or f"{r['part']}-{r['color_id']}"
        if key not in parts:
            name = rb.part_names.get(r["part"]) or r["part"]
            parts[key] = {"n": name, "c": r["color"], "bl": r["color"], "d": r["part"],
                          "st": sorting.style(name, rb.part_cat(r["part"]))}
            if (sc := sorting.size_class(name, None)) is not None:
                parts[key]["sc"] = sc
            if fp := sorting.footprint(name):
                parts[key]["fp"] = list(fp)
            pics[key] = r["img"]
        if r["color"] and r["color"] not in colours:
            colours[r["color"]] = rb.colour_hex(r["color"]) or "#999999"
        g = "extra" if r["spare"] else "minifig" if r["fig"] else "main"
        groups.setdefault(g, {})
        groups[g][key] = groups[g].get(key, 0) + r["qty"]

    # pictures: the element's sharp render if it has an element ID, else Rebrickable's inventory picture
    found = rb.part_images([k for k in parts if k.isdigit()])
    for key in parts:
        if key not in found and (src := rb.image_from(key, pics[key])):
            found[key] = src
    for key, path in copy_pictures(found, out / "parts", lambda k: colours.get(parts[k]["c"]), rb).items():
        parts[key]["hi"] = path

    labels = {"main": "All pieces", "minifig": "Minifigure parts", "extra": "Spare pieces"}
    bags = [{"key": g, "label": labels[g], "pieces": sum(groups[g].values()),
             "parts": sorted(([k, q] for k, q in groups[g].items()),
                             key=lambda x: (parts[x[0]]["c"] or "", parts[x[0]]["n"]))}
            for g in ("main", "minifig", "extra") if g in groups]

    slides, pages = [], 0
    for b, pdf in enumerate(pdfs, 1):
        n = len(pymupdf.open(pdf))
        slides += [{"t": "step", "bag": "main", "step": pages + p, "pdf": b, "page": p,
                    "img": page_file(b, p), "x": 1, "parts": []} for p in range(1, n + 1)]
        pages += n
    if pdfs:
        render_cover(pdfs[0], out / "cover.jpg")
    elif info.get("img_url") and (src := rb.image_from(f"set-{rb_set}", info["img_url"])):
        shutil.copy2(src, out / "cover.jpg")
    pieces = sum(b["pieces"] for b in bags if b["key"] != "extra")
    return {
        "num": num, "name": info.get("name") or f"Set {num}", "year": info.get("year"), "theme": info.get("theme"),
        "legacy": True, "pieces": pieces, "pages": pages, "books": len(pdfs), "bagCount": 0, "generated": "",
        "minifigs": figs, "colours": colours, "parts": parts, "bags": bags, "slides": slides,
        "families": {c: sorting.family(c, h) for c, h in colours.items()},
        "groups": {"size": sorting.SIZES, "sizeHint": sorting.SIZE_HINTS, "style": sorting.STYLES,
                   "colour": sorting.FAMILIES},
        "checks": {"index": pieces, "checklist": pieces, "mismatch": 0, "lowConfidence": 0},
    }


# ------------------------------------------------------------------ HTML
# fun site themes (static/theme.js): picked per set by "Match each set", from theme then name
LEGO_LOOKS = [
    ("starwars", re.compile(r"star wars", re.I)),
    ("batman", re.compile(r"^dc$|batman|batmobile|batwing|batcave|gotham", re.I)),
    ("friends", re.compile(r"^friends$", re.I)),
    ("hp", re.compile(r"harry potter|hogwarts|wizarding|diagon|lovegood", re.I)),
]


def lego_look(d: dict) -> str:
    for text in (d.get("theme") or "", d.get("name") or ""):
        for look, rx in LEGO_LOOKS:
            if rx.search(text):
                return look
    return ""


def asset_version() -> str:
    """Short hash of static/, added to asset URLs so browsers never mix old and new files."""
    h = hashlib.sha1()
    for f in sorted(STATIC.iterdir()):
        h.update(f.name.encode()); h.update(f.read_bytes())
    return h.hexdigest()[:8]


THEME_SLOT = '<div class="theme-slot no-print"></div>'


def page(title: str, body: str, depth: int, page_id: str = "", scripts: list[str] = (),
         look: str = "") -> str:
    up = "../" * depth
    v = asset_version()
    tags = "".join(f'\n<script src="{s}{f"?v={v}" if "assets/" in s else ""}"></script>' for s in scripts)
    lego = f' data-lego="{look}"' if look else ""
    return f"""<!DOCTYPE html>
<html lang="en"{lego}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<link rel="stylesheet" href="{up}assets/style.css?v={v}">
<script src="{up}assets/theme.js?v={v}"></script>
</head>
<body data-page="{page_id}">
{body}{tags}
</body>
</html>
"""


def minifig_strip(figs: list[dict], prefix: str, limit: int | None = None) -> str:
    if not figs:
        return '<p class="muted small">No minifigures</p>'
    shown = figs if limit is None else figs[:limit]
    items = "".join(
        f'<figure class="fig" title="{e(f["name"])}">'
        + (f'<img loading="lazy" src="{prefix}{e(f["img"])}" alt="{e(f["name"])}">' if f["img"]
           else '<div class="fig-ph">?</div>')
        + (f'<span class="fig-q">×{f["qty"]}</span>' if f["qty"] > 1 else "")
        + "</figure>" for f in shown)
    more = f'<span class="fig-more">+{len(figs) - len(shown)}</span>' if len(figs) > len(shown) else ""
    return f'<div class="figs">{items}{more}</div>'


def meta_line(d: dict) -> str:
    bits = [f"#{d['num']}"] + [x for x in (d.get("year"), d.get("theme")) if x]
    return " · ".join(e(b) for b in bits)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "other"


LEGACY_NOTE = "Legacy set: no numbered bags, so all pieces are in one checklist (from Rebrickable's inventory)"


def legacy_badge(d: dict) -> str:
    return f'<span class="legacy-badge" title="{LEGACY_NOTE}">Legacy</span>' if d.get("legacy") else ""


def card_html(d: dict) -> str:
    pre = f"sets/{d['num']}/"
    figs_note = sum(f["qty"] for f in d["minifigs"] if not f.get("part"))
    eyebrow = " · ".join(e(b) for b in [f"#{d['num']}", d.get("year"), d.get("theme")] if b)
    return f"""
<a class="card" href="{pre}index.html" data-theme-of="{slug(d.get('theme') or 'Other')}">
  <div class="cover"><img loading="lazy" src="{pre}cover.jpg" alt="Cover of {e(d['name'])}"></div>
  <div class="card-body">
    <div class="eyebrow">{eyebrow}{legacy_badge(d)}</div>
    <h2>{e(d['name'])}</h2>
    <dl class="stats">
      <div><dt>Pieces</dt><dd>{d['pieces']:,}</dd></div>
      <div><dt>Pages</dt><dd>{d['pages'] or '–'}</dd></div>
      <div><dt>Bags</dt><dd>{d['bagCount'] or '–'}</dd></div>
      <div><dt>Minifigs</dt><dd>{figs_note or '–'}</dd></div>
    </dl>
    {minifig_strip(d['minifigs'], pre, 12)}
  </div>
</a>"""


def all_minifigs_html(sets: list[dict]) -> str:
    """Every minifigure in the collection, once each (with every set it comes in), A to Z by name."""
    figs: dict[str, dict] = {}
    for d in sets:
        for f in d["minifigs"]:
            if f.get("part"):                       # booklet parts standing in for a missing list
                continue
            g = figs.setdefault(f["id"], {"name": f["name"], "img": f["img"] and f"sets/{d['num']}/{f['img']}",
                                          "qty": 0, "sets": []})
            g["qty"] += f["qty"]
            g["sets"].append(d)
    if not figs:
        return ""
    qty = lambda g: f" ×{g['qty']}" if g["qty"] > 1 else ""
    def fig(g):
        short = g["name"].split(",")[0].strip()
        img = (f'<img loading="lazy" src="{e(g["img"])}" alt="">' if g["img"] else '<div class="fig-ph">?</div>')
        links = " ".join(f'<a href="sets/{d["num"]}/index.html" title="{e(d["name"])}">#{e(d["num"])}</a>' for d in g["sets"])
        q = " ".join([g["name"]] + [f'{d["num"]} {d["name"]} {d.get("theme") or ""}' for d in g["sets"]]).lower()
        return (f'<figure data-q="{e(q)}" title="{e(g["name"])}">{img}<figcaption>{e(short)}'
                f'{qty(g)}<span class="fig-sets">{links}</span></figcaption></figure>')
    ordered = sorted(figs.values(), key=lambda g: g["name"].lower())
    n_sets = len({d["num"] for g in figs.values() for d in g["sets"]})
    return f"""
  <details class="allfigs" open>
    <summary><h2 class="theme-head">Minifigures <span class="muted">{len(figs)} in {n_sets} sets</span></h2></summary>
    <input type="search" class="fig-filter" placeholder="Find a minifigure, set or theme…" aria-label="Find a minifigure">
    <div class="fig-grid small-figs">{"".join(fig(g) for g in ordered)}</div>
    <p class="muted small fig-none" hidden>No minifigures match.</p>
  </details>"""


# sets.json "kind": shown under the main sets, in this order (download.py: KINDS)
EXTRAS = {"advent": "Advent calendars", "seasonal": "Holiday & seasonal", "addon": "Add-ons & minis"}


def extras_html(sets: list[dict]) -> str:
    """Advent calendars, holiday sets and small add-ons: under the main sets, one row of small cards per kind."""
    rows = []
    for kind, title in EXTRAS.items():
        group = [d for d in sets if d.get("kind") == kind]
        if group:
            n = sum(d["pieces"] for d in group)
            rows.append(f"""
    <section class="extras-group">
      <h3 class="extras-head">{e(title)} <span class="muted">{len(group)} · {n:,} pieces</span></h3>
      <div class="grid sets-grid extras-grid">{''.join(card_html(d) for d in group)}</div>
    </section>""")
    if not rows:
        return ""
    return f"""
  <section class="extras" id="extras">
    <h2 class="theme-head">Seasonal &amp; extras <span class="muted">advent calendars, holiday builds and small add-ons</span></h2>{''.join(rows)}
  </section>"""


def index_html(sets: list[dict]) -> str:
    main = [d for d in sets if d.get("kind") not in EXTRAS]
    themes: dict[str, list[dict]] = {}
    for d in sets:
        themes.setdefault(d.get("theme") or "Other", []).append(d)
    order = sorted(themes, key=lambda t: (t == "Other", t.lower()))
    # one grid, all sets side by side (theme by theme); the theme chips filter it
    nav = (f'<button class="chip on" data-theme-filter="">All <span class="muted">{len(sets)}</span></button>' +
           "".join(f'<button class="chip" data-theme-filter="{slug(t)}">{e(t)} <span class="muted">{len(themes[t])}</span></button>'
                   for t in order)) if len(order) > 1 else ""
    groups = f"""
  <div class="grid sets-grid">{''.join(card_html(d) for t in order for d in themes[t] if d in main)}
  </div>{extras_html(sets)}"""
    body = f"""
<header class="site-head">
  <div class="wrap wide">
    <div class="head-row"><h1>LEGO sets</h1>{THEME_SLOT}</div>
    <p class="muted">{len(sets)} set{'s' if len(sets) != 1 else ''} · {sum(d['pieces'] for d in sets):,} pieces</p>
    <nav class="chips theme-nav">{nav}</nav>
  </div>
</header>
<main class="wrap wide">{groups}{all_minifigs_html(sets)}
</main>"""
    return page("LEGO sets", body, 0, "home")


LEGO_SEARCH = "https://www.lego.com/en-us/search?q={num}"
LEGO_INSTRUCTIONS = "https://www.lego.com/en-us/service/building-instructions/{num}"
SPEC_LABELS = {"Year released": "Released", "Launch/exit": "On sale", "Age range": "Ages",
               "Minifigs": "Minifigures", "RRP": "Original price"}


def retired(about: dict) -> str | None:
    """Brickset's exit date ("01 Jun 09 - 31 Dec 11" -> "31 Dec 11"); None while still on sale."""
    m = re.search(r"-\s*(\d{1,2} \w{3} \d{2})\s*$", about.get("specs", {}).get("Launch/exit", ""))
    return m.group(1) if m else None


def about_html(d: dict, about: dict, booklets: list[dict], rb_set: str) -> str:
    """Bottom of a set's page: LEGO's description, the specifications and useful links."""
    num = d["num"]
    specs = dict(about.get("specs") or {})
    if "Subtheme" in specs:
        specs["Theme"] = f"{specs.get('Theme') or d.get('theme') or ''} · {specs.pop('Subtheme')}".strip(" ·")
    if "Launch/exit" in specs:
        specs["Launch/exit"] = specs["Launch/exit"].replace("{t.b.a}", "still on sale")
    rows = [("Set number", num)] + [(SPEC_LABELS.get(k, k), v) for k, v in specs.items()]
    if not about:
        rows += [("Theme", d.get("theme")), ("Released", d.get("year")), ("Pieces", f"{d['pieces']:,}")]
    rows += [("Bags", d["bagCount"] or "–"),
             ("Booklets", f"{d['books']} · {d['pages']} pages" if d["books"] > 1
              else f"{d['pages']} pages" if d["books"] else "None yet")]
    spec_dl = "".join(f"<div><dt>{e(k)}</dt><dd>{e(v)}</dd></div>" for k, v in rows if v)
    desc = about.get("description") or ""
    desc_block = (f'<div class="about-desc">{desc}<p class="muted small">Description from LEGO, via '
                  f'<a href="{e(about["url"])}">Brickset</a>.</p></div>') if desc else ""

    gone = retired(about)
    links = [(LEGO_SEARCH.format(num=num), "Find it on LEGO.com",
              f"Retired {gone}, so LEGO.com may no longer list it." if gone else "Opens LEGO.com's search, which leads to the product page."),
             (LEGO_INSTRUCTIONS.format(num=num), "Building instructions on LEGO.com", "LEGO's page with every booklet for this set.")]
    for i, b in enumerate(booklets, 1):
        size = f", {b['size'] / 1e6:.0f} MB" if b.get("size") else ""
        name = f"Booklet {i} of {len(booklets)}" if len(booklets) > 1 else "Instruction booklet"
        links.append((b["url"], f"{name} (PDF{size})", "Download straight from LEGO."))
    if about.get("url"):
        links.append((about["url"], "Brickset", "Specifications, reviews, prices and pictures."))
    links += [(f"https://rebrickable.com/sets/{rb_set}/", "Rebrickable", "Full parts list, and other models you can build from these parts."),
              (f"https://www.bricklink.com/v2/catalog/catalogitem.page?S={rb_set}", "BrickLink", "Buy missing parts, or check what the set sells for.")]
    link_list = "".join(f'<li><a href="{e(u)}" target="_blank" rel="noopener">{e(t)}</a><span class="muted small">{e(n)}</span></li>'
                        for u, t, n in links)
    return f"""
  <section class="about">
    <h2>About this set</h2>
    <div class="about-grid">{desc_block}
      <dl class="specs">{spec_dl}</dl>
    </div>
  </section>
  <section><h2>Useful links</h2><ul class="links">{link_list}</ul></section>"""


def legacy_note(d: dict) -> str:
    if not d.get("legacy"):
        return ""
    book = ("The instructions are the scanned booklet, one page at a time." if d["books"] else
            f"There's no instruction booklet for it yet: save a scan as <code>instructions/{e(d['num'])}.pdf</code> "
            f"(or {e(d['num'])}-1.pdf, -2.pdf …) and rebuild.")
    return (f'<p class="note small"><b>Legacy set.</b> It came without numbered bags, so the checklists list every '
            f'piece together (from Rebrickable\'s inventory of the set). {book}</p>')


def revision_note(d: dict) -> str:
    r = d.get("revision")
    if not r:
        return ""
    rows = "".join(f'<li>{e(c["name"])}, {e(c["colour"])} <span class="muted">({e(c["element_id"])})</span>: '
                   f'{c["from"]} → <b>{c["to"]}</b></li>' for c in r["changes"])
    return (f'<p class="note small"><b>Later version of the set.</b> LEGO changed some parts after the booklet was '
            f'printed. The checklists follow Rebrickable\'s inventory version {r["version"]}, not the booklet:</p>'
            f'<ul class="note small">{rows}</ul>')


def pdf_name(url: str) -> str:
    return url.rstrip("/").split("/")[-1].removesuffix(".pdf")


def booklets_note(d: dict, booklets: list[dict], other: list[dict]) -> str:
    """sets.json "other_booklets": LEGO printed more than one version of the instructions, with different parts.
    Says which booklet this site follows and how the others differ."""
    if not other:
        return ""
    mine = ", ".join(pdf_name(b["url"]) for b in booklets)
    rows = "".join(
        f'<li><a href="{e(b["url"])}" target="_blank" rel="noopener">{e(pdf_name(b["url"]))}</a>'
        + (f' · {b["pieces"]:,} pieces in its parts list' if b.get("pieces") else "")
        + (f': {e(b["note"])}' if b.get("note") else "") + "</li>" for b in other)
    return (f'<p class="note small"><b>More than one booklet.</b> LEGO printed several versions of the instructions '
            f'for this set, with different parts. This site follows booklet {e(mine)} ({d["checks"]["index"]:,} pieces '
            f'in its parts list), the one in this copy of the set. The others:</p><ul class="note small">{rows}</ul>')


def copy_gallery(pics: list[Path], out: Path) -> list[str]:
    """The set's pictures into sets/<n>/gallery/; the first (the front of the box) becomes cover.jpg,
    the picture on the home page's card. None found: the cover stays the booklet's title page."""
    dest = out / "gallery"
    if dest.exists():
        shutil.rmtree(dest)
    if not pics:
        return []
    dest.mkdir()
    for p in pics:
        shutil.copy2(p, dest / p.name)
    shutil.copy2(pics[0], out / "cover.jpg")
    return [f"gallery/{p.name}" for p in pics]


def carousel_html(d: dict, gallery: list[str], rb_set: str) -> str:
    """The set page's pictures, one at a time: swipe or the arrows (static/theme.js: carousels)."""
    if not gallery:
        return f'<img class="hero-cover" src="cover.jpg" alt="Cover of {e(d["name"])}">'
    slides = "".join(f'<img src="{e(g)}" alt="{e(d["name"])}, picture {i} of {len(gallery)}"'
                     f'{" loading=lazy" if i > 1 else ""}>' for i, g in enumerate(gallery, 1))
    nav = "" if len(gallery) < 2 else (
        '<button class="car-btn prev" aria-label="Previous picture">‹</button>'
        '<button class="car-btn next" aria-label="Next picture">›</button>'
        f'<div class="car-dots">{"".join(f"<button aria-label=\"Picture {i}\"></button>" for i in range(1, len(gallery) + 1))}</div>')
    return (f'<div class="carousel hero-cover"><div class="car-track">{slides}</div>{nav}</div>'
            f'<p class="car-credit muted small">Pictures: LEGO, via <a href="https://brickset.com/sets/{e(rb_set)}" '
            f'target="_blank" rel="noopener">Brickset</a></p>')


def set_index_html(d: dict, about: dict | None = None, booklets: list[dict] = (), rb_set: str = "",
                   gallery: list[str] = (), other_booklets: list[dict] = ()) -> str:
    tiles = "".join(f"""
    <a class="tile tile-{sid}" href="{sid}.html"><h3>{title}</h3><p>{desc}</p></a>""" for sid, title, desc in SECTIONS)
    figs = ""
    if d["minifigs"]:
        label = "Minifigure parts" if d["minifigs"][0].get("part") else "Minifigures"
        def fig(f):
            img = (f'<img loading="lazy" src="{e(f["img"])}" alt="{e(f["name"])}">' if f["img"]
                   else '<div class="fig-ph">?</div>')
            qty = f" ×{f['qty']}" if f["qty"] > 1 else ""
            return f"<figure>{img}<figcaption>{e(f['name'])}{qty}</figcaption></figure>"
        figs = (f'<section><h2>{label}</h2><div class="fig-grid">'
                + "".join(fig(f) for f in d["minifigs"]) + "</div></section>")
    c = d["checks"]
    note = ""
    if c["index"] != c["checklist"] or c["mismatch"]:
        note = (f'<p class="note small">Parts check: the booklet\'s parts list has {c["index"]:,} pieces and '
                f'the step checklist found {c["checklist"]:,}; {c["mismatch"]} part type(s) differ.</p>')
    bags = "".join(f'<li><b>{e(b["label"])}</b> <span class="muted">{b["pieces"]} pcs · {len(b["parts"])} kinds</span></li>'
                   for b in d["bags"])
    body = f"""
<header class="site-head"><div class="wrap head-row"><a class="back" href="../../index.html">← All sets</a>{colour_studs(d)}{THEME_SLOT}</div></header>
<main class="wrap">
  <section class="hero">
    <div class="hero-pics">{carousel_html(d, list(gallery), rb_set or f"{d['num']}-1")}</div>
    <div>
      <div class="eyebrow">{meta_line(d)}{legacy_badge(d)}</div>
      <h1>{e(d['name'])}</h1>
      <dl class="stats big">
        <div><dt>Pieces</dt><dd>{d['pieces']:,}</dd></div>
        <div><dt>Pages</dt><dd>{d['pages'] or '–'}{f" in {d['books']} books" if d['books'] > 1 else ""}</dd></div>
        <div><dt>Bags</dt><dd>{d['bagCount'] or '–'}</dd></div>
        {"" if d.get("legacy") else f"<div><dt>Steps</dt><dd>{sum(1 for s in d['slides'] if s['t'] == 'step' and 'sub' not in s)}</dd></div>"}
      </dl>
      <div class="tiles">{tiles}
      </div>
      {note}{legacy_note(d)}{revision_note(d)}{booklets_note(d, list(booklets), list(other_booklets))}
    </div>
  </section>
  {figs}
  <section><h2>Bags</h2><ul class="bag-list">{bags}</ul></section>
  {about_html(d, about or {}, list(booklets), rb_set or f"{d['num']}-1")}
</main>"""
    return page(f"{d['num']} {d['name']}", body, 2, "set", look=lego_look(d))


def colour_studs(d: dict) -> str:
    """The set's colours as a row of square tiles, most pieces first (spares not counted).
    Each carries data-* facts for the hover card (static/theme.js)."""
    use: dict[str, int] = {}
    kinds: dict[str, dict[str, int]] = {}
    in_bags: dict[str, set] = {}
    spares: dict[str, int] = {}
    numbered = [b["key"] for b in d["bags"] if re.fullmatch(r"\d+(\+\d+)*", b["key"])]
    for b in d["bags"]:
        for eid, q in b["parts"]:
            c = (d["parts"].get(eid) or {}).get("c")
            if not c:
                continue
            if b["key"] == "extra":
                spares[c] = spares.get(c, 0) + q
                continue
            use[c] = use.get(c, 0) + q
            kinds.setdefault(c, {})
            kinds[c][eid] = kinds[c].get(eid, 0) + q
            if b["key"] in numbered:
                in_bags.setdefault(c, set()).add(b["key"])
    if not use:
        return ""
    total = sum(use.values())
    short = lambda n: re.sub(r"\s+", " ", re.sub(r"\s*\[[^\]]*\]", "", n)).strip()
    tiles = []
    for rank, (c, q) in enumerate(sorted(use.items(), key=lambda x: (-x[1], x[0])), 1):
        top_eid, top_q = max(kinds[c].items(), key=lambda x: (x[1], x[0]))
        attrs = {"n": c, "hex": d["colours"].get(c) or "#999999", "q": q, "pct": f"{100 * q / total:.1f}",
                 "r": f"{rank} of {len(use)}", "k": len(kinds[c]),
                 "top": f"{short(d['parts'][top_eid]['n'])} ×{top_q}",
                 "bags": f"{len(in_bags.get(c, ()))} of {len(numbered)}" if numbered else "",
                 "sp": spares.get(c, 0)}
        data = " ".join(f'data-{k}="{e(str(v))}"' for k, v in attrs.items())
        tiles.append(f'<i tabindex="0" style="--c:{e(attrs["hex"])}" aria-label="{e(c)}: {q:,} pieces" {data}></i>')
    return f'<div class="colour-studs" aria-label="{len(use)} colours, most used first">{"".join(tiles)}</div>'


def section_html(d: dict, sid: str, title: str) -> str:
    nav = "".join(f'<a href="{s}.html"{" aria-current=page" if s == sid else ""}>{t}</a>'
                  for s, t, _ in SECTIONS)
    body = f"""
<header class="bar no-print">
  <a class="back" href="index.html" title="Set overview">←</a>
  <div class="bar-title"><b>{e(d['name'])}</b> <span class="muted">#{e(d['num'])}</span></div>
  {colour_studs(d)}
  <nav class="tabs">{nav}</nav>
  {THEME_SLOT}
</header>
<main id="app" class="app-{sid}"></main>"""
    return page(f"{title} · {d['num']} {d['name']}", body, 2, sid, ["data.js", "../../assets/view3d.js", "../../assets/app.js"],
                look=lego_look(d))


def add_models(d: dict, nums: dict[str, tuple], ld: LDraw, dist: Path) -> int:
    """Point each part at its 3D model (part["m"]), copied into assets/3d/ once for every set.
    nums: part key -> Rebrickable/LEGO part numbers to look the model up by."""
    dest = dist / "assets" / "3d"
    dest.mkdir(parents=True, exist_ok=True)
    found = 0
    for key, p in d["parts"].items():
        src = ld.model(candidates(*nums.get(key, ()), p.get("d")))
        if src is None:
            continue
        if not (dest / src.name).exists():
            shutil.copy2(src, dest / src.name)
        p["m"] = src.stem
        # how long it is, in studs (the size bar's bumps): its longest side, studs on top not counted
        x, y, z = extent(src)
        p["ln"] = max(1, round(max(x, z, y - 4) / 20))
        found += 1
    return found


# ------------------------------------------------------------------ entry point
def build_site(dist: Path, sets: list[tuple[str, list[Path]]], rb, log, manifest: dict | None = None) -> None:
    """manifest: sets.json entries keyed by set number; its name/theme/year win over Rebrickable's."""
    manifest = manifest or {}
    brickset = Brickset(rb.dir.parent, log)
    ld = LDraw(rb.dir.parent, log)
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    for f in STATIC.iterdir():
        shutil.copy2(f, dist / "assets" / f.name)
    summaries = []
    for num, pdfs in sets:
        out = dist / "sets" / num
        jpath = out / f"{num}.json"
        legacy = manifest.get(num, {}).get("legacy") or not jpath.exists()
        info = rb.set_info(num)
        if info.get("theme"):
            info["theme"] = info["theme"].split(" / ")[0]     # top-level Rebrickable theme
        info.update({k: v for k, v in manifest.get(num, {}).items() if k in ("name", "theme", "year") and v})
        if legacy:
            if not info.get("rebrickable_set"):
                log(f"{num}: no parsed data and not on Rebrickable, skipped")
                continue
            out.mkdir(parents=True, exist_ok=True)
            d = legacy_data(num, info, collect_minifigs(num, out, {"no_bag": [], "parts": {}}, rb), pdfs, rb, out)
            made = render_pages(pdfs, out, d["slides"], LEGACY_DPI)
            nums = {}
        else:
            js = json.loads(jpath.read_text(encoding="utf-8"))
            changed = []
            if version := manifest.get(num, {}).get("inventory_version"):
                changed = revision.apply(js, rb, info.get("rebrickable_set") or f"{num}-1", int(version), log)
            pages = render_cover(pdfs[0], out / "cover.jpg")
            pages += sum(len(pymupdf.open(p)) for p in pdfs[1:])
            d = set_data(js, info, collect_minifigs(num, out, js, rb), pages, len(pdfs), rb,
                         out, collect_part_images(out, js, rb))
            if changed:
                d["revision"] = {"version": int(version), "changes": changed}
            made = render_pages(pdfs, out, d["slides"])
            nums = {k: (v.get("rebrickable_part"),) for k, v in js["parts"].items()}
        if made:
            log(f"{num}: rendered {made} full pages")
        models = add_models(d, nums, ld, dist)
        if models < len(d["parts"]):
            log(f"{num}: 3D models for {models} of {len(d['parts'])} parts")
        (out / "data.js").write_text("window.SET = " + json.dumps(d, ensure_ascii=False, separators=(",", ":"))
                                     + ";\n", encoding="utf-8")
        rb_set = info.get("rebrickable_set") or f"{num}-1"
        about = brickset.info(rb_set)
        gallery = copy_gallery(brickset.gallery(rb_set), out)
        entry = manifest.get(num, {})
        (out / "index.html").write_text(set_index_html(d, about, entry.get("booklets") or [], rb_set, gallery,
                                                       entry.get("other_booklets") or []), encoding="utf-8")
        for sid, title, _ in SECTIONS:
            (out / f"{sid}.html").write_text(section_html(d, sid, title), encoding="utf-8")
        if entry.get("kind"):
            d["kind"] = entry["kind"]
        summaries.append(d)
        log(f"{num} {d['name']}: {len(d['slides'])} slides, {len(d['minifigs'])} minifigs")
    summaries.sort(key=lambda d: (str(d.get("year") or ""), d["num"]))
    (dist / "index.html").write_text(index_html(summaries), encoding="utf-8")
    (dist / ".nojekyll").write_text("")   # for GitHub Pages
    log(f"wrote {dist / 'index.html'} ({len(summaries)} sets)")
