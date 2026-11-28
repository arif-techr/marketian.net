# Analytics: portfolios, campaign-name format and the plugin feed: design (28 Nov 2026)

Status: **draft, waiting for the owner's approval.** Nothing is built. Builds on
[09-analytics-design.md](09-analytics-design.md) (live since 28 Nov) and keeps all its rules.

## Why

The owner's clients are groups with several business units. Super Star Group (SSG) has Lighting,
ROOTS and others, each with its own manager, its own purchase orders and its own budget. Today
Analytics knows only "company", so the Lighting manager would see ROOTS' campaigns too, and the PO,
budget and target live only in people's heads. The marketers already put all of it in the
campaign name. The site should read it from there.

## What the owner asked for

1. Under a company, several **portfolios** (sister companies).
2. Campaign names in one format, split by the site when data arrives:

   `SSG|Lighting|nov'25|4200007460|2,00,000|72,80,000`
   = company | portfolio | period | PO number | budget | expected result

3. Reports assigned from dropdowns built from those parts.
4. A manager sees only their own portfolio(s): Lighting's manager never sees ROOTS.
5. One company has several ad accounts; every row stays marked with its ad account.
6. A **plugin** option under data sources, so a browser plugin can send data to the feed.
7. Data is stored; a new fetch updates it; when a fetch fails the last data stays, with its time.

Confirmed by the owner: a name that doesn't fit goes to Unassigned and no client sees it; capitals
and spaces around `|` don't matter; several campaigns may share a PO and their numbers add up; a
renamed campaign follows its new name from then on.

## Goals, non-goals, anti-goals

- **Goals:** items 1-7 above; budget and target progress per PO; nothing to set up per campaign.
- **Non-goals:** invoices and PO documents (a later piece; this only stores the PO number);
  writing the browser plugin itself; changing how numbers are fetched from Google or Meta.
- **Anti-goals:** a manager seeing another portfolio's rows, totals, PO numbers or budgets, in a
  page, a download, the dashboard or a dropdown; a budget counted twice because two campaigns
  share a PO; a mistyped name silently landing in the wrong portfolio.

## Approaches

- **A. Portfolio as a real level, names parsed on arrival (picked by the owner).** Period, PO,
  budget and target are stored with the campaign; access is enforced by portfolio on the server.
- B. Portfolios as services, name only used to pick the service. Less work, but no filters, no
  budget tracking and nothing for invoices to build on.
- C. Parse names when a page is drawn. No schema change, but filtering and access control over
  text on every view: slow, and the easiest way to leak a portfolio.

## Design

### Data

- `Company.code`: the short name used in campaign names (`SSG`). Unique without regard to case.
  Defaults to the company name.
- `Portfolio`: company, name, `code` (as written in campaign names, default the name), `aliases`
  (other spellings, one per line), `target_metric` (what "expected result" counts: impressions
  (default), clicks, conversions or cost), is_active. Unique per company on code, any case.
- `Campaign` gains: `portfolio` (null), `period` (first day of the month, null), `po_number`,
  `budget`, `expected` (decimals, null), `format_problem` (why the name could not be read, empty
  when it could or when the name has no `|`).
- `ClientUser.portfolios` (many): empty means the whole company; otherwise only those portfolios.
- `Report.portfolio` (null = the whole company's campaigns of that service).

### Reading a name (`core/naming.py`)

Split on `|`, trim each part. Exactly the first six parts are used; more parts are ignored, fewer
is a problem. Company and portfolio are matched on code or alias, any case, inner spaces
collapsed. Period: `nov'25`, `Nov 25`, `nov-2025`, `November 2025`, `2025-11`, `11/2025`. Numbers:
commas and spaces removed (so the lakh grouping `2,00,000` is 200000), decimals allowed, must be
zero or more. Any part that can't be read gives one plain sentence in `format_problem` and the
campaign stays Unassigned.

### Which service a campaign gets

Reports hang on a service (Google Ads, Meta Ads...). A campaign whose name was read is given its
company's service for its platform (Google source → the company's Google Ads service, Meta → Meta
Ads). If the company has no such service yet, one is created. Order of who decides, strongest
first: by hand, **name format**, naming rule, ad account.

