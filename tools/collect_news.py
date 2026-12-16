#!/usr/bin/env python3
"""Collects candidate stories for Data Aware's privacy and security news feed.

Reads the free public feeds in news/sources.json (official privacy regulators
and security news sites) and keeps only stories that matter to Data Aware users:

- security stories that name the company behind a graded app;
- regulator stories about privacy (feeds that cover more than privacy, such as
  the FTC's, must also mention a privacy word).

Each kept story is tagged with a suggested kind, region and related apps and
written to news/review.json. Nothing goes to the app from here: a person reads
each candidate, writes a short summary in their own words, and moves it into
news/stories.json (see the README). news/seen.json remembers every story already
offered, so a story dismissed once doesn't come back.

Only public news is read or written. Nothing about Data Aware's users is involved.

    python3 tools/collect_news.py            # download feeds, update news/review.json
    python3 tools/collect_news.py --offline  # re-match using the last downloads in news/cache/

No dependencies beyond Python 3.
"""
import datetime
import email.utils
import glob
import gzip
import hashlib
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDS = os.path.join(ROOT, "apps")
NEWS = os.path.join(ROOT, "news")
SOURCES = os.path.join(NEWS, "sources.json")
REVIEW = os.path.join(NEWS, "review.json")
SEEN = os.path.join(NEWS, "seen.json")
CACHE = os.path.join(NEWS, "cache")
AGENT = "data-aware-catalog (+https://github.com/toprahmin/data-aware-catalog)"

MAX_AGE_DAYS = 21      # candidates older than this leave the review list
MAX_CANDIDATES = 40    # newest first; the feed itself carries only a few stories a week
MAX_SEEN = 5000

PRIVACY_WORDS = re.compile(
    r"\b(privacy|personal (data|information)|data protection|data broker|GDPR|CCPA|COPPA|"
    r"tracking|surveillance|location data|biometric|data breach|breach|consumer data|"
    r"children'?s (online|data)|targeted advertising|cookies?|facial recognition|social security numbers?|"
    r"trackers?|tracking pixels?|sells? (your |users'? |customers'? )?data|shar(e|es|ed|ing) (your |users'? |customers'? )?data)\b",
    re.I,
)
SECURITY_WORDS = re.compile(
    r"\b(breach\w*|leak\w*|hack\w*|exposed|exposure|stolen|steal\w*|ransomware|scrap\w*|"
    r"compromis\w*|unauthori[sz]ed|attack\w*|vulnerab\w*|cyberattack|data theft|extort\w*)\b",
    re.I,
)
# App names that are ordinary words, so they only match through the company's name.
GENERIC_NAMES = {
    "messages", "photos", "maps", "drive", "files", "calm", "chime", "notion", "signal", "teams",
    "venmo pay", "weather", "news", "gmail", "phone", "contacts", "camera", "clock", "calendar",
    "wallet", "keep", "home", "life", "duo", "meet", "chrome", "edge", "outlook", "threads", "x",
    "wish", "hinge", "weather", "among", "block", "chick", "fetch", "king", "line", "match", "ring",
    "shop", "snap", "apple", "target", "character", "tile", "lime", "opera", "clue", "flo", "pluto", "libby", "zoom", "discord", "telegram", "temu", "shein", "uber", "lyft",
}
# Generic names above that are still distinctive enough in a security headline.
DISTINCT_ANYWAY = {"discord", "telegram", "temu", "shein", "uber", "lyft", "zoom", "hinge", "gmail", "outlook", "chrome", "venmo"}
# Apps whose names are ordinary words get two-word names a headline would use instead.
EXTRA_ALIASES = {
    "com.instagram.barcelona": ["threads app", "meta threads", "instagram threads"],
    "com.opera.browser": ["opera browser", "opera gx", "opera software"],
    "com.ringapp": ["ring doorbell", "ring doorbells", "ring camera", "ring cameras", "amazon ring", "ring app"],
    "com.android.chrome": ["chrome"],
    "com.twitter.android": ["musk s x", "on x", "x users", "x accounts", "x s", "and x", "x and", "x formerly twitter"],
    "com.target.ui": ["target stores", "target store", "target app", "target circle", "target customers"],
    "com.thetileapp.tile": ["tile tracker", "tile trackers", "tile bluetooth", "life360 tile"],
    "jp.naver.line.android": ["line messenger", "line app", "line yahoo", "ly corporation", "naver line"],
}
SUFFIXES = {
    "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company",
    "pte", "plc", "gmbh", "ab", "sa", "the", "group", "holdings", "usa", "us", "technologies", "technology",
}


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(5_000_000)
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    # "utf-8-sig" drops a byte-order mark: some sites (the UK ICO's among them) start their feeds with one,
    # and the XML parser rejects it as "syntax error: line 1, column 0".
    return data.decode("utf-8-sig", errors="replace").lstrip()


