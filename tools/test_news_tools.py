#!/usr/bin/env python3
"""Tests for the news collector's app matching and for approving stories from the review issue.

    python3 tools/test_news_tools.py
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect_news  # noqa: E402
import review_news  # noqa: E402

ALIASES = collect_news.app_aliases()


def match(text):
    return collect_news.related_apps(text, ALIASES)


class Matching(unittest.TestCase):
    def test_parent_company_alone_tags_no_app(self):
        self.assertEqual(match("Critical Microsoft IIS flaw now widely exploited in attacks"), [])
        self.assertEqual(match("Settlement over hazardous waste; Amazon was not involved"), [])
        self.assertEqual(match("Bonta pushes back on cuts to SNAP food benefits"), [])
        self.assertEqual(match("Hackers reportedly breach US Cyber Command, target Pentagon"), [])
        self.assertEqual(match("Breach lets attacker link in-game character names to real identities"), [])
        self.assertEqual(match("Target customers' card data exposed"), ["com.target.ui"])
        self.assertEqual(match("Character.AI chats exposed in leak"), ["ai.character.app"])

    def test_missed_stories_now_match(self):
        self.assertEqual(match("Vulnerability Exploited in Chrome Among 347 Fixed by Apple"), ["com.android.chrome"])
        self.assertEqual(match("US banks are sharing Social Security numbers with advertising giants Reddit and X"), ["com.twitter.android"])
        self.assertEqual(match("Google fixes Authenticator bug that locked iPhone users out of their accounts"), ["com.google.android.apps.authenticator2"])
        self.assertEqual(match("Windows x86 builds get a Microsoft patch for Teams-style apps"), [])
        self.assertTrue(collect_news.PRIVACY_WORDS.search("banks are sharing Social Security numbers"))

    def test_app_named_in_story_still_matches(self):
        self.assertEqual(match("Italy fines Meta 805 million over Facebook reading phone galleries"), ["com.facebook.katana"])
        self.assertIn("com.ringapp", match("Hackers accessed Ring camera feeds"))

    def test_every_app_can_be_matched(self):
        self.assertEqual([p for p, names in ALIASES.items() if not names], [])

    def test_draft_summary_is_valid_length(self):
        feed = {"name": "BleepingComputer"}
        s = collect_news.draft_summary(feed, "Discord leak", "breach")
        self.assertTrue(80 <= len(s) <= 600)


class Approving(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.review = os.path.join(self.dir, "review.json")
        self.stories = os.path.join(self.dir, "stories.json")
        review_news.REVIEW, review_news.STORIES = self.review, self.stories
        cand = lambda code, title, kind, summary, regions, apps: {
            "id": f"x:{code}0000000", "code": code, "date": "2026-12-10", "title": title, "url": f"https://example.org/{code}",
            "source": "Example", "kind": kind, "summary": summary, "regions": regions, "apps": apps, "excerpt": ""}
        good = "Example reports that a support vendor was breached and some user IDs were exposed. Open the story for details."
        with open(self.review, "w") as f:
            json.dump({"candidates": [cand("aaaa1", "Discord vendor breached", "breach", good, [], ["com.discord"]),
                                      cand("bbbb2", "Regulator news", "update", "too short", ["EU"], [])]}, f)
        with open(self.stories, "w") as f:
            json.dump({"stories": []}, f)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def load(self):
        with open(self.review) as r, open(self.stories) as s:
            return json.load(r)["candidates"], json.load(s)["stories"]

    def test_ticked_box_publishes(self):
        body = review_news.render().replace("- [ ] **Discord", "- [x] **Discord")
        report = review_news.approve(body)
        cands, stories = self.load()
        self.assertEqual([s["code"] for s in stories], ["aaaa1"])
        self.assertEqual(stories[0]["regions"], [])  # it names an app, so no region is needed
        self.assertEqual([c["code"] for c in cands], ["bbbb2"])
        self.assertIn("Published", report[0])

    def test_unticked_and_invalid_are_not_published(self):
        body = review_news.render().replace("- [ ] **Regulator", "- [x] **Regulator")
        report = review_news.approve(body)
        self.assertEqual(self.load()[1], [])
        self.assertIn("not published", report[0])

    def test_commands_fix_then_publish(self):
        text = ("/summary bbbb2 The regulator published new guidance on how companies answer privacy requests, with examples.\n"
                "/apps bbbb2 com.not.real\n/approve bbbb2\n")
        report = review_news.command(text)
        cands, stories = self.load()
        self.assertEqual([s["code"] for s in stories], ["bbbb2"])
        self.assertIn("not applied", report[1])

    def test_unpublish(self):
        review_news.command("/approve aaaa1\n")
        review_news.command("/unpublish aaaa1\n")
        self.assertEqual(self.load()[1], [])


if __name__ == "__main__":
    unittest.main()
