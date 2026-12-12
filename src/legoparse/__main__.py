"""python -m legoparse [PDF or folder ...] [-o dist/sets]

Normally run through src/build.py, which also builds the website.

Each PDF is one set. A folder of PDFs (e.g. pdfs/10276/) is one set made of several booklets,
read in filename order.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import pymupdf

from .catalog import Catalog, find_seeds
from .export import export_set
from .layout import build_steps, parse_index
from .match import Matcher
from .pdfdoc import Profile, load_pages
from .place import leftovers

ROOT = Path(__file__).resolve().parents[2]          # repo root (src/legoparse/ -> ..)
SKIP_DIRS = {"output", "dist", ".venv", "data", "src", "legoparse", "__pycache__"}


def discover(inputs: list[str]) -> list[list[Path]]:
    sets = []
    for raw in inputs:
        p = Path(raw)
        if p.is_file() and p.suffix.lower() == ".pdf":
            sets.append([p])
        elif p.is_dir():
            pdfs = sorted(x for x in p.iterdir() if x.suffix.lower() == ".pdf")
            subdirs = [d for d in sorted(p.iterdir()) if d.is_dir() and d.name not in SKIP_DIRS
                       and not d.name.startswith(".")]
            if Path(raw).resolve() not in (Path.cwd(), ROOT, ROOT / "instructions") and pdfs and not any(
                    any(x.suffix.lower() == ".pdf" for x in d.iterdir()) for d in subdirs):
                sets.append(pdfs)      # explicit folder of booklets = one set
                continue
            sets += [[x] for x in pdfs]
            for d in subdirs:
                inner = sorted(x for x in d.iterdir() if x.suffix.lower() == ".pdf")
                if inner:
                    sets.append(inner)
    return sets


def set_meta(paths: list[Path], pages) -> dict:
    num = None
    for pg in pages[:2]:
        for s in pg.spans:
            if s.size >= 15 and re.fullmatch(r"\d{4,7}", s.text):
                num = s.text
                break
        if num:
            break
    if not num:
        m = re.search(r"(\d{4,7})", " ".join(p.stem for p in paths) + " " + paths[0].parent.name)
        num = m.group(1) if m else None
    name = re.sub(r"(?i)\b(lego ?set|lego)\b|\d{4,7}|[-_]+", " ", paths[0].stem).strip()
    name = re.sub(r"\s+", " ", name).title() or None
    return {"set_number": num, "name": name, "source_pdfs": [p.name for p in paths]}


def process(paths: list[Path], out_root: Path, catalog: Catalog, args,
            out_dir: Path | None = None, set_number: str | None = None) -> dict | None:
    t0 = time.time()
    prof = Profile()
    warnings: list[str] = []
    def log(msg):
        print(f"  {msg}", flush=True)
    def warn(msg):
        warnings.append(msg)

    docs, pages = {}, []
    for i, p in enumerate(paths, start=1):
        doc = pymupdf.open(p)
        docs[i] = doc
        pages += load_pages(doc, i, len(pages))
    n_steps = sum(1 for pg in pages for s in pg.spans if prof.is_("step", s.size) and s.text.isdigit())
    if n_steps < 5:
        log(f"skip {', '.join(p.name for p in paths)}: doesn't look like a LEGO instruction booklet "
            f"({len(pages)} pages, {n_steps} step numbers)")
        return None
    meta = set_meta(paths, pages)
    if set_number:
        meta["set_number"] = set_number
    print(f"\n== {meta['set_number']} {meta['name'] or ''} ({len(pages)} pages, "
          f"{len(paths)} booklet(s))", flush=True)

    steps, items, events = build_steps(pages, prof, warn)
    index = parse_index(pages, prof)
    log(f"{sum(1 for s in steps if s.kind == 'step')} steps, "
        f"{len({s.bag for s in steps if s.bag is not None})} bags, {len(items)} callout entries, "
        f"index: {len(index)} elements / {sum(e.qty for e in index)} pcs")
    if not index:
        log("WARNING: no parts index found; element IDs cannot be resolved")

    matcher = Matcher(docs, index, log)
    matcher.run(items, steps, events)

    used = {}
    for st in steps:
        for u in [st] + st.subs:
            if not u.counts:
                continue
            for it in u.items:
                if it.element_id:
                    used[it.element_id] = used.get(it.element_id, 0) + it.qty * u.multiplier
    # bag-start loose parts count only where the index says steps don't already cover them
    remaining = {e.element_id: e.qty - used.get(e.element_id, 0) for e in index}
    for st in steps:
        if st.kind != "intro":
            continue
        for it in st.items:
            r = remaining.get(it.element_id, 0)
            if r > 0:
                it.counted = min(it.qty, r)
                remaining[it.element_id] -= it.counted
                used[it.element_id] = used.get(it.element_id, 0) + it.counted
    extra = leftovers(index, used)
    if extra:
        log(f"{len(extra)} index elements ({sum(q for _, q in extra)} pcs) not in any step callout "
            f"(minifigure parts etc.); listed without a bag")

    if out_dir is None:
        out_dir = out_root / (meta["set_number"] or paths[0].stem)
    res = export_set(out_dir, meta, docs, steps, index, extra, catalog, matcher, log,
                     dpi=args.dpi, step_images=not args.no_step_images)
    if warnings:
        res["checks"]["layout_warnings"] = warnings
        import json
        name = f"{meta['set_number']}.json" if meta.get("set_number") else "set.json"
        with open(out_dir / name, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
    log(f"done in {time.time() - t0:.0f}s")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(prog="legoparse", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", default=[str(ROOT / "instructions")],
                    help="PDF files or folders (default: instructions/)")
    ap.add_argument("-o", "--output", default=str(ROOT / "dist" / "sets"),
                    help="output folder (default: dist/sets)")
    ap.add_argument("--dpi", type=int, default=150, help="resolution of step images (default 150)")
    ap.add_argument("--no-step-images", action="store_true", help="skip rendering step images")
    ap.add_argument("--seed", action="append", default=None,
                    help="checklist CSV with LEGO part names to reuse (default: any found here)")
    ap.add_argument("--data", default=str(ROOT / "data"), help="cache folder for Rebrickable data")
    args = ap.parse_args(argv)

    sets = discover(args.inputs)
    if not sets:
        print("no PDFs found", file=sys.stderr)
        return 1
    seeds = [Path(s) for s in args.seed] if args.seed else find_seeds(ROOT)
    catalog = Catalog(Path(args.data), seeds, lambda m: print(f"  {m}", flush=True))
    out_root = Path(args.output)
    for paths in sets:
        process(paths, out_root, catalog, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