def load(feed, offline):
    path = os.path.join(CACHE, feed["id"] + ".xml")
    if offline:
        return open(path, encoding="utf-8").read() if os.path.exists(path) else None
    try:
        text = fetch(feed["url"])
    except Exception as e:  # one feed failing must not stop the others
        print(f"{feed['id']}: could not download {feed['url']}: {e}", file=sys.stderr)
        return e
    os.makedirs(CACHE, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return text


def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child_text(el, *names):
    for c in el:
        if local(c.tag) in names and (c.text or "").strip():
            return c.text.strip()
    return ""


def plain(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_date(text):
    if not text:
        return None
    try:
        return email.utils.parsedate_to_datetime(text).date()
    except (TypeError, ValueError, IndexError):
        pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})", text.strip())
    if m:
        try:
            return datetime.date.fromisoformat(m.group(1))
        except ValueError:
            return None
    return None


def items(text):
    """Yields (title, url, date, description) from an RSS or Atom feed."""
    root = ET.fromstring(text)
    for el in root.iter():
        kind = local(el.tag)
        if kind not in ("item", "entry"):
            continue
        title = plain(child_text(el, "title"))
        url = ""
        for c in el:
            if local(c.tag) == "link":
                url = (c.get("href") if c.get("href") and c.get("rel", "alternate") == "alternate" else (c.text or "")).strip() or url
        if not url:
            guid = child_text(el, "guid", "id")
            url = guid if guid.startswith("https://") else ""
        date = parse_date(child_text(el, "pubdate", "published", "updated", "date", "issued"))
        desc = plain(child_text(el, "description", "summary", "content", "encoded"))
        if title and url.startswith("http"):
            yield title, url.replace("http://", "https://", 1), date, desc


def norm(name):
    words = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", " and ")).split()
    while words and words[-1] in SUFFIXES:
        words.pop()
    while words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


def app_aliases():
    """Maps each graded app to the names a story might call it or its company by.

    A company name shared by several apps (Microsoft, Amazon, Meta) only tags the app named
    after it, so a story about a Windows server flaw or an Amazon warehouse doesn't land on
    every Microsoft or Amazon app. Stories naming the app itself still match.
    """
    out = {}
    own = {}
    for path in sorted(glob.glob(os.path.join(RECORDS, "*.json"))):
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        names = set()
        app = norm(r["name"].split(":")[0].split("-")[0])
        if app and (app not in GENERIC_NAMES or app in DISTINCT_ANYWAY) and len(app) >= 3:
            names.add(app)
            own[r["packageName"]] = app
        for part in re.split(r"[()]", r["developer"]):
            n = norm(part)
            if len(n) >= 4 and (n not in GENERIC_NAMES or n in DISTINCT_ANYWAY):
                names.add(n)
        for n in (r.get("breaches") or {}).get("names") or []:
            n = norm(n)
            if len(n) >= 3 and (n not in GENERIC_NAMES or n in DISTINCT_ANYWAY):
                names.add(n)
        names.update(norm(n) for n in EXTRA_ALIASES.get(r["packageName"], []))
        out[r["packageName"]] = names
    owners = {}
    for pkg, names in out.items():
        for n in names:
            owners.setdefault(n, set()).add(pkg)
    return {pkg: sorted(n for n in names if len(owners[n]) == 1 or own.get(pkg) == n) for pkg, names in out.items()}


def app_pairs():
    """Apps named "<Company> <Product>" also match when a story names both words apart,
    as in "Google fixes Authenticator bug". Ordinary-word products (Teams, Maps) don't count."""
    out = {}
    for path in sorted(glob.glob(os.path.join(RECORDS, "*.json"))):
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        app = norm(r["name"].split(":")[0].split("-")[0]).split()
        company = norm(r["developer"]).split()[:1]
        if len(app) == 2 and company and app[0] == company[0]:
            product = app[1]
            if len(product) >= 4 and product not in GENERIC_NAMES and product not in PAIR_STOP:
                out[r["packageName"]] = (app[0], product)
    return out


# Second words that are ordinary English or half of a two-word company name (Taco Bell, Home Depot).
PAIR_STOP = {"word", "health", "translate", "honors", "lite", "business", "workplace", "eats", "depot", "bell",
             "fargo", "channel", "outlook", "excel", "pay", "plus", "music", "news", "home", "maps"}
PAIRS = None


def related_apps(text, aliases):
    global PAIRS
    if PAIRS is None:
        PAIRS = app_pairs()
    t = " " + norm(text) + " "
    found = {pkg for pkg, names in aliases.items() if any(f" {n} " in t for n in names)}
    found |= {pkg for pkg, (company, product) in PAIRS.items() if f" {company} " in t and f" {product} " in t}
    return sorted(found)


