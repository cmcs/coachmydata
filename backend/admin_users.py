"""
Settings → Users, for admins: every account with what its data takes on disk,
deleting an account with all its data, the admin flag, and the invite list
that decides who Google sign-in lets create an account.

A user's data is their rows in app.db (every table with a user_id column, plus
training_workouts through their plans) and their Garmin folder,
<DATA_DIR>/garmin/<email>/. Deleting keeps their ai_usage rows with user_id
cleared, so past months' AI cost still adds up to what was paid.
"""
import os
import shutil

from sqlalchemy import func

import paths
from models import Base, Invite, SyncJob, TrainingPlan, User


class AdminError(Exception):
    """A refused change: status is the HTTP code to answer with"""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def norm_email(email):
    return (email or '').strip().lower()


def _bucket(rel):
    """Which storage bucket a file in the Garmin folder belongs to"""
    top = rel.split(os.sep, 1)[0]
    if top == 'browser_profile':
        return 'browser_profile'
    if top == 'fit':
        return 'fit'
    if top.startswith('garmin') and '.db' in top:  # garmin.db, -wal, -shm, stray "garmin 2.db-shm"
        return 'garmin_db'
    return 'other'


def storage_for(email):
    """Bytes the user's Garmin folder takes, by bucket. Symlinks aren't
    followed; a missing folder is all zeros"""
    sizes = {'garmin_db': 0, 'fit': 0, 'browser_profile': 0, 'other': 0}
    root = paths.garmin_dir_for(email)
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(dirpath, name)
            try:
                st = os.lstat(full)
            except OSError:  # removed while walking (a sync's temp file)
                continue
            if os.path.islink(full):
                continue
            sizes[_bucket(os.path.relpath(full, root))] += st.st_size
    sizes['total'] = sum(sizes.values())
    return sizes


def _iso(dt):
    return dt.isoformat() if dt else None


def list_users(db):
    """Every account, oldest first, with last sync and storage"""
    last_sync = dict(
        db.query(SyncJob.user_id, func.max(SyncJob.completed_at))
        .filter(SyncJob.status == 'success')
        .group_by(SyncJob.user_id)
        .all()
    )
    users = db.query(User).order_by(User.created_at, User.email).all()
    return [{
        'id': u.id,
        'email': u.email,
        'name': u.name,
        'is_admin': bool(u.is_admin),
        'created_at': _iso(u.created_at),
        'last_login': _iso(u.last_login),
        'last_sync': _iso(last_sync.get(u.id)),
        'storage': storage_for(u.email),
    } for u in users]


def _get_other_user(db, admin, user_id, own_message):
    user = db.get(User, user_id)
    if not user:
        raise AdminError('No such user', 404)
    if user.id == admin.id:
        raise AdminError(own_message, 400)
    return user


def delete_user(db, admin, user_id):
    """Delete an account and everything the app keeps about it. Refused for
    the admin's own account and while that user's sync runs (it has the
    browser profile open). The folder goes after the rows are committed"""
    from sync_start import running_sync
    user = _get_other_user(db, admin, user_id, "You can't delete your own account")
    if running_sync(db, user.id):
        raise AdminError('A sync is running for this user. Try again when it has finished.', 409)

    plan_ids = [p.id for p in db.query(TrainingPlan.id).filter(TrainingPlan.user_id == user.id)]
    # Children before parents, so this works with foreign keys enforced too
    for table in reversed(Base.metadata.sorted_tables):
        if table.name == 'users':
            continue
        if table.name == 'training_workouts':
            if plan_ids:
                db.execute(table.delete().where(table.c.plan_id.in_(plan_ids)))
        elif table.name == 'ai_usage':
            db.execute(table.update().where(table.c.user_id == user.id).values(user_id=None))
        elif table.name == 'invites':
            db.execute(table.update().where(table.c.invited_by == user.id).values(invited_by=None))
        elif 'user_id' in table.c:
            db.execute(table.delete().where(table.c.user_id == user.id))
    email = user.email
    db.delete(user)
    db.commit()

    folder = paths.garmin_dir_for(email)
    if folder.exists():
        shutil.rmtree(folder)
    return {'deleted': user_id, 'email': email}


def set_admin(db, admin, user_id, is_admin):
    """Grant or remove admin. An admin can't remove their own, so the app
    always keeps at least the one doing this"""
    user = db.get(User, user_id)
    if not user:
        raise AdminError('No such user', 404)
    if user.id == admin.id and not is_admin:
        raise AdminError("You can't remove your own admin rights", 400)
    user.is_admin = bool(is_admin)
    db.commit()
    return {'id': user.id, 'is_admin': user.is_admin}


def list_invites(db):
    rows = db.query(Invite).order_by(Invite.created_at.desc(), Invite.email).all()
    return [{'email': i.email, 'created_at': _iso(i.created_at)} for i in rows]


def add_invite(db, admin, email):
    email = norm_email(email)
    if '@' not in email or ' ' in email:
        raise AdminError('Enter an email address')
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise AdminError('That email already has an account', 409)
    if db.get(Invite, email):
        raise AdminError('That email is already invited', 409)
    db.add(Invite(email=email, invited_by=admin.id))
    db.commit()
    return {'email': email}


def remove_invite(db, email):
    invite = db.get(Invite, norm_email(email))
    if not invite:
        raise AdminError('No such invite', 404)
    db.delete(invite)
    db.commit()
    return {'removed': invite.email}

