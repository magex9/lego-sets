"""Specifications and LEGO's product description for a set, read from Brickset's set page.

LEGO.com's own product pages refuse scripted requests, but Brickset shows the same description
(LEGO's text) plus a specifications table: model size, designer, ages, launch/exit, original price.
Each set is fetched once and cached in data/brickset/<set>.json; delete a file to fetch it again.
Sets Brickset doesn't know (or offline) are cached as {} and retried after 30 days.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

SET_URL = "https://brickset.com/sets/{set}"
DESC_URL = "https://brickset.com/ajax/sets/description?setID={id}"
ALT_URL = "https://brickset.com/ajax/sets/altImages?setID={id}"
MAIN_IMG = "https://images.brickset.com/sets/images/{set}.jpg"
GALLERY_MAX = 10     # pictures per set in the set page's carousel
UA = {"User-Agent": "Mozilla/5.0 (compatible; legoset-site)"}
SPECS = ("Theme", "Subtheme", "Year released", "Launch/exit", "Age range", "Pieces", "Minifigs",
         "Model size", "Designer", "RRP", "Availability")
RETRY_DAYS = 30


PAUSE = 2.0          # seconds between requests; Brickset answers 429 when asked too quickly


def _get(url: str, referer: str | None = None, tries: int = 4) -> str:
    headers = dict(UA)
    if referer:
        headers.update({"Referer": referer, "X-Requested-With": "XMLHttpRequest"})
    for attempt in range(tries):
        time.sleep(PAUSE)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == tries - 1:
                raise
            wait = int(e.headers.get("Retry-After") or 0) or 20 * (attempt + 1)
            time.sleep(min(wait, 120))
    raise RuntimeError("unreachable")


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


class _Clean(HTMLParser):
    """Keeps only headings, paragraphs, line breaks, lists and bold/italic; drops every attribute."""
    KEEP = {"h3": "h3", "h4": "h3", "p": "p", "br": "br", "ul": "ul", "ol": "ol", "li": "li",
            "b": "b", "strong": "b", "i": "i", "em": "i"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.KEEP:
            self.out.append(f"<{self.KEEP[tag]}>")

    def handle_endtag(self, tag):
        if tag in self.KEEP and tag != "br":
            self.out.append(f"</{self.KEEP[tag]}>")

    def handle_data(self, data):
        self.out.append(data.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def clean_html(fragment: str) -> str:
    p = _Clean()
    p.feed(fragment)
    html = re.sub(r"\s+", " ", "".join(p.out))
    html = re.sub(r"<(p|li|h3)>\s*</\1>", "", html)
    # LEGO's mini-headings: a short first line, then a line break ("<p>Build your Porsche<br>...")
    return re.sub(r"<p>\s*([^<]{3,70}?)\s*<br>", r"<p><b>\1</b><br>", html).strip()


def parse_specs(page: str) -> dict[str, str]:
    specs = {}
    for dt, dd in re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S):
        key = _text(dt)
        if key in SPECS:
            val = _text(dd.replace("<br", " <br"))
            val = val.replace(" ,", ",")           # "£149.99 , $169.99" -> "£149.99, $169.99"
            specs[key] = val
    return specs


def image_urls(set_num: str, alt_html: str) -> list[str]:
    """Pictures for the carousel, box first: LEGO's own images on Brickset are <set>_alt<N>.jpg and
    alt1 is the front of the box; then Brickset's main picture (usually the model), then alt2, alt3...
    A set without LEGO's images (older ones): the main picture, then pictures people uploaded."""
    found = []
    for u in re.findall(r'href="(https://images\.brickset\.com/sets/AdditionalImages/[^"]+\.jpg)"', alt_html):
        if u not in found:
            found.append(u)
    base = set_num.split("-")[0]
    alt = {int(m.group(1)): u for u in found if (m := re.search(rf"/{re.escape(base)}_alt(\d+)\.jpg$", u))}
    main = MAIN_IMG.format(set=set_num)
    if alt:
        nums = sorted(alt)
        return ([alt[nums[0]], main] + [alt[n] for n in nums[1:]])[:GALLERY_MAX]
    return ([main] + found)[:GALLERY_MAX]


class Brickset:
    def __init__(self, data_dir: Path, log):
        self.dir = data_dir / "brickset"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log = log
        self.offline = False

    def info(self, set_num: str) -> dict:
        """{"url", "specs": {...}, "description": "<h3>..</h3><p>..</p>"}; {} if unknown."""
        path = self.dir / f"{set_num}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("description"):                     # cached before a cleaning rule changed
                data["description"] = clean_html(data["description"])
            if data or time.time() - path.stat().st_mtime < RETRY_DAYS * 86400:
                return data
        if self.offline:
            return {}
        url = SET_URL.format(set=set_num)
        try:
            page = _get(url)
            data = {}
            specs = parse_specs(page)
            if specs:
                data = {"url": url, "specs": specs, "description": ""}
                if m := re.search(r"/ajax/sets/description\?setID=(\d+)", page):
                    data["description"] = clean_html(_get(DESC_URL.format(id=m.group(1)), referer=url))
                data["images"] = self._images(set_num, page, url)
        except Exception as e:
            if getattr(e, "code", None) != 404:
                self.log(f"could not read Brickset ({e}); set descriptions skipped")
                self.offline = True
                return {}
            data = {}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        return data

    def _images(self, set_num: str, page: str, url: str) -> list[str]:
        m = re.search(r"/ajax/sets/altImages\?setID=(\d+)", page)
        alt = _get(ALT_URL.format(id=m.group(1)), referer=url) if m else ""
        return image_urls(set_num, alt)

    def gallery(self, set_num: str) -> list[Path]:
        """The set's pictures (box front first), downloaded once into data/brickset/images/<set>/."""
        data = self.info(set_num)
        if not data:
            return []
        path = self.dir / f"{set_num}.json"
        if "images" not in data and not self.offline:      # cached before pictures were kept
            try:
                url = data.get("url") or SET_URL.format(set=set_num)
                data["images"] = self._images(set_num, _get(url), url)
                path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as e:
                self.log(f"could not read Brickset's pictures for {set_num} ({e})")
                return []
        folder = self.dir / "images" / set_num
        out = []
        for u in data.get("images") or []:
            dest = folder / u.rsplit("/", 1)[-1]
            if not dest.exists() and not self.offline:
                try:
                    time.sleep(0.3)
                    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60) as r:
                        body = r.read()
                    if len(body) > 2000:                     # not a placeholder
                        folder.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(body)
                except Exception as e:
                    if getattr(e, "code", None) not in (403, 404):
                        self.log(f"could not download {u} ({e})")
            if dest.exists():
                out.append(dest)
        return out
