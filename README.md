# Data Aware app catalog

Public privacy grades for Android apps, used by the Data Aware app. One file per app in `apps/`, named by its Android package name. Each record is a grading of that app's **own privacy policy** and its **Google Play data safety label**, read by hand (by Claude, in the Data Aware project) on the date in `graded`. No paid service or AI API is involved.

`python3 tools/build_catalog.py` checks every record and combines them into `catalog.json` at the top of this repository. The app downloads it from `https://raw.githubusercontent.com/toprahmin/data-aware-catalog/main/catalog.json` about once a day. A GitHub Action checks on every push that `catalog.json` matches the records.

This repository holds only public information about apps: grades, reasons, quotes from public privacy policies, and links. It holds nothing about Data Aware's users.

## Record format

```json
{
 "packageName": "com.example.app",
 "name": "Example", "developer": "Example Inc.", "group": "Shopping",
 "color": "#123456", "domain": "example.com",
 "graded": "2026-12-09",
 "sources": [{"title": "Example Privacy Policy (last updated ...)", "url": "https://..."},
             {"title": "Google Play data safety label", "url": "https://play.google.com/store/apps/datasafety?id=..."}],
 "dataSafety": "One-line summary of the Play label",
 "grades": {
  "sell": {"level": 2, "reason": "Plain-language why", "quote": "Exact words from the policy", "optOut": "Steps the policy describes"},
  "ads": {...}, "loc": {...}, "content": {...}, "sens": {...}, "ret": {...}, "ai": {...}
 },
 "optOut": {"web": [{"label": "...", "url": "https://..."}], "email": ["privacy@..."], "phone": "...", "gpc": true},
 "noOptOut": ["ai"]
}
```

`level` is `null` when the policy doesn't say, and the reason explains what's missing. `quote` is only set when it's the policy's exact words. Breach history isn't graded yet; the app shows it as "Not checked yet" and doesn't count it.

## How levels are chosen

| Key | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| `sell` | Shares nothing | Service providers only (says it doesn't sell or "share") | Shares with ad partners, or says state laws may call it a sale or sharing | Sells data, or gives it to others for their own use |
| `ads` | No ads | Contextual ads only | Ad profile from activity inside the app | Ads using activity on other apps and sites ("targeted advertising" as state laws define it) |
| `loc` | None | Approximate (IP, region) | Precise, kept by the company | Precise, shared with others |
| `content` | Doesn't touch contacts, photos, messages | Only on the phone, or only what you choose to add | Uploads and keeps them (contact sync, cloud storage, messages) | |
| `sens` | Collects none | Only for a feature, or only if you choose to give it | Collects it and shares it | |
| `ret` | You can delete it yourself, with auto-delete or a stated short deletion window | Deleted when you delete your account or ask; otherwise "as long as necessary" | Kept for set multi-year periods (for example 7 or 10 years) | Kept indefinitely |
| `ai` | Never | Only if you opt in | Yes, with an opt-out | Yes, and the policy describes no opt-out |

Where the policy and the Play label disagree, the reason says so; if they contradict each other, the level is `null`.

## Not covered yet

- Breach history (planned: Have I Been Pwned).
- Scheduled rechecks of policies for changes.
- Apps whose sites block automated reading: Reddit, Amazon Shopping, Prime Video and Target were skipped in the first batch.
