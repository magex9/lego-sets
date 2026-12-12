"""Later production runs of a set: LEGO sometimes swaps parts after the booklet was printed.

Rebrickable records these as inventory versions (75101-1: version 2 has 12 grey 1x4 plates, not 16).
With "inventory_version": 2 on a set in sets.json, the checklists follow that version: the parsed
booklet's pieces are changed by the difference between Rebrickable's first version (the one the
booklet shows) and the chosen one. Removed parts come off the last steps that use them; added
parts go to the step where the part they replace was (same part in another colour), else to the
step that lost the most pieces.
"""
from __future__ import annotations

from collections import Counter

NOTE = "Later version of the set"


def _locations(js: dict):
    """Every part list of every step and sub-step, in booklet order: (piece key, part list)."""
    for node in js["bags"]:
        for st in node["steps"]:
            yield (node["bag"], st["book"], st["step"], None), st["parts"]
            for sub in st["sub_steps"]:
                yield (node["bag"], st["book"], st["step"], sub["sub_step"]), sub["parts"]


def _piece_key(p: dict):
    return p["bag"], p["book"], p["step"], p["sub_step"]


def apply(js: dict, rb, rb_set: str, version: int, log) -> list[dict]:
    """Change js (parsed booklet data) in place to the given inventory version. Returns the changes:
    [{"element_id", "name", "colour", "from", "to"}]."""
    versions = sorted(rb.inv_versions.get(rb_set, {}))
    if version not in versions:
        log(f"{rb_set}: Rebrickable has no inventory version {version} (has {versions}); booklet kept")
        return []
    base = versions[0]
    if version == base:
        return []
    inv = rb.inventory_counts(rb_set, (base, version))
    delta = {k: inv[version].get(k, 0) - inv[base].get(k, 0) for k in set(inv[base]) | set(inv[version])}
    delta = {k: v for k, v in delta.items() if v}

    # (part, colour id) -> element ID used in the booklet data, else one Rebrickable knows
    colour_ids = {name: cid for cid, name in rb.color_ids.items()}
    known = {}
    for eid, d in js["parts"].items():
        if pc := rb.elements.get(eid):
            known.setdefault(pc, eid)
        if d.get("rebrickable_part") and (cid := colour_ids.get(d.get("bricklink_colour"))):
            known.setdefault((d["rebrickable_part"], cid), eid)

    lost_at: dict[tuple, Counter] = {}          # part number -> where its pieces were taken from
    lost_total: Counter = Counter()
    changes = []
    locs = list(_locations(js))

    # removals: from the last steps that use the part
    for (part, cid), n in sorted(delta.items()):
        if n > 0:
            continue
        eid = known.get((part, cid))
        if eid is None:
            log(f"{rb_set} v{version}: {-n}x {part} in {rb.color_ids.get(cid)} should go, but the booklet has none")
            continue
        before, left = _count(js, eid), -n
        taken: Counter = Counter()
        for key, plist in reversed(locs):
            for x in plist:
                if left and x["element_id"] == eid:
                    k = min(x["qty"], left)
                    x["qty"] -= k
                    left -= k
                    taken[key] += k
            plist[:] = [x for x in plist if x["qty"] > 0]
        for node in reversed(js["bags"]):          # then loose parts at the start of a bag
            for x in node["loose_parts"]:
                if left and x["element_id"] == eid:
                    k = min(x["qty"], left)
                    x["qty"] -= k
                    left -= k
                    taken[("loose", node["bag"])] += k
            node["loose_parts"][:] = [x for x in node["loose_parts"] if x["qty"] > 0]
        drop = Counter(taken)
        keep = []
        for p in reversed(js["pieces"]):
            k = _piece_key(p)
            if p["element_id"] == eid and drop[k] > 0:
                drop[k] -= 1
            elif p["element_id"] == eid and drop[("loose", p["bag"])] > 0 and p["step"] is None:
                drop[("loose", p["bag"])] -= 1
            else:
                keep.append(p)
        js["pieces"] = keep[::-1]
        lost_at.setdefault(part, Counter()).update(taken)
        lost_total.update(taken)
        changes.append({"element_id": eid, "part": part, "cid": cid, "from": before,
                        "to": _count(js, eid)})

    # additions: where the part in its old colour was, else where most pieces were taken
    by_key = dict(locs)
    fallback = (lost_total.most_common(1)[0][0] if lost_total else locs[-1][0])
    for (part, cid), n in sorted(delta.items()):
        if n < 0:
            continue
        eid = known.get((part, cid)) or rb.element_for(part, cid)
        if eid is None:
            log(f"{rb_set} v{version}: no element ID for {part} in {rb.color_ids.get(cid)}, left out")
            continue
        where = [k for k, _ in (lost_at.get(part) or Counter()).most_common() if k in by_key]
        key = where[0] if where else fallback
        if key not in by_key:
            key = locs[-1][0]
        before = _count(js, eid)
        plist = by_key[key]
        x = next((x for x in plist if x["element_id"] == eid), None)
        if x:
            x["qty"] += n
        else:
            plist.append({"element_id": eid, "qty": n, "match_confidence": 1.0})
        bag, book, step, sub = key
        template = {"done": False, "bag": bag, "book": book, "step": step, "sub_step": sub, "element_id": eid,
                    "what_its_for": NOTE, "match_confidence": 1.0}
        js["pieces"] += [dict(template, piece=f"{i} of {n}") for i in range(1, n + 1)]
        if eid not in js["parts"]:
            name = rb.part_names.get(part) or part
            rb_colour = rb.color_ids.get(cid)
            lego = next((d["lego_colour"] for d in js["parts"].values()
                         if d.get("bricklink_colour") == rb_colour and d.get("lego_colour")), rb_colour)
            js["parts"][eid] = {"design_id": part.rstrip("abcdefghijklmnopqrstuvwxyz") or part, "part_name": name,
                                "lego_colour": lego, "bricklink_colour": rb_colour, "rebrickable_part": part,
                                "rebrickable_name": name, "name_source": "rebrickable", "picture_file": None}
        changes.append({"element_id": eid, "part": part, "cid": cid, "from": before, "to": _count(js, eid)})

    # totals
    for eid, d in js["parts"].items():
        if any(c["element_id"] == eid for c in changes):
            d["index_qty"] = d["checklist_qty"] = _count(js, eid)
    total = sum(1 for p in js["pieces"] if p["element_id"])
    js["set"]["index_piece_count"] = js["set"]["checklist_piece_count"] = total
    js["checks"]["index_total"] = js["checks"]["checklist_total"] = total
    out = []
    for c in changes:
        d = js["parts"][c["element_id"]]
        out.append({"element_id": c["element_id"], "name": d.get("part_name"), "colour": d.get("lego_colour"),
                    "from": c["from"], "to": c["to"]})
    log(f"{rb_set}: checklists follow Rebrickable inventory version {version} ({len(out)} part types changed)")
    return out


def _count(js: dict, eid: str) -> int:
    return sum(1 for p in js["pieces"] if p["element_id"] == eid)
