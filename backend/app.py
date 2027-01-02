"""
CoachMyData - Flask API
"""
from flask import Flask, request, jsonify, session, abort, send_from_directory, redirect, url_for
from flask_cors import CORS
from werkzeug.middleware.proxy_fix import ProxyFix
from dotenv import load_dotenv
import os
import sys
import hmac
import json
from datetime import datetime
from pathlib import Path

from server_keys import flask_secret_key

# Load environment variables
load_dotenv()

# /.dockerenv is a kernel-visible fact no .env copy can forge — the anchor for the
# dev-login guard below (see DEV_LOGIN_ENABLED).
IN_CONTAINER = Path('/.dockerenv').exists()

# Initialize Flask app
app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
# Signs the login cookies. Never a fixed default: this code is public, so anyone
# could forge a login on a server running with one
app.config['SECRET_KEY'] = flask_secret_key()
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
# The largest upload is a food photo, resized in the browser to 1568 px (about 1-2 MB as base64)
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024
# IN_CONTAINER first: a leaked FLASK_ENV must never downgrade prod cookies to insecure.
# The one way out is asking for plain HTTP, for a home network: PLAIN_HTTP=1, or the
# plain HTTP Caddyfile (docs/https.md).
PLAIN_HTTP = os.getenv('PLAIN_HTTP') == '1' or os.getenv('CADDYFILE') == 'Caddyfile.http'
app.config['SESSION_COOKIE_SECURE'] = not PLAIN_HTTP and (
    IN_CONTAINER or os.getenv('FLASK_ENV') != 'development')
CORS(app, supports_credentials=True, origins=[
    'http://localhost:5173',
    'http://localhost:3000',
])


@app.after_request
def protect_browser(response):
    """Browser hardening, here so it's there with any proxy or none. Caddy adds
    Strict-Transport-Security where there's HTTPS. No Content-Security-Policy
    beyond framing yet: the map (MapLibre, OpenFreeMap tiles) and Garmin's avatar
    images would need testing against one"""
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Content-Security-Policy'] = "frame-ancestors 'none'"
    return response


# Google OAuth. Without both settings, sign-in is one password (password_login.py)
GOOGLE_ENABLED = bool((os.getenv('GOOGLE_CLIENT_ID') or '').strip()
                      and (os.getenv('GOOGLE_CLIENT_SECRET') or '').strip())
from authlib.integrations.flask_client import OAuth
oauth = OAuth(app)
oauth.register(
    name='google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'},
)

# Import after Flask app created
from database import init_db, get_db, SessionLocal, DATABASE_URL
from models import User, UserSettings, SyncJob, Invite
from crypto import encrypt_password
import garmin_code
import garmin_key
from garmin_sync import GarminSync
from sync_start import code_needed, running_sync, start_sync
from version import VERSION
import ai_keys
import ai_usage
import garmin_profile
from ai_setup import AISetupError
from errors import UserError, server_error
import password_login
from paths import data_dir, garmin_db_for, garmin_dir_for

# Initialize database (will be called on first request or explicitly)
db_initialized = False

def ensure_db():
    """Ensure database is initialized"""
    global db_initialized
    if not db_initialized:
        init_db()
        db_initialized = True


# =============================================================================
# Dev login — deliberately NOT reachable in production. Three independent
# locks must all hold; production fails all three:
#   1. not running in a container (prod is the only container deploy)
#   2. FLASK_ENV == 'development'
#   3. an explicit ALLOW_DEV_LOGIN=1 opt-in, present in no prod artifact
# When any fails, the route below is simply never added to Flask's URL map,
# so it 404s like any unknown path — there is no request shape, header, or
# later env mutation that can reach it.
# =============================================================================

DEV_LOGIN_EMAIL = (os.getenv('DEV_LOGIN_EMAIL') or '').strip().lower()


def _dev_login_enabled() -> bool:
    if IN_CONTAINER:
        return False
    if os.getenv('FLASK_ENV') != 'development':
        return False
    if os.getenv('ALLOW_DEV_LOGIN') != '1':
        return False
    return bool(DEV_LOGIN_EMAIL)


DEV_LOGIN_ENABLED = _dev_login_enabled()

# Auditable from `docker compose logs` in both modes.
print(f"[boot] FLASK_ENV={os.getenv('FLASK_ENV')!r} container={IN_CONTAINER} "
      f"DATA_DIR={data_dir()} DATABASE_URL={DATABASE_URL} dev_login={DEV_LOGIN_ENABLED}",
      file=sys.stderr, flush=True)
if DEV_LOGIN_ENABLED:
    print(f"[boot] ⚠️  DEV LOGIN ENABLED as {DEV_LOGIN_EMAIL} — never run this exposed",
          file=sys.stderr, flush=True)


# =============================================================================
# Auth helpers
# =============================================================================

def sign_in_mode():
    """'google', else 'dev' (the dev login), else 'password' (password_login.py)"""
    if GOOGLE_ENABLED:
        return 'google'
    return 'dev' if DEV_LOGIN_ENABLED else 'password'


def get_current_user():
    """Return the logged-in User or None."""
    user_id = session.get('user_id')
    if not user_id:
        return None
    # A password login lasts as long as that password: a reset signs out every
    # device, and so does moving to Google
    if sign_in_mode() == 'password':
        if not session.get('password') or session['password'] != password_login.fingerprint():
            return None
    elif session.get('password'):
        return None
    db = SessionLocal()
    try:
        return db.query(User).filter(User.id == user_id).first()
    finally:
        db.close()


def require_auth():
    """Return current user or abort 401."""
    user = get_current_user()
    if not user:
        abort(401, description="Not authenticated")
    return user


# =============================================================================
# Auth Endpoints
# =============================================================================

@app.route('/api/auth/me', methods=['GET'])
def auth_me():
    ensure_db()
    user = get_current_user()
    if not user:
        return jsonify({'authenticated': False}), 401
    return jsonify({
        'authenticated': True,
        'user': {'id': user.id, 'email': user.email, 'name': user.name,
                 'is_admin': bool(user.is_admin),
                 'sign_in': sign_in_mode(), 'plain_http': PLAIN_HTTP, 'version': VERSION,
                 **garmin_profile.summary(user.email)},
    })


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    session.clear()
    return jsonify({'ok': True})


