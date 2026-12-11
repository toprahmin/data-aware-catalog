#!/usr/bin/env python3
"""Builds Data Aware's app catalog from the per-app records in apps/.

Each record is one app's grading: a level per category, the reason for it, a
quote from the policy where there is one, the opt-out steps the policy
describes, and the sources read. This script checks every record and writes
the combined catalog.json that the Data Aware app downloads.

    python3 tools/build_catalog.py           # write the catalog
    python3 tools/build_catalog.py --check   # fail if the committed catalog is out of date
                                             # or a graded app has no icon in icons/
    python3 tools/build_catalog.py --validate  # check the records only (for policy-change branches,
                                               # whose catalog.json is rebuilt on main after merging)

No dependencies beyond Python 3.
"""
import base64
import datetime
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
OUT = os.path.join(ROOT, "catalog.json")
ICONS = os.path.join(ROOT, "icons")
ICON_HOST = "https://play-lh.googleusercontent.com/"
# Written by tools/check_policies.py: the last date each app's policy was read.
POLICY_STATE = os.path.join(ROOT, "policies", "state.json")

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


BREACH_KINDS = {"breach", "scrape", "vendor"}


def check_breaches(path, b):
    """Checks a record's breach history and returns (breaches for the app, whether it was checked)."""
    out = []
    for e in b.get("list", []):
        for k in ("id", "date", "title", "accounts", "data", "kind", "source", "url"):
            if not isinstance(e.get(k), str) or not e[k]:
                fail(path, f"breach '{e.get('id')}' needs '{k}'")
        if not re.fullmatch(r"\d{4}-\d{2}", e["date"]):
            fail(path, f"breach '{e['id']}' date must be YYYY-MM")
        if e["kind"] not in BREACH_KINDS:
            fail(path, f"breach '{e['id']}' kind must be one of {sorted(BREACH_KINDS)}")
        if not e["url"].startswith("https://"):
            fail(path, f"breach '{e['id']}' needs an https url")
        year, month = map(int, e["date"].split("-"))
        out.append({k: e[k] for k in ("title", "accounts", "data", "kind", "source", "url")} | {"year": year, "month": month})
    for e in b.get("ignored", []):
        if not e.get("id") or not e.get("why"):
            fail(path, "every ignored breach needs an 'id' and a 'why'")
    if b.get("checked"):
        datetime.date.fromisoformat(b["checked"])
    return out, bool(b.get("checked"))


def policy_checked():
    if not os.path.exists(POLICY_STATE):
        return {}
    with open(POLICY_STATE, encoding="utf-8") as f:
        return {k: v["checked"] for k, v in json.load(f).items() if v.get("checked")}


def profile(path, checked_dates=None):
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
    breaches, checked = check_breaches(path, r.get("breaches") or {})
    if r.get("iconUrl") and not r["iconUrl"].startswith(ICON_HOST):
        fail(path, f"iconUrl must start with {ICON_HOST}")
    icon = None
    icon_path = os.path.join(ICONS, r["packageName"] + ".webp")
    if os.path.exists(icon_path):
        with open(icon_path, "rb") as f:
            data = f.read()
        if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            fail(icon_path, "not a WebP image")
        icon = base64.b64encode(data).decode("ascii")
    o = r["optOut"]
    out = {
        "packageName": r["packageName"],
        "name": r["name"],
        "developer": r["developer"],
        "group": r["group"],
        "color": r["color"],
        "domain": r["domain"],
        "icon": icon,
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
        "breachesChecked": checked,
        "breaches": breaches,
    }
    policy_date = (checked_dates or {}).get(r["packageName"])
    if policy_date:
        # When the weekly check last read the policy; the app can show it later.
        out["policyChecked"] = pretty_date(policy_date)
    return out


def build():
    paths = sorted(glob.glob(os.path.join(RECORDS, "*.json")))
    if not paths:
        raise SystemExit("no records in apps")
    dates = policy_checked()
    apps = sorted((profile(p, dates) for p in paths), key=lambda a: a["name"].lower())
    newest = max(json.load(open(p, encoding="utf-8"))["graded"] for p in paths)
    catalog = {
        "version": 2,
        "sample": False,
        "note": "Grades come from each app's own privacy policy and Google Play data safety label. Breach history comes from Have I Been Pwned (CC BY 4.0, haveibeenpwned.com) and the California and Washington attorney general breach lists.",
        "updated": newest,
        "apps": apps,
    }
    return json.dumps(catalog, indent=1, ensure_ascii=False) + "\n"


def missing_icons():
    paths = sorted(glob.glob(os.path.join(RECORDS, "*.json")))
    names = [os.path.basename(p)[: -len(".json")] for p in paths]
    return [n for n in names if not os.path.exists(os.path.join(ICONS, n + ".webp"))]


def main():
    text = build()
    missing = missing_icons()
    if missing:
        print(f"{len(missing)} apps have no icon: {', '.join(missing)}")
        print("Run python3 tools/fetch_icons.py, or push and let the Check catalog action fetch them.")
    if "--validate" in sys.argv:
        if missing:
            raise SystemExit("every graded app needs an icon in icons/")
        print("every record is valid")
        return
    if "--check" in sys.argv:
        if missing:
            raise SystemExit("every graded app needs an icon in icons/")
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
