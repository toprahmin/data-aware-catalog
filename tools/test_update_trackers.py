#!/usr/bin/env python3
"""Tests the tracker list merge with made-up εxodus entries. No network."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_trackers as u  # noqa: E402

good, bad = u.domains_from_signature(r"app-measurement\.com|.*\.adjust\.com|^api\.mixpanel\.com$|(.*\.)?branch\.io|/ads/track|mopub|www\.example\.org")
assert good == ["app-measurement.com", "adjust.com", "api.mixpanel.com", "branch.io", "example.org"], good
assert bad == ["/ads/track", "mopub"], bad

own = {
    "companies": [{"name": "Meta", "kind": "ads", "domains": ["facebook.com"], "owners": ["com.instagram."]}],
    "neverCount": [{"domain": "googleapis.com", "why": "shared"}],
    "skipExodus": [{"id": 3, "why": "test"}],
}
exodus = [
    {"id": 1, "name": "Facebook Analytics", "network_signature": r"graph\.facebook\.com", "categories": ["Analytics"]},
    {"id": 2, "name": "Teemo", "network_signature": r"databerries\.com|googleapis\.com", "categories": ["Advertisement", "Location"]},
    {"id": 3, "name": "Skipped", "network_signature": r"skipped\.com", "categories": []},
    {"id": 4, "name": "Dupe", "network_signature": r"databerries\.com|dupe\.io", "categories": ["Analytics"]},
    {"id": 5, "name": "Meta", "network_signature": r"meta-ads\.net", "categories": []},
]
data, left = u.build(own, exodus)
by = {c["name"]: c for c in data["companies"]}
assert set(by) == {"Meta", "Teemo", "Dupe", "Meta (εxodus)"}, set(by)
assert by["Teemo"] == {"name": "Teemo", "kind": "ads", "domains": ["databerries.com"], "owners": [], "source": "exodus:2"}
assert by["Dupe"]["domains"] == ["dupe.io"] and by["Dupe"]["kind"] == "analytics"
assert data["license"] == "ODbL-1.0"

try:
    u.build({"companies": own["companies"], "neverCount": [{"domain": "facebook.com"}]}, [])
    raise AssertionError("a domain in both lists should fail")
except SystemExit:
    pass

text = u.render(data, "2026-12-13")
import json  # noqa: E402
assert json.loads(text)["companies"] == data["companies"]
print("Tracker list tests passed")