@app.route('/api/auth/google')
def auth_google():
    ensure_db()
    redirect_uri = url_for('auth_google_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@app.route('/api/auth/callback/google')
def auth_google_callback():
    ensure_db()
    token = oauth.google.authorize_access_token()
    user_info = token.get('userinfo')
    email = user_info['email'].lower()
    name = user_info.get('name', email.split('@')[0])

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            # A new account only for an invited email (Settings → Users). On a
            # fresh install (no users yet) the first sign-in gets in as admin
            first = db.query(User).count() == 0
            invite = db.get(Invite, email)
            if not invite and not first:
                print(f"[auth] sign-in refused, not invited: {email}", file=sys.stderr)
                return redirect('/?login_error=not_invited')
            user = User(email=email, name=name, is_admin=first)
            db.add(user)
            if invite:
                db.delete(invite)
        user.last_login = datetime.utcnow()
        db.commit()
        db.refresh(user)

        session.pop('password', None)  # from before the move to Google
        session['user_id'] = user.id
        session.permanent = True
        return redirect('/')
    finally:
        db.close()


@app.route('/api/auth/config', methods=['GET'])
def auth_config():
    """Public. Tells the SPA which sign-in affordances to render. In production
    this always reports dev_login: false — see DEV_LOGIN_ENABLED above."""
    password = None
    if sign_in_mode() == 'password':
        ensure_db()
        db = SessionLocal()
        try:
            password = password_login.status(db)
        finally:
            db.close()
    return jsonify({
        'google': GOOGLE_ENABLED,
        'password': password,
        'plain_http': PLAIN_HTTP,
        'dev_login': DEV_LOGIN_ENABLED,
        'dev_login_email': DEV_LOGIN_EMAIL if DEV_LOGIN_ENABLED else None,
    })


def _password_sign_in(action):
    """Run a password_login action and sign its account in"""
    if sign_in_mode() != 'password':
        abort(404)
    ensure_db()
    db = SessionLocal()
    try:
        data = request.get_json(silent=True)
        user = action(db, data if isinstance(data, dict) else {})
        user.last_login = datetime.utcnow()
        db.commit()
        session.clear()
        session['user_id'] = user.id
        session['password'] = password_login.fingerprint()
        session.permanent = True
        return jsonify({'authenticated': True})
    except password_login.PasswordError as e:
        return jsonify({'error': str(e)}), e.status
    finally:
        db.close()


@app.route('/api/auth/password', methods=['POST'])
def auth_password():
    return _password_sign_in(lambda db, data: password_login.sign_in(db, data.get('password')))


@app.route('/api/auth/password/setup', methods=['POST'])
def auth_password_setup():
    return _password_sign_in(
        lambda db, data: password_login.set_password(db, data.get('password'), data.get('email')))


if DEV_LOGIN_ENABLED:

    @app.route('/api/auth/dev-login', methods=['POST'])
    def auth_dev_login():
        """Credential-free sign-in for local dev. No Google, no body/params —
        mirrors the User construction in auth_google_callback() exactly, so
        identity semantics stay in one shape. Also the future Playwright hook:
        a plain POST establishes a session in one request."""
        ensure_db()
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.email == DEV_LOGIN_EMAIL).first()
            if not user:
                user = User(email=DEV_LOGIN_EMAIL,
                            name=os.getenv('DEV_LOGIN_NAME') or DEV_LOGIN_EMAIL.split('@')[0])
                db.add(user)
            user.last_login = datetime.utcnow()
            db.commit()
            db.refresh(user)

            session.pop('password', None)
            session['user_id'] = user.id
            session.permanent = True
            return jsonify({'authenticated': True,
                            'user': {'id': user.id, 'email': user.email, 'name': user.name}})
        finally:
            db.close()


# =============================================================================
# Setup & Sync Endpoints
# =============================================================================

def _has_garmin_data(user):
    """Whether a sync has saved anything yet. garmin.db is there, with empty
    tables, from the start of the first one"""
    import sqlite3
    path = garmin_db_for(user.email)
    if not path.exists():
        return False
    try:
        conn = sqlite3.connect(f'{path.as_uri()}?mode=ro', uri=True)
        try:
            return any(conn.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
                       for table in ('activity', 'daily_summary'))
        finally:
            conn.close()
    except sqlite3.Error:  # tables not made yet
        return False


@app.route('/api/setup/status', methods=['GET'])
def setup_status():
    """Check if user has completed setup"""
    ensure_db()
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        needs_setup = settings is None or not settings.garmin_password_encrypted
        has_data = settings is not None and _has_garmin_data(user)

        return jsonify({
            'needs_setup': needs_setup,
            'has_data': has_data,
            # Asked before Garmin, and not again once that's connected
            'needs_ai_key': needs_setup and bool(user.is_admin) and ai_keys.missing(),
            # The progress screen shows until the first sync has saved something
            'first_sync': not has_data and running_sync(db, user.id) is not None,
            'user': {
                'email': user.email,
                'name': user.name
            }
        })
    finally:
        db.close()


@app.route('/api/setup/configure', methods=['POST'])
def setup_configure():
    """Configure Garmin credentials and start initial sync"""
    db = SessionLocal()
    try:
        data = request.json
        garmin_email = data.get('garmin_email')
        garmin_password = data.get('garmin_password')

        if not garmin_email or not garmin_password:
            return jsonify({'error': 'Email and password required'}), 400

        user = require_auth()

        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings:
            settings = UserSettings(
                user_id=user.id,
                garmin_email=garmin_email,
                garmin_password_encrypted=encrypt_password(garmin_password),
                garmin_data_dir=str(garmin_dir_for(user.email))
            )
            db.add(settings)
        else:
            settings.garmin_email = garmin_email
            settings.garmin_password_encrypted = encrypt_password(garmin_password)

        db.commit()

        sync_job = SyncJob(
            user_id=user.id,
            status='pending',
            started_at=datetime.utcnow()
        )
        db.add(sync_job)
        db.commit()
        db.refresh(sync_job)

        garmin_sync = GarminSync(user, settings, db)
        garmin_sync.setup_user_directory()
        garmin_sync.sync_async(days=90, sync_job_id=sync_job.id, first=True)

        return jsonify({'success': True, 'sync_job_id': sync_job.id, 'message': 'Sync started'})

    except Exception as e:
        db.rollback()
        return server_error(e)
    finally:
        db.close()


@app.route('/api/sync/status', methods=['GET'])
def sync_status():
    """Get current sync status"""
    db = SessionLocal()
    try:
        user = require_auth()

        sync_job = db.query(SyncJob).filter(
            SyncJob.user_id == user.id
        ).order_by(SyncJob.started_at.desc()).first()

        if not sync_job:
            return jsonify({'status': 'none'})

        return jsonify({
            'id': sync_job.id,
            'status': sync_job.status,
            'progress': sync_job.progress,
            'progress_message': sync_job.progress_message,
            'started_at': sync_job.started_at.isoformat() if sync_job.started_at else None,
            'completed_at': sync_job.completed_at.isoformat() if sync_job.completed_at else None,
            'error_message': sync_job.error_message,
            # With a Garmin key: its data is in while the browser gets the rest,
            # and what to say when that part failed
            'data_ready': sync_job.data_ready,
            'browser_error': garmin_code.with_key(sync_job.browser_error) if sync_job.browser_error else None,
            'records_synced': sync_job.records_synced,
            'running': running_sync(db, user.id) is not None,
            # Garmin's two-step code: needed | checking | rejected while this sync waits for it
            'garmin_code': getattr(garmin_code.waiting(sync_job.id), 'state', None),
            'code_needed': code_needed(db, user.id),
            'has_data': _has_garmin_data(user)
        })
    finally:
        db.close()


@app.route('/api/sync/code', methods=['POST'])
def sync_code():
    """Garmin's two-step code, for the signed-in athlete's running sync"""
    db = SessionLocal()
    try:
        user = require_auth()
        job = running_sync(db, user.id)
        garmin_code.submit(job and job.id, (request.get_json(silent=True) or {}).get('code'))
        return jsonify({'success': True})
    except UserError as e:
        return jsonify({'error': str(e)}), 400
    finally:
        db.close()


@app.route('/api/sync/trigger', methods=['POST'])
def trigger_sync():
    """Manually trigger a sync"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'Setup required'}), 400

        data = request.json or {}
        return jsonify(start_sync(db, user, settings,
                                  days=data.get('days', None),
                                  full=data.get('full', False),
                                  force=data.get('force', False)))

    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/hooks/sync', methods=['POST'])
def hook_sync():
    """Start a sync for SYNC_HOOK_EMAIL; called by Home Assistant on wake or a new activity"""
    token = os.getenv('SYNC_HOOK_TOKEN')
    if not token:
        abort(404)
    if not hmac.compare_digest(request.headers.get('Authorization', ''), f'Bearer {token}'):
        abort(401)

    reason = (request.get_json(silent=True) or {}).get('reason', 'hook')
    db = SessionLocal()
    try:
        email = (os.getenv('SYNC_HOOK_EMAIL') or '').strip().lower()
        user = db.query(User).filter(User.email == email).first()
        settings = user and db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings:
            return jsonify({'error': 'No set-up user for SYNC_HOOK_EMAIL'}), 400

        result = start_sync(db, user, settings, automatic=True)
        print(f"[sync-hook] reason={reason} user={user.id} -> {result}", file=sys.stderr, flush=True)
        return jsonify(result)
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/training-report', methods=['GET'])
def get_training_report():
    """Generate a formatted training report for clipboard-to-Gemini workflow."""
    from training_report import generate_report
    from pathlib import Path

    user = require_auth()
    db = SessionLocal()
    try:
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings:
            return jsonify({'error': 'Garmin data directory not configured'}), 400
        garmin_db = garmin_db_for(user.email)
        if not garmin_db.exists():
            return jsonify({'error': 'Garmin database not found — sync first'}), 400
        report = generate_report(str(garmin_db))
        return jsonify({'report': report})
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


# =============================================================================
# Optional sessions (strength / mobility / cross-training under today's workout)
# =============================================================================

def _own_optional_session(db, user, session_id):
    from models import OptionalSession
    return db.query(OptionalSession).filter(OptionalSession.id == session_id,
                                            OptionalSession.user_id == user.id).first()


@app.route('/api/optional-session/today', methods=['GET'])
def optional_session_today():
    """Today's optional session, generated on first request of the day"""
    import optional_session
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings or not garmin_db_for(user.email).exists():
            return jsonify({'session': None})
        session = optional_session.suggestion_for(db, user, settings)
        return jsonify({'session': optional_session.to_dict(db, user, session)})
    except Exception as e:
        # Optional by nature: a failure here hides the card, never the dashboard
        import traceback
        traceback.print_exc()
        return jsonify({'session': None})
    finally:
        db.close()