def guess_kind(feed, text):
    t = text.lower()
    if feed["kind"] == "security":
        return "breach" if re.search(r"breach|leak|exposed|stolen|scrap", t) else "security"
    if re.search(r"\b(fine[sd]?|penalt\w*|settle\w*|sanction\w*|reprimand\w*|enforcement|orders?|ordered|bans?|banned|sues|sued|lawsuit|complaint against|charges?)\b", t):
        return "enforcement"
    if re.search(r"take[s]? effect|in(to)? force|effective (on|from|date)|goes into effect|now applies", t):
        return "law-effective"
    if re.search(r"amend|update[sd]? (to )?(the )?(law|act|rules|regulations)|revis", t):
        return "amendment"
    if re.search(r"\b(bill|act|law|regulation|rules?)\b", t):
        return "new-law"
    return "update"


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def story_id(feed, url):
    return feed["id"] + ":" + hashlib.sha1(url.encode()).hexdigest()[:12]


def draft_summary(feed, title, kind):
    """A starting summary built from the headline, never from article text. Replace it with /summary in the review issue."""
    title = title.rstrip(" .")
    if kind in ("breach", "security"):
        return (f"{feed['name']} reports: {title}. Data Aware hasn't confirmed which accounts are affected, "
                "so open the full story for the details and what to do.")
    return f"{feed['name']} announced: {title}. Open the full story for the details and who it applies to."


def main():
    offline = "--offline" in sys.argv
    today = datetime.date.today()
    feeds = read_json(SOURCES, {})["feeds"]
    aliases = app_aliases()
    seen = read_json(SEEN, {"ids": []})["ids"]
    seen_set = set(seen)
    published = {s["url"] for s in read_json(os.path.join(NEWS, "stories.json"), {"stories": []})["stories"]}
    review = read_json(REVIEW, {"candidates": []})
    candidates = [c for c in review.get("candidates", [])
                  if (today - datetime.date.fromisoformat(c["date"])).days <= MAX_AGE_DAYS and c["url"] not in published]
    health = []
    new = 0
    for feed in feeds:
        if feed.get("paused"):
            health.append(f"{feed['id']}: paused ({feed['paused']})")
            continue
        text = load(feed, offline)
        if text is None or isinstance(text, Exception):
            health.append(f"{feed['id']}: not reachable ({text or 'no saved copy'})")
            continue
        try:
            entries = list(items(text))
        except ET.ParseError as e:
            start = re.sub(r"\s+", " ", text[:60]) or "an empty page"
            health.append(f"{feed['id']}: not a readable feed ({e}); it starts with: {start!r}")
            continue
        kept = 0
        for title, url, date, desc in entries:
            sid = story_id(feed, url)
            if sid in seen_set or url in published:
                continue
            if date is None or (today - date).days > MAX_AGE_DAYS or date > today + datetime.timedelta(days=1):
                continue
            body = f"{title}. {desc}"
            # Apps are matched on the headline and the opening only (what a reviewer sees), so a
            # company named in passing deep in an article doesn't tag the story.
            apps = related_apps(f"{title}. {desc[:400]}", aliases)
            if feed["kind"] == "security":
                if not apps or not (SECURITY_WORDS.search(body) or PRIVACY_WORDS.search(body)):
                    continue
            elif feed.get("filter") and not PRIVACY_WORDS.search(body):
                continue
            seen.append(sid)
            seen_set.add(sid)
            kind = guess_kind(feed, body)
            candidates.append({
                "id": sid,
                "code": sid.rsplit(":", 1)[1][:5],
                "date": date.isoformat(),
                "title": title,
                "url": url,
                "source": feed["name"],
                "kind": kind,
                "summary": draft_summary(feed, title, kind),
                "regions": [feed["region"]] if feed.get("region") else [],
                "apps": apps,
                "excerpt": desc[:400],
            })
            kept += 1
            new += 1
        health.append(f"{feed['id']}: {len(entries)} items, {kept} new to review")

    candidates.sort(key=lambda c: (c["date"], c["id"]), reverse=True)
    os.makedirs(NEWS, exist_ok=True)
    dump(REVIEW, {
        "note": "Candidates for the news feed. Approve them from the News stories to review issue (tick a box), or add one to news/stories.json by hand and run python3 tools/build_news.py. Anything left here drops off after 21 days.",
        "candidates": candidates[:MAX_CANDIDATES],
    })
    dump(SEEN, {"ids": seen[-MAX_SEEN:]})
    print("\n".join(health))
    print(f"{new} new candidates; {min(len(candidates), MAX_CANDIDATES)} waiting for review")


if __name__ == "__main__":
    main()
