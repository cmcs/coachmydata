#!/usr/bin/env bash
# Run the backend against the isolated dev database in data-dev/, with the
# dev-login bypass enabled. Settings: .env.dev (dev-only) on top of .env, which
# the app itself loads. See .env.example and .env.dev.example.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

[ -f "$ROOT/.env.dev" ] || {
  echo "missing $ROOT/.env.dev — copy .env.dev.example and fill it in" >&2
  exit 1
}
[ -f "$ROOT/.env" ] || [ -f "$ROOT/backend/.env" ] || {
  echo "missing $ROOT/.env — copy .env.example and fill in the required settings" >&2
  exit 1
}

set -a
# shellcheck disable=SC1091
. "$ROOT/.env.dev"
set +a

# data-dev/ in this checkout unless .env.dev says otherwise; a relative path counts
# from the checkout
DATA_DIR="${DATA_DIR:-data-dev}"
case "$DATA_DIR" in /*) ;; *) DATA_DIR="$ROOT/$DATA_DIR" ;; esac
export DATA_DIR

case "$DATA_DIR" in
  */../*|*/..) echo "refusing to run: DATA_DIR=$DATA_DIR contains '..'" >&2; exit 1 ;;
  "$ROOT"/data-dev*) ;;
  *)
    echo "refusing to run: DATA_DIR=$DATA_DIR is not under $ROOT/data-dev" >&2
    exit 1
    ;;
esac

mkdir -p "$DATA_DIR/garmin"
export DATABASE_URL="${DATABASE_URL:-sqlite:///$DATA_DIR/app.db}"

cd "$ROOT/backend"
./venv/bin/alembic upgrade head
exec ./venv/bin/python app.py
