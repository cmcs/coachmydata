# Contributing to CoachMyData

Thanks for wanting to help. Bug reports, ideas and pull requests are all welcome.

## Getting set up

This runs the app from the code, with a dev login instead of a password or Google.

**You need** Python 3.14, Node.js (22.12 or later), and Google Chrome or Chromium:
the Garmin sync drives a browser to sign in to Garmin Connect. For the coach, a
Claude API key.

**1. Get the code**, with garmin-givemydata (a git submodule):

```bash
git clone --recurse-submodules https://github.com/cmcs/coachmydata.git
cd coachmydata
```

**2. Install**:

```bash
cd backend && python3.14 -m venv venv && ./venv/bin/pip install -r requirements.txt && cd ..
cd frontend && npm install && cd ..
```

**3. Settings**: copy the two templates, then fill in the Claude key in `.env`:

```bash
cp .env.example .env
cp .env.dev.example .env.dev
```

**4. Start it**:

```bash
./start       # backend on localhost:5001, app on http://localhost:5173
```

Open <http://localhost:5173> and choose **Sign in as dev**. Port 5001 is also the
Quick start's: stop that first if it's running on the same computer.

Dev data lives in `data-dev/`; delete it to start again.

You need a Garmin account for real data. Most of the code can be worked on with the
tests alone, or with the made-up demo athlete: `backend/venv/bin/python
scripts/make_demo_data.py` writes `data-demo/`, and its docstring shows how to run
the app on it.
The image shows the same athlete when started with `DEMO=1` (`backend/start.sh`).

## Before you open a pull request

```bash
cd backend && ./venv/bin/python -m pytest      # needs no settings or data
cd frontend && npm run build
```

CI runs both on every push and pull request. Add or update tests for what you
change: the backend tests sit next to the code (`backend/test_*.py`) and use
in-memory databases or small fixtures, never real Garmin data or model calls.

Keep pull requests to one change, and say in the description what it changes for
the athlete and how you checked it.

## How the app is meant to work

`CLAUDE.md` describes every part of the app in detail; it's written for AI
coding assistants but reads fine for people. The rules that matter most:

1. **Coaching decisions belong to the model.** Volume progression, paces and
   periodization are the coach's call, not code. Code supplies data and enforces
   safety rails (for example the minimum calorie target), nothing more.
2. **The coach finds data through tools.** Don't pre-digest data into prompts:
   add or improve a tool (`backend/mcp_tools.py`, `backend/mcp_handler.py`).
3. **Several athletes, one server.** Each athlete has their own Garmin database
   under `data/garmin/<email>/`; never mix them.
4. **Garmin's database belongs to garmin-givemydata.** The app only reads
   `garmin.db`. Anything the app adds about an activity goes in `app.db`, keyed by
   user and Garmin activity id.
5. **The model provider is swappable.** Claude, Bedrock and Gemini clients share
   one interface (`backend/llm_client.py`); log every model call through
   `ai_usage.tagged(...)` so its cost shows in Settings → AI usage.

Changes to the Garmin sync itself (fetching, the browser sign-in, garmin.db's
tables) belong upstream in
[garmin-givemydata](https://github.com/nrvim/garmin-givemydata).

## Database changes

`app.db` is migrated with Alembic (`backend/alembic/`). Add a migration for any
model change (`./venv/bin/alembic revision -m "..."` in `backend/`). `./start`
and the Docker container apply pending migrations before the app starts.

## The container image

A version tag publishes it (`.github/workflows/release.yml`). A pull request that
changes how it's made builds it on Intel and ARM and checks it without publishing.
With Docker, you can run the same check:

```bash
docker build -t coachmydata:test . && scripts/check-image.sh coachmydata:test
```

## Licence

CoachMyData is licensed under the [GNU AGPL v3.0 or later](LICENSE). By
contributing, you agree that your contribution is licensed under the same terms.
Only contribute code you wrote or have the right to share under it, and list any
third-party code, data or pictures you add in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
