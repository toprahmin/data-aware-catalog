#!/usr/bin/env python3
"""Builds trackers.json, the list of tracking servers the Data Aware activity monitor labels.

It merges two lists:
  trackers/own.json     Data Aware's own list, edited by hand (companies, owners, exceptions).
  trackers/exodus.json  A snapshot of the εxodus Privacy tracker list (ODbL 1.0), built for
                        Android apps. Refreshed with --fetch.

    python3 tools/update_trackers.py            # rebuild trackers.json from the two files
    python3 tools/update_trackers.py --fetch    # download a new εxodus snapshot first
    python3 tools/update_trackers.py --check    # fail if trackers.json is out of date or invalid
    python3 tools/update_trackers.py --fetch --summary out.md   # also write what changed, for a PR

The phone downloads trackers.json with the catalog and matches server names on the phone.
Nothing about Data Aware's users is sent anywhere. No dependencies beyond Python 3.
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWN = os.path.join(ROOT, "trackers", "own.json")
SNAPSHOT = os.path.join(ROOT, "trackers", "exodus.json")
OUT = os.path.join(ROOT, "trackers.json")
EXODUS_URL = "https://reports.exodus-privacy.eu.org/api/trackers"
USER_AGENT = "data-aware-catalog (+https://github.com/toprahmin/data-aware-catalog)"

DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")
# εxodus categories that mean advertising. Everything else (analytics, crash reporting,
# identification, location, profiling) is labeled "analytics".
AD_CATEGORIES = {"advertisement", "advertising", "ads"}
# Guards against a broken download replacing a good list.
MIN_EXODUS_TRACKERS = 150
MAX_DROP = 0.25

LICENSE = "ODbL-1.0"
ATTRIBUTION = (
    "Contains information from the εxodus Privacy tracker list (https://reports.exodus-privacy.eu.org/trackers/), "
    "made available under the Open Database License (ODbL 1.0), merged with Data Aware's own list. "
    "This file is made available under the same license: https://opendatacommons.org/licenses/odbl/1-0/"
)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def fetch_exodus():
    """Downloads the εxodus tracker list and keeps only what the merge needs, sorted by id."""
    req = urllib.request.Request(EXODUS_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    raw = data.get("trackers", data)
    items = raw.values() if isinstance(raw, dict) else raw
    out = []
    for t in items:
        if not isinstance(t, dict) or "id" not in t or not t.get("name"):
            continue
        out.append({
            "id": int(t["id"]),
            "name": str(t["name"]).strip(),
            "network_signature": str(t.get("network_signature") or ""),
            "categories": sorted(str(c) for c in (t.get("categories") or [])),
            "website": str(t.get("website") or ""),
        })
    out.sort(key=lambda t: t["id"])
    if len(out) < MIN_EXODUS_TRACKERS:
        raise SystemExit(f"εxodus returned only {len(out)} trackers (expected at least {MIN_EXODUS_TRACKERS}); keeping the old snapshot")
    return out


def domains_from_signature(sig):
    """
    Turns an εxodus network signature (a regular expression such as 'app-measurement\\.com|
    .*\\.adjust\\.com') into plain domain names. Parts that aren't a plain domain once the usual
    wildcards are stripped (paths, groups, partial names) are returned separately, so the
    summary can show what was left out.
    """
    good, skipped = [], []
    for part in sig.split("|"):
        p = part.strip()
        if not p:
            continue
        p = p.lstrip("^").rstrip("$")
        p = re.sub(r"^(\.\*|\(\.\*\\?\.\)\?|\.\+)", "", p)
        p = p.replace("\\.", ".").replace("\\-", "-").strip(".").lower()
        if p.startswith("*."):
            p = p[2:]
        if p.startswith("www."):
            p = p[4:]
        if DOMAIN.fullmatch(p):
            good.append(p)
        else:
            skipped.append(part.strip())
    return good, skipped


def under(domain, parents):
    """True if domain is one of parents or a subdomain of one."""
    return any(domain == p or domain.endswith("." + p) for p in parents)


def build(own, exodus):
    companies = []
    own_domains = set()
    for c in own["companies"]:
        for k in ("name", "kind", "domains"):
            if not c.get(k):
                raise SystemExit(f"trackers/own.json: company {c.get('name')!r} needs '{k}'")
        if c["kind"] not in ("ads", "analytics"):
            raise SystemExit(f"trackers/own.json: {c['name']}: kind must be 'ads' or 'analytics'")
        ds = sorted({d.lower().strip(".") for d in c["domains"]})
        for d in ds:
            if not DOMAIN.fullmatch(d):
                raise SystemExit(f"trackers/own.json: {c['name']}: '{d}' isn't a domain name")
        own_domains.update(ds)
        companies.append({"name": c["name"], "kind": c["kind"], "domains": ds, "owners": sorted(c.get("owners", [])), "source": "own"})

    never = {n["domain"].lower() for n in own.get("neverCount", [])}
    clash = never & own_domains
    if clash:
        raise SystemExit(f"trackers/own.json: listed both as tracking and in neverCount: {sorted(clash)}")
    skip = {int(s["id"]) for s in own.get("skipExodus", [])}

    seen = set(own_domains)
    names = {c["name"].lower() for c in companies}
    left_out = []
    for t in exodus:
        if t["id"] in skip:
            continue
        ds, bad = domains_from_signature(t["network_signature"])
        left_out += [(t["name"], b) for b in bad]
        keep = []
        for d in ds:
            # Ours win for anything under our own domains (they carry the owners exceptions).
            if d in never or under(d, own_domains) or d in seen:
                continue
            seen.add(d)
            keep.append(d)
        if not keep:
            continue
        name = t["name"]
        if name.lower() in names:
            name = f"{name} (εxodus)"
        names.add(name.lower())
        kind = "ads" if any(c.lower() in AD_CATEGORIES for c in t["categories"]) else "analytics"
        companies.append({"name": name, "kind": kind, "domains": sorted(keep), "owners": [], "source": f"exodus:{t['id']}"})

    return {
        "version": 1,
        "license": LICENSE,
        "attribution": ATTRIBUTION,
        "sources": [
            {"name": "Data Aware", "url": "https://github.com/toprahmin/data-aware-catalog/blob/main/trackers/own.json"},
            {"name": "εxodus Privacy", "url": "https://reports.exodus-privacy.eu.org/trackers/", "license": "ODbL-1.0"},
        ],
        "companies": companies,
    }, left_out


def render(data, updated):
    """One company per line, so weekly PRs show readable diffs."""
    head = {k: v for k, v in data.items() if k != "companies"}
    head = {"version": head.pop("version"), "updated": updated, **head}
    lines = ["{"]
    for k, v in head.items():
        lines.append(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},")
    lines.append(' "companies": [')
    cs = data["companies"]
    for i, c in enumerate(cs):
        lines.append("  " + json.dumps(c, ensure_ascii=False) + ("," if i < len(cs) - 1 else ""))
    lines += [" ]", "}"]
    return "\n".join(lines) + "\n"


def domain_map(data):
    return {d: c["name"] for c in data.get("companies", []) for d in c["domains"]}


def summarize(old, new, left_out):
    a, b = domain_map(old), domain_map(new)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    out = [
        f"The weekly tracker list refresh. The list now has {len(new['companies'])} companies and {len(b)} domains "
        f"({len(added)} added, {len(removed)} removed).",
        "",
        "Merge this to send the new list to phones with their next daily catalog download. To leave a tracker out, "
        "add its id to `skipExodus` in `trackers/own.json`; to stop a domain from ever counting, add it to `neverCount`. "
        "Then run `python3 tools/update_trackers.py` and push to this branch.",
    ]
    if added:
        out += ["", "### Added", ""] + [f"- `{d}` ({b[d]})" for d in added[:300]]
        if len(added) > 300:
            out.append(f"- …and {len(added) - 300} more")
    if removed:
        out += ["", "### Removed", ""] + [f"- `{d}` (was {a[d]})" for d in removed[:300]]
        if len(removed) > 300:
            out.append(f"- …and {len(removed) - 300} more")
    if left_out:
        out += ["", f"<details><summary>{len(left_out)} εxodus signature parts aren't plain domains and were left out</summary>", ""]
        out += [f"- {n}: `{s}`" for n, s in left_out[:200]]
        out += ["", "</details>"]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true", help="download a new εxodus snapshot first")
    ap.add_argument("--check", action="store_true", help="fail if trackers.json is out of date")
    ap.add_argument("--summary", help="write a Markdown summary of the changes to this file")
    args = ap.parse_args()

    own = load(OWN)
    old = load(OUT) if os.path.exists(OUT) else {"companies": []}

    if args.fetch:
        exodus = fetch_exodus()
        with open(SNAPSHOT, "w", encoding="utf-8") as f:
            f.write("[\n" + ",\n".join(" " + json.dumps(t, ensure_ascii=False) for t in exodus) + "\n]\n")
    else:
        exodus = load(SNAPSHOT)

    data, left_out = build(own, exodus)
    new_count, old_count = len(domain_map(data)), len(domain_map(old))
    if old_count and new_count < old_count * (1 - MAX_DROP):
        raise SystemExit(f"The list would shrink from {old_count} to {new_count} domains. Not writing it; check the sources.")

    # Keep the date unless the list itself changed, so a rebuild with no changes is a no-op.
    unchanged = {k: v for k, v in old.items() if k != "updated"} == data
    updated = old.get("updated") if unchanged and old.get("updated") else datetime.date.today().isoformat()
    text = render(data, updated)

    if args.check:
        with open(OUT, encoding="utf-8") as f:
            current = f.read()
        if not unchanged or current != text:
            raise SystemExit("trackers.json is out of date: run python3 tools/update_trackers.py")
        print(f"trackers.json is up to date: {len(data['companies'])} companies, {new_count} domains")
        return

    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Wrote trackers.json: {len(data['companies'])} companies, {new_count} domains "
          f"({len(left_out)} εxodus signature parts left out)")
    if args.summary:
        with open(args.summary, "w", encoding="utf-8") as f:
            f.write(summarize(old, data, left_out))


if __name__ == "__main__":
    main()
