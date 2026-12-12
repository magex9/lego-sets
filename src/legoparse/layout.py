"""Turn page spans/images into bags, steps, sub-steps, callout items and the parts index."""
from __future__ import annotations

from dataclasses import dataclass, field

from .pdfdoc import COUNT_RE, INT_RE, Img, Page, Profile, Span


@dataclass
class Item:
    """One callout entry: a part image with its "Nx" label."""
    page: Page
    qty: int
    label: Span
    img: Img | None
    element_id: str | None = None
    confidence: float | None = None
    counted: int = 0          # for bag-start loose parts: pieces counted in the checklist


@dataclass
class Anchor:
    kind: str          # "step" | "sub"
    num: int
    page: Page
    span: Span
    col: int = 0


@dataclass
class Step:
    kind: str                      # "step" | "sub" | "intro"
    num: int | None
    bag: int | None                # first bag of the group the step belongs to
    book: int
    page: Page
    anchor: Anchor | None
    items: list = field(default_factory=list)
    subs: list = field(default_factory=list)   # for main steps
    multiplier: int = 1                         # applied multiplier (resolved later)
    mult_candidate: int = 1                     # big \"Nx\" seen for this build unit
    mult_nested: int = 1   # product of every "Nx" around it (a sub-build inside a sub-build); match.py tries it too
    counts: bool = True    # False for "+ loose parts" previews on bag pages (also shown in steps)
    extra_pages: list = field(default_factory=list)
    bags: list = field(default_factory=list)    # every bag opened together for this step: [3, 4]
    repeat_of: "Step | None" = None   # same step again on another colour path (21329): its parts count once
    alt_of: list = field(default_factory=list)  # first-path steps with this number (match.py picks repeat_of)


@dataclass
class MultEvent:
    n: int          # "2x" -> 2
    end: Step       # last main step of the repeated run
    page: Page


@dataclass
class IndexEntry:
    element_id: str
    qty: int
    page: Page
    img: Img | None


# ---------------------------------------------------------------- helpers

def find_image_above(label: Span, images: list[Img], dx=6.0, dy=7.0, loose=False) -> Img | None:
    """LEGO puts the part picture directly above its count, left edges aligned."""
    best, best_cost = None, None
    for im in images:
        x0, y0, x1, y1 = im.bbox
        if abs(x0 - label.x0) > dx or abs(y1 - label.y0) > dy:
            continue
        if (x1 - x0) < 5 or (y1 - y0) < 5:
            continue
        cost = abs(x0 - label.x0) + abs(y1 - label.y0) - 0.001 * im.area
        if best is None or cost < best_cost:
            best, best_cost = im, cost
    if best is None and loose:
        # bag-start loose parts: big plates with the count beside/below a corner
        for im in images:
            x0, y0, x1, y1 = im.bbox
            if (x1 - x0) < 12 or (y1 - y0) < 8:
                continue
            gap = label.y0 - y1
            if -12 <= gap <= 30 and x0 - 25 <= label.x0 <= x1:
                cost = abs(gap) + 0.2 * abs(label.x0 - x0)
                if best is None or cost < best_cost:
                    best, best_cost = im, cost
    return best


def is_index_page(page: Page, prof: Profile) -> bool:
    n = sum(1 for s in page.spans if prof.is_("index", s.size) and COUNT_RE.match(s.text))
    return n >= 8


def parse_index(pages: list[Page], prof: Profile) -> list[IndexEntry]:
    out = []
    for pg in pages:
        if not is_index_page(pg, prof):
            continue
        small = [s for s in pg.spans if prof.is_("index", s.size)]
        ids = [s for s in small if INT_RE.match(s.text) and 5 <= len(s.text) <= 8]
        for lab in small:
            m = COUNT_RE.match(lab.text)
            if not m:
                continue
            cand = [s for s in ids if abs(s.x0 - lab.x0) < 4 and -2 < s.y0 - lab.y1 < 5]
            if not cand:
                continue
            eid = min(cand, key=lambda s: abs(s.y0 - lab.y1)).text
            out.append(IndexEntry(eid, int(m.group(1)), pg, find_image_above(lab, pg.images)))
    # an element can be listed twice (e.g. across pages); merge
    merged: dict[str, IndexEntry] = {}
    for e in out:
        if e.element_id in merged:
            merged[e.element_id].qty += e.qty
        else:
            merged[e.element_id] = e
    return list(merged.values())


