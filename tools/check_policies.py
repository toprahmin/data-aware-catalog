#!/usr/bin/env python3
"""Weekly check of every graded app's privacy policy for changes.

Reads each policy page listed in an app's sources (everything except the Google
Play data safety label), turns it into plain text, and compares it with the
copy saved in policies/snapshots/<package name>.txt.

- No saved copy yet: the text is saved as the first snapshot.
- Same text, or only short lines changed (menus, dates in a footer, counters):
  the snapshot is refreshed and nothing else happens.
- Whole sentences added or removed: the new text is written to the --changes
  folder, with changes.json listing those apps. The saved snapshot is left as
  it is, so the change shows up as a diff in the pull request the workflow
  opens for that app.
- The page couldn't be read (blocked, timed out, needs a browser, not a web
  page): the app is listed as "couldn't check" and keeps its old snapshot.

policies/state.json records, per app, the last date its policy was read, the
result, and why it couldn't be checked. build_catalog.py puts the date into
catalog.json as "policyChecked".

    python3 tools/check_policies.py --changes /tmp/policy-changes
    python3 tools/check_policies.py --only com.whatsapp,com.discord

No dependencies beyond Python 3.
"""
import argparse
import datetime
import glob
import gzip
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from policy_text import changed_lines, html_to_text  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
SNAPSHOTS = os.path.join(ROOT, "policies", "snapshots")
STATE = os.path.join(ROOT, "policies", "state.json")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}
MAX_BYTES = 8_000_000
# A policy page with less readable text than this is built by JavaScript, or is a block page.
MIN_CHARS = 2500
BLOCK_HINTS = ("access denied", "are you a robot", "captcha", "verify you are human", "request blocked",
               "enable javascript", "unusual traffic", "attention required")


class CantCheck(Exception):
    pass


def policy_urls(record):
    return [s["url"] for s in record["sources"] if "play.google.com/store/apps/datasafety" not in s["url"]]


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            kind = r.headers.get("Content-Type", "")
            data = r.read(MAX_BYTES + 1)
            enc = r.headers.get("Content-Encoding", "")
            charset = r.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429, 451, 999):
            raise CantCheck(f"the site blocks automated reading (HTTP {e.code})")
        raise CantCheck(f"the page returned HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise CantCheck(f"the site couldn't be reached ({getattr(e, 'reason', e)})")
    if len(data) > MAX_BYTES:
        raise CantCheck("the page is too large")
    if enc == "gzip":
        data = gzip.decompress(data)
    elif enc == "deflate":
        data = zlib.decompress(data)
    if "pdf" in kind:
        raise CantCheck("the policy is a PDF")
    if "html" not in kind and "text" not in kind:
        raise CantCheck(f"the page isn't a web page ({kind or 'unknown type'})")
    text = html_to_text(data.decode(charset, errors="replace"))
    if len(text) < MIN_CHARS:
        low = text.lower()
        if any(h in low for h in BLOCK_HINTS):
            raise CantCheck("the site shows a robot check to automated readers")
        raise CantCheck("the page needs a browser to show its text")
    return text


def read_policy(record, cache):
    """The text of all of an app's policy pages, or raises CantCheck."""
    parts = []
    for url in policy_urls(record):
        if url not in cache:
            try:
                cache[url] = fetch(url)
            except CantCheck as e:
                cache[url] = e
        got = cache[url]
        if isinstance(got, CantCheck):
            raise CantCheck(f"{url}: {got}")
        parts.append(f"=== {url}\n{got}")
    if not parts:
        raise CantCheck("no policy link in the record")
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--changes", help="folder for the new text of changed policies")
    ap.add_argument("--only", help="comma-separated package names to check")
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    args = ap.parse_args()

    only = set(args.only.split(",")) if args.only else None
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    os.makedirs(SNAPSHOTS, exist_ok=True)
    if args.changes:
        os.makedirs(args.changes, exist_ok=True)
    cache, changes, counts = {}, [], {"first": 0, "unchanged": 0, "changed": 0, "couldn't check": 0}
    failed = []

    for path in sorted(glob.glob(os.path.join(RECORDS, "*.json"))):
        record = json.load(open(path, encoding="utf-8"))
        pkg = record["packageName"]
        if only and pkg not in only:
            continue
        entry = state.get(pkg, {})
        snap = os.path.join(SNAPSHOTS, pkg + ".txt")
        try:
            text = read_policy(record, cache)
        except CantCheck as e:
            entry.update(status="couldn't check", why=str(e))
            entry.setdefault("failingSince", args.today)
            state[pkg] = entry
            counts["couldn't check"] += 1
            failed.append((record["name"], pkg, str(e)))
            continue
        entry.pop("why", None)
        entry.pop("failingSince", None)
        entry["checked"] = args.today
        entry["hash"] = hashlib.sha256(text.encode()).hexdigest()[:16]
        old = open(snap, encoding="utf-8").read() if os.path.exists(snap) else None
        if old is None:
            status = "first"
            open(snap, "w", encoding="utf-8").write(text)
        else:
            removed, added = changed_lines(old, text)
            if removed or added:
                status = "changed"
                changes.append({"packageName": pkg, "name": record["name"],
                                "removed": len(removed), "added": len(added), "hash": entry["hash"]})
                if args.changes:
                    open(os.path.join(args.changes, pkg + ".txt"), "w", encoding="utf-8").write(text)
            else:
                status = "unchanged"
                if old != text:
                    open(snap, "w", encoding="utf-8").write(text)
        entry["status"] = status
        state[pkg] = entry
        counts[status] += 1

    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(state.items())), f, indent=1, ensure_ascii=False)
        f.write("\n")
    if args.changes:
        with open(os.path.join(args.changes, "changes.json"), "w", encoding="utf-8") as f:
            json.dump(changes, f, indent=1)

    for c in changes:
        print(f"changed: {c['name']} ({c['packageName']}): {c['removed']} lines removed, {c['added']} added")
    for name, pkg, why in failed:
        print(f"couldn't check: {name} ({pkg}): {why}")
    cant = counts["couldn't check"]
    print(f"{counts['changed']} changed, {counts['unchanged']} unchanged, {counts['first']} first snapshots, "
          f"{cant} couldn't check")


if __name__ == "__main__":
    main()
