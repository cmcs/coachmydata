#!/usr/bin/env bash
# Pull a consistent snapshot of one user's data from production into
# the local Dev data directory (data-dev/ by default, via .env.dev's DATA_DIR).
#
# Read-only with respect to prod:
#   - never rsyncs TO the host
#   - never touches prod's browser_profile/, garmin_session.json, .garth/, or
#     the per-user .env (all excluded — they are 0600/0700 root anyway)
#   - never runs alembic, or any other write, against prod
#   - never restarts or rebuilds any container
#   - its only prod-side write is a temporary /app/data/_snapshot/, created
#     and removed through the app container, cleaned up by an EXIT trap
#
# FIT files: all of prod's fit/ is pulled (rsync only fetches what dev lacks).
# garmin-givemydata downloads any activity whose FIT file is missing, so a
# partial fit/ would make the next dev sync fetch the rest from Garmin.
# --db-only skips FIT files entirely.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# Host, paths and default login from deploy/prod.env (see deploy/prod.env.example)
if [ -f "$ROOT/deploy/prod.env" ]; then
  # shellcheck disable=SC1091
  . "$ROOT/deploy/prod.env"
fi
EMAIL="${PROD_EMAIL:-}"
HOST="${DEPLOY_HOST:-}"
REMOTE="${DEPLOY_BASE:-}"
# Container Station's docker isn't on PATH over ssh; the container is the
# coachmydata Container Station app's
DOCKER="${DEPLOY_DOCKER_BIN:+$DEPLOY_DOCKER_BIN/docker}"
APP="coachmydata-app-1"
DB_ONLY=0
NO_MIGRATE=0
DRY_RUN=0

usage() {
  cat <<'USAGE'
Usage: scripts/pull-prod-data.sh [options]

  --email EMAIL       Prod user to pull (default: PROD_EMAIL in deploy/prod.env)
  --host HOST         ssh alias for prod (default: DEPLOY_HOST in deploy/prod.env)
  --remote PATH       Prod's app folder, holding data/ (default: DEPLOY_BASE in deploy/prod.env)
  --db-only          Skip FIT files entirely (app.db + garmin.db only)
  --no-migrate        Skip the alembic upgrade head sanity check at the end
  --dry-run           Print every ssh/rsync command without running it
  -h, --help          Show this help
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --email) EMAIL="$2"; shift 2 ;;
    --host) HOST="$2"; shift 2 ;;
    --remote) REMOTE="$2"; shift 2 ;;
    --db-only) DB_ONLY=1; shift ;;
    --no-migrate) NO_MIGRATE=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 1 ;;
  esac
done

for v in EMAIL HOST REMOTE DOCKER; do
  [ -n "${!v}" ] || { echo "$v isn't set: fill in deploy/prod.env (see deploy/prod.env.example) or pass it as an option" >&2; exit 1; }
done

run() {
  if [ "$DRY_RUN" = "1" ]; then
    printf '[dry-run] %s\n' "$*"
  else
    "$@"
  fi
}

[ -f "$ROOT/.env.dev" ] || {
  echo "missing $ROOT/.env.dev — copy .env.dev.example and fill it in first" >&2
  exit 1
}
# shellcheck disable=SC1091,SC1090
DATA_DIR="$(set -a; . "$ROOT/.env.dev"; set +a; echo "$DATA_DIR")"
# data-dev/ in this checkout unless .env.dev says otherwise; a relative path counts
# from the checkout
DATA_DIR="${DATA_DIR:-data-dev}"
case "$DATA_DIR" in /*) ;; *) DATA_DIR="$ROOT/$DATA_DIR" ;; esac
case "$DATA_DIR" in
  */../*|*/..) echo "refusing: DATA_DIR=$DATA_DIR contains '..'" >&2; exit 1 ;;
  "$ROOT"/data-dev*) ;;
  *) echo "refusing: DATA_DIR=$DATA_DIR is not under $ROOT/data-dev" >&2; exit 1 ;;
esac
DEST="$DATA_DIR"

# Refuse to run while the dev backend is up — overwriting a SQLite file under
# a live connection is how you get a corrupt dev DB.
if pgrep -f "backend/app.py" >/dev/null 2>&1; then
  echo "refusing: the dev backend looks like it is running — stop scripts/dev.sh first" >&2
  exit 1
fi

mkdir -p "$DEST/garmin/$EMAIL"

echo "==> Taking a consistent snapshot on $HOST (sqlite3.backup(), not a live-file rsync)"
run ssh "$HOST" "'$DOCKER' exec -i -e SNAP_EMAIL='$EMAIL' $APP python -" <<'PY'
import os, sqlite3, pathlib, shutil, sys
snap = pathlib.Path('/app/data/_snapshot')
email = os.environ['SNAP_EMAIL']
src_garmin = pathlib.Path(f'/app/data/garmin/{email}/garmin.db')

# Free-space precheck: require >= 1.5x the source data before writing the snapshot.
need = 0
if pathlib.Path('/app/data/app.db').exists():
    need += pathlib.Path('/app/data/app.db').stat().st_size
if src_garmin.exists():
    need += src_garmin.stat().st_size
free = shutil.disk_usage('/app/data').free
if need and free < need * 1.5:
    print(f"ABORT: only {free} bytes free, need >= {int(need * 1.5)}", file=sys.stderr)
    sys.exit(1)

