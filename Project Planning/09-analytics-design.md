# Marketian Analytics and Admin: design (27 Nov 2026)

Status: **draft, waiting for the owner's approval.** Nothing is built.

## Why

The owner (A.I. Niloy) runs ad campaigns and builds websites for client companies, from his own
Google Ads and Meta accounts. Today a client cannot see how their campaigns are doing without
being sent a file. He wants each client to sign in and see their own, current numbers, and he wants
one back office where he prepares what each client sees and, later, keeps purchase orders, invoices
and a record of the work done.

The rule that shapes everything: **all data comes into our own site; a client sees only what the
owner has chosen to share.**

## What gets built

Two sites, one product:

| Site | For | Shows |
|---|---|---|
| `admin.marketian.net` | the owner and his team | everything: companies, services, data sources, campaigns, reports, client users, later POs, invoices, work |
| `analytics.marketian.net` | clients | a login page, then only their company's shared reports |

### Goals (first version, "piece 1")

1. Owner adds a **company** (a client) and the **services** he provides to it (Google Ads, Meta Ads, SEO...).
2. Campaign data arrives from three sources and is stored in full:
   - **Google Ads:** a Google Ads script in the owner's own account posts data to the site on a schedule.
   - **Meta Ads:** the site pulls from the Meta Marketing API with a system-user token of the owner's own Business Manager.
   - **CSV upload:** for both platforms, and as the fallback for anything not connected.
3. Campaigns are **assigned to a company's service** in one of three ways, picked from a dropdown
   when the owner adds an assignment:
   - **By ad account:** everything in this ad account belongs to this service.
   - **By naming rule:** every campaign whose name (or ad name, ad set / ad group name, link) contains
     or starts with a text, e.g. `SSG` or `Super Star`. The owner names campaigns so they match.
   - **By hand:** tick campaigns in the list and pick the company and service.

   A hand-picked assignment wins over a naming rule, and a naming rule wins over an ad-account rule.
   Anything that matches nothing waits in an *Unassigned* list and is shown to nobody.
4. Owner creates **reports** under a service. Each report has its own link, and the owner ticks
   **which columns** the client sees.
5. Owner creates **client users** (no public sign-up), attaches each to a company and chooses which
   reports each may open. He sets the first password. The client can change their password and name
   on a profile page.
6. Client signs in at `analytics.marketian.net` and sees: their company's services in a table with
   headline numbers, a report page per report (table, date range), and their profile.
7. The interface of both sites follows the Marketian SMS dashboard: logo top-left, company box under
   it, grouped left sidebar, top bar with the user's initials, date-range buttons (Today, 7, 30, 90
   days, Custom), stat cards, then tables.

### Later pieces (designed here only as far as piece 1 must allow for them)

- **Piece 2: purchase orders and invoices.** Store each PO (number, date, amount, what it covers, the
  file). Generate an invoice for a company from its PO and the work done, with totals calculated.
  An invoice is saved exactly as issued and can be downloaded again at any time with the same number
  and amounts. Each PO and invoice has a "share with client" switch.
- **Piece 3: work tracking and overview.** A record of the work delivered per company and service,
  and automatic totals: work done, invoiced, unpaid, per client and period.
- **Google Sheets link** as a fourth data source, and **Looker Studio embed** as a second report kind.

### Non-goals

- No public sign-up, no pricing, no self-service: clients are created by the owner.
- Not a general BI tool: no client-built charts or custom queries.
- No reading of ad accounts the owner doesn't own (so no Google developer token and no Meta app review).
- No changing campaigns from the site: read-only.

### Anti-goals (would make it a failure even if it works)

- A client seeing another company's data, or a column the owner did not share. Hidden columns must
  never reach the client's browser, in the page or in any download.
- Unassigned or wrongly matched campaigns appearing in a client's report without the owner having
  placed them there.
- Numbers that silently go stale: a report must say when its data was last updated.

## Constraints (from this repo, see 03-decisions.md)

- Django site in `sites/`, in Docker, behind the shared Caddy proxy, no published ports.
- Its own database on the shared PostgreSQL server (`scripts/create-db.sh analytics`).
- htmx, no JS build step.
- Owner and team sign in to `admin.` with the **Marketian account** + `ADMIN_EMAILS`, like the other
  admin pages.
- **Exception to "one Marketian account everywhere", decided by the owner:** clients sign in to
  `analytics.` with a username/email and password that the owner creates. Clients are not Marketian
  account holders and must not be able to register.

## Approaches considered

1. **One Django project serving both hostnames (picked).** `sites/analytics` with two apps:
   `backoffice` (answers `admin.marketian.net`) and `portal` (answers `analytics.marketian.net`),
   chosen by host name, sharing one set of models and one database. One container.
   *For:* the two sites are two views of the same data, so no API between them and no duplicated
   models; matches how every other site here is built; the owner can still work on each half
   separately (separate apps, templates and URL files). *Against:* both halves deploy together.
2. **Two Django projects (`sites/admin`, `sites/analytics`) on one database.** *For:* separate
   deploys. *Against:* the models must be shared through a third package or copied, and migrations
   need one owner; more moving parts for no benefit at this size.
3. **An API plus a Next.js front end, like Marketian SMS.** *For:* could reuse the SMS panel's
   components directly. *Against:* a JS build step (against a repo decision), two code bases, and far
   more work for pages that are mostly tables.

The owner speaks in outcomes and left the how to the builder; approach 1 is the builder's call.

## Design

### Data model (names are suggestions)

