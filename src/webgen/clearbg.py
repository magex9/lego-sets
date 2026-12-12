"""Part pictures with see-through backgrounds, so the page's own colour shows behind them.

Rebrickable's renders and LEGO's element photos sit on plain white. The white that touches
the picture's edge (and whatever white joins on to it) becomes transparent; white inside the
part (a white brick, a hole seen through) stays. The anti-aliased rim is un-blended from
white so it doesn't leave a pale halo on dark pages. Results are cached next to the originals.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pymupdf

VERSION = "2"


def _grow(m: np.ndarray) -> np.ndarray:
    g = m.copy()
    g[1:] |= m[:-1]; g[:-1] |= m[1:]
    g[:, 1:] |= m[:, :-1]; g[:, :-1] |= m[:, 1:]
    return g


def clear(src: Path, cache: Path, light: bool = False) -> Path:
    """A PNG of src with its white background made transparent (cached); src itself if that fails.
    light: a white or very pale part, which can't be told from the background; left as it is."""
    if light:
        return src
    out = cache / f"{src.stem}.c{VERSION}.png"
    if out.exists():
        return out
    try:
        pix = pymupdf.Pixmap(str(src))
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)           # drop any alpha; we make our own
        if pix.colorspace is None or pix.colorspace.n != 3:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        h, w = pix.height, pix.width
        rgb = np.frombuffer(pix.samples, np.uint8).reshape(h, w, 3)
        rgb = rgb.astype(np.float32)
        lo = rgb.min(axis=2)
        if src.suffix.lower() == ".png":     # renders: pure white
            white = lo >= 246
        else:                                # photos: off-white, noise and a soft grey shadow
            white = (lo >= 212) & (rgb.max(axis=2) - lo <= 14)
        # white reachable from the border: straight runs in from each edge, then grow round corners
        reach = (np.cumprod(white, axis=1) | np.cumprod(white[:, ::-1], axis=1)[:, ::-1]
                 | np.cumprod(white, axis=0) | np.cumprod(white[::-1], axis=0)[::-1]).astype(bool)
        for _ in range(60):
            nxt = _grow(reach) & white
            if (nxt == reach).all():
                break
            reach = nxt
        if not reach.any():
            return src
        # alpha: 0 on the background; on the 2px rim, how far from white the pixel is
        rim = _grow(_grow(reach)) & ~reach
        a = np.ones((h, w), np.float32)
        a[reach] = 0
        a[rim] = np.clip((255 - lo[rim]) / 70, 0.0, 1.0)
        keep = a > 0
        un = rgb.copy()
        un[keep] = (rgb[keep] - (1 - a[keep, None]) * 255) / a[keep, None]   # remove the white blended in
        un = np.clip(un, 0, 255)
        rgba = np.dstack([un, a * 255]).round().astype(np.uint8)
        cache.mkdir(parents=True, exist_ok=True)
        pymupdf.Pixmap(pymupdf.csRGB, w, h, rgba.tobytes(), 1).save(str(out))
        return out
    except Exception:
        return src
