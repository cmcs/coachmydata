# CoachMyData

**The AI running coach you host yourself. Connect your Garmin, keep your data at home,
and get a training plan that changes when your week does.**

CoachMyData copies your Garmin history into a database on your own machine. A Claude
coach reads it to write your plan, look at each run alongside the weather and the
hills, and rework the week when you miss a session. It asks before it changes your plan.

[![A runner sets a goal and gets a plan, the coach reworks the week when work gets in the way, and a workout is sent to the watch](docs/screenshots/promo.gif)](https://youtu.be/BkFQUg1KX2s)

[▶ Watch the 45-second video, with sound](https://youtu.be/BkFQUg1KX2s)

| Dashboard | An activity | The coach |
|---|---|---|
| [![Dashboard: today's workout and this week's plan](docs/screenshots/dashboard.png)](docs/screenshots/dashboard.png) | [![A tempo run on the map, coloured by pace, with the weather](docs/screenshots/activity.png)](docs/screenshots/activity.png) | [![The coach answering a question in chat](docs/screenshots/coach-chat.png)](docs/screenshots/coach-chat.png) |

Works on your phone too:

<img src="docs/screenshots/mobile.png" width="720" alt="Three phone screens: today's workout, the training plan and a run on the map">

*The animation and screenshots use a made-up demo athlete (`scripts/make_demo_data.py`).*

## Try it without a Garmin account

With [Docker](https://docs.docker.com/get-started/get-docker/) running:

```bash
docker run --pull always --rm -p 127.0.0.1:5001:5001 -e DEMO=1 ghcr.io/cmcs/coachmydata
```

The first run downloads about 440 MB. Then open <http://localhost:5001> and sign in with
the password `demo`. You'll see a made-up runner, five weeks into a half-marathon plan. To
chat with the coach, add your own Claude API key in Settings. Stopping the demo (Ctrl+C)
deletes everything in it.

Running it on another machine? Use `-p 5001:5001` and open `http://<its address>:5001`.

Ready for your own data? Go to the [Quick start](#quick-start).

## Is it for you?

**Yes**, if you run with a Garmin watch, have a computer or NAS that stays on, and want
your data on it. It also coaches rowing, and plans strength sessions around the
equipment you own.

**Probably not**, if you mainly cycle, don't use Garmin, or want something you just sign
up for.

## Before you connect Garmin

- **Your password** is stored encrypted on your machine and used only to sign in to
  Garmin. The key is in the same `data` folder, so keep that folder and its backups private.
- **It's an unofficial connection.** Garmin's official API is for businesses, so the app
  signs in as you, using the open-source
  [garmin-givemydata](https://github.com/nrvim/garmin-givemydata). A change at Garmin can
  break syncing until it's fixed.
- **What leaves your machine:** the coach sends the parts of your data it needs to the AI
  provider you choose (Claude by default), and run coordinates go to Open-Meteo for weather
  and elevation. Maps load from OpenFreeMap.
- **Cost:** the app is free, and you pay the AI provider for what the coach uses. Around $5
  a month is typical of the developer's own use, but it's up to you: chat on a free model,
  or pay more for a stronger one when it matters. See [What it costs](#what-it-costs).

## What it does

**Coaching**
- **Chat with the coach** about anything in your data. Standard (Sonnet 5.6) or
  Premium (Opus 5.6) per chat, with the model and estimated cost on each reply.
  Chats are saved and replayed with their full tool history.
- **Use it from Claude Code**, with your own Claude subscription: the same coach and
  tools ([how to connect](docs/claude-code.md)).
- **Goals** with a feasibility check before you commit to one.
- **Training plans** generated from your actual history: paces, volume and
  periodization are the coach's call, not hard-coded rules.
- **Adapting mid-block**: skip, move or change sessions, or rebuild the plan from
  a date. The coach proposes a before/after and asks before changing anything;
  every change is logged.
- **Post-workout feedback** on completed sessions, matched to the planned workout.
- **Optional daily session**: strength or mobility under today's workout, limited
  to the equipment you own, building on your logged strength sets.
- **Send to watch**: planned runs and strength sessions pushed to Garmin as
  structured workouts.

**Data and views**
- **Dashboard**: today's and tomorrow's sessions, this week's plan with completed
  runs matched in, health (readiness, HRV, sleep, body battery), PRs and race
  predictions.
- **Activities**: recent, starred and searchable past activities, route icons,
  laps and splits, and weather from Open-Meteo instead of the watch's sensor.
- **Volume**: weekly, monthly year-on-year and year-to-date charts. Running in km;
  rowing in hours (erg and water), since an unpaired watch can't measure erg
  distance.
- **Rowing as a primary sport**: erg and on-water sessions with stroke rate,
  strokes and on-water /500 m splits, and a rowing coach instead of a running one.
- **Nutrition**: log food from a photo, a label or a description, or from your own
  ingredients and meals. See intake against what Garmin says you burned, and your
  weight trend. The coach can set targets with you, within built-in safety limits.
- Walks and hikes count as load on the legs, judged by distance on foot.

**Platform**
- Multiple athletes, signing in with Google, each with their own Garmin data. For
  one athlete at home, a password is enough to start.
- Works on phones and iPads, and can be added to the home screen.
- Auto-sync: a home automation (Home Assistant, for example) can trigger a Garmin
  sync after a new wake-up or activity.
- LLM provider is swappable: Claude API (the default), AWS Bedrock or Gemini.

## Quick start

You run it on a computer at home, or a home server or NAS, and open it in a
browser on any device on your network.

**You need**
- [Docker](https://docs.docker.com/get-started/get-docker/) with Compose
  (Docker Desktop includes it), on an Intel/AMD or ARM machine
- A Garmin Connect account with a watch's data in it. If it uses two-step
  verification, the app asks for the code Garmin sends you
- A Claude API key from <https://console.anthropic.com/> (paid by use; see
  [What it costs](#what-it-costs)). You can add it later: syncing works without one

**1. Make a folder**, and save this in it as `docker-compose.yml`:

```yaml
services:
  app:
    image: ghcr.io/cmcs/coachmydata:latest
    ports:
      - "5001:5001"
    volumes:
      - ./data:/app/data      # everything the app stores
    environment:
      - PLAIN_HTTP=1          # sign in without HTTPS: home network only
    restart: unless-stopped
    init: true
    mem_limit: 2g
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "5"
```

Or download it, with comments ([compose.quickstart.yml](compose.quickstart.yml)):

```bash
curl -o docker-compose.yml https://raw.githubusercontent.com/cmcs/coachmydata/main/compose.quickstart.yml
```

**2. Start it**, in that folder:

```bash
docker compose up -d
```

**3. Set it up in the browser**: open <http://localhost:5001>, or
`http://<that computer's address>:5001` from another device.
- Choose a password.
- Paste your Claude API key.
- Enter your Garmin email and password. **Connect & Sync Data** fetches the last
  90 days, which can take 5-10 minutes.

Then set a goal and ask the coach for a plan. For older history (up to 3 years,
which takes much longer), use **Full sync**, in the menu at the top of
the page.

Garmin syncs have been run for real on both kinds of machine: Intel/AMD, and ARM (a
Raspberry Pi with 8 GB of memory, where the first sync took under 4 minutes).

**This is basic protection, for one athlete on a home network.** Without HTTPS,
others on the network could read what you send, passwords and keys included.
Whoever opens the site first chooses the password. Don't open it to the internet
like this: see [Beyond your home network](#beyond-your-home-network).

### What it costs

The app itself is free. Model calls are paid to Anthropic from your API key:
each chat reply shows the model and its estimated cost, and **Settings → AI
usage** totals the month by model and feature. Training plans use Opus; chat
defaults to Sonnet, and the Free chat mode uses Gemini's free tier if you add a
Gemini key. The Anthropic Console has your actual bill. With a Claude subscription,
you can chat [from Claude Code](docs/claude-code.md) instead.

### Looking after it

Everything is in the `data` folder next to `docker-compose.yml`. **Back it up, and
keep the backup private:** it holds your stored Garmin password and the key that
opens it (in `data/keys/`). Always keep and restore the folder whole: without that
key, the app won't start.

**To update**, copy the data first. An update can change the database, and an older
version may not be able to read it afterwards:

```bash
docker compose down
cp -r data data-backup-$(date +%F)
docker compose pull
docker compose up -d
```

**Forgotten the password?** Delete `data/password` and open the site again to choose
a new one. That signs out every device, and your data stays. Until you do, anyone
on your network who opens the site first can choose it.

**To stop it**: `docker compose down`. Your data stays.

### Beyond your home network

To open it to the internet, or share it with others, set up both:

- **HTTPS** through Caddy, for a public site or one only on your home network:
  [docs/https.md](docs/https.md)
- **Google sign-in**, which replaces the password and lets you invite people:
  [docs/google-sign-in.md](docs/google-sign-in.md)

## How it works

```
Garmin Connect ──(garmin-givemydata, headless Chromium)──▶ data/garmin/<email>/garmin.db
                                                                  │
React (Vite) ◀──▶ Flask API ◀──▶ app.db (users, goals, plans, chats)
                     │
                     └──▶ Claude ◀──tool calls──▶ coach tools over both databases
```

The coach is given **tools, not pre-digested data**: athlete profile, weekly
summaries, recent load, activities, records, race predictions, rowing sessions,
strength history, volume history, raw SQL, and the plan-editing tools. It
decides what to look at. Tool definitions are in `backend/mcp_tools.py`, handlers
in `backend/mcp_handler.py`. See `CLAUDE.md` for the full list and design rules.

**Getting the data from Garmin**: Garmin's official API is for businesses, so the app
uses [garmin-givemydata](https://github.com/nrvim/garmin-givemydata), an open-source
tool by Alex ([@nrvim](https://github.com/nrvim)). It signs in to Garmin Connect as you
and downloads your data into `garmin.db`. CoachMyData does the rest: the coach and its
tools, training plans and how they adapt, matching runs to the plan, feedback, strength,
rowing, nutrition, weather and terrain, and the app itself.

## Project structure

```
coachmydata/
├── backend/                  Flask API (Python 3.14)
│   ├── app.py                routes, auth, sync, chat
│   ├── models.py             app.db models (SQLAlchemy, migrated with Alembic)
│   ├── password_login.py     the one password, on a server without Google sign-in
│   ├── llm_client.py         picks anthropic_client / bedrock_client / gemini_client
│   ├── mcp_tools.py          coach tool definitions
│   ├── mcp_handler.py        coach tool handlers
│   ├── plan_tools.py         plan-editing tools (plan_handler.py runs them)
│   ├── coach_tools.py        every coach tool, for the chat and for Claude Code
│   ├── mcp_server.py         the coach for Claude Code (/mcp)
│   ├── coaching_prompt.py    coach system prompt, per primary sport
│   ├── plan_generator.py     training plan generation
│   ├── garmin_sync.py        runs garmin-givemydata for an athlete
│   ├── garmin_router.py      queries an athlete's garmin.db
│   ├── garmin_workout.py     builds and pushes watch workouts
│   ├── run_volume.py         running volume
│   ├── row_volume.py         rowing volume
│   ├── rowing.py             erg and water metrics
│   ├── strength.py           strength progression
│   └── test_*.py             pytest suite
├── frontend/                 React + Vite
│   ├── src/components/       Dashboard, plan, activities, volume, chat, settings…
│   └── public/               favicons
├── garmin-givemydata/        Garmin sync tool (submodule: nrvim/garmin-givemydata plus one fix, from a public fork)
├── docs/                     design notes, setup guides, history
├── scripts/
│   ├── dev.sh                dev backend on data-dev/ with dev login
│   ├── pull-prod-data.sh     snapshot one athlete from a server into data-dev/
│   └── deploy-prod.sh        ship, build and restart on a QNAP NAS
├── deploy/                   QNAP Container Station templates
├── start                     (re)start dev backend + frontend together
├── compose.quickstart.yml    the Quick start's one file: the ready-made image, no Caddy
├── docker-compose.yml        app + Caddy, for HTTPS
├── Dockerfile, Dockerfile.caddy, Caddyfile, Caddyfile.route53, Caddyfile.http
└── data/, data-dev/          databases and FIT files (not in git)
```

## Development

To run it from the code, follow [CONTRIBUTING.md](CONTRIBUTING.md#getting-set-up).
Then:

```bash
cd backend && ./venv/bin/python -m pytest      # backend tests, no settings needed
cd frontend && npm run build                    # frontend build
```

Dev runs against `data-dev/` (never `data/`) and signs in as `DEV_LOGIN_EMAIL`
with no Google round trip. The dev login only exists when `FLASK_ENV=development`,
`ALLOW_DEV_LOGIN=1` and the app isn't in a container, and the dev backend then
listens on this machine only.

## Configuration

Every setting is optional. With the Quick start, add them to `docker-compose.yml`
under `environment:`, one per line (`- SYNC_HOOK_TOKEN=...`), and run
`docker compose up -d`. From a clone they live in `.env` (see `.env.example`, which
explains each one) and, for development only, `.env.dev` (see `.env.dev.example`).
After changing `.env`, `docker compose up -d` picks it up; `docker compose restart`
doesn't. The main ones:

| Variable | What it's for |
|----------|---------------|
| `LLM_PROVIDER` | `anthropic` (the default), `bedrock` or `gemini` |
| `CLAUDE_API_KEY`, `PLAN_MODEL` | Claude API key, if not entered in the app (Settings → AI keys, admins); model used for plan generation |
| `ENCRYPTION_KEY` | encrypts stored Garmin passwords; made on first start (in `data/keys/`) if empty. Keep it, never change it |
| `FLASK_SECRET_KEY` | signs login cookies; made on first start (in `data/keys/`) if empty |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google sign-in ([guide](docs/google-sign-in.md)); empty = one password |
| `PLAIN_HTTP` | `1` allows sign-in without HTTPS, on a home network; set in the Quick start's file |
| `SITE_DOMAIN`, `CADDYFILE` | HTTPS through Caddy, or plain HTTP at home ([guide](docs/https.md)) |
| `GEMINI_API_KEY` | optional, and can be entered in the app: Gemini's free tier for the Free chat mode and quick jobs |
| `SYNC_HOOK_TOKEN`, `SYNC_HOOK_EMAIL` | sync hook for home automation; unset turns it off |

## Maintainer notes

The project's own server is a QNAP NAS running the app in Container Station,
deployed from a checkout with `scripts/deploy-prod.sh` (settings in
`deploy/prod.env`, from `deploy/prod.env.example`; details in `DEPLOY.md`). To
work with real data in dev, stop the dev backend and pull one athlete's snapshot
from the server (read-only there):

```bash
scripts/pull-prod-data.sh --email someone@example.com --db-only
```

For that, `ENCRYPTION_KEY` in `.env.dev` must be the server's, or the copied
Garmin password can't be read.

## License

[GNU Affero General Public License v3.0 or later](LICENSE), the same licence as
garmin-givemydata, which CoachMyData bundles. You can use, change and share it freely; if you share a changed version, or run one as a service for
other people, you must make its source available under the same licence.

    CoachMyData: an AI coach for your own Garmin data
    Copyright (C) 2026 Chris McCarthy

    This program is free software: you can redistribute it and/or modify it under
    the terms of the GNU Affero General Public License as published by the Free
    Software Foundation, either version 3 of the License, or (at your option) any
    later version.

    This program is distributed in the hope that it will be useful, but WITHOUT
    ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
    FOR A PARTICULAR PURPOSE. See the GNU Affero General Public License for more
    details.

Third-party code, data and pictures the app bundles or shows, and their licences,
are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Not affiliated with or endorsed by Garmin. Garmin and Garmin Connect are
trademarks of Garmin Ltd. or its subsidiaries.
