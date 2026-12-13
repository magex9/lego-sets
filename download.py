#!/usr/bin/env python3
"""Download LEGO instruction PDFs listed in sets.json into instructions/.

The PDFs are too big to commit, so sets.json keeps a pointer to each booklet on lego.com
(URL and file size) and this script fetches whatever is missing.

    ./download.py                 download every set in sets.json that isn't in instructions/ yet
    ./download.py 10276 42115     add these sets (looked up on lego.com), then download them
    ./download.py --dry-run       show what would be downloaded
    ./download.py --refresh       look every set up on lego.com again (if a link stops working);
                                  sets with "pinned": true keep the booklets sets.json lists

PDFs you put in instructions/ yourself (<set number>.pdf) are added to sets.json automatically,
so committing sets.json is enough to get them back on another machine.

Sets lego.com has no booklets for (older sets) are added as "legacy": true with details from
Rebrickable. The site then builds their checklist from Rebrickable's parts inventory, and shows
any scans you put in instructions/ page by page.
Then run ./build.sh to build the website.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "sets.json"
INSTRUCTIONS = ROOT / "instructions"
PAGE = "https://www.lego.com/{locale}/service/building-instructions/{num}"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131 Safari/537.36"}
NAME_RE = re.compile(r"^(\d{3,7})(?:[-_ ].*)?$")


FIELDS = ("number", "name", "theme", "year", "pieces", "kind", "legacy", "inventory_version", "pinned", "booklets",
          "other_booklets")
# "kind": sets shown apart on the home page, under the main sets ("Seasonal & extras"):
#   advent    advent calendars
#   seasonal  Christmas and other holiday sets and decorations
#   addon     small extensions: polybags, gifts with purchase, add-on packs
# Missing: a main set. Guessed from Rebrickable's themes when a set is added; edit it freely.
KINDS = ("advent", "seasonal", "addon")
REBRICKABLE = ROOT / "data" / "rebrickable"


def load() -> dict:
    """sets.json is a list of sets; returned keyed by set number."""
    if not MANIFEST.exists():
        return {}
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if isinstance(data, dict):  # older format: {"75104": {...}}
        data = [{"number": k, **v} for k, v in data.items()]
    return {str(x["number"]): x for x in data}


def save(sets: dict) -> None:
    rows = sorted(sets.values(), key=lambda x: (len(x["number"]), x["number"]))
    rows = [{k: x[k] for k in FIELDS if x.get(k) is not None} for x in rows]
    MANIFEST.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def clean(text: str | None) -> str | None:
    """'LEGO® Star Wars™' -> 'Star Wars'"""
    if not text:
        return None
    text = re.sub(r"[™®©]", "", text)
    text = re.sub(r"^\s*LEGO\s+", "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip() or None


def lookup(num: str, locale: str) -> dict:
    """Find a set's booklets on lego.com's building-instructions page."""
    req = urllib.request.Request(PAGE.format(locale=locale, num=num), headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        html = r.read().decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise RuntimeError("page layout not recognised (no __NEXT_DATA__)")

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("buildingInstructions"), list):
                yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    for product in walk(json.loads(m.group(1))):
        booklets = [{"url": b["pdf"]["pdfUrl"], "size": int(b["pdf"].get("fileSize") or 0)}
                    for b in product["buildingInstructions"]
                    if not b.get("isAdditionalInfoBooklet") and (b.get("pdf") or {}).get("pdfUrl")]
        if booklets:
            theme = product.get("theme") or {}
            pieces = str(product.get("setPieceCount") or "")
            return {"number": num, "name": clean(product.get("name")),
                    "theme": clean(theme.get("themeName") if isinstance(theme, dict) else theme),
                    "year": int(product["year"]) if str(product.get("year") or "").isdigit() else None,
                    "pieces": int(pieces) if pieces.isdigit() else None,
                    "booklets": booklets}
    raise RuntimeError("no instruction booklets listed")


def rebrickable_set(num: str) -> dict | None:
    """Name, theme, year and pieces from Rebrickable's sets table (downloaded by the build)."""
    import csv
    import gzip
    try:
        with gzip.open(REBRICKABLE / "sets.csv.gz", "rt", encoding="utf-8") as f:
            row = next((r for r in csv.DictReader(f) if r["set_num"] in (f"{num}-1", num)), None)
        if not row:
            return None
        with gzip.open(REBRICKABLE / "themes.csv.gz", "rt", encoding="utf-8") as f:
            themes = {r["id"]: r for r in csv.DictReader(f)}
    except FileNotFoundError:
        return None
    t = themes.get(row["theme_id"])
    while t and t["parent_id"] in themes:          # top-level theme, as on the site
        t = themes[t["parent_id"]]
    return {"number": num, "name": row["name"], "theme": t["name"] if t else None,
            "year": int(row["year"]), "pieces": int(row["num_parts"] or 0), "legacy": True, "booklets": []}


