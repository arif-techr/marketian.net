#!/usr/bin/env bash
# One time, on the server: put Marketian Admin (admin.marketian.net) and Marketian Analytics
# (analytics.marketian.net) online. Both are the one container of sites/analytics.
#
#   cd /opt/sites && git pull --ff-only && bash scripts/go-live-analytics.sh you@example.com
#
# The email is the Marketian account that may use the Admin (ADMIN_EMAILS).
#
# What it does, in this order, stopping at the first thing that goes wrong:
#   1. writes sites/analytics/.env (new secrets; an existing file is kept and only completed)
#   2. creates the "analytics" database on the shared PostgreSQL
#   3. registers "admin" with the Marketian account (staff sign-in)
#   4. builds and starts the analytics container, and waits until it answers
#   5. checks the new Caddyfile, then makes the proxy use it
#   6. asks both addresses for their health page over HTTPS
# No other site is rebuilt or restarted. If the proxy has to be restarted to see the new
# Caddyfile, every site is unreachable for a few seconds. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "STOPPED: $*" >&2; exit 1; }

email="${1:-}"
[[ "$email" =~ ^[^@[:space:],]+@[^@[:space:],]+\.[^@[:space:],]+$ ]] || die "usage: scripts/go-live-analytics.sh <your Marketian account email>"
email=$(echo "$email" | tr '[:upper:]' '[:lower:]')

[ -z "${CADDYFILE:-}" ] || die "CADDYFILE is set in this shell. On the server it must not be (unset CADDYFILE)."
grep -Eq '^[[:space:]]*-[[:space:]]*sites/analytics/docker-compose.yml' docker-compose.yml \
  || die "sites/analytics is not in docker-compose.yml. Run 'git pull --ff-only' first."
grep -Eq '^admin\.marketian\.net, analytics\.marketian\.net \{' proxy/Caddyfile \
  || die "admin.marketian.net is not switched on in proxy/Caddyfile. Run 'git pull --ff-only' first."
docker info >/dev/null 2>&1 || die "Docker isn't running."

env=sites/analytics/.env

get_kv() { grep -E "^$2=" "$1" | tail -1 | cut -d= -f2-; }
# set_kv <file> <KEY> <value>: replace the KEY= line, or add it.
set_kv() {
  KV_KEY="$2" KV_VALUE="$3" awk '
    BEGIN { key = ENVIRON["KV_KEY"]; value = ENVIRON["KV_VALUE"] }
    index($0, key "=") == 1 { print key "=" value; done = 1; next }
    { print }
    END { if (!done) print key "=" value }
  ' "$1" > "$1.tmp" && cat "$1.tmp" > "$1" && rm -f "$1.tmp"
}
unset_or() { case "$(get_kv "$env" "$1")" in ""|change-me) return 0 ;; *) return 1 ;; esac; }

echo "==> 1. Settings ($env)"
# Before any docker compose command: the compose file can't even be read without this file.
if [ ! -f "$env" ]; then
  (umask 077 && cp sites/analytics/.env.example "$env")
  echo "    created"
fi
chmod 600 "$env"
unset_or SECRET_KEY && set_kv "$env" SECRET_KEY "$(openssl rand -hex 32)"
unset_or ANALYTICS_ENC_KEY && set_kv "$env" ANALYTICS_ENC_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
set_kv "$env" DEBUG False
set_kv "$env" ADMIN_EMAILS "$email"
echo "    the Admin opens for: $email"

docker compose ps --status running --services | grep -qx accounts || die "The accounts site isn't running. Nothing else was changed."

echo "==> 2. Database"
if unset_or POSTGRES_PASSWORD; then
  made=$(bash scripts/create-db.sh analytics)
  password=$(echo "$made" | grep -E '^POSTGRES_PASSWORD=' | cut -d= -f2-)
  [ -n "$password" ] || die "create-db.sh gave no password."
  set_kv "$env" POSTGRES_DB analytics
  set_kv "$env" POSTGRES_USER analytics
  set_kv "$env" POSTGRES_PASSWORD "$password"
  echo "    database \"analytics\" is ready"
else
  echo "    already set up"
fi

echo "==> 3. Staff sign-in with the Marketian account"
if unset_or MARKETIAN_CLIENT_ID || unset_or MARKETIAN_CLIENT_SECRET; then
  made=$(docker compose exec -T accounts python manage.py register_product admin https://admin.marketian.net)
  id=$(echo "$made" | grep -E '^MARKETIAN_CLIENT_ID=' | cut -d= -f2-)
  secret=$(echo "$made" | grep -E '^MARKETIAN_CLIENT_SECRET=' | cut -d= -f2-)
  [ -n "$id" ] && [ -n "$secret" ] || die "register_product gave no client id and secret."
  set_kv "$env" MARKETIAN_CLIENT_ID "$id"
  set_kv "$env" MARKETIAN_CLIENT_SECRET "$secret"
  echo "    registered"
else
  echo "    already registered"
fi
# The Admin only lets in an email the Marketian account has verified. Say so now, not at the sign-in page.
state=$(ADMIN_EMAIL="$email" docker compose exec -T -e ADMIN_EMAIL accounts python manage.py shell -c '
import os
from allauth.account.models import EmailAddress
found = EmailAddress.objects.filter(email__iexact=os.environ["ADMIN_EMAIL"], primary=True).first()
print("STATE=" + ("missing" if found is None else "verified" if found.verified else "unverified"))' 2>/dev/null | grep -E '^STATE=' | cut -d= -f2 || true)
case "$state" in
  verified) echo "    $email is a verified Marketian account" ;;
  unverified) echo "    NOTE: $email is not verified on accounts.marketian.net yet. The Admin refuses it until it is." ;;
  *) echo "    NOTE: there is no Marketian account for $email yet. Create it at https://accounts.marketian.net first." ;;
esac

echo "==> 4. Building and starting analytics"
docker compose up -d --build analytics
for attempt in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q analytics)" 2>/dev/null)" = "healthy" ] && break
  sleep 3
done
[ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q analytics)" 2>/dev/null)" = "healthy" ] \
  || die "analytics did not become healthy (docker compose logs --tail 50 analytics). The proxy was not touched."

echo "==> 5. Proxy"
docker run --rm -v "$PWD/proxy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1 \
  || die "proxy/Caddyfile has a mistake in it. The proxy was not touched; analytics runs but has no address yet."
if docker compose exec -T proxy grep -q '^admin\.marketian\.net' /etc/caddy/Caddyfile 2>/dev/null; then
  docker compose exec -T proxy caddy reload --config /etc/caddy/Caddyfile
  echo "    reloaded (no interruption)"
else
  # git pull replaced the file, and the running proxy still holds the old one.
  echo "    restarting the proxy: every site is unreachable for a few seconds"
  docker compose restart proxy
fi

echo "==> 6. Checking the two addresses"
failed=0
for host in admin.marketian.net analytics.marketian.net; do
  ok=0
  for attempt in $(seq 1 20); do  # the first request also fetches the certificate
    if curl -fsS -m 10 "https://$host/healthz" >/dev/null 2>&1; then ok=1; break; fi
    sleep 5
  done
  if [ "$ok" = 1 ]; then echo "    https://$host answers"; else echo "    https://$host does NOT answer yet"; failed=1; fi
done

echo
docker compose ps analytics proxy
if [ "$failed" = 0 ]; then
  echo "Done. Sign in at https://admin.marketian.net with the Marketian account $email."
else
  echo "The container runs, but an address did not answer. Check DNS for the two names and: docker compose logs --tail 50 proxy" >&2
  exit 1
fi
