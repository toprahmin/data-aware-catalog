#!/usr/bin/env python3
"""Approves news stories from the "News stories to review" issue, so it works from a phone.

The issue body is a checklist of the candidates in news/review.json. Ticking a box
publishes that story; short commands in a comment fix a story before or after it's
published. The News review GitHub Action runs this when the repository owner edits
the issue or comments on it; anyone else is ignored.

    python3 tools/review_news.py render              # print the issue body
    python3 tools/review_news.py approve BODY_FILE   # publish every ticked candidate
    python3 tools/review_news.py command TEXT_FILE   # run the commands in a comment

approve and command print a short report for the bot's reply. They change
news/review.json and news/stories.json; run tools/build_news.py afterwards.

Every story needs a summary. Candidates come with a draft built from the headline
(never from article text); /summary replaces it with your own words.

No dependencies beyond Python 3.
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_news  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REVIEW = os.path.join(ROOT, "news", "review.json")
STORIES = os.path.join(ROOT, "news", "stories.json")
RECORDS = os.path.join(ROOT, "apps")
MARKER = "<!-- data-aware news review: the bot rewrites this list, so edit only the boxes -->"
BOX = re.compile(r"^\s*[-*] \[([ xX])\] .*\(`([0-9a-f]{5})`\)\s*$", re.M)
COMMAND = re.compile(r"^/(summary|title|kind|apps|regions|fine|effective|approve|skip|unpublish)\s+([0-9a-f]{5})\b[ \t]*(.*)$", re.I)
HELP = """**How to approve**
- Tick a box to publish that story. It reaches phones on their next daily news download.
- Fix a story first (or after) with a comment. One command per line, using the code in brackets:
  - `/summary abc12 Your own 2 to 3 sentences.` (80 to 600 characters)
  - `/title abc12 A shorter headline`
  - `/kind abc12 enforcement` (breach, security, enforcement, new-law, law-effective, amendment, update)
  - `/apps abc12 com.facebook.katana, com.instagram.android` or `/apps abc12 none`
  - `/regions abc12 EU, US-CA` (EU, GLOBAL, a 2-letter country, or US-XX)
  - `/fine abc12 €5 million`, `/effective abc12 2027-01-01`
  - `/approve abc12` publishes without ticking, `/skip abc12` drops a candidate, `/unpublish abc12` takes a published story down