def guess_kind(num: str, name: str | None) -> str | None:
    """advent / seasonal from Rebrickable's theme tree (Seasonal > Advent > Friends) or the name; else None."""
    import csv
    import gzip
    if name and "advent calendar" in name.lower():
        return "advent"
    try:
        with gzip.open(REBRICKABLE / "sets.csv.gz", "rt", encoding="utf-8") as f:
            row = next((r for r in csv.DictReader(f) if r["set_num"] in (f"{num}-1", num)), None)
        with gzip.open(REBRICKABLE / "themes.csv.gz", "rt", encoding="utf-8") as f:
            themes = {r["id"]: r for r in csv.DictReader(f)}
    except FileNotFoundError:
        return None
    path, t = [], themes.get(row["theme_id"]) if row else None
    while t:
        path.append(t["name"])
        t = themes.get(t["parent_id"])
    if "Advent" in path:
        return "advent"
    if path and path[-1] == "Seasonal":
        return "seasonal"
    return None


def filenames(num: str, n: int) -> list[str]:
    return [f"{num}.pdf"] if n == 1 else [f"{num}-{i}.pdf" for i in range(1, n + 1)]


def local_sets() -> set[str]:
    return {m.group(1) for p in INSTRUCTIONS.glob("*.[pP][dD][fF]") if (m := NAME_RE.match(p.stem))}


def fetch(url: str, dest: Path, size: int) -> None:
    tmp = dest.with_suffix(".pdf.part")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or size or 0)
        got = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            got += len(chunk)
            if total:
                print(f"\r    {got / 1e6:6.1f} / {total / 1e6:.1f} MB", end="", flush=True)
    print()
    if size and tmp.stat().st_size != size:
        tmp.unlink()
        raise RuntimeError(f"got {got:,} bytes, expected {size:,}; try --refresh")
    tmp.rename(dest)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("add", nargs="*", help="set numbers to add to sets.json")
    ap.add_argument("--refresh", action="store_true", help="look every set up on lego.com again")
    ap.add_argument("--dry-run", action="store_true", help="only show what would be downloaded")
    ap.add_argument("--locale", default="en-us", help="lego.com locale for the lookup (default en-us)")
    args = ap.parse_args(argv)

    INSTRUCTIONS.mkdir(exist_ok=True)
    sets = load()
    have = local_sets()
    wanted = [n.split("-")[0] for n in args.add]
    bad = [n for n in wanted if not n.isdigit()]
    if bad:
        print(f"not set numbers: {', '.join(bad)}", file=sys.stderr)
        return 2

    # look up: newly requested sets, local PDFs not yet recorded, sets without a theme yet,
    # or everything with --refresh
    incomplete = {n for n, x in sets.items() if not x.get("theme")}
    todo = sorted(set(wanted) | (have - set(sets)) | incomplete | (set(sets) if args.refresh else set()))
    changed = False
    for num in todo:
        if num in sets and not args.refresh and num not in incomplete:
            continue
        if sets.get(num, {}).get("pinned"):
            if args.refresh:
                print(f"{num}: pinned to its booklets in sets.json, not looked up again")
            continue
        print(f"{num}: looking up on lego.com ...", flush=True)
        try:
            info = lookup(num, args.locale)
        except Exception as e:
            old = sets.get(num)
            if old and old.get("legacy"):
                continue
            info = rebrickable_set(num) if num in wanted else None
            if not info:
                print(f"  could not find instructions for {num}: {e}", file=sys.stderr)
                continue
            if old:
                info.update({k: v for k, v in old.items() if v})   # keep your edits and booklets
                info["legacy"] = True
            info["kind"] = info.get("kind") or guess_kind(num, info.get("name"))
            sets[num] = info
            changed = True
            print(f"  not on lego.com: added {info['name']} ({info.get('theme')}, {info.get('year')}) as a legacy set.\n"
                  f"  Its checklist comes from Rebrickable; put scans in instructions/{num}.pdf for the instructions.")
            continue
        old = sets.get(num, {})
        info["kind"] = old.get("kind") or guess_kind(num, info.get("name"))
        sets[num] = info
        changed = True
        print(f"  {info['name']} ({info.get('theme') or 'no theme'}, {info.get('year') or '?'}): "
              f"{len(info['booklets'])} booklet(s)" + (f", shown under extras as {info['kind']}" if info["kind"] else ""))
    if changed and not args.dry_run:
        save(sets)
        print(f"updated {MANIFEST.name}")

    failed = 0
    for num, info in sets.items():
        names = filenames(num, len(info["booklets"]))
        if num in have and not any((INSTRUCTIONS / n).exists() for n in names):
            continue   # already here under another name (e.g. one combined PDF)
        for name, b in zip(names, info["booklets"]):
            dest = INSTRUCTIONS / name
            if dest.exists():
                if b["size"] and dest.stat().st_size != b["size"]:
                    print(f"{name}: size differs from lego.com's ({dest.stat().st_size:,} vs "
                          f"{b['size']:,}); kept yours. Delete it to download again.")
                continue
            print(f"{name}: {info['name']} ({b['size'] / 1e6:.0f} MB)" + (" [dry run]" if args.dry_run else ""))
            if args.dry_run:
                continue
            try:
                fetch(b["url"], dest, b["size"])
            except Exception as e:
                failed += 1
                print(f"  failed: {e}", file=sys.stderr)
    if not failed and not args.dry_run:
        print("instructions/ is up to date. Run ./build.sh to rebuild the site.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
