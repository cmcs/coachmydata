"""
GarminConnectAPI — extends garmin-givemydata's GarminClient with POST/DELETE
so we can upload workouts using the same browser-based auth that sync uses.
"""
import sys
import json
import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

# Make garmin-givemydata importable from the backend
_garmin_dir = Path(__file__).parent.parent / 'garmin-givemydata'
if str(_garmin_dir) not in sys.path:
    sys.path.insert(0, str(_garmin_dir))

from garmin_client.client import GarminClient

from errors import UserError

log = logging.getLogger(__name__)

_POST_SCRIPT = """
var callback = arguments[arguments.length - 1];
var url = arguments[0], csrf = arguments[1], body = arguments[2], method = arguments[3];
(async function() {
    try {
        var resp = await fetch(url, {
            method: method || 'POST',
            credentials: 'include',
            headers: {
                'connect-csrf-token': csrf || '',
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'NK': 'NT'
            },
            body: body != null ? JSON.stringify(body) : undefined
        });
        var text = await resp.text();
        var data = null;
        try { data = JSON.parse(text); } catch(e) { data = text; }
        return {ok: resp.ok, status: resp.status, data: data};
    } catch(e) { return {ok: false, error: String(e)}; }
})().then(callback).catch(function(e){ callback({ok: false, error: String(e)}); });
"""


class GarminConnectAPI(GarminClient):
    """GarminClient extended with write operations (POST / DELETE)."""

    def _api_write(self, path: str, body=None, method: str = 'POST') -> Optional[dict]:
        """Execute a POST or DELETE via the browser's fetch context."""
        self._ensure_on_garmin()
        csrf = self._ensure_csrf()
        return self._driver.execute_async_script(_POST_SCRIPT, path, csrf, body, method)

    # ── Workout CRUD ─────────────────────────────────────────────

    def get_workouts(self, limit: int = 100) -> list:
        result = self.api_fetch(f'/gc-api/workout-service/workouts?start=0&limit={limit}')
        return result or []

    def delete_workout(self, workout_id: int) -> bool:
        result = self._api_write(
            f'/gc-api/workout-service/workout/{workout_id}',
            body=None,
            method='DELETE',
        )
        return bool(result and result.get('ok'))

    def upload_workout(self, payload: dict) -> Optional[int]:
        """Upload a workout and return its workoutId, or None on failure."""
        result = self._api_write('/gc-api/workout-service/workout', payload)
        if not result or not result.get('ok'):
            error = result.get('data') or result.get('error') if result else 'no response'
            log.error('Workout upload failed: %s', error)
            raise UserError(f"Garmin refused the workout (HTTP {(result or {}).get('status', '?')})")
        data = result.get('data', {})
        if isinstance(data, dict):
            return data.get('workoutId')
        return None

    def schedule_workout(self, workout_id: int, date_str: str) -> bool:
        """Schedule a workout on the Garmin calendar for a given date."""
        result = self._api_write(
            f'/gc-api/workout-service/schedule/{workout_id}',
            body={'date': date_str},
        )
        return bool(result and result.get('ok'))


    # ── Gear ─────────────────────────────────────────────────────

    def gear_link(self, gear_id: str, activity_id: int, link: bool = True):
        """Put gear on a recorded activity, or take it off."""
        op = 'link' if link else 'unlink'
        result = self._api_write(
            f'/gc-api/gear-service/gear/{op}/{gear_id}/activity/{activity_id}', method='PUT')
        if not result or not result.get('ok'):
            raise UserError(f"Gear {op} failed (HTTP {(result or {}).get('status', '?')})")


def _own_session_descendants() -> set:
    """PIDs of this process's descendants that are still in our session (Linux /proc).

    A sync subprocess runs in its own session (start_new_session=True) and so is
    excluded — it reaps its own tree. Returns an empty set where /proc is absent.
    """
    import os
    me, sid = os.getpid(), os.getsid(0)
    parents = {}
    try:
        entries = os.listdir('/proc')
    except OSError:
        return set()
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(f'/proc/{entry}/stat') as f:
                # Fields after the ")" that closes comm: state ppid pgrp session ...
                fields = f.read().rsplit(')', 1)[1].split()
        except (OSError, IndexError):
            continue
        if int(fields[3]) == sid:
            parents[int(entry)] = int(fields[1])
    found, frontier = set(), {me}
    while frontier:
        frontier = {pid for pid, ppid in parents.items() if ppid in frontier} - found
        found |= frontier
    return found


