#!/usr/bin/env python3
"""Saves each graded app's icon from its Google Play listing into icons/.

The icon is the public image Google Play shows on the app's listing. Each
record's `iconUrl` is that image's address, copied from the listing when the
app was graded. Icons are saved as 128 x 128 WebP files named by package name,
and build_catalog.py puts them into catalog.json, so the Data Aware app gets
every icon together with the catalog and never asks anyone for one.

    python3 tools/fetch_icons.py            # fetch icons that are missing
    python3 tools/fetch_icons.py --refresh  # fetch every icon again

When a record has no `iconUrl`, the script reads the address from the app's
Play listing. The "Check catalog" GitHub Action runs this on every push, so a
new batch of graded apps gets its icons even when the grading machine can't
reach Google Play's image server. Needs Pillow (pip install pillow) to shrink
the images; every icon is re-encoded at quality 80, which keeps them at a few KB.
"""
import glob
import io
import json
import os
import re
import sys
import urllib.request

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
ICONS = os.path.join(ROOT, "icons")
IMAGE_HOST = "https://play-lh.googleusercontent.com/"
SIZE = "=s128-rw"  # 128 px square, WebP
PIXELS = 128
QUALITY = 80
MAX_BYTES = 24 * 1024
UA = {"User-Agent": "Mozilla/5.0 (compatible; data-aware-catalog)"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read()


def icon_url_from_listing(package):
    page = get(f"https://play.google.com/store/apps/details?id={package}&hl=en_US").decode("utf-8", "replace")
    m = re.search(r'<meta property="og:image" content="([^"]+)"', page)
    if not m:
        raise ValueError("no icon on the Play listing")
    return base_url(m.group(1))


def base_url(url):
    """Drops Play's size options (the part after the last '='), so any size can be asked for."""
    return re.sub(r"=[^=/]*$", "", url)


def shrink(data):
    """
    Returns a still 128 x 128 WebP: Play's own file when it already is one and is smaller,
    otherwise a copy re-encoded at quality 80 (animated icons keep their first frame).
    """
    im = Image.open(io.BytesIO(data))
    still = im.format == "WEBP" and not getattr(im, "is_animated", False) and im.size == (PIXELS, PIXELS)
    im.seek(0)
    im = im.convert("RGBA").resize((PIXELS, PIXELS), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "WEBP", quality=QUALITY, method=6)
    smaller = out.getvalue()
    return data if still and len(data) <= len(smaller) else smaller


def main():
    refresh = "--refresh" in sys.argv
    os.makedirs(ICONS, exist_ok=True)
    failed = []
    fetched = 0
    for path in sorted(glob.glob(os.path.join(RECORDS, "*.json"))):
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        package = r["packageName"]
        out = os.path.join(ICONS, package + ".webp")
        if os.path.exists(out) and not refresh:
            continue
        try:
            url = base_url(r.get("iconUrl") or icon_url_from_listing(package))
            if not url.startswith(IMAGE_HOST):
                raise ValueError(f"iconUrl must start with {IMAGE_HOST}")
            data = shrink(get(url + SIZE))
            if len(data) > MAX_BYTES:
                raise ValueError(f"{len(data)} bytes is too big")
        except Exception as e:  # keep going; the catalog check reports what's still missing
            failed.append(f"{package}: {e}")
            continue
        with open(out, "wb") as f:
            f.write(data)
        fetched += 1
    print(f"fetched {fetched} icons")
    for line in failed:
        print("could not fetch", line)


if __name__ == "__main__":
    main()
