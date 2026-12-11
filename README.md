# Data Aware app catalog

Public privacy grades for Android apps, used by the Data Aware app. One file per app in `apps/`, named by its Android package name. Each record is a grading of that app's **own privacy policy** and its **Google Play data safety label**, read by hand (by Claude, in the Data Aware project) on the date in `graded`. No paid service or AI API is involved.

`python3 tools/build_catalog.py` checks every record and combines them into `catalog.json` at the top of this repository. The app downloads it from `https://raw.githubusercontent.com/toprahmin/data-aware-catalog/main/catalog.json` about once a day. A GitHub Action checks on every push that `catalog.json` matches the records and that every app has an icon.

This repository holds only public information about apps: grades, reasons, quotes from public privacy policies, and links. It holds nothing about Data Aware's users.

## App updates

`app-version.json` holds the build number of the newest Data Aware app, published at `releases/latest/download/data-aware.apk`. The app's own build workflow rewrites it right after uploading a new APK, so don't edit it by hand. The app downloads it with `catalog.json`, the same way and as often, and shows an "Update available" notice when the number is higher than its own. Every phone gets the same file and sends nothing, so nobody can tell which version anyone runs.

## Record format

```json
{
 "packageName": "com.example.app",
 "name": "Example", "developer": "Example Inc.", "group": "Shopping",
 "color": "#123456", "domain": "example.com",
 "iconUrl": "https://play-lh.googleusercontent.com/...",
 "graded": "2026-12-09",
 "sources": [{"title": "Example Privacy Policy (last updated ...)", "url": "https://..."},
             {"title": "Google Play data safety label", "url": "https://play.google.com/store/apps/datasafety?id=..."}],
 "dataSafety": "One-line summary of the Play label",
 "grades": {
  "sell": {"level": 2, "reason": "Plain-language why", "quote": "Exact words from the policy", "optOut": "Steps the policy describes"},
  "ads": {...}, "loc": {...}, "content": {...}, "sens": {...}, "ret": {...}, "ai": {...}
 },
 "optOut": {"web": [{"label": "...", "url": "https://..."}], "email": ["privacy@..."], "phone": "...", "gpc": true},
 "noOptOut": ["ai"],
 "breaches": {
  "domains": ["oldname.com"], "names": ["Example Inc."],
  "checked": "2026-12-09",
  "list": [{"id": "hibp:Example", "date": "2024-03", "title": "Example", "accounts": "1.2 million",
            "data": "Email addresses, names", "kind": "breach", "source": "Have I Been Pwned",
            "url": "https://haveibeenpwned.com/Breach/Example"}],
  "ignored": [{"id": "ca:example:01/02/2020", "why": "Employee data, not users"}]
 }
}
```

`iconUrl` is the address of the app's icon on its Google Play listing (the listing's `og:image`, without the `=s...` size part). Copy it when grading the app; if it's left out, the icon is looked up from the listing.

`level` is `null` when the policy doesn't say, and the reason explains what's missing. `quote` is only set when it's the policy's exact words.

## App icons

Every graded app has its Google Play icon in `icons/<package name>.webp` (128 × 128 WebP at quality 80, about 1 to 5 KB). `python3 tools/build_catalog.py` puts each icon into `catalog.json` as base64 in the app's `icon` field, so the Data Aware app gets all icons in the same download as the grades. It never asks Google or anyone else for an icon, so looking at an app doesn't reveal which app you looked at. For apps installed on the phone, Data Aware shows the phone's own copy of the icon instead.

`python3 tools/fetch_icons.py` (needs `pip install pillow`) saves the icon of any app that doesn't have one yet. You don't need to run it yourself: the **Check catalog** GitHub Action runs it on every push, commits new icons with the rebuilt `catalog.json`, and then fails if any graded app still has no icon. So a new grading batch only needs `iconUrl` in each record (or nothing, if the Play listing can be read).

## Breach history

`python3 tools/check_breaches.py` checks every app's company against three free, public lists. None needs an account or key, and nothing about Data Aware's users is sent or stored.

