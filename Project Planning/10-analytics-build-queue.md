# Marketian Analytics and Admin: build plan (piece 1)

> **For agentic workers:** implement task by task, tests first, commit after each task. Mark a task
> ⬜ → 🟡 → ✅ here as you go.

**Goal:** `admin.marketian.net` (back office) and `analytics.marketian.net` (client portal): companies,
services, campaign data from CSV / Google Ads script / Meta API, reports with chosen columns, client logins.

**Architecture:** one Django project in `sites/analytics` answering both host names. Middleware picks
the URL set by host: `backoffice` for the admin host, `portal` for the client host. `core` holds the
models and all logic (matching, columns, importing); the two UI apps only render it. One database
(`analytics`) on the shared PostgreSQL.

**Tech stack:** Django 5.2, htmx (vendored, no build step), django-allauth OIDC for staff, PostgreSQL,
gunicorn, WhiteNoise. Same versions as `sites/links/requirements.txt`. No new libraries.

**Spec:** [09-analytics-design.md](09-analytics-design.md). Read it first; this plan argues from it.

## Global constraints

- Copy the structure of `sites/links` (settings, Dockerfile, entrypoint, `dashboard/admin_signin.py`
  byte-identical, production guard for `SECRET_KEY`). See `.claude/skills/marketian-new-product/SKILL.md`.
- No published ports; networks `shared-db` + `web-proxy`; `POSTGRES_HOST: postgres`.
- Not live: add the site to `docker-compose.local.yml` and `proxy/Caddyfile.local` only. In
  `proxy/Caddyfile` add a commented-out block.
- Staff (`admin.` host) sign in with the Marketian account + `ADMIN_EMAILS`. Every backoffice view
  needs `request.user.is_staff`.
- Clients (`analytics.` host) are `core.ClientUser` rows, never Django users, never able to register.
- A client never receives another company's data or a column not in `Report.columns`: not in HTML,
  not in CSV, not in headline numbers.
- Numbers are stored and shown as they arrive: no markup, no currency conversion; currency code shown.
- Plain language in the UI, sentence case, no jargon. Product name: "Marketian Analytics"; the admin
  is "Marketian Admin".
- Tests run with SQLite: `DEBUG=True POSTGRES_DB= python manage.py test` from `sites/analytics`, using
  the repo root `.venv`.

## Review focus

1. A client of company A opening company B's report URL, or its `.csv`: 404, never data.
2. A CSV with a column the owner did not share (cost): absent from the client's table, CSV and totals.
3. A campaign matched by two rules of different companies: exactly one wins (by hand > naming > account,
   newest first); it never appears in both.
4. The same day imported twice (script retry, re-upload): totals unchanged, no duplicate rows.
5. A CSV with unexpected headers, a thousands separator ("1,234"), "--" for empty, a totals row, a
   byte-order mark, or Bangla text in campaign names: imported correctly or refused with a clear
   message naming the row, never a crash or silent zeros.

## File map

```
sites/analytics/
├── product/            settings.py, urls.py (fallback), wsgi.py, hosts.py (HostUrlconfMiddleware)
├── dashboard/          admin_signin.py (identical copy), apps.py, context_processors.py
├── core/               models.py, matching.py, columns.py, tables.py, crypto.py,
│   │                   importers/{csv_import.py, google_ads.py, meta_ads.py}
│   └── management/commands/{sync_meta.py, seed_demo_analytics.py}
├── backoffice/         urls.py, views/*.py, forms.py, tests.py        (admin host)
├── portal/             urls.py, views.py, auth.py, tests.py           (client host)
├── templates/          panel_base.html (shared layout), backoffice/*, portal/*, admin/marketian_login.html
├── static/             css/panel.css, js/vendor/htmx-2.0.4.min.js, img/favicon.svg
├── docker/entrypoint.sh, Dockerfile, docker-compose.yml, requirements.txt, .env.example, README.md
```

## Tasks