@app.route('/api/exercise-guide', methods=['GET'])
def exercise_guide_view():
    """How to do one exercise (cues and a picture), for the optional session
    card's panel: a lookup, never a model call. {'guide': None} while the name
    isn't mapped yet"""
    import exercise_guide
    db = SessionLocal()
    try:
        require_auth()
        name = (request.args.get('name') or '').strip()
        if not name:
            return jsonify({'error': 'name is required'}), 400
        return jsonify({'guide': exercise_guide.view(db, name)})
    finally:
        db.close()


@app.route('/api/exercise-guide/ask', methods=['POST'])
def exercise_guide_ask():
    """A quick question about one exercise, answered by Gemini's free tier
    in the how-to panel. Not saved"""
    import exercise_guide
    db = SessionLocal()
    try:
        user = require_auth()
        body = request.get_json(silent=True) or {}
        name = (body.get('name') or '').strip()
        question = (body.get('question') or '').strip()[:500]
        if not name or not question:
            return jsonify({'error': 'name and question are required'}), 400
        try:
            answer = exercise_guide.ask(db, user.id, name, question, note=(body.get('note') or None))
        except exercise_guide.AskUnavailable as e:
            return jsonify({'error': str(e)}), 503
        except Exception as e:
            import traceback
            traceback.print_exc()
            return jsonify({'error': f'No answer this time ({e.__class__.__name__}): try the coach chat'}), 502
        return jsonify({'answer': answer})
    finally:
        db.close()


@app.route('/api/exercise-images/<path:filename>', methods=['GET'])
def exercise_image(filename):
    """A library picture copied into the data folder by exercise_guide.py"""
    import exercise_guide
    require_auth()
    response = send_from_directory(exercise_guide.images_dir(), filename)
    response.cache_control.max_age = 30 * 24 * 3600
    response.cache_control.private = True
    return response


@app.route('/api/volume', methods=['GET'])
def volume():
    """Running volume, or rowing volume with ?sport=rowing, for the Dashboard
    card and the Activities → Volume charts"""
    import sqlite3
    from datetime import date, timedelta
    from models import TrainingPlan
    import run_volume
    import row_volume
    db = SessionLocal()
    try:
        user = require_auth()
        path = garmin_db_for(user.email)
        if not path.exists():
            return jsonify({'error': 'No Garmin data synced yet'}), 404
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            if request.args.get('sport') == 'rowing':
                data = row_volume.row_volume(conn, date.today())
            else:
                data = run_volume.run_volume(conn, date.today())
        finally:
            conn.close()

        # The weekly chart shades the active plan's weeks
        plan = db.query(TrainingPlan).filter(
            TrainingPlan.user_id == user.id, TrainingPlan.status == 'active').first()
        data['plan'] = None
        if plan and plan.start_date and plan.total_weeks:
            start = plan.start_date.date()
            data['plan'] = {'start': start.isoformat(),
                            'end': (start + timedelta(weeks=plan.total_weeks, days=-1)).isoformat()}
        return jsonify(data)
    finally:
        db.close()


@app.route('/api/recovery-trends', methods=['GET'])
def recovery_trends():
    """HRV, overnight HR, resting HR, sleep score and training load for the
    last `days` nights (default 365, at most 3 years), for the Health page"""
    import sqlite3
    from datetime import date
    import recovery_trends as trends
    user = require_auth()
    days = request.args.get('days', 365, type=int)
    if not 1 <= days <= 1095:
        return jsonify({'error': 'days must be 1 to 1095'}), 400
    path = garmin_db_for(user.email)
    if not path.exists():
        return jsonify({'error': 'No Garmin data synced yet'}), 404
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return jsonify(trends.recovery_trends(conn, date.today(), days=days))
    finally:
        conn.close()


@app.route('/api/weight-history', methods=['GET'])
def weight_history():
    """Every weigh-in and monthly averages, for the Health page's weight chart"""
    import sqlite3
    import body_metrics
    user = require_auth()
    path = garmin_db_for(user.email)
    if not path.exists():
        return jsonify({'error': 'No Garmin data synced yet'}), 404
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return jsonify(body_metrics.weight_history(conn))
    finally:
        conn.close()


# =============================================================================
# Nutrition
# =============================================================================

def _nutrition_conn(user):
    """garmin.db read-only, or None before the first sync (food logging still works)"""
    import sqlite3
    path = garmin_db_for(user.email)
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True) if path.exists() else None


def _nutrition(fn):
    """Run fn(db, conn, user, today) and turn bad input into a 400"""
    from datetime import date
    import nutrition
    user = require_auth()
    db = SessionLocal()
    conn = _nutrition_conn(user)
    try:
        return fn(db, conn, user, date.today())
    except nutrition.TargetError as e:
        return jsonify({'error': str(e)}), 400
    except LookupError as e:
        return jsonify({'error': str(e).strip("'")}), 404
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    finally:
        db.close()
        if conn:
            conn.close()


@app.route('/api/nutrition/day', methods=['GET'])
def nutrition_day():
    """The Nutrition tab's Today view, for ?date= (default today)"""
    import nutrition
    return _nutrition(lambda db, conn, user, today: jsonify(
        nutrition.day_view(db, conn, user.id, request.args.get('date') or today, today)))


@app.route('/api/nutrition/week', methods=['GET'])
def nutrition_week():
    """Intake vs expenditure, weight and training by day, for the Weekly view"""
    import nutrition

    def run(db, conn, user, today):
        days = max(7, min(int(request.args.get('days', 28)), 90))
        data = nutrition.energy_balance(db, conn, user.id, today, days)
        data['summary'] = nutrition.nutrition_summary(db, conn, user.id, today, 7)
        progress = nutrition.weight_progress(db, conn, user.id, today, days)
        progress.pop('series')
        data['weight'] = progress
        return jsonify(data)
    return _nutrition(run)


@app.route('/api/nutrition/entries', methods=['POST'])
def nutrition_add_entries():
    """Log items as one meal: {date, meal_time, items, source}"""
    import nutrition

    def run(db, conn, user, today):
        data = request.json or {}
        entries = nutrition.add_items(db, user.id, data.get('items') or [], data.get('date') or today,
                                      data.get('meal_time'), source=data.get('source') or 'manual')
        return jsonify({'entries': [nutrition.entry_dict(e) for e in entries]})
    return _nutrition(run)


@app.route('/api/nutrition/entries/<entry_id>', methods=['PUT', 'DELETE'])
def nutrition_entry(entry_id):
    """Edit one entry, or delete it (?meal=1 deletes everything logged with it)"""
    import nutrition

    def run(db, conn, user, today):
        if request.method == 'DELETE':
            n = nutrition.delete_entry(db, user.id, entry_id, whole_meal=request.args.get('meal') == '1')
            return jsonify({'deleted': n})
        e = nutrition.update_entry(db, user.id, entry_id, request.json or {})
        return jsonify({'entry': nutrition.entry_dict(e)})
    return _nutrition(run)


