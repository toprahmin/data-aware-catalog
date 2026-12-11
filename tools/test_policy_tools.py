#!/usr/bin/env python3
"""Tests for the weekly policy check. No network: pages are made up here.

    python3 tools/test_policy_tools.py
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from policy_text import changed_lines, compare, diff_text, grade, html_to_text  # noqa: E402
import check_policies  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def record(pkg):
    return json.load(open(os.path.join(ROOT, "apps", pkg + ".json"), encoding="utf-8"))


PAGE = """<html><head><title>x</title><script>var t = Date.now();</script></head><body>
<nav><a>Home</a><a>About</a></nav>
<h1>Privacy Policy</h1><p>We collect your   email address
when you sign up.</p><ul><li>We share data with service providers.</li><li>We never sell your data to anyone.</li></ul>
<footer>Copyright 2026 Example Inc. All rights reserved worldwide.</footer></body></html>"""


class TextTest(unittest.TestCase):
    def test_html_to_text(self):
        text = html_to_text(PAGE)
        self.assertEqual(text, "Privacy Policy\nWe collect your email address when you sign up.\n"
                               "We share data with service providers.\nWe never sell your data to anyone.\n")

    def test_popups_and_ids_are_left_out(self):
        page = ('<div id="onetrust-consent-sdk"><div><p>We use cookies to improve your experience on our site.</p></div></div>'
                '<p>Unclosed paragraph about how we use your data.<p>This is the Trace Id: 87cd47e48248718b348f5a5fb09e5624</p>')
        self.assertEqual(html_to_text(page), "Unclosed paragraph about how we use your data.\nThis is the Trace Id: [id]\n")

    def test_dates_codes_and_data_are_not_policy_lines(self):
        old = "Built At: 12/11/2026, 10:55:11 PM\n| 3915 E US Highway 377\n{\"region\":\"US-TTP\",\"locale\":\"en\",\"x\":1}\n"
        new = "Built At: 12/11/2026, 10:55:15 PM\n{\"region\":\"US-TTP2\",\"locale\":\"en\",\"x\":1}\n"
        self.assertEqual(changed_lines(old, new), ([], []))

    def test_short_lines_and_moves_are_not_changes(self):
        old = "Menu\nWe collect your email address when you sign up.\nWe never sell your data to anyone.\n"
        new = "Menu 2\nWe never sell your data to anyone.\nWe collect your email address when you sign up.\n"
        self.assertEqual(changed_lines(old, new), ([], []))

    def test_real_change(self):
        old = "We never sell your data to anyone at all.\n"
        new = "We may sell your data to our advertising partners.\n"
        removed, added = changed_lines(old, new)
        self.assertEqual(removed, ["We never sell your data to anyone at all."])
        self.assertEqual(added, ["We may sell your data to our advertising partners."])
        self.assertIn("+We may sell", diff_text(old, new))


class CompareTest(unittest.TestCase):
    OLD = "We never sell your data to anyone at all.\nWe keep data as long as necessary for our purposes.\n"
    NEW = "We may sell your data to our advertising partners.\nWe keep data as long as necessary for our purposes.\n"
    ROTATING = "We keep data as long as necessary for our purposes.\nTry Premium free for one whole month today.\n"

    def test_a_change_counts_the_second_week_in_a_row(self):
        mem = {}
        self.assertEqual(compare(self.OLD, self.NEW, mem), ([], []))
        removed, added = compare(self.OLD, self.NEW, mem)
        self.assertEqual(removed, ["We never sell your data to anyone at all."])
        self.assertEqual(added, ["We may sell your data to our advertising partners."])

    def test_a_passing_difference_is_remembered_as_noise(self):
        mem = {}
        compare(self.OLD, self.ROTATING, mem)  # new line one week...
        self.assertEqual(compare(self.OLD, self.OLD, mem), ([], []))  # ...gone the next
        compare(self.OLD, self.ROTATING, mem)
        self.assertEqual(compare(self.OLD, self.ROTATING, mem)[1], [])  # never counts again
        # A real change still counts.
        compare(self.OLD, self.NEW, mem)
        self.assertTrue(compare(self.OLD, self.NEW, mem)[1])

    def test_a_new_saved_copy_starts_over(self):
        mem = {}
        compare(self.OLD, self.NEW, mem)
        # The pull request was merged: the saved copy is now NEW, and last week's difference isn't noise.
        self.assertEqual(compare(self.NEW, self.NEW, mem), ([], []))
        self.assertEqual(mem["noisy"], [])
        compare(self.NEW, self.OLD, mem)
        self.assertTrue(compare(self.NEW, self.OLD, mem)[0])


class GradeTest(unittest.TestCase):
    # The same answers as GraderTest.kt in the app.
    def test_matches_the_app(self):
        self.assertEqual(grade(record("com.whatsapp")), ("C", 55))
        self.assertEqual(grade(record("org.thoughtcrime.securesms"))[0], "A")
        self.assertEqual(grade(record("com.ubercab"))[0], "F")

    def test_held_at_c(self):
        r = record("com.whatsapp")
        r["grades"] = {k: {"level": 0} for k in r["grades"]}
        r["grades"]["loc"] = {"level": 3}
        self.assertEqual(grade(r), ("C", 85))


class FetchTest(unittest.TestCase):
    def test_policy_urls_skip_the_play_label(self):
        urls = check_policies.policy_urls(record("com.whatsapp"))
        self.assertTrue(urls)
        self.assertFalse(any("datasafety" in u for u in urls))

    def test_shared_pages_are_read_once(self):
        calls = []

        def fake(url):
            calls.append(url)
            return "text\n"
        real, check_policies.fetch = check_policies.fetch, fake
        try:
            cache = {}
            check_policies.read_policy(record("com.facebook.katana"), cache)
            check_policies.read_policy(record("com.instagram.android"), cache)
        finally:
            check_policies.fetch = real
        self.assertEqual(len(calls), len(set(calls)))

    def test_a_blocked_page_is_couldnt_check(self):
        def fake(url):
            raise check_policies.CantCheck("the site blocks automated reading (HTTP 403)")
        real, check_policies.fetch = check_policies.fetch, fake
        try:
            with self.assertRaises(check_policies.CantCheck):
                check_policies.read_policy(record("com.whatsapp"), {})
        finally:
            check_policies.fetch = real


if __name__ == "__main__":
    unittest.main()
