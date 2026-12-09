#!/usr/bin/env python3
"""Builds Data Aware's app catalog from the per-app records in apps/.

Each record is one app's grading: a level per category, the reason for it, a
quote from the policy where there is one, the opt-out steps the policy
describes, and the sources read. This script checks every record and writes
the combined catalog.json that the Data Aware app downloads.

    python3 tools/build_catalog.py           # write the catalog
    python3 tools/build_catalog.py --check   # fail if the committed catalog is out of date

No dependencies beyond Python 3.
"""
import datetime
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
OUT = os.path.join(ROOT, "catalog.json")

# Highest level per category key. Must match Category in core/.../Model.kt.
LEVELS = {"sell": 3, "ads": 3, "loc": 3, "content": 2, "sens": 2, "ret": 3, "ai": 3}
GROUPS = {
    "Social media", "Banking and finance", "Health and fitness", "Shopping", "Games", "Maps and travel",
    "Work and productivity", "Entertainment", "Messaging", "Photo and video", "News", "Utilities", "Other",
}
REQUIRED = ["packageName", "name", "developer", "group", "color", "domain", "graded", "sources", "grades", "optOut"]


def fail(path, msg):
    raise SystemExit(f"{os.path.relpath(path, ROOT)}: {msg}")


def pretty_date(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def profile(path):
    with open(path, encoding="utf-8") as f:
        r = json.load(f)
    for k in REQUIRED:
        if k not in r:
            fail(path, f"missing '{k}'")
    if os.path.basename(path) != r["packageName"] + ".json":
        fail(path, "file name must be the package name")
    if r["group"] not in GROUPS:
        fail(path, f"unknown group '{r['group']}'")
    if not r["sources"] or not all(s.get("url", "").startswith("https://") for s in r["sources"]):
        fail(path, "every source needs an https URL")
    grades, reasons, quotes, steps = {}, {}, {}, {}
    for key, top in LEVELS.items():
        g = r["grades"].get(key)
        if g is None:
            fail(path, f"no grade for '{key}'")
        level = g.get("level")
        if level is not None and not (isinstance(level, int) and 0 <= level <= top):
            fail(path, f"'{key}' level must be 0..{top} or null")
        if not g.get("reason"):
            fail(path, f"'{key}' needs a reason")
        grades[key] = level
        reasons[key] = g["reason"]
        if g.get("quote"):
            quotes[key] = g["quote"]
        if g.get("optOut"):
            steps[key] = g["optOut"]
    for key in r.get("noOptOut", []):
        if key not in LEVELS:
            fail(path, f"noOptOut has unknown key '{key}'")
    o = r["optOut"]
    return {
        "packageName": r["packageName"],
        "name": r["name"],
        "developer": r["developer"],
        "group": r["group"],
        "color": r["color"],
        "domain": r["domain"],
        "checked": pretty_date(r["graded"]),
        "grades": grades,
        "noOptOut": r.get("noOptOut", []),
        "quotes": quotes,
        "reasons": reasons,
        "optOutSteps": steps,
        "contacts": {
            "web": o.get("web", []),
            "email": o.get("email", []),
            "phone": o.get("phone"),
            "gpc": bool(o.get("gpc")),
        },
        "sources": r["sources"],
        "dataSafety": r.get("dataSafety", ""),
        "breachesChecked": False,
    }


def build():
    paths = sorted(glob.glob(os.path.join(RECORDS, "*.json")))
    if not paths:
        raise SystemExit("no records in apps")
    apps = sorted((profile(p) for p in paths), key=lambda a: a["name"].lower())
    newest = max(json.load(open(p, encoding="utf-8"))["graded"] for p in paths)
    catalog = {
        "version": 2,
        "sample": False,
        "note": "Grades come from each app's own privacy policy and Google Play data safety label. Breach history isn't checked yet.",
        "updated": newest,
        "apps": apps,
    }
    return json.dumps(catalog, indent=1, ensure_ascii=False) + "\n"


def main():
    text = build()
    if "--check" in sys.argv:
        current = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else ""
        if current != text:
            raise SystemExit("catalog.json is out of date: run python3 tools/build_catalog.py and commit the result")
        print("catalog.json is up to date")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {os.path.relpath(OUT, ROOT)} with {text.count('\"packageName\"')} apps")


if __name__ == "__main__":
    main()
