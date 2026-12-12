"""Set names, years, themes, colours and minifigures from Rebrickable's free data dumps.

Everything is cached in data/rebrickable/ (refreshed every 60 days, like the parser's tables).
Minifigure pictures are downloaded once into data/rebrickable/minifigs/.
"""
from __future__ import annotations

import csv
import gzip
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

RB_URL = "https://cdn.rebrickable.com/media/downloads/{}.csv.gz"
FILES = ("sets", "themes", "inventories", "inventory_minifigs", "minifigs", "colors")
UA = {"User-Agent": "legoparse"}


def _rows(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def _fetch(url: str, path: Path, log) -> bool:
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        path.write_bytes(data)
        return True
    except Exception as e:  # offline is fine if an older copy exists
        log(f"could not download {url}: {e}")
        return False


class Rebrickable:
    def __init__(self, data_dir: Path, log, refresh_days: int = 60):
        self.dir = data_dir / "rebrickable"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log = log
        for name in FILES:
            p = self.dir / f"{name}.csv.gz"
            if not p.exists() or time.time() - p.stat().st_mtime > refresh_days * 86400:
                log(f"downloading Rebrickable {name}.csv.gz ...")
                _fetch(RB_URL.format(name), p, log)
        self.sets, self.themes, self.figs, self.colors = {}, {}, {}, {}
        self.set_inv, self.inv_figs = {}, defaultdict(list)
        try:
            for r in _rows(self.dir / "sets.csv.gz"):
                self.sets[r["set_num"]] = r
            for r in _rows(self.dir / "themes.csv.gz"):
                self.themes[r["id"]] = r
            for r in _rows(self.dir / "inventories.csv.gz"):   # keep the lowest version per set
                cur = self.set_inv.get(r["set_num"])
                if cur is None or int(r["version"]) < cur[0]:
                    self.set_inv[r["set_num"]] = (int(r["version"]), r["id"])
            for r in _rows(self.dir / "inventory_minifigs.csv.gz"):
                self.inv_figs[r["inventory_id"]].append((r["fig_num"], int(r["quantity"])))
            for r in _rows(self.dir / "minifigs.csv.gz"):
                self.figs[r["fig_num"]] = r
            for r in _rows(self.dir / "colors.csv.gz"):
                self.colors[r["name"]] = "#" + r["rgb"]
        except FileNotFoundError as e:
            log(f"Rebrickable data missing ({e.filename}); set names/minifigs limited")

    def _set_num(self, num: str) -> str | None:
        for cand in (f"{num}-1", num):
            if cand in self.sets:
                return cand
        hits = sorted(k for k in self.sets if k.split("-")[0] == num)
        return hits[0] if hits else None

    def theme_path(self, theme_id: str) -> str | None:
        names, seen = [], set()
        while theme_id and theme_id in self.themes and theme_id not in seen:
            seen.add(theme_id)
            t = self.themes[theme_id]
            names.append(t["name"])
            theme_id = t["parent_id"]
        return " / ".join(reversed(names)) or None

    def set_info(self, num: str) -> dict:
        sn = self._set_num(num)
        if not sn:
            return {}
        s = self.sets[sn]
        return {"rebrickable_set": sn, "name": s["name"], "year": s["year"],
                "theme": self.theme_path(s["theme_id"]), "num_parts": int(s["num_parts"] or 0),
                "img_url": s["img_url"]}

    def minifigs(self, num: str) -> list[dict]:
        sn = self._set_num(num)
        inv = self.set_inv.get(sn) if sn else None
        out = []
        for fig, qty in (self.inv_figs.get(inv[1], []) if inv else []):
            f = self.figs.get(fig, {})
            out.append({"fig_num": fig, "name": f.get("name") or fig, "qty": qty,
                        "img_url": f.get("img_url") or None})
        return out

    def fig_image(self, fig: dict) -> Path | None:
        """Local copy of a minifig picture (downloaded once)."""
        url = fig.get("img_url")
        if not url:
            return None
        d = self.dir / "minifigs"
        d.mkdir(exist_ok=True)
        p = d / f"{fig['fig_num']}{Path(url).suffix or '.jpg'}"
        if p.exists() and p.stat().st_size > 0:
            return p
        return p if _fetch(url, p, self.log) else None

    def colour_hex(self, name: str | None) -> str | None:
        return self.colors.get(name or "")
