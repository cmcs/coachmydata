#!/usr/bin/env bash
# Deploy the committed checkout to production on a QNAP NAS (Container
# Station). The host, its paths and the site's domain come from
# deploy/prod.env (copy deploy/prod.env.example); see deploy/compose.example.yml
# for the app definition.
#
# Ships the tracked files of this repo and the garmin-givemydata submodule
# from this machine rather than cloning on the NAS: QTS has no git. Stops
# before shipping anything if a backend test fails.
#
#   scripts/deploy-prod.sh                # build images, recreate the app
#   scripts/deploy-prod.sh --build-only   # build images, leave the app alone
#   scripts/deploy-prod.sh --allow-dirty  # ship uncommitted changes too
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

ENV_FILE="$ROOT/deploy/prod.env"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE: copy deploy/prod.env.example and fill it in" >&2; exit 1; }
# shellcheck disable=SC1090
. "$ENV_FILE"
HOST="${DEPLOY_HOST:?DEPLOY_HOST must be set in deploy/prod.env}"
BASE="${DEPLOY_BASE:?DEPLOY_BASE must be set in deploy/prod.env}"
DOCKER_BIN="${DEPLOY_DOCKER_BIN:?DEPLOY_DOCKER_BIN must be set in deploy/prod.env}"
CS_APP="${DEPLOY_CS_APP:?DEPLOY_CS_APP must be set in deploy/prod.env}"
: "${SITE_DOMAIN:?SITE_DOMAIN must be set in deploy/prod.env}"
# Which Caddyfile to use: Caddyfile (automatic HTTPS) or Caddyfile.route53
CADDYFILE="${CADDYFILE:-Caddyfile}"
[ -f "$ROOT/$CADDYFILE" ] || { echo "no such Caddyfile: $CADDYFILE (CADDYFILE in deploy/prod.env)" >&2; exit 1; }

BUILD_ONLY=0
ALLOW_DIRTY=0
for arg in "$@"; do
  case "$arg" in
    --build-only) BUILD_ONLY=1 ;;
    --allow-dirty) ALLOW_DIRTY=1 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

cd "$ROOT"
if [ "$ALLOW_DIRTY" = 0 ] && [ -n "$(git status --porcelain --ignore-submodules=none)" ]; then
  echo "refusing to deploy uncommitted changes (git status isn't clean); --allow-dirty overrides" >&2
  exit 1
fi
SHA="$(git rev-parse --short HEAD)"
[ -n "$(git status --porcelain --ignore-submodules=none)" ] && SHA="$SHA-dirty"
# Shown in Settings → About
VERSION="$(git describe --tags --always --dirty)"

echo "==> Running the backend tests"
(cd backend && ./venv/bin/python -m pytest -q --disable-warnings) \
  || { echo "refusing to deploy: the backend tests didn't pass" >&2; exit 1; }

echo "==> Shipping $SHA to $HOST:$BASE/src"
# A fresh tree each time, so files deleted from the repo don't linger in the build context
git ls-files -z --recurse-submodules \
  | COPYFILE_DISABLE=1 tar --null --no-xattrs --no-mac-metadata -T - -czf - \
  | ssh "$HOST" "set -e; mkdir -p '$BASE/src.new' '$BASE/data' '$BASE/caddy/data' '$BASE/caddy/config'
      tar -xzf - -C '$BASE/src.new'
      rm -rf '$BASE/src.old'
      [ -d '$BASE/src' ] && mv '$BASE/src' '$BASE/src.old'
      mv '$BASE/src.new' '$BASE/src'
      # The site's domain goes into the Caddyfile here. Writing into the
      # existing file keeps its inode, so Caddy's single-file bind mount sees it
      sed 's/{\\\$SITE_DOMAIN}/$SITE_DOMAIN/g' '$BASE/src/$CADDYFILE' > '$BASE/Caddyfile'
      echo '$SHA' > '$BASE/DEPLOYED'"

echo "==> Building images on $HOST"
# --pull: a newer Python base image brings its security updates, and the packages
# installed on top (Chromium) are then reinstalled at their latest too
ssh "$HOST" "set -e; export PATH='$DOCKER_BIN':\$PATH DOCKER_CONFIG='$BASE/.docker'; cd '$BASE/src'
  docker build --pull --progress=plain --build-arg VERSION='$VERSION' -t coachmydata-app:latest -t coachmydata-app:$SHA .
  docker build --progress=plain -t coachmydata-caddy:latest -f Dockerfile.caddy ."

if [ "$BUILD_ONLY" = 1 ]; then
  echo "==> Built $SHA; app not touched (--build-only)"
  exit 0
fi

if ! ssh "$HOST" "test -f '$CS_APP/docker-compose.yml'"; then
  echo "==> No Container Station app yet. Create it from deploy/compose.example.yml" >&2
  echo "    (Applications → Create, name coachmydata), then rerun this script." >&2
  exit 1
fi

echo "==> Recreating the coachmydata app"
# Same project name and compose files as Container Station's own, so it stays a
# Container Station app rather than one "created outside" it
ssh "$HOST" "set -e; export PATH='$DOCKER_BIN':\$PATH DOCKER_CONFIG='$BASE/.docker'; cd '$CS_APP'
  docker compose -p coachmydata -f docker-compose.yml -f docker-compose.resource.yml up -d
  # Caddy reads its config only at start: a running one keeps the old Caddyfile
  # (rewritten above) until told to reload. Harmless when it was just recreated
  docker compose -p coachmydata -f docker-compose.yml -f docker-compose.resource.yml exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
  docker compose -p coachmydata -f docker-compose.yml -f docker-compose.resource.yml ps --format '{{.Service}}: {{.Status}}'"

echo "==> Deployed $SHA. https://$SITE_DOMAIN"