snap.mkdir(parents=True, exist_ok=True)
pairs = [('/app/data/app.db', snap / 'app.db')]
if src_garmin.exists():
    pairs.append((str(src_garmin), snap / 'garmin.db'))
for src, dst in pairs:
    s = sqlite3.connect(src)
    d = sqlite3.connect(str(dst))
    with d:
        s.backup(d)
    d.close()
    s.close()
    os.chmod(dst, 0o644)
print('snapshot ok:', sorted(p.name for p in snap.iterdir()))
PY

# EXIT trap: always remove the prod-side snapshot dir, success or failure.
cleanup_remote() {
  run ssh "$HOST" "'$DOCKER' exec $APP rm -rf /app/data/_snapshot" || true
}
trap cleanup_remote EXIT

echo "==> Downloading to .pull.* — never becomes the dev DB until verified"
run rsync -rltz --partial --progress \
  "$HOST:$REMOTE/data/_snapshot/app.db" "$DEST/.pull.app.db"

HAS_GARMIN_DB=0
if [ "$DRY_RUN" = "1" ]; then
  echo "[dry-run] ssh $HOST test -f $REMOTE/data/_snapshot/garmin.db"
else
  if [ -n "$(ssh "$HOST" "'$DOCKER' exec $APP sh -c 'test -f /app/data/_snapshot/garmin.db && echo yes'" 2>/dev/null)" ]; then
    HAS_GARMIN_DB=1
  fi
fi
if [ "$HAS_GARMIN_DB" = "1" ]; then
  run rsync -rltz --partial --progress \
    "$HOST:$REMOTE/data/_snapshot/garmin.db" "$DEST/garmin/$EMAIL/.pull.garmin.db"
else
  echo "no garmin.db for $EMAIL on prod — app.db only"
fi

if [ "$DB_ONLY" != "1" ]; then
  echo "==> Non-DB assets (session/profile/.env excluded — 0600/0700 root, dev must have its own)"
  run rsync -rltz --progress \
    --exclude '.env' \
    --exclude 'garmin_session.json' \
    --exclude '.garth/' \
    --exclude 'browser_profile/' \
    --exclude 'garmin.db*' \
    --exclude 'debug.log' \
    --exclude 'analysis/' \
    --exclude 'fit/' \
    "$HOST:$REMOTE/data/garmin/$EMAIL/" "$DEST/garmin/$EMAIL/"

  echo "==> FIT files: all of prod's fit/ (see script header for why)"
  run rsync -rltz --progress \
    "$HOST:$REMOTE/data/garmin/$EMAIL/fit/" "$DEST/garmin/$EMAIL/fit/"
fi

echo "==> Deleting stale -wal/-shm before the swap (a leftover one over a different DB is silent corruption)"
run rm -f "$DEST"/app.db-wal "$DEST"/app.db-shm
run rm -f "$DEST/garmin/$EMAIL"/garmin.db-wal "$DEST/garmin/$EMAIL"/garmin.db-shm

if [ "$DRY_RUN" != "1" ]; then
  echo "==> Verifying integrity before swap"
  sqlite3 "$DEST/.pull.app.db" 'PRAGMA integrity_check;'
  if [ -f "$DEST/garmin/$EMAIL/.pull.garmin.db" ]; then
    sqlite3 "$DEST/garmin/$EMAIL/.pull.garmin.db" 'PRAGMA quick_check;'
  fi

  mv "$DEST/.pull.app.db" "$DEST/app.db"
  if [ -f "$DEST/garmin/$EMAIL/.pull.garmin.db" ]; then
    mv "$DEST/garmin/$EMAIL/.pull.garmin.db" "$DEST/garmin/$EMAIL/garmin.db"
  fi

  echo "==> ENCRYPTION_KEY check — a mismatch here breaks every future dev sync"
  (cd "$ROOT/backend" && DATABASE_URL="sqlite:///$DEST/app.db" \
    ENCRYPTION_KEY="$(set -a; . "$ROOT/.env.dev"; set +a; echo "$ENCRYPTION_KEY")" \
    ./venv/bin/python - "$EMAIL" <<'PY'
import sys
from database import SessionLocal
from models import User, UserSettings
from crypto import decrypt_password

email = sys.argv[1]
db = SessionLocal()
user = db.query(User).filter(User.email == email).first()
if not user:
    print(f"no user {email} in the pulled app.db — nothing to check")
    sys.exit(0)
settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
if not settings or not settings.garmin_password_encrypted:
    print("no stored Garmin password — nothing to check")
    sys.exit(0)
try:
    decrypt_password(settings.garmin_password_encrypted)
    print("ENCRYPTION_KEY matches prod — ok")
except Exception as e:
    print(f"ENCRYPTION_KEY MISMATCH — copy it from prod's .env (DEPLOY_BASE/.env on DEPLOY_HOST) "
          f"into .env.dev: {e}")
    sys.exit(1)
PY
  )

  if [ "$NO_MIGRATE" != "1" ]; then
    echo "==> Migrating (expect a no-op — prod migrates on every container start)"
    cd "$ROOT/backend"
    if ! DATABASE_URL="sqlite:///$DEST/app.db" ./venv/bin/alembic upgrade head 2>&1 | tee /tmp/pull-migrate.log; then
      if grep -q "Can't locate revision" /tmp/pull-migrate.log; then
        echo "prod is running a newer commit than this checkout — git pull and re-run" >&2
      fi
      exit 1
    fi
  fi
fi

echo "==> Done. $DEST now holds a snapshot of $EMAIL from $HOST."
