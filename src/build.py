"""Build everything: instructions/*.pdf -> dist/ website.

    .venv/bin/python src/build.py            # parse new/changed PDFs, then rebuild the site
    .venv/bin/python src/build.py --force    # re-parse every PDF
    .venv/bin/python src/build.py 75104      # only (re)parse this set; site still lists all

instructions/ naming:
    75104.pdf                    one booklet
    10276-1.pdf, 10276-2.pdf     several booklets of one set, read in name order
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from legoparse.__main__ import process                    # noqa: E402
from legoparse.catalog import Catalog, find_seeds         # noqa: E402
from webgen.generate import build_site                     # noqa: E402
from webgen.rebrickable import Rebrickable                 # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(r"^(\d{3,7})(?:[-_ ].*)?$")


def log(msg):
    print(f"  {msg}", flush=True)


def find_sets(folder: Path) -> list[tuple[str, list[Path]]]:
    groups = defaultdict(list)
    for p in sorted(folder.glob("*.pdf")) + sorted(folder.glob("*.PDF")):
        m = NAME_RE.match(p.stem)
        if not m:
            log(f"ignoring {p.name}: name it <set number>.pdf (or <set number>-1.pdf, -2.pdf ...)")
            continue
        groups[m.group(1)].append(p)
    return sorted(groups.items())


def needs_parse(num: str, pdfs: list[Path], out: Path) -> bool:
    j = out / f"{num}.json"
    if not j.exists():
        return True
    if any(p.stat().st_mtime > j.stat().st_mtime for p in pdfs):
        return True
    try:
        src = json.loads(j.read_text(encoding="utf-8"))["set"]["source_pdfs"]
    except Exception:
        return True
    return len(src) != len(pdfs)      # booklet added or removed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("only", nargs="*", help="set numbers to (re)parse (default: new or changed ones)")
    ap.add_argument("--force", action="store_true", help="re-parse even if up to date")
    ap.add_argument("--dpi", type=int, default=150, help="resolution of step images (default 150)")
    ap.add_argument("--site-only", action="store_true", help="don't parse anything, just rebuild HTML")
    args = ap.parse_args(argv)

    instructions, dist, data = ROOT / "instructions", ROOT / "dist", ROOT / "data"
    manifest = {}
    if (ROOT / "sets.json").exists():
        manifest = {str(x["number"]): x for x in json.loads((ROOT / "sets.json").read_text(encoding="utf-8"))}
    legacy = {n for n, x in manifest.items() if x.get("legacy")}
    sets = find_sets(instructions)
    # legacy sets need no booklet: their checklist comes from Rebrickable's inventory
    sets = sorted(sets + [(n, []) for n in legacy - {n for n, _ in sets}])
    if not sets:
        print(f"no PDFs in {instructions}", file=sys.stderr)
        return 1

    todo = []
    if not args.site_only:
        for num, pdfs in sets:
            out = dist / "sets" / num
            if args.only and num not in args.only:
                continue
            if num in legacy:            # scanned or missing booklets: shown page by page, not parsed
                continue
            if args.force or args.only or needs_parse(num, pdfs, out):
                todo.append((num, pdfs, out))
    if todo:
        catalog = Catalog(data, find_seeds(ROOT), log)
        popts = argparse.Namespace(dpi=args.dpi, no_step_images=False)
        for num, pdfs, out in todo:
            process(pdfs, out.parent, catalog, popts, out_dir=out, set_number=num)
    elif not args.site_only:
        print("all sets up to date (use --force to re-parse)")

    print("\n== website")
    build_site(dist, sets, Rebrickable(data, log), log, manifest)
    print(f"\nopen {dist / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