def _kill_leftovers(before: set, at_close: set):
    """SIGKILL the processes this push started that survived client.close().

    driver.quit() doesn't reliably take Chromium down with it (see
    GarminSync._reap_process_group); left in the app container they pile up
    until the Pi runs out of memory.
    """
    import os
    import signal
    for pid in at_close - before:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


# One session at a time: they share a browser profile, and _kill_leftovers would
# take down a Chromium another thread had just started.
_session_lock = threading.Lock()


@contextmanager
def garmin_session(settings, user_email):
    with _session_lock:
        with _open_session(settings, user_email) as client:
            yield client


@contextmanager
def _open_session(settings, user_email):
    """A signed-in GarminConnectAPI on the session saved by sync (full browser
    login if it has expired), closed with its Chromium afterwards."""
    from crypto import decrypt_password
    from paths import garmin_dir_for

    data_dir = garmin_dir_for(user_email)
    procs_before = _own_session_descendants()
    client = GarminConnectAPI(
        email=settings.garmin_email,
        password=decrypt_password(settings.garmin_password_encrypted),
        profile_dir=data_dir / 'browser_profile',
        headless=True,
        session_file=data_dir / 'garmin_session.json',
    )
    try:
        if not client.login():
            if getattr(client, 'mfa_required', False):
                raise UserError('Garmin wants a code before this can go ahead. '
                                'Press Sync, enter the code, then try again.')
            raise UserError('Garmin login failed — check credentials in Settings')
        yield client
    finally:
        # Snapshot before close: once Chromium's launcher exits, its orphans are
        # reparented away and no longer look like ours.
        procs_at_close = _own_session_descendants()
        client.close()
        _kill_leftovers(procs_before, procs_at_close)


def push_workout_via_selenium(settings, workout, schedule_date=None, *, user_email):
    """Push a plan workout (running) to Garmin Connect. Returns the workoutId."""
    from garmin_workout import build_payload, workout_steps, describe_steps
    import logging

    payload = build_payload(workout)
    if payload is None:
        raise ValueError(f"No Garmin workout for type '{workout.workout_type}'")

    # The raw DTO below is unreadable at a glance; this is the same workout in
    # the terms the athlete would describe it, which is what you want when a
    # session arrives on the watch looking wrong.
    logging.getLogger(__name__).info(
        "Sending %s to watch:\n  %s", workout.workout_type,
        '\n  '.join(describe_steps(workout_steps(workout))))
    return push_payload_via_selenium(settings, payload, schedule_date, user_email=user_email,
                                     label=workout.workout_type)


def push_payload_via_selenium(settings, payload, schedule_date=None, *, user_email, label='workout'):
    """
    Upload a Garmin workout payload and schedule it, using the selenium-based
    session from sync.

    Reuses the saved garmin_session.json so no fresh login is needed after
    the first sync. Falls back to full browser login if session has expired.
    Replaces any earlier workout with the same (generic) name so the library
    doesn't fill up. Returns the Garmin workoutId (int).
    """
    import datetime

    with garmin_session(settings, user_email) as client:
        from garmin_workout import names_to_replace
        target_names = names_to_replace(payload['workoutName'])

        # Delete any existing workout with the same generic name (or its old name)
        try:
            existing = client.get_workouts()
            for w in (existing or []):
                if w.get('workoutName') in target_names:
                    client.delete_workout(w['workoutId'])
        except Exception:
            pass  # best-effort

        # Upload
        log.debug("Uploading workout: %s", json.dumps(payload, indent=2, default=str))
        garmin_id = client.upload_workout(payload)
        if not garmin_id:
            raise UserError('Workout upload returned no ID')
        log.info("Workout uploaded successfully: workoutId=%s, type=%s", garmin_id, label)

        # Schedule for the target date
        if garmin_id and schedule_date:
            date_str = (
                schedule_date.isoformat()
                if isinstance(schedule_date, (datetime.date, datetime.datetime))
                else str(schedule_date)
            )
            client.schedule_workout(garmin_id, date_str)
            log.info("Workout scheduled for %s", date_str)

        return garmin_id
