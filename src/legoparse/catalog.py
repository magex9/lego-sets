"""Element ID -> design ID, part name, colours.

Sources, in priority order:
  1. "seed" checklist CSVs you already have (LEGO-style names, e.g. "Connector Peg with Friction")
  2. Rebrickable's free public data dumps (no API key): elements / parts / colors
"""
from __future__ import annotations

import csv
import gzip
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

RB_URL = "https://cdn.rebrickable.com/media/downloads/{}.csv.gz"
RB_FILES = ("elements", "parts", "colors")  # set/minifig tables: src/webgen/rebrickable.py

# Rebrickable/BrickLink colour name -> official LEGO colour name (most common ones).
LEGO_COLOUR = {
    "Black": "Black", "White": "White",
    "Light Bluish Gray": "Medium Stone Grey", "Dark Bluish Gray": "Dark Stone Grey",
    "Light Gray": "Grey", "Dark Gray": "Dark Grey",
    "Red": "Bright Red", "Dark Red": "Dark Red", "Blue": "Bright Blue", "Dark Blue": "Earth Blue",
    "Medium Blue": "Medium Blue", "Sand Blue": "Sand Blue", "Yellow": "Bright Yellow",
    "Green": "Dark Green", "Bright Green": "Bright Green", "Sand Green": "Sand Green",
    "Lime": "Bright Yellowish Green", "Olive Green": "Olive Green",
    "Tan": "Brick Yellow", "Dark Tan": "Sand Yellow", "Reddish Brown": "Reddish Brown",
    "Dark Brown": "Dark Brown", "Orange": "Bright Orange", "Dark Orange": "Dark Orange",
    "Bright Light Orange": "Flame Yellowish Orange", "Bright Light Yellow": "Cool Yellow",
    "Medium Nougat": "Medium Nougat", "Nougat": "Nougat", "Light Nougat": "Light Nougat",
    "Dark Turquoise": "Bright Bluish Green", "Medium Azure": "Medium Azure",
    "Dark Azure": "Dark Azure", "Bright Pink": "Light Purple", "Dark Pink": "Bright Purple",
    "Magenta": "Bright Reddish Violet", "Medium Lavender": "Medium Lavender",
    "Lavender": "Lavender", "Pearl Gold": "Warm Gold", "Flat Silver": "Silver Metallic",
    "Pearl Dark Gray": "Titanium Metallic", "Light Aqua": "Aqua",
    "Trans-Clear": "Transparent", "Trans-Red": "Transparent Red",
    "Trans-Light Blue": "Transparent Light Blue", "Trans-Dark Blue": "Transparent Blue",
    "Trans-Yellow": "Transparent Yellow", "Trans-Orange": "Transparent Bright Orange",
    "Trans-Green": "Transparent Green", "Trans-Neon Green": "Transparent Fluorescent Green",
    "Trans-Neon Orange": "Transparent Fluorescent Reddish Orange",
    "Trans-Black": "Transparent Brown", "Trans-Purple": "Transparent Bright Bluish Violet",
}


def _read_gz_csv(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        yield from csv.DictReader(f)


class Catalog:
    def __init__(self, data_dir: Path, seeds: list[Path], log, refresh_days: int = 60):
        self.log = log
        self.data_dir = data_dir / "rebrickable"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_downloads(refresh_days)
        self.elements, self.parts, self.colors = {}, {}, {}
        try:
            for r in _read_gz_csv(self.data_dir / "elements.csv.gz"):
                self.elements[r["element_id"]] = r
            for r in _read_gz_csv(self.data_dir / "parts.csv.gz"):
                self.parts[r["part_num"]] = r
            for r in _read_gz_csv(self.data_dir / "colors.csv.gz"):
                self.colors[r["id"]] = r
        except FileNotFoundError:
            log("Rebrickable data not available; names/colours only from seed CSVs")
        self.seed = {}
        learned = defaultdict(Counter)
        for p in seeds:
            self._load_seed(p, learned)
        # colour names learned from seeds override the built-in table
        self.lego_colour = dict(LEGO_COLOUR)
        for rb, c in learned.items():
            self.lego_colour[rb] = c.most_common(1)[0][0]
        if seeds:
            log(f"seed checklists: {len(self.seed)} elements from {len(seeds)} file(s)")

    def _ensure_downloads(self, refresh_days):
        for name in RB_FILES:
            path = self.data_dir / f"{name}.csv.gz"
            fresh = path.exists() and (time.time() - path.stat().st_mtime) < refresh_days * 86400
            if fresh:
                continue
            try:
                self.log(f"downloading Rebrickable {name}.csv.gz ...")
                req = urllib.request.Request(RB_URL.format(name), headers={"User-Agent": "legoparse"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = r.read()
                path.write_bytes(data)
            except Exception as e:  # offline is fine if an older copy exists
                self.log(f"could not download {name}: {e}")

    def _load_seed(self, path: Path, learned):
        with open(path, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                eid = (r.get("Element ID") or "").strip()
                if not eid:
                    continue
                self.seed[eid] = {
                    "design_id": (r.get("Design ID") or "").strip() or None,
                    "part_name": (r.get("Part name") or "").strip() or None,
                    "lego_colour": (r.get("LEGO colour") or "").strip() or None,
                    "bricklink_colour": (r.get("BrickLink colour") or "").strip() or None,
                }
                rb = self.elements.get(eid)
                if rb and self.seed[eid]["lego_colour"]:
                    cname = self.colors.get(rb["color_id"], {}).get("name")
                    if cname:
                        learned[cname][self.seed[eid]["lego_colour"]] += 1

    def lookup(self, element_id: str) -> dict:
        out = {"design_id": None, "part_name": None, "lego_colour": None, "bricklink_colour": None,
               "rebrickable_part": None, "rebrickable_name": None, "name_source": None}
        rb = self.elements.get(element_id)
        if rb:
            part = self.parts.get(rb["part_num"], {})
            col = self.colors.get(rb["color_id"], {})
            cname = col.get("name")
            out.update({
                "design_id": rb.get("design_id") or rb["part_num"],
                "part_name": part.get("name"),
                "rebrickable_part": rb["part_num"],
                "rebrickable_name": part.get("name"),
                "bricklink_colour": cname,
                "lego_colour": self.lego_colour.get(cname, cname),
                "name_source": "rebrickable",
            })
        s = self.seed.get(element_id)
        if s:
            for k, v in s.items():
                if v:
                    out[k] = v
            if not s.get("bricklink_colour") and s.get("lego_colour"):
                # seed leaves BrickLink colour blank when it equals the LEGO name
                out["bricklink_colour"] = out["bricklink_colour"] or s["lego_colour"]
            out["name_source"] = "seed"
        return out


def find_seeds(root: Path) -> list[Path]:
    out = []
    for p in root.rglob("*.csv"):
        if {"output", "dist", "data", ".venv"} & set(p.relative_to(root).parts):
            continue
        try:
            head = p.open(encoding="utf-8-sig").readline()
        except Exception:
            continue
        if "Element ID" in head and "Part name" in head:
            out.append(p)
    return out
