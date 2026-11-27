#!/usr/bin/env bash
# One mailbox for every tool that sends email: the portfolio (contact form, replies), the Marketian
# account (verification, password reset) and Marketian SMS. Asks for the mailbox password, checks it,
# writes the settings into each tool's .env, restarts those tools and sends a test email from each.
#
#   scripts/setup-mail.sh you@gmail.com     where the test emails should arrive
#
# Works on your own computer (after scripts/local-up.sh) and on the server. The password is typed
# here and stored only in the .env files (never in git).
set -euo pipefail
cd "$(dirname "$0")/.."

to="${1:-}"
if ! [[ "$to" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]]; then
  echo "Usage: scripts/setup-mail.sh <email address that should receive the test emails>" >&2
  exit 1
fi
docker info >/dev/null 2>&1 || { echo "Docker isn't running." >&2; exit 1; }

# On a PC the sites run from docker-compose.local.yml (see scripts/local-up.sh).
if [ -z "${COMPOSE_FILE:-}" ] && [ ! -d /opt/sites ] && [ -f docker-compose.local.yml ]; then
  export COMPOSE_FILE=docker-compose.local.yml CADDYFILE=Caddyfile.local
fi

ask() {  # ask <question> <default>
  local answer
  read -r -p "$1 [$2]: " answer
  echo "${answer:-$2}"
}

mailbox=$(ask "Mailbox that sends the emails" "support@marketian.net")
host=$(ask "Its SMTP server" "mail.marketian.net")
port=$(ask "Port (465 = SSL, 587 = TLS)" "465")
read -r -s -p "Password of $mailbox (not shown while you type): " password
echo
[ -n "$password" ] || { echo "No password given." >&2; exit 1; }
case "$password" in *"'"*) echo "A password containing ' can't be stored: change it in the mailbox first." >&2; exit 1 ;; esac

if [ "$port" = "465" ]; then ssl=True tls=False scheme=smtps; else ssl=False tls=True scheme=smtp; fi

echo "==> Checking the mailbox sign-in"
docker compose up -d accounts >/dev/null
if ! MAIL_PW="$password" docker compose exec -T -e MAIL_PW -e MAIL_HOST="$host" -e MAIL_PORT="$port" -e MAIL_USER="$mailbox" accounts python - <<'EOF'
import os, smtplib, sys
host, port = os.environ["MAIL_HOST"], int(os.environ["MAIL_PORT"])
try:
    server = smtplib.SMTP_SSL(host, port, timeout=20) if port == 465 else smtplib.SMTP(host, port, timeout=20)
    if port != 465:
        server.starttls()
    server.login(os.environ["MAIL_USER"], os.environ["MAIL_PW"])
    server.quit()
except Exception as error:
    sys.exit(f"  The mail server refused: {error}")
print("  Signed in.")
EOF
then
  echo "Nothing was changed. Check the mailbox name, the password and the server, then run this again." >&2
  exit 1
fi

# set_kv <file> <KEY> <value>: replace the KEY= line, or add it.
set_kv() {
  KV_KEY="$2" KV_VALUE="$3" awk '
    BEGIN { key = ENVIRON["KV_KEY"]; value = ENVIRON["KV_VALUE"] }
    index($0, key "=") == 1 { print key "=" value; done = 1; next }
    { print }
    END { if (!done) print key "=" value }
  ' "$1" > "$1.tmp" && mv "$1.tmp" "$1"
}
quoted="'$password'"  # single quotes: Compose takes the value as it is, even with $ in it

echo "==> Writing the settings"
services=()
for site in marketian accounts; do
  env="sites/$site/.env"
  [ -f "$env" ] || { echo "  $env is missing: skipped"; continue; }
  set_kv "$env" EMAIL_HOST "$host"
  set_kv "$env" EMAIL_PORT "$port"
  set_kv "$env" EMAIL_USE_SSL "$ssl"
  set_kv "$env" EMAIL_USE_TLS "$tls"
  set_kv "$env" EMAIL_HOST_USER "$mailbox"
  set_kv "$env" EMAIL_HOST_PASSWORD "$quoted"
  set_kv "$env" DEFAULT_FROM_EMAIL "Marketian <$mailbox>"
  services+=("$site")
  echo "  $env"
done
[ -f sites/marketian/.env ] && set_kv sites/marketian/.env CONTACT_RECIPIENTS "$mailbox"

sms=0
if [ -f sites/sms/.env ] && docker compose config --services 2>/dev/null | grep -qx sms-laravel; then
  env=sites/sms/.env
  set_kv $env MAIL_MAILER smtp
  set_kv $env MAIL_SCHEME "$scheme"
  set_kv $env MAIL_HOST "$host"
  set_kv $env MAIL_PORT "$port"
  set_kv $env MAIL_USERNAME "$mailbox"
  set_kv $env MAIL_PASSWORD "$quoted"
  set_kv $env MAIL_FROM_ADDRESS "$mailbox"
  set_kv $env MAIL_FROM_NAME '"Marketian SMS"'
  services+=(sms-laravel sms-laravel-scheduler)
  sms=1
  echo "  $env"
fi

echo "==> Restarting ${services[*]}"
docker compose up -d "${services[@]}" >/dev/null
for site in marketian accounts; do
  for attempt in $(seq 1 40); do
    docker compose exec -T "$site" python manage.py check >/dev/null 2>&1 && break
    sleep 2
  done
done

echo "==> Sending a test email from each tool to $to"
failed=0
for site in marketian accounts; do
  if docker compose exec -T "$site" python manage.py sendtestemail "$to" >/dev/null 2>&1; then
    echo "  $site: sent from $mailbox"
  else
    echo "  $site: FAILED (docker compose logs --tail 30 $site)"; failed=1
  fi
done
if [ "$sms" = 1 ]; then
  for attempt in $(seq 1 40); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q sms-laravel)" 2>/dev/null)" = "healthy" ] && break
    sleep 3
  done
  if MAIL_TO="$to" docker compose exec -T -e MAIL_TO sms-laravel php artisan tinker --execute \
      'Illuminate\Support\Facades\Mail::raw("This is a test email from Marketian SMS.", fn ($m) => $m->to(getenv("MAIL_TO"))->subject("Marketian SMS test email"));' >/dev/null 2>&1; then
    echo "  sms: sent from $mailbox"
  else
    echo "  sms: FAILED (docker compose logs --tail 30 sms-laravel)"; failed=1
  fi
fi

echo
if [ "$failed" = 0 ]; then
  echo "Done. Look in the inbox of $to (and its spam folder) for the test emails from $mailbox."
else
  echo "Some test emails failed: see the lines above." >&2
  exit 1
fi