def cluster_callouts(items: list[Item], gap: float = 34.0) -> list[list[Item]]:
    """Group callout entries that sit together in one callout box."""
    boxes: list[list[Item]] = []
    def rect(it):
        x0, y0 = (it.img.bbox[0], it.img.bbox[1]) if it.img else (it.label.x0, it.label.y0 - 10)
        return x0, y0, max(it.label.x1, it.img.bbox[2] if it.img else 0), it.label.y1
    for it in items:
        r = rect(it)
        hits = []
        for b in boxes:
            for o in b:
                q = rect(o)
                if r[0] - q[2] < gap and q[0] - r[2] < gap and r[1] - q[3] < gap and q[1] - r[3] < gap:
                    hits.append(b)
                    break
        merged = [it]
        for b in hits:
            merged += b
            boxes.remove(b)
        boxes.append(merged)
    return boxes


def columns(page: Page, anchors: list[Anchor]) -> float | None:
    """Return the x of the column split, or None for a single column page."""
    mid = page.width / 2
    left = any(a.span.x0 < mid - 40 for a in anchors)
    right = any(a.span.x0 > mid - 40 for a in anchors)
    return mid if (left and right) else None


# ---------------------------------------------------------------- main walk

def continuation_marks(pages: list[Page], prof: Profile) -> set[int]:
    """"Continue in book 2": a big "2" by two book icons, at the right of a booklet's last step page.

    It's set in the same type as bag numbers, so taken for "bag 2 starts here" it split the
    set's bags wrongly. Returns the ids of those spans, to be ignored."""
    last = {}                       # per booklet: the last page with a step number
    for pg in pages:
        if any(INT_RE.match(s.text) and prof.is_("step", s.size) for s in pg.spans):
            last[pg.book] = max(last.get(pg.book, 0), pg.number)
    books = {pg.book for pg in pages}
    out = set()
    for pg in pages:
        if pg.book + 1 not in books or pg.number < last.get(pg.book, 10 ** 6) - 1:
            continue
        for s in pg.spans:
            if (INT_RE.match(s.text) and int(s.text) == pg.book + 1 and prof.is_("bag", s.size)
                    and s.x0 > 0.6 * pg.width):
                out.add(id(s))
    return out


def bag_previews(pages: list[Page], prof: Profile, ignore: set[int] = frozenset()) -> set[int]:
    """Bag markers on an overview page ("bag 1 builds this, bag 2 this ...") before the first step.

    They use the same type as the real bag-start markers, so they are told apart by the number
    being marked again later on. Returns the ids of those spans, to be ignored."""
    marks = []
    first_step = None
    for pg in pages:
        if is_index_page(pg, prof):
            continue
        for s in sorted(pg.spans, key=lambda s: s.y0):
            if not INT_RE.match(s.text):
                continue
            if prof.is_("bag", s.size) and id(s) not in ignore:
                marks.append((s, first_step is None))
            elif first_step is None and prof.is_("step", s.size):
                first_step = s
    out = set()
    for i, (s, before) in enumerate(marks):
        if before and any(t.text == s.text for t, _ in marks[i + 1:]):
            out.add(id(s))
    return out


