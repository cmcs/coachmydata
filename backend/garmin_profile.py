"""The athlete's Garmin Connect picture and badge level, for the app header.

Read from garmin.db's `user_profile` row `social_profile` (Garmin's
socialProfile response, refreshed by every sync). The picture URLs need no
Garmin login, so the browser loads them straight from Garmin.
"""
import json
import sqlite3

from paths import garmin_db_for


def summary(email: str) -> dict:
    """{'avatar_url', 'badge_level'}, each None when unknown."""
    empty = {'avatar_url': None, 'badge_level': None}
    try:
        path = garmin_db_for(email)
    except ValueError:
        return empty
    if not path.exists():
        return empty
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
        try:
            row = conn.execute(
                "SELECT raw_json FROM user_profile WHERE key = 'social_profile'"
            ).fetchone()
        finally:
            conn.close()
        profile = json.loads(row[0]) if row and row[0] else {}
    except (sqlite3.Error, ValueError):
        return empty
    if not isinstance(profile, dict):
        return empty
    url = (profile.get('profileImageUrlMedium') or profile.get('profileImageUrlSmall')
           or profile.get('profileImageUrlLarge'))
    level = profile.get('userLevel')
    return {
        'avatar_url': url if isinstance(url, str) and url.startswith('https://') else None,
        'badge_level': level if isinstance(level, int) else None,
    }
