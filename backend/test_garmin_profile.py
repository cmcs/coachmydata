import json
import sqlite3

import garmin_profile


def _db(tmp_path, monkeypatch, raw):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    d = tmp_path / 'garmin' / 'a@b.c'
    d.mkdir(parents=True)
    conn = sqlite3.connect(d / 'garmin.db')
    conn.execute('CREATE TABLE user_profile (key TEXT PRIMARY KEY, raw_json TEXT)')
    if raw is not None:
        conn.execute("INSERT INTO user_profile VALUES ('social_profile', ?)", (raw,))
    conn.commit()
    conn.close()


def test_picture_and_level(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch, json.dumps({
        'profileImageUrlSmall': 'https://x/s.png',
        'profileImageUrlMedium': 'https://x/m.png',
        'userLevel': 6,
    }))
    assert garmin_profile.summary('A@b.c') == {'avatar_url': 'https://x/m.png', 'badge_level': 6}


def test_no_row(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch, None)
    assert garmin_profile.summary('a@b.c') == {'avatar_url': None, 'badge_level': None}


def test_no_db(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    assert garmin_profile.summary('a@b.c') == {'avatar_url': None, 'badge_level': None}


def test_bad_json_and_non_https(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch, json.dumps({'profileImageUrlMedium': 'javascript:x', 'userLevel': '6'}))
    assert garmin_profile.summary('a@b.c') == {'avatar_url': None, 'badge_level': None}