def build_steps(pages: list[Page], prof: Profile, log) -> tuple[list[Step], list[Item]]:
    steps: list[Step] = []
    all_items: list[Item] = []
    events: list[MultEvent] = []
    bag = None
    # bag markers with no step between them (e.g. "3" and "4" on one overview page, then one
    # build shown once and done 2x) are opened together: first bag -> all bags of the group
    group: list[int] = []      # the bags opened together most recently (shared by its steps)
    after_bag = False
    book = 1
    preview = continuation_marks(pages, prof)
    preview |= bag_previews(pages, prof, preview)
    has_bags = any(INT_RE.match(s.text) and prof.is_("bag", s.size) and id(s) not in preview
                   for pg in pages if not is_index_page(pg, prof) for s in pg.spans)
    last_main: Step | None = None
    pending_subs: list[Step] = []
    # repeated sub-builds opened by a preview box ("2x" above the page's first sub-step), not yet closed by
    # their end marker: [index in pending_subs where it starts, N]
    opens: list[list[int]] = []
    restarts: list[int] = []     # where the sub-step numbering went back to 1: maybe a sub-build inside

    def unclosed():
        """Preview with no end marker seen: still build those sub-steps N times (no nesting)."""
        for start, n in opens:
            for s in pending_subs[start:]:
                if s.items:
                    s.mult_candidate = max(s.mult_candidate, n)
                    s.mult_nested = max(s.mult_nested, n)
        opens.clear()
        restarts.clear()

    for pg in pages:
        if is_index_page(pg, prof):
            continue
        ints = [s for s in pg.spans if INT_RE.match(s.text)]
        bags = [s for s in ints if prof.is_("bag", s.size) and id(s) not in preview]
        anchors = [Anchor("step", int(s.text), pg, s) for s in ints if prof.is_("step", s.size)]
        anchors += [Anchor("sub", int(s.text), pg, s) for s in ints if prof.is_("sub", s.size)]
        mults = [s for s in pg.spans if prof.is_("multiplier", s.size) and COUNT_RE.match(s.text)]
        labels = [s for s in pg.spans if prof.is_("count", s.size) and COUNT_RE.match(s.text)]

        split = columns(pg, anchors)
        col_of = (lambda x: 0) if split is None else (lambda x: 0 if x < split - 40 else 1)
        for a in anchors:
            a.col = col_of(a.span.x0)

        # callout items -> nearest anchor below and left-aligned, same column
        items = []
        for lab in labels:
            it = Item(pg, int(COUNT_RE.match(lab.text).group(1)), lab, find_image_above(lab, pg.images))
            if it.img is None:
                log(f"p{pg.number}: count '{lab.text}' has no part image")
            items.append(it)
        owner: dict[int, list[Item]] = {}
        orphans: list[Item] = []
        for box in cluster_callouts(items):
            bx0 = min(it.label.x0 for it in box)
            by1 = max(it.label.y1 for it in box)
            bcol = col_of(bx0)
            best, best_cost = None, None
            for a in anchors:
                if a.col != bcol:
                    continue
                dy = a.span.y0 - by1
                dx = a.span.x0 - bx0
                if dy < -4 or dy > 130 or dx < -260 or dx > 40:
                    continue
                cost = dy + 0.25 * abs(dx) - (15 if a.kind == "step" else 0)
                if best is None or cost < best_cost:
                    best, best_cost = a, cost
            if best is None:
                orphans += box
            else:
                owner.setdefault(id(best), []).extend(box)
        all_items += items

        # bag markers and anchors in reading order (column, then top-down)
        order = [("bag", col_of(s.x0), s.y0, s) for s in bags]
        order += [("anchor", a.col, a.span.y0, a) for a in anchors]
        order.sort(key=lambda e: (e[1], e[2]))

        if orphans:
            # callout with no step number: bag-start page (minifig / loose parts)
            taken = {id(it.img) for it in items if it.img is not None}
            for it in orphans:
                if it.img is None:
                    it.img = find_image_above(it.label, [im for im in pg.images if id(im) not in taken],
                                              loose=True)
                    if it.img is not None:
                        taken.add(id(it.img))
            # loose parts before the first bag go with bag 1; a set with no numbered bags has none
            intro_bag = min(int(b.text) for b in bags) if bags else (bag or (1 if has_bags else None))
            st = Step("intro", None, intro_bag, book, pg, None, orphans, counts=False)
            steps.append(st)
            intro = st
        else:
            intro = None

        for kind, _, _, obj in order:
            if kind == "bag":
                n = int(obj.text)
                if bag is not None and n in group:
                    pass                                 # same bag (group) shown again
                elif after_bag and bag is not None:
                    group.append(n)
                else:
                    # a new group, even for a bag seen before: 21329 opens 3+4 for the red guitar,
                    # later 3+5 for the black one
                    bag = n
                    group = [n]
                after_bag = True
                continue
            after_bag = False
            a: Anchor = obj
            its = owner.get(id(a), [])
            if a.kind == "sub":
                st = Step("sub", a.num, bag, book, pg, a, its, bags=group)
                if pending_subs and a.num is not None and pending_subs[-1].num is not None \
                        and a.num <= pending_subs[-1].num:
                    restarts.append(len(pending_subs))
                pending_subs.append(st)
                continue
            # main step
            if last_main and a.num == last_main.num and last_main.book == book:
                # same number again = continuation of the previous step
                last_main.items += its
                last_main.extra_pages.append(pg)
                last_main.subs += [s for s in pending_subs]
                unclosed()
                pending_subs = []
                continue
            if last_main and a.num < last_main.num and a.num <= 1:
                book += 1
            st = Step("step", a.num, bag, book, pg, a, its, bags=group)
            st.subs = pending_subs
            unclosed()
            pending_subs = []
            steps.append(st)
            last_main = st

        # multiplier ("2x" in big type). Two cases:
        #  * a sub-assembly (30pt sub-steps with callouts) built N times -> candidate on those subs
        #  * on a main-step page: the last k main steps are built N times (k unknown, often 1)
        # Whether callout counts are per build or already totals varies too, so match.py
        # decides both using the index counts.
        page_mains = [st for st in steps if st.kind == "step" and st.page is pg]
        for m in mults:
            n = int(COUNT_RE.match(m.text).group(1))
            sub_group = [s for s in pending_subs if s.items]
            if page_mains or (not sub_group and last_main):
                end = page_mains[-1] if page_mains else last_main
                events.append(MultEvent(n, end, pg))
                continue
            # a preview box at the start of a sub-build ("2x" above the page's first sub-step): opens it
            on_page = [i for i, s in enumerate(pending_subs) if s.page is pg and s.anchor is not None]
            if on_page and m.y0 < min(pending_subs[i].anchor.span.y0 for i in on_page):
                opens.append([on_page[0], n])
                continue
            # an end marker closes the build its preview opened (numbering restarts inside it were sub-builds
            # made once); with no preview seen, the run since the numbering last went back to 1; with
            # neither, every sub-step since the main step (round inner builds already closed: N multiplies)
            start = None
            if opens:
                start = opens.pop()[0]
                restarts[:] = [r for r in restarts if r < start]
            elif restarts:
                start = restarts.pop()
            if sub_group and start is not None:
                sub_group = [s for s in pending_subs[start:] if s.items] or sub_group
            target = sub_group or ([s for s in last_main.subs if s.items] if last_main else [])
            for st in target:
                st.mult_candidate = max(st.mult_candidate, n)
                st.mult_nested *= n

        if intro is not None and intro.bag is not None:
            intro.bags = group if intro.bag in group else [intro.bag]

        # regions: per column, from this anchor's callout top to the next anchor's top
        assign_regions(pg, anchors, owner, split, prof)

    if pending_subs:
        if last_main:
            last_main.subs += pending_subs
        else:
            steps += pending_subs
    for st in steps:
        st.bags = list(st.bags or [st.bag]) if st.bag is not None else []
    alt_paths(pages, steps, log)
    return steps, all_items, events