- Leave the rest. Candidates drop off after 21 days."""


def read(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def app_names():
    out = {}
    for name in os.listdir(RECORDS):
        if name.endswith(".json"):
            with open(os.path.join(RECORDS, name), encoding="utf-8") as f:
                r = json.load(f)
            out[r["packageName"]] = r["name"]
    return out


def code_of(c):
    return c.get("code") or c["id"].rsplit(":", 1)[-1][:5]


def render(review=None):
    review = review if review is not None else read(REVIEW, {"candidates": []})
    names = app_names()
    lines = [MARKER, ""]
    cands = review.get("candidates", [])
    if not cands:
        lines.append("Nothing waiting for review right now.")
    else:
        lines.append(f"{len(cands)} candidate{'s' if len(cands) != 1 else ''}, newest first. Tick a box to publish. Commands to fix a story are at the bottom.")
        lines.append("")
    for c in cands:
        apps = ", ".join(names.get(p, p) for p in c.get("apps", [])) or "none"
        regions = ", ".join(c.get("regions", [])) or "none"
        lines.append(f"- [ ] **{c['title']}** (`{code_of(c)}`)")
        lines.append(f"  {c['date']} · {c['source']} · {c['kind']} · regions: {regions} · apps: {apps}")
        lines.append(f"  Summary: {c.get('summary') or '(needs /summary)'}")
        lines.append(f"  [Read the article]({c['url']})")
    lines += ["", HELP, ""]
    return "\n".join(lines)


def slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s if len(s) <= 48 else s[:48].rsplit("-", 1)[0]


def to_story(c, taken):
    base = f"{c['date'][:7]}-{slug(c['title'])}"
    sid, n = base, 2
    while sid in taken:
        sid, n = f"{base}-{n}", n + 1
    s = {"id": sid, "code": code_of(c), "date": c["date"], "kind": c["kind"], "title": c["title"],
         "summary": c.get("summary", ""), "source": c["source"], "url": c["url"],
         "regions": list(c.get("regions", [])), "apps": list(c.get("apps", []))}
    if s["kind"] in ("breach", "security") and not s["apps"] and not s["regions"]:
        s["regions"] = ["GLOBAL"]
    for k in ("fine", "effective"):
        if c.get(k):
            s[k] = c[k]
    return s


def problem(story, apps):
    try:
        build_news.check(story, apps)
    except SystemExit as e:
        return str(e).split(": ", 2)[-1]
    return None


class Store:
    def __init__(self):
        self.review = read(REVIEW, {"candidates": []})
        self.stories = read(STORIES, {"stories": []})
        self.apps = set(app_names())
        self.report = []

    def candidate(self, code):
        return next((c for c in self.review["candidates"] if code_of(c) == code), None)

    def story(self, code):
        return next((s for s in self.stories["stories"] if s.get("code") == code), None)

    def publish(self, code):
        c = self.candidate(code)
        if c is None:
            if self.story(code):
                self.report.append(f"`{code}` is already published.")
            else:
                self.report.append(f"`{code}`: no candidate with that code.")
            return
        s = to_story(c, {x["id"] for x in self.stories["stories"]})
        why = problem(s, self.apps)
        if why:
            self.report.append(f"`{code}` not published: {why}. Fix it with a command, then tick it again.")
            return
        self.stories["stories"].append(s)
        self.review["candidates"].remove(c)
        self.report.append(f"Published `{code}`: {s['title']}")

    def edit(self, verb, code, value):
        target = self.candidate(code) or self.story(code)
        if target is None:
            self.report.append(f"`{code}`: no candidate or story with that code.")
            return
        published = target in self.stories["stories"]
        before = dict(target)
        if verb in ("summary", "title", "fine"):
            if not value:
                self.report.append(f"`/{verb} {code}` needs text after the code.")
                return
            target[verb] = value
        elif verb == "kind":
            target["kind"] = value.lower()
        elif verb == "effective":
            target["effective"] = value
        elif verb == "apps":
            target["apps"] = [] if value.lower() in ("", "none", "-") else [p.strip() for p in re.split(r"[,\s]+", value) if p.strip()]
        elif verb == "regions":
            target["regions"] = [] if value.lower() in ("", "none", "-") else [r.strip().upper() for r in re.split(r"[,\s]+", value) if r.strip()]
        if published:
            why = problem(target, self.apps)
            if why:
                target.clear()
                target.update(before)
                self.report.append(f"`/{verb} {code}` not applied: {why}.")
                return
        else:
            # Catch mistakes now rather than when the box is ticked.
            why = self._field_problem(verb, target)
            if why:
                target.clear()
                target.update(before)
                self.report.append(f"`/{verb} {code}` not applied: {why}.")
                return
        self.report.append(f"Updated {verb} of `{code}`{' (published story)' if published else ''}.")

    def _field_problem(self, verb, c):
        if verb == "summary" and not build_news.SUMMARY[0] <= len(c["summary"]) <= build_news.SUMMARY[1]:
            return f"summary must be {build_news.SUMMARY[0]} to {build_news.SUMMARY[1]} characters (yours is {len(c['summary'])})"
        if verb == "kind" and c["kind"] not in build_news.KINDS:
            return f"kind must be one of {', '.join(build_news.KINDS)}"
        if verb == "apps":
            bad = [p for p in c["apps"] if p not in self.apps]
            if bad:
                return f"not graded apps: {', '.join(bad)}"
        if verb == "regions":
            bad = [r for r in c["regions"] if not build_news.REGION.match(r)]
            if bad:
                return f"unknown regions: {', '.join(bad)}"
        if verb == "effective":
            try:
                datetime.date.fromisoformat(c["effective"])
            except ValueError:
                return "effective must be a date like 2027-01-01"
        return None

    def skip(self, code):
        c = self.candidate(code)
        if c is None:
            self.report.append(f"`{code}`: no candidate with that code.")
            return
        self.review["candidates"].remove(c)
        self.report.append(f"Dropped `{code}`.")

    def unpublish(self, code):
        s = self.story(code)
        if s is None:
            self.report.append(f"`{code}`: no published story with that code.")
            return
        self.stories["stories"].remove(s)
        self.report.append(f"Took down `{code}`: {s['title']}")

    def save(self):
        dump(REVIEW, self.review)
        dump(STORIES, self.stories)


def approve(body):
    store = Store()
    ticked = [code for mark, code in BOX.findall(body) if mark.lower() == "x"]
    for code in ticked:
        store.publish(code)
    store.save()
    return store.report


def command(text):
    store = Store()
    for line in text.splitlines():
        m = COMMAND.match(line.strip())
        if not m:
            continue
        verb, code, value = m.group(1).lower(), m.group(2), m.group(3).strip()
        if verb == "approve":
            store.publish(code)
        elif verb == "skip":
            store.skip(code)
        elif verb == "unpublish":
            store.unpublish(code)
        else:
            store.edit(verb, code, value)
    store.save()
    return store.report


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("render", "approve", "command"):
        raise SystemExit(__doc__)
    if sys.argv[1] == "render":
        print(render())
        return
    with open(sys.argv[2], encoding="utf-8") as f:
        text = f.read()
    report = approve(text) if sys.argv[1] == "approve" else command(text)
    print("\n".join(f"- {r}" for r in report))


if __name__ == "__main__":
    main()
