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
data/           downloaded caches (Rebrickable tables, minifig and part pictures, the LDraw library). Safe to delete.
dist/           the generated website. Safe to delete; ./build.sh recreates it.
```

## Adding a set
1. Run `./download.py 75192` (one or more set numbers). It finds the booklets on lego.com, records them in
   `sets.json` and downloads them. Sets with several booklets are saved as `75192-1.pdf`, `75192-2.pdf` and so on.
   Or save a PDF as `instructions/<set number>.pdf` yourself; the next `./download.py` run adds it to `sets.json`.
2. Run `./build.sh`. Only new or changed PDFs are parsed; the site is rebuilt every time.
3. Commit `sets.json`, and run `./deploy.sh` to put the site online at https://mx-legoset.web.app.

### Legacy sets (old sets, no bags, scanned or missing booklets)
`./download.py 6080` adds a set lego.com has no booklets for as `"legacy": true`, with its name, theme and year from
Rebrickable. You can also add `"legacy": true` to any set in `sets.json` by hand (7641 has it: its booklets are scans).
Legacy sets aren't parsed. Their checklists and re-bag sorter use Rebrickable's parts inventory, with every piece in
one "All pieces" group (spares and minifigure parts listed apart). The instructions are the booklet's pages, one per
slide: save scans as `instructions/<set>.pdf` (or `-1.pdf`, `-2.pdf` …) and rebuild. They're marked "Legacy" on the site.

### Seasonal & extras (advent calendars, holiday sets, add-ons)
A set's `"kind"` in `sets.json` moves it out of the main grid into the **Seasonal & extras** section under it
(`dist/index.html#extras`), in smaller cards: `"advent"` (advent calendars), `"seasonal"` (Christmas and other holiday
sets and decorations) or `"addon"` (small extensions: polybags, gifts with purchase, add-on packs). `./download.py`
fills it in from Rebrickable's Seasonal/Advent themes when it adds a set; set or change it by hand for anything else.
Keep `"theme"` as the real theme (Friends, City …) so the theme chips still find it.
Advent calendars usually have no booklet on lego.com (the builds are printed on the box), so they come in as legacy sets.

### Sets with more than one version of the booklet
LEGO sometimes changes parts after a set first ships, and prints a new booklet. lego.com may still link the old one
(75101: lego.com has 515-piece booklets, the box had booklet 6175800 with 531). The number is on the back of your
booklet: put it in the set's `booklets` URL (`https://www.lego.com/cdn/product-assets/product.bi.core.pdf/<number>.pdf`),
add `"pinned": true` so `./download.py --refresh` keeps it, and list the other versions under `"other_booklets"`
(`url`, `pieces`, `note`): the set's page then says which booklet the site follows and how the others differ.
Delete `instructions/<set>.pdf` and run `./download.py` and `./build.sh <set>`.

Without the right booklet, `"inventory_version": 2` makes the checklists follow that version of the set's
Rebrickable inventory instead of the booklet (the step pictures stay the booklet's).

`./download.py --dry-run` shows what would be downloaded; `./download.py --refresh` looks every set up again if a link stops working.

The first run creates `.venv` and installs `requirements.txt`. Options:
- `./build.sh --force`: re-parse every PDF (after changing the parser)
- `./build.sh 75104`: re-parse just that set
- `./build.sh --site-only`: rebuild the HTML only (after changing `src/webgen/`)
- `./build.sh --dpi 200`: sharper step images

## The site
- `dist/index.html`: every set, grouped by theme, with its cover (page 1 of the first booklet), name, pieces, pages, bags and minifigures.
- `dist/sets/<n>/index.html`: set overview. At the bottom: LEGO's description of the set, its specifications (ages,
  model size, designer, original price, on sale from/to) and useful links (LEGO.com, the instruction PDFs, Brickset,
  Rebrickable, BrickLink). Links to four sections:
  - **Builder** (instructions.html): slideshow. The current step is shown large, with upcoming steps as thumbnails along the bottom.
    Use ← → or space to move, P to show the parts for the step, and swipe on a phone. Your place is remembered.
  - **Bags** (checklist-short.html): one compact list per bag, sorted by colour, laid out to print on few pages
    (about 3 pages for 1,000 pieces). You can turn off pictures or names to save more paper or ink.
  - **Full** (checklist-full.html): every step with its picture and parts (name, colour, element and design ID). Ticks are saved.
  - **Filters** (rebag.html): for putting a finished set back into its bags for the next builder.
    Search for a piece (or filter by colour) to see which bag(s) it goes into and how many go in each.
    Click a piece's picture to zoom in (← → for the next piece) and compare its real size with a 2×4 brick.
    **Group by** any order of colour family (all the blues, all the beiges …), size (tiny 1×1, small 1×2, medium up
    to 2×4, large up to 4×4 or 16 studs, XL) and style (brick, plate, tile, slope, wedge, bracket, Technic peg …).
    The **sorting wizard** recommends an order from the set's colours (mostly one colour like Batman or Star Wars:
    size first; colourful like Friends: colour first; mostly Technic: style first) and walks through one pile at a time.
    Groups are boxed sections with sticky headings; click a heading to collapse it (remembered). Dots above each
    picture show its studs (2×4 = eight; hollow for tiles and Technic lengths; none over 10). Tap a bag button when
    all of a piece are in, or − / + to count them one at a time; progress is kept in the browser until **Start over**.
    A slider sets the picture size and swatches the background behind the pictures (shared by every set).
    The rules are in `src/webgen/sorting.py`.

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
- Description and specifications: Brickset's set page (LEGO.com's product pages refuse scripted requests), fetched
  once per set and cached in `data/brickset/`.
- Part pictures on the site: Rebrickable's 500 px LDraw render in the element's colour, else LEGO's 192 px element
  photo, else the booklet's own (small) parts-index picture. The size gauge uses the booklet picture's size, since
  the parts index draws every piece at one scale (about 0.8 pt per mm).
  If Rebrickable has no minifigure list for a set, the minifigure parts from the booklet are shown instead.
- 3D part views (the zoom's "3D: turn & light" tab): models from the LDraw parts library (`complete.zip`, about
  140 MB, downloaded once into `data/ldraw/`). `src/webgen/ldraw.py` flattens each part into a small mesh
  (`dist/assets/3d/*.ldm`, shared by every set); `static/view3d.js` draws it with WebGL2, with one movable light and
  shadows. Printed parts fall back to the plain part's shape; parts with no model keep only the picture.

`dist/sets/<n>/<n>.json` holds the full parsed data: `pieces` (one entry per physical piece, in build order),
`bags` (bag → steps → parts), `no_bag`, `parts` and `checks` (index total vs checklist total, low-confidence matches).

## Known limits
- Minifigure pieces have no step callouts, so they are listed under "Minifigure parts", not a numbered bag.
- Very similar parts (pin-hole vs axle-hole Technic bricks, one part under two element IDs) are sometimes
  swapped. They are marked **?** in the checklists.
- Booklets in other layouts (very old ones, or scanned PDFs) may need different font sizes in `Profile`.
