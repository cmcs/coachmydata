# CoachMyData

An AI running (and rowing) coach built on your own Garmin data. It syncs
everything from Garmin Connect into a per-athlete SQLite database, and a Claude
coach reads that data through tools to plan training, adapt the plan as life
happens, and answer questions in chat.

Self-hosted: you run it yourself, on your own machine or server, with your own
Claude API key. Your Garmin data is stored in databases on that machine. The coach
sends the parts it needs to the model provider you choose (Claude by default), and
the app sends run coordinates to Open-Meteo for weather and elevation; maps load
from OpenFreeMap.

| Dashboard | An activity | The coach |
|---|---|---|
| [![Dashboard: today's workout and this week's plan](docs/screenshots/dashboard.png)](docs/screenshots/dashboard.png) | [![A tempo run on the map, coloured by pace, with the weather](docs/screenshots/activity.png)](docs/screenshots/activity.png) | [![The coach answering a question in chat](docs/screenshots/coach-chat.png)](docs/screenshots/coach-chat.png) |

*Screenshots use a made-up demo athlete (`scripts/make_demo_data.py`).*

## Built on garmin-givemydata

This app wouldn't exist without
[garmin-givemydata](https://github.com/nrvim/garmin-givemydata) by Alex
([@nrvim](https://github.com/nrvim)): *"It's YOUR data. Take it back."* It does
the hard part, getting everything out of Garmin Connect and into a local SQLite
database, and CoachMyData is built on top of it. If you find this useful, go and
star that project too.

## What it does

**Coaching**
- **Chat with the coach** about anything in your data. Standard (Sonnet 5.6) or
  Premium (Opus 5.6) per chat, with the model and estimated cost on each reply.
  Chats are saved and replayed with their full tool history.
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
- Walks and hikes count as load on the legs, judged by distance on foot.

**Platform**
- Multiple athletes, signing in with Google, each with their own Garmin data. For
  one athlete at home, a password is enough to start.
- Works on phones and iPads, and can be added to the home screen.
- Auto-sync: a home automation (Home Assistant, for example) can trigger a Garmin
  sync after a new wake-up or activity.
- LLM provider is swappable: Claude API (the default), AWS Bedrock or Gemini.

## Quick start

Try it on your own computer first. This runs the development setup, which signs
you in without Google.

**You need**
- Python 3.12 and Node.js (22.12 or later)
- Google Chrome or Chromium: the Garmin sync drives a browser to sign in to
  Garmin Connect
- A Garmin Connect account with a watch's data in it
- A Claude API key from <https://console.anthropic.com/> (paid by use; see
  [What it costs](#what-it-costs))

**1. Get the code**, with garmin-givemydata (a git submodule):

```bash
git clone --recurse-submodules https://github.com/cmcs/coachmydata.git
cd coachmydata
```

**2. Install**:

```bash
cd backend && python3.12 -m venv venv && ./venv/bin/pip install -r requirements.txt && cd ..
cd frontend && npm install && cd ..
```

**3. Settings**: copy the two templates, then fill in the
Claude key in `.env`:

```bash
cp .env.example .env
cp .env.dev.example .env.dev
```

**4. Start it**:

```bash
./start       # backend on localhost:5001, app on http://localhost:5173
```

**5. Sign in and sync**: open <http://localhost:5173> and choose **Sign in as
dev**. The welcome screen asks for your Garmin email and password; **Connect &
Sync Data** fetches the last 90 days. For older history (up to 3 years, which
takes much longer), use **Full sync** from the Sync menu. Then set a goal and ask
the coach for a plan.

Garmin accounts with two-step verification haven't been tried with the in-app
sync yet.

Dev data lives in `data-dev/`; delete it to start again.

### What it costs

The app itself is free. Model calls are paid to Anthropic from your API key:
each chat reply shows the model and its estimated cost, and **Settings → AI
usage** totals the month by model and feature. Training plans use Opus; chat
defaults to Sonnet, and the Free chat mode uses Gemini's free tier if you add a
`GEMINI_API_KEY`. The Anthropic Console has your actual bill.

### Running it for real

To use it from your phone, run it with Docker on a computer or server at home:

1. `cp .env.example .env`, and set `CADDYFILE=Caddyfile.http` in it
2. `docker compose up -d --build`
3. Open `http://<the server's address>` and choose a
   password. The app then asks for your Claude key, unless it's in `.env`.

Changed `.env` later? Run `docker compose up -d` to pick it up;
`docker compose restart` doesn't.

Data lives in `./data`; back it up, and keep the backup private: `data/keys/` in it
holds the key that opens the stored Garmin password. Forgotten the password? Delete
`./data/password` and open the site again to choose a new one. That signs out
every device, and your data stays.

**This is basic protection, for one athlete on a home network.** Without HTTPS,
others on the network could read what you send, passwords included. Whoever opens
the site first, or first after a reset, chooses the password. Don't open the server
to the internet like this. To do that, or to share it with others, set up:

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

## Project structure

```
coachmydata/
├── backend/                  Flask API (Python 3.12)
│   ├── app.py                routes, auth, sync, chat
│   ├── models.py             app.db models (SQLAlchemy, migrated with Alembic)
│   ├── password_login.py     the one password, on a server without Google sign-in
│   ├── llm_client.py         picks anthropic_client / bedrock_client / gemini_client
│   ├── mcp_tools.py          coach tool definitions
│   ├── mcp_handler.py        coach tool handlers
│   ├── plan_tools.py         plan-editing tools (plan_handler.py runs them)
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
├── docker-compose.yml        app + Caddy
├── Dockerfile, Dockerfile.caddy, Caddyfile, Caddyfile.route53, Caddyfile.http
└── data/, data-dev/          databases and FIT files (not in git)
```

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: the Quick start above, then

```bash
cd backend && ./venv/bin/python -m pytest      # backend tests, no settings needed
cd frontend && npm run build                    # frontend build
```

Dev runs against `data-dev/` (never `data/`) and signs in as `DEV_LOGIN_EMAIL`
with no Google round trip. The dev login only exists when `FLASK_ENV=development`,
`ALLOW_DEV_LOGIN=1` and the app isn't in a container, and the dev backend then
listens on this machine only.

## Configuration

Settings live in `.env` (see `.env.example`, which explains each one) and, for
development only, `.env.dev` (see `.env.dev.example`). The main ones:

| Variable | What it's for |
|----------|---------------|
| `LLM_PROVIDER` | `anthropic` (the default), `bedrock` or `gemini` |
| `CLAUDE_API_KEY`, `PLAN_MODEL` | Claude API key, if not entered in the app (Settings → AI keys, admins); model used for plan generation |
| `ENCRYPTION_KEY` | encrypts stored Garmin passwords; made on first start (in `data/keys/`) if empty. Keep it, never change it |
| `FLASK_SECRET_KEY` | signs login cookies; made on first start (in `data/keys/`) if empty |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google sign-in ([guide](docs/google-sign-in.md)); empty = one password |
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
garmin-givemydata, which CoachMyData bundles and builds on. You can use, change
and share it freely; if you share a changed version, or run one as a service for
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
