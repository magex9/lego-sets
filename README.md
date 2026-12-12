# LEGO sets: instruction PDFs → checklists and a browsable site

Put a LEGO instruction booklet in `instructions/`, run `./build.sh`, and open `dist/index.html`.

On a fresh clone: `./download.py && ./build.sh`. The PDFs aren't in git (too big); `sets.json` points to them on lego.com.

```
sets.json       the sets you have: number, name, theme, year, pieces and each booklet's lego.com URL
                and size (committed instead of the PDFs). Name and theme are used on the site; edit them freely.
download.py     downloads any booklet in sets.json that isn't in instructions/ yet
deploy.sh       download + build + deploy to Firebase Hosting
instructions/   the booklets, named by set number: 75104.pdf
                (several booklets for one set: 10276-1.pdf, 10276-2.pdf ...)
src/            the builder
  build.py        entry point: parses new/changed PDFs, then writes the site
  legoparse/      PDF → steps, bags and parts (JSON)
  webgen/         JSON → HTML pages; static/ holds the shared CSS and JS
data/           downloaded caches (Rebrickable tables, minifig pictures). Safe to delete.
dist/           the generated website. Safe to delete; ./build.sh recreates it.
```

## Adding a set
1. Run `./download.py 75192` (one or more set numbers). It finds the booklets on lego.com, records them in
   `sets.json` and downloads them. Sets with several booklets are saved as `75192-1.pdf`, `75192-2.pdf` and so on.
   Or save a PDF as `instructions/<set number>.pdf` yourself; the next `./download.py` run adds it to `sets.json`.
2. Run `./build.sh`. Only new or changed PDFs are parsed; the site is rebuilt every time.
3. Commit `sets.json`, and run `./deploy.sh` to put the site online at https://mx-legoset.web.app.

`./download.py --dry-run` shows what would be downloaded; `./download.py --refresh` looks every set up again if a link stops working.

The first run creates `.venv` and installs `requirements.txt`. Options:
- `./build.sh --force`: re-parse every PDF (after changing the parser)
- `./build.sh 75104`: re-parse just that set
- `./build.sh --site-only`: rebuild the HTML only (after changing `src/webgen/`)
- `./build.sh --dpi 200`: sharper step images

## The site
- `dist/index.html`: every set, grouped by theme, with its cover (page 1 of the first booklet), name, pieces, pages, bags and minifigures.
- `dist/sets/<n>/index.html`: set overview, with links to four sections:
  - **Instructions**: slideshow. The current step is shown large, with upcoming steps as thumbnails along the bottom.
    Use ← → or space to move, P to show the parts for the step, and swipe on a phone. Your place is remembered.
  - **Quick checklist**: one compact list per bag, sorted by colour, laid out to print on few pages
    (about 3 pages for 1,000 pieces). You can turn off pictures or names to save more paper or ink.
  - **Full checklist**: every step with its picture and parts (name, colour, element and design ID). Ticks are saved.
  - **Re-bag sorter**: for putting a finished set back into its bags for the next builder.
    Search for a piece (or filter by colour) to see which bag(s) it goes into and how many go in each.

Ticks and your place are saved in the browser (localStorage), separately for each set.
Everything is static, so the site works opened straight from disk or hosted anywhere.

## Hosting
`./deploy.sh` downloads any missing PDFs, builds `dist/` and deploys it to Firebase Hosting at
https://mx-legoset.web.app (project `mx-legoset`, config in `firebase.json`). It runs from your machine
using your `firebase login`; nothing runs on GitHub.

## Where the data comes from
- Steps, bag numbers, "Nx" counts and the parts index are real text in LEGO's PDFs (see `Profile` in
  `src/legoparse/pdfdoc.py` for the font sizes). Each part in a step callout is matched to a parts-index
  picture by colour and shape, with the constraint that each element's total must equal the index count.
- Part names and colours: seed checklist CSVs if present (any `*.csv` with "Element ID" and "Part name" columns), then
  Rebrickable's free data downloads.
- Set name, year, theme and the minifigure list with pictures: Rebrickable (`sets`, `inventories`, `minifigs`).
  If Rebrickable has no minifigure list for a set, the minifigure parts from the booklet are shown instead.

`dist/sets/<n>/<n>.json` holds the full parsed data: `pieces` (one entry per physical piece, in build order),
`bags` (bag → steps → parts), `no_bag`, `parts` and `checks` (index total vs checklist total, low-confidence matches).

## Known limits
- Minifigure pieces have no step callouts, so they are listed under "Minifigure parts", not a numbered bag.
- Very similar parts (pin-hole vs axle-hole Technic bricks, one part under two element IDs) are sometimes
  swapped. They are marked **?** in the checklists.
- Booklets in other layouts (very old ones, or scanned PDFs) may need different font sizes in `Profile`.