### ✅ Task 1: Site skeleton, two hosts, runs in local Docker

**Produces:** settings `ADMIN_HOSTS`, `PORTAL_HOSTS` (env lists; defaults `admin.marketian.net`,
`analytics.marketian.net`); `product.hosts.HostUrlconfMiddleware` (sets `request.urlconf` to
`backoffice.urls` or `portal.urls`; unknown host → 404); `templates/panel_base.html` with blocks
`title`, `sidebar`, `content` and context `panel_name`; staff sign-in on the admin host
(`/accounts/…` allauth, `/admin-signin/` page with the "Continue with Marketian account" button);
`GET /healthz` on both hosts.

Tests (`backoffice/tests.py`, `portal/tests.py`):
- `Host: admin.marketian.net` `/` → redirects a signed-out visitor to the staff sign-in page; a
  signed-in non-staff user gets 403; staff get 200 and "Marketian Admin".
- `Host: analytics.marketian.net` `/` → redirects to `/login/`; `/login/` is 200, contains a password
  field and no link to register.
- `Host: evil.example` → 400/404. Backoffice paths (`/companies/`) on the portal host → 404, and
  portal paths (`/login/`) on the admin host → 404.

Also: `Dockerfile`, `docker/entrypoint.sh`, `docker-compose.yml` (service `analytics`),
`.env.example`, add to `docker-compose.local.yml`, `proxy/Caddyfile.local`
(`http://admin.localhost`, `http://analytics.localhost` → `analytics:8000`), `scripts/local-up.sh`
(env with both hosts, `create-db.sh analytics`, `register_product admin http://admin.localhost`).
Layout CSS in `static/css/panel.css` following the Marketian SMS dashboard: 245px left sidebar with
grouped links, company box under the logo, top bar with initials, stat cards, tables.

### ⬜ Task 2: Models and campaign assignment

**Produces (`core/models.py`):** `Company(name, slug, contact_name, email, phone, address, is_active)`;
`Service(company, kind[google_ads|meta_ads|seo|other], title, is_active)`;
`DataSource(platform[google|meta], label, account_id, method[script|api|upload], currency, token_hash, secret_encrypted, last_sync_at, last_error)`;
`Campaign(source, external_id, name, service[null], assigned_by[''|account|name|manual])`, unique `(source, external_id)`;
`MetricRow(campaign, day, ad_group_id, ad_group_name, ad_id, ad_name, final_url, impressions, clicks, cost Decimal(14,4), conversions Decimal(14,4), currency, extra JSON)`, unique `(campaign, day, ad_group_id, ad_id)`;
`PlacementRow(campaign, day, placement, impressions, clicks, cost, currency)`, unique `(campaign, day, placement)`;
`MatchRule(service, method[account|name|manual], platform[google|meta|any], source[null], field[campaign|ad_group|ad|url], comparison[contains|starts_with], text, campaigns M2M, is_active, created_at)`;
`Upload(source, file, uploaded_by, day_from, day_to, rows_imported, errors JSON, created_at)`;
`Report(service, title, slug unique, kind[table], level[campaign|ad_group|ad|placement], columns JSON list, default_days, is_shared)`;
`ClientUser(company, email unique, name, password, is_active, must_change_password, last_login)` with `set_password`, `check_password`;
`ReportAccess(user, report)`.

**Produces (`core/matching.py`):**
- `resolve(campaign) -> tuple[Service | None, str]`: by hand, then name rules, then account rules; newest rule first within a method; case-insensitive; a name rule on `ad_group`/`ad`/`url` looks at that campaign's rows.
- `apply_rules(campaigns=None) -> int`: sets `service` and `assigned_by` on all (or the given) campaigns; returns how many changed.
- `preview(rule) -> list[tuple[Campaign, Service | None, Service | None]]`: what saving the rule would change (unsaved rule allowed).

