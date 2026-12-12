"""3D models of the parts, for the turn-it-around view in the part zoom (static/view3d.js).

Geometry comes from the LDraw parts library (the same models Rebrickable renders its part
pictures from), read straight out of complete.zip in data/ldraw/ (downloaded once, ~140 MB).
Each part is flattened (sub-files and primitives resolved, back-face winding made
consistent) into a small binary mesh, cached in data/ldraw/meshes/<name>.ldm:

  header  "LDM1", u32 vertices, u32 triangles, u32 edge lines, u16 palette size, u16 flags
          (bit 0: u32 indices), f32 centre x y z, f32 scale             (36 bytes)
  palette RGBA × palette size; entry 0 is "the part's own colour", set by the page
  pos     i16 × 3 per vertex: centre + q / 32767 × scale, y up (LDraw's -y), in LDU (stud = 20)
  index   u16/u32 × 3 per triangle, counter-clockwise from outside where the model is BFC-certified
  colour  u8 per triangle: palette entry
  edges   i16 × 6 per edge line (the black outlines of LDraw's renders), same scale as pos
Every block starts on a 4-byte boundary. Normals are worked out in the browser.
"""
from __future__ import annotations

import re
import shutil
import struct
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

ZIP_URL = "https://library.ldraw.org/library/updates/complete.zip"
VERSION = "1"          # bump to rebuild every cached mesh
MAX_TRIS = 60000       # more than that (heavily printed minifig parts): skipped, the page keeps the picture
MAIN, EDGE = 16, 24


def _num(s: str) -> float:
    return float(s)


