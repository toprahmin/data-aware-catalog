#!/usr/bin/env python3
"""Checks every app's company for known data breaches and records them.

Sources, all free and public, none needing an account or key:

- Have I Been Pwned's breach list (CC BY 4.0, https://haveibeenpwned.com).
  Matched by domain. Verified breaches are added to the record on their own.
- California Attorney General's data breach list (oag.ca.gov).
- Washington Attorney General's data breach notifications (data.wa.gov).
  These two only name the company, so matches go to breaches/review.json for
  a person to confirm, and are never added on their own.

Only public information about companies is read or written. Nothing about
Data Aware's users is involved.

    python3 tools/check_breaches.py            # update apps/ and breaches/review.json
    python3 tools/check_breaches.py --offline  # re-match using the last downloads in breaches/cache/

No dependencies beyond Python 3.
"""
import csv
import datetime
import glob
import io
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
REVIEW = os.path.join(ROOT, "breaches", "review.json")
CACHE = os.path.join(ROOT, "breaches", "cache")
AGENT = "data-aware-catalog (+https://github.com/toprahmin/data-aware-catalog)"

HIBP_URL = "https://haveibeenpwned.com/api/v3/breaches"
CA_URL = "https://oag.ca.gov/privacy/databreach/list-export"
WA_URLS = [
    "https://data.wa.gov/resource/sb4j-ca4h.json?$limit=50000",
    "https://data.wa.gov/api/views/sb4j-ca4h/rows.csv?accessType=DOWNLOAD",
]

# Words dropped before comparing company names.
SUFFIXES = {
    "inc", "incorporated", "llc", "l", "c", "ltd", "limited", "corp", "corporation", "co", "company",
    "pte", "plc", "gmbh", "ab", "sa", "na", "n", "a", "the", "group", "holdings", "usa", "us",
}


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8-sig", errors="replace")


def load(name, urls, offline):
    """Downloads one source (or reads the cached copy). Returns text or None."""
    path = os.path.join(CACHE, name)
    if offline:
        return open(path, encoding="utf-8").read() if os.path.exists(path) else None
    for url in urls:
        try:
            text = fetch(url)
        except Exception as e:  # one source failing must not stop the others
            print(f"{name}: could not download {url}: {e}", file=sys.stderr)
            continue
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return text
    return None


def norm(name):
    words = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", " and ")).split()
    while words and words[-1] in SUFFIXES:
        words.pop()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def name_matches(org, aliases):
    """Same name, or the alias followed by more words ("uber" matches "Uber Technologies").
    Short one-word aliases ("x", "snap") must match exactly, so "Snap-on" isn't Snapchat."""
    o = norm(org)
    return any(o == a or (o.startswith(a + " ") and (" " in a or len(a) > 4)) for a in aliases if a)


def default_names(r):
    parts = re.split(r"[()]", r["developer"])
    return [p.strip() for p in parts if len(norm(p)) >= 3]


def month_of(text):
    """First date in a string, as YYYY-MM, or None."""
    if not text:
        return None
    m = re.search(r"(\d{4})-(\d{2})-\d{2}", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"(\d{1,2})/\d{1,2}/(\d{4})", text)
    if m:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    return None


