"""
Garmin sync service - manages each user's syncs: with their Garmin key if they
have one (garmin_key.py, seconds), then garmin-givemydata in a browser for
everything else
"""
import subprocess
import os
import signal
import sqlite3
import sys
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from crypto import decrypt_password
from paths import garmin_dir_for
import garmin_code
import garmin_key
from errors import UserError
import threading

# Jobs whose sync thread is alive in this process (the only one: start.sh), so a
# long sync isn't taken for a dead one (sync_start.running_sync)
ACTIVE_JOBS = set()


# How far back the first sync goes (the same as /api/setup/configure asks for)
FIRST_SYNC_DAYS = 90


# The browser part failed after the key's data was saved
BROWSER_FAILED = ("Your runs, sleep and HRV are up to date, but training readiness, race predictions "
                  "and shoes didn't update. Press Sync to try again.")


def has_daily_data(garmin_db):
    """Whether a sync has saved any day yet: what garmin-givemydata goes by when
    it isn't told how many days to fetch. With none, it fetches ten years"""
    if not garmin_db.exists():
        return False
    try:
        conn = sqlite3.connect(f'{garmin_db.as_uri()}?mode=ro', uri=True)
        try:
            return conn.execute('SELECT 1 FROM daily_summary LIMIT 1').fetchone() is not None
        finally:
            conn.close()
    except sqlite3.OperationalError as e:
        if 'no such table' in str(e):
            return False
        raise


def max_runtime(full=False, first=False):
    """Seconds before a sync is stopped as stuck, e.g. on Garmin's sign-in. A
    first or full sync fetches months of data"""
    return 1800 if full or first else 300