class LDraw:
    def __init__(self, data_dir: Path, log):
        self.dir = data_dir / "ldraw"
        self.cache = self.dir / "meshes"
        self.log = log
        self.zip = None
        self._lines: dict[str, list | None] = {}
        self._flat: dict[str, tuple] = {}
        zpath = self.dir / "complete.zip"
        if not zpath.exists():
            self.dir.mkdir(parents=True, exist_ok=True)
            log("downloading the LDraw parts library (about 140 MB, once) ...")
            try:
                tmp = zpath.with_suffix(".part")
                with urllib.request.urlopen(urllib.request.Request(ZIP_URL, headers={"User-Agent": "legoparse"}),
                                            timeout=600) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f)
                tmp.rename(zpath)
            except Exception as e:
                log(f"could not download the LDraw library ({e}); no 3D views")
                return
        self.zip = zipfile.ZipFile(zpath)
        # "parts/3001.dat", "parts/s/3001s01.dat", "p/stud.dat", "p/48/1-4cyli.dat" -> zip member
        self.files = {}
        for n in self.zip.namelist():
            low = n.lower()
            for root in ("ldraw/parts/", "ldraw/p/"):
                if low.startswith(root) and low.endswith(".dat"):
                    self.files.setdefault((root[6:], low[len(root):]), n)
        self.colours = self._colours()
        self.cache.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ library
    def _colours(self) -> dict[int, tuple[int, int, int, int]]:
        out = {}
        try:
            text = self.zip.read("ldraw/LDConfig.ldr").decode("utf-8", "replace")
        except KeyError:
            return out
        for m in re.finditer(r"!COLOUR\s+\S+\s+CODE\s+(\d+)\s+VALUE\s+#([0-9A-Fa-f]{6})(?:.*?ALPHA\s+(\d+))?", text):
            h = m.group(2)
            out[int(m.group(1))] = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(m.group(3) or 255))
        return out

    def _member(self, name: str, top: bool = False) -> str | None:
        name = name.replace("\\", "/").lower()
        for root in (("parts/",) if top else ("parts/", "p/")):
            if (m := self.files.get((root, name))):
                return m
        return None

    def _read(self, name: str) -> list | None:
        """The file's geometry lines, parsed once."""
        if name in self._lines:
            return self._lines[name]
        member = self._member(name)
        out = None
        if member:
            out = []
            for raw in self.zip.read(member).decode("utf-8", "replace").splitlines():
                f = raw.split()
                if not f:
                    continue
                t = f[0]
                if t == "0":
                    if len(f) > 1 and f[1] == "BFC":
                        out.append(("bfc", [w.upper() for w in f[2:]]))
                elif t == "1" and len(f) >= 15:
                    v = [_num(x) for x in f[2:14]]
                    out.append(("sub", int(f[1]) if f[1].isdigit() else MAIN, np.array(v[:3]),
                                np.array(v[3:12]).reshape(3, 3), " ".join(f[14:])))
                elif t in ("2", "3", "4") and len(f) >= 2 + 3 * int(t):
                    k = int(t)
                    pts = np.array([_num(x) for x in f[2:2 + 3 * k]]).reshape(k, 3)
                    col = int(f[1]) if f[1].isdigit() else MAIN
                    out.append(("geo", k, col, pts))
        self._lines[name] = out
        return out

    def _flatten(self, name: str):
        """(triangles N×3×3, colour codes N, edge lines M×2×3) in the file's own coordinates.
        Triangles wind counter-clockwise where the file and its sub-files are BFC-certified."""
        key = name.replace("\\", "/").lower()
        if key in self._flat:
            return self._flat[key]
        lines = self._read(key)
        tris, cols, edges = [], [], []
        if lines:
            ccw, invert_next = True, False
            for ln in lines:
                if ln[0] == "bfc":
                    w = ln[1]
                    if "CW" in w:
                        ccw = False
                    if "CCW" in w:
                        ccw = True
                    if "INVERTNEXT" in w:
                        invert_next = True
                    continue
                if ln[0] == "geo":
                    _, k, col, pts = ln
                    if k == 2:
                        edges.append(pts[None])
                        continue
                    if not ccw:
                        pts = pts[::-1]
                    t = pts[None] if k == 3 else np.stack([pts[[0, 1, 2]], pts[[0, 2, 3]]])
                    tris.append(t)
                    cols.append(np.full(len(t), col, np.int32))
                    continue
                _, col, pos, mat, sub = ln
                inv, invert_next = invert_next, False
                st, sc, se = self._flatten(sub)
                if len(st):
                    t = st @ mat.T + pos
                    if (np.linalg.det(mat) < 0) != inv:
                        t = t[:, ::-1]
                    tris.append(t)
                    c = sc.copy()
                    if col != MAIN:
                        c[c == MAIN] = col
                    cols.append(c)
                if len(se):
                    edges.append(se @ mat.T + pos)
        res = (np.concatenate(tris) if tris else np.zeros((0, 3, 3)),
               np.concatenate(cols) if cols else np.zeros(0, np.int32),
               np.concatenate(edges) if edges else np.zeros((0, 2, 3)))
        if key.startswith(("s/", "48/", "8/")) or self._member(key, top=True) is None:
            self._flat[key] = res          # primitives and sub-parts are used again and again
        return res

    # ------------------------------------------------------------ one part
    def _encode(self, tris, cols, edges) -> bytes | None:
        if not len(tris) or len(tris) > MAX_TRIS:
            return None
        flip = np.array([1.0, -1.0, -1.0])            # LDraw has -y up: turn it over (keeps handedness)
        tris = tris * flip
        edges = edges * flip
        pts = tris.reshape(-1, 3)
        lo, hi = pts.min(0), pts.max(0)
        centre = (lo + hi) / 2
        scale = float(np.abs(pts - centre).max()) or 1.0
        q = lambda a: np.clip(np.round((a - centre) / scale * 32767), -32767, 32767).astype("<i2")
        qp = q(pts)
        uniq, inv = np.unique(qp, axis=0, return_inverse=True)
        idx = inv.reshape(-1, 3)
        keep = (idx[:, 0] != idx[:, 1]) & (idx[:, 1] != idx[:, 2]) & (idx[:, 0] != idx[:, 2])
        idx, cols = idx[keep], cols[keep]
        # palette: 0 = the part's own colour (16, and 24 which is its outline colour)
        pal_codes = [MAIN]
        tc = np.zeros(len(cols), np.uint8)
        for code in np.unique(cols):
            if code in (MAIN, EDGE):
                continue
            rgba = self.colours.get(int(code))
            if rgba is None and code >= 0x2000000:                  # direct colour 0x2RRGGBB
                rgba = ((code >> 16) & 255, (code >> 8) & 255, code & 255, 255)
            if rgba is None or len(pal_codes) >= 255:
                continue
            tc[cols == code] = len(pal_codes)
            pal_codes.append(int(code))
        big = len(uniq) > 65535
        pal = b"\0\0\0\xff" + b"".join(bytes(self.colours.get(c) or (((c >> 16) & 255, (c >> 8) & 255, c & 255, 255)))
                                         for c in pal_codes[1:])
        pad = lambda b: b + b"\0" * (-len(b) % 4)
        head = b"LDM1" + struct.pack("<IIIHH4f", len(uniq), len(idx), len(edges), len(pal_codes), int(big),
                                     *centre.tolist(), scale)
        return (head + pad(pal) + pad(uniq.astype("<i2").tobytes())
                + pad(idx.astype("<u4" if big else "<u2").tobytes()) + pad(tc.tobytes())
                + pad(q(edges.reshape(-1, 3)).tobytes()))

    def model(self, candidates) -> Path | None:
        """The cached mesh for the first of these part numbers that's in the library."""
        if self.zip is None:
            return None
        for cand in candidates:
            name = f"{cand.lower()}.dat"
            if self._member(name, top=True) is None:
                continue
            out = self.cache / f"{cand.lower()}.v{VERSION}.ldm"
            none = out.with_suffix(".none")
            if out.exists():
                return out
            if none.exists():
                return None
            try:
                data = self._encode(*self._flatten(name))
            except RecursionError:
                data = None
            if data is None:
                none.write_bytes(b"")
                return None
            out.write_bytes(data)
            return out
        return None


def candidates(*nums: str | None) -> list[str]:
    """LDraw file names to try for Rebrickable/LEGO part numbers: printed parts fall back to the
    plain part ("3626cpr1234" -> "3626c"), assemblies to their first piece ("970c00" -> "970")."""
    out = []
    for n in nums:
        if not n:
            continue
        n = n.strip().lower()
        for c in (n, re.sub(r"(pr|pat|px)\d+[a-z]*$", "", n), re.sub(r"(pr|pat|px)\d+.*$", "", n),
                  re.sub(r"c\d+$", "", re.sub(r"(pr|pat|px)\d+", "", n))):
            if c and c not in out and re.fullmatch(r"[0-9a-z_-]+", c):
                out.append(c)
    return out


def extent(path: Path) -> tuple[float, float, float]:
    """A cached mesh's size in LDU (20 per stud): width, height (studs included), depth."""
    data = path.read_bytes()
    nv, _, _, npal, _ = struct.unpack_from("<IIIHH", data, 4)
    scale = struct.unpack_from("<f", data, 32)[0]
    off = 36 + npal * 4 + (-(npal * 4) % 4)
    pos = np.frombuffer(data, "<i2", nv * 3, off).reshape(-1, 3) * (scale / 32767)
    x, y, z = np.ptp(pos, axis=0).tolist()
    return x, y, z