@app.route('/api/nutrition/repeat', methods=['POST'])
def nutrition_repeat():
    """Copy a meal from one day to another: {meal_time, from_date, to_date}"""
    import nutrition

    def run(db, conn, user, today):
        data = request.json or {}
        entries = nutrition.repeat_meal(db, user.id, data.get('meal_time'), data.get('from_date'),
                                        data.get('to_date') or today)
        return jsonify({'entries': [nutrition.entry_dict(e) for e in entries]})
    return _nutrition(run)


def _country(user):
    from models import country_for
    db = SessionLocal()
    try:
        return country_for(db, user.id)
    finally:
        db.close()


@app.route('/api/nutrition/parse', methods=['POST'])
def nutrition_parse():
    """Estimate items and macros from free text and/or a photo (a data: URL
    of a nutrition label or the food). Nothing is saved, the photo included."""
    import food_parse
    try:
        user = require_auth()
        data = request.json or {}
        with ai_usage.tagged(ai_usage.FOOD, user.id, detail='photo' if data.get('image') else 'text'):
            return jsonify(food_parse.estimate(data.get('text'), data.get('image'), _country(user)))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/nutrition/foods', methods=['GET', 'POST'])
def nutrition_foods():
    """The ingredient library (?q= searches it), or add an ingredient"""
    import food_library as lib

    def run(db, conn, user, today):
        if request.method == 'POST':
            f = lib.save_food(db, user.id, request.json or {})
            return jsonify({'food': lib.food_dict(f)})
        found = lib.foods(db, user.id, request.args.get('q'))
        return jsonify({'foods': [lib.food_dict(f) for f in found]})
    return _nutrition(run)


@app.route('/api/nutrition/foods/<food_id>', methods=['PUT', 'DELETE'])
def nutrition_food(food_id):
    """Correct an ingredient, or remove it (archived if anything uses it)"""
    import food_library as lib

    def run(db, conn, user, today):
        if request.method == 'DELETE':
            return jsonify({'result': lib.remove_food(db, user.id, food_id)})
        f = lib.save_food(db, user.id, request.json or {}, food_id=food_id)
        return jsonify({'food': lib.food_dict(f)})
    return _nutrition(run)


@app.route('/api/nutrition/foods/estimate', methods=['POST'])
def nutrition_food_estimate():
    """An ingredient read off a label photo or estimated from its name, per
    100 g/ml with portions. Nothing is saved, the photo included."""
    import food_parse
    try:
        user = require_auth()
        data = request.json or {}
        with ai_usage.tagged(ai_usage.FOOD, user.id,
                             detail='ingredient_photo' if data.get('image') else 'ingredient'):
            return jsonify({'food': food_parse.estimate_food(data.get('text'), data.get('image'), _country(user))})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/nutrition/meals', methods=['GET', 'POST'])
def nutrition_add_meal():
    """The saved meals, or save one: {name, meal_time, components}"""
    import food_library as lib

    def run(db, conn, user, today):
        if request.method == 'GET':
            return jsonify({'meals': [lib.meal_dict(db, user.id, m) for m in lib.meals(db, user.id)]})
        data = request.json or {}
        m = lib.save_meal(db, user.id, data.get('name'), data.get('components'), data.get('meal_time'))
        return jsonify({'meal': lib.meal_dict(db, user.id, m)})
    return _nutrition(run)


@app.route('/api/nutrition/meals/<meal_id>', methods=['PUT', 'DELETE'])
def nutrition_meal(meal_id):
    import food_library as lib

    def run(db, conn, user, today):
        if request.method == 'DELETE':
            m = lib.owned_meal(db, user.id, meal_id)
            if not m:
                raise LookupError('Meal not found')
            db.delete(m)
            db.commit()
            return jsonify({'deleted': 1})
        data = request.json or {}
        m = lib.save_meal(db, user.id, data.get('name'), data.get('components'), data.get('meal_time'),
                          meal_id=meal_id)
        return jsonify({'meal': lib.meal_dict(db, user.id, m)})
    return _nutrition(run)


@app.route('/api/nutrition/meals/<meal_id>/log', methods=['POST'])
def nutrition_log_meal(meal_id):
    import food_library as lib
    import nutrition

    def run(db, conn, user, today):
        data = request.json or {}
        entries = lib.log_meal(db, user.id, meal_id, data.get('date') or today, data.get('meal_time'))
        return jsonify({'entries': [nutrition.entry_dict(e) for e in entries]})
    return _nutrition(run)


@app.route('/api/nutrition/supplements/<food_id>', methods=['POST', 'DELETE'])
def nutrition_supplement(food_id):
    """Tick (POST) or untick (DELETE) a supplement for ?date= (default today)"""
    import nutrition

    def run(db, conn, user, today):
        nutrition.take_supplement(db, user.id, food_id, request.args.get('date') or today,
                                  taken=request.method == 'POST')
        return jsonify({'ok': True})
    return _nutrition(run)


@app.route('/api/nutrition/targets', methods=['GET', 'POST'])
def nutrition_targets():
    """The current targets and the rails they're checked against, or set new ones"""
    import nutrition

    def run(db, conn, user, today):
        if request.method == 'POST':
            data = dict(request.json or {})
            reason = data.pop('reason', None)
            effective = data.pop('effective_date', None)
            nutrition.set_targets(db, conn, user.id, today, data, set_by='athlete',
                                  reason=reason, effective_date=effective)
        return jsonify({'target': nutrition.target_dict(nutrition.target_on(db, user.id, today)),
                        'rails': nutrition.rails(db, conn, user.id, today)})
    return _nutrition(run)


@app.route('/api/nutrition/export.csv', methods=['GET'])
def nutrition_export():
    """Every food entry as CSV"""
    import nutrition
    from flask import Response

    def run(db, conn, user, today):
        return Response(nutrition.export_csv(db, user.id), mimetype='text/csv',
                        headers={'Content-Disposition': f'attachment; filename=food-log-{today}.csv'})
    return _nutrition(run)


@app.route('/api/optional-session/<session_id>/dismiss', methods=['POST'])
def optional_session_dismiss(session_id):
    import optional_session
    db = SessionLocal()
    try:
        user = require_auth()
        session = _own_optional_session(db, user, session_id)
        if not session:
            return jsonify({'error': 'Not found'}), 404
        try:
            optional_session.dismiss(session, (request.get_json(silent=True) or {}).get('reason'))
        except ValueError as e:
            return jsonify({'error': str(e)}), 400
        db.commit()
        return jsonify({'session': optional_session.to_dict(db, user, session)})
    finally:
        db.close()


@app.route('/api/optional-session/<session_id>/check', methods=['POST'])
def optional_session_check(session_id):
    """Tick or untick one exercise ({index, checked}). `analyse` says the card
    should ask for the coach's note next (everything ticked, no note yet)."""
    import llm_client
    import optional_session
    db = SessionLocal()
    try:
        user = require_auth()
        session = _own_optional_session(db, user, session_id)
        if not session:
            return jsonify({'error': 'Not found'}), 404
        data = request.get_json(silent=True) or {}
        try:
            optional_session.set_checked(session, int(data.get('index')), bool(data.get('checked', True)))
        except (TypeError, ValueError) as e:
            return jsonify({'error': str(e)}), 400
        db.commit()
        analyse = (optional_session.all_ticked(session) and not session.analysis
                   and llm_client.get_free_chat_client() is not None)
        return jsonify({'session': optional_session.to_dict(db, user, session), 'analyse': analyse})
    finally:
        db.close()


@app.route('/api/optional-session/<session_id>/analysis', methods=['POST'])
def optional_session_analysis(session_id):
    """The coach's note on a fully ticked-off session (Gemini free tier; none
    if Gemini is unavailable)"""
    import optional_session
    db = SessionLocal()
    try:
        user = require_auth()
        session = _own_optional_session(db, user, session_id)
        if not session:
            return jsonify({'error': 'Not found'}), 404
        optional_session.analyse(db, user, session)
        db.commit()
        return jsonify({'session': optional_session.to_dict(db, user, session)})
    finally:
        db.close()


