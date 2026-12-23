# Production Deployment

Production runs on a QNAP NAS (QTS 5.2, x86_64) as a Container Station application
named `coachmydata`. This machine's own details (host, paths, domain, addresses)
live in files that aren't committed:

| File | Holds |
|------|-------|
| `deploy/prod.env` | `DEPLOY_HOST`, `DEPLOY_BASE`, `DEPLOY_DOCKER_BIN`, `DEPLOY_CS_APP`, `SITE_DOMAIN`, `PROD_EMAIL`; copy `deploy/prod.env.example` |
| `deploy/<host>-compose.yml` | the app definition, from `deploy/compose.example.yml` with your paths and Caddy's LAN address |
| `DEPLOY.local.md` | notes about your own setup (DNS, addresses, history) |

On the host, under `DEPLOY_BASE`:

| What | Where |
|------|-------|
| Data (app.db, per-user garmin.db, FIT files) | `data/` |
| Secrets | `.env` (0600) |
| Caddy's config | `Caddyfile`, written on each deploy from the repo's `CADDYFILE` (default `Caddyfile`; `Caddyfile.route53` for a DNS challenge, see `docs/https.md`) with `SITE_DOMAIN` filled in |
| Build context, last shipped | `src/`, commit in `DEPLOYED` |

`docker` isn't on PATH over SSH: use `$DEPLOY_DOCKER_BIN/docker`.

## Deploying

With the change committed:

```bash
scripts/deploy-prod.sh                # ship, build, recreate the app
scripts/deploy-prod.sh --build-only   # ship and build, leave the running app alone
```

The script ships the tracked files of this repo **and** the `garmin-givemydata`
submodule. Nothing is cloned on the NAS: QTS has no git. The submodule comes from
`cmcs/garmin-givemydata-upstream`, a public fork of `nrvim/garmin-givemydata`
(AGPL-3.0): upstream's `main` plus the retired-gear fix in nrvim PR #106. Point it
back at `nrvim` once that is merged. It then builds
`coachmydata-app` and `coachmydata-caddy` on the NAS and recreates the app with
Container Station's own compose files and project name, so it stays a Container
Station application.

## Networking

QTS's admin UI holds port 443 on the NAS's own address, so Caddy gets its own LAN
address on an ipvlan network (`lan-ipvlan`), created once by hand (see `deploy/compose.example.yml`).
Container Station's own `qnet` networks didn't pass traffic. An ipvlan address can't
be reached from the NAS itself, only from the rest of the LAN.

Caddy gets its certificate with a DNS-01 challenge through Route53 (the AWS keys in
`.env`), so the site can stay LAN-only: point `SITE_DOMAIN` at Caddy's LAN address
in DNS (and in any local DNS override on your router).

## Container Station settings

Container Station keeps per-service CPU and memory limits in its own
`docker-compose.resource.yml`, which overrides `mem_limit` in the YAML. Set the app's
limit to 2048 MB in the app's resource settings. It keeps a runaway Chromium from a
Garmin sync from taking memory from everything else on the NAS.

## `.env`

Required values:
```
AWS_ACCESS_KEY_ID=...            # Route53 access for Caddy's DNS-01 challenge
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=eu-west-1

FLASK_SECRET_KEY=<generate: python3 -c "import secrets; print(secrets.token_hex(32))">
ENCRYPTION_KEY=...               # decrypts Garmin passwords in app.db; never change it

# Google OAuth, with an authorized redirect URI of
# https://<SITE_DOMAIN>/api/auth/callback/google
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...

LLM_PROVIDER=anthropic
CLAUDE_API_KEY=...
PLAN_MODEL=claude-opus-5-6

# Optional: food estimates on Gemini's free tier (falls back to Claude on error)
QUICK_LLM_PROVIDER=gemini
GEMINI_API_KEY=...

# Optional sync hook (POST /api/hooks/sync, e.g. from Home Assistant); unset = hook off (404)
SYNC_HOOK_TOKEN=<generate: python3 -c "import secrets; print(secrets.token_urlsafe(32))">
SYNC_HOOK_EMAIL=<the app login the hook syncs>
```

> **Keep `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` set.** Without both, the app
> falls back to one password (`backend/password_login.py`): on a server with one
> account, the next visitor chooses it and gets that account; with several, nobody
> can sign in.

> **Do not set `FLASK_ENV` here.** Leaving it unset is what keeps session cookies
> `Secure` and disables the local dev-login bypass (see `scripts/dev.sh` for that —
> it is local-only). Likewise, never set `ALLOW_DEV_LOGIN` or `DEV_LOGIN_EMAIL` in this
> file.

## Garmin sync

The headless browser runs under Xvfb inside the app container. Each athlete's Garmin
session (browser profile, `.garth` tokens, `garmin_session.json`) lives in their
`data/garmin/<email>/` folder, so it moves with the data.

If sync fails with a timeout, Garmin may be rate-limiting after a failed attempt. Wait
a few minutes and try again.

## Useful commands

On the NAS (`D=$DEPLOY_DOCKER_BIN/docker`):

```bash
$D logs -f coachmydata-app-1      # live app logs
$D logs coachmydata-caddy-1       # certificate and proxy logs
$D ps --filter label=com.docker.compose.project=coachmydata
```

Start, stop and restart from Container Station's Applications page.

## Local development

The NAS is production; your machine is Dev, and the two are isolated by `DATA_DIR` —
see `backend/paths.py`. Dev signs in with a credential-free bypass instead of Google
(`scripts/dev.sh`, gated on `.env.dev`; never reachable when running in a container),
and gets its data from a **prod → local** pull rather than a fresh Garmin login:

```bash
cp .env.dev.example .env.dev   # fill in ENCRYPTION_KEY etc. — see the file's comments
./scripts/pull-prod-data.sh    # snapshots app.db + garmin.db from prod into data-dev/
./scripts/dev.sh               # runs the backend against data-dev/, dev-login enabled
```

`pull-prod-data.sh` is read-only with respect to prod: it takes a consistent
`sqlite3.backup()` snapshot inside the app container (not a live-file copy), excludes
prod's Garmin session entirely (Dev gets its own on first sync), and cleans up after
itself. See the script's header comment for the full behavior, including FIT-file
handling.