Tests (`core/tests/test_matching.py`): each method assigns; precedence manual > name > account; newest
wins within a method; "starts with" vs "contains"; case-insensitive; inactive rule ignored; unmatched
stays `service=None`; deleting a rule + `apply_rules()` unassigns; `preview` reports moves without saving;
a campaign never ends with two services (Review focus 3).

### ⬜ Task 3: Column catalogue and report tables

**Produces (`core/columns.py`):** `COLUMNS: dict[str, Column]` with keys `day, campaign, ad_group, ad,
final_url, placement, impressions, clicks, ctr, cost, cpc, conversions`; `Column(key, label, kind['dimension'|'metric'], levels)`;
`columns_for(level) -> list[Column]`.

**Produces (`core/tables.py`):**
- `build_table(report, day_from, day_to) -> Table` where `Table(columns: list[Column], rows: list[dict], totals: dict, currency: str | None, updated_at)`; groups by the report's dimension columns at its level, sums metrics, computes `ctr = clicks/impressions`, `cpc = cost/clicks` (None when the divisor is 0); only keys in `report.columns` appear anywhere in the result.
- `service_headline(service, reports, day_from, day_to) -> dict`: impressions/clicks/cost totals, each present only if that column is in at least one of `reports`.
- `date_range(request_get, default_days) -> tuple[date, date]` for `?range=today|7|30|90` and `?from=&to=`.

Tests (`core/tests/test_tables.py`): totals; ctr/cpc and division by zero; a column not in
`report.columns` is absent from `columns`, every row and `totals` (Review focus 2); placement level
reads `PlacementRow` only; date filtering inclusive; rows of other services excluded; mixed currencies →
`currency=None` and cost totals omitted; bad `?from=` falls back to the default range.

### ⬜ Task 4: CSV import

**Produces (`core/importers/csv_import.py`):** `parse(file, platform) -> Parsed(rows: list[dict], errors: list[str], day_from, day_to)`
and `save(source, parsed, replace=False) -> int`. Recognises Google Ads report headers (`Day`, `Campaign`,
`Campaign ID`, `Ad group`, `Ad group ID`, `Ad ID`, `Final URL`, `Impr.`, `Clicks`, `Cost`, `Conversions`,
`Currency code`, `Placement`) and Meta Ads Manager export headers (`Reporting starts`/`Day`, `Campaign name`,
`Campaign ID`, `Ad set name`, `Ad set ID`, `Ad name`, `Ad ID`, `Website URL`/`Link`, `Impressions`,
`Link clicks`/`Clicks (all)`, `Amount spent (XXX)`, `Results`, `Placement`). A file with a `Placement`
column fills `PlacementRow`. A file without a day column is refused. Days already owned by a `script`/`api`
source for that account are refused unless `replace=True`. Saving replaces that source's rows for the
days in the file, then calls `apply_rules` on the touched campaigns.

Tests (`core/tests/test_csv_import.py`): both platforms' sample files import; re-import is idempotent
(Review focus 4); every case in Review focus 5; no day column → error; overlap with an automatic
source refused, accepted with `replace=True`; currency taken from `Amount spent (BDT)`; campaigns
created once and matched by rules after import.

### ⬜ Task 5: Back office screens

Sidebar: Dashboard, Companies, Services, Campaigns, Reports, Client users, Data sources, Uploads.
Views under `backoffice/views/`, all staff-only:
- Companies: list, add, edit; a company page lists its services, reports and users.
- Services: add/edit under a company.
- Campaigns: list with filters (source, assigned/unassigned, search), tick boxes + "Assign to…" (creates a `manual` rule); **Assignments** page: add a rule choosing the method from a dropdown (By ad account / By naming rule / By hand), with a preview of what will change before saving (`matching.preview`).
- Reports: add/edit: service, title, level, tick boxes for the columns of that level, shared yes/no; a "View as client" link; the report's own link shown for copying.
- Client users: add (name, email, company, first password, which reports: all shared or chosen), reset password (sets `must_change_password`), deactivate.
- Data sources: add/edit; Uploads: upload CSV → preview with errors → import; history list.
- Dashboard: counts, unassigned campaigns, last sync per source with errors, sources not updated for 2+ days flagged.