@app.route('/api/optional-session/<session_id>/regenerate', methods=['POST'])
def optional_session_regenerate(session_id):
    import optional_session
    db = SessionLocal()
    try:
        user = require_auth()
        session = _own_optional_session(db, user, session_id)
        if not session:
            return jsonify({'error': 'Not found'}), 404
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        fresh = optional_session.regenerate(db, user, settings, session)
        return jsonify({'session': optional_session.to_dict(db, user, fresh)})
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/optional-session/<session_id>/send-to-garmin', methods=['POST'])
def optional_session_send_to_garmin(session_id):
    """Upload a strength session to Garmin Connect and schedule it on its day"""
    from garmin_workout import build_strength_payload
    from garmin_connect_api import push_payload_via_selenium
    db = SessionLocal()
    try:
        user = require_auth()
        session = _own_optional_session(db, user, session_id)
        if not session:
            return jsonify({'error': 'Not found'}), 404
        if session.kind != 'strength':
            return jsonify({'error': 'Only strength sessions can be sent to the watch'}), 400
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings or not settings.garmin_password_encrypted:
            return jsonify({'error': 'Garmin credentials not configured — add them in Settings'}), 400
        payload = build_strength_payload(session)
        if payload is None:
            return jsonify({'error': 'None of these exercises are in Garmin\'s catalog'}), 400
        garmin_id = push_payload_via_selenium(settings, payload, schedule_date=session.date,
                                              user_email=user.email, label='strength')
        session.garmin_workout_id = str(garmin_id)
        db.commit()
        return jsonify({'success': True, 'garmin_workout_id': garmin_id})
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/sync/generate-feedback', methods=['POST'])
def generate_workout_feedback():
    """Manually trigger workout feedback generation"""
    from workout_feedback_generator import generate_feedback_for_user

    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'Setup required'}), 400

        summary = generate_feedback_for_user(user, settings, db)
        return jsonify({'success': True, **summary})
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


# =============================================================================
# Health Check
# =============================================================================

@app.route('/api/health', methods=['GET'])
def health():
    ensure_db()
    return jsonify({'status': 'healthy', 'service': 'coachmydata-api', 'version': '0.1.0'})


@app.route('/api/dashboard', methods=['GET'])
def dashboard():
    from dashboard_api import get_dashboard_data
    db = SessionLocal()
    try:
        user = require_auth()
        return get_dashboard_data(user, db)
    finally:
        db.close()


@app.route('/api/chat/current', methods=['GET'])
def chat_current():
    """Today's chat, so the drawer reopens where the athlete left off"""
    import chat_store

    db = SessionLocal()
    try:
        user = require_auth()
        conversation = chat_store.current_conversation(db, user.id)
        if not conversation:
            return jsonify({'conversation_id': None, 'messages': []})
        return jsonify({'conversation_id': conversation.id,
                        'messages': chat_store.display_messages(db, conversation)})
    finally:
        db.close()


@app.route('/api/chat', methods=['POST'])
def chat():
    import chat_store
    from llm_client import get_llm_client
    from mcp_tools import GARMIN_MCP_TOOLS
    from mcp_handler import MCPHandler
    from plan_tools import PLAN_TOOLS
    from plan_handler import PlanToolHandler, MUTATING_TOOLS
    from nutrition_tools import NUTRITION_TOOLS
    from nutrition_handler import NutritionToolHandler, MUTATING_TOOLS as NUTRITION_MUTATING
    from coaching_prompt import get_system_message

    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        data = request.json
        user_message = data.get('message')
        chat_mode = data.get('mode')

        if not user_message:
            return jsonify({'error': 'Message required'}), 400

        from llm_client import get_free_chat_client

        bedrock = get_llm_client()
        # A stale or unknown id (e.g. a tab left open overnight) starts a new chat
        conversation = chat_store.resolve_conversation(db, user.id, data.get('conversation_id'))

        def history(client):
            messages = chat_store.llm_history(db, conversation,
                                              use_transcripts=getattr(client, 'keeps_transcript', False))
            return messages + [{'role': 'user', 'content': [{'text': user_message}]}]

        # Free is Gemini's free tier; the rest are the Claude API client's modes
        # (other providers use their default model). A missing or retired mode
        # id, or Free without a Gemini key, gets Standard.
        free_client = get_free_chat_client() if chat_mode == 'free' else None
        if chat_mode == 'free' and not free_client:
            chat_mode = 'standard'
        chat_modes = getattr(bedrock, 'chat_modes', {})
        chat_model = chat_modes.get(chat_mode, chat_modes.get('standard'))
        mcp_handler = MCPHandler(user, settings)
        plan_handler = PlanToolHandler(user, settings)
        nutrition_handler = NutritionToolHandler(user, settings)

        all_tools = GARMIN_MCP_TOOLS + PLAN_TOOLS + NUTRITION_TOOLS
        plan_tool_names = {t['toolSpec']['name'] for t in PLAN_TOOLS}
        nutrition_tool_names = {t['toolSpec']['name'] for t in NUTRITION_TOOLS}
        plan_changed = False
        nutrition_changed = False
        strength_logged = False  # log_strength / delete_strength_log changed app.db

        def combined_handler(tool_name, tool_input):
            nonlocal plan_changed, nutrition_changed, strength_logged
            if tool_name in plan_tool_names:
                result = plan_handler.execute_tool(tool_name, tool_input)
                if tool_name in MUTATING_TOOLS and isinstance(result, dict) and result.get('success'):
                    plan_changed = True
                return result
            if tool_name in nutrition_tool_names:
                result = nutrition_handler.execute_tool(tool_name, tool_input)
                if tool_name in NUTRITION_MUTATING and isinstance(result, dict) and result.get('success'):
                    nutrition_changed = True
                return result
            result = mcp_handler.execute_tool(tool_name, tool_input)
            if (tool_name in ('log_strength', 'delete_strength_log')
                    and isinstance(result, dict) and result.get('success')):
                strength_logged = True
            return result

        garmin_db_path = garmin_db_for(user.email)

        system_prompt = get_system_message(user_name=user.name, db_path=garmin_db_path, user_id=user.id)

        def ask(client, model_id, mode):
            with ai_usage.tagged(ai_usage.CHAT, user.id, ref_id=conversation.id, detail=mode):
                return client.converse_with_tool_handler(
                    messages=history(client),
                    tools=all_tools,
                    tool_handler=combined_handler,
                    system_prompt=system_prompt,
                    max_iterations=10,
                    model_id=model_id,
                )

        response = None
        if free_client:
            try:
                response = ask(free_client, None, 'free')
            except Exception as e:
                # Busy, rate-limited or slow. Standard answers instead, unless
                # Gemini already changed the plan, the food log or the strength
                # log: running the turn again could make that change twice.
                if plan_changed or nutrition_changed or strength_logged:
                    raise
                app.logger.warning('Free chat (Gemini) failed, Standard answers instead: %s', e)
                chat_mode = 'standard'
        if response is None:
            response = ask(bedrock, chat_modes.get(chat_mode, chat_model), chat_mode)

        response_text = ''
        for content_block in response['content']:
            if 'text' in content_block:
                response_text += content_block['text']

        chat_store.save_exchange(db, conversation, user.id, user_message,
                                 response, response_text, chat_mode)
        db.commit()

        return jsonify({'response': response_text, 'plan_changed': plan_changed,
                        'nutrition_changed': nutrition_changed,
                        'usage': response.get('usage'),
                        'conversation_id': conversation.id,
                        'user': {'name': user.name, 'email': user.email}})

    except AISetupError as e:
        app.logger.warning('Chat: %s', e)
        return jsonify({'error': str(e), 'setup': True}), 503
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/ai-usage', methods=['GET'])
def ai_usage_summary():
    """The month's AI cost by user and feature and what it produced
    (?month=YYYY-MM, default this month). Admins see every user, everyone
    else only themselves."""
    import re
    from ai_usage_report import summary
    user = require_auth()
    month = request.args.get('month') or datetime.now().strftime('%Y-%m')
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month):
        return jsonify({'error': 'month must be YYYY-MM'}), 400
    db = SessionLocal()
    try:
        result = summary(db, month, None if user.is_admin else {user.id})
        result['scope'] = 'all' if user.is_admin else 'self'
        return jsonify(result)
    finally:
        db.close()