class GarminSync:
    """Manages Garmin data syncs for a user"""

    def __init__(self, user, user_settings, db_session):
        self.user = user
        self.settings = user_settings
        self.db = db_session

        self.data_dir = garmin_dir_for(user.email)
        self.env_file = self.data_dir / ".env"
        self.feedback_note = ''

    def setup_user_directory(self):
        """Initialize user's Garmin data directory"""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # Until 28 Dec 2026 each sync left the Garmin password here in plain text
        self.env_file.unlink(missing_ok=True)

    def sync(self, days=None, full=False, sync_job_id=None, first=False, automatic=False):
        """
        Sync this user's Garmin data

        With a Garmin key, its data comes first and is ready to use
        (SyncJob.data_ready) while the browser fetches the rest. A browser that
        then fails doesn't fail the sync (SyncJob.browser_error).

        Args:
            days: Number of days to sync (None = smart sync)
            full: Force full re-sync (all historic data)
            sync_job_id: SyncJob ID to update progress
            first: The athlete's first sync, which gets longer to finish
            automatic: Nobody is there to enter a code, so stop if Garmin wants one
        """
        from models import SyncJob, UserSettings
        from database import SessionLocal
        from sync_start import code_needed

        # Create a new database session for this thread
        db = SessionLocal()

        try:
            # self.settings was loaded on the *request's* session, which is
            # already closed by the time this runs in the background thread
            # (sync_async() returns immediately after starting it). Any
            # attribute not already cached in memory — and a commit on that
            # session expires all of them — raises "Instance ... is not
            # bound to a Session" the moment setup_user_directory() below
            # touches it. Re-fetch through this thread's own live session
            # instead of trusting the passed-in object to survive.
            self.settings = db.query(UserSettings).filter(
                UserSettings.user_id == self.user.id
            ).first()
            if not self.settings:
                raise RuntimeError(f"No UserSettings found for user {self.user.id}")

            # Get sync job if provided
            sync_job = None
            if sync_job_id:
                sync_job = db.query(SyncJob).filter(SyncJob.id == sync_job_id).first()

            # Update job status
            if sync_job:
                sync_job.status = 'running'
                sync_job.progress = 10
                sync_job.progress_message = 'Connecting to Garmin Connect...'
                db.commit()

            self.setup_user_directory()

            # Nothing saved yet (the first sync failed, or Garmin had no data):
            # do what the first sync does, not ten years in a normal sync's 5 minutes
            if not full and not days and not has_daily_data(self.data_dir.resolve() / 'garmin.db'):
                days, first = FIRST_SYNC_DAYS, True

            has_password = bool(self.settings.garmin_password_encrypted)
            key_error = None
            if self.settings.garmin_key_encrypted:
                key_error = self._sync_with_key(db, sync_job, days, full, has_password)
                if key_error and not has_password:
                    raise key_error
            key_worked = bool(self.settings.garmin_key_encrypted) and not key_error
            if key_worked:
                self._use_new_data(db, sync_job, last=not has_password)
                if sync_job and has_password:
                    sync_job.data_ready = True
                    sync_job.progress = 30
                    sync_job.progress_message = 'Getting the rest from Garmin...'
                    db.commit()

            if has_password:
                try:
                    if automatic and code_needed(db, self.user.id, before=sync_job_id):
                        raise Exception(garmin_code.NEEDED)
                    self._sync_with_browser(db, sync_job, days, full, first, automatic)
                except Exception as e:
                    if not key_worked:
                        raise
                    print(f"Browser sync failed after the key's: {e}", file=sys.stderr)
                    db.rollback()
                    if sync_job:
                        sync_job.browser_error = str(e) if str(e) in garmin_code.STOPPED else BROWSER_FAILED
                        db.commit()
                else:
                    self.settings.browser_synced_at = datetime.utcnow()
                    db.commit()
                    if self.settings.garmin_key_encrypted:  # also when it stopped half way
                        garmin_key.drop_superseded(self.data_dir)
                    self._use_new_data(db, sync_job, shoes=True)

            if sync_job:
                # Update job as success
                sync_job.status = 'success'
                sync_job.progress = 100
                sync_job.completed_at = datetime.utcnow()

                # Count records (basic)
                db_path = self.data_dir / 'garmin.db'
                if db_path.exists():
                    conn = sqlite3.connect(str(db_path))
                    cursor = conn.cursor()
                    cursor.execute("SELECT COUNT(*) FROM activity")
                    sync_job.records_synced = cursor.fetchone()[0]
                    conn.close()

                sync_job.progress_message = 'Sync complete!' + self.feedback_note
                db.commit()

            return True

        except Exception as e:
            # Update job as failed
            if sync_job:
                sync_job.status = 'failed'
                sync_job.error_message = str(e)
                db.commit()
            raise
        finally:
            db.close()

    def _sync_with_key(self, db, sync_job, days, full, has_password):
        """Fetch what the Garmin key gives. Returns None, or what went wrong"""
        def progress(message):
            if sync_job:
                sync_job.progress = max(sync_job.progress or 0, 15)
                sync_job.progress_message = message
                db.commit()

        if full:  # the browser fetches the history when there's a password
            days = None if has_password else days or 3 * 365
        try:
            garmin_key.sync(decrypt_password(self.settings.garmin_key_encrypted), self.data_dir, days,
                            details_again=not has_password, progress=progress)
        except Exception as e:
            db.rollback()
            print(f"Garmin key sync failed: {type(e).__name__}: {e}", file=sys.stderr)
            if isinstance(e, garmin_key.KeyRefused):
                self.settings.garmin_key_refused = True
                db.commit()
            return e if isinstance(e, UserError) else UserError("Couldn't get your data from Garmin. Try again later.")
        self.settings.garmin_key_refused = False
        db.commit()
        return None

    def _browser_since(self):
        """Where the browser sync starts when there's a key. On its own it goes by
        the newest day saved, which the key keeps current even while the browser
        fails: what only the browser fetches would then have a gap"""
        start = self.settings.browser_synced_at.date() - timedelta(days=1)
        return min(start, date.today() - timedelta(days=garmin_key.RECENT_DAYS))

    def _sync_with_browser(self, db, sync_job, days, full, first, automatic):
        """Run garmin-givemydata, which signs in to Garmin Connect in a browser.

        FIT files are kept: garmin-givemydata re-downloads any activity whose
        file is missing from fit/, so deleting them made every sync try to
        fetch the whole history again."""
        sync_job_id = sync_job.id if sync_job else None
        since = None
        if self.settings.garmin_key_encrypted and not days and not full:
            if self.settings.browser_synced_at:
                since = self._browser_since()
            else:  # the password came after the key: what the first sync does
                days, first = FIRST_SYNC_DAYS, True

        garmin_dir = Path(__file__).parent.parent / 'garmin-givemydata'
        garmin_script = garmin_dir / 'garmin_givemydata.py'
        # Use the venv Python when available (local dev), fall back to system Python (Docker)
        venv_python = garmin_dir / 'venv' / 'bin' / 'python3'
        garmin_python = venv_python if venv_python.exists() else Path(sys.executable)

        cmd = [
            str(garmin_python),
            '-u',  # Unbuffered output
            str(garmin_script)
        ]

        if full:
            # Full sync: use provided days or default to 3 years
            full_sync_days = days or (3 * 365)
            cmd.extend(['--days', str(full_sync_days)])
        elif days:
            cmd.extend(['--days', str(days)])
        elif since:
            cmd.extend(['--since', since.isoformat()])

        # Set environment
        # garmin-givemydata falls back to CWD when GARMIN_DATA_DIR is unset/empty,
        # and we run it with cwd=garmin_dir (which has its own checked-in garmin.db) —
        # so a blank/relative value here would silently write into the submodule.
        data_dir_str = str(self.data_dir.resolve())
        if not data_dir_str or not Path(data_dir_str).is_absolute():
            raise RuntimeError(f"Refusing to sync: GARMIN_DATA_DIR would be {data_dir_str!r}")
        env = os.environ.copy()
        env['GARMIN_DATA_DIR'] = data_dir_str
        # The Garmin login goes in the process's environment, never in a file:
        # the database keeps the password encrypted
        env['GARMIN_EMAIL'] = self.settings.garmin_email
        env['GARMIN_PASSWORD'] = decrypt_password(self.settings.garmin_password_encrypted)

        # Garmin's two-step code comes in on stdin (garmin_code.py)
        if not automatic:
            env['GARMIN_MFA_STDIN'] = '1'

        # Debug logging
        print(f"DEBUG: Running command: {' '.join(cmd)}", file=sys.stderr, flush=True)
        print(f"DEBUG: Working directory: {garmin_dir}", file=sys.stderr, flush=True)
        print(f"DEBUG: GARMIN_DATA_DIR: {env.get('GARMIN_DATA_DIR')}", file=sys.stderr, flush=True)

        # Run sync process. start_new_session=True makes it (and every
        # process it spawns — garmin_givemydata.py drives a real Chromium
        # via Selenium) the leader of its own process group, so we can
        # reap the whole tree below regardless of how the sync finishes.
        # A plain process.kill() only stops the Python script; observed
        # in production leaving 17 orphaned Chromium processes running
        # for over an hour after a timed-out sync — and separately, 6
        # more orphaned by a sync that completed successfully.
        process = subprocess.Popen(
            cmd,
            cwd=str(garmin_dir),
            env=env,
            stdin=subprocess.DEVNULL if automatic else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True
        )

        try:
            # Simulate progress based on time (garmin logs to file, not stdout)
            # Full sync can take 10-20 minutes depending on data volume
            start_time = time.time()
            progress_stages = [
                (10, 15, 'Authenticating with Garmin...'),
                (30, 20, 'Fetching activities...'),
                (120, 30, 'Fetching activities (this may take several minutes)...'),
                (180, 40, 'Fetching health metrics...'),
                (240, 50, 'Downloading activity files...'),
                (360, 60, 'Downloading activity files (large sync)...'),
                (480, 68, 'Processing activity data...'),
                (600, 75, 'Extracting GPS data...')
            ]

            last_update = time.time()
            output_lines = []
            time_limit = max_runtime(full, first)

            while process.poll() is None:
                # Read any output
                line = ''
                try:
                    line = process.stdout.readline()
                    if line:
                        output_lines.append(line)
                        print(f"SYNC: {line.strip()}", file=sys.stderr, flush=True)
                except:
                    pass

                event = garmin_code.heard(line, sync_job_id, process)
                request = garmin_code.waiting(sync_job_id)
                if event == 'nobody_to_ask':
                    raise Exception(garmin_code.NEEDED)
                if event == 'asked' and sync_job:
                    sync_job.progress_message = 'Waiting for the code Garmin sent you...'
                    db.commit()
                if event == 'signed_in':
                    # Waiting for the code doesn't count towards the time limit
                    start_time += time.time() - request.since
                    garmin_code.done(sync_job_id)
                    if sync_job:
                        sync_job.progress_message = 'Signed in to Garmin...'
                        db.commit()
                elif request:
                    if request.expired():
                        raise Exception(garmin_code.NOT_ENTERED)
                    time.sleep(1)
                    continue

                elapsed = time.time() - start_time

                # Kill process if it exceeds the timeout (e.g. stuck on SSO with bad credentials)
                if elapsed > time_limit:
                    process.kill()
                    mins = time_limit // 60
                    raise Exception(
                        f"Sync timed out after {mins} minutes — "
                        "Garmin may be unreachable or credentials are invalid. "
                        "Try syncing again; if it persists, check your Garmin password in Settings."
                    )

                # Update progress every 3 seconds
                if time.time() - last_update >= 3:
                    # Find the most advanced stage reached so far
                    for stage_time, progress_val, message in reversed(progress_stages):
                        if elapsed >= stage_time and sync_job:
                            db.refresh(sync_job)
                            if sync_job.progress < progress_val:
                                sync_job.progress = progress_val
                                sync_job.progress_message = message
                                db.commit()
                                print(f"PROGRESS: {progress_val}% - {message}", file=sys.stderr, flush=True)
                            break

                    last_update = time.time()

                time.sleep(1)

            # Get any remaining output
            remaining = process.stdout.read()
            if remaining:
                output_lines.append(remaining)

            return_code = process.returncode
            print(f"DEBUG: Return code: {return_code}", file=sys.stderr, flush=True)
            if return_code != 0:
                if garmin_code.waiting(sync_job_id):  # its own time limit ran out first
                    raise Exception(garmin_code.NOT_ENTERED)
                if remaining and garmin_code.heard(remaining, sync_job_id, process) == 'nobody_to_ask':
                    raise Exception(garmin_code.NEEDED)
        finally:
            garmin_code.done(sync_job_id)
            self._reap_process_group(process)

        # Update progress after sync completes
        if sync_job:
            sync_job.progress = 80
            sync_job.progress_message = 'Processing data...'
            db.commit()

        if return_code != 0:
            error_msg = f"Sync failed with code {return_code}\nOutput: {''.join(output_lines[-20:])}"
            raise Exception(error_msg)

    def _use_new_data(self, db, sync_job, last=True, shoes=False):
        """Weather, elevation and plan matching for what was just fetched.
        last: nothing more is coming, so the progress bar can near its end.
        shoes: also put the chosen shoe on new runs, which needs the browser"""
        # Enrich activity weather with accurate historical data
        if sync_job:
            sync_job.progress = 87 if last else 20
            sync_job.progress_message = 'Enriching weather data...'
            db.commit()

        self._enrich_weather_data()
        self._enrich_elevation_data()

        if sync_job:
            # Match runs to the plan (and write feedback) *before* reporting
            # success: the dashboard reloads the plan as soon as it sees
            # 'success', so a match made afterwards wouldn't show until the
            # next page load. Progress is committed first so a rollback in
            # the feedback step (which commits on this same session) can
            # never discard it.
            sync_job.progress = 95 if last else 25
            sync_job.progress_message = 'Matching runs to your plan...'
            db.commit()

            # Non-fatal: a sync that succeeded should still report success
            # even if matching/feedback ran into a problem.
            self.feedback_note = ''
            try:
                from workout_feedback_generator import generate_feedback_for_user
                fb_summary = generate_feedback_for_user(self.user, self.settings, db)
                if fb_summary.get('errors'):
                    self.feedback_note = f" ({len(fb_summary['errors'])} workout match error(s), see logs)"
            except Exception as e:
                print(f"Workout feedback generation error (non-fatal): {e}", file=sys.stderr)
                traceback.print_exc(file=sys.stderr)
                db.rollback()  # clear any half-finished state before reusing the session
                self.feedback_note = " (workout feedback generation failed, see logs)"

            # The chosen shoe onto newly matched runs, in Garmin (shoes.py)
            try:
                if shoes:
                    from shoes import sync_shoes
                    sync_shoes(db, self.user, self.settings)
            except Exception as e:
                print(f"Shoe update error (non-fatal): {e}", file=sys.stderr)
                db.rollback()

            # A strength/mobility session just synced completes today's optional session
            try:
                from optional_session import match_completions
                match_completions(db, self.user)
            except Exception as e:
                print(f"Optional session matching error (non-fatal): {e}", file=sys.stderr)
                db.rollback()

    def _reap_process_group(self, process):
        """Kill anything still running in the sync subprocess's process group.

        garmin_givemydata.py drives a real Chromium browser via Selenium.
        Killing just the Python process (or even letting it exit on its own)
        doesn't reliably close that browser — observed leaving orphaned
        Chromium processes running indefinitely after both a killed timeout
        and a normally-completed, successful sync. The subprocess is started
        with start_new_session=True so it — and everything it spawns — share
        one process group we can sweep here on every exit path.
        """
        if process is None or process.pid is None:
            return
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # group already empty — nothing left to clean up
        except PermissionError:
            print(f"WARN: could not reap process group {process.pid} (permission denied)", file=sys.stderr)

    def _enrich_weather_data(self):
        """Open-Meteo weather into app.db for GPS activities that have none yet,
        or only a forecast the archive now covers, or ERA5's (weather_enrichment.py)"""
        try:
            from weather_enrichment import enrich_activities
            count = enrich_activities(self.user.id, self.data_dir / 'garmin.db')
            if count:
                print(f"DEBUG: Weather for {count} activities", file=sys.stderr)
        except Exception as e:
            print(f"Warning: Error enriching weather data (non-fatal): {e}", file=sys.stderr)

    def _enrich_elevation_data(self):
        """Terrain climb and descent into app.db for GPS activities that have
        none yet (terrain_elevation.py). The watch's barometric elevation isn't used"""
        try:
            from terrain_elevation import enrich_activities
            count = enrich_activities(self.user.id, self.data_dir / 'garmin.db')
            if count:
                print(f"DEBUG: Terrain elevation for {count} activities", file=sys.stderr)
        except Exception as e:
            print(f"Warning: Error enriching elevation data (non-fatal): {e}", file=sys.stderr)

    def sync_async(self, days=None, full=False, sync_job_id=None, first=False, automatic=False):
        """Run sync in background thread"""
        def run():
            try:
                self.sync(days, full, sync_job_id, first, automatic)
            finally:
                ACTIVE_JOBS.discard(sync_job_id)

        ACTIVE_JOBS.add(sync_job_id)
        thread = threading.Thread(target=run)
        thread.daemon = True
        thread.start()
        return thread
