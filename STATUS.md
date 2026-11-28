# Where we left off (27 Nov 2026)

Full status, open issues and history: [Project Planning/02-status.md](Project%20Planning/02-status.md).
Plans: Tracking [05–07](Project%20Planning/07-tracking-build-queue.md), Marketian SMS [08](Project%20Planning/08-sms-plan.md).

## Live

Six sites of this repo run on the Hostinger VPS (`201.18.200.226`, repo at `/opt/sites`), all with Let's Encrypt
HTTPS: marketian.net (+ marketain.net), accounts., metadata., links., wa.marketian.net, and since 28 Nov
**admin.marketian.net + analytics.marketian.net** (one container, `sites/analytics`). DNS is at Namecheap.
Portfolio, accounts, metadata and WA still run the code of 18 Nov (`b833273`); Links and Analytics were rebuilt on
28 Nov (`65e504b`).

**Updating the live sites:** push to `main`, then on the server `cd /opt/sites && bash scripts/deploy.sh`
(or `deploy.sh <service>`). Never start the proxy with `CADDYFILE=` set there, and never run
`scripts/first-deploy.sh` on it (both are explained in 02-status, "Deployment").
SSH from the PC that has the key: `ssh -i ~/.ssh/marketian_vps root@201.18.200.226`. On another PC,
make a new key and add it in hPanel → VPS → SSH keys (keys are per PC; never copy the private key around).

## Also on this server, outside this repo (found 28 Nov)

Two other projects run on the same VPS and use this repo's proxy (they join the `web-proxy` network):

- **ainiloy.com** was here (`/opt/portfolio`) until 28 Nov, when it moved to another host; its proxy block is gone.
- **sms.marketian.net is live** from `/opt/mzsms` (Compose project `smsflow`, the hivesms-lab code), not from
  `sites/sms` in this repo. Its admin: `https://sms.marketian.net/admin`.

Their deploy scripts write their blocks into `/opt/sites/proxy/Caddyfile` on the server. Those blocks are now in
this repo's `proxy/Caddyfile` too. Rules that follow from this:

- Reload the proxy only with `scripts/reload-proxy.sh` (`deploy.sh` does). The old way reloaded the file inside
  the container, which is stale there and would have taken ainiloy.com and sms.marketian.net offline.
- If `git pull` on the server refuses because `proxy/Caddyfile` changed there, copy the server's blocks into the
  repo first. Never `git checkout` that file on the server unchecked.

## Continue on another PC

```bash
git clone https://github.com/arif-techr/marketian.net.git
cd marketian.net
```

| To work on | Set up once |
|---|---|
| marketian, accounts, metadata, links, tracking/web | `python -m venv .venv` in the repo root, then `pip install -r sites/<site>/requirements.txt` (on Python 3.15 leave out psycopg; tests use SQLite) |
| sms/api | Python **3.12**: see [sites/sms/api/README.md](sites/sms/api/README.md) |
| wa | Python 3.12 in `sites/wa/backend/.venv`: see [sites/wa/README.md](sites/wa/README.md) |
| Whole server locally | Docker Desktop, then `bash scripts/local-up.sh you@example.com` (creates every `.env`, the databases and the sign-in registrations, starts all 7 sites). Open `http://<site>.localhost`. See README "Run everything on your computer" |

`.env` files are never in git: each PC (and the server) keeps its own.

## Everything in Docker on a PC (27 Nov)

`scripts\local-up.cmd you@example.com` (Command Prompt) or `bash scripts/local-up.sh you@example.com`
(Git Bash) starts all 7 sites at `http://<site>.localhost`, Tracking and SMS included. SMS runs on the
Laravel API + MariaDB for now; the Django API starts with `--profile sms-django`.
Seen running on the main PC on 27 Nov: all 7 sites answer and every product reaches the Marketian
account. Not yet clicked through by hand: signing up and signing in to each product.

