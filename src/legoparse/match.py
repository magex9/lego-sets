"""Match callout part pictures to the parts index (element IDs), constrained by index counts."""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
import pymupdf

from .layout import IndexEntry, Item, Step

N = int(__import__("os").environ.get("LP_N", 24))  # normalised thumbnail size


def pixmap_rgb(doc: pymupdf.Document, xref: int) -> np.ndarray:
    pix = pymupdf.Pixmap(doc, xref)
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace is None or pix.colorspace.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
    return a[:, :, :3].astype(np.float32)


def resize(a: np.ndarray, h: int, w: int) -> np.ndarray:
    """Area-average resize via an integral image (nearest-ish when upsampling)."""
    H, W = a.shape[:2]
    ys, xs = np.linspace(0, H, h + 1), np.linspace(0, W, w + 1)
    y0 = np.minimum(np.floor(ys[:-1]).astype(int), H - 1)
    x0 = np.minimum(np.floor(xs[:-1]).astype(int), W - 1)
    y1 = np.maximum(y0 + 1, np.ceil(ys[1:]).astype(int))
    x1 = np.maximum(x0 + 1, np.ceil(xs[1:]).astype(int))
    pad = ((1, 0), (1, 0)) + ((0, 0),) * (a.ndim - 2)
    S = np.pad(a.astype(np.float64), pad).cumsum(0).cumsum(1)
    sums = S[y1][:, x1] - S[y0][:, x1] - S[y1][:, x0] + S[y0][:, x0]
    area = ((y1 - y0)[:, None] * (x1 - x0)[None, :]).astype(np.float64)
    if a.ndim == 3:
        area = area[..., None]
    return (sums / area).astype(np.float32)


