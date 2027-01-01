#!/usr/bin/env bash
# Check a built image the way a newcomer runs it: compose.quickstart.yml with an
# empty data folder. Needs Docker; stops and removes what it started. Doesn't sign
# in to Garmin.
#
#   scripts/check-image.sh coachmydata:test [the version it was built as]
set -euo pipefail
IMAGE="${1:?usage: scripts/check-image.sh <image> [version]}"
VERSION="${2:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d)"
URL=http://localhost:5001

sed "s|image: .*|image: $IMAGE|" "$ROOT/compose.quickstart.yml" > "$WORK/docker-compose.yml"
cd "$WORK"
export COMPOSE_PROJECT_NAME=coachmydata-check

finish() {
  status=$?
  [ "$status" = 0 ] || docker compose logs --tail 60 || true
  # The data belongs to the container's user, so it's emptied from inside
  docker compose exec -T app sh -c 'rm -rf /app/data/*' >/dev/null 2>&1 || true
  docker compose down -t 5 >/dev/null 2>&1 || true
  docker rm -f coachmydata-check-demo >/dev/null 2>&1 || true
  rm -rf "$WORK" 2>/dev/null || true
  exit "$status"
}
trap finish EXIT

fail() { echo "FAILED: $1" >&2; exit 1; }
in_app() { docker compose exec -T -u app -w /app/backend app "$@"; }
wait_up() {
  for _ in $(seq 60); do
    curl -sf -m 2 "$URL/api/health" >/dev/null && return
    sleep 1
  done
  fail "the app didn't answer within a minute"
}
keys() { in_app sh -c 'cat /app/data/keys/encryption_key /app/data/keys/flask_secret_key | sha256sum'; }

echo "==> First start, with no settings"
docker compose up -d --pull never
wait_up
curl -sf "$URL/" | grep -q '<div id="root">' || fail "the app's page isn't served"
curl -sf "$URL/api/auth/config" | grep -q '"plain_http": *true' || fail "PLAIN_HTTP isn't on"
before="$(keys)"

echo "==> Choose a password, then restart"
curl -sf -c jar -H 'Content-Type: application/json' \
  -d '{"email":"check@example.com","password":"check"}' "$URL/api/auth/password/setup" >/dev/null \
  || fail "couldn't set a password"
docker compose restart -t 5
wait_up
[ "$(keys)" = "$before" ] || fail "the secret keys changed on restart"
curl -sf -b jar "$URL/api/setup/status" | grep -q '"needs_ai_key": *true' || fail "the login didn't last, or the AI key isn't asked for"
if [ -n "$VERSION" ]; then
  curl -sf -b jar "$URL/api/auth/me" | tr -d ' ' | grep -qF "\"version\":\"${VERSION#v}\"" || fail "Settings wouldn't show version ${VERSION#v}"
fi

echo "==> The app doesn't run as root, and the licences are there"
in_app sh -c 'test -s /app/LICENSE && test -s /app/THIRD_PARTY_NOTICES.md && test -s /app/garmin-givemydata/LICENSE' \
  || fail "a licence file is missing"
owners="$(docker compose exec -T app sh -c \
  'for p in /proc/[0-9]*; do grep -qx gunicorn $p/comm && stat -c %U $p; done | sort -u')"
[ "$owners" = app ] || fail "gunicorn runs as: ${owners:-nobody}"

echo "==> The Garmin sync's browser starts and runs a page"
in_app sh -c 'cd /app/garmin-givemydata && timeout 90 python -' <<'PY' || fail "the browser didn't start"
import tempfile
from pathlib import Path
from garmin_client.client import GarminClient

client = GarminClient('', '', profile_dir=Path(tempfile.mkdtemp()), headless=True)
client._launch_browser()
try:
    client._driver.get('data:text/html,<title>works</title>')
    assert client._driver.execute_script('return document.title') == 'works'
    print('browser:', client._driver.execute_script('return navigator.userAgent'))
finally:
    client.close()
PY
echo "==> The demo: sign in, and there's a plan to look at"
docker compose down -t 5
docker run -d --name coachmydata-check-demo -p 127.0.0.1:5001:5001 -e DEMO=1 "$IMAGE" >/dev/null
( wait_up ) || { docker logs --tail 60 coachmydata-check-demo; exit 1; }
curl -sf -c demo-jar -H 'Content-Type: application/json' -d '{"password":"demo"}' "$URL/api/auth/password" >/dev/null \
  || fail "couldn't sign in to the demo"
curl -sf -b demo-jar "$URL/api/goals" | grep -q '"active_plan": *"' || fail "the demo has no plan"
curl -sf -b demo-jar -X POST -H 'Content-Type: application/json' -d '{}' "$URL/api/sync/trigger" \
  | grep -q '"demo": *true' || fail "the demo tried to sync"
[ -z "$(docker exec coachmydata-check-demo ls -A /app/data)" ] || fail "the demo wrote to /app/data"

echo "==> All good: $IMAGE ($(docker image inspect -f '{{.Architecture}}' "$IMAGE"))"