- `Company`: name, slug, contact and billing details, active.
- `Service`: company, kind (google_ads, meta_ads, seo, other), title, active.
- `MatchRule`: service, method (ad account / naming rule / by hand: the dropdown), platform (google,
  meta, any), and per method: the ad account; or the field (campaign name, ad name, ad set / ad
  group name, final URL), the comparison (contains / starts with) and the text; or the hand-picked
  campaign ids. is_active. Matching is case-insensitive. Order when several match: by hand, then
  naming rule, then ad account; within one method the most recently added rule wins.
- `DataSource`: platform, label, account id, how it connects (script token, API token, upload),
  last successful sync, last error. Secrets encrypted at rest (as Tracking does for destinations).
- `MetricRow`: one row per source, date, campaign, ad group / ad set, ad, placement where the
  platform gives it. Stores the names, the final URL, impressions, clicks, cost, conversions, plus
  the raw extra columns as JSON. Linked to a `Service` when a rule matches, otherwise null
  (= Unassigned). Re-syncing the same day replaces that day's rows for that source (no duplicates).
- `Upload`: the CSV file, who uploaded it, platform, date range, row counts, errors. Kept for history.
- `Report`: service, title, slug (in its link), kind (table now; Looker embed later), level
  (campaign / ad group / ad / placement), the list of visible columns, default date range, is_shared.
- `ClientUser`: a login for `analytics.`: email/username, password hash, name, company, active,
  must-change-password flag, last login. Separate from the staff users of `admin.`.
- `ReportAccess`: which client users may open which reports (default: all shared reports of their
  company; the owner can narrow it).

### Columns

A fixed catalogue per platform, e.g. campaign, ad group / ad set, ad (content), final URL (link),
placement, impressions, clicks, CTR, cost, CPC, conversions, date. A report stores the subset the
owner ticked. The server builds the client's table from that subset only.

### Getting data in

- **Google Ads script:** the admin shows a script to paste into Google Ads (Bulk actions → Scripts)
  with the site's address and a secret token already filled in. It runs hourly, reads the last N days
  and POSTs JSON to an ingest endpoint on `admin.marketian.net`. The endpoint checks the token,
  rate-limits, and upserts `MetricRow`s.
- **Meta Marketing API:** the owner pastes a system-user token and picks the ad accounts. A scheduled
  job pulls insights at ad level with the same fields, daily plus a re-pull of the last few days
  (Meta revises recent numbers).
- **CSV upload:** the owner picks the platform, uploads the export; the site maps the known column
  headers of Google Ads and Meta exports, shows a preview with row errors, then imports.
- After every import the match rules run over the new rows. Changing a rule re-runs it over
  existing rows.

### Client site

- Only `/login` is reachable signed out; everything else redirects to it. No sign-up, no password
  reset by email in the first version (the owner resets a password in the admin).
- Dashboard: the company's services as a table (service, impressions, clicks, cost if shared, last
  updated) for the chosen date range; stat cards on top.
- Report page: the table with the shared columns, date range buttons, sortable, "last updated" line.
- Profile: change name and password.
- Every query is scoped by the signed-in user's company, and by `ReportAccess`.

### Admin site

Sidebar: Dashboard, Companies, Services, Campaigns (with the Unassigned list), Reports, Client users,
Data sources, Uploads. Later: Purchase orders, Invoices, Work.

### Security

- Tenant isolation is the main risk: one helper that every portal view uses to load reports for the
  current user, with tests that a user of company A gets 404 for company B's report and never
  receives an unshared column.
- Client passwords: Django's hashers, login rate limit and lockout, session cookies scoped to
  `analytics.marketian.net` (not shared with `admin.`).
- The ingest endpoint accepts only requests with a valid token, over HTTPS, and never returns data.

## Calls made by the builder (not yet confirmed by the owner)

1. **A campaign belongs to one service as a whole.** Rules are checked against the campaign and the
   names inside it, but the result is "this campaign → this service"; its ads are never split
   between companies.
2. **A match is live at once.** Adding a rule is the owner placing those campaigns: matched campaigns
   appear in that service's shared reports straight away, and new campaigns that match later join
   automatically. Editing or removing a rule re-runs it, so campaigns can move; the admin shows what
   will change before the rule is saved.
3. **The client dashboard never shows more than the reports do.** A headline number appears only if
   that column is shared in at least one report the user may open, and covers the same campaigns. A
   service with no report open to the user is not listed for them.
4. **One source per ad account and day.** Where an ad account has an automatic source, that source
   owns its days; a CSV for the same account and overlapping days is refused unless the owner
   chooses "replace these days". CSV exports must have a day column (no range totals).
5. **Placements are a separate breakdown**, stored in their own table and shown as their own report
   level, so they are never added to ad-level totals. In piece 1 for all three sources.
6. **Account layout:** the Google script works in a single account or a manager account; each ad
   account it reports becomes its own `DataSource`.
7. **Services without a data feed (SEO, other)** are listed for the client with no numbers until a
   report exists for them (Looker embed or manual entry, later pieces).
8. **Clients can download** the report they are looking at as CSV: the shared columns only, the
   chosen dates only.

## Left to the builder

File layout, URL names, CSS, the exact catalogue of columns, sync schedules, and how tests are
organised. Follow `sites/links` for structure (see the `marketian-new-product` skill).

## Open questions for the owner

0. **Answered (27 Nov):** cost and every other number are shown exactly as they arrive from the
   platform: no markup, no fee added, no currency conversion. The currency is the ad account's own
   and is shown next to the amount. `MetricRow` stores the currency code with each row.
1. What counts as "work done" for piece 3 and for invoice lines: campaign spend from the data, tasks
   logged by hand, hours, or a fixed monthly fee per service?
2. Invoice details for piece 2: currency (BDT only?), VAT/tax, the invoice number format.
3. Looker Studio embeds need the Looker report shared as "anyone with the link"; the login only
   hides the link. Acceptable, or leave Looker out?
