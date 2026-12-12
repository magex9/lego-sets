"""Thin PyMuPDF wrapper: text spans and image placements per page."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

# Font sizes LEGO uses in its InDesign instruction templates. Matched with a small tolerance.
# The defaults are the 2015-2017 template; PROFILES lists the others, and Profile.detect picks
# whichever finds the most step numbers in a booklet.
@dataclass
class Profile:
    bag: float = 36.0          # bag number next to the bag artwork
    step: float = 38.0         # main step number
    sub: float = 30.0          # sub-assembly step number (restarts at 1)
    multiplier: float = 40.0   # "2x" = build the preceding sub-assembly N times
    count: float = 8.0         # "Nx" under each callout part
    index: float = 6.0         # "Nx" + element id in the parts index
    tol: float = 0.35

    def is_(self, role: str, size: float) -> bool:
        return abs(getattr(self, role) - size) <= self.tol

    def step_count(self, pages) -> int:
        return sum(1 for pg in pages for s in pg.spans if self.is_("step", s.size) and s.text.isdigit())

    @staticmethod
    def detect(pages) -> "Profile":
        return max(PROFILES, key=lambda p: p.step_count(pages))


PROFILES = [
    Profile(),                   # 2015-2017 (75101, 75105, 71040 ...)
    Profile(step=26.0, sub=22.0),  # 2019 and later (76139, 76161, 76240 ...)
]


@dataclass
class Span:
    text: str
    size: float
    bbox: tuple  # x0, y0, x1, y1 (top-left origin, points)

    @property
    def x0(self): return self.bbox[0]
    @property
    def y0(self): return self.bbox[1]
    @property
    def x1(self): return self.bbox[2]
    @property
    def y1(self): return self.bbox[3]


@dataclass
class Img:
    xref: int
    bbox: tuple
    w: int
    h: int
    digest: bytes

    @property
    def area(self):
        b = self.bbox
        return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


@dataclass
class Page:
    seq: int            # 0-based position across all booklets of the set
    number: int         # 1-based page number within its PDF
    book: int           # 1-based booklet (PDF file) index
    width: float
    height: float
    spans: list = field(default_factory=list)
    images: list = field(default_factory=list)


INT_RE = re.compile(r"^\d+$")
COUNT_RE = re.compile(r"^(\d+)x$")


def merge_digit_spans(spans: list[Span]) -> list[Span]:
    """Kerned step numbers are sometimes split ('1' + '6'); join neighbours on one baseline."""
    spans = sorted(spans, key=lambda s: (s.size, round(s.y1), s.x0))
    out: list[Span] = []
    for s in spans:
        prev = out[-1] if out else None
        if (prev and prev.size == s.size and s.size >= 12 and abs(prev.y1 - s.y1) < 1.0
                and -1.0 <= s.x0 - prev.x1 < s.size * 0.25
                and re.fullmatch(r"\d+", prev.text) and re.fullmatch(r"\d+x?", s.text)):
            out[-1] = Span(prev.text + s.text, s.size,
                           (prev.x0, min(prev.y0, s.y0), s.x1, max(prev.y1, s.y1)))
        else:
            out.append(s)
    # drop partial overlays: '7' drawn inside '77'
    def inside(a, b):
        return (a is not b and a.size == b.size and len(b.text) > len(a.text) and a.text in b.text
                and a.x0 >= b.x0 - 1 and a.x1 <= b.x1 + 1 and abs(a.y1 - b.y1) < 1)
    return [a for a in out if not any(inside(a, b) for b in out)]


def span_text(chars: list[dict]) -> str:
    """A span's text, without characters drawn twice on top of each other.

    Newer booklets draw numbers twice (fill + stroke); usually that gives two spans, but
    sometimes PyMuPDF merges the copies into one: '11' + '11' -> '1111', '2x' -> '2x2x'."""
    kept: list[dict] = []
    for c in chars:
        x = c["origin"][0]
        if any(k["c"] == c["c"] and abs(k["origin"][0] - x) < 0.5 and abs(k["origin"][1] - c["origin"][1]) < 0.5
               for k in kept):
            continue
        kept.append(c)
    return "".join(c["c"] for c in kept)


def load_pages(doc: pymupdf.Document, book: int, seq_start: int) -> list[Page]:
    pages = []
    for p in doc:
        pg = Page(seq=seq_start + p.number, number=p.number + 1, book=book,
                  width=p.rect.width, height=p.rect.height)
        seen = set()
        for b in p.get_text("rawdict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    t = span_text(s["chars"]).strip()
                    if not t:
                        continue
                    size = round(s["size"], 1)
                    key = (t, size, tuple(round(v) for v in s["bbox"]))
                    if key in seen:  # InDesign often draws numbers twice (fill + stroke)
                        continue
                    seen.add(key)
                    pg.spans.append(Span(t, size, tuple(s["bbox"])))
        pg.spans = merge_digit_spans(pg.spans)
        for i in p.get_image_info(xrefs=True):
            if not i.get("xref"):
                continue
            pg.images.append(Img(i["xref"], tuple(i["bbox"]), i["width"], i["height"],
                                 i.get("digest") or b""))
        pages.append(pg)
    return pages
