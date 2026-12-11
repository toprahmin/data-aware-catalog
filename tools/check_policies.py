#!/usr/bin/env python3
"""Weekly check of every graded app's privacy policy for changes.

Reads each policy page listed in an app's sources (everything except the Google
Play data safety label), turns it into plain text, and compares it with the
copy saved in policies/snapshots/<package name>.txt.

- No saved copy yet: the text is saved as the first snapshot.
- Same text, or only short lines changed (menus, dates in a footer, counters):
  the snapshot is refreshed and nothing else happens.
- Whole sentences added or removed, and the same ones were new or missing last
  week too (so a passing difference, like a rotating ad or a notice that
  depends on where the reader is, doesn't count): the new text is written to
  the --changes folder, with changes.json listing those apps. The saved snapshot is left as
  it is, so the change shows up as a diff in the pull request the workflow
  opens for that app.
- The page couldn't be read (blocked, timed out, needs a browser, not a web
  page): the app is listed as "couldn't check" and keeps its old snapshot.

policies/state.json records, per app, the last date its policy was read, the
result, and why it couldn't be checked. build_catalog.py puts the date into
catalog.json as "policyChecked".

    python3 tools/check_policies.py --changes /tmp/policy-changes
    python3 tools/check_policies.py --only com.whatsapp,com.discord
    python3 tools/check_policies.py --same com.whatsapp a.txt b.txt   # exit 0 if no real difference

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
from policy_text import changed_lines, compare, html_to_text, line_id  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
SNAPSHOTS = os.path.join(ROOT, "policies", "snapshots")
STATE = os.path.join(ROOT, "policies", "state.json")
# How each page was read last time ("plain" download or "browser"), so it's read the same way next time.
METHODS = os.path.join(ROOT, "policies", "methods.json")
# Per app, what earlier weeks saw: lines waiting for a second sighting, and lines known to come and
# go (rotating ads, notices that depend on where the reader is). See compare() in policy_text.py.
MEMORY = os.path.join(ROOT, "policies", "memory.json")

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


class Browser:
    """Headless Chromium (pip install playwright; python -m playwright install chromium), for pages
    built by JavaScript and sites that turn away plain downloads. Started only when first needed."""

    def __init__(self):
        self.pw = self.browser = None

    def available(self):
        try:
            import playwright.sync_api  # noqa: F401
            return True
        except ImportError:
            return False

    def fetch(self, url):
        if self.browser is None:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
            self.browser = self.pw.chromium.launch()
        ctx = self.browser.new_context(user_agent=HEADERS["User-Agent"], locale="en-US")
        try:
            page = ctx.new_page()
            try:
                resp = page.goto(url, wait_until="load", timeout=45_000)
                page.wait_for_timeout(3000)
            except Exception as e:  # noqa: BLE001 - any browser failure means we couldn't read it
                raise CantCheck(f"the page didn't load in a browser ({type(e).__name__})")
            if resp is not None and resp.status in (401, 403, 429, 451):
                raise CantCheck(f"the site blocks automated reading (HTTP {resp.status})")
            text = html_to_text(page.content())
        finally:
            ctx.close()
        if len(text) < MIN_CHARS:
            if any(h in text.lower() for h in BLOCK_HINTS):
                raise CantCheck("the site shows a robot check to automated readers")
            raise CantCheck("the page shows no policy text, even in a browser")
        return text

    def close(self):
        if self.browser:
            self.browser.close()
            self.pw.stop()


# A plain download shorter than this may be missing text that a browser would show.
SHORT_CHARS = 8000


def read_url(url, last, browser):
    """(text, how) for one page: "plain" download, or "browser" when a plain download fails or
    looks cut short. Tries the way that worked last time first, so readings compare cleanly."""
    if last == "browser" and browser:
        try:
            return browser.fetch(url), "browser"
        except CantCheck:
            pass
    try:
        text = fetch(url)
    except CantCheck as e:
        if not browser or "PDF" in str(e):
            raise
        return browser.fetch(url), "browser"
    if last == "plain" or not browser or len(text) >= SHORT_CHARS:
        return text, "plain"
    try:
        b = browser.fetch(url)
    except CantCheck:
        return text, "plain"
    return (b, "browser") if len(b) > len(text) * 1.2 else (text, "plain")


def read_policy(record, cache, methods=None, browser=None):
    """(text of all of an app's policy pages, whether any page was read differently from last time).
    Raises CantCheck when a page can't be read."""
    parts, switched = [], False
    methods = {} if methods is None else methods
    for url in policy_urls(record):
        if url not in cache:
            try:
                cache[url] = read_url(url, methods.get(url), browser)
            except CantCheck as e:
                cache[url] = e
        got = cache[url]
        if isinstance(got, CantCheck):
            raise CantCheck(f"{url}: {got}")
        text, how = got
        if methods.get(url) not in (None, how):
            switched = True
        methods[url] = how
        parts.append(f"=== {url}\n{text}")
    if not parts:
        raise CantCheck("no policy link in the record")
    return "\n".join(parts), switched


def same(pkg, a, b):
    """Exit status 0 when two readings of an app's policy differ only in short or known-noisy lines."""
    memory = json.load(open(MEMORY, encoding="utf-8")) if os.path.exists(MEMORY) else {}
    noisy = (memory.get(pkg) or {}).get("noisy", [])
    removed, added = changed_lines(open(a, encoding="utf-8").read(), open(b, encoding="utf-8").read(), noisy)
    raise SystemExit(1 if removed or added else 0)


def main():
    if sys.argv[1:2] == ["--same"]:
        return same(*sys.argv[2:5])
    ap = argparse.ArgumentParser()
    ap.add_argument("--changes", help="folder for the new text of changed policies")
    ap.add_argument("--only", help="comma-separated package names to check")
    ap.add_argument("--no-browser", action="store_true", help="never use headless Chromium")
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    args = ap.parse_args()

    only = set(args.only.split(",")) if args.only else None
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    os.makedirs(SNAPSHOTS, exist_ok=True)
    if args.changes:
        os.makedirs(args.changes, exist_ok=True)
    methods = json.load(open(METHODS, encoding="utf-8")) if os.path.exists(METHODS) else {}
    memory = json.load(open(MEMORY, encoding="utf-8")) if os.path.exists(MEMORY) else {}
    recheck_cache = {}

    def noisy_lines(record, text):
        """Reads the policy a second time; the line_ids of lines that differ between the two readings."""
        try:
            again, _ = read_policy(record, recheck_cache, dict(methods), browser)
        except CantCheck:
            return set()
        return {line_id(l) for l in set(text.splitlines()) ^ set(again.splitlines())}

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
            text, switched = read_policy(record, cache, methods, browser)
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
        mem = memory.setdefault(pkg, {})
        if old is None or switched:
            # A page read a different way looks different without the policy changing: start again from here.
            status = "first"
            open(snap, "w", encoding="utf-8").write(text)
            memory[pkg] = {"snapshot": line_id(text), "noisy": sorted(noisy_lines(record, text))}
        else:
            removed, added = compare(old, text, mem)
            if removed or added:
                # Make sure it isn't something that differs on every reading.
                extra = noisy_lines(record, text)
                if extra:
                    mem["noisy"] = sorted(set(mem["noisy"]) | extra)
                    removed = [l for l in removed if line_id(l) not in extra]
                    added = [l for l in added if line_id(l) not in extra]
            if removed or added:
                status = "changed"
                changes.append({"packageName": pkg, "name": record["name"],
                                "removed": len(removed), "added": len(added), "hash": entry["hash"]})
                if args.changes:
                    open(os.path.join(args.changes, pkg + ".txt"), "w", encoding="utf-8").write(text)
            else:
                status = "unchanged"
                if old != text and not mem["pending"]:
                    # Only short or known-noisy lines differ: keep the copy current.
                    open(snap, "w", encoding="utf-8").write(text)
                    mem["snapshot"] = line_id(text)
        entry["status"] = status
        state[pkg] = entry
        counts[status] += 1

    if browser:
        browser.close()
    with open(MEMORY, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(memory.items())), f, indent=1)
        f.write("\n")
    with open(METHODS, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(methods.items())), f, indent=1)
        f.write("\n")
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