# =============================================================================
# Admin: Settings → Users (admin_users.py)
# =============================================================================

def require_admin():
    """Return the signed-in admin, or abort 401 / 403"""
    user = require_auth()
    if not user.is_admin:
        abort(403, description="Admins only")
    return user


def _admin_call(fn):
    """Run fn(db) for an admin route; a refused change answers with its status"""
    import admin_users
    db = SessionLocal()
    try:
        return jsonify(fn(db))
    except admin_users.AdminError as e:
        db.rollback()
        return jsonify({'error': str(e)}), e.status
    finally:
        db.close()


@app.route('/api/admin/users', methods=['GET'])
def admin_list_users():
    """Every account with last sign-in, last sync and storage by bucket"""
    import admin_users
    require_admin()
    return _admin_call(lambda db: {'users': admin_users.list_users(db)})


@app.route('/api/admin/users/<user_id>', methods=['DELETE'])
def admin_delete_user(user_id):
    """Delete an account and all its data: app.db rows and Garmin folder.
    400 for your own account, 409 while that user's sync runs"""
    import admin_users
    admin = require_admin()
    return _admin_call(lambda db: admin_users.delete_user(db, admin, user_id))


@app.route('/api/admin/users/<user_id>/admin', methods=['PUT'])
def admin_set_admin(user_id):
    """{is_admin: bool}. You can't remove your own"""
    import admin_users
    admin = require_admin()
    is_admin = bool((request.get_json(silent=True) or {}).get('is_admin'))
    return _admin_call(lambda db: admin_users.set_admin(db, admin, user_id, is_admin))


@app.route('/api/admin/invites', methods=['GET'])
def admin_list_invites():
    import admin_users
    require_admin()
    return _admin_call(lambda db: {'invites': admin_users.list_invites(db)})


@app.route('/api/admin/invites', methods=['POST'])
def admin_add_invite():
    """{email}: lets that Google account create an account on sign-in"""
    import admin_users
    admin = require_admin()
    email = (request.get_json(silent=True) or {}).get('email')
    return _admin_call(lambda db: admin_users.add_invite(db, admin, email))


@app.route('/api/admin/invites/<path:email>', methods=['DELETE'])
def admin_remove_invite(email):
    import admin_users
    require_admin()
    return _admin_call(lambda db: admin_users.remove_invite(db, email))


@app.route('/api/admin/ai-keys', methods=['GET'])
def admin_ai_keys():
    """Where each AI key comes from, never the key itself"""
    require_admin()
    return jsonify(ai_keys.status())


@app.route('/api/admin/ai-keys/<name>', methods=['PUT', 'DELETE'])
def admin_change_ai_key(name):
    """Save ({key}) or remove the Claude or Gemini key. 409 when the server's
    environment sets it"""
    require_admin()
    db = SessionLocal()
    try:
        if request.method == 'DELETE':
            ai_keys.remove(db, name)
        else:
            data = request.get_json(silent=True)
            ai_keys.save(db, name, data.get('key') if isinstance(data, dict) else None)
        return jsonify(ai_keys.status())
    except ai_keys.AIKeyError as e:
        return jsonify({'error': str(e)}), e.status
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/coaching-prompt', methods=['GET'])
def get_coaching_prompt():
    """What the coach is told at the start of a chat, filled in for this athlete"""
    from coaching_prompt import get_system_message
    user = require_auth()
    return jsonify({'prompt': get_system_message(
        user_name=user.name, db_path=garmin_db_for(user.email), user_id=user.id)})


# =============================================================================
# Athlete Profile Endpoints
# =============================================================================

@app.route('/api/athlete-profile', methods=['GET'])
def get_athlete_profile():
    from models import AthleteProfile
    db = SessionLocal()
    try:
        user = require_auth()
        profile = db.query(AthleteProfile).filter(AthleteProfile.user_id == user.id).first()
        if not profile:
            return jsonify(None)
        return jsonify({
            'date_of_birth': profile.date_of_birth,
            'gender': profile.gender,
            'weight_kg': profile.weight_kg,
            'height_cm': profile.height_cm,
            'primary_sport': profile.primary_sport,
            'optional_session_minutes': profile.optional_session_minutes,
            'strength_goal': profile.strength_goal,
            'country': profile.country,
            'resting_hr': profile.resting_hr,
            'max_hr': profile.max_hr,
            'z2_hr_ceiling': profile.z2_hr_ceiling,
            'lt_hr_low': profile.lt_hr_low,
            'lt_hr_high': profile.lt_hr_high,
            'easy_pace_low': profile.easy_pace_low,
            'easy_pace_high': profile.easy_pace_high,
            'tempo_pace_low': profile.tempo_pace_low,
            'tempo_pace_high': profile.tempo_pace_high,
            'interval_pace_low': profile.interval_pace_low,
            'interval_pace_high': profile.interval_pace_high,
            'race_5k_pace': profile.race_5k_pace,
            'max_run_days_per_week': profile.max_run_days_per_week,
            'preferred_long_run_day': profile.preferred_long_run_day,
            'availability_json': profile.availability_json,
            'equipment_json': profile.equipment_json,
            'race_history_json': profile.race_history_json,
            'notes': profile.notes,
        })
    finally:
        db.close()


@app.route('/api/athlete-profile', methods=['PUT'])
def update_athlete_profile():
    from models import AthleteProfile, PRIMARY_SPORTS
    db = SessionLocal()
    try:
        user = require_auth()
        data = request.json
        if 'primary_sport' in data and data['primary_sport'] not in PRIMARY_SPORTS:
            return jsonify({'error': f"primary_sport must be one of {', '.join(PRIMARY_SPORTS)}"}), 400
        if 'optional_session_minutes' in data:
            try:
                minutes = int(data['optional_session_minutes'])
            except (TypeError, ValueError):
                minutes = 0
            if not 15 <= minutes <= 45:
                return jsonify({'error': 'optional_session_minutes must be 15-45'}), 400
            data['optional_session_minutes'] = minutes
        if 'strength_goal' in data:
            data['strength_goal'] = (data['strength_goal'] or '').strip() or None
        if 'country' in data:
            data['country'] = (data['country'] or '').strip() or None

        profile = db.query(AthleteProfile).filter(AthleteProfile.user_id == user.id).first()
        if not profile:
            profile = AthleteProfile(user_id=user.id)
            db.add(profile)

        first_shoes = False
        if 'shoes_json' in data:
            import shoes
            try:
                data['shoes_json'] = shoes.clean_choices(user.email, data['shoes_json'], profile.shoes_json)
            except ValueError as e:
                return jsonify({'error': str(e)}), 400
            first_shoes = not data['shoes_json']['filled']

        # A new goal should shape today's optional session, not tomorrow's
        if 'strength_goal' in data and data['strength_goal'] != profile.strength_goal:
            import optional_session
            optional_session.replace_today(db, user.id)

        for field in ['date_of_birth', 'gender', 'weight_kg', 'height_cm', 'primary_sport',
                      'optional_session_minutes', 'strength_goal', 'country',
                      'resting_hr', 'max_hr', 'z2_hr_ceiling', 'lt_hr_low', 'lt_hr_high',
                      'easy_pace_low', 'easy_pace_high', 'tempo_pace_low', 'tempo_pace_high',
                      'interval_pace_low', 'interval_pace_high', 'race_5k_pace',
                      'max_run_days_per_week', 'preferred_long_run_day',
                      'availability_json', 'equipment_json', 'shoes_json', 'race_history_json', 'notes']:
            if field in data:
                setattr(profile, field, data[field])

        db.commit()
        if first_shoes:
            import threading
            threading.Thread(target=shoes.first_fill, args=(user.id,), daemon=True).start()
        return jsonify({'success': True})
    except Exception as e:
        db.rollback()
        return server_error(e)
    finally:
        db.close()