def alt_paths(pages: list[Page], steps: list[Step], log):
    """A choice page ("red guitar: go to page 33, black: page 75", 21329) starts paths that build the
    same thing in another colour. Steps of a later path that repeat a step of the first one (same
    number, same parts) come from the shared bags: they keep their slide but their parts count once.
    The pictures are separate objects on each path, so this only pairs the steps up (alt_of);
    match.py compares the parts."""
    mains = [st for st in steps if st.kind == "step"]
    on_page = {(st.page.book, st.page.number) for st in steps}
    last_page = {}
    for pg in pages:
        last_page[pg.book] = max(last_page.get(pg.book, 0), pg.number)

    for pg in pages:
        if (pg.book, pg.number) in on_page:
            continue
        targets = sorted({int(s.text) for s in pg.spans
                          if INT_RE.match(s.text) and pg.number < int(s.text) <= last_page[pg.book]})
        if len(targets) < 2:
            continue
        paths = []
        for i, t in enumerate(targets):
            end = targets[i + 1] if i + 1 < len(targets) else None
            path = [st for st in mains if st.page.book == pg.book and st.page.number >= t
                    and (end is None or st.page.number < end)]
            paths.append(path)
        first = paths[0]
        if len(first) < 3 or any(not p or p[0].num != first[0].num for p in paths[1:]):
            continue          # not a choice page: the paths must start with the same step
        nums = {st.num for st in first}
        by_num = {}
        for st in first:
            by_num.setdefault(st.num, []).append(st)
        pairs = 0
        for path in paths[1:]:
            for st in path:
                # page order is column by column (35 can come before 33), so only a restart ends it:
                # past the last path the build goes on (21329 page 117: bag 9, step 1)
                if st.num not in nums or st.num < path[0].num:
                    break
                st.alt_of = by_num[st.num]
                pairs += 1
        log(f"p{pg.number}: choice of {len(paths)} build paths (pages {', '.join(map(str, targets))}), "
            f"{pairs} steps to compare with the first")


def assign_regions(pg: Page, anchors: list[Anchor], owner, split, prof):
    margin = 8
    bottom_limit = pg.height - 22  # keep the page number out
    tops = {}
    for a in anchors:
        its = owner.get(id(a), [])
        top = a.span.y0
        if its:
            top = min(top, min((it.img.bbox[1] if it.img else it.label.y0) for it in its) - 14)
        tops[id(a)] = max(0, top - margin)
    if split is not None:
        # move the split to just left of the right column's content (callout boxes start
        # a little left of the step numbers' column)
        xs = []
        for a in anchors:
            if a.col == 1:
                xs.append(a.span.x0)
                xs += [it.img.bbox[0] for it in owner.get(id(a), []) if it.img]
        if xs:
            split = min(split, min(xs) - 18)
    for a in anchors:
        if split is None:
            x0, x1 = 0, pg.width
        else:
            x0, x1 = (0, split) if a.col == 0 else (split, pg.width)
        same = sorted((b for b in anchors if b.col == a.col and b is not a and tops[id(b)] > tops[id(a)] + 10),
                      key=lambda b: tops[id(b)])
        y1 = tops[id(same[0])] if same else bottom_limit
        a.region = (x0, tops[id(a)], x1, y1)
