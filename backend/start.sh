#!/bin/sh
# Container entry point. Starts as root only to give the app user anything in
# /app/data it doesn't own (left by a `docker exec` without `-u app`, or from
# before the app ran as non-root), then runs everything else as `app`.
set -e
# DEMO=1 shows a made-up athlete (password: demo) from a folder made afresh on
# every start. It never uses /app/data
if [ "$DEMO" = 1 ]; then
    export DATA_DIR=/tmp/demo DATABASE_URL=sqlite:////tmp/demo/app.db PLAIN_HTTP=1
    unset GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET SYNC_HOOK_TOKEN
    ENCRYPTION_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
    export ENCRYPTION_KEY
fi
if [ "$(id -u)" = 0 ]; then
    [ "$DEMO" = 1 ] || find /app/data ! -user app -exec chown -h app:app {} +
    exec setpriv --reuid=app --regid=app --init-groups env HOME=/home/app USER=app "$0" "$@"
fi

cd /app/backend
if [ "$DEMO" = 1 ]; then
    echo "Making the demo athlete..."
    python -W ignore /app/scripts/make_demo_data.py --out /tmp/demo --password demo
    echo "Demo: open http://localhost:5001 and sign in with the password: demo"
fi
echo "Running database migrations..."
alembic upgrade head
echo "Starting server..."
# One process: syncs and other jobs run in threads of it, and the Garmin
# session and optional-session locks are in memory. Threads serve requests
exec gunicorn --workers 1 --threads 8 --bind 0.0.0.0:5001 --access-logfile - app:app
