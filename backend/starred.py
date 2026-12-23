"""Starred activities, kept in app.db (starred_activities).

garmin.db belongs to garmin-givemydata: the app only reads it. Stars used to
be an extra `starred` column the app added to its activity table, so a
rebuilt garmin.db lost them. The f1b6d3a9c204 migration copies them here with
stars_in_garmin_db, then drop_starred_column.
"""
import sqlite3

import database
from models import StarredActivity


def starred_ids(user_id) -> set:
    db = database.SessionLocal()
    try:
        rows = db.query(StarredActivity.activity_id).filter_by(user_id=user_id).all()
        return {r[0] for r in rows}
    finally:
        db.close()


def set_starred(user_id, activity_id, starred: bool):
    activity_id = int(activity_id)
    db = database.SessionLocal()
    try:
        row = db.query(StarredActivity).filter_by(user_id=user_id, activity_id=activity_id).first()
        if starred and not row:
            db.add(StarredActivity(user_id=user_id, activity_id=activity_id))
        elif not starred and row:
            db.delete(row)
        db.commit()
    finally:
        db.close()


def stars_in_garmin_db(garmin_db_path):
    """The starred activity ids in an old garmin.db's `starred` column, or
    None when there's no garmin.db or it never had the column"""
    if not garmin_db_path.exists():
        return None
    conn = sqlite3.connect(f'file:{garmin_db_path}?mode=ro', uri=True, timeout=30)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(activity)")}
        if 'starred' not in cols:
            return None
        return [r[0] for r in conn.execute("SELECT activity_id FROM activity WHERE starred = 1")]
    finally:
        conn.close()


def drop_starred_column(garmin_db_path):
    """The app's last write to garmin.db: remove the column it had added"""
    conn = sqlite3.connect(str(garmin_db_path), timeout=30)
    try:
        conn.execute("ALTER TABLE activity DROP COLUMN starred")
        conn.commit()
    finally:
        conn.close()