Tests (`backoffice/tests.py`): non-staff get 403 on every URL in `backoffice.urls` (loop over the
URL names); creating a company → service → report → client user through the forms; the rule preview
lists the campaigns that would move; the upload flow imports a sample CSV and shows its errors.

### ⬜ Task 6: Client portal

**Produces (`portal/auth.py`):** `login(request, user)`, `logout(request)`, `current_user(request) -> ClientUser | None`
(session key `portal_user`), decorator `client_required`, `reports_for(user) -> QuerySet[Report]`
(shared reports of the user's company, narrowed by `ReportAccess` when the user has any rows) and
`get_report_or_404(user, slug)`: the single way portal views load a report.

Pages: `/login/` (rate limit: 5 failures per 15 minutes per email + IP, then locked message),
`/logout/`, `/` dashboard (stat cards + services table, date-range buttons Today / 7 days / 30 days /
90 days / Custom), `/reports/<slug>/` (table, sortable by column, "Last updated" line),
`/reports/<slug>/download.csv`, `/profile/` (name, change password with the current one; forced when
`must_change_password`).

Tests (`portal/tests.py`): Review focus 1 and 2 as end-to-end tests, including the CSV download and
the dashboard headline; an inactive user cannot sign in; unshared report → 404; narrowed
`ReportAccess` hides the others and their services; a service with no open report is not listed;
lockout after 5 wrong passwords; forced password change; password change needs the current password;
signed-out access to any page redirects to `/login/`; no page contains "Register" or "Sign up".

### ⬜ Task 7: Google Ads script feed

`POST /ingest/google-ads/` on the admin host: `Authorization: Bearer <token>`; body
`{"account_id", "currency", "rows": [...], "placements": [...]}`; token checked against
`DataSource.token_hash` (constant time); 60 requests/hour per source; upserts through the same
`save` path as CSV (idempotent); updates `last_sync_at` / `last_error`; answers `{"ok": true, "rows": n}`
and never returns stored data. Data source page: "Create feed" shows the token once and a ready-to-paste
Google Ads script (`templates/backoffice/google_ads_script.js.txt`) that reads the last 7 days at ad
level plus placements with `AdsApp.search` (GAQL) and posts them hourly; works in a single account and,
with `AdsManagerApp`, in a manager account.

Tests: wrong/missing token → 401 with no detail; valid post creates rows and campaigns and applies
rules; same post twice → same totals; oversized body (> 5 MB) → 413; GET → 405; the script page shows
the site address and never shows a stored token again after creation.

### ⬜ Task 8: Meta Marketing API feed

`core/importers/meta_ads.py`: `fetch(source, day_from, day_to) -> Parsed` using the Graph API
`/{act_id}/insights` (level=ad, time_increment=1, fields campaign_id, campaign_name, adset_id,
adset_name, ad_id, ad_name, impressions, inline_link_clicks, spend, account_currency; a second call with
`breakdowns=publisher_platform,platform_position` for placements), following `paging.next`; the
system-user token is stored with `core.crypto` (Fernet key from `ANALYTICS_ENC_KEY`), never shown again.
`manage.py sync_meta [--days 3]` runs every `api` source; compose service `analytics-sync` runs it
hourly. Network calls go through one function so tests replace it.

Tests: a recorded insights response maps to the right rows and placements; paging followed; an API
error is stored in `last_error` and does not stop other sources; re-sync replaces the same days; the
token is not readable from the database as plain text.

### ⬜ Task 9: Docs and hand-over

`sites/analytics/README.md` (what it is, how to run, how each data source is connected, how to add a
client), `STATUS.md`, `02-status.md` (site table + change log), root `README.md` (tree, local address
table), `seed_demo_analytics` command (two companies, sample data) for trying it locally, run the whole
thing in local Docker and open both hosts.