def opponent(rgb: np.ndarray) -> np.ndarray:
    """Lightness + two chroma axes; chroma separates LEGO colours better than lightness,
    which varies between callout and index renders."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    L = (r + g + b) / 3
    return np.stack([0.5 * L, 2.0 * (r - g), 2.0 * ((r + g) / 2 - b)], axis=-1)


class Feat:
    def __init__(self, rgb: np.ndarray, pt_per_px: float):
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        bg = np.median(border, axis=0)
        dist = np.abs(rgb - bg).max(axis=2)
        mask = dist > 26
        if mask.sum() < 4:
            mask = np.ones(mask.shape, bool)
        ys, xs = np.nonzero(mask)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        crop, m = rgb[y0:y1, x0:x1], mask[y0:y1, x0:x1]
        self.h_pt = (y1 - y0) * pt_per_px
        self.w_pt = (x1 - x0) * pt_per_px
        self.aspect = math.log((x1 - x0) / (y1 - y0))
        fg = crop[m]
        self.mean = opponent(np.median(fg, axis=0))
        lum = fg.mean(axis=1)
        self.lum_q = np.percentile(lum, [20, 50, 80])
        self.mask = resize(m.astype(np.float32), N, N)
        g = resize(crop.mean(axis=2), N, N)
        g = (g - g.mean()) / (g.std() + 1e-3)
        self.gray = g
        self.col = opponent(resize(crop, 6, 6))

    @property
    def size(self):
        return math.sqrt(self.w_pt * self.h_pt)


W_GRAY = float(__import__("os").environ.get("LP_WG", 1.6))


def feature_cost(c: Feat, e: Feat, scale: float | None) -> float:
    d_col = np.linalg.norm(c.mean - e.mean) / 80.0
    d_lum = np.abs(c.lum_q - e.lum_q).mean() / 60.0
    inter = np.minimum(c.mask, e.mask).sum()
    union = np.maximum(c.mask, e.mask).sum() + 1e-6
    d_mask = 1 - inter / union
    d_gray = (1 - float((c.gray * e.gray).mean())) / 2
    d_cgrid = np.abs(c.col - e.col).mean() / 60.0
    d_aspect = abs(c.aspect - e.aspect)
    cost = 1.2 * d_col + 0.6 * d_lum + 1.0 * d_mask + W_GRAY * d_gray + 0.8 * d_cgrid + 1.0 * d_aspect
    if scale:
        cost += 1.5 * abs(math.log(max(c.size, 1e-3) / (e.size * scale)))
    return cost


class Matcher:
    def __init__(self, docs: dict, index: list[IndexEntry], log):
        self.docs = docs
        self.index = [e for e in index if e.img is not None]
        self.log = log
        self.cache: dict = {}

    def feat(self, page, img) -> Feat:
        key = (page.book, img.xref, round(img.bbox[2] - img.bbox[0], 1))
        if key not in self.cache:
            rgb = pixmap_rgb(self.docs[page.book], img.xref)
            pt_per_px = (img.bbox[2] - img.bbox[0]) / max(1, rgb.shape[1])
            self.cache[key] = Feat(rgb, pt_per_px)
        return self.cache[key]

    def run(self, items: list[Item], steps: list[Step], events=()):
        idx_feats = [self.feat(e.page, e.img) for e in self.index]
        idx_digest = {(e.page.book, e.img.digest): e for e in self.index if e.img.digest}
        idx_xref = {(e.page.book, e.img.xref): e for e in self.index}

        # unique callout pictures (same image object => same element)
        groups: dict = defaultdict(list)
        for it in items:
            if it.img is not None:
                groups[(it.page.book, it.img.xref)].append(it)
        keys = list(groups)
        feats = {k: self.feat(groups[k][0].page, groups[k][0].img) for k in keys}

        # pass 1: no size term, find confident matches to estimate the callout:index scale
        ratios = []
        for k in keys:
            costs = sorted((feature_cost(feats[k], f, None), i) for i, f in enumerate(idx_feats))
            if len(costs) > 1 and costs[0][0] < 0.6 and costs[1][0] - costs[0][0] > 0.25:
                ratios.append(feats[k].size / idx_feats[costs[0][1]].size)
        scale = float(np.median(ratios)) if ratios else None
        self.scale = scale
        self.log(f"callout/index scale ~ {scale:.3f} from {len(ratios)} confident pairs" if scale else
                 "no scale estimate")

        # pass 2: full cost matrix
        C = np.full((len(keys), len(self.index)), 99.0)
        fixed = {}
        for a, k in enumerate(keys):
            g0 = groups[k][0]
            exact = idx_xref.get(k) or idx_digest.get((k[0], g0.img.digest))
            for b, f in enumerate(idx_feats):
                C[a, b] = feature_cost(feats[k], f, scale)
            if exact is not None:
                fixed[a] = self.index.index(exact)

        self._repeats(steps, groups, keys, C, fixed)

        # which build unit (step / sub-step) each callout item belongs to
        unit_of, units = {}, []
        for st in steps:
            for u in [st] + st.subs:
                units.append(u)
                for it in u.items:
                    unit_of[id(it)] = u
        cands = [u for u in units if u.mult_candidate > 1]
        cap = np.array([e.qty for e in self.index], dtype=float)

        def solve():
            demand = np.array([sum(it.qty * (unit_of[id(it)].multiplier * unit_of[id(it)].counts
                                             if id(it) in unit_of else 1)
                                   for it in groups[k]) for k in keys], float)
            asg = assign_with_capacity(C, demand, cap, fixed)
            got = np.zeros(len(cap))
            for a, b in enumerate(asg):
                got[b] += demand[a]
            err = float(np.abs(got - cap).sum())
            return err + 0.02 * float(sum(C[a, b] for a, b in enumerate(asg))), asg, err

        # A big "2x" sometimes means "callout is per build, multiply" and sometimes the
        # callout already shows totals. Try each both ways; keep what fits the index best.
        best, assign, err = solve()
        for _ in range(2):
            changed = False
            for u in cands:
                # off, the biggest marker, or (sub-build inside a sub-build) all of them multiplied
                old = u.multiplier
                for m in sorted({1, u.mult_candidate, u.mult_nested} - {old}):
                    u.multiplier = m
                    sc, asg, e2 = solve()
                    if sc < best - 1e-9:
                        best, assign, err, changed, old = sc, asg, e2, True, m
                u.multiplier = old
            if not changed:
                break
        # Big "Nx" on a main-step page: the last k main steps are built N times. Try every k
        # (back to the previous such marker or the start of the bag), keep the best fit.
        if events:
            for _ in range(3):  # re-match after each pass; later markers see better matches
                before = [st.multiplier for st in steps]
                assign = self._apply_runs(events, steps, groups, keys, assign, unit_of)
                best, assign, err = solve()
                if [st.multiplier for st in steps] == before:
                    break
            runs = getattr(self, "runs", [])
            self.log(f"repeated runs: {len(events)} big 'Nx' markers on step pages; " +
                     (", ".join(f"steps {a}-{b} x{n}" for a, b, n in runs) if runs
                      else "none multiplied (callouts already show totals)"))
        self.count_error = err
        if cands:
            self.log(f"multipliers: {len(cands)} candidates, "
                     f"{sum(1 for u in cands if u.multiplier > 1)} applied to callout counts")

        for a, k in enumerate(keys):
            b = assign[a]
            e = self.index[b]
            row = np.sort(C[a])
            conf = 1.0 if a in fixed else float(max(0.0, min(1.0, 1 - C[a, b] / 2.5)))
            if a not in fixed and len(row) > 1:
                margin = row[1] - row[0]
                conf = round(min(conf, 0.5 + margin), 2)
            for it in groups[k]:
                it.element_id = e.element_id
                it.confidence = conf
        self.C, self.keys, self.groups, self.assign = C, keys, groups, assign


    def _repeats(self, steps, groups, keys, C, fixed):
        """Steps of a second colour path (alt_of, see layout.alt_paths) that show the same parts as the
        first path's step are the shared bags' build again: count them once. Each side's pictures are
        separate objects, so compare the index parts they look most like."""
        at = {k: a for a, k in enumerate(keys)}

        def sig(st):
            out = []
            for u in [st] + st.subs:
                for it in u.items:
                    if it.img is None:
                        return None
                    a = at[(it.page.book, it.img.xref)]
                    out.append((fixed[a] if a in fixed else int(np.argmin(C[a])), it.qty))
            return sorted(out) or None

        n = tried = 0
        for st in steps:
            if not st.alt_of:
                continue
            tried += 1
            mine = sig(st)
            orig = next((o for o in st.alt_of if mine is not None and sig(o) == mine), None)
            if orig is not None:
                st.repeat_of = orig
                for u in [st] + st.subs:
                    u.counts = False
                n += 1
        if tried:
            self.log(f"colour paths: {n} of {tried} steps repeat the first path's parts and count once")

    def _apply_runs(self, events, steps, groups, keys, assign, unit_of):
        want = {i: e.qty for i, e in enumerate(self.index)}
        elem_of = {}
        for a, k in enumerate(keys):
            for it in groups[k]:
                elem_of[id(it)] = assign[a]
        mains = [s for s in steps if s.kind == "step"]
        pos = {id(s): i for i, s in enumerate(mains)}

        def contrib(st):  # element -> qty for one build of a main step (incl. its sub-steps)
            c = defaultdict(int)
            for u in [st] + st.subs:
                if not u.counts:
                    continue
                for it in u.items:
                    if id(it) in elem_of:
                        c[elem_of[id(it)]] += it.qty * (u.multiplier if u is not st else 1)
            return c

        T = defaultdict(int)
        for st in mains:
            for e, q in contrib(st).items():
                T[e] += q * st.multiplier
        applied = list(getattr(self, 'runs', []))
        prev_end = -1
        for ev in sorted(events, key=lambda ev: pos.get(id(ev.end), -1)):
            if id(ev.end) not in pos:
                continue
            e_i = pos[id(ev.end)]
            if ev.end.multiplier != 1:      # applied in an earlier pass
                prev_end = e_i
                continue
            lo = max(prev_end + 1, e_i - 80)
            while lo < e_i and mains[lo].bag != ev.end.bag:
                lo += 1
            best_k, best_gain = None, -1.5   # must fix at least 2 pieces
            delta = defaultdict(int)
            for s_i in range(e_i, lo - 1, -1):
                st = mains[s_i]
                if st.multiplier != 1:
                    break
                for e, q in contrib(st).items():
                    delta[e] += q * (ev.n - 1)
                gain = sum(abs(want.get(e, 0) - T[e]) - abs(want.get(e, 0) - T[e] - d)
                           for e, d in delta.items())
                if gain > best_gain + 1e-9:
                    best_k, best_gain = s_i, gain
            if best_k is not None:
                for st in mains[best_k:e_i + 1]:
                    st.multiplier = ev.n
                    for e, q in contrib(st).items():
                        T[e] += q * (ev.n - 1)
                applied.append((mains[best_k].num, ev.end.num, ev.n))
                prev_end = e_i
        self.runs = applied
        return assign


def assign_with_capacity(C, demand, cap, fixed):
    """Greedy cheapest-first assignment that respects index counts, then repair overflow."""
    n, m = C.shape
    assign = [-1] * n
    rem = cap.copy()
    for a, b in fixed.items():
        assign[a] = b
        rem[b] -= demand[a]
    order = sorted(((C[a, b], a, b) for a in range(n) if a not in fixed for b in range(m)))
    for cost, a, b in order:
        if assign[a] != -1:
            continue
        if rem[b] >= demand[a] - 1e-6:
            assign[a] = b
            rem[b] -= demand[a]
    # whatever is left (counts don't add up): best remaining capacity, else plain best
    for a in range(n):
        if assign[a] == -1:
            ranked = np.argsort(C[a])
            pos = [b for b in ranked[:5] if rem[b] > 0 and C[a, b] <= C[a, ranked[0]] + 0.35]
            b = pos[0] if pos else ranked[0]
            assign[a] = int(b)
            rem[b] -= demand[a]
    # local repair: swap two pictures with equal demand when that lowers total cost
    for _ in range(4):
        improved = False
        by_elem = defaultdict(list)
        for a in range(n):
            by_elem[assign[a]].append(a)
        for a in range(n):
            b = assign[a]
            for b2 in np.argsort(C[a])[:6]:
                b2 = int(b2)
                if b2 == b or C[a, b2] >= C[a, b]:
                    continue
                for a2 in by_elem[b2]:
                    if a2 in fixed or a in fixed or demand[a2] != demand[a]:
                        continue
                    if C[a, b2] + C[a2, b] < C[a, b] + C[a2, b2] - 1e-6:
                        assign[a], assign[a2] = b2, b
                        by_elem[b].remove(a); by_elem[b2].remove(a2)
                        by_elem[b2].append(a); by_elem[b].append(a2)
                        improved = True
                        break
                if assign[a] != b:
                    break
        if not improved:
            break
    return assign
