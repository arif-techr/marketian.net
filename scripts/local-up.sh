#!/usr/bin/env bash
# The whole server on your own computer (Docker Desktop), every site at a *.localhost address
# over plain http. Creates what is missing and leaves what exists alone, so it is safe to run again.
#
#   scripts/local-up.sh you@example.com   start everything; that Marketian account may use /admin/
#   scripts/local-up.sh                   start everything again (after a restart or a git pull)
#   scripts/local-up.sh down              stop; data stays in Docker volumes
#
# Never run this on the server: it writes local (http, *.localhost) settings.
set -euo pipefail
cd "$(dirname "$0")/.."

export COMPOSE_FILE=docker-compose.local.yml
export CADDYFILE=Caddyfile.local

if [ "${1:-}" = "down" ]; then
  docker compose --profile sms-django down
  exit 0
fi
admin_email="${1:-}"

docker info >/dev/null 2>&1 || { echo "Docker isn't running: start Docker Desktop first." >&2; exit 1; }
command -v openssl >/dev/null || { echo "openssl is needed (Git Bash has it)." >&2; exit 1; }
if [ -d /opt/sites ] && [ "$(pwd -P)" = "/opt/sites" ]; then
  echo "This is the server. Use scripts/deploy.sh here." >&2; exit 1
fi

secret() { openssl rand -hex 32; }

# set_kv <file> <KEY> <value>: replace the KEY= line, or add it.
set_kv() {
  KV_KEY="$2" KV_VALUE="$3" awk '
    BEGIN { key = ENVIRON["KV_KEY"]; value = ENVIRON["KV_VALUE"] }
    index($0, key "=") == 1 { print key "=" value; done = 1; next }
    { print }
    END { if (!done) print key "=" value }
  ' "$1" > "$1.tmp" && mv "$1.tmp" "$1"
}

get_kv() { grep -E "^$2=" "$1" | tail -n1 | cut -d= -f2- || true; }

# new_env <dir>: copy .env.example to .env. Returns 1 if .env already exists.
new_env() {
  [ -f "$1/.env" ] && return 1
  cp "$1/.env.example" "$1/.env"
  echo "==> Created $1/.env"
}

# A Django product on the shared database: <dir> <name>
product_env() {
  local env="$1/.env" host="$2.localhost"
  set_kv "$env" SECRET_KEY "$(secret)"
  set_kv "$env" ALLOWED_HOSTS "$host"
  set_kv "$env" CSRF_TRUSTED_ORIGINS "http://$host"
  set_kv "$env" SECURE_SSL_REDIRECT False
  set_kv "$env" SECURE_COOKIES False
  set_kv "$env" ACCOUNTS_URL http://accounts.localhost
}

echo "==> Settings (.env files)"
if new_env infra; then
  set_kv infra/.env POSTGRES_PASSWORD "$(secret)"
fi
if new_env sites/marketian; then
  product_env sites/marketian marketian
  set_kv sites/marketian/.env CANONICAL_HOST ""
  set_kv sites/marketian/.env POSTGRES_PASSWORD "$(secret)"
  set_kv sites/marketian/.env SITE_URL http://marketian.localhost
  set_kv sites/marketian/.env EMAIL_HOST ""          # emails are printed in the logs
fi
if new_env sites/accounts; then
  product_env sites/accounts accounts
  set_kv sites/accounts/.env PRODUCTS_DOMAIN localhost
  set_kv sites/accounts/.env EMAIL_HOST ""
fi
if new_env sites/metadata; then product_env sites/metadata metadata; fi
if new_env sites/links; then product_env sites/links links; fi
if new_env sites/tracking/web; then
  product_env sites/tracking/web tracking
  set_kv sites/tracking/web/.env TRACKING_ENC_KEYS "k1:$(openssl rand -base64 32)"
  set_kv sites/tracking/web/.env DOMAIN_VERIFY_MODE trust
fi
if new_env sites/analytics; then
  # One container, two addresses: the back office (admin.) and the client site (analytics.).
  env=sites/analytics/.env
  product_env sites/analytics analytics
  set_kv $env ALLOWED_HOSTS admin.localhost,analytics.localhost
  set_kv $env CSRF_TRUSTED_ORIGINS http://admin.localhost,http://analytics.localhost
  set_kv $env ADMIN_HOSTS admin.localhost
  set_kv $env PORTAL_HOSTS analytics.localhost
  set_kv $env ANALYTICS_ENC_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
fi
if new_env sites/wa; then
  env=sites/wa/.env
  set_kv $env DJANGO_SECRET_KEY "$(secret)"
  set_kv $env DJANGO_ALLOWED_HOSTS wa.localhost
  set_kv $env DJANGO_CSRF_TRUSTED_ORIGINS http://wa.localhost
  set_kv $env DJANGO_SECURE false
  set_kv $env PUBLIC_BASE_URL http://wa.localhost
  set_kv $env ACCOUNTS_URL http://accounts.localhost
  set_kv $env ADMIN_PASSWORD "$(openssl rand -hex 12)"
  set_kv $env POSTGRES_PASSWORD "$(secret)"
  set_kv $env GATEWAY_API_KEY "$(secret)"
  set_kv $env EVOLUTION_API_KEY "$(secret)"
