"""
Start a Garmin sync for a user, shared by the Dashboard's Sync button
(/api/sync/trigger) and Home Assistant's hook (/api/hooks/sync).
"""
import os
from datetime import datetime, timedelta

from sqlalchemy import or_

import garmin_code
from garmin_sync import ACTIVE_JOBS, GarminSync
from models import SyncJob

# A job still 'pending'/'running' after this long, with no sync thread behind it
# here, is taken as dead (one from 2 Sep 2026 never finished), so it can't block
# syncing forever. Most syncs take ~1 min; a first or full one up to 30.
RUNNING_LIMIT = timedelta(minutes=15)

DEMO_MESSAGE = "This is a demo, so there's no Garmin account to sync."


def running_sync(db, user_id):
    """The user's pending or running sync job, if any"""
    return db.query(SyncJob).filter(
        SyncJob.user_id == user_id,
        SyncJob.status.in_(['pending', 'running']),
        or_(SyncJob.started_at >= datetime.utcnow() - RUNNING_LIMIT,
            SyncJob.id.in_(tuple(ACTIVE_JOBS)))
    ).first()


def code_needed(db, user_id, before=None):
    """Whether the last sync, or the browser part of it, stopped because Garmin
    wanted a two-step code. before: a job's id, to ask about the one before it"""
    last = db.query(SyncJob).filter(SyncJob.user_id == user_id, SyncJob.id != (before or '')).order_by(
        SyncJob.started_at.desc()).first()
    if last is None:
        return False
    return (last.error_message if last.status == 'failed' else last.browser_error) in garmin_code.STOPPED


def start_sync(db, user, settings, days=None, full=False, force=False, automatic=False):
    """Start a background sync unless one is running or one just finished.

    Returns a JSON-able dict: {'success': True, 'sync_job_id': ...} or
    {'skipped': True, 'message': ...}.

    An automatic one is also skipped while Garmin wants a code: each try could
    send the athlete another, and only a sync they start can ask them for it.
    With a Garmin key it runs, without the browser part (garmin_sync.py).
    """
    # The made-up athlete (DEMO=1, start.sh) has no Garmin account
    if os.getenv('DEMO') == '1':
        return {'skipped': True, 'demo': True, 'message': DEMO_MESSAGE}

    now = datetime.utcnow()

    running = running_sync(db, user.id)
    if running:
        return {'skipped': True, 'sync_job_id': running.id, 'message': 'A sync is already running'}

    has_key = bool(settings and settings.garmin_key_encrypted)
    if automatic and not has_key and code_needed(db, user.id):
        return {'skipped': True, 'message': garmin_code.NEEDED}

    # Cooldown: skip if a successful sync completed recently (unless forced)
    if not force:
        cooldown = timedelta(minutes=60 if full else 1)
        last_sync = db.query(SyncJob).filter(
            SyncJob.user_id == user.id,
            SyncJob.status == 'success',
            SyncJob.completed_at >= now - cooldown
        ).order_by(SyncJob.completed_at.desc()).first()
        if last_sync:
            age_mins = int((now - last_sync.completed_at).total_seconds() / 60)
            return {'skipped': True, 'message': f'Already synced {age_mins} minutes ago'}

    sync_job = SyncJob(user_id=user.id, status='pending', started_at=now)
    db.add(sync_job)
    db.commit()
    db.refresh(sync_job)

    GarminSync(user, settings, db).sync_async(days=days, full=full, sync_job_id=sync_job.id, automatic=automatic)

    return {'success': True, 'sync_job_id': sync_job.id}
