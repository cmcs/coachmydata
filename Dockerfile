# ── Stage 1: Build frontend ─────────────────────────────────────
FROM node:26-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
# Empty API URL = same-origin relative paths (Flask serves everything)
ENV VITE_API_URL=
RUN npm run build

# ── Stage 2: Runtime ────────────────────────────────────────────
FROM python:3.14-slim

# Chrome + Xvfb for headless Garmin sync. `systemd-` keeps systemd out: nothing
# here needs it, and its postinst (sysusers) fails under QNAP's kernel.
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-driver \
    xvfb \
    systemd- \
    && rm -rf /var/lib/apt/lists/*

# Point seleniumbase at the system chromedriver so it doesn't try to download
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver
ENV CHROME_BIN=/usr/bin/chromium

WORKDIR /app

# Install Python deps: the backend's list includes garmin-givemydata's
COPY backend/requirements.txt ./backend/requirements.txt
COPY garmin-givemydata/requirements.txt ./garmin-givemydata/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Application code
COPY backend/ ./backend/
COPY garmin-givemydata/ ./garmin-givemydata/
# The made-up athlete shown with DEMO=1 (start.sh)
COPY scripts/make_demo_data.py ./scripts/
COPY LICENSE THIRD_PARTY_NOTICES.md ./

# Built frontend (from stage 1)
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# The app runs as `app` (start.sh switches to it after fixing ownership in
# /app/data). UID 1000 matches the NAS user who owns the deploy folder. A home
# folder because Chromium and seleniumbase write there
# Garmin browser sessions also need places outside it writable: seleniumbase
# makes downloaded_files/ in the working directory (the submodule for syncs,
# backend/ for sessions the app opens itself: send to watch, shoes) and copies
# chromedriver into its own drivers/ folder
RUN useradd --create-home --uid 1000 --user-group app \
    && mkdir -p /app/data /app/garmin-givemydata/downloaded_files /app/backend/downloaded_files \
    && chown app:app /app/data /app/garmin-givemydata/downloaded_files /app/backend/downloaded_files \
    && chown -R app:app "$(python -c 'import os, seleniumbase; print(os.path.dirname(seleniumbase.__file__))')/drivers"
ENV PYTHONUNBUFFERED=1

LABEL org.opencontainers.image.source=https://github.com/cmcs/coachmydata \
      org.opencontainers.image.licenses=AGPL-3.0-or-later

# Shown in Settings → About. Near the end, so a new version rebuilds nothing above
ARG VERSION=
ENV APP_VERSION=$VERSION

EXPOSE 5001
RUN chmod +x /app/backend/start.sh
CMD ["/app/backend/start.sh"]