### Reports

- New columns: Portfolio, Period, PO number, Ad account, Budget, Spent of budget (%), Expected,
  Reached of expected (%).
- New report level **PO**: one row per PO number, with its portfolio and period, the summed
  numbers of all its campaigns, and budget and expected counted **once per PO** (the largest
  value among its campaigns, which should all carry the same).
- At campaign level budget and expected are shown per campaign and left out of the totals row.
- Filters on a report page, as dropdowns filled only from what that user may see: portfolio,
  period, PO number.
- A report with a portfolio shows only that portfolio's campaigns.

### Who sees what

A client user with portfolios sees: reports of those portfolios; and company-wide reports
(no portfolio) **narrowed to their portfolios**, so one "SSG Google Ads" report serves every
manager with their own rows. Dashboard numbers, dropdowns, downloads and live links follow the
same narrowing (a live link gets an optional portfolio too). Enforced in one place
(`portal.auth`), with tests like the company-isolation ones.

### Admin

Company page: Portfolios (add, rename, aliases, target metric). Campaigns list: columns and
filters for portfolio, period, PO; a "Names that could not be read" filter showing each problem.
Client user form: tick portfolios. Report form: optional portfolio; the new columns and level.

### The plugin feed

Data sources get a fourth way in: **Browser plugin**, for Google Ads and Meta Ads. It uses the
feed that exists: the same address format and JSON as the Google Ads script
(`POST /ingest/google-ads/` becomes one of two names for a shared `POST /ingest/feed/`), opened
with a key shown once. The source's page shows the address, the key, and the JSON a sender must
post, with an example. Same limits: whole days, 60 posts an hour, 5 MB, the key only works for
its own ad account id. The site does not ship or endorse a scraper; the owner was told twice
that reading figures off Google's pages breaks Google's terms and risks the account.

### Updates and failures

Unchanged from 09: each post or upload replaces the days it carries; a failed or refused post
changes nothing, is recorded on the data source, and clients keep the last numbers with
"Last updated …". The Admin dashboard already flags a source that failed or went quiet.

## Calls made by the builder (not yet confirmed by the owner)

1. "Expected result" is counted in impressions unless the portfolio says otherwise. **Reach is
   not offered**: no source sends reach today.
2. Budget and expected are per PO, counted once, as above.
3. Company-wide reports are narrowed per manager rather than hidden from them.
4. A name with no `|` at all is not a "problem": it is an ordinary campaign for the older rules.
5. Existing campaigns are re-read once when this ships.

6. A name that has `|` but can't be read is **not rescued** by a naming rule or an ad-account
   rule: it stays Unassigned until the name is fixed or the owner assigns it by hand. A by-hand
   assignment still wins; the campaign then has no portfolio unless its name names a portfolio of
   the company it was given to.
7. The one-time re-read of existing campaigns is shown first (which campaigns would move or
   become Unassigned) and applied only when the owner confirms.
8. A PO is identified by **portfolio + PO number**. The same number under two portfolios is two
   POs, so one manager never sees another portfolio's budget. If its campaigns disagree on the
   period, the PO row shows the earliest.
9. "Spent of budget" and "Reached of expected" are measured over the **PO's whole life**, not
   the chosen dates (a 30-day view must not make a PO look under-delivered). The other numbers in
   the row follow the chosen dates; the column headings say which is which. The download matches.
10. When a company has several services of the platform's kind, a read campaign goes to the
    oldest active one; when it has none that is active, a new one is created.

## Left to the builder

Field lengths, URL names, exact wording, how the dropdowns are drawn, test layout.

## Open question for the owner

1. What "expected result" is measured in for each portfolio (impressions, clicks, conversions or
   cost). It is a setting, so the build does not wait for it.
2. **(Changes the build)** Each month: a new campaign with the new name, or the same campaign
   renamed (`nov'25` → `dec'25`)? If renamed, period and PO must be stored per day, not per
   campaign, or November's spend moves to December's PO.
3. **(Changes the build)** Can one PO cover both Google and Meta campaigns? And in which
   currency is the budget written when the ad account bills in another one?