fi
if new_env sites/sms; then
  env=sites/sms/.env
  set_kv $env APP_URL http://sms.localhost
  for key in AUTH_SECRET API_KEY_PEPPER SETTINGS_ENCRYPTION_KEY FRONTEND_PROXY_SECRET CRON_SECRET \
             DB_PASSWORD DB_ROOT_PASSWORD SECRET_KEY POSTGRES_PASSWORD; do
    set_kv $env $key "$(secret)"
  done
  set_kv $env APP_KEY "base64:$(openssl rand -base64 32)"
  set_kv $env ALLOWED_HOSTS sms.localhost,sms-api
  set_kv $env CSRF_TRUSTED_ORIGINS http://sms.localhost
  set_kv $env ACCOUNTS_URL http://accounts.localhost
fi
# The SMS API can't reach *.localhost names from its container; it goes through the proxy.
[ -n "$(get_kv sites/sms/.env ACCOUNTS_INTERNAL_URL)" ] || set_kv sites/sms/.env ACCOUNTS_INTERNAL_URL http://proxy
# Live clicks: Analytics reads click numbers from Links with a key both sites share.
live_key=$(get_kv sites/links/.env INTERNAL_API_KEY)
[ -n "$live_key" ] || live_key=$(secret)
set_kv sites/links/.env INTERNAL_API_KEY "$live_key"
set_kv sites/analytics/.env LINKS_INTERNAL_KEY "$live_key"
set_kv sites/analytics/.env LINKS_HOST links.localhost
set_kv sites/analytics/.env LINKS_PUBLIC_URL http://links.localhost

if [ -n "$admin_email" ]; then
  for env in sites/marketian/.env sites/metadata/.env sites/links/.env sites/tracking/web/.env sites/analytics/.env; do
    set_kv "$env" ADMIN_EMAILS "$admin_email"
  done
fi

echo "==> Databases on the shared PostgreSQL"
for pair in accounts:sites/accounts metadata:sites/metadata links:sites/links tracking:sites/tracking/web analytics:sites/analytics; do
  name="${pair%%:*}" env="${pair#*:}/.env"
  [ "$(get_kv "$env" POSTGRES_PASSWORD)" = "change-me" ] || continue
  password=$(bash scripts/create-db.sh "$name" | grep '^POSTGRES_PASSWORD=' | cut -d= -f2-)
  [ -n "$password" ] || { echo "Could not create the $name database." >&2; exit 1; }
  set_kv "$env" POSTGRES_PASSWORD "$password"
  echo "    $name"
done

echo "==> Marketian account (accounts.localhost)"
docker compose up -d --build postgres accounts
for attempt in $(seq 1 30); do
  docker compose exec -T accounts python manage.py check >/dev/null 2>&1 && break
  sleep 2
done
# "admin" is the back office of sites/analytics: staff sign in at http://admin.localhost.
for pair in marketian:sites/marketian metadata:sites/metadata links:sites/links wa:sites/wa tracking:sites/tracking/web sms:sites/sms admin:sites/analytics; do
  name="${pair%%:*}" env="${pair#*:}/.env"
  [ -z "$(get_kv "$env" MARKETIAN_CLIENT_ID)" ] || continue
  out=$(docker compose exec -T accounts python manage.py register_product "$name" "http://$name.localhost" 2>/dev/null \
     || docker compose exec -T accounts python manage.py register_product "$name" "http://$name.localhost" --reset-secret)
  set_kv "$env" MARKETIAN_CLIENT_ID "$(echo "$out" | grep '^MARKETIAN_CLIENT_ID=' | cut -d= -f2- | tr -d '\r')"
  set_kv "$env" MARKETIAN_CLIENT_SECRET "$(echo "$out" | grep '^MARKETIAN_CLIENT_SECRET=' | cut -d= -f2- | tr -d '\r')"
  echo "    $name can sign people in"
done

echo "==> Building and starting everything (the first time takes several minutes)"
if ! docker compose up -d --build --remove-orphans; then
  # Right after a long build a slow start can miss its health check: once more, without building.
  echo "==> Some services were slow to start: trying once more"
  docker compose up -d --remove-orphans
fi
# Restart, not reload: an edited Caddyfile is a new file, which a running container does not see.
docker compose restart proxy >/dev/null
docker compose ps

cat <<MSG

Open in your browser:
  http://marketian.localhost   portfolio          http://links.localhost      short links
  http://accounts.localhost    Marketian account  http://wa.localhost         WhatsApp broadcaster
  http://metadata.localhost    Metadata           http://tracking.localhost   Tracking
  http://sms.localhost         Marketian SMS      http://admin.localhost      Marketian Admin (back office)
  http://analytics.localhost   Marketian Analytics (client reports)

WA admin password:  grep ADMIN_PASSWORD sites/wa/.env
Stop everything:    bash scripts/local-up.sh down
MSG