`sites/sms` was synced with hivesms-lab `mz-sms-vps` and renamed to **Marketian SMS** in the panel.

**SMS sign-in (27 Nov):** people can register an SMS email and password, or use "Continue with
Marketian account"; both reach the same SMS account (matched on the verified email). Works in local
Docker. Details: `sites/sms/README.md`, "Sign-in".

**Portfolio home (27 Nov, not deployed):** shows the tools except WhatsApp, and Marketian SMS is added as
"Coming soon". Which tools appear there: admin → Tools → "Show on home". Deploying the portfolio also
brings the admin sign-in change, so do the steps below first.

**Portfolio content (27 Nov, not on live yet):** the real profile, services, projects, skills and experience
come from ainiloy.com. After deploying the portfolio, load them on the server with
`docker compose exec marketian python manage.py load_content --replace` (replaces the services, projects,
skills, experience and profile text there, removes the demo testimonials; tools, photo and messages stay).
To refresh from ainiloy.com later: `python sites/marketian/tools/pull_ainiloy.py`, commit, deploy, load again.

## Before the next deploy (admin pages now use the Marketian account)

The admin pages (`/admin/`) of the portfolio, metadata and links no longer have a password form. Do this on
the server **before** `deploy.sh`, or nobody can open them until you do:

```bash
cd /opt/sites
docker compose exec accounts python manage.py register_product marketian https://marketian.net
nano sites/marketian/.env   # paste MARKETIAN_CLIENT_ID / MARKETIAN_CLIENT_SECRET, add ACCOUNTS_URL=https://accounts.marketian.net
nano sites/marketian/.env   # ADMIN_EMAILS=<your Marketian account email>
nano sites/metadata/.env    # ADMIN_EMAILS=<same>
nano sites/links/.env       # ADMIN_EMAILS=<same>
bash scripts/deploy.sh
```

## Claude skills (18 Nov)

Project skills in `.claude/skills/` load in Claude Code on any PC with this repo: `marketian-new-product`,
`marketian-signin`, `marketian-deploy`, `marketian-database`, `marketian-sms-port`,
`marketian-security-review`, `marketian-docs-and-commits`. Workflow, pre-deploy check and debugging
skills come from the claude.ai organisation.

## Claude Code and Codex (27 Nov)

Both read the same project rules: `CLAUDE.md` (Claude Code) and `AGENTS.md` (Codex), which also point
Codex at the project skills in `.claude/skills/`. On each PC, once:

```bash
uv tool install graphifyy          # the code map tool
graphify install --platform claude && graphify claude install
graphify install --platform codex  && graphify codex install
graphify update .                  # build the map (graphify-out/, not in git)
```

Superpowers (planning, test-first, debugging skills): in Claude Code it comes with the claude.ai
account; in the Codex app, Plugins → Coding → Superpowers → `+`.

## Sign-up fix (18 Nov, not deployed)

Visitors couldn't create a Marketian account: accounts required clicking an email link, and email
doesn't send yet. Now `EMAIL_VERIFICATION=optional` (the default), and a failing mail server is logged
instead of breaking sign-up. Admin pages only accept a **verified** email (`email_verified` claim), so
nobody can become admin by signing up with your address. Deploy: `bash scripts/deploy.sh accounts`.
Before using the admin pages: your own email must be verified on accounts. Until email sends, tick
"Verified" for it at https://accounts.marketian.net/admin/ → Email addresses. When email works, set
`EMAIL_VERIFICATION=mandatory` in `sites/accounts/.env`.

## Databases and sign-in (rule, 17 Nov)

- Own PostgreSQL server: **portfolio, WA, SMS**. Everyone else: own database on the shared server.
- One Marketian account for everything, admin pages included (`ADMIN_EMAILS` per site). WA also keeps
  its username/password sign-in for team members and its admin.

## Marketian Analytics and Admin (live since 28 Nov)

