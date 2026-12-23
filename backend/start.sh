#!/bin/sh
# Container entry point. Starts as root only to give the app user anything in
# /app/data it doesn't own (left by a `docker exec` without `-u app`, or from
# before the app ran as non-root), then runs everything else as `app`.
set -e
if [ "$(id -u)" = 0 ]; then
    find /app/data ! -user app -exec chown -h app:app {} +
    exec setpriv --reuid=app --regid=app --init-groups env HOME=/home/app USER=app "$0" "$@"
fi

cd /app/backend
echo "Running database migrations..."
alembic upgrade head
echo "Starting server..."
# One process: syncs and other jobs run in threads of it, and the Garmin
# session and optional-session locks are in memory. Threads serve requests
exec gunicorn --workers 1 --threads 8 --bind 0.0.0.0:5001 --access-logfile - app:app
