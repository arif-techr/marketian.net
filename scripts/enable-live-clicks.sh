#!/usr/bin/env bash
# One time, on the server: switch on live clicks. Marketian Analytics then shows a client the
# clicks on the short links (links.marketian.net) used in their ads, as they happen.
#
#   cd /opt/sites && git pull --ff-only && bash scripts/enable-live-clicks.sh you@example.com
#
# The email is the Marketian account whose short links may be shown to clients. It is also put in
# the Links site's ADMIN_EMAILS when that is still empty (its admin pages sign in with the
# Marketian account since November 2026).
#
# What it does: gives Links and Analytics the same new key, rebuilds and restarts those two
# containers (a few seconds each; short links keep working except during the Links restart),
# reloads the proxy, then checks that Analytics can ask Links and that nobody outside can.
# Safe to run again: an existing key is kept.
set -euo pipefail
cd "$(dirname "$0")/.."

die() { echo "STOPPED: $*" >&2; exit 1; }

email="${1:-}"
[[ "$email" =~ ^[^@[:space:],]+@[^@[:space:],]+\.[^@[:space:],]+$ ]] || die "usage: scripts/enable-live-clicks.sh <your Marketian account email>"
email=$(echo "$email" | tr '[:upper:]' '[:lower:]')
[ -z "${CADDYFILE:-}" ] || die "CADDYFILE is set in this shell. On the server it must not be (unset CADDYFILE)."
for env in sites/links/.env sites/analytics/.env; do
  [ -f "$env" ] || die "$env is missing. Analytics first: scripts/go-live-analytics.sh"
done
[ -f sites/links/shortener/internal.py ] || die "This code is too old. Run 'git pull --ff-only' first."

get_kv() { grep -E "^$2=" "$1" | tail -1 | cut -d= -f2- || true; }
set_kv() {
  KV_KEY="$2" KV_VALUE="$3" awk '
    BEGIN { key = ENVIRON["KV_KEY"]; value = ENVIRON["KV_VALUE"] }
    index($0, key "=") == 1 { print key "=" value; done = 1; next }
    { print }
    END { if (!done) print key "=" value }
  ' "$1" > "$1.tmp" && cat "$1.tmp" > "$1" && rm -f "$1.tmp"
}

echo "==> 1. The shared key"
key=$(get_kv sites/links/.env INTERNAL_API_KEY)
if [ -z "$key" ]; then key=$(openssl rand -hex 32); echo "    new key made"; else echo "    existing key kept"; fi
set_kv sites/links/.env INTERNAL_API_KEY "$key"
set_kv sites/analytics/.env LINKS_INTERNAL_KEY "$key"

echo "==> 2. Whose short links may be shown"
if [ -z "$(get_kv sites/links/.env ADMIN_EMAILS)" ]; then
  set_kv sites/links/.env ADMIN_EMAILS "$email"
  echo "    Links admin pages now open for: $email"
fi
owners=$(get_kv sites/links/.env ANALYTICS_LINK_OWNERS)
if [ -z "$owners" ]; then
  set_kv sites/links/.env ANALYTICS_LINK_OWNERS "$email"
  owners=$email
fi
echo "    links of: $owners"

echo "==> 3. Rebuilding Links and Analytics"
bash scripts/deploy.sh links analytics >/dev/null
for service in links analytics; do
  for attempt in $(seq 1 60); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q "$service")" 2>/dev/null)" = "healthy" ] && break
    sleep 3
  done
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q "$service")" 2>/dev/null)" = "healthy" ] \
    || die "$service did not become healthy (docker compose logs --tail 50 $service)."
  echo "    $service is up"
done

echo "==> 4. Checking"
asked=$(docker compose exec -T analytics python manage.py shell -c '
from django.utils import timezone
from core import live
day = timezone.localdate()
try:
    live.fetch(["zz-no-such-link"], day, day)
    print("CHECK=ok")
except live.Unavailable as problem:
    print("CHECK=" + str(problem))' 2>/dev/null | grep -E '^CHECK=' | cut -d= -f2- || true)
[ "$asked" = "ok" ] || die "Analytics could not ask Links: ${asked:-no answer}"
echo "    Analytics can ask Links"
outside=$(curl -s -o /dev/null -m 15 -w '%{http_code}' -H "Authorization: Bearer $key" "https://links.marketian.net/internal/link-stats/?slug=x" || true)
[ "$outside" = "404" ] || die "https://links.marketian.net/internal/ answered $outside from outside; it must answer 404."
echo "    the numbers can't be asked for from outside"

echo
echo "Done. In Marketian Admin: Live links → Add live link, with a short link made by $owners."