New site `sites/analytics`, one Django project answering two addresses: `admin.` (back office, Marketian
account + `ADMIN_EMAILS`) and `analytics.` (clients, logins the owner creates; no sign-up). Design:
`Project Planning/09-analytics-design.md`; build plan and progress: `10-analytics-build-queue.md`.

- **Done (tasks 1-7):** companies, services, data sources, CSV upload (Google Ads and Meta exports), campaigns
  with the three ways of assigning (by ad account / naming rule / by hand), reports with chosen columns,
  client users; the client portal (login, dashboard, report pages, CSV download, profile); the Google Ads
  feed (Data sources → Automatic updates: makes a key and the script to paste into Google Ads, which posts
  the last 7 days hourly to `/ingest/google-ads/`); a **Content** column for ad-level reports (the ad's
  headlines and descriptions, from an ad-level CSV or the script). 357 tests.
- **The Google Ads feed needs the live server:** Google runs the script on its own servers, which can't reach
  `admin.localhost`. It has only been tried with the script run against stand-ins and its post sent to the
  local site, never in a real Google Ads account.
- **Live clicks (live since 28 Nov):** a client's `/live/` page shows the clicks on the short links
  (links.marketian.net) used in their ads, refreshed every 5 seconds; set up in Admin → Live links. Google's own
  numbers can't be real time (they are 1-3 hours behind at Google), so this is the real-time part. To switch it
  on on the server: `bash scripts/enable-live-clicks.sh <your Marketian account email>` (rebuilds Links and
  Analytics, gives both the same key).
- **Not built yet (tasks 8-9):** the Meta Marketing API feed, the site README.
- **Try it on a PC:** `scripts/local-up.sh you@example.com`, then
  `docker compose -f docker-compose.local.yml exec analytics python manage.py seed_demo_analytics`
  (prints two client logins) → http://admin.localhost and http://analytics.localhost.
- **Live (28 Nov, `676c815`):** `scripts/go-live-analytics.sh arif.techr@gmail.com` was run on the server
  (settings, database `analytics`, product `admin` registered, container, proxy reloaded without a restart).
  That email was marked verified on the live accounts site by hand, with the owner's say-so (email does not
  send there yet). The live Admin is empty: no companies or data sources. Update it later with
  `bash scripts/deploy.sh analytics`.
- **Next, by the owner:** sign in at https://admin.marketian.net, add the Google Ads data source, make the key
  and script, paste it in Google Ads and press Preview. That is the first real run of the script.

## Being built

- **Marketian SMS** (`sites/sms`, not live): Next.js panel + a new Django API on PostgreSQL with Marketian
  sign-in, replacing the Laravel reference. Done: S0 (source, 254-endpoint contract) and S1.1–S1.2
  (Django foundation, 45 tables). **Next: S1.3** sessions + Marketian sign-in, then S1.4 organisations and roles.
- **Tracking** (`sites/tracking`, not live): dashboard back end W1–W10 done. Next: W11–W17 dashboard pages.

## Open (needs you)

- **Email:** every tool sends from `support@marketian.net` (Namecheap mailbox, server `mail.marketian.net`).
  Not sending yet: run `bash scripts/setup-mail.sh you@gmail.com` on the server (and on a PC:
  `scripts\setup-mail.cmd you@gmail.com`). It asks for the mailbox password, checks it, writes the settings
  for the portfolio, accounts and SMS, and sends a test email from each. Afterwards set
  `EMAIL_VERIFICATION=mandatory` in `sites/accounts/.env`.
- Link a WhatsApp number at wa.marketian.net (admin password: `grep ADMIN_PASSWORD /opt/sites/sites/wa/.env`).
- Portfolio on the live site: run `load_content --replace` after the deploy (above), then add your photo and
  CV in https://marketian.net/admin/ → Site profile (ainiloy.com has no portrait to copy).
- Nightly backups aren't scheduled yet (`crontab`, see README "Backups").
- Metadata: decide what the product does.
