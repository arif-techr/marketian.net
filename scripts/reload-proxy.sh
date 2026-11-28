#!/usr/bin/env bash
# Make the running proxy use proxy/Caddyfile as it is on disk now, without stopping it.
#
#   scripts/reload-proxy.sh
#
# The file is handed to Caddy directly instead of reloading /etc/caddy/Caddyfile inside the
# container: after a `git pull` (or any tool that replaces the file) the container still sees the
# old one, and reloading that would drop every site added since, such as ainiloy.com and
# sms.marketian.net, which other projects on this server add to this proxy. The new file is
# checked first; a file with a mistake in it changes nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
# Git Bash on Windows would rewrite container paths like /tmp/Caddyfile.new; Linux ignores this.
export MSYS_NO_PATHCONV=1

file="proxy/${CADDYFILE:-Caddyfile}"
[ -f "$file" ] || { echo "No $file" >&2; exit 1; }

docker compose exec -T proxy sh -c 'cat > /tmp/Caddyfile.new' < "$file"
if ! docker compose exec -T proxy caddy validate --config /tmp/Caddyfile.new --adapter caddyfile >/dev/null 2>&1; then
  echo "$file has a mistake in it. The proxy was left as it is. See:" >&2
  echo "  docker compose exec proxy caddy validate --config /tmp/Caddyfile.new --adapter caddyfile" >&2
  exit 1
fi
docker compose exec -T proxy caddy reload --config /tmp/Caddyfile.new --adapter caddyfile