def accounts(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + " million"
    return f"{n:,}"


def hibp_entry(b):
    desc = (b.get("Description") or "").lower()
    data = ", ".join(b.get("DataClasses") or [])
    return {
        "id": "hibp:" + b["Name"],
        "date": b["BreachDate"][:7],
        "title": b["Title"],
        "accounts": accounts(b.get("PwnCount") or 0),
        "data": data[:1].upper() + data[1:].lower(),
        "kind": "scrape" if "scrap" in desc else "vendor" if re.search(r"third.party|vendor|contractor|service provider", desc) else "breach",
        "source": "Have I Been Pwned",
        "url": "https://haveibeenpwned.com/Breach/" + b["Name"],
    }


def state_rows(ca_text, wa_text):
    """Yields (id, org, month, source, url) for every state notification."""
    if ca_text:
        rows = csv.reader(io.StringIO(ca_text))
        header = [h.strip().lower() for h in next(rows, [])]
        col = lambda *names: next((i for i, h in enumerate(header) if any(n in h for n in names)), None)
        org_i, when_i, rep_i = col("organization"), col("date(s) of breach", "breach"), col("reported")
        for row in rows:
            if org_i is None or len(row) <= org_i or not row[org_i].strip():
                continue
            org = row[org_i].strip()
            reported = row[rep_i].strip() if rep_i is not None and len(row) > rep_i else ""
            month = month_of(row[when_i] if when_i is not None and len(row) > when_i else "") or month_of(reported)
            yield (f"ca:{norm(org)}:{reported}", org, month, "California Attorney General",
                   "https://oag.ca.gov/privacy/databreach/list?combine=" + urllib.request.quote(org))
    if wa_text:
        text = wa_text.lstrip()
        rows = json.loads(text) if text.startswith("[") else list(csv.DictReader(io.StringIO(text)))
        for row in rows:
            row = {k.lower(): v for k, v in row.items()}
            org = (row.get("name") or "").strip()
            if not org:
                continue
            month = month_of(row.get("datestart") or "") or month_of(row.get("dateaware") or "") or month_of(row.get("datesubmitted") or "")
            yield (f"wa:{row.get('id') or norm(org) + ':' + str(month)}", org, month, "Washington Attorney General",
                   "https://www.atg.wa.gov/data-breach-notifications")


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def main():
    offline = "--offline" in sys.argv
    today = datetime.date.today().isoformat()
    hibp_text = load("hibp.json", [HIBP_URL], offline)
    ca_text = load("ca.csv", [CA_URL], offline)
    wa_text = load("wa.json", WA_URLS, offline)
    hibp = json.loads(hibp_text) if hibp_text else None
    states = list(state_rows(ca_text, wa_text))
    if hibp is None:
        print("Have I Been Pwned could not be read, so no record is marked as checked today.", file=sys.stderr)
    print(f"sources: HIBP {len(hibp) if hibp else 'missing'}, CA {'ok' if ca_text else 'missing'}, "
          f"WA {'ok' if wa_text else 'missing'}, {len(states)} state notifications")

    review, added = {}, 0
    for path in sorted(glob.glob(os.path.join(RECORDS, "*.json"))):
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        b = r.setdefault("breaches", {})
        b.setdefault("list", [])
        b.setdefault("ignored", [])
        known = {e["id"] for e in b["list"]} | {e["id"] for e in b["ignored"]}
        domains = [d.lower() for d in [r["domain"], *b.get("domains", [])]]
        names = [norm(n) for n in (b.get("names") or default_names(r))]
        todo = []
        if hibp is not None:
            for x in hibp:
                d = (x.get("Domain") or "").lower()
                if not d or not any(d == k or d.endswith("." + k) for k in domains):
                    continue
                if any(x.get(f) for f in ("IsFabricated", "IsSpamList", "IsMalware", "IsStealerLog", "IsRetired")):
                    continue
                e = hibp_entry(x)
                if e["id"] in known:
                    continue
                if x.get("IsVerified"):
                    b["list"].append(e)
                    known.add(e["id"])
                    added += 1
                    print(f"{r['packageName']}: added {e['title']} ({e['date']})")
                else:
                    todo.append({**e, "why": "Unverified in Have I Been Pwned"})
            b["checked"] = today
        for sid, org, month, source, url in states:
            if sid not in known and name_matches(org, names):
                todo.append({"id": sid, "date": month, "title": org, "source": source, "url": url})
        b["list"].sort(key=lambda e: e["date"] or "", reverse=True)
        if not b.get("ignored"):
            b.pop("ignored")
        dump(path, r)
        if todo:
            review[r["packageName"]] = todo

    os.makedirs(os.path.dirname(REVIEW), exist_ok=True)
    dump(REVIEW, review)
    print(f"added {added} breaches; {sum(map(len, review.values()))} matches across {len(review)} apps to review")


if __name__ == "__main__":
    main()
