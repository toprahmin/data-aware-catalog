"""Shared helpers for the weekly privacy policy check.

Turns a policy web page into plain text, one paragraph or list item per line,
so that two readings of the same policy can be compared line by line. Also
works out an app's public A-F policy grade the same way the Data Aware app does
(core/.../Grader.kt), so a pull request can show the grade before and after.

No dependencies beyond Python 3.
"""
import difflib
import hashlib
import html.parser
import math
import re

# Text inside these tags is never part of the policy itself.
SKIP = {"script", "style", "noscript", "svg", "template", "iframe", "head", "nav", "footer", "button", "select", "form"}
# These tags start a new line.
BLOCK = {
    "p", "div", "section", "article", "main", "aside", "header", "li", "ul", "ol", "table", "tr", "td", "th",
    "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr", "dt", "dd", "dl", "blockquote", "pre", "summary", "details",
    "caption", "figcaption",
}
# Cookie and consent pop-ups, which come and go between readings. Matched on an element's id or class.
POPUP = re.compile(r"onetrust|cookie-?banner|cookie-?consent|cookieconsent|consent-?banner|truste|didomi|usercentrics|osano", re.I)
# Tracking and session ids printed on some pages (Microsoft's "Trace Id", Tubi's "Device ID").
IDS = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|\b[0-9a-fA-F]{16,}\b")
VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        # While inside a hidden element: [its tag, how many of that tag are open inside it].
        # Counting only that tag copes with pages that leave <p> or <li> unclosed.
        self.hide = None

    def handle_starttag(self, tag, attrs):
        if self.hide:
            if tag == self.hide[0] and tag not in VOID:
                self.hide[1] += 1
            return
        if tag not in VOID:
            a = dict(attrs)
            if tag in SKIP or POPUP.search(f"{a.get('id') or ''} {a.get('class') or ''}"):
                self.hide = [tag, 1]
                return
        if tag in BLOCK:
            self.parts.append("\x00")

    def handle_startendtag(self, tag, attrs):
        if not self.hide and tag in BLOCK:
            self.parts.append("\x00")

    def handle_endtag(self, tag):
        if self.hide:
            if tag == self.hide[0]:
                self.hide[1] -= 1
                if self.hide[1] == 0:
                    self.hide = None
            return
        if tag in BLOCK:
            self.parts.append("\x00")

    def handle_data(self, data):
        if not self.hide:
            self.parts.append(data)


def html_to_text(page):
    """The readable text of a page, one block per line, with spacing normalized."""
    p = _Text()
    p.feed(page)
    p.close()
    lines = []
    for line in "".join(p.parts).split("\x00"):
        line = IDS.sub("[id]", re.sub(r"\s+", " ", line)).strip()
        if line:
            lines.append(line)
    return "\n".join(lines) + "\n"


def words(line):
    """Real words in a line: two or more letters, so dates, times, numbers and codes don't count."""
    return len(re.findall(r"[^\W\d_]{2,}", line))


def counts(line, min_words=5):
    """Whether a line is long enough to be policy text, and isn't code or data left in the page."""
    return words(line) >= min_words and not line.startswith(("{", "["))


def line_id(text):
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def changed_lines(old, new, ignore=()):
    """Policy lines removed and added between two snapshots, in page order. Leaves out short lines
    (menus, counters), lines that only moved, and lines whose line_id is in ignore (ones known to
    come and go between readings)."""
    ignore = set(ignore)
    old_l = [l for l in old.splitlines() if counts(l) and line_id(l) not in ignore]
    new_l = [l for l in new.splitlines() if counts(l) and line_id(l) not in ignore]
    old_s, new_s = set(old_l), set(new_l)
    removed = list(dict.fromkeys(l for l in old_l if l not in new_s))
    added = list(dict.fromkeys(l for l in new_l if l not in old_s))
    return removed, added


def compare(old, new, memory):  # noqa: C901
    """Decides whether a policy really changed, using what earlier weeks saw (memory, updated in place):

    - memory["pending"]: line_ids that were new or missing last week, not yet confirmed.
    - memory["noisy"]: line_ids seen to come and go (shown for a week, then gone again; or different
      between two readings a minute apart). They never count.

    A line counts as changed only when it's new or missing two weekly checks in a row.
    Returns (removed, added): the confirmed changed lines.
    """
    noisy = set(memory.get("noisy", []))
    pending = set(memory.get("pending", []))
    if memory.get("snapshot") != line_id(old):
        # The saved copy was replaced since last week (a pull request was merged or closed):
        # last week's differences were against the old copy, so they mean nothing now.
        pending = set()
    memory["snapshot"] = line_id(old)
    removed, added = changed_lines(old, new, noisy)
    now = {line_id(l) for l in removed + added}
    # Something new or missing last week that's back to normal now was just passing through.
    noisy |= pending - now
    confirmed = now & pending
    memory["noisy"] = sorted(noisy)
    memory["pending"] = sorted(now)
    return [l for l in removed if line_id(l) in confirmed], [l for l in added if line_id(l) in confirmed]


def diff_text(old, new, limit=80):
    """A short unified diff of the changed policy lines, for a pull request."""
    out = []
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), "before", "after", n=0, lineterm=""):
        if line.startswith(("---", "+++")):
            continue
        out.append(line)
    if len(out) > limit:
        more = len(out) - limit
        out = out[:limit] + [f"... {more} more lines in the Files changed tab"]
    return "\n".join(out)


# The grade, as in Grader.kt and the "Letter grades" part of the README.
WEIGHTS = {"sell": 20, "ads": 15, "loc": 15, "sens": 15, "ai": 15, "content": 10, "ret": 10}
WORST = {"sell": 3, "ads": 3, "loc": 3, "content": 2, "sens": 2, "ret": 3, "ai": 3}
CUTOFFS = [("A", 80), ("B", 65), ("C", 50), ("D", 35), ("F", 0)]


def _round(x):
    # Kotlin's roundToInt rounds halves up.
    return int(math.floor(x + 0.5))


def grade(record):
    """(letter, score) for an app record from apps/."""
    levels = {k: (record["grades"].get(k) or {}).get("level") for k in WEIGHTS}
    lost = 0
    for k, w in WEIGHTS.items():
        lvl = levels[k]
        lost += _round(w / 3) if lvl is None else _round(w * lvl / WORST[k])
    lost += 2 * len([k for k in record.get("noOptOut", []) if k in WEIGHTS])
    score = max(0, 100 - lost)
    letter = next(l for l, cut in CUTOFFS if score >= cut)
    held = (levels["sell"] == 3 or levels["sens"] == 2 or levels["loc"] == 3
            or sum(1 for v in levels.values() if v is None) >= 3)
    if held and letter in ("A", "B"):
        letter = "C"
    return letter, score