| Source | Matched by | What happens |
| --- | --- | --- |
| [Have I Been Pwned](https://haveibeenpwned.com) breach list (CC BY 4.0) | `domain` plus `breaches.domains` | Verified breaches are added on their own. Unverified ones go to review. Spam lists, stealer logs and fabricated breaches are skipped. |
| [California Attorney General](https://oag.ca.gov/privacy/databreach/list) breach list | the developer name, or `breaches.names` | Goes to `breaches/review.json` for a person to confirm |
| [Washington Attorney General](https://data.wa.gov/d/sb4j-ca4h) breach notifications | same | Same |

To review a match, move it into that app's `breaches.list` with `accounts` (or "Not stated"), `data` and `kind`, or into `breaches.ignored` with a `why`. Then run `python3 tools/build_catalog.py`. A breach counts when it exposed the company's customers or users (drivers included). Breaches of only employees' data, of unrelated businesses, and repeat filings are ignored.

`kind` is `breach`, `scrape` (data collected through a public feature or API and leaked), or `vendor` (a breach at a company working for the app's company). The app shows every kind, and a breach fades from the score over five years.

The **Refresh breach history** GitHub Action runs this every Monday and commits the result. It opens a "Breach matches to review" issue when new matches need a look. The last downloads are kept in `breaches/cache/` as a record of what was checked.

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

## Privacy and security news

`news.json` at the top of this repository is the news feed inside Data Aware: a few stories a week about breaches at the companies behind graded apps, and about privacy laws worldwide (new laws, laws taking effect, amendments, and fines and other enforcement). The app downloads it from `https://raw.githubusercontent.com/toprahmin/data-aware-catalog/main/news.json` with the catalog. Every phone gets the same file and picks what to show on the phone itself: stories about its own apps first, then laws for the region chosen in Settings. Nobody, including Data Aware, can tell who read what or where anyone lives.

**Collecting.** The **Collect privacy news** GitHub Action runs `python3 tools/collect_news.py` every day. It reads the free public feeds in `news/sources.json`: official regulators (the European Data Protection Board, the UK ICO, the US FTC, the California Attorney General and California Privacy Protection Agency, plus noyb) and security news sites (The Record, BleepingComputer, DataBreaches.net, TechCrunch). It keeps security stories only when they name the company behind a graded app, and regulator stories only when they're about privacy. Each one is tagged with a suggested kind, region and related apps, plus a draft summary built from the headline, and added to `news/review.json`. The Action keeps a **News stories to review** issue up to date with the list and comments when new ones arrive, with which feeds could be read. Apps are matched on the headline and the opening of the story only. A company name shared by several apps (Microsoft, Amazon, Meta) only tags the app named after it, so a Windows server flaw doesn't land on every Microsoft app. Candidates drop off after 21 days. `news/seen.json` remembers what was offered so nothing comes back twice.

**Publishing.** Nothing reaches the app until the repository owner approves it, and it works from a phone. In the **News stories to review** issue, tick a story's box to publish it; the **Publish approved news** Action moves it into `news/stories.json`, rebuilds `news.json`, refreshes the list and replies with what it did. To fix a story before or after publishing, comment a command with the code shown next to it, one per line: `/summary abc12 ...` (your own 2 to 3 sentences, never article text), `/title`, `/kind`, `/apps` (package names, or `none`), `/regions`, `/fine`, `/effective`, plus `/approve`, `/skip` and `/unpublish`. Comments and edits by anyone else are ignored. You can still add a story to `news/stories.json` by hand and run `python3 tools/build_news.py`. The **Check catalog** Action fails if `news.json` is out of date or a story is malformed.

```json
{
 "id": "2026-11-dpc-tinder-access",
 "date": "2026-11-13",
 "kind": "enforcement",
 "title": "Ireland fines Tinder €11 million over incomplete data downloads",
 "summary": "Two or three sentences in our own words.",
 "source": "Pearl Cohen",
 "url": "https://...",
 "regions": ["EU"],
 "apps": ["com.tinder"],
 "fine": "€11 million",
 "effective": "2027-01-01"
}
```

| Field | Meaning |
| --- | --- |
| `kind` | `breach`, `security`, `enforcement`, `new-law`, `law-effective`, `amendment`, or `update` for other regulator or privacy-law news |
| `regions` | Where a law or action applies: `EU` (EU and EEA), `GLOBAL`, a two-letter country code (`GB`, `IT`, `CA`), or a US state as `US-XX` (`US-CA`). Required for law and enforcement stories |
| `apps` | Package names of graded apps the story is about. Breach and security stories need either apps or `regions` (use `GLOBAL` for a flaw that affects no graded app). An enforcement story with apps also shows on those apps' pages in Data Aware |
| `fine`, `effective` | Optional: the amount of a fine as written by the regulator, and the date a law takes effect |
| `image` | Optional: `{"file": "name.webp", "credit": "European Commission", "license": "CC BY 4.0", "source": "https://..."}`. Only for photos anyone may reuse (public domain, CC0, CC BY, CC BY-SA, or the UK Open Government Licence). Put the file in `news/images/` as WebP under 60 KB (about 640 × 360 at quality 70). It's embedded in `news.json`, so the app never fetches it, and the credit is shown under it |

The feed covers the last 90 days (counted from the newest story). Enforcement stories tied to an app stay three years, because they're part of that app's record.

Data Aware shows the summary, date and source inside the app, with a picture: the story's own photo if it has one, otherwise one of four drawings built into the app (breach, new law or change, law taking effect, fine). Never a news site's photo: those are copyrighted, and fetching them would tell the site who's reading. Opening the full story leaves the app, so it first warns that news sites have their own ads and trackers, then opens the link in the phone's browser.

## Grade requests

People can ask for an app to be graded from inside Data Aware, anonymously. When an app isn't in the catalog, **Request a grade** shows exactly what will be sent (`{"app": "<package name or app name>"}`), then sends it to a small relay in `relay/` that runs on Cloudflare Workers' free plan. No account or sign-in is needed.

The relay is built so that a request can't be tied to a person:

- It reads only the `app` field. It never reads the IP address, headers, cookies or user agent, and it has Cloudflare's Workers logs turned off, so nothing about a request is recorded. The app sends a generic `User-Agent` with no phone model or Android version.
- It stores only a running count per app, with no time or origin.
- Once a day it files the day's requests here as `grade-request` issues: a new issue for a new app, or a comment with the count on the app's existing issue. An issue's time says nothing about when anyone asked.

Cloudflare, like any website host, sees the connection itself; the relay keeps none of it.

`node relay/test.mjs` tests the relay. `.github/workflows/relay.yml` deploys it when `relay/` changes on `main`, once the `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` and `REQUESTS_GITHUB_TOKEN` secrets are set.

## Letter grades

Grades summarize each app's public privacy policy and Play data safety label. They aren't a legal judgment of the company.

The app turns each record's levels into a public A–F policy grade, the same for everyone. It works the grade out itself (`core/.../Grader.kt` in the app), so nothing extra is stored here.

1. Start at 100. Each category takes off up to its weight, in equal steps by level: `sell` 20, `ads` 15, `loc` 15, `sens` 15, `ai` 15, `content` 10, `ret` 10.
2. A `null` level (policy doesn't say) takes off a third of the weight.
3. Each category in `noOptOut` takes off 2 more.
4. Letter: A 80+, B 65–79, C 50–64, D 35–49, F under 35.
5. No better than C if the app sells data (`sell` 3), shares sensitive data (`sens` 2), shares precise location (`loc` 3), or has 3 or more `null` levels.

Breaches don't count until breach history is checked. The app's "What the policy says" page shows each step for every app.

## Weekly policy check

The **Check privacy policies for changes** GitHub Action runs `python3 tools/check_policies.py` every Monday at 10:23 UTC. It uses no AI and costs nothing. For every graded app it reads the policy pages in the record's `sources` (everything except the Play data safety label), turns each into plain text with one paragraph per line, and compares it with the copy saved last time in `policies/snapshots/<package name>.txt`.

- **Unchanged:** the snapshot gets a new date and nothing else happens. Changes to short lines only (menus, footers, counters, under five words) count as unchanged.
- **Changed:** whole sentences were added or removed. The Action opens a pull request for that app on a `policy-change/<package name>` branch, labelled `policy-change` and `needs-regrade`. It shows the current letter grade and the changed policy lines, and its Files tab has the full before and after text. If the policy changes again before the pull request is closed, the same pull request is updated.
- **Couldn't check:** the site blocked the request, timed out, shows its policy only in a browser (built by JavaScript), or links a PDF. The app keeps its snapshot and grade, and it's listed as couldn't check. Reddit, Amazon and Prime Video are expected here.

`policies/state.json` keeps each app's last check: `checked` (the last date the policy was read), `status` (`first`, `unchanged`, `changed` or `couldn't check`), and for apps that couldn't be checked, `why` and `failingSince`. `build_catalog.py` copies the date into `catalog.json` as `policyChecked` (like `checked`, written "Dec 14, 2026"), so the app can show when a policy was last checked. The latest results are kept in one **Weekly privacy policy check** issue, edited each week, so it sends no notifications.

**Regrading.** A weekly Claude run in the Data Aware project, on Mondays after the Action, looks for open pull requests labelled `needs-regrade`. When there are none, it stops right away. For each one it reads the changed lines and the new policy, updates that app's record in `apps/` (levels, reasons, quotes, the source title with the new "last updated" date, and `graded`), pushes it to the pull request, and replaces the description with `python3 tools/policy_pr.py <package name> --note note.md`, which shows the grade before and after, every level that moved, and a short note on why. Then it removes the `needs-regrade` label.

**Approving.** Merge the pull request to publish the new grade. Policy-change pull requests never touch `catalog.json`, so several can be merged in a row without conflicts; the **Check catalog** Action rebuilds `catalog.json` on `main` right after the merge. Close a pull request without merging to keep the old grade: the **Accept policy wording without regrading** Action then saves the new wording as the snapshot, so the same change isn't reported again.

`python3 tools/test_policy_tools.py` tests the text extraction, the change detection and the letter grade (the same answers as `GraderTest.kt` in the app).

For the Action to open pull requests, **Allow GitHub Actions to create and approve pull requests** must be on in Settings > Actions > General. Without it, the branch is still pushed and the weekly issue says so.

## Not covered yet

- Apps whose sites block automated reading: Reddit, Amazon Shopping, Prime Video and Target were skipped in the first batch.