# =============================================================================
# Settings Endpoints
# =============================================================================

@app.route('/api/settings', methods=['GET'])
def get_settings():
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings:
            return jsonify({'garmin_email': '', 'has_password': False, 'has_key': False,
                            'key_refused': False, 'last_sync': None})

        last_sync = db.query(SyncJob).filter(
            SyncJob.user_id == user.id,
            SyncJob.status == 'success'
        ).order_by(SyncJob.started_at.desc()).first()

        return jsonify({
            'garmin_email': settings.garmin_email or '',
            'has_password': bool(settings.garmin_password_encrypted),
            'has_key': bool(settings.garmin_key_encrypted),
            'key_refused': bool(settings.garmin_key_refused),
            'last_sync': last_sync.started_at.isoformat() if last_sync else None,
        })
    finally:
        db.close()


@app.route('/api/settings', methods=['PUT'])
def update_settings():
    db = SessionLocal()
    try:
        user = require_auth()
        data = request.json
        garmin_email = data.get('garmin_email', '').strip()
        garmin_password = data.get('garmin_password', '').strip()

        if not garmin_email:
            return jsonify({'error': 'Garmin email is required'}), 400

        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings:
            if not garmin_password:
                return jsonify({'error': 'Password required for first-time setup'}), 400
            settings = UserSettings(
                user_id=user.id,
                garmin_email=garmin_email,
                garmin_password_encrypted=encrypt_password(garmin_password),
                garmin_data_dir=str(garmin_dir_for(user.email))
            )
            db.add(settings)
        else:
            settings.garmin_email = garmin_email
            if garmin_password:
                settings.garmin_password_encrypted = encrypt_password(garmin_password)

        db.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.rollback()
        return server_error(e)
    finally:
        db.close()


@app.route('/api/settings/garmin-key', methods=['PUT', 'DELETE'])
def change_garmin_key():
    """Save ({key}) or remove the athlete's Garmin key. It's never sent back"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings:
            return jsonify({'error': 'Connect your Garmin account first'}), 400
        if request.method == 'DELETE':
            settings.garmin_key_encrypted = None
        else:
            data = request.get_json(silent=True)
            key = data.get('key') if isinstance(data, dict) else None
            key = key.strip() if isinstance(key, str) else ''
            if not key:
                return jsonify({'error': 'Enter a key'}), 400
            # It's sent in a request header, which can't hold anything else
            if not (key.isascii() and key.isprintable()) or ' ' in key:
                return jsonify({'error': "That doesn't look like a Garmin key: it has spaces or unusual "
                                         'characters in it'}), 400
            try:
                garmin_key.check(key, garmin_profile.display_name(user.email))
            except garmin_key.KeyRefused:
                return jsonify({'error': "Garmin didn't accept this key. Check that you copied all of it"}), 400
            except garmin_key.GarminKeyError as e:  # another account's, or rate limited
                return jsonify({'error': str(e)}), 400
            except Exception as e:  # unchecked, it could be another account's
                print(f"[garmin-key] couldn't check the key: {type(e).__name__}", file=sys.stderr)
                return jsonify({'error': "Couldn't check this key with Garmin, so it wasn't saved. "
                                         'Try again later.'}), 502
            settings.garmin_key_encrypted = encrypt_password(key)
        settings.garmin_key_refused = False
        db.commit()
        return jsonify({'success': True, 'has_key': bool(settings.garmin_key_encrypted)})
    except Exception as e:
        db.rollback()
        return server_error(e)
    finally:
        db.close()


# =============================================================================
# Goal & Training Plan Endpoints
# =============================================================================

@app.route('/api/goals', methods=['GET'])
def get_goals_endpoint():
    from goal_api import get_goals
    user = require_auth()
    return get_goals(user)


@app.route('/api/goals', methods=['POST'])
def create_goal_endpoint():
    from goal_api import create_goal
    user = require_auth()
    return create_goal(user)


@app.route('/api/goals/<goal_id>', methods=['PUT'])
def update_goal_endpoint(goal_id):
    from goal_api import update_goal
    user = require_auth()
    return update_goal(user, goal_id)


@app.route('/api/goals/<goal_id>', methods=['DELETE'])
def delete_goal_endpoint(goal_id):
    from goal_api import delete_goal
    user = require_auth()
    return delete_goal(user, goal_id)


@app.route('/api/goals/<goal_id>/generate-plan', methods=['POST'])
def generate_plan_endpoint(goal_id):
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        from plan_generator import PlanGenerator
        generator = PlanGenerator(user, settings)
        plan = generator.generate_plan(goal_id)

        return jsonify({'success': True, 'plan_id': plan.id, 'message': 'Training plan generated successfully'})

    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/goals/assess-feasibility', methods=['POST'])
def assess_goal_feasibility_endpoint():
    # require_auth() must stay outside the try below — abort(401) raises an
    # HTTPException, which a bare `except Exception` would otherwise catch
    # and turn into a 500.
    user = require_auth()
    db = SessionLocal()
    try:
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        data = request.json or {}
        race_distance = data.get('race_distance')
        race_date_raw = data.get('race_date')
        target_time_seconds = data.get('target_time_seconds')

        if not race_distance or not race_date_raw:
            return jsonify({'error': 'race_distance and race_date are required'}), 400
        if not target_time_seconds:
            # Decisions #3 in docs/design/goal-feasibility.md: only assess
            # once a target time exists — the frontend shouldn't call this
            # without one, but guard against it anyway.
            return jsonify({'error': 'target_time_seconds is required'}), 400

        # Naive, to match goal.race_date after its SQLite round-trip
        # (SQLite/SQLAlchemy strips tzinfo) — this runs before the goal is
        # saved, so there's no round-trip yet to do that for us here.
        try:
            race_date = datetime.fromisoformat(race_date_raw.replace('Z', '+00:00')).replace(tzinfo=None)
        except ValueError:
            return jsonify({'error': 'race_date is not a date'}), 400

        from goal_feasibility import assess_goal_feasibility
        result = assess_goal_feasibility(user, settings, race_distance, race_date, target_time_seconds)

        return jsonify({'success': True, **result})

    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/training-plans', methods=['GET'])
def get_plans_endpoint():
    from goal_api import get_training_plans
    user = require_auth()
    return get_training_plans(user)


@app.route('/api/training-plans/<plan_id>', methods=['GET'])
def get_plan_endpoint(plan_id):
    from goal_api import get_training_plan
    user = require_auth()
    return get_training_plan(user, plan_id)


@app.route('/api/workouts/<workout_id>/send-to-garmin', methods=['POST'])
def send_workout_to_garmin(workout_id):
    from models import TrainingPlan, TrainingWorkout
    from garmin_connect_api import push_workout_via_selenium

    user = require_auth()
    data = request.json or {}
    schedule_date = data.get('date')  # "YYYY-MM-DD" or None

    db = SessionLocal()
    try:
        workout = db.query(TrainingWorkout).join(TrainingPlan, TrainingWorkout.plan_id == TrainingPlan.id).filter(
            TrainingWorkout.id == workout_id, TrainingPlan.user_id == user.id).first()
        if not workout:
            return jsonify({'error': 'Workout not found'}), 404

        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings or not settings.garmin_password_encrypted:
            return jsonify({'error': 'Garmin credentials not configured — add them in Settings'}), 400

        garmin_id = push_workout_via_selenium(settings, workout, schedule_date=schedule_date,
                                              user_email=user.email)
        return jsonify({'success': True, 'garmin_workout_id': garmin_id})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/workouts/<workout_id>/skip', methods=['POST', 'DELETE'])
def skip_workout_endpoint(workout_id):
    """POST marks a session skipped (optional {reason}); DELETE puts it back."""
    from plan_handler import set_skipped

    user = require_auth()
    skipped = request.method == 'POST'
    reason = ((request.json or {}).get('reason') or '').strip() if skipped else None

    db = SessionLocal()
    try:
        workout, _ = set_skipped(db, user.id, workout_id, skipped, reason)
        return jsonify({'success': True, 'skipped': bool(workout.skipped),
                        'skipped_reason': workout.skipped_reason})
    except LookupError as e:
        return jsonify({'error': str(e)}), 404
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    finally:
        db.close()


@app.route('/api/activities/<int:activity_id>/detail', methods=['GET'])
def get_activity_detail(activity_id):
    """The activity view: stats, route, hourly weather, wind along the route,
    and the saved coaching report if one was made. Never calls a model."""
    db = SessionLocal()
    try:
        user = require_auth()
        garmin_db = garmin_db_for(user.email)
        if not garmin_db.exists():
            return jsonify({'error': 'No Garmin data yet'}), 404

        from activity_detail import activity_detail
        from models import ActivityReport
        detail = activity_detail(garmin_db, activity_id, user.id)
        if not detail:
            return jsonify({'error': 'Activity not found'}), 404

        saved = db.query(ActivityReport).filter_by(user_id=user.id, activity_id=str(activity_id)).first()
        detail['report'] = _report_json(saved)
        from shoes import add_shoes
        tracked = {'id': activity_id}
        add_shoes(db, user.id, [tracked])
        detail['shoe'] = tracked['shoe']
        return jsonify(detail)
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


def _report_json(saved):
    if not saved:
        return None
    return {**saved.report, 'model': saved.model,
            'created_at': saved.created_at.isoformat() if saved.created_at else None}


@app.route('/api/activities/<int:activity_id>/coaching-report', methods=['POST'])
def create_activity_coaching_report(activity_id):
    """Make (or remake) the coaching report for an activity and save it,
    replacing the one before"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        from mcp_handler import MCPHandler
        from models import ActivityReport
        handler = MCPHandler(user, settings)
        focus = (request.get_json(silent=True) or {}).get('focus', 'all')

        report = handler.execute_tool('activity_coaching_report', {
            'activity_id': activity_id,
            'focus': focus
        })
        if 'error' in report:
            return jsonify(report), 502

        model = report.pop('model', None)
        report.pop('extracted_data_path', None)
        saved = db.query(ActivityReport).filter_by(user_id=user.id, activity_id=str(activity_id)).first()
        if saved:
            saved.report, saved.model, saved.created_at = report, model, datetime.utcnow()
        else:
            saved = ActivityReport(user_id=user.id, activity_id=str(activity_id), report=report, model=model)
            db.add(saved)
        db.commit()
        db.refresh(saved)
        return jsonify(_report_json(saved))
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/shoes', methods=['GET'])
def get_shoes():
    """Active Garmin shoes, and the one chosen for each run type"""
    import shoes
    from models import AthleteProfile
    db = SessionLocal()
    try:
        user = require_auth()
        profile = db.query(AthleteProfile).filter_by(user_id=user.id).first()
        chosen = (profile.shoes_json if profile else None) or {}
        return jsonify({'shoes': shoes.available(user.email),
                        'choices': {slot: chosen.get(slot) for slot in shoes.SLOTS}})
    finally:
        db.close()


