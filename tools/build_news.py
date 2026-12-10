#!/usr/bin/env python3
"""Builds news.json, the privacy and security news file every Data Aware phone downloads.

Reads the reviewed stories in news/stories.json, checks each one, and writes
news.json at the top of this repository. Every phone downloads the same file and
picks what to show on the phone (stories about its own apps first, then laws for
the region chosen in Settings), so nobody can tell who read what.

The feed is for the last 90 days. Enforcement actions tied to a graded app (for
example a fine) stay for three years, because the app also shows them on that
app's page, next to its breach history.

    python3 tools/build_news.py           # write news.json
    python3 tools/build_news.py --check   # fail if news.json is out of date

No dependencies beyond Python 3.
"""
import base64
import datetime
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORIES = os.path.join(ROOT, "news", "stories.json")
RECORDS = os.path.join(ROOT, "apps")
OUT = os.path.join(ROOT, "news.json")

KINDS = {
    "breach": "A breach or leak at a company behind a graded app",
    "security": "Another security failure at a company behind a graded app",
    "enforcement": "A fine, order, settlement or lawsuit by a regulator",
    "new-law": "A privacy law or rule introduced or passed",
    "law-effective": "A privacy law or rule taking effect",
    "amendment": "A change to an existing privacy law or rule",
    "update": "Other news from a privacy regulator or about privacy law",
}
# "EU" covers the EU and EEA (GDPR), "GLOBAL" every region, two letters a country (ISO 3166),
# and "US-XX" a US state by its postal code.
REGION = re.compile(r"^(EU|GLOBAL|[A-Z]{2}|US-[A-Z]{2})$")
IMAGES = os.path.join(ROOT, "news", "images")
# Only photos anyone may reuse. The credit is shown under the photo in the app.
LICENSES = {"Public domain", "CC0", "CC BY 4.0", "CC BY 2.0", "CC BY-SA 4.0", "Open Government Licence v3.0"}
MAX_IMAGE_BYTES = 60_000
FEED_DAYS = 90
APP_PAGE_DAYS = 3 * 365
SUMMARY = (80, 600)


def fail(story, msg):
    raise SystemExit(f"news/stories.json: story '{story.get('id', '?')}': {msg}")


def check(s, apps):
    for k in ("id", "date", "kind", "title", "summary", "source", "url"):
        if not isinstance(s.get(k), str) or not s[k].strip():
            fail(s, f"needs '{k}'")
    try:
        datetime.date.fromisoformat(s["date"])
    except ValueError:
        fail(s, "date must be YYYY-MM-DD")
    if s["kind"] not in KINDS:
        fail(s, f"kind must be one of {sorted(KINDS)}")
    if not s["url"].startswith("https://"):
        fail(s, "url must be https")
    if not SUMMARY[0] <= len(s["summary"]) <= SUMMARY[1]:
        fail(s, f"summary must be {SUMMARY[0]} to {SUMMARY[1]} characters, in your own words")
    for r in s.get("regions", []):
        if not REGION.match(r):
            fail(s, f"unknown region '{r}' (use EU, GLOBAL, a 2-letter country code, or US-XX)")
    for p in s.get("apps", []):
        if p not in apps:
            fail(s, f"'{p}' is not a graded app")
    if s["kind"] in ("breach", "security") and not s.get("apps") and not s.get("regions"):
        fail(s, "breach and security stories need the graded apps they affect, or regions (GLOBAL) when no app is affected")
    if s["kind"] not in ("breach", "security") and not s.get("regions"):
        fail(s, "law and enforcement stories need regions")
    if s.get("effective"):
        datetime.date.fromisoformat(s["effective"])
    out = {k: s[k].strip() for k in ("id", "date", "kind", "title", "summary", "source", "url")}
    if s.get("image"):
        out["image"] = image(s, s["image"])
    out["regions"] = sorted(set(s.get("regions", [])))
    out["apps"] = sorted(set(s.get("apps", [])))
    for k in ("fine", "effective"):
        if s.get(k):
            out[k] = s[k].strip()
    return out


def image(s, img):
    """An optional openly licensed photo, embedded so the app never fetches it from anywhere."""
    for k in ("file", "credit", "license", "source"):
        if not isinstance(img.get(k), str) or not img[k].strip():
            fail(s, f"image needs '{k}'")
    if img["license"] not in LICENSES:
        fail(s, f"image license must be one of {sorted(LICENSES)}")
    if not img["source"].startswith("https://"):
        fail(s, "image source must be an https page showing the photo and its license")
    path = os.path.join(IMAGES, os.path.basename(img["file"]))
    if not os.path.exists(path):
        fail(s, f"no image at news/images/{os.path.basename(img['file'])}")
    data = open(path, "rb").read()
    if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        fail(s, "image must be a WebP file")
    if len(data) > MAX_IMAGE_BYTES:
        fail(s, f"image is {len(data)} bytes; keep it under {MAX_IMAGE_BYTES} (about 640 x 360 at quality 70)")
    return {"data": base64.b64encode(data).decode("ascii"), "credit": img["credit"].strip(),
            "license": img["license"], "source": img["source"].strip()}


def build():
    apps = {f[: -len(".json")] for f in os.listdir(RECORDS) if f.endswith(".json")}
    with open(STORIES, encoding="utf-8") as f:
        raw = json.load(f)["stories"]
    stories = [check(s, apps) for s in raw]
    ids = [s["id"] for s in stories]
    if len(ids) != len(set(ids)):
        raise SystemExit("news/stories.json: story ids must be unique")
    # Age is measured from the newest story, not today, so the same stories always build the same file.
    newest = max((s["date"] for s in stories), default="2026-01-01")
    end = datetime.date.fromisoformat(newest)

    def keep(s):
        age = (end - datetime.date.fromisoformat(s["date"])).days
        return age <= FEED_DAYS or (s["kind"] == "enforcement" and s["apps"] and age <= APP_PAGE_DAYS)

    kept = sorted(filter(keep, stories), key=lambda s: (s["date"], s["id"]), reverse=True)
    news = {
        "version": 1,
        "updated": newest,
        "note": "Privacy and security news for Data Aware. Every phone downloads this same file and chooses what to show on the phone. Summaries are Data Aware's own; follow each url for the full story.",
        "stories": kept,
    }
    return json.dumps(news, indent=1, ensure_ascii=False) + "\n"


def main():
    text = build()
    if "--check" in sys.argv:
        current = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
        if current != text:
            raise SystemExit("news.json is out of date: run python3 tools/build_news.py and commit the result")
        print("news.json is up to date")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote news.json with {text.count('\"summary\"')} stories")


if __name__ == "__main__":
    main()
