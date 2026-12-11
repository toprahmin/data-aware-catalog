#!/usr/bin/env python3
"""Writes the description of a "policy changed" pull request for one app.

Compares the app's record and policy snapshot at a base git ref (normally
origin/main) with the files in the working tree, and prints Markdown with the
grade before and after and the policy lines that changed.

    python3 tools/policy_pr.py com.whatsapp --base origin/main > body.md
    python3 tools/policy_pr.py com.whatsapp --grade   # just "B 72"

No dependencies beyond Python 3 and git.
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from policy_text import changed_lines, diff_text, grade, line_id  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYS = {"sell": "Selling or sharing", "ads": "Ads", "loc": "Location", "content": "Your content",
        "sens": "Sensitive data", "ret": "Keeping data", "ai": "AI training"}
# The words the app shows for each level (Category in core/.../Model.kt).
LEVEL_WORDS = {
    "sell": ["Shares nothing", "Shares only with service providers", "Shares with advertising partners", "Sells your data"],
    "ads": ["No ads", "Contextual ads only", "Builds an ad profile inside the app", "Tracks you across other apps for ads"],
    "loc": ["No location", "Approximate location", "Precise location, kept by the app", "Precise location, shared with others"],
    "content": ["Doesn't touch your content", "Reads it on your phone only", "Uploads and keeps your content"],
    "sens": ["Collects none", "Collects it only for the feature", "Collects it and shares it"],
    "ret": ["You can delete it yourself", "Deleted when you ask", "Kept for a set period", "Kept indefinitely"],
    "ai": ["Never", "Only if you opt in", "Yes, unless you opt out", "Yes, with no way to opt out"],
}


def words(key, level):
    return "Policy doesn't say" if level is None else LEVEL_WORDS[key][level]


def at_ref(ref, rel):
    try:
        return subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout
    except subprocess.CalledProcessError:
        return None


def here(rel):
    p = os.path.join(ROOT, rel)
    return open(p, encoding="utf-8").read() if os.path.exists(p) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("package")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--note", help="file with a few plain sentences on what changed in the grade and why")
    ap.add_argument("--grade", action="store_true", help="print the current record's letter and score only")
    args = ap.parse_args()
    rec_rel, snap_rel = f"apps/{args.package}.json", f"policies/snapshots/{args.package}.txt"

    new_rec = json.loads(here(rec_rel))
    if args.grade:
        print(*grade(new_rec))
        return
    old_rec = json.loads(at_ref(args.base, rec_rel) or here(rec_rel))
    old_snap, new_snap = at_ref(args.base, snap_rel) or "", here(snap_rel) or ""
    # Leave out lines known to change on every reading (see check_policies.py).
    noise = set((json.loads(at_ref(args.base, "policies/memory.json") or "{}").get(args.package) or {}).get("noisy", []))
    old_snap = "".join(l + "\n" for l in old_snap.splitlines() if line_id(l) not in noise)
    new_snap = "".join(l + "\n" for l in new_snap.splitlines() if line_id(l) not in noise)

    ol, os_ = grade(old_rec)
    regraded = new_rec != old_rec
    out = [
        "<!-- policy-change -->",
        f"**{new_rec['name']}** (`{args.package}`) changed its privacy policy.",
        "",
        "| | Before | After |",
        "| --- | --- | --- |",
    ]
    if regraded:
        nl, ns = grade(new_rec)
        out.append(f"| Policy grade | **{ol}** ({os_}) | **{nl}** ({ns}) |")
        for k, label in KEYS.items():
            a = (old_rec["grades"].get(k) or {}).get("level")
            b = (new_rec["grades"].get(k) or {}).get("level")
            if a != b:
                out.append(f"| {label} | {words(k, a)} | {words(k, b)} |")
        if old_rec.get("noOptOut", []) != new_rec.get("noOptOut", []):
            out.append(f"| No opt-out | {', '.join(old_rec.get('noOptOut', [])) or 'none'} | "
                       f"{', '.join(new_rec.get('noOptOut', [])) or 'none'} |")
        out.append(f"| Graded | {old_rec['graded']} | {new_rec['graded']} |")
    else:
        out.append(f"| Policy grade | **{ol}** ({os_}) | Waiting for Claude to regrade |")
    out += [""]

    removed, added = changed_lines(old_snap, new_snap)
    out += [f"### Changed policy lines ({len(removed)} removed, {len(added)} added)", "",
            "```diff", diff_text(old_snap, new_snap), "```", ""]
    links = [f"[{s['title']}]({s['url']})" for s in new_rec["sources"]
             if "datasafety" not in s["url"]]
    out += ["Policy: " + ", ".join(links), ""]
    if regraded:
        note = open(args.note, encoding="utf-8").read().strip() if args.note else ""
        if note:
            out += ["### What changed in the grade", "", note, ""]
        out += ["Merge to publish the new grade. Phones pick it up on their next daily catalog download. "
                "Close without merging to keep the old grade and accept the new wording as is."]
    else:
        out += ["Claude regrades this app in the weekly regrade run and pushes the new grade here. "
                "Close without merging to keep the old grade and accept the new wording as is."]
    out += ["", "_Opened by the weekly policy check (`.github/workflows/policies.yml`)._"]
    print("\n".join(out))


if __name__ == "__main__":
    main()
