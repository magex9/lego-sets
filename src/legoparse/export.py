"""Write <set>.json, part pictures and step images."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path

import pymupdf

from .layout import IndexEntry, Step

MINIFIG_CATS = {"13", "27", "59", "60", "61", "65", "70", "71", "72", "73"}  # Rebrickable minifig categories


def render(doc: pymupdf.Document, page_no: int, rect, path: Path, dpi: int):
    page = doc[page_no - 1]
    clip = pymupdf.Rect(rect) & page.rect
    if clip.is_empty or clip.width < 4 or clip.height < 4:
        return False
    pix = page.get_pixmap(dpi=dpi, clip=clip)
    if path.suffix.lower() in (".jpg", ".jpeg"):
        pix.save(path, jpg_quality=88)
    else:
        pix.save(path)
    return True


def sort_items(items):
    return sorted(items, key=lambda it: (round(it.label.y0 / 6), it.label.x0))


def export_set(out_dir: Path, meta: dict, docs: dict, steps: list[Step], index: list[IndexEntry],
               extra, catalog, matcher, log, dpi=150, step_images=True):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "images").mkdir(exist_ok=True)
    if step_images:
        (out_dir / "steps").mkdir(exist_ok=True)
        for old in list((out_dir / "steps").glob("*.png")) + list((out_dir / "steps").glob("*.jpg")):   # names can change between runs
            old.unlink()
    multi_book = len(docs) > 1 or any(s.book > 1 for s in steps)

    # ---------------------------------------------------------------- part pictures
    idx = {e.element_id: e for e in index}
    info = {}
    for e in index:
        d = catalog.lookup(e.element_id)
        pic = None
        if e.img is not None:
            pic = f"images/{e.element_id}.png"
            b = e.img.bbox
            rect = (b[0] - 1, b[1] - 1, b[2] + 1, b[3] + 1)
            render(docs[e.page.book], e.page.number, rect, out_dir / pic, dpi=300)
        d["picture_file"] = pic
        d["index_qty"] = e.qty
        info[e.element_id] = d

    def part_fields(eid):
        d = info.get(eid) or catalog.lookup(eid or "")
        return {k: d.get(k) for k in ("design_id", "part_name", "lego_colour", "bricklink_colour",
                                     "picture_file")}

    # ---------------------------------------------------------------- step images
    def step_name(st: Step, main: Step | None = None):
        pre = f"k{st.book}_" if multi_book else ""
        bag = f"b{st.bag:02d}_" if st.bag is not None else ""
        if st.kind == "sub":
            return f"{pre}{bag}s{main.num:03d}_sub{st.num:02d}.jpg"
        return f"{pre}{bag}s{st.num:03d}.jpg"

    taken: set[str] = set()

    def step_image(st: Step, main: Step | None = None):
        if not step_images or st.anchor is None or getattr(st.anchor, "region", None) is None:
            return None
        rel = f"steps/{step_name(st, main)}"
        # a step with two sub-builds numbers both from 1 (75101 step 52: pages 43 and 58): don't overwrite
        if rel in taken:
            rel = rel.replace(".jpg", f"_p{st.page.number:03d}.jpg")
        taken.add(rel)
        ok = render(docs[st.page.book], st.page.number, st.anchor.region, out_dir / rel, dpi)
        return rel if ok else None

    # ---------------------------------------------------------------- walk in document order
    pieces = []
    bags: dict = {}
    used = defaultdict(int)

    def bag_node(st):
        key = tuple(st.bags) or st.bag      # 21329: bags 3+4 (red guitar) and 3+5 (black) are separate
        if key not in bags:
            bags[key] = {"bag": st.bag, "bags": st.bags, "book": st.book, "pdf": st.page.book, "start_page": st.page.number,
                         "loose_parts": [], "steps": []}
        return bags[key]

    def add_pieces(bag, page, step_label, sub, items_qty, img, book, group=None):
        for eid, qty, conf in items_qty:
            pf = part_fields(eid)
            for i in range(1, qty + 1):
                pieces.append({
                    "n": len(pieces) + 1, "done": False, "bag": bag, "bags": group or ([bag] if bag else []),
                    "book": book,
                    "instruction_page": page.number if page else None,
                    "step": step_label, "sub_step": sub, "piece": f"{i} of {qty}",
                    "element_id": eid, **pf,
                    "step_image": img, "what_its_for": None, "match_confidence": conf,
                })

    def unit_parts(u: Step):
        out = []
        for it in sort_items(u.items):
            if it.element_id is None:
                continue
            out.append((it.element_id, it.qty * u.multiplier, it.confidence))
        return out

    for st in steps:
        node = bag_node(st)
        if st.kind == "intro":
            # "+ loose parts" shown next to the bag. Usually they reappear in a later step
            # callout; they only become checklist pieces when no step accounts for them.
            for it in sort_items(st.items):
                node["loose_parts"].append({"element_id": it.element_id, "qty": it.qty,
                                            "page": st.page.number, "in_checklist_here": it.counted,
                                            "match_confidence": it.confidence})
                if it.counted:
                    add_pieces(st.bag, st.page, "Bag start", None,
                               [(it.element_id, it.counted, it.confidence)], None, st.book, st.bags)
                    used[it.element_id] += it.counted
            continue
        if st.kind == "sub":  # sub-steps without a main step (rare)
            continue
        snode = {"step": st.num, "book": st.book, "pdf": st.page.book, "page": st.page.number,
                 "image": step_image(st), "multiplier": st.multiplier,
                 "parts": [], "sub_steps": []}
        if st.repeat_of is not None:   # same as a step of the first colour path: shown, counted there
            snode["repeat_of"] = {"step": st.repeat_of.num, "page": st.repeat_of.page.number}
        counts = st.repeat_of is None
        for sub in st.subs:
            if not sub.items:
                continue
            img = step_image(sub, st)
            parts = unit_parts(sub)
            snode["sub_steps"].append({"sub_step": sub.num, "pdf": sub.page.book, "page": sub.page.number, "image": img,
                                       "multiplier": sub.multiplier,
                                       "parts": [{"element_id": e, "qty": q, "match_confidence": c}
                                                 for e, q, c in parts]})
            if not counts:
                continue
            add_pieces(st.bag, sub.page, st.num, sub.num, parts, img, st.book, st.bags)
            for e, q, _ in parts:
                used[e] += q
        parts = unit_parts(st)
        snode["parts"] = [{"element_id": e, "qty": q, "match_confidence": c} for e, q, c in parts]
        node["steps"].append(snode)
        if not counts:
            continue
        add_pieces(st.bag, st.page, st.num, None, parts, snode["image"], st.book, st.bags)
        for e, q, _ in parts:
            used[e] += q

    # index parts without a step callout (minifigure parts, etc.): no bag known
    extras = []
    for eid, qty in extra:
        cat = catalog.parts.get(info.get(eid, {}).get("rebrickable_part") or "", {}).get("part_cat_id")
        label = "Minifig" if cat in MINIFIG_CATS else "Extra"
        extras.append({"element_id": eid, "qty": qty, "label": label})
        add_pieces(None, None, label, None, [(eid, qty, None)], None, None)
        used[eid] += qty

    # ---------------------------------------------------------------- checks
    index_total = sum(e.qty for e in index)
    diffs = []
    for eid in sorted(set(idx) | set(used)):
        want, got = (idx[eid].qty if eid in idx else 0), used.get(eid, 0)
        if want != got:
            diffs.append({"element_id": eid, "index_qty": want, "checklist_qty": got})
    low = sorted({(p["element_id"], p["match_confidence"]) for p in pieces
                  if p["match_confidence"] is not None and p["match_confidence"] < 0.6})
    for eid in used:
        if eid in info:
            info[eid]["checklist_qty"] = used[eid]

    result = {
        "set": {**meta, "generated": date.today().isoformat(),
                "index_piece_count": index_total, "checklist_piece_count": len(pieces),
                "bag_count": len({n for b in bags.values() for n in b["bags"]})},
        "pieces": pieces,
        "bags": list(bags.values()),
        "no_bag": extras,
        "parts": info,
        "checks": {
            "index_total": index_total,
            "checklist_total": len(pieces),
            "elements_not_matching_index": diffs,
            "pieces_without_bag": sum(q for _, q in extra),
            "low_confidence_matches": [{"element_id": e, "confidence": c} for e, c in low],
            "multipliers_applied": [
                {"step": s.num, "page": s.page.number, "x": s.multiplier}
                for st in steps for s in [st] + st.subs if s.multiplier > 1],
            "callout_index_scale": round(matcher.scale, 3) if matcher.scale else None,
        },
    }
    name = f"{meta['set_number']}.json" if meta.get("set_number") else "set.json"
    with open(out_dir / name, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)
    log(f"wrote {out_dir / name}: {len(pieces)} pieces (index {index_total}), "
        f"{len(diffs)} element totals differ from index")
    return result
