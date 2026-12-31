"""The server's two secret keys: ENCRYPTION_KEY (stored Garmin passwords) and
FLASK_SECRET_KEY (login cookies).

A key set in the environment always wins. Otherwise the app makes one on its
first start and keeps it in <DATA_DIR>/keys/, readable only by the app, so it's
there on every later start and moves with the data.
"""
import os
import secrets
import sys

from cryptography.fernet import Fernet
from sqlalchemy import inspect, text

from paths import data_dir


def _file(name):
    return data_dir() / 'keys' / name.lower()


def _saved(name):
    try:
        return _file(name).read_text().strip()
    except FileNotFoundError:
        return ''


def _save(name, value):
    """Keep a new key, and return the one kept: another process may be first"""
    path = _file(name)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        # O_EXCL: never replaces a key that's already there
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, 'w') as f:
            f.write(value)
        print(f'[boot] made {name}, kept in {path}', file=sys.stderr, flush=True)
    kept = _saved(name)
    if not kept:  # a full disk, or stopped mid-write
        raise RuntimeError(f'{path} is empty, refusing to start: delete it and start again.')
    return kept


def _has_garmin_passwords():
    from database import engine
    if not inspect(engine).has_table('user_settings'):
        return False
    with engine.connect() as conn:
        return conn.execute(text('SELECT 1 FROM user_settings WHERE garmin_password_encrypted '
                                 'IS NOT NULL LIMIT 1')).first() is not None


def encryption_key():
    key = (os.getenv('ENCRYPTION_KEY') or '').strip() or _saved('ENCRYPTION_KEY')
    if key:
        return key
    # A new key can't read passwords stored under a lost one: say so now, rather
    # than fail at the next sync
    if _has_garmin_passwords():
        raise RuntimeError(
            'ENCRYPTION_KEY is missing, refusing to start: the database holds Garmin passwords that '
            f'only the original key can read. Set it in .env, or put back {_file("ENCRYPTION_KEY")}.')
    return _save('ENCRYPTION_KEY', Fernet.generate_key().decode())


def flask_secret_key():
    return ((os.getenv('FLASK_SECRET_KEY') or '').strip() or _saved('FLASK_SECRET_KEY')
            or _save('FLASK_SECRET_KEY', secrets.token_hex(32)))