@app.route('/api/activities/<int:activity_id>/shoe', methods=['PUT'])
def set_activity_shoe(activity_id):
    """Change the shoe on a run in Garmin Connect; gear_id null takes it off"""
    import shoes
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if not settings or not settings.garmin_password_encrypted:
            return jsonify({'error': 'Garmin credentials not configured — add them in Settings'}), 400
        gear_id = (request.get_json(silent=True) or {}).get('gear_id')
        return jsonify({'shoe': shoes.correct(db, user, settings, activity_id, gear_id)})
    except shoes.SyncRunning as e:
        return jsonify({'error': str(e)}), 409
    except LookupError as e:
        return jsonify({'error': str(e)}), 404
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


def _add_routes(user, activities):
    """Attach each activity's route outline (SVG path) for the list's map icon"""
    from route_shape import routes_for_user
    routes = routes_for_user(user.email, [a['id'] for a in activities])
    for a in activities:
        a['route'] = routes.get(str(a['id']))


@app.route('/api/activities/search', methods=['GET'])
def search_activities_endpoint():
    """Search activities by date, type, and name"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        from_date = request.args.get('from_date')
        to_date = request.args.get('to_date')
        activity_type = request.args.get('activity_type')
        search_term = request.args.get('search')
        limit = int(request.args.get('limit', 50))
        offset = int(request.args.get('offset', 0))

        from garmin_router import GarminRouter
        from shoes import add_shoes
        router = GarminRouter(user, settings)
        activities = router.search_activities(
            from_date=from_date,
            to_date=to_date,
            activity_type=activity_type,
            search_term=search_term,
            limit=limit,
            offset=offset
        )
        _add_routes(user, activities)
        add_shoes(db, user.id, activities)

        return jsonify({'activities': activities})
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/activities/starred', methods=['GET'])
def get_starred_activities_endpoint():
    """Get all starred activities"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        from garmin_router import GarminRouter
        from shoes import add_shoes
        router = GarminRouter(user, settings)
        activities = router.get_starred_activities()
        _add_routes(user, activities)
        add_shoes(db, user.id, activities)

        return jsonify({'activities': activities})
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/activities/<activity_id>/star', methods=['POST'])
def star_activity(activity_id):
    """Star an activity to protect from cleanup"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        from garmin_router import GarminRouter
        router = GarminRouter(user, settings)
        result = router.star_activity(activity_id)

        if 'error' in result:
            return jsonify(result), 404
        return jsonify(result)
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


@app.route('/api/activities/<activity_id>/unstar', methods=['POST'])
def unstar_activity(activity_id):
    """Unstar an activity"""
    db = SessionLocal()
    try:
        user = require_auth()
        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()

        if not settings:
            return jsonify({'error': 'User not configured'}), 404

        from garmin_router import GarminRouter
        router = GarminRouter(user, settings)
        result = router.unstar_activity(activity_id)

        if 'error' in result:
            return jsonify(result), 404
        return jsonify(result)
    except Exception as e:
        return server_error(e)
    finally:
        db.close()


# ── Serve built frontend (production) ────────────────────────────
FRONTEND_DIST = Path(__file__).parent.parent / 'frontend' / 'dist'

@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_frontend(path):
    if FRONTEND_DIST.exists():
        target = FRONTEND_DIST / path
        if path and target.exists():
            return send_from_directory(FRONTEND_DIST, path)
        return send_from_directory(FRONTEND_DIST, 'index.html')
    return jsonify({'error': 'Frontend not built'}), 404


def _fix_plan_start_dates():
    """One-time migration: snap active plan start_dates to Monday of that week."""
    from datetime import timedelta
    from models import TrainingPlan
    db = SessionLocal()
    try:
        for plan in db.query(TrainingPlan).filter(TrainingPlan.status == 'active').all():
            if plan.start_date and plan.created_at:
                created_weekday = plan.created_at.weekday()
                if created_weekday != 0:
                    days_ahead = (7 - created_weekday) % 7
                    corrected = (plan.created_at + timedelta(days=days_ahead)).replace(hour=0, minute=0, second=0, microsecond=0)
                    plan.start_date = corrected
                elif plan.start_date.weekday() != 0:
                    plan.start_date = plan.created_at.replace(hour=0, minute=0, second=0, microsecond=0)
        db.commit()
    except Exception as e:
        print(f"start_date migration error (non-fatal): {e}", file=__import__('sys').stderr)
    finally:
        db.close()


_fix_plan_start_dates()

if __name__ == '__main__':
    port = int(os.getenv('PORT', 5001))
    # With the password-free dev login on, listen on this machine only, so nobody
    # else on the network can sign in. Otherwise (the container, behind Caddy)
    # listen on every address.
    host = '127.0.0.1' if DEV_LOGIN_ENABLED else '0.0.0.0'
    app.run(host=host, port=port, debug=False)
