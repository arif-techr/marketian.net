# Marketian SMS (sms.marketian.net)

Bulk SMS for Bangladesh: campaigns (including dynamic per-recipient SMS), contacts and groups,
templates, sender-ID approval, a Bangla-aware composer with live segment and cost preview,
a prepaid wallet with VAT invoices, a REST API with scoped keys and signed webhooks, and an
operator admin console. Sends through the Automas gateway.

**Status: being rebuilt, not live.** This site isn't in the root `docker-compose.yml` yet, so
`scripts/deploy.sh` doesn't start it. On your own computer it runs at http://sms.localhost
(`bash scripts/local-up.sh`, see "In Docker" below). Plan and task list: [Project Planning/08-sms-plan.md](../../Project%20Planning/08-sms-plan.md).

## Layout

```
sites/sms/
├── web/        Next.js panel (from hivesms-lab / "SMSFlow BD"). Stays; gets the Marketian brand
│               and Marketian sign-in, and talks to the API below over /api/v1
├── api/        Django + DRF backend: being built (45 tables, envelope, health so far; see api/README.md).
│               Answers the same /api/v1 contract as laravel/, listed in api/docs/contract.md
├── laravel/    The original Laravel API: the reference for api/ (its tests are the acceptance
│               tests). Removed once api/ passes them
├── docs/       The original product, architecture, design system and API reference docs
└── docker/     hivesms-lab's own one-server deploy (vps-deploy.sh, compose, Caddyfile): reference
                only; our server runs SMS through the root compose and shared proxy instead
```

## Where it's going

| | Now (laravel/) | Target |
|---|---|---|
| Backend | Laravel 12, PHP 8.3 | Django + DRF, Celery |
| Database | MariaDB | PostgreSQL in its own container (`sms-db`) |
| Sign-in | Own email/password, Google | Marketian account (OpenID Connect) |
| Name | SMSFlow BD / MZ SMS | Marketian SMS (done in the panel and Laravel config) |
| Served by | its own Caddy | the shared proxy: `sms.marketian.net → sms-web:3000` |

The original docs in `docs/` describe the current Laravel/MariaDB version; the API reference
(`docs/11-laravel-api-reference.md`) is the contract the Django API must keep.

## In Docker

[docker-compose.yml](docker-compose.yml) and one `.env` (from [.env.example](.env.example)) run it all:

| Service | What | Starts |
|---|---|---|
| `sms-web` | Next.js panel; the proxy sends sms.marketian.net here | always |
| `sms-laravel`, `sms-laravel-scheduler`, `sms-laravel-setup`, `sms-mariadb` | the original API, its queue and its database | always (until Django replaces it) |
| `sms-api`, `sms-worker`, `sms-db`, `sms-redis` | the Django API, Celery, PostgreSQL 17, Redis | only with `--profile sms-django` |

The panel calls `SMS_API_URL` (empty = Laravel). When the Django API answers the whole contract, set
`SMS_API_URL=http://sms-api:8000/api/v1`, drop the profile and delete the four Laravel services.

## Syncing from hivesms-lab

The source comes from the `mz-sms-vps` branch of github.com/ftayebee/hivesms-lab (last synced
2026-11-27, commit e566f96). Repo root (Next.js) → `web/`, `backend/` → `laravel/`, `docs/` → `docs/`,
`docker/` + `docker-compose.yml` + `.env.docker.example` → `docker/`. Its editor/agent folders
(`.agents`, `.claude`, `.windsurf`, `.github`) are left out. After a sync, add any new Laravel routes to
`api/docs/contract.json` and `contract.md`.

A sync brings back the upstream name. Put ours back afterwards: replace "MZ SMS" with "Marketian SMS"
in `web/src` and `laravel/config/smsflow.php`, and the "MZ" monogram with "M" in
`web/src/components/shared/logo.tsx`, `web/src/app/icon.svg` and `web/src/app/opengraph-image.tsx`.
The `X-SMSFlow-*` header names stay: customers' servers and the API depend on them.
